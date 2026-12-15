from typing import List, Dict, Callable, Any, Union, Tuple
import importlib.resources
import js
import traceback

from ..util import to_js2
from .. import dialogs, name_items, name_sources
from ..save_shortcut import SaveShortcut
from ..modified_tracker import ModifiedTracker
from pyodide.ffi import create_proxy

from ..pyri_vue import PyriVue, VueComponent, vue_register_component, vue_data, vue_method, vue_prop
from RobotRaconteur.Client import *
from RobotRaconteurCompanion.Util.UuidUtil import UuidUtil
from .procedure_util import do_stop_all, run_procedure
from .procedure_debug import ProcedureDebugMixin, DEBUG_PANE_HTML, DEBUG_TOOLBAR_HTML
import io
import json
import asyncio


@VueComponent
class PyriEditorComponent(ProcedureDebugMixin, PyriVue):
    vue_template = (
        importlib.resources.files(__package__)
        .joinpath("procedure_pyri_component.html")
        .read_text(encoding="utf-8")
        .replace("<!--pyri-debug-toolbar-->", DEBUG_TOOLBAR_HTML)
        .replace("<!--pyri-debug-pane-->", DEBUG_PANE_HTML)
    )

    procedure_name = vue_prop()

    component_info = vue_prop()

    insert_function_selected = vue_data()
    insert_function_options = vue_data(lambda: [])
    insert_function_selected_doc = vue_data("")
    # "functions" (sandbox functions) or "procedures" (stored and user module procedures)
    insert_function_mode = vue_data("functions")
    # List the functions or procedures by name, instead of in the order they are declared
    insert_function_sorted = vue_data(False)
    # Words typed in the dialog's filter box: only the items whose name or signature contains all of them are listed
    insert_function_filter = vue_data("")

    def __init__(self):
        super().__init__()
        self._save_shortcut = SaveShortcut(self, lambda: self.save(None))
        self._modified = ModifiedTracker(self, lambda: str(self._get_iframe().getValue()))
        self._content_changed_proxy = create_proxy(lambda *args: self._modified.update())
        self._content_changed_listener = None
        self._execution_listener = None
        self._debug_init()

    def _execution_state_changed(self, state):
        """Highlight the running line of this procedure"""
        loc = self.core.execution_monitor.locations(state, "procedure", self._procedure_name)
        self.debug_update(state, loc)
        highlight = None
        if loc["kind"] is not None:
            highlight = {
                "kind": loc["kind"],
                "current": loc["current"]["line_number"],
                "callers": [f["line_number"] for f in loc["callers"]],
                "message": loc["message"],
            }
        try:
            self._get_iframe().setExecutionHighlight(json.dumps(highlight) if highlight else None)
        except Exception:
            pass  # The frame is gone or reloading

    def _remove_execution_listener(self):
        if self._execution_listener is not None:
            self.core.execution_monitor.remove_listener(self._execution_listener)
            self._execution_listener = None

    def _dispose_content_changed_listener(self):
        if self._content_changed_listener is not None:
            try:
                self._content_changed_listener.dispose()
            except Exception:
                pass  # The frame may be gone
            self._content_changed_listener = None

    def before_destroy(self):
        super().before_destroy()
        self._save_shortcut.destroy()
        self._remove_execution_listener()
        self._dispose_content_changed_listener()
        self._content_changed_proxy.destroy()

    @vue_method
    async def iframe_load(self, *args):
        try:
            print("iframe_loaded")
            if self.procedure_name:
                self._procedure_name = self.procedure_name
            else:
                self._procedure_name = self.component_info.procedure_name

            variable_manager = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()

            procedure_src = await variable_manager.async_getf_variable_value("procedure", self._procedure_name, None)

            iframe = self.refs.procedure_pyri_iframe.contentWindow
            # Ctrl+S in the editor frame saves the procedure, instead of opening the browser's save dialog
            self._save_shortcut.attach(iframe)

            delay_count = 0
            while not iframe.editorReady():
                delay_count += 1
                assert delay_count < 100
                await asyncio.sleep(0.1)

            iframe.setValue(procedure_src.data)
            self._modified.mark_saved()
            # Each edit updates the tab's unsaved-changes mark
            self._dispose_content_changed_listener()
            self._content_changed_listener = iframe.editor.onDidChangeModelContent(self._content_changed_proxy)
            # Highlight the running line
            self._remove_execution_listener()
            self._execution_listener = self._execution_state_changed
            self.core.execution_monitor.add_listener(self._execution_listener)
        except:
            traceback.print_exc()

    @vue_method
    async def save(self, evt):
        """Save the procedure. Returns True when it saved"""
        iframe = self.refs.procedure_pyri_iframe.contentWindow

        pyri_src = str(iframe.getValue())

        try:
            variable_manager = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
            await variable_manager.async_setf_variable_value(
                "procedure", self._procedure_name, RR.VarValue(pyri_src, "string"), None
            )
        except:
            dialogs.alert(f"Save procedure {self._procedure_name} failed:\n\n{traceback.format_exc()}")
            return False
        self._modified.mark_saved(pyri_src)
        return True

    async def _run(self):
        if not await self._modified.save_first(f"Procedure {self._procedure_name}", lambda: self.save(None)):
            return
        await run_procedure(self.core.device_manager, self._procedure_name, self)

    @vue_method
    def run(self, evt):
        self.core.create_task(self._run())

    @vue_method
    def stop_all(self, evt):
        do_stop_all(self.core, self.core.device_manager)

    def _get_iframe(self):
        iframe = self.refs.procedure_pyri_iframe.contentWindow
        return iframe

    @vue_method
    def cursor_left(self, evt):
        self._get_iframe().cursorLeft()

    @vue_method
    def cursor_right(self, evt):
        self._get_iframe().cursorRight()

    @vue_method
    def cursor_up(self, evt):
        self._get_iframe().cursorUp()

    @vue_method
    def cursor_down(self, evt):
        self._get_iframe().cursorDown()

    @vue_method
    def cursor_home(self, evt):
        self._get_iframe().home()

    @vue_method
    def cursor_end(self, evt):
        self._get_iframe().end()

    @vue_method
    def cursor_outdent(self, evt):
        self._get_iframe().outdentLines()

    @vue_method
    def cursor_indent(self, evt):
        self._get_iframe().indentLines()

    @vue_method
    def move_line_up(self, evt):
        self._get_iframe().moveLineUp()

    @vue_method
    def move_line_down(self, evt):
        self._get_iframe().moveLineDown()

    @vue_method
    def editor_newline(self, evt):
        self._get_iframe().newline()

    @vue_method
    def editor_select_more(self, evt):
        self._get_iframe().selectMore()

    @vue_method
    def editor_select_less(self, evt):
        self._get_iframe().selectLess()

    @vue_method
    def editor_delete_left(self, evt):
        self._get_iframe().deleteLeft()

    @vue_method
    def editor_delete_right(self, evt):
        self._get_iframe().deleteRight()

    @vue_method
    def editor_delete_line(self, evt):
        self._get_iframe().deleteLine()

    @vue_method
    def editor_find(self, evt):
        self._get_iframe().find()

    @vue_method
    def editor_replace(self, evt):
        self._get_iframe().replace()

    @vue_method
    def editor_gotoline(self, evt):
        self._get_iframe().gotoline()

    @vue_method
    def editor_undo(self, evt):
        self._get_iframe().undo()

    @vue_method
    def editor_redo(self, evt):
        self._get_iframe().redo()

    @vue_method
    def editor_comment_line(self, evt):
        self._get_iframe().commentLine()

    @vue_method
    def editor_remove_comment_line(self, evt):
        self._get_iframe().removeCommentLine()

    @vue_method
    async def insert_function(self, evt):
        try:
            await self._load_insert_items()
            # By its ref: the modal of each open PyRI editor has the same id, and $bvModal.show(id) shows them all
            self.refs.insert_function_modal.show()
        except Exception:
            dialogs.alert(f"Insert function failed:\n\n{traceback.format_exc()}")

    @vue_method
    async def set_insert_function_mode(self, mode):
        data = getattr(self.vue, "$data")
        if data.insert_function_mode == mode:
            return
        data.insert_function_mode = mode
        data.insert_function_selected = None
        data.insert_function_selected_doc = ""
        try:
            await self._load_insert_items()
        except Exception:
            dialogs.alert(f"Loading the {mode} failed:\n\n{traceback.format_exc()}")

    async def _fetch_json(self, url):
        res = await js.fetch(url, {"cache": "no-store"})
        if not res.ok:
            raise Exception(f"{url}: HTTP {res.status}")
        return json.loads(io.TextIOWrapper(io.BytesIO((await res.arrayBuffer()).to_py()), encoding="utf-8").read())

    async def _load_insert_items(self):
        """Fill the list of the Insert Function dialog for its mode. Each item has the text shown, the docstring and
        the text inserted."""
        data = getattr(self.vue, "$data")
        items = {}
        if data.insert_function_mode == "procedures":
            for p in await self._fetch_json("/sandbox_functions/procedures.json"):
                if p["name"] == self._procedure_name:
                    continue  # Calling itself only recurses
                items[p["name"]] = {
                    "text": procedure_signature(p),
                    "docstring": p.get("doc") or p.get("error") or "",
                    "insert": procedure_call_text(p),
                }
        else:
            for v in (await self._fetch_json("/sandbox_functions/all_functions.json"))["all_functions"]:
                items[v["name"]] = {
                    "text": v["full_signature"],
                    "docstring": v["docstring"] or "",
                    "insert": v["full_signature"],
                }
        self.insert_items = items
        self._set_insert_options()

    def _set_insert_options(self):
        data = getattr(self.vue, "$data")
        names = list(self.insert_items)
        if data.insert_function_sorted:
            names.sort(key=lambda n: (n.lower(), n))
        names = filter_insert_names(self.insert_items, names, data.insert_function_filter)
        if data.insert_function_selected is not None and data.insert_function_selected not in names:
            data.insert_function_selected = None
            data.insert_function_selected_doc = ""
        data.insert_function_options = to_js2([{"value": n, "text": self.insert_items[n]["text"]} for n in names])

    @vue_method
    def insert_function_filter_changed(self, value=None):
        try:
            self._set_insert_options()
        except Exception:
            traceback.print_exc()

    @vue_method
    def clear_insert_function_filter(self, evt=None):
        try:
            getattr(self.vue, "$data").insert_function_filter = ""
            self._set_insert_options()
            self.refs.insert_function_filter.focus()
        except Exception:
            traceback.print_exc()

    @vue_method
    def insert_function_shown(self, *args):
        try:
            self.refs.insert_function_filter.focus()
        except Exception:
            traceback.print_exc()

    @vue_method
    def toggle_insert_function_sorted(self, evt=None):
        data = getattr(self.vue, "$data")
        data.insert_function_sorted = not data.insert_function_sorted
        try:
            self._set_insert_options()
        except Exception:
            traceback.print_exc()

    @vue_method
    def insert_function_selected_changed(self, value):
        if value is None:
            return

        try:
            v = self.insert_items[value]
            getattr(self.vue, "$data").insert_function_selected_doc = v["docstring"]
        except Exception:
            traceback.print_exc()

    @vue_method
    def insert_function_ok(self, evt):
        try:
            value = getattr(self.vue, "$data").insert_function_selected
            if value is None:
                return
            self._get_iframe().insertText(self.insert_items[value]["insert"])
        except Exception:
            traceback.print_exc()

    @vue_method
    async def insert_global(self, evt=None):
        try:
            name = await name_sources.pick(self.core, "global", title="Global variable to use")
            if name is None:
                return
            db = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
            info = None
            try:
                info = await db.async_getf_variable_info("globals", name, None)
            except Exception:
                pass  # A new name: only the snippets that don't need the variable
            kinds = [(k, text) for k, text in name_items.GLOBAL_SNIPPET_KINDS if k != "add" or name_items.can_add(info)]
            values = await dialogs.form(
                f"Insert code for global variable '{name}'",
                [{"name": "kind", "label": "Insert", "type": "select", "options": kinds, "value": "get"}],
            )
            if values is None:
                return
            value = None
            if values["kind"] == "add":
                value = (await db.async_getf_variable_value("globals", name, None)).data
            self._get_iframe().insertText(name_items.global_snippet(values["kind"], name, info, value))
        except Exception:
            dialogs.alert(f"Insert global failed:\n\n{traceback.format_exc()}")

    @vue_method
    async def insert_device(self, evt=None):
        try:
            name = await name_sources.pick(self.core, "device", title="Device name to insert", allow_new=False)
            if name is not None:
                self._get_iframe().insertText(name_items.quote(name))
        except Exception:
            dialogs.alert(f"Insert device failed:\n\n{traceback.format_exc()}")

    @vue_method
    def insert_function_hidden(self, *args):
        getattr(self.vue, "$data").insert_function_selected_doc = ""
        getattr(self.vue, "$data").insert_function_selected = None
        getattr(self.vue, "$data").insert_function_filter = ""


