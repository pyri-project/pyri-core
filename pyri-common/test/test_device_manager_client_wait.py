"""DeviceManagerClient: refresh_devices waits for the active devices, and get_device_client refreshes until the device
is known or the timeout ends. Expected startup errors print one line, not a traceback"""

import threading
import time

import RobotRaconteur as RR

from pyri.device_manager_client import DeviceManagerClient


class _FakeDeviceManager:
    """The device manager service: getf_active_devices_wait fails the first fail_count times"""

    def __init__(self, fail_count=0, devices_after=0):
        self.fail_count = fail_count
        self.devices_after = devices_after
        self.calls = []

    def getf_active_devices_wait(self, timeout):
        self.calls.append(timeout)
        if len(self.calls) <= self.fail_count:
            raise RR.ConnectionException("The device manager is not connected to the variable storage")
        return ["variable_storage"] if len(self.calls) > self.devices_after else []


class _FakeSubscription:
    def __init__(self, client):
        self.client = client

    def TryGetDefaultClientWait(self, timeout):
        return (self.client is not None, self.client)

    def GetDefaultClientWait(self, timeout):
        return self.client


class _FakeConnector:
    def __init__(self):
        self.DeviceNicknames = []

    def GetDevice(self, nickname, force_create=False):
        assert nickname in self.DeviceNicknames
        return _FakeSubscription(f"client of {nickname}")


def _client(dev_manager):
    # Without __init__: no node, no subscriptions
    c = DeviceManagerClient.__new__(DeviceManagerClient)
    c._lock = threading.RLock()
    c._device_manager = _FakeSubscription(dev_manager)
    c._device_connector = _FakeConnector()

    def refresh2(active_devices):
        c._device_connector.DeviceNicknames = list(active_devices)

    c._refresh_devices2 = refresh2
    return c


def test_refresh_devices_passes_the_timeout():
    dm = _FakeDeviceManager()
    c = _client(dm)
    c.refresh_devices(3)
    assert len(dm.calls) == 1 and 2.5 < dm.calls[0] <= 3
    assert c._device_connector.DeviceNicknames == ["variable_storage"]


def test_refresh_devices_connection_error_is_one_line(capsys):
    c = _client(_FakeDeviceManager(fail_count=1))
    c.refresh_devices(0)
    err = capsys.readouterr().err
    assert "Traceback" not in err
    assert err.strip() == "Could not refresh the devices: The device manager is not connected to the variable storage"


def test_refresh_devices_not_connected_is_one_line(capsys):
    c = _client(None)
    c.refresh_devices(0)
    err = capsys.readouterr().err
    assert "Traceback" not in err and "not connected to the device manager" in err


def test_get_device_client_refreshes_until_known(capsys):
    # The device manager fails once, then has no devices once, then has the variable storage
    dm = _FakeDeviceManager(fail_count=1, devices_after=2)
    c = _client(dm)
    assert c.get_device_client("variable_storage", 5) == "client of variable_storage"
    assert len(dm.calls) == 3
    assert "Traceback" not in capsys.readouterr().err


def test_get_device_client_timeout_ends():
    dm = _FakeDeviceManager(devices_after=1000)
    c = _client(dm)
    t0 = time.monotonic()
    try:
        c.get_device_client("variable_storage", 0.5)
    except AssertionError:
        pass
    else:
        raise AssertionError("the device should not be found")
    assert 0.4 < time.monotonic() - t0 < 1.5


def test_get_device_client_known_does_not_refresh():
    dm = _FakeDeviceManager()
    c = _client(dm)
    c._device_connector.DeviceNicknames = ["variable_storage"]
    assert c.get_device_client("variable_storage", 5) == "client of variable_storage"
    assert dm.calls == []
