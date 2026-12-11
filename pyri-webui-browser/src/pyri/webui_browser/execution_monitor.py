"""The sandbox's execution state, shared by all editors of one client: one getf_execution_state connection, and the
locations each editor highlights.

The state is a plain dict (JSON friendly, also sent to the VS Code extension):
{"seqno", "run_state" (idle, running, completed, error, stopped, paused), "procedure_name", "procedure_run_number",
"frames": [{"source_type", "source_name", "function_name", "line_number", "block_ids"}] (outermost first),
"error_message", "pause_reason", "pause_id", "debug_supported"}
"""

import asyncio
import traceback
from typing import Callable, Dict, List, Optional

RUN_STATE_NAMES = ["idle", "running", "completed", "error", "stopped", "paused"]


def _run_state_names(constants):
    try:
        return {v: k for k, v in constants["ProcedureRunStateCode"].items()}
    except Exception:
        return dict(enumerate(RUN_STATE_NAMES))


def state_to_dict(state, run_state_names=None) -> Dict:
    """A ProcedureExecutionState structure as a dict"""
    names = run_state_names or dict(enumerate(RUN_STATE_NAMES))
    frames = []
    for f in state.frames or []:
        frames.append(
            {
                "source_type": str(f.source_type),
                "source_name": str(f.source_name),
                "function_name": str(f.function_name),
                "line_number": int(f.line_number),
                "block_ids": [str(b) for b in (f.block_ids or [])],
            }
        )
    return {
        "seqno": int(state.seqno),
        "run_state": names.get(int(state.run_state), "idle"),
        "procedure_name": str(state.procedure_name),
        "procedure_run_number": int(state.procedure_run_number),
        "frames": frames,
        "error_message": str(state.error_message),
        "pause_reason": str(state.pause_reason),
        "pause_id": int(state.pause_id),
        "debug_supported": bool(state.debug_supported),
    }


def locations(state: Optional[Dict], source_type: str, source_name: str) -> Dict:
    """What an editor of one procedure or user module shows.

    Returns {"kind": None | "running" | "paused" | "error" | "stopped", "current": frame or None, "callers": [frames],
    "message": error message, "current_index": the index of current in the state's frames (for
    debug.getf_frame_variables), or -1}. current is the innermost frame of this source (the line or block running now, or where
    the error or stop happened); callers are its outer frames on the stack (recursion, or calls through other
    procedures and modules), where the source called out."""
    ret = {"kind": None, "current": None, "callers": [], "message": "", "current_index": -1}
    if not state:
        return ret
    kind = state.get("run_state")
    if kind not in ("running", "paused", "error", "stopped"):
        return ret
    mine = [
        (i, f)
        for i, f in enumerate(state.get("frames", []))
        if f["source_type"] == source_type and f["source_name"] == source_name
    ]
    if not mine:
        return ret
    ret["kind"] = kind
    ret["current_index"], ret["current"] = mine[-1]
    ret["callers"] = [f for _, f in mine[:-1]]
    if kind == "error":
        ret["message"] = state.get("error_message", "")
    return ret


class SandboxExecutionMonitor:
    """Follows the sandbox's execution state and calls the listeners with it (a dict, see the module doc) whenever it
    changes. It connects on the first listener."""

    def __init__(self, core):
        self._core = core
        self._listeners: List[Callable[[Dict], None]] = []
        self._state: Optional[Dict] = None
        self._task = None

    @property
    def state(self) -> Optional[Dict]:
        return self._state

    def add_listener(self, listener: Callable[[Dict], None]):
        """Call listener(state) on each change, and now if the state is known"""
        self._listeners.append(listener)
        if self._task is None:
            self._task = self._core.create_task(self._run())
        if self._state is not None:
            self._call(listener, self._state)

    def remove_listener(self, listener):
        try:
            self._listeners.remove(listener)
        except ValueError:
            pass

    @staticmethod
    def locations(state, source_type, source_name):
        return locations(state, source_type, source_name)

    def _call(self, listener, state):
        try:
            listener(state)
        except Exception:
            traceback.print_exc()

    def _set_state(self, state):
        self._state = state
        for listener in list(self._listeners):
            self._call(listener, state)

    def _get_run_state_names(self, sandbox):
        from RobotRaconteur.Client import RRN

        return _run_state_names(RRN.GetConstants("tech.pyri.sandbox", sandbox))

    def _get_sandbox(self):
        return self._core.device_manager.get_device_subscription("sandbox").GetDefaultClient()

    async def _run(self):
        from RobotRaconteur.Client import RR

        while True:
            try:
                sandbox = self._get_sandbox()
            except RR.ConnectionException:
                await asyncio.sleep(2)  # The sandbox is not connected yet
                continue
            except Exception:
                traceback.print_exc()
                await asyncio.sleep(2)
                continue
            if not hasattr(sandbox, "async_getf_execution_state"):
                # An older sandbox: no execution state
                await asyncio.sleep(30)
                continue
            try:
                names = self._get_run_state_names(sandbox)
                gen = await sandbox.async_getf_execution_state(None)
                try:
                    while True:
                        state = await gen.AsyncNext(None, None)
                        d = state_to_dict(state, names)
                        if self._state is None or d != self._state:
                            self._set_state(d)
                except RR.StopIterationException:
                    continue
            except Exception:
                traceback.print_exc()
                await asyncio.sleep(1)
