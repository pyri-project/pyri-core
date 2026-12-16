"""Global values, tags, bundles, configurations and devices.

`System` is the interface to the services. `RRSystem` implements it as a Robot Raconteur client of the variable storage,
the devices states service and the device manager, found through the device manager. `SystemTools` has the logic on
top of it that the PyRI clients share (pyri-cli, pyri-mcp, PyriClient). The methods are blocking. Tests use a fake.
"""

import json
from typing import List, Optional, Protocol, Tuple

from .connection import DeviceManagerConnection, call_rr, datetime_utc_to_iso
from .errors import Conflict, InvalidArgument, NotFound, PyriError, ServiceUnavailable, VariableNotFound
from .variables import RRVariableStore, VariableInfo, and_filter

__all__ = [
    "GLOBALS_DEVICE",
    "System",
    "RRSystem",
    "SystemTools",
    "plain",
    "device_status",
]

DEVICE_TYPE = "com.robotraconteur.device.Device"

GLOBALS_DEVICE = "globals"


class System(Protocol):
    def get_value(self, device: str, name: str, configuration: Optional[str]) -> Tuple[object, VariableInfo]:
        """A variable's value as JSON-compatible data, and its info. With a configuration, that configuration's value
        of a per-configuration variable. Raises VariableNotFound, or NotFound naming the configurations that have a
        value"""
        ...

    def set_simple_value(self, device: str, name: str, value, configuration: Optional[str]) -> None:
        """Set a variable of a simple type (string, bool, numbers and their arrays) from JSON-compatible data"""
        ...

    def add_simple_variable(self, device: str, name: str, datatype: str, value, doc: str) -> None:
        """Add a variable of a simple type (see set_simple_value), with normal persistence. Fails if it exists."""
        ...

    def variable_configurations(self, device: str, name: str) -> List[str]: ...

    def tag_values(self, filter: dict, category: str) -> dict:
        """{tag name: number of variables} of a category, among the variables the filter selects"""
        ...

    def bundle_members(self, device: str, bundle: str) -> List[dict]:
        """[{name, key}], sorted by key"""
        ...

    def tag_categories(self) -> List[dict]: ...

    def tag_definitions(self, category: str) -> List[dict]: ...

    def update_tags(self, device: str, name: str, remove: List[str], add: List[str]) -> None: ...

    def add_tag_definition(self, category: str, name: str, doc: str, param_type: str) -> None: ...

    def configurations(self) -> List[dict]:
        """[{name, doc, is_current}]"""
        ...

    def set_current_configuration(self, name: str) -> None: ...

    def devices(self) -> List[dict]:
        """[{nickname, device, status, display_flags, tags}] of the active devices"""
        ...

    def device_info(self, nickname: str) -> dict: ...

    def detected(self, services: bool) -> List[dict]:
        """The detected devices (services: every detected service, devices and raw services): [{device (identifier
        string, "" for a raw service), node, service_name, manufacturer, model, serial_number, user_description, urls,
        root_object_type, implements, is_device, tags, added_as (the nicknames it is active as)}]"""
        ...

    def check_service_url(self, url: str) -> dict:
        """{info (as a detected entry), is_device, discovered, warnings}"""
        ...

    def add_device(
        self,
        nickname: str,
        device: Optional[str],
        node: Optional[str],
        service_name: Optional[str],
        url: Optional[str],
        associated_devices: List[str],
        replace: bool,
    ) -> None:
        """One of device (identifier string), node and service_name, or url"""
        ...

    def remove_device(self, nickname: str) -> None: ...


def plain(v):
    """A Robot Raconteur value as JSON-compatible data"""
    import numpy as np
    from pyri.util.robotraconteur import robotraconteur_data_to_plain

    def safe(x):
        if isinstance(x, dict):
            return {str(k): safe(y) for k, y in x.items()}
        if isinstance(x, (list, tuple)):
            return [safe(y) for y in x]
        if isinstance(x, np.ndarray):
            return safe(x.tolist())
        if isinstance(x, np.generic):
            return safe(x.item())
        if isinstance(x, (bytes, bytearray, memoryview)):
            return list(bytes(x))
        if isinstance(x, float) and x != x:
            return None
        if x is None or isinstance(x, (str, int, float, bool)):
            return x
        return repr(x)

    try:
        return safe(robotraconteur_data_to_plain(v))
    except Exception:
        return safe(v)


