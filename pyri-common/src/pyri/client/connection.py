"""The connection to a running PyRI: the device manager, and the clients of the devices it knows (the variable storage,
the sandbox, the program master, robots and cameras).

The calls are blocking. The connection is made on first use, so a client can be created while PyRI isn't running, and
the device clients reconnect when the services restart.
"""

import datetime
import os
import threading
import uuid
from typing import Optional

from .errors import (
    Conflict,
    InvalidArgument,
    NotFound,
    PyriError,
    ServiceUnavailable,
    VariableNotFound,
)

__all__ = [
    "DEFAULT_DEVICE_MANAGER_URL",
    "DEFAULT_TIMEOUT",
    "DeviceManagerConnection",
    "resolve_device_manager",
    "call_rr",
    "datetime_utc_to_iso",
    "identifier_to_dict",
    "error_message",
]

DEFAULT_DEVICE_MANAGER_URL = "rr+tcp://localhost:59902?service=device_manager"
DEFAULT_TIMEOUT = 10.0

# The environment variables a script can set once instead of passing url or identifier
URL_ENV = "PYRI_DEVICE_MANAGER_URL"
IDENTIFIER_ENV = "PYRI_DEVICE_MANAGER_IDENTIFIER"


def resolve_device_manager(device_manager_url: Optional[str] = None, device_manager_identifier: Optional[str] = None):
    """The device manager to use, as (url, identifier) with one of them set: the ones given, else the environment
    variables PYRI_DEVICE_MANAGER_URL and PYRI_DEVICE_MANAGER_IDENTIFIER, else the default URL"""
    if not device_manager_url and not device_manager_identifier:
        device_manager_url = os.environ.get(URL_ENV) or None
        device_manager_identifier = os.environ.get(IDENTIFIER_ENV) or None
        if not device_manager_url and not device_manager_identifier:
            device_manager_url = DEFAULT_DEVICE_MANAGER_URL
    return device_manager_url or None, device_manager_identifier or None


# Robot Raconteur error names (the end of them) and the PyriError subclass each one becomes
_ERROR_CLASSES = (
    ("VariableNotFound", VariableNotFound),
    ("VariableConfigurationValueNotFound", NotFound),
    ("DeviceNotFound", NotFound),
    ("VariableTagNotDefined", InvalidArgument),
    ("RobotRaconteur.InvalidArgument", InvalidArgument),
    ("RobotRaconteur.InvalidOperation", Conflict),
    ("RobotRaconteur.ServiceNotFound", ServiceUnavailable),
    ("RobotRaconteur.ObjectNotFound", ServiceUnavailable),
    ("RobotRaconteur.ConnectionError", ServiceUnavailable),
    ("RobotRaconteur.NodeNotFound", ServiceUnavailable),
)


def error_message(e: BaseException) -> str:
    """The message of an exception: a Robot Raconteur exception's message, without its error name"""
    return getattr(e, "message", None) or str(e)


def datetime_utc_to_iso(t) -> str:
    """A com.robotraconteur.datetime.DateTimeUTC (a numpy structured array) as ISO 8601 with nanoseconds, so that two
    different times never give the same text. "" for None."""
    if t is None:
        return ""
    if getattr(t, "shape", None):
        t = t[0]
    seconds = int(t["seconds"])
    nanoseconds = int(t["nanoseconds"])
    d = datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S") + f".{nanoseconds:09d}Z"


def identifier_to_dict(ident) -> Optional[dict]:
    """A com.robotraconteur.identifier.Identifier as {"name", "uuid"}, or None if it is empty or missing"""
    if ident is None:
        return None
    name = getattr(ident, "name", "") or ""
    u = getattr(ident, "uuid", None)
    uuid_str = ""
    if u is not None:
        b = bytes(bytearray(u[0]["uuid_bytes"] if getattr(u, "shape", None) else u["uuid_bytes"]))
        if any(b):
            uuid_str = str(uuid.UUID(bytes=b))
    if not name and not uuid_str:
        return None
    return {"name": name, "uuid": uuid_str}


