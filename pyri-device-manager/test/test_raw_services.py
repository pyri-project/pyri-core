"""The helpers of raw services and Add by URL: the device test, the URL checks and the warnings. The device manager
itself (discovery, adding) is tested in pyri-integration-tests"""

import pytest

from pyri.device_manager.device_manager import check_url_syntax, is_device_type, url_warnings


def test_is_device_type():
    assert is_device_type("com.robotraconteur.device.Device", [])
    assert is_device_type("com.robotraconteur.robotics.robot.Robot", ["com.robotraconteur.device.Device"])
    assert not is_device_type("experimental.raw.Raw", [])
    assert not is_device_type("experimental.raw.Raw", None)
    assert not is_device_type("experimental.raw.Raw", ["experimental.raw.Base"])


@pytest.mark.parametrize(
    "url",
    [
        "rr+tcp://localhost:52511?service=raw",
        "rr+tcp://10.0.0.5:52511/?nodename=cell&service=raw",
        "rrs+tcp://host.example:52511?nodeid=0d2e6a3c-5f1b-4b8e-9d3a-6a3b1f0c2d4e&service=raw",
        "rr+ws://host:80?service=raw",
        "  rr+tcp://localhost:52511?service=raw  ",
    ],
)
def test_check_url_syntax_valid(url):
    _, query = check_url_syntax(url)
    assert query["service"] == ["raw"]


@pytest.mark.parametrize(
    "url, reason",
    [
        ("", "empty"),
        ("rr+local:///?nodename=cell&service=raw", "only work on the machine"),
        ("rr+intra:///?nodename=cell&service=raw", "only work on the machine"),
        ("http://localhost:52511?service=raw", "unknown URL scheme"),
        ("localhost:52511", "unknown URL scheme"),
        ("rr+tcp://localhost:52511", "no service parameter"),
        ("rr+tcp://localhost:52511?nodename=cell", "no service parameter"),
        ("rr+tcp://:52511?service=raw", "no host"),
    ],
)
def test_check_url_syntax_invalid(url, reason):
    with pytest.raises(ValueError, match=reason):
        check_url_syntax(url)


def _warnings(url, node_name):
    parsed, query = check_url_syntax(url)
    return url_warnings(parsed, query, node_name)


def test_url_warnings():
    # Pinned by node name, on another machine: nothing to say
    assert _warnings("rr+tcp://10.0.0.5:52511?nodename=cell&service=raw", "cell") == []
    # No node in the URL
    w = _warnings("rr+tcp://10.0.0.5:52511?service=raw", "cell")
    assert len(w) == 1 and "no nodeid or nodename" in w[0] and "10.0.0.5:52511" in w[0]
    # An anonymous node pinned by its NodeID
    w = _warnings("rr+tcp://10.0.0.5:52511?nodeid=0d2e6a3c-5f1b-4b8e-9d3a-6a3b1f0c2d4e&service=raw", "")
    assert len(w) == 1 and "no name" in w[0]
    # localhost
    w = _warnings("rr+tcp://localhost:52511?nodename=cell&service=raw", "cell")
    assert len(w) == 1 and "localhost" in w[0]
    w = _warnings("rr+tcp://127.0.0.1:52511?service=raw", "")
    assert len(w) == 2
