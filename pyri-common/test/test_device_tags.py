from pyri.util.device_tags import (
    device_tag_name,
    device_visible,
    is_quiet_device_tags,
    is_quiet_variable_tags,
    parse_device_tags,
)


def test_parse_device_tags():
    assert parse_device_tags(None) == []
    assert parse_device_tags("") == []
    assert parse_device_tags("pyri.quiet") == ["pyri.quiet"]
    assert parse_device_tags(" a , b|0d2e6a3c-5f1b-4b8e-9d3a-6a3b1f0c2d4e,,") == [
        "a",
        "b|0d2e6a3c-5f1b-4b8e-9d3a-6a3b1f0c2d4e",
    ]


def test_quiet_device_tags():
    assert device_tag_name("pyri.quiet|0d2e6a3c-5f1b-4b8e-9d3a-6a3b1f0c2d4e") == "pyri.quiet"
    assert is_quiet_device_tags(["pyri.quiet"])
    assert is_quiet_device_tags(["robot", "pyri.quiet|0d2e6a3c-5f1b-4b8e-9d3a-6a3b1f0c2d4e"])
    assert not is_quiet_device_tags(["pyri.quieter", "robot"])
    assert not is_quiet_device_tags(None)
    assert not is_quiet_device_tags([])


def test_quiet_variable_tags():
    assert is_quiet_variable_tags(["system:active_device", "display:quiet"])
    assert not is_quiet_variable_tags(["system:active_device"])
    assert not is_quiet_variable_tags(["display:quiet_bundle"])
    assert not is_quiet_variable_tags(None)


def test_device_visible():
    quiet = ["system:active_device", "display:quiet"]
    loud = ["system:active_device"]
    assert not device_visible(quiet, "ready", False)
    assert device_visible(quiet, "ready", True)
    for status in ("connected", "error", "disconnected", "internal_error"):
        assert device_visible(quiet, status, False)
    assert device_visible(loud, "ready", False)
    assert device_visible(None, "ready", False)
