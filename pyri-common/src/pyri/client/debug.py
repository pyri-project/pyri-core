"""Debugging procedures in the sandbox (Python 3.12+ sandboxes): where a run is, breakpoints, pause, continue and step,
and the variables of a paused frame. The sandbox's PyriSandboxDebug object does it; this module waits for each action
to take effect, and names Blockly blocks by their place in the tree a checkout has (body[1].DO[0].text_print)."""

import json
import threading
import time
import uuid
from typing import Dict, List, Optional, Protocol, Sequence

from .connection import call_rr
from .errors import Conflict, InvalidArgument, NotFound, PyriError, ServiceUnavailable, VariableNotFound

__all__ = ["Debugger", "RRDebugger", "DebugTools", "DEFAULT_WAIT", "STEP_KINDS", "EXCEPTION_FILTERS", "SOURCE_TYPES"]

RUN_STATES = ("idle", "running", "completed", "error", "stopped", "paused")
STEP_KINDS = ("over", "into", "out")
EXCEPTION_FILTERS = ("uncaught", "raised")
SOURCE_TYPES = ("procedure", "user_module")
# The sandbox forgets a client's breakpoints 30 s after its last call
KEEPALIVE_SECONDS = 10.0
# How long an action waits for the procedure to pause or end, by default
DEFAULT_WAIT = 5.0
POLL_SECONDS = 0.05


class Debugger(Protocol):
    def execution_state(self) -> dict:
        """getf_execution_state's current state: run_state by name, frames as dicts"""
        ...

    def start_stepping(self, name: str, params: Sequence[str]) -> int:
        """Run a procedure paused before its first line or block. Returns its run number"""
        ...

    def run_result(self, run_number: int) -> Optional[dict]:
        """A stepping run's end: {status (success or failed), result_code, printed, error}, or None while it runs"""
        ...

    def pause(self) -> None: ...

    def resume(self) -> None: ...

    def step(self, kind: str) -> None: ...

    def set_breakpoints(
        self, source_type: str, source_name: str, lines: List[int], block_ids: List[str]
    ) -> List[int]: ...

    def set_exception_breakpoints(self, filters: List[str]) -> None: ...

    def clear_breakpoints(self) -> None: ...

    def frame_variables(self, pause_id: int, frame_index: int, path: str) -> List[dict]: ...


def _frame(f) -> dict:
    return {
        "source_type": f.source_type,
        "source_name": f.source_name,
        "function_name": f.function_name,
        "line": int(f.line_number),
        "block_ids": list(f.block_ids or []),
    }


class RRDebugger:
    """The sandbox's debug object, through the PyRI device manager. Its client id keeps this client's breakpoints apart
    from the other debuggers' (VS Code's, pyri-mcp's). client_name: the start of the client id"""

    def __init__(self, connection, client_name: str = "pyri-client"):
        self.connection = connection
        self.client_id = f"{client_name}-{uuid.uuid4()}"
        self._lock = threading.Lock()
        self._runs: Dict[int, Optional[dict]] = {}
        self._keepalive: Optional[threading.Thread] = None
        self._has_breakpoints = False

    def _sandbox(self):
        return self.connection.client("sandbox", "the PyRI sandbox")

    def _debug(self):
        c = self._sandbox()
        try:
            return call_rr(lambda: c.get_debug())
        except AttributeError as e:
            raise PyriError("The PyRI sandbox has no debugger: it is older than this client, update PyRI") from e

    def execution_state(self) -> dict:
        c = self._sandbox()
        gen = call_rr(c.getf_execution_state)
        try:
            s = call_rr(gen.Next)
        finally:
            try:
                gen.Close()
            except Exception:
                pass
        return {
            "seqno": int(s.seqno),
            "run_state": RUN_STATES[int(s.run_state)] if int(s.run_state) < len(RUN_STATES) else str(s.run_state),
            "procedure_name": s.procedure_name,
            "run_number": int(s.procedure_run_number),
            "frames": [_frame(f) for f in (s.frames or [])],
            "error_message": s.error_message,
            "pause_reason": s.pause_reason,
            "pause_id": int(s.pause_id),
            "debug_supported": bool(s.debug_supported),
        }

    def start_stepping(self, name: str, params: Sequence[str]) -> int:
        d = self._debug()
        gen = call_rr(lambda: d.execute_procedure_stepping(name, list(params)))
        run_number = int(call_rr(gen.Next).procedure_run_number)
        with self._lock:
            self._runs[run_number] = None

        def handler(res, err):
            if err is None and res is not None:
                r = {"status": "success", "result_code": res.result_code, "printed": list(res.printed or [])}
            else:
                from .sandbox import rr_error_text

                r = {"status": "failed", "result_code": None, "printed": [], "error": rr_error_text(err)}
            with self._lock:
                self._runs[run_number] = r
            try:
                gen.Close()
            except Exception:
                pass

        gen.AsyncNext(None, handler, -1)
        return run_number

    def run_result(self, run_number: int) -> Optional[dict]:
        with self._lock:
            return self._runs.get(run_number)

    def pause(self):
        d = self._debug()
        call_rr(d.pause)

    def resume(self):
        d = self._debug()
        call_rr(d.resume)

    def step(self, kind: str):
        from RobotRaconteur.Client import RRN

        c = self._sandbox()
        d = self._debug()
        kinds = RRN.GetConstants("tech.pyri.sandbox", c)["DebugStepKind"]
        call_rr(lambda: d.step(kinds[kind]))

    def _start_keepalive(self):
        with self._lock:
            self._has_breakpoints = True
            if self._keepalive is not None:
                return
            self._keepalive = threading.Thread(target=self._keepalive_thread, name="pyri-client-debug", daemon=True)
            self._keepalive.start()

    def _keepalive_thread(self):
        while True:
            time.sleep(KEEPALIVE_SECONDS)
            with self._lock:
                if not self._has_breakpoints:
                    self._keepalive = None
                    return
            try:
                d = self._debug()
                d.keepalive(self.client_id)
            except Exception:
                pass

    def set_breakpoints(self, source_type, source_name, lines, block_ids):
        import numpy as np

        d = self._debug()
        res = call_rr(
            lambda: d.setf_breakpoints(
                self.client_id, source_type, source_name, np.array(lines, dtype=np.int32), list(block_ids)
            )
        )
        self._start_keepalive()
        return [int(x) for x in (res if res is not None else [])]

    def set_exception_breakpoints(self, filters):
        d = self._debug()
        call_rr(lambda: d.setf_exception_breakpoints(self.client_id, list(filters)))
        if filters:
            self._start_keepalive()

    def clear_breakpoints(self):
        d = self._debug()
        call_rr(lambda: d.clear_breakpoints(self.client_id))
        with self._lock:
            self._has_breakpoints = False

    def frame_variables(self, pause_id, frame_index, path):
        d = self._debug()
        vs = call_rr(lambda: d.getf_frame_variables(pause_id, frame_index, path))
        return [
            {
                "name": v.display_name or v.name,
                "type": v.type_name,
                "value": v.value,
                "expandable": bool(v.expandable),
                "path": v.path,
            }
            for v in (vs or [])
        ]