def device_status(state) -> str:
    """The status the WebUI shows: the first of ready, error and connected, else disconnected"""
    if state is None:
        return "disconnected"
    if state.ready:
        return "ready"
    if state.error:
        return "error"
    if state.connected:
        return "connected"
    return "disconnected"


class RRSystem:
    def __init__(self, connection: DeviceManagerConnection):
        self.connection = connection

    def _vs(self):
        return self.connection.client("variable_storage", "the PyRI variable storage")

    def _ds(self):
        return self.connection.client("devices_states", "the PyRI devices states service")

    def get_value(self, device, name, configuration):
        c = self._vs()
        if configuration:
            info = RRVariableStore.info_from_rr(call_rr(lambda: c.getf_variable_info(device, name)))
            v = call_rr(lambda: c.getf_variable_value_for_configuration(device, name, configuration))
            return plain(v.data), info
        v = call_rr(lambda: c.getf_variable(device, name))
        return plain(v.value.data), RRVariableStore.info_from_rr(v.info)

    def set_simple_value(self, device, name, value, configuration):
        import RobotRaconteur as RR
        from pyri.util.simple_values import is_simple_datatype, parse_simple_value

        c = self._vs()
        datatype = call_rr(lambda: c.getf_variable_info(device, name)).datatype
        if not is_simple_datatype(datatype):
            raise InvalidArgument(
                f"{name} is a {datatype}: only strings, bools, numbers and their arrays can be set here. Import it "
                "from a file (pyri-cli global import), or use the PyRI WebUI or a procedure, for other types"
            )
        try:
            rr_value = RR.VarValue(parse_simple_value(datatype, value), datatype)
        except ValueError as e:
            raise InvalidArgument(f"Not a valid {datatype}: {e}") from e
        if configuration:
            call_rr(lambda: c.setf_variable_value_for_configuration(device, name, configuration, rr_value))
        else:
            call_rr(lambda: c.setf_variable_value(device, name, rr_value))

    def add_simple_variable(self, device, name, datatype, value, doc):
        import RobotRaconteur as RR
        from RobotRaconteur.Client import RRN
        from pyri.util.simple_values import is_simple_datatype, parse_simple_value
        from pyri.util.variable_storage import new_variable_definition

        if not is_simple_datatype(datatype):
            raise InvalidArgument(
                f"{datatype} is not a simple type: only strings, bools, numbers and their arrays can be created here"
            )
        try:
            rr_value = RR.VarValue(parse_simple_value(datatype, value), datatype)
        except ValueError as e:
            raise InvalidArgument(f"Not a valid {datatype}: {e}") from e
        c = self._vs()
        d = new_variable_definition(RRN, c, device, name, datatype, rr_value, [], doc=doc)
        call_rr(lambda: c.add_variable3(d, False))

    def variable_configurations(self, device, name):
        c = self._vs()
        return list(call_rr(lambda: c.getf_variable_configurations(device, name)) or [])

    def tag_values(self, filter, category):
        c = self._vs()
        return dict(call_rr(lambda: c.query_tag_values(json.dumps(filter), category)) or {})

    def bundle_members(self, device, bundle):
        c = self._vs()
        return [
            {"name": m.name, "key": m.key} for m in (call_rr(lambda: c.getf_bundle_variables(device, bundle)) or [])
        ]

    def tag_categories(self):
        c = self._vs()
        return [
            {
                "category": t.category,
                "doc": t.doc,
                "cardinality": t.cardinality,
                "open_names": bool(t.open_names),
                "bundle_attribute": bool(t.bundle_attribute),
                "param_type": t.param_type,
                "source": t.source,
            }
            for t in (call_rr(c.getf_tag_categories) or [])
        ]

    def tag_definitions(self, category):
        c = self._vs()
        return [
            {"category": t.category, "name": t.name, "doc": t.doc, "param_type": t.param_type, "source": t.source}
            for t in (call_rr(lambda: c.getf_tag_definitions(category)) or [])
        ]

    def update_tags(self, device, name, remove, add):
        c = self._vs()
        call_rr(lambda: c.update_variable_tags(device, name, list(remove), list(add)))

    def add_tag_definition(self, category, name, doc, param_type):
        from RobotRaconteur.Client import RRN

        c = self._vs()
        d = RRN.NewStructure("tech.pyri.variable_storage.TagDefinition", c)
        d.category = category
        d.name = name
        d.doc = doc
        d.color = ""
        d.param_type = param_type
        d.source = "user"
        d.extended = {}
        call_rr(lambda: c.add_tag_definition(d))

    def configurations(self):
        c = self._vs()
        return [
            {
                "name": x.name,
                "doc": x.doc,
                "is_current": bool(x.is_current),
                "created_on": datetime_utc_to_iso(x.created_on),
            }
            for x in (call_rr(c.getf_configurations) or [])
        ]

    def set_current_configuration(self, name):
        c = self._vs()
        call_rr(lambda: c.setf_current_configuration(name))

    def devices(self):
        ds = self._ds()
        states, _ = call_rr(ds.devices_states.PeekInValue)
        vs = self._vs()
        tags = {
            i.name: list(i.tags or [])
            for i in (call_rr(lambda: vs.query_variables_info(json.dumps({"device": "device_manager"}))) or [])
        }
        ret = []
        names = set((states.devices_states or {}).keys()) | set(tags)
        for nickname in sorted(names):
            s = (states.devices_states or {}).get(nickname)
            device = getattr(getattr(s, "device", None), "name", "") or ""
            flags = []
            for t in (getattr(s, "state", None) or []) if s is not None else []:
                flags.extend(t.display_flags or [])
            ret.append(
                {
                    "nickname": nickname,
                    "device": device,
                    "status": device_status(s),
                    "display_flags": flags,
                    "tags": tags.get(nickname, []),
                }
            )
        return ret

    def _dm(self):
        return self.connection.device_manager()

    @staticmethod
    def _detected_entry(d, ident, active) -> dict:
        from pyri.util.device_tags import is_quiet_device_tags

        implements = list(d.root_object_implements or [])
        device = ident.IdentifierToString(d.device) if d.device is not None and d.device.name else ""
        tags = list(getattr(d, "tags", None) or [])
        return {
            "device": device,
            "node": ident.IdentifierToString(d.node) if d.node is not None else "",
            "service_name": d.service_name,
            "manufacturer": ident.IdentifierToString(d.manufacturer) if d.manufacturer is not None else "",
            "model": ident.IdentifierToString(d.model) if d.model is not None else "",
            "serial_number": d.serial_number,
            "user_description": d.user_description,
            "urls": list(d.urls or []),
            "root_object_type": d.root_object_type,
            "implements": implements,
            "is_device": bool(device) and DEVICE_TYPE in implements + [d.root_object_type],
            "tags": tags,
            "quiet": is_quiet_device_tags(tags),
            "added_as": active.get(device, []) if device else active.get((d.service_name, "raw"), []),
        }

    def _ident(self, c):
        from RobotRaconteurCompanion.Util.IdentifierUtil import IdentifierUtil

        return IdentifierUtil(client_obj=c)

    def detected(self, services):
        c = self._dm()
        ident = self._ident(c)
        active = {}
        for a in call_rr(c.getf_active_devices) or []:
            key = ident.IdentifierToString(a.device) if a.device is not None and a.device.name else None
            active.setdefault(key or (a.service_name, "raw"), []).append(a.nickname)
        found = call_rr(c.getf_detected_services if services else c.getf_detected_devices) or []
        return [self._detected_entry(d, ident, active) for d in found]

    def check_service_url(self, url):
        c = self._dm()
        ident = self._ident(c)
        r = call_rr(lambda: c.check_service_url(url))
        info = self._detected_entry(r.info, ident, {})
        info.pop("added_as", None)
        return {
            "info": info,
            "is_device": bool(r.is_device),
            "discovered": bool(r.discovered),
            "warnings": list(r.warnings or []),
        }

    def add_device(self, nickname, device, node, service_name, url, associated_devices, replace):
        c = self._dm()
        ident = self._ident(c)
        assoc = list(associated_devices)
        if device:
            fn = c.replace_device if replace else c.add_device
            call_rr(lambda: fn(ident.StringToIdentifier(device), nickname, assoc))
        elif node:
            fn = c.replace_service if replace else c.add_service
            call_rr(lambda: fn(ident.StringToIdentifier(node), service_name, nickname, assoc))
        else:
            call_rr(lambda: c.add_service_url(url, nickname, assoc))

    def remove_device(self, nickname):
        c = self._dm()
        call_rr(lambda: c.remove_device(nickname))

    def device_info(self, nickname):
        ds = self._ds()
        ret = {"nickname": nickname}
        info = call_rr(lambda: ds.getf_device_info(nickname))
        ret["device_info"] = plain(info)
        try:
            ret["standard_device_info"] = plain(call_rr(lambda: ds.getf_standard_device_info(nickname)))
        except PyriError as e:
            ret["standard_device_info_error"] = str(e)
        try:
            ret["extended_device_info"] = plain(call_rr(lambda: ds.getf_extended_device_info(nickname)))
        except PyriError as e:
            ret["extended_device_info_error"] = str(e)
        return ret


