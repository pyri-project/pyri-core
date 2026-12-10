"""getf_active_devices_wait: waits for the variable storage connection, capped below the request timeout"""

import pytest
import RobotRaconteur as RR

from pyri.device_manager.device_manager import DeviceManager, _ACTIVE_DEVICES_MAX_WAIT


class _FakeSubscription:
    def __init__(self, connected):
        self.connected = connected
        self.timeouts = []

    def TryGetDefaultClientWait(self, timeout):
        self.timeouts.append(timeout)
        return (True, object()) if self.connected else (False, None)


def _device_manager(connected):
    # Without __init__: no node, no discovery
    dm = DeviceManager.__new__(DeviceManager)
    dm._variable_storage = _FakeSubscription(connected)
    dm.getf_active_devices = lambda: ["robot", "tool"]
    return dm


@pytest.mark.parametrize(
    "timeout, expected",
    [(0, 0), (2.5, 2.5), (-1, _ACTIVE_DEVICES_MAX_WAIT), (60, _ACTIVE_DEVICES_MAX_WAIT)],
)
def test_wait_returns_the_active_devices(timeout, expected):
    dm = _device_manager(True)
    assert dm.getf_active_devices_wait(timeout) == ["robot", "tool"]
    assert dm._variable_storage.timeouts == [expected]


def test_wait_not_connected():
    dm = _device_manager(False)
    with pytest.raises(RR.ConnectionException, match="not connected to the variable storage"):
        dm.getf_active_devices_wait(1)
