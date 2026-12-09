"""Tests of the WebUI variable dialog plugin dispatch. They run in CPython: pyri.webui_browser itself needs Pyodide
(js), so variable_dialog.py is loaded from its file."""

import importlib.util
from pathlib import Path

_path = Path(__file__).parent.parent / "src" / "pyri" / "webui_browser" / "plugins" / "variable_dialog.py"
_spec = importlib.util.spec_from_file_location("pyri_webui_browser_variable_dialog_test", _path)
variable_dialog = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(variable_dialog)

Info = variable_dialog.PyriWebUIBrowserVariableDialogInfo


class _Factory(variable_dialog.PyriWebUIBrowserVariableDialogPluginFactory):
    def __init__(self, name, infos, calls, generic_types=(), implemented=True):
        super().__init__()
        self.name, self.infos, self.calls = name, infos, calls
        self.generic_types, self.implemented = generic_types, implemented

    def get_plugin_name(self):
        return self.name

    def get_variable_dialog_infos(self):
        return {(i.variable_type, tuple(i.variable_tags)): i for i in self.infos}

    def get_variable_edit_priority(self, variable_type, variable_tags):
        if variable_type in self.generic_types:
            return 0
        return super().get_variable_edit_priority(variable_type, variable_tags)

    def show_variable_edit_dialog(self, variable_name, variable_type, variable_tags, core):
        if not self.implemented:
            raise NotImplementedError()
        self.calls.append((self.name, variable_name, variable_type, variable_tags))


def _factories(monkeypatch, *factories):
    monkeypatch.setattr(variable_dialog, "get_webui_browser_variable_dialog_factories", lambda: list(factories))


def test_default_priority_matches_type_and_tags():
    f = _Factory("f", [Info("a", "A", "double[]", [], ""), Info("b", "B", "double[]", ["kind:joint_pose"], "")], [])
    assert f.get_variable_edit_priority("double[]", []) == 0
    assert f.get_variable_edit_priority("double[]", ["kind:joint_pose", "bundle:x"]) == 1
    assert f.get_variable_edit_priority("double", []) is None


def test_specific_editor_wins(monkeypatch):
    calls = []
    generic = _Factory("core", [Info("n", "Number Array", "double[]", [], "")], calls, generic_types=("int16[]",))
    joint = _Factory("robotics", [Info("j", "Joint Pose", "double[]", ["kind:joint_pose"], "")], calls)
    _factories(monkeypatch, joint, generic)

    assert variable_dialog.show_webui_browser_variable_edit_dialog("p", "double[]", ["kind:joint_pose"], None)
    assert variable_dialog.show_webui_browser_variable_edit_dialog("q", "double[]", [], None)
    assert variable_dialog.show_webui_browser_variable_edit_dialog("r", "int16[]", ("bundle:x",), None)
    assert calls == [
        ("robotics", "p", "double[]", ["kind:joint_pose"]),
        ("core", "q", "double[]", []),
        ("core", "r", "int16[]", ["bundle:x"]),
    ]


def test_no_editor(monkeypatch):
    calls = []
    vision = _Factory("vision", [Info("roi", "ROI", "BoundingBox2D", ["kind:image_roi"], "")], calls, implemented=False)
    _factories(monkeypatch, vision)
    assert not variable_dialog.has_webui_browser_variable_editor("string", [])
    assert not variable_dialog.show_webui_browser_variable_edit_dialog("s", "string", [], None)
    # A plugin that matches but doesn't implement editing
    assert not variable_dialog.show_webui_browser_variable_edit_dialog("roi", "BoundingBox2D", ["kind:image_roi"], None)
    assert calls == []


class _NewFactory(_Factory):
    def show_variable_new_dialog(self, new_name, variable_type, variable_tags, core):
        self.calls.append((self.name, new_name, variable_type, variable_tags))


def test_new_dialog_prefers_tagged_option(monkeypatch):
    calls = []
    generic = _NewFactory("core", [Info("n", "Number Array", "double[]", [], "")], calls)
    joint = _NewFactory("robotics", [Info("j", "Joint Pose", "double[]", ["kind:joint_pose"], "")], calls)
    # The generic plugin first, so the order doesn't decide
    _factories(monkeypatch, generic, joint)
    variable_dialog.show_webui_browser_variable_new_dialog("p", "double[]", ["kind:joint_pose"], None)
    variable_dialog.show_webui_browser_variable_new_dialog("q", "double[]", [], None)
    assert calls == [("robotics", "p", "double[]", ["kind:joint_pose"]), ("core", "q", "double[]", [])]
