from pyri.webui_browser import dialogs
import importlib.resources
from RobotRaconteur.Client import *
from .. import util
from ..util import to_js2
import js
import traceback

from ..pyri_vue import PyriVue, VueComponent, vue_register_component, vue_data, vue_method
from ..variable_changes import VariableChangeWatcher
from .procedure_util import run_procedure, stop_all_procedure, new_blockly_procedure, do_stop_all
import json
import re
from pyri.util.variable_storage import new_variable_definition
from ..variable_tags_ui import (
    BUNDLE_ACTIONS_HTML,
    bundle_cell,
    bundle_row,
    delete_bundle_dialog,
    edit_variable_tags,
    load_tag_styles,
)
from ..variable_rows import BundleEntry, build_entries, selected_variable_names
from .. import configuration_ui


@VueComponent
class PyriGlobalsListComponent(PyriVue):
    vue_template = (
        importlib.resources.files(__package__)
        .joinpath("globals_list_component.html")
        .read_text(encoding="utf-8")
        .replace("<!-- CONFIGURATION_DROPDOWN -->", configuration_ui.CONFIGURATION_DROPDOWN_HTML)
    )

    vue_components = {"BootstrapTable": js.window.BootstrapTable}

    variables = vue_data(lambda: [])

    variables_columns = vue_data(
        lambda vue: [
            {"field": "select", "checkbox": True},
            {"field": "variable_name", "title": "Name"},
            {
                "field": "bundle",
                "title": "Bundle",
                "formatter": bundle_cell,
                "events": {
                    "click .pyri-bundle-twistie": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.bundle_toggle(row.variable_name); })",
                    )(vue),
                },
            },
            {"field": "docstring", "title": "Docstring"},
            {"field": "data_type", "title": "Data Type"},
            {"field": "configuration", "title": "Configuration"},
            {"field": "tags", "title": "Tags", "escape": False},
            {"field": "modified", "title": "Modified"},
            {
                "field": "actions",
                "title": "Actions",
                "searchable": False,
                "formatter": lambda a, row, c, d: (
                    BUNDLE_ACTIONS_HTML
                    if row.row_kind == "bundle"
                    else (
                        """
                                            <a class="globals_table_open" title="Edit Variable"><i class="fas fa-2x fa-edit"></i></a>&nbsp;
                                            <a class="globals_table_copy" title="Copy Variable"><i class="fas fa-2x fa-copy"></i></a>&nbsp;
                                            <a class="globals_table_tags" title="Edit Tags"><i class="fas fa-2x fa-tags"></i></a>&nbsp;
                                            <a class="globals_table_per_configuration" title="Per-Configuration Value"><i class="fas fa-2x fa-sliders-h"></i></a>&nbsp;
                                            <a class="globals_table_info" title="Variable Info"><i class="fas fa-2x fa-info-circle"></i></a>&nbsp;
                                            <a class="globals_table_remove" title="Delete Variable"><i class="fas fa-2x fa-trash"></i></a>
                                            """
                    )
                ),
                "events": {
                    "click .pyri_bundle_toggle": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.bundle_toggle(row.variable_name); })",
                    )(vue),
                    "click .pyri_bundle_delete": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.bundle_delete(row.variable_name); })",
                    )(vue),
                    "click .globals_table_open": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.variable_open(row.variable_name); })",
                    )(vue),
                    "click .globals_table_copy": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.variable_copy(row.variable_name); })",
                    )(vue),
                    "click .globals_table_tags": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.variable_tags(row.variable_name); })",
                    )(vue),
                    "click .globals_table_per_configuration": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.variable_per_configuration(row.variable_name); })",
                    )(vue),
                    "click .globals_table_info": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.variable_info(row.variable_name); })",
                    )(vue),
                    "click .globals_table_remove": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.variable_delete(row.variable_name); })",
                    )(vue),
                },
            },
        ]
    )

    new_variable_type_selectedState = vue_data(lambda: "")
    new_variable_type_selected = vue_data(lambda: "")
    new_variable_name_inputState = vue_data(lambda: "")
    new_variable_name = vue_data(lambda: "")
    new_variable_type_select_options = vue_data(lambda: [])

    variables_options = vue_data(
        lambda: {
            "search": True,
            "showColumns": False,
            "showToggle": True,
            "showSearchClearButton": True,
            "showRefresh": False,
            "cardView": True,
            "toolbar": "#variables_toolbar",
        }
    )

    show_quiet = vue_data(lambda: False)
    configurations = vue_data(lambda: [])
    configuration = vue_data(lambda: "")
    git_enabled = vue_data(lambda: False)
    git_title = vue_data(lambda: "Database snapshots in git")

    def __init__(self):
        super().__init__()
        self._variable_changes = None
        self._infos = []
        self._styles = None
        self._expanded = set()

    def core_ready(self):
        super().core_ready()
        # Keep the table up to date with changes from anywhere, such as another WebUI or the VS Code extension
        self._variable_changes = VariableChangeWatcher(self.core, '{"device": "globals"}', self.refresh_globals_table)
        self._variable_changes.start()

    def before_destroy(self):
        super().before_destroy()
        if self._variable_changes is not None:
            self._variable_changes.stop()
            self._variable_changes = None

    @vue_method
    async def variable_open(self, name):
        """Open the variable's edit dialog: the one of the variable dialog plugin that fits its type and tags best"""
        from ..plugins.variable_dialog import show_webui_browser_variable_edit_dialog

        try:
            db = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
            info = await db.async_getf_variable_info("globals", name, None)
            tags = list(info.tags or [])
            if not show_webui_browser_variable_edit_dialog(name, info.datatype, tags, self.core):
                dialogs.alert(f'There is no editor for "{name}" (type {info.datatype})')
        except Exception:
            traceback.print_exc()
            dialogs.alert(f'Opening variable "{name}" failed:\n\n{traceback.format_exc()}')

    @vue_method
    async def variable_copy(self, name):
        copy_name = await dialogs.prompt("Variable copy name")
        if not copy_name:
            return
        try:
            var_storage = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
            var_consts = RRN.GetConstants("tech.pyri.variable_storage", var_storage)
            variable_persistence = var_consts["VariablePersistence"]
            value = await var_storage.async_getf_variable_value("globals", name, None)
            info = await var_storage.async_getf_variable_info("globals", name, None)
            await var_storage.async_add_variable3(
                new_variable_definition(
                    RRN,
                    var_storage,
                    "globals",
                    copy_name,
                    info.datatype,
                    value,
                    list(info.tags),
                    persistence=variable_persistence["normal"],
                    doc=info.doc,
                    per_configuration=info.per_configuration,
                ),
                False,
                None,
            )
        except:
            traceback.print_exc()

    @vue_method
    async def variable_tags(self, name):
        try:
            await edit_variable_tags(self.core, "globals", name)
        except Exception:
            traceback.print_exc()

    @vue_method
    def variable_info(self, name):
        dialogs.alert(f"Variable info: {name}")

    @vue_method
    async def variable_delete(self, name):
        if not await dialogs.confirm(f'Delete global variable: "{name}"?'):
            return
        try:
            var_storage = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
            await var_storage.async_delete_variable("globals", name, None)
        except:
            pass

    @vue_method
    async def variable_delete_selected(self, *args):

        b_globals_table = self.refs.globals_list
        selections = b_globals_table.getSelections()
        names = []
        count = len(selections)
        for i in range(count):
            t = selections[i]
            if t.row_kind == "bundle":
                continue
            if t.variable_name not in names:
                names.append(t.variable_name)

        if len(names) == 0:
            return

        names_text = ", ".join(names)
        ret = await dialogs.confirm(f"Delete variables {names_text}?")
        if not ret:
            return

        try:
            var_storage = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
            for name in names:
                await var_storage.async_delete_variable("globals", name, None)
        except:
            pass

    @vue_method
    async def variable_import(self, *args):
        from ..variable_transfer_ui import import_variables_dialog

        await import_variables_dialog(self.core, "globals")

    @vue_method
    async def variable_export_selected(self, *args):
        """Export the selected variables (a bundle row: its members), or every global if none is selected"""
        from ..variable_transfer_ui import export_variables_dialog

        selections = self.refs.globals_list.getSelections()
        rows = [selections[i] for i in range(len(selections))]
        names = selected_variable_names(rows, self._infos)
        infos = {i.name: i for i in self._infos}
        datatypes = [infos[n].datatype for n in names if n in infos] if names else [i.datatype for i in self._infos]
        await export_variables_dialog(self.core, "globals", names, datatypes)

    @vue_method
    async def git_open(self, *args):
        from ..git_dialog import git_dialog

        await git_dialog(self.core)
        await self.refresh_git_status()

    async def refresh_git_status(self):
        """Enable the Git button when the variable storage service can do snapshots in git"""
        from ..git_dialog import git_status

        status = await git_status(self.core)
        self.git_enabled = bool(status is not None and status.enabled and status.git_found)
        if self.git_enabled:
            self.git_title = "Database snapshots in git: commit and push, history, import"
        elif status is None:
            self.git_title = "The variable storage service doesn't do snapshots in git"
        else:
            self.git_title = status.message or "Snapshots in git are off"

    @vue_method
    async def refresh_globals_table(self, *args):
        try:
            db = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
            self._styles = await load_tag_styles(self.core, db)
            self._infos = list(await db.async_query_variables_info('{"device": "globals"}', None))
            self.show_rows()
            configs, current = await configuration_ui.load_configurations(self.core)
            self.configurations = to_js2(configs)
            self.configuration = current
            await self.refresh_git_status()
        except:
            traceback.print_exc()

    @vue_method
    def show_rows(self, *args):
        """Fill the table from the variables last read, with the bundles, Show quiet and the expanded bundles"""
        styles = self._styles
        if styles is None:
            return
        rows = []
        entries = build_entries(self._infos, bool(self.show_quiet), self._expanded, styles.is_bundle_attribute)
        for e in entries:
            if isinstance(e, BundleEntry):
                rows.append(bundle_row(e, styles, "variable_name"))
                continue
            info = e.info
            rows.append(
                {
                    "row_kind": "variable",
                    "variable_name": info.name,
                    "bundle": f"↳ {e.member_of}" + (f" [{e.key}]" if e.key else "") if e.member_of else "",
                    "docstring": info.doc,
                    "data_type": info.datatype,
                    "configuration": configuration_ui.configuration_label(info),
                    "tags": styles.tags_html(info.tags),
                    "modified": "",
                }
            )
        self.variables = to_js2(rows)

    @vue_method
    async def variable_per_configuration(self, name):
        try:
            await configuration_ui.toggle_per_configuration(self.core, "globals", name)
        except Exception:
            traceback.print_exc()

    @vue_method
    async def configuration_select(self, name):
        await configuration_ui.select_configuration(self.core, name)

    @vue_method
    async def configuration_add(self, *args):
        await configuration_ui.add_configuration(self.core)

    @vue_method
    async def configuration_delete(self, *args):
        await configuration_ui.delete_configuration(self.core)

    @vue_method
    def toggle_show_quiet(self, *args):
        self.show_quiet = not bool(self.show_quiet)
        self.show_rows()

    @vue_method
    def bundle_toggle(self, bundle):
        if bundle in self._expanded:
            self._expanded.discard(bundle)
        else:
            self._expanded.add(bundle)
        self.show_rows()

    @vue_method
    async def bundle_delete(self, bundle):
        try:
            await delete_bundle_dialog(self.core, "globals", bundle)
        except Exception:
            traceback.print_exc()

    @vue_method
    def new_variable(self, *args):
        try:
            self.reset_new_variable()

            self.bv_modal.show("new_variable_modal")
        except:
            traceback.print_exc()

    @vue_method
    def reset_new_variable(self, *args):
        from ..plugins.variable_dialog import get_all_webui_browser_variable_dialog_infos

        dialog_infos = get_all_webui_browser_variable_dialog_infos()

        select_values = []
        # The core's simple types (Number first, the default) before the plugins' types
        core_first = sorted(dialog_infos.items(), key=lambda kv: kv[0] != "pyri-webui-browser")
        for _, d1 in core_first:
            for d2 in d1.values():
                v = ",".join([d2.variable_type] + d2.variable_tags)
                select_values.append({"value": v, "text": d2.display_name})

        self.new_variable_type_select_options = to_js2(select_values)
        if len(select_values) > 0:
            self.new_variable_type_selected = select_values[0]["value"]
        self.new_variable_name = ""

    @vue_method
    def handle_submit(self, *args):
        pass

    @vue_method
    async def handle_new_variable(self, *args):
        try:
            var_name = self.new_variable_name
            m = re.match("^[a-zA-Z](?:\\w*[a-zA-Z0-9])?$", var_name)
            if not m:
                dialogs.alert(f'The variable name "{var_name}" is invalid')
                return

            var_type1 = self.new_variable_type_selected
            if len(var_type1) == 0:
                dialogs.alert("The variable type must be selected")
                return

            var_type2 = var_type1.split(",")
            var_type = var_type2[0]
            var_tags = var_type2[1:]

            db = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
            ex_var_names = await db.async_filter_variables("globals", var_name, [], None)
            if len(ex_var_names) > 0:
                dialogs.alert(f'The variable name "{var_name}" already exstis')
                return

            from ..plugins.variable_dialog import show_webui_browser_variable_new_dialog

            show_webui_browser_variable_new_dialog(var_name, var_type, var_tags, self.core)

        except:
            traceback.print_exc()


def register_vue_components():
    vue_register_component("pyri-globals-list", PyriGlobalsListComponent)
