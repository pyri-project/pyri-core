"""Tests of the plugin loading in pyri.plugins.util, with fake entry points"""

import logging
import warnings
from importlib.metadata import EntryPoint

import pytest

from pyri.plugins import util as plugin_util

GROUP = "pyri.plugins.test"


class _Factory:
    def __init__(self, name):
        self.name = name


def good_factory():
    return _Factory("good")


def other_factory():
    return _Factory("other")


def raising_factory():
    raise RuntimeError("factory failed")


def _ep(name, value):
    return EntryPoint(name, f"{__name__}:{value}", GROUP)


@pytest.fixture
def fake_entry_points(monkeypatch):
    """Set the entry points get_plugin_factories finds: call with a list of EntryPoint"""
    plugin_util._failed.clear()

    def set_eps(eps):
        monkeypatch.setattr(plugin_util, "entry_points", lambda group: [ep for ep in eps if ep.group == group])

    return set_eps


def test_load_factories(fake_entry_points):
    fake_entry_points([_ep("good", "good_factory"), _ep("other", "other_factory")])
    assert [f.name for f in plugin_util.get_plugin_factories(GROUP)] == ["good", "other"]
    assert plugin_util.get_plugin_factories("pyri.plugins.no_such_group") == []


def test_broken_plugin_is_skipped(fake_entry_points, caplog):
    fake_entry_points(
        [
            EntryPoint("missing", "no_such_module_pyri:f", GROUP),
            _ep("raises", "raising_factory"),
            _ep("good", "good_factory"),
        ]
    )
    with caplog.at_level(logging.ERROR, logger="pyri.plugins"):
        assert [f.name for f in plugin_util.get_plugin_factories(GROUP)] == ["good"]
    messages = [r.getMessage() for r in caplog.records]
    assert any("'missing'" in m and "no_such_module_pyri" in m for m in messages), messages
    assert any("'raises'" in m for m in messages), messages
    assert all(r.exc_info for r in caplog.records)
    # Each failure is logged once, not on every call
    caplog.clear()
    with caplog.at_level(logging.ERROR, logger="pyri.plugins"):
        assert [f.name for f in plugin_util.get_plugin_factories(GROUP)] == ["good"]
    assert caplog.records == []


def test_duplicate_entry_point_names(fake_entry_points):
    # The same package found twice: no warning
    fake_entry_points([_ep("good", "good_factory"), _ep("good", "good_factory")])
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert [f.name for f in plugin_util.get_plugin_factories(GROUP)] == ["good"]
    # Two different plugins with the same name: the first is used, with a warning
    fake_entry_points([_ep("good", "good_factory"), _ep("good", "other_factory")])
    with pytest.warns(UserWarning, match="Duplicate pyri.plugins.test plugin 'good'"):
        assert [f.name for f in plugin_util.get_plugin_factories(GROUP)] == ["good"]


def test_merge_plugin_dicts():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert plugin_util.merge_plugin_dicts("thing", [("a", {"x": 1}), ("b", {"y": 2})]) == {"x": 1, "y": 2}
    with pytest.warns(UserWarning, match="Plugin 'b' provides thing 'x', which plugin 'a' also provides"):
        merged = plugin_util.merge_plugin_dicts("thing", [("a", {"x": 1}), ("b", {"x": 2, "y": 3})])
    assert merged == {"x": 2, "y": 3}
