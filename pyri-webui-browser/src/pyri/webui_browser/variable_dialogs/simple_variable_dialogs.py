"""The New Variable and edit dialogs of the simple types: numbers, integers, bools, strings, number arrays and matrices
(pyri.plugins.webui_browser_variable_dialog plugin). The edit dialog also opens the other numeric types and their
arrays, such as int16[], that procedures create. Plugins with a dialog for a kind of one of these types (a type and a
kind: tag) win over these."""

import traceback
from typing import Dict, List, Tuple, TYPE_CHECKING

from RobotRaconteur.Client import *

from pyri.util.simple_values import SIMPLE_NUMERIC, format_simple_value, is_simple_datatype, parse_simple_value
from pyri.util.variable_storage import new_variable_definition

from .. import dialogs
from ..plugins.variable_dialog import PyriWebUIBrowserVariableDialogInfo, PyriWebUIBrowserVariableDialogPluginFactory

if TYPE_CHECKING:
    from .. import PyriWebUIBrowser


def _info(name, display_name, variable_type, doc):
    return PyriWebUIBrowserVariableDialogInfo(name, display_name, variable_type, [], doc)


# In the order of the New Variable list
_variable_dialog_infos = {
    ("double", ()): _info("number", "Number", "double", "A number (double)"),
    ("int32", ()): _info("integer", "Integer", "int32", "An integer (int32)"),
    ("bool", ()): _info("boolean", "Boolean", "bool", "True or false (bool)"),
    ("string", ()): _info("string", "String", "string", "Text (string)"),
    ("double[]", ()): _info("number_array", "Number Array", "double[]", "A list of numbers (double[])"),
    ("double[*]", ()): _info("matrix", "Matrix", "double[*]", "A matrix of numbers, one row per line (double[*])"),
}

# The persistence select's options, for dialogs.form: the keys of tech.pyri.variable_storage.VariablePersistence
PERSISTENCE_OPTIONS = [
    ("normal", "Normal: saved, reset when the program resets"),
    ("persistent", "Persistent: saved, kept when the program resets"),
    ("temporary", "Temporary: not saved"),
    ("const", "Constant: saved, programs can't change it"),
]


def _value_field(datatype: str, value):
    """The form field of a value of the datatype"""
    f = {"name": "value", "label": f"Value ({datatype})", "value": value}
    base = datatype.split("[", 1)[0]
    if datatype == "bool":
        f.update(type="checkbox", label="Value (true when checked)")
    elif datatype == "string":
        f.update(type="textarea", rows=6)
    elif datatype.endswith("[*]"):
        f.update(type="textarea", rows=6, help="One row per line, the values separated by commas or spaces")
    elif datatype.endswith("[]"):
        # A textarea wraps a long list; a new line separates values too
        f.update(type="textarea", rows=2, help="Values separated by commas or spaces, such as 1, 2.5, 3")
    elif base in SIMPLE_NUMERIC:
        integer = SIMPLE_NUMERIC[base].startswith(("int", "uint"))
        f.update(type="number", step="1" if integer else "any")
    return f


def _db(core):
    return core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()


async def ask_value(title, fields, parse):
    """Show the form until parse(values) returns without a ValueError: (values, parsed value), or None if canceled.
    On a ValueError the form shows again with what the user entered and the error's text. For other plugins' dialogs
    too"""
    error = None
    while True:
        values = await dialogs.form(title, fields, error=error)
        if values is None:
            return None
        try:
            return values, parse(values)
        except ValueError as e:
            error = str(e)
            # Keep what the user entered
            fields = [dict(f, value=values.get(f["name"], f.get("value"))) for f in fields]


async def show_new_simple_variable_dialog(new_name: str, variable_type: str, variable_tags: List[str], core):
    try:
        default = False if variable_type == "bool" else ("0" if variable_type in SIMPLE_NUMERIC else "")
        fields = [
            _value_field(variable_type, default),
            {"name": "doc", "label": "Doc", "value": ""},
            {"name": "persistence", "label": "Persistence", "type": "select", "options": PERSISTENCE_OPTIONS},
        ]
        info = next(i for i in _variable_dialog_infos.values() if i.variable_type == variable_type)

        def parse(values):
            return parse_simple_value(variable_type, values["value"])

        ret = await ask_value(f'New {info.display_name} "{new_name}"', fields, parse)
        if ret is None:
            return
        values, value = ret
        db = _db(core)
        persistence = RRN.GetConstants("tech.pyri.variable_storage", db)["VariablePersistence"]
        await db.async_add_variable3(
            new_variable_definition(
                RRN,
                db,
                "globals",
                new_name,
                variable_type,
                RR.VarValue(value, variable_type),
                list(variable_tags),
                persistence=persistence[values["persistence"]],
                reset_value=RR.VarValue(value, variable_type),
                doc=values["doc"] or "User created variable",
            ),
            False,
            None,
        )
    except Exception:
        traceback.print_exc()
        dialogs.alert(f'Creating variable "{new_name}" failed:\n\n{traceback.format_exc()}')


async def show_edit_simple_variable_dialog(variable_name: str, variable_type: str, core):
    try:
        db = _db(core)
        info = await db.async_getf_variable_info("globals", variable_name, None)
        # A per-configuration variable: edit the value of the configuration the dialog names, even if the current
        # configuration changes while it is open
        config = info.configuration if info.per_configuration else None
        if config is not None:
            value = await db.async_getf_variable_value_for_configuration("globals", variable_name, config, None)
        else:
            value = await db.async_getf_variable_value("globals", variable_name, None)
        title = f'Edit "{variable_name}"' + (f" (configuration: {config})" if config is not None else "")
        fields = [_value_field(variable_type, format_simple_value(variable_type, value.data))]

        def parse(values):
            return parse_simple_value(variable_type, values["value"])

        ret = await ask_value(title, fields, parse)
        if ret is None:
            return
        new_value = RR.VarValue(ret[1], variable_type)
        if config is not None:
            await db.async_setf_variable_value_for_configuration("globals", variable_name, config, new_value, None)
        else:
            await db.async_setf_variable_value("globals", variable_name, new_value, None)
    except Exception:
        traceback.print_exc()
        dialogs.alert(f'Editing variable "{variable_name}" failed:\n\n{traceback.format_exc()}')


class PyriCoreWebUIBrowserVariableDialogPluginFactory(PyriWebUIBrowserVariableDialogPluginFactory):
    def get_plugin_name(self) -> str:
        return "pyri-webui-browser"

    def get_variable_dialog_infos(self) -> Dict[Tuple[str, Tuple[str]], PyriWebUIBrowserVariableDialogInfo]:
        return _variable_dialog_infos

    def get_variable_edit_priority(self, variable_type: str, variable_tags: List[str]):
        # Any simple value, whatever its tags, at the lowest priority: a plugin's dialog for a kind wins
        return 0 if is_simple_datatype(variable_type) else None

    def show_variable_new_dialog(
        self, new_name: str, variable_type: str, variable_tags: List[str], core: "PyriWebUIBrowser"
    ) -> None:
        core.create_task(show_new_simple_variable_dialog(new_name, variable_type, variable_tags, core))

    def show_variable_edit_dialog(
        self, variable_name: str, variable_type: str, variable_tags: List[str], core: "PyriWebUIBrowser"
    ) -> None:
        core.create_task(show_edit_simple_variable_dialog(variable_name, variable_type, core))


def get_webui_browser_variable_dialog_factory():
    return PyriCoreWebUIBrowserVariableDialogPluginFactory()
