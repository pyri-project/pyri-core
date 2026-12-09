"""Tests that pin the API of PyriWebUIBrowser for subclasses: the overridable methods (names, parameters, async or not),
the order run() calls the startup phases in, and the methods marked @final. Changing one of these breaks the programs
that subclass PyriWebUIBrowser (such as the PyRI VS Code extension): add new overridable methods instead, with the
browser's behavior as their default.

pyri.webui_browser needs Pyodide (js), so the tests read its source with ast instead of importing it."""

import ast
from pathlib import Path

_path = Path(__file__).parent.parent / "src" / "pyri" / "webui_browser" / "__init__.py"
_class = next(
    n
    for n in ast.parse(_path.read_text(encoding="utf-8")).body
    if isinstance(n, ast.ClassDef) and n.name == "PyriWebUIBrowser"
)
_methods = {n.name: n for n in _class.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

# name -> (parameters, async)
OVERRIDABLE = {
    "create_js_loader": (["self"], False),
    "create_device_manager_client": (["self", "config"], False),
    "resolve_service_url": (["self", "url_template"], False),
    "install_page_guards": (["self"], False),
    "init_plugins": (["self"], True),
    "register_plugin_components": (["self"], False),
    "register_layout_component": (["self"], False),
    "load_plugin_default_panels": (["self", "layout_config"], True),
    "connect_core_services": (["self"], True),
    "show_initial_panel": (["self"], True),
    "hide_loading_screen": (["self"], True),
    "show_error": (["self", "title", "details", "message"], False),
    "open_procedure": (["self", "procedure_name", "procedure_type"], True),
    "save_file": (["self", "filename", "data", "mime_type"], True),
    "open_file": (["self", "accept"], True),
}

# The startup phases, in the order run() calls them
PHASES = [
    "install_page_guards",
    "init_plugins",
    "register_plugin_components",
    "register_layout_component",
    "load_plugin_default_panels",
    "connect_core_services",
    "show_initial_panel",
    "hide_loading_screen",
]

FINAL = ["run", "create_task", "update", "update_devices"]


def _is_final(fn):
    return any(isinstance(d, ast.Name) and d.id == "final" for d in fn.decorator_list)


def test_overridable_methods():
    for name, (params, is_async) in OVERRIDABLE.items():
        fn = _methods.get(name)
        assert fn is not None, f"PyriWebUIBrowser.{name} is missing"
        assert [a.arg for a in fn.args.args] == params, f"the parameters of PyriWebUIBrowser.{name} changed"
        assert isinstance(fn, ast.AsyncFunctionDef) == is_async, f"PyriWebUIBrowser.{name} changed async/sync"
        assert not _is_final(fn), f"PyriWebUIBrowser.{name} is overridable: it must not be @final"


def test_run_calls_the_phases_in_order():
    # ast.walk is breadth first: sort the calls by their place in the source
    calls = [
        n.func.attr
        for n in sorted(
            (n for n in ast.walk(_methods["run"]) if isinstance(n, ast.Call)), key=lambda n: (n.lineno, n.col_offset)
        )
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and isinstance(n.func.value, ast.Name)
        and n.func.value.id == "self"
        and n.func.attr in PHASES
    ]
    assert calls == PHASES


def test_final_methods():
    for name in FINAL:
        assert _is_final(_methods[name]), f"PyriWebUIBrowser.{name} must be @final"
