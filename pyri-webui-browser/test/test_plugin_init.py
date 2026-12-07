"""Tests of the WebUI plugin init order. They run in CPython: pyri.webui_browser itself needs Pyodide (js), so
plugin_init.py is loaded from its file."""

import asyncio
import importlib.util
import logging
from pathlib import Path

import pytest

_path = Path(__file__).parent.parent / "src" / "pyri" / "webui_browser" / "plugins" / "plugin_init.py"
_spec = importlib.util.spec_from_file_location("pyri_webui_browser_plugin_init_test", _path)
plugin_init = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(plugin_init)

LOGGER = "pyri.webui_browser.plugins"


def test_order_follows_requirements():
    order = plugin_init.plugin_init_order({"c": {"b"}, "b": {"a"}, "a": set(), "d": {"a"}})
    assert order.index("a") < order.index("b") < order.index("c")
    assert order.index("a") < order.index("d")
    assert sorted(order) == ["a", "b", "c", "d"]


def test_missing_requirement_is_ignored():
    assert plugin_init.plugin_init_order({"a": {"not_installed"}}) == ["a"]


def test_cycle_does_not_hang(caplog):
    with caplog.at_level(logging.ERROR, logger=LOGGER):
        order = plugin_init.plugin_init_order({"ok": set(), "x": {"y"}, "y": {"x"}, "after_x": {"x"}})
    assert order == ["ok"]
    assert any("cycle" in r.getMessage() and "'x'" in r.getMessage() for r in caplog.records)


class _Factory:
    def __init__(self, name, requires, calls, fail=False):
        self.name, self.requires, self.calls, self.fail = name, requires, calls, fail

    def get_plugin_name(self):
        return self.name

    def get_plugin_init(self):
        async def init(core):
            self.calls.append(self.name)
            if self.fail:
                raise RuntimeError("init failed")

        return init, self.requires


def test_init_all(monkeypatch, caplog):
    calls = []
    factories = [_Factory("b", ["a"], calls), _Factory("a", [], calls, fail=True), _Factory("c", ["missing"], calls)]
    monkeypatch.setattr(plugin_init, "get_webui_browser_plugin_init_factories", lambda: factories)
    with caplog.at_level(logging.ERROR, logger=LOGGER):
        with pytest.warns(UserWarning, match="'c' requires plugin 'missing', which is not installed"):
            asyncio.run(plugin_init.plugin_init_all_webui_plugins(core=None))
    # a's init failed: it is logged, and b and c are still initialized
    assert calls.index("a") < calls.index("b")
    assert sorted(calls) == ["a", "b", "c"]
    assert any("'a' init failed" in r.getMessage() for r in caplog.records)