def call_rr(fn):
    """Call fn() (a Robot Raconteur call), turning its errors into PyriError subclasses. The message keeps the error
    name, such as "tech.pyri.variable_storage.VariableTagNotDefined: ..."."""
    import RobotRaconteur as RR

    try:
        return fn()
    except RR.RobotRaconteurException as e:
        errorname = getattr(e, "errorname", "") or ""
        msg = error_message(e)
        cls = next((c for suffix, c in _ERROR_CLASSES if errorname.endswith(suffix)), PyriError)
        if cls is VariableNotFound:
            raise VariableNotFound(msg) from e
        raise cls(f"{errorname}: {msg}" if errorname else msg) from e


class DeviceManagerConnection:
    """The PyRI device manager, and the clients of its devices.

    device_manager_url: the device manager's Robot Raconteur URL. device_manager_identifier: find the device manager by
    discovery instead (its identifier, such as pyri_device_manager). With neither, the environment variables
    PYRI_DEVICE_MANAGER_URL and PYRI_DEVICE_MANAGER_IDENTIFIER are used, then the default URL
    (rr+tcp://localhost:59902?service=device_manager). timeout: seconds to wait for a connection."""

    def __init__(
        self,
        device_manager_url: Optional[str] = None,
        device_manager_identifier: Optional[str] = None,
        timeout: float = DEFAULT_TIMEOUT,
    ):
        device_manager_url, device_manager_identifier = resolve_device_manager(
            device_manager_url, device_manager_identifier
        )
        self.device_manager_url = device_manager_url
        self.device_manager_identifier = device_manager_identifier
        self.timeout = timeout
        self._lock = threading.Lock()
        self._device_manager = None

    def where(self) -> str:
        """The device manager, for messages"""
        if self.device_manager_url:
            return f"the device manager at {self.device_manager_url}"
        return f"the device manager found by discovery ({self.device_manager_identifier or 'pyri_device_manager'})"

    def _device_manager_client(self):
        from RobotRaconteur.Client import RRN  # noqa: F401 (sets up the client node and its transports)
        from pyri.device_manager_client import DeviceManagerClient

        with self._lock:
            if self._device_manager is None:
                self._device_manager = DeviceManagerClient(
                    device_manager_url=self.device_manager_url,
                    device_manager_identifier=self.device_manager_identifier,
                    autoconnect=False,
                )
            return self._device_manager

    def client(self, device: str, what: Optional[str] = None):
        """The Robot Raconteur client of a PyRI device, by nickname (such as variable_storage, sandbox or robot).
        what: the service, for messages. Raises ServiceUnavailable."""
        dm = self._device_manager_client()
        try:
            dm.refresh_devices(self.timeout)
            dm.connect_device(device)
            return dm.get_device_client(device, self.timeout)
        except Exception as e:
            raise ServiceUnavailable(
                f"Could not connect to {what or repr(device)} through {self.where()}. Is PyRI running? "
                f"({error_message(e)})"
            ) from e

    def device_manager(self):
        """The device manager's Robot Raconteur client. Raises ServiceUnavailable."""
        dm = self._device_manager_client()
        try:
            ok, c = dm.device_manager.TryGetDefaultClientWait(self.timeout)
        except Exception as e:
            raise ServiceUnavailable(f"Could not connect to {self.where()}: {error_message(e)}") from e
        if not ok:
            raise ServiceUnavailable(f"Could not connect to {self.where()}. Is PyRI running?")
        return c

    def close(self) -> None:
        """Forget the device clients. Robot Raconteur's client node keeps running: it is shared by the process."""
        with self._lock:
            dm, self._device_manager = self._device_manager, None
        if dm is not None:
            for close in (dm.close, dm.device_manager.Close):
                try:
                    close()
                except Exception:
                    pass