def _tag_key(tags, bundle):
    from pyri.util import variable_tags as vt

    for t in tags:
        try:
            p = vt.parse_tag(t)
        except vt.TagError:
            continue
        if p.category == "bundle" and p.name == bundle:
            return p.param or ""
    return ""


def _tag_error_hint(e: PyriError) -> str:
    msg = str(e)
    if "VariableTagNotDefined" in msg:
        msg += ". List the tag categories and their tags to see what is defined, or define a new tag in an existing category"
    return msg


class SystemTools:
    """The logic the PyRI clients share for globals, bundles, tags, configurations and devices. system may be None
    (only listing globals works then). program_state() returns the program master's state (see
    pyri.client.program.state_to_dict) or raises PyriError; with it, the changes that would break a running main
    program are refused while it runs."""

    def __init__(self, store, system: Optional[System], program_state=None):
        self.store = store
        self.system = system
        self.program_state = program_state

    def _need(self) -> System:
        if self.system is None:
            raise ServiceUnavailable("There is no connection to the PyRI services for this")
        return self.system

    # --- Globals

    def list_globals(self, filter: Optional[dict], show_quiet: bool) -> List[dict]:
        from pyri.util.device_tags import is_quiet_variable_tags as is_quiet
        from pyri.util.variable_rows import BundleEntry, build_entries

        infos = self.store.query_variables_info(and_filter({"device": GLOBALS_DEVICE}, filter))
        bundle_attributes = set()
        if self.system is not None:
            try:
                bundle_attributes = {c["category"] for c in self.system.tag_categories() if c["bundle_attribute"]}
            except PyriError:
                pass
        ret = []
        for e in build_entries(infos, show_quiet, None, lambda c: c in bundle_attributes):
            if isinstance(e, BundleEntry):
                d = {
                    "kind": "bundle",
                    "name": e.name,
                    "members": [
                        {"name": i.name, "key": _tag_key(i.tags, e.name), "datatype": i.datatype} for i in e.members
                    ],
                    "attributes": e.attribute_tags,
                }
                if e.quiet:
                    d["quiet"] = True
            else:
                d = dict(kind="variable", **e.info.to_dict())
                if is_quiet(e.info.tags):
                    d["quiet"] = True
            ret.append(d)
        return ret

    def global_info(self, name: str) -> VariableInfo:
        """A global variable's info. Raises VariableNotFound."""
        return self._info(name)

    def _info(self, name: str) -> VariableInfo:
        infos = self.store.query_variables_info({"device": GLOBALS_DEVICE, "name": name})
        if not infos:
            raise VariableNotFound(f"There is no global variable {name}")
        return infos[0]

    def get_global(self, name: str, configuration: Optional[str] = None, max_value_chars: Optional[int] = None) -> dict:
        """The variable's info and value. A value longer than max_value_chars as JSON is left out ("value_omitted"
        says how long it is)."""
        system = self._need()
        value, info = system.get_value(GLOBALS_DEVICE, name, configuration)
        ret = {"name": name, **{k: v for k, v in info.to_dict().items() if k != "name"}}
        if configuration:
            ret["configuration"] = configuration
        text = json.dumps(value) if max_value_chars is not None else None
        if text is not None and len(text) > max_value_chars:
            ret["value_omitted"] = f"The value is {len(text)} characters as JSON: too large to return"
        else:
            ret["value"] = value
        if info.per_configuration:
            try:
                ret["configurations_with_value"] = system.variable_configurations(GLOBALS_DEVICE, name)
            except PyriError:
                pass
        return ret

    def set_global(
        self, name: str, value, configuration: Optional[str] = None, expected_updated_on: Optional[str] = None
    ) -> dict:
        system = self._need()
        info = self._info(name)
        if expected_updated_on is not None and info.updated_on != expected_updated_on:
            raise Conflict(
                f"{name} changed since {expected_updated_on}: it was updated on {info.updated_on}. Read it again"
            )
        system.set_simple_value(GLOBALS_DEVICE, name, value, configuration)
        after = self._info(name)
        return {"name": name, "datatype": after.datatype, "updated_on": after.updated_on, "set": True}

    def create_global(self, name: str, datatype: str, value, doc: str = "") -> dict:
        """Add a global variable of a simple type. Raises Conflict if it exists."""
        system = self._need()
        if self.store.query_variables_info({"device": GLOBALS_DEVICE, "name": name}):
            raise Conflict(f"There is already a global variable {name}")
        system.add_simple_variable(GLOBALS_DEVICE, name, datatype, value, doc or "User created variable")
        after = self._info(name)
        return {"name": name, "datatype": after.datatype, "updated_on": after.updated_on, "created": True}

    def delete_global(self, name: str) -> dict:
        """Delete a global variable. Raises VariableNotFound."""
        self._info(name)
        self.store.delete_variable(GLOBALS_DEVICE, name)
        return {"name": name, "deleted": True}

    # --- Bundles and tags

    def list_bundles(self, device: str = GLOBALS_DEVICE, category: Optional[str] = None) -> List[dict]:
        counts = self._need().tag_values({"device": device}, category or "bundle")
        return [{"name": n, "count": int(c)} for n, c in sorted(counts.items())]

    def get_bundle(self, name: str, device: str = GLOBALS_DEVICE) -> dict:
        members = self._need().bundle_members(device, name)
        infos = {
            i.name: i
            for i in self.store.query_variables_info({"device": device, "name": {"$in": [m["name"] for m in members]}})
        }
        return {
            "name": name,
            "device": device,
            "members": [
                {
                    "name": m["name"],
                    "key": m["key"],
                    "datatype": infos[m["name"]].datatype if m["name"] in infos else None,
                    "tags": list(infos[m["name"]].tags) if m["name"] in infos else [],
                }
                for m in members
            ],
        }

    def list_tags(self, category: Optional[str] = None) -> dict:
        system = self._need()
        categories = system.tag_categories()
        if category is None:
            return {"categories": categories}
        [cat] = [c for c in categories if c["category"] == category] or [None]
        if cat is None:
            raise NotFound(f"There is no tag category {category}")
        return {"category": cat, "definitions": system.tag_definitions(category)}

    def update_tags(self, device: str, name: str, add: List[str], remove: List[str]) -> dict:
        try:
            self._need().update_tags(device, name, remove, add)
        except PyriError as e:
            raise type(e)(_tag_error_hint(e)) from e
        info = self.store.query_variables_info({"device": device, "name": name})
        return {"name": name, "device": device, "tags": list(info[0].tags) if info else None}

    def define_tag(self, category: str, name: str, doc: str, param_type: str = "none") -> dict:
        self._need().add_tag_definition(category, name, doc, param_type)
        return {"defined": f"{category}:{name}"}

    # --- Configurations

    def list_configurations(self) -> List[dict]:
        return self._need().configurations()

    def set_current_configuration(self, name: str) -> dict:
        system = self._need()
        warning = self.check_program_stopped("Switching the configuration switches the active devices")
        system.set_current_configuration(name)
        ret = {"current_configuration": name}
        if warning:
            ret["warning"] = warning
        return ret

    # --- Devices

    def list_devices(self, show_quiet: bool = False) -> List[dict]:
        from pyri.util.device_tags import device_visible, is_quiet_variable_tags

        ret = []
        for d in self._need().devices():
            if not device_visible(d["tags"], d["status"], show_quiet):
                continue
            if is_quiet_variable_tags(d["tags"]):
                d["quiet"] = True
            if not d["device"]:
                # A raw service, added by URL: it has no device identifier
                d["raw_service"] = True
            ret.append(d)
        return ret

    def get_device_info(self, nickname: str) -> dict:
        return self._need().device_info(nickname)

    def find_devices(self, services: bool = False, show_quiet: bool = False, query: Optional[str] = None) -> dict:
        words = [w.lower() for w in (query or "").split()]
        found = []
        hidden = 0
        for d in self._need().detected(services):
            if d["quiet"] and not show_quiet:
                hidden += 1
                continue
            if words:
                text = " ".join(
                    str(d.get(k) or "")
                    for k in ("device", "service_name", "manufacturer", "model", "user_description", "root_object_type")
                ).lower()
                if not all(w in text for w in words):
                    continue
            if not d["quiet"]:
                d.pop("quiet")
            found.append(d)
        ret = {"found": found}
        if hidden:
            ret["quiet_hidden"] = hidden
        return ret

    def check_service_url(self, url: str) -> dict:
        return self._need().check_service_url(url)

    def check_program_stopped(self, what: str) -> Optional[str]:
        """A warning if the program master can't be reached; raises if the main program runs"""
        if self.program_state is None:
            return None
        try:
            state = self.program_state()
        except PyriError as e:
            return f"The program master wasn't reached, so it couldn't be checked that no program runs: {e}"
        if state["running"] or state["stepping"]:
            raise Conflict(f"The main program is running: stop it first. {what}")
        return None

    def add_device(
        self,
        nickname: str,
        device: Optional[str] = None,
        node: Optional[str] = None,
        service_name: Optional[str] = None,
        url: Optional[str] = None,
        associated_devices: Optional[List[str]] = None,
        replace: bool = False,
    ) -> dict:
        system = self._need()
        nickname = (nickname or "").strip()
        if not nickname:
            raise InvalidArgument("nickname is empty: give the name procedures will use for the device")
        sources = [x for x in (device, node or service_name, url) if x]
        if len(sources) != 1:
            raise InvalidArgument(
                "Give exactly one of: device (a detected device's identifier), node and service_name (a detected "
                "service), or url"
            )
        if (node is None) != (service_name is None):
            raise InvalidArgument("A detected service needs both node and service_name")
        if url and replace:
            raise InvalidArgument("replace isn't available with url: remove the device first")
        active = {d["nickname"]: d for d in system.devices()}
        if nickname in active and not replace:
            raise Conflict(
                f"There is already a device named {nickname} ({active[nickname]['device'] or 'a raw service'}): "
                "choose another nickname, or replace it with replace"
            )
        if replace and nickname not in active:
            raise NotFound(f"There is no device named {nickname} to replace")
        warning = self.check_program_stopped("Adding or replacing a device changes what its procedures use")
        system.add_device(nickname, device, node, service_name, url, list(associated_devices or []), replace)
        ret = {
            "nickname": nickname,
            "added": True,
            "note": "It connects in a few seconds: list the devices to see its status",
        }
        if warning:
            ret["warning"] = warning
        return ret

    def remove_device(self, nickname: str, force: bool = False) -> dict:
        from pyri.util.device_tags import is_quiet_variable_tags

        system = self._need()
        active = {d["nickname"]: d for d in system.devices()}
        if nickname not in active:
            raise NotFound(f"There is no device named {nickname}")
        if is_quiet_variable_tags(active[nickname]["tags"]) and not force:
            raise Conflict(
                f"{nickname} is quiet: one of PyRI's own services, which PyRI needs. Remove it only if you're sure, "
                "with force"
            )
        warning = self.check_program_stopped("Removing a device breaks the procedures that use it")
        system.remove_device(nickname)
        ret = {"nickname": nickname, "removed": True}
        if warning:
            ret["warning"] = warning
        return ret