class DebugTools:
    """Debugging procedures: the logic the PyRI clients share on top of a Debugger. store: a VariableStore, to name the
    blocks of Blockly procedures."""

    def __init__(self, store, debugger: Optional[Debugger], sleep=time.sleep):
        self.store = store
        self.debugger = debugger
        self._sleep = sleep
        # The last debug_procedure run, for its result
        self.last_run: Optional[int] = None

    def _need(self) -> Debugger:
        if self.debugger is None:
            raise ServiceUnavailable("There is no connection to the PyRI sandbox's debugger")
        return self.debugger

    # --- Blockly block names

    def _blockly_doc(self, name: str) -> Optional[dict]:
        try:
            value, info = self.store.get_variable("procedure", name)
        except VariableNotFound:
            return None
        if "procedure:blockly" not in info.tags:
            return None
        try:
            return json.loads(value)
        except ValueError:
            return None

    def _block_paths(self, name: str) -> Dict[str, str]:
        """{block id: tree path} of a stored Blockly procedure ({} if it isn't one)"""
        doc = self._blockly_doc(name)
        if doc is None:
            return {}
        from pyri.util import blockly_tree as bt

        try:
            _, paths = bt.from_tree_with_paths(bt.to_tree(doc), doc)
        except Exception:
            return {}
        return paths

    def _describe(self, state: dict) -> dict:
        """The state, with each Blockly frame's blocks named by their tree paths"""
        out = dict(state)
        frames = []
        cache: Dict[str, Dict[str, str]] = {}
        for f in state.get("frames", []):
            f = dict(f)
            ids = f.pop("block_ids", [])
            if ids:
                name = f["source_name"]
                if name not in cache:
                    cache[name] = self._block_paths(name)
                paths = cache[name]
                f["blocks"] = [paths.get(i, i) for i in ids]
                f["block"] = f["blocks"][-1]
                f.pop("line", None)
            frames.append(f)
        out["frames"] = frames
        if self.last_run is not None and self.debugger is not None:
            r = self.debugger.run_result(self.last_run)
            if r is not None and state.get("run_number") == self.last_run:
                out["result"] = r
        return out

    # --- Waiting for the procedure

    def _wait(self, before: Optional[dict], wait: float, run: Optional[int] = None) -> dict:
        """Wait until the procedure pauses again (a new pause_id) or isn't running, for up to wait seconds. run: wait
        for that run's state (the state may still be the previous run's)"""
        d = self._need()
        deadline = time.monotonic() + wait
        while True:
            s = d.execution_state()
            moved = before is None or s["pause_id"] != before["pause_id"] or s["run_number"] != before["run_number"]
            ours = run is None or s["run_number"] == run
            if ours and s["run_state"] != "running" and (moved or s["run_state"] != "paused"):
                return s
            if time.monotonic() >= deadline:
                s = dict(s)
                s["note"] = f"Still running after {wait:g} s: read the execution state to follow it, or pause it"
                return s
            self._sleep(POLL_SECONDS)

    def _check_paused(self) -> dict:
        s = self._need().execution_state()
        if s["run_state"] != "paused":
            raise Conflict(f"No procedure is paused (the sandbox is {s['run_state']})")
        return s

    # --- Tools

    def get_execution_state(self) -> dict:
        return self._describe(self._need().execution_state())

    def debug_procedure(self, name: str, params: Sequence[str], wait: float = DEFAULT_WAIT) -> dict:
        d = self._need()
        s = d.execution_state()
        if not s["debug_supported"]:
            raise PyriError("This sandbox can't debug: it needs Python 3.12 or newer, and debugging enabled")
        if s["run_state"] in ("running", "paused"):
            raise Conflict(
                f"The sandbox is {s['run_state']} ({s['procedure_name']}): stop it first (stop_all), or continue it"
            )
        run = d.start_stepping(name, params)
        self.last_run = run
        return self._describe(self._wait(None, wait, run))

    def debug_continue(self, wait: float = DEFAULT_WAIT) -> dict:
        before = self._check_paused()
        self._need().resume()
        return self._describe(self._wait(before, wait))

    def debug_step(self, kind: str = "over", wait: float = DEFAULT_WAIT) -> dict:
        if kind not in STEP_KINDS:
            raise InvalidArgument(f"Unknown step kind {kind!r}: one of {', '.join(STEP_KINDS)}")
        before = self._check_paused()
        self._need().step(kind)
        return self._describe(self._wait(before, wait))

    def debug_pause(self, wait: float = DEFAULT_WAIT) -> dict:
        d = self._need()
        s = d.execution_state()
        if s["run_state"] != "running":
            raise Conflict(f"No procedure is running (the sandbox is {s['run_state']})")
        d.pause()
        return self._describe(self._wait(s, wait))

    def set_breakpoints(
        self,
        name: str,
        lines: Optional[List[int]] = None,
        blocks: Optional[List[str]] = None,
        source_type: str = "procedure",
    ) -> dict:
        if source_type not in SOURCE_TYPES:
            raise InvalidArgument(f"Unknown source_type {source_type!r}: one of {', '.join(SOURCE_TYPES)}")
        block_ids = []
        if blocks:
            if source_type != "procedure":
                raise InvalidArgument("blocks are for Blockly procedures; a user module has lines")
            paths = self._block_paths(name)
            if not paths:
                raise InvalidArgument(f"{name} isn't a stored Blockly procedure: give lines for a PyRI procedure")
            by_path = {}
            for bid, p in paths.items():
                by_path[p] = bid
                head, _, last = p.rpartition(".")
                if head and "[" not in last:
                    by_path.setdefault(head, bid)
            unknown = [b for b in blocks if b not in by_path]
            if unknown:
                raise NotFound(
                    f"No block at {', '.join(unknown)} in {name}. Its blocks: {', '.join(sorted(paths.values()))}"
                )
            block_ids = [by_path[b] for b in blocks]
        verified = self._need().set_breakpoints(source_type, name, list(lines or []), block_ids)
        ret = {"name": name, "source_type": source_type}
        if lines:
            ret["lines"] = verified
            missing = sorted(set(lines) - set(verified))
            if missing:
                ret["warning"] = f"Lines {missing} have no code: they never break"
        if blocks:
            ret["blocks"] = list(blocks)
        return ret

    def set_exception_breakpoints(self, filters: List[str]) -> dict:
        bad = [f for f in filters if f not in EXCEPTION_FILTERS]
        if bad:
            raise InvalidArgument(f"Unknown exception filters {bad}: {', '.join(EXCEPTION_FILTERS)}")
        self._need().set_exception_breakpoints(list(filters))
        return {"filters": list(filters)}

    def clear_breakpoints(self) -> dict:
        self._need().clear_breakpoints()
        return {"cleared": True}

    def get_frame_variables(self, frame: Optional[int] = None, path: str = "locals") -> dict:
        s = self._check_paused()
        frames = s["frames"]
        if not frames:
            raise NotFound("The paused procedure has no frames")
        index = len(frames) - 1 if frame is None else frame
        if index < 0:
            index += len(frames)
        if not 0 <= index < len(frames):
            raise NotFound(f"No frame {frame}: there are {len(frames)} (0 is the outermost)")
        variables = self._need().frame_variables(s["pause_id"], index, path)
        f = self._describe({"frames": [frames[index]]})["frames"][0]
        return {"frame": index, "where": f, "path": path, "variables": variables}
