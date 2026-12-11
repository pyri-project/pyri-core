"""The minimal debug controls of the procedure editors: a paused banner with Continue and Stop, one Step button, and a
read-only view of the editor's own frame's variables. Full debugging (breakpoints, step into and out, the call stack)
is in the VS Code extension.

ProcedureDebugMixin is a base of the Python and Blockly editor components. Each component puts DEBUG_TOOLBAR_HTML
next to its Run and Stop All buttons and DEBUG_PANE_HTML above its editor frame, and calls debug_update from its
execution state listener."""

import importlib.resources
import traceback

from ..pyri_vue import vue_data, vue_method
from ..util import to_js2
from .. import dialogs
from .procedure_util import do_stop_all, run_procedure

DEBUG_PANE_HTML = (
    importlib.resources.files(__package__).joinpath("procedure_debug_pane.html").read_text(encoding="utf-8")
)

DEBUG_TOOLBAR_HTML = """<b-button v-if="debug_supported" class="pyri-debug-step" variant="info" @click="debug_step"
    :title="debug_step_title"><i class="fas fa-shoe-prints"></i> Step</b-button>"""

# Pause reasons that only the VS Code debugger causes: the WebUI sets no breakpoints and no exception filters
_DEBUGGER_PAUSE_REASONS = ("breakpoint", "exception")

_STEP_TITLES = {
    "idle": "Run this procedure, paused before its first statement",
    "running": "Pause at the next statement",
    "paused": "Run to the next statement (calls are stepped over)",
}


def frame_location_text(frame):
    """Where a frame is, for the paused banner"""
    if frame["source_type"] == "user_module":
        return f"{frame['source_name']}.{frame['function_name']}:{frame['line_number']}"
    if frame["block_ids"]:
        return frame["source_name"]  # A Blockly procedure: its line numbers are the generated code's
    return f"{frame['source_name']}:{frame['line_number']}"


class ProcedureDebugMixin:
    debug_supported = vue_data(False)
    debug_run_state = vue_data("idle")
    debug_paused_text = vue_data("")
    debug_by_debugger = vue_data(False)
    debug_step_title = vue_data(_STEP_TITLES["idle"])
    # Flat rows of the variables tree: {key, depth, name, type_name, value, expandable, expanded, path}
    debug_variables = vue_data(lambda: [])
    debug_variables_message = vue_data("")
    debug_variables_open = vue_data(True)

    def _debug_init(self):
        self._debug_frame_key = None  # (pause_id, frame index) of the variables shown
        self._debug_rows = []  # The rows of debug_variables

    def _get_sandbox(self):
        return self.core.device_manager.get_device_subscription("sandbox").GetDefaultClient()

    async def _get_debug(self):
        return await self._get_sandbox().async_get_debug(None)

    def debug_update(self, state, loc):
        """Called with each execution state and this editor's locations() in it"""
        run_state = state.get("run_state", "idle") if state else "idle"
        self.debug_supported = bool(state and state.get("debug_supported"))
        self.debug_run_state = run_state if run_state in ("running", "paused") else "idle"
        self.debug_step_title = _STEP_TITLES[self.debug_run_state]
        if run_state != "paused" or not state.get("frames"):
            self.debug_paused_text = ""
            self.debug_by_debugger = False
            self._debug_clear_variables("")
            return
        self.debug_paused_text = frame_location_text(state["frames"][-1])
        self.debug_by_debugger = state.get("pause_reason") in _DEBUGGER_PAUSE_REASONS
        if loc["current_index"] < 0:
            self._debug_clear_variables("This procedure is not on the call stack")
            return
        key = (state["pause_id"], loc["current_index"])
        if key != self._debug_frame_key:
            self._debug_frame_key = key
            self.core.create_task(self._debug_load_variables(key))

    def _debug_set_rows(self, rows):
        self._debug_rows = rows
        self.debug_variables = to_js2(rows)

    def _debug_clear_variables(self, message):
        self._debug_frame_key = None
        self._debug_set_rows([])
        self.debug_variables_message = message

    async def _get_frame_variables(self, key, path):
        debug = await self._get_debug()
        ret = await debug.async_getf_frame_variables(key[0], key[1], path, None)
        return [
            {
                "name": str(v.name),
                "display_name": str(v.display_name),
                "type_name": str(v.type_name),
                "value": str(v.value),
                "expandable": bool(v.expandable),
                "path": str(v.path),
            }
            for v in ret
        ]

    @staticmethod
    def _rows(variables, depth):
        return [
            {
                "key": v["path"],
                "depth": depth,
                "name": v["display_name"] or v["name"],
                "type_name": v["type_name"],
                "value": v["value"],
                "expandable": v["expandable"],
                "expanded": False,
                "path": v["path"],
            }
            for v in variables
        ]

    async def _debug_load_variables(self, key):
        try:
            variables = await self._get_frame_variables(key, "locals")
        except Exception as e:
            if key == self._debug_frame_key:
                self._debug_set_rows([])
                self.debug_variables_message = f"Variables not available: {e}"
            return
        if key != self._debug_frame_key:
            return  # The run moved on
        self._debug_set_rows(self._rows(variables, 0))
        self.debug_variables_message = "" if variables else "No variables"

    @vue_method
    async def debug_toggle_variable(self, index):
        key = self._debug_frame_key
        rows = [dict(r) for r in self._debug_rows]
        index = int(index)
        row = rows[index]
        if not row["expandable"]:
            return
        if row["expanded"]:
            # Collapse: drop the rows below it
            end = index + 1
            while end < len(rows) and rows[end]["depth"] > row["depth"]:
                end += 1
            row["expanded"] = False
            self._debug_set_rows(rows[: index + 1] + rows[end:])
            return
        try:
            children = await self._get_frame_variables(key, row["path"])
        except Exception as e:
            children = [
                {
                    "name": "",
                    "display_name": "",
                    "type_name": "",
                    "value": f"not available: {e}",
                    "expandable": False,
                    "path": row["path"] + "/!",
                }
            ]
        if (
            key != self._debug_frame_key
            or index >= len(self._debug_rows)
            or rows[index]["path"] != self._debug_rows[index]["path"]
        ):
            return  # The run or the rows changed meanwhile
        rows = [dict(r) for r in self._debug_rows]
        row = rows[index]
        if row["expanded"]:
            return
        row["expanded"] = True
        self._debug_set_rows(rows[: index + 1] + self._rows(children, row["depth"] + 1) + rows[index + 1 :])

    @vue_method
    def debug_toggle_variables_pane(self, evt=None):
        self.debug_variables_open = not self.debug_variables_open

    async def _debug_call(self, what, call):
        try:
            debug = await self._get_debug()
            await call(debug)
        except Exception:
            dialogs.alert(f"{what} failed:\n\n{traceback.format_exc()}")

    async def _debug_step(self):
        state = self.debug_run_state
        if state == "paused":
            await self._debug_call("Step", lambda d: d.async_step(0, None))  # DebugStepKind.over
        elif state == "running":
            await self._debug_call("Pause", lambda d: d.async_pause(None))
        else:
            if not await self._modified.save_first(f"Procedure {self._procedure_name}", lambda: self.save(None)):
                return
            await run_procedure(self.core.device_manager, self._procedure_name, self, stepping=True)

    @vue_method
    def debug_step(self, evt=None):
        self.core.create_task(self._debug_step())

    @vue_method
    def debug_continue(self, evt=None):
        self.core.create_task(self._debug_call("Continue", lambda d: d.async_resume(None)))

    @vue_method
    def debug_stop(self, evt=None):
        do_stop_all(self.core, self.core.device_manager)