def filter_insert_names(items, names, text):
    """The names whose name or shown text contains every whitespace-separated word of text, ignoring case"""
    words = (text or "").lower().split()
    if not words:
        return names
    return [n for n in names if all(w in n.lower() or w in items[n]["text"].lower() for w in words)]


def procedure_signature(p):
    """The signature shown for a procedure: name(a: int, b: str = 'x')"""
    params = []
    for a in p["parameters"]:
        t = a["name"] if a.get("type", "any") == "any" else f"{a['name']}: {a['type']}"
        if "default" in a:
            t += f" = {a['default']!r}"
        params.append(t)
    return f"{p['name']}({', '.join(params)})"


def procedure_call_text(p):
    """The call inserted for a procedure: name(a, b), with positional arguments (PyRI has no named arguments).
    Stored procedures are called by name, user module procedures as module.name."""
    return f"{p['name']}({', '.join(a['name'] for a in p['parameters'])})"


def register_vue_components():
    vue_register_component("pyri-editor", PyriEditorComponent)


async def open_pyri_editor_panel(core, procedure_name, parent_panel_id="root"):

    # A subclass of PyriWebUIBrowser may open procedures in its own editor
    if await core.open_procedure(procedure_name, "pyri"):
        return

    from ..golden_layout import PyriGoldenLayoutPanelConfig

    pyri_panel_config = PyriGoldenLayoutPanelConfig(
        component_type="pyri-editor",
        panel_id=f"procedure_pyri_{procedure_name}",
        panel_title=procedure_name,
        closeable=True,
        component_info={"procedure_name": procedure_name},
    )

    await core.layout.add_panel(pyri_panel_config, parent_panel_id)
