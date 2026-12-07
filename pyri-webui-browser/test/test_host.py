"""Tests of the WebUI host interface (host.py). They run in CPython: pyri.webui_browser itself needs Pyodide (js), so
host.py is loaded from its file. Its methods import the browser modules only when called."""

import asyncio
import importlib.util
import inspect
from pathlib import Path

_path = Path(__file__).parent.parent / "src" / "pyri" / "webui_browser" / "host.py"
_spec = importlib.util.spec_from_file_location("pyri_webui_browser_host_test", _path)
host = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(host)


def test_default_host_does_not_open_procedures():
    # The browser WebUI opens its own editor panels
    h = host.WebUIBrowserHost()
    assert asyncio.run(h.open_procedure(None, "my_procedure", "pyri")) is False
    assert asyncio.run(h.open_procedure(None, "my_procedure", "blockly")) is False


def test_subclass_replaces_methods():
    opened = []

    class MyHost(host.WebUIBrowserHost):
        async def open_procedure(self, core, procedure_name, procedure_type):
            opened.append((procedure_name, procedure_type))
            return True

        def register_layout_component(self):
            return "my-layout"

    h = MyHost()
    assert asyncio.run(h.open_procedure(None, "p", "blockly")) is True
    assert opened == [("p", "blockly")]
    assert h.register_layout_component() == "my-layout"


def test_interface():
    # The methods a host may replace, with the signatures PyriWebUIBrowser calls them with
    h = host.WebUIBrowserHost
    assert list(inspect.signature(h.create_js_loader).parameters) == ["self"]
    assert list(inspect.signature(h.register_layout_component).parameters) == ["self"]
    assert list(inspect.signature(h.open_procedure).parameters) == ["self", "core", "procedure_name", "procedure_type"]
    assert inspect.iscoroutinefunction(h.open_procedure)
