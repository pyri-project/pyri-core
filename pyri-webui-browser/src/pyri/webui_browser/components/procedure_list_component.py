from pyri.webui_browser import dialogs
import importlib.resources
from RobotRaconteur.Client import *
from .. import util
from ..util import to_js2
import js
import traceback

from ..pyri_vue import PyriVue, VueComponent, vue_register_component, vue_data, vue_method
from ..variable_changes import VariableChangeWatcher
from .procedure_util import (
    run_procedure,
    stop_all_procedure,
    new_blockly_procedure,
    do_stop_all,
    get_module_procedures,
)
import json
from pyri.util.procedures import check_procedure_name, rename_procedure_function
from pyri.util.variable_storage import new_variable_definition
from ..variable_tags_ui import (
    BUNDLE_ACTIONS_HTML,
    bundle_cell,
    bundle_row,
    delete_bundle_dialog,
    edit_variable_tags,
    load_tag_styles,
)
from ..variable_rows import BundleEntry, build_entries


@VueComponent
class PyriProcedureListComponent(PyriVue):
    vue_template = (
        importlib.resources.files(__package__).joinpath("procedure_list_component.html").read_text(encoding="utf-8")
    )

    vue_components = {"BootstrapTable": js.window.BootstrapTable}

    procedures = vue_data(lambda: [])

    procedures_columns = vue_data(
        lambda vue: [
            {"field": "select", "checkbox": True},
            {"field": "procedure_name", "title": "Name"},
            {
                "field": "bundle",
                "title": "Bundle",
                "formatter": bundle_cell,
                "events": {
                    "click .pyri-bundle-twistie": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.bundle_toggle(row.procedure_name); })",
                    )(vue),
                },
            },
            {"field": "procedure_type", "title": "Type"},
            {"field": "docstring", "title": "Docstring"},
            {"field": "tags", "title": "Tags", "escape": False},
            {"field": "modified", "title": "Modified"},
            {
                "field": "actions",
                "title": "Actions",
                "searchable": False,
                "formatter": lambda a, row, c, d: (
                    BUNDLE_ACTIONS_HTML
                    if row.row_kind == "bundle"
                    else """<a class="procedure_list_play" title="Run Procedure"><i class="fas fa-2x fa-play"></i></a>"""
                    if row.row_kind == "module"
                    else (
                        """<a class="procedure_list_play" title="Run Procedure"><i class="fas fa-2x fa-play"></i></a>&nbsp;
                                                <a class="procedure_list_open" title="Open Procedure"><i class="fas fa-2x fa-folder-open"></i></a>&nbsp;
                                                <a class="procedure_list_copy" title="Copy Procedure"><i class="fas fa-2x fa-copy"></i></a>&nbsp;
                                                <a class="procedure_list_tags" title="Edit Tags"><i class="fas fa-2x fa-tags"></i></a>&nbsp;
                                                <a class="procedure_list_info" title="Procedure Info"><i class="fas fa-2x fa-info-circle"></i></a>&nbsp;
                                                <a class="procedure_list_remove" title="Delete Procedure"><i class="fas fa-2x fa-trash"></i></a>"""
                    )
                ),
                "events": {
                    "click .pyri_bundle_toggle": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.bundle_toggle(row.procedure_name); })",
                    )(vue),
                    "click .pyri_bundle_delete": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.bundle_delete(row.procedure_name); })",
                    )(vue),
                    "click .procedure_list_play": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.procedure_run(row.procedure_name); })",
                    )(vue),
                    "click .procedure_list_open": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.procedure_open(row.procedure_name); })",
                    )(vue),
                    "click .procedure_list_copy": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.procedure_copy(row.procedure_name); })",
                    )(vue),
                    "click .procedure_list_tags": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.procedure_tags(row.procedure_name); })",
                    )(vue),
                    "click .procedure_list_info": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.procedure_info(row.procedure_name); })",
                    )(vue),
                    "click .procedure_list_remove": js.Function.new(
                        "vue_this",
                        "return (function (e, value, row, d) { vue_this.procedure_delete(row.procedure_name); })",
                    )(vue),
                },
            },
        ]
    )

    procedures_list_options = vue_data(
        lambda: {
            "search": True,
            "showColumns": False,
            "showToggle": True,
            "showSearchClearButton": True,
            "showRefresh": False,
            "cardView": True,
            "toolbar": "#procedure_list_toolbar",
        }
    )

    show_quiet = vue_data(lambda: False)

    def __init__(self):
        super().__init__()
        self._variable_changes = None
        self._infos = []
        self._module_procedures = []
        self._styles = None
        self._expanded = set()

    def core_ready(self):
        super().core_ready()
        # Keep the table up to date with changes from anywhere, such as another WebUI or the VS Code extension
        self._variable_changes = VariableChangeWatcher(
            self.core,
            '{"$or": [{"device": "procedure", "tags": {"$in": ["procedure:pyri", "procedure:blockly"]}}, '
            '{"device": "user_module"}]}',
            self.refresh_procedure_table,
        )
        self._variable_changes.start()

    def before_destroy(self):
        super().before_destroy()
        if self._variable_changes is not None:
            self._variable_changes.stop()
            self._variable_changes = None

    @vue_method
    def procedure_run(self, name):
        self.core.create_task(run_procedure(self.core.device_manager, name, self))

    @vue_method
    async def procedure_open(self, name):
        try:
            var_storage = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
            tags = await var_storage.async_getf_variable_tags("procedure", name, None)
            if "procedure:pyri" in tags:
                from .procedure_pyri_component import open_pyri_editor_panel

                await open_pyri_editor_panel(self.core, name)
            elif "procedure:blockly" in tags:
                from .procedure_blockly_component import open_blockly_editor_panel

                await open_blockly_editor_panel(self.core, name)
            else:
                raise RR.InvalidArgumentException("Procedure is not a Blockly or PyRI procedure!")
        except:
            dialogs.alert(f"Open procedure failed:\n\n{traceback.format_exc()}")

    @vue_method
    async def procedure_copy(self, name):
        copy_name = await dialogs.prompt("Procedure copy name", f"{name}_copy")
        if not copy_name:
            return
        try:
            check_procedure_name(copy_name)
        except ValueError as e:
            await dialogs.alert(str(e))
            return
        try:
            var_storage = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
            var_consts = RRN.GetConstants("tech.pyri.variable_storage", var_storage)
            variable_persistence = var_consts["VariablePersistence"]
            procedure = await var_storage.async_getf_variable_value("procedure", name, None)
            tags = await var_storage.async_getf_variable_tags("procedure", name, None)
            doc = await var_storage.async_getf_variable_doc("procedure", name, None)
            # The sandbox runs the function named after the procedure: the copy's function gets the copy's name
            src = rename_procedure_function(procedure.data, list(tags or []), name, copy_name)
            await var_storage.async_add_variable3(
                new_variable_definition(
                    RRN,
                    var_storage,
                    "procedure",
                    copy_name,
                    "string",
                    RR.VarValue(src, "string"),
                    tags,
                    persistence=variable_persistence["const"],
                    doc=doc,
                ),
                False,
                None,
            )
        except:
            traceback.print_exc()

    @vue_method
    async def procedure_tags(self, name):
        try:
            await edit_variable_tags(self.core, "procedure", name)
        except Exception:
            traceback.print_exc()

    @vue_method
    def procedure_info(self, name):
        dialogs.alert(f"Procedure info: {name}")

    @vue_method
    async def procedure_delete(self, name):
        if not await dialogs.confirm(f"Delete procedure: {name}?"):
            return

        try:
            var_storage = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
            await var_storage.async_delete_variable("procedure", name, None)
        except:
            traceback.print_exc()

    @vue_method
    async def procedure_delete_selected(self, *args):
        b_procedure_table = self.refs.procedures_list
        selections = b_procedure_table.getSelections()
        names = []
        count = len(selections)
        for i in range(count):
            t = selections[i]
            if t.row_kind in ("bundle", "module"):
                continue
            if t.procedure_name not in names:
                names.append(t.procedure_name)

        if len(names) == 0:
            return

        dev_names_text = ", ".join(names)
        ret = await dialogs.confirm(f"Delete procedures {dev_names_text}?")
        if not ret:
            return

        try:
            var_storage = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
            for name in names:
                await var_storage.async_delete_variable("procedure", name, None)
        except:
            traceback.print_exc()

    @vue_method
    async def refresh_procedure_table(self, *args):
        try:
            db = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
            self._styles = await load_tag_styles(self.core, db)
            self._infos = list(
                await db.async_query_variables_info(
                    '{"device": "procedure", "tags": {"$in": ["procedure:pyri", "procedure:blockly"]}}', None
                )
            )
            self._module_procedures = await get_module_procedures(self.core.device_manager)
            self.show_rows()
        except:
            traceback.print_exc()

    @vue_method
    def show_rows(self, *args):
        styles = self._styles
        if styles is None:
            return
        procedures = []
        for e in build_entries(self._infos, bool(self.show_quiet), self._expanded, styles.is_bundle_attribute):
            if isinstance(e, BundleEntry):
                row = bundle_row(e, styles, "procedure_name")
                row["procedure_type"] = "Bundle"
                procedures.append(row)
                continue
            info = e.info
            tags = list(info.tags)
            procedure_info = {
                "row_kind": "variable",
                "procedure_name": info.name,
                "bundle": f"↳ {e.member_of}" + (f" [{e.key}]" if e.key else "") if e.member_of else "",
                "docstring": info.doc,
                "tags": styles.tags_html(t for t in tags if not t.startswith("procedure:")),
                "modified": "",
                "procedure_type": "Unknown",
            }
            if "procedure:blockly" in tags:
                procedure_info["procedure_type"] = "Blockly"
            elif "procedure:pyri" in tags:
                procedure_info["procedure_type"] = "PyRI"
            procedures.append(procedure_info)
        # User module procedures: run here, edited in VS Code
        for p in self._module_procedures:
            procedures.append(
                {
                    "row_kind": "module",
                    "procedure_name": p["name"],
                    "bundle": "",
                    "docstring": (p.get("doc") or "").split("\n")[0],
                    "tags": "",
                    "modified": "",
                    "procedure_type": "User module",
                }
            )
        self.procedures = to_js2(procedures)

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
            await delete_bundle_dialog(self.core, "procedure", bundle)
        except Exception:
            traceback.print_exc()

    @vue_method
    async def new_blockly_procedure(self, *args):
        try:
            procedure_name = await dialogs.prompt("New procedure name")
            procedure_json = json.dumps(new_blockly_procedure(procedure_name, ""))
            variable_manager = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()

            var_consts = RRN.GetConstants("tech.pyri.variable_storage", variable_manager)
            variable_persistence = var_consts["VariablePersistence"]

            await variable_manager.async_add_variable3(
                new_variable_definition(
                    RRN,
                    variable_manager,
                    "procedure",
                    procedure_name,
                    "string",
                    RR.VarValue(procedure_json, "string"),
                    ["procedure:blockly"],
                    persistence=variable_persistence["const"],
                    doc="User defined procedure",
                ),
                False,
                None,
            )

            from .procedure_blockly_component import open_blockly_editor_panel

            await open_blockly_editor_panel(self.core, procedure_name)

        except:
            traceback.print_exc()

    @vue_method
    async def new_pyri_procedure(self, *args):
        try:
            procedure_name = await dialogs.prompt("New procedure name")
            pyri_src = f"def {procedure_name}():\n    pass"
            variable_manager = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()

            var_consts = RRN.GetConstants("tech.pyri.variable_storage", variable_manager)
            variable_persistence = var_consts["VariablePersistence"]

            await variable_manager.async_add_variable3(
                new_variable_definition(
                    RRN,
                    variable_manager,
                    "procedure",
                    procedure_name,
                    "string",
                    RR.VarValue(pyri_src, "string"),
                    ["procedure:pyri"],
                    persistence=variable_persistence["const"],
                    doc="User defined procedure",
                ),
                False,
                None,
            )

            from .procedure_pyri_component import open_pyri_editor_panel

            await open_pyri_editor_panel(self.core, procedure_name)

        except:
            traceback.print_exc()

    @vue_method
    def stop_all(self, evt):
        do_stop_all(self.core, self.core.device_manager)


def register_vue_components():
    vue_register_component("pyri-procedure-list", PyriProcedureListComponent)
