"""Where the running procedure is, and the trap that stops it.

On Python 3.12+ the sandbox uses sys.monitoring (PEP 669) under its own tool id. Events are enabled only on the code
of procedures and stored user modules, so plugin and library code runs at full speed, and sys.settrace stays free for
a normal debugger (debugpy uses sys.monitoring itself and coexists). The tracker keeps the call stack of procedure and
user module frames, with the current line and the Blockly block, for the editors' execution highlighting.

On Python 3.11 only the stop trap exists, with sys.settrace, as before: no frames are tracked.

Stopping follows rules found in the sys.monitoring spike (procedure_debugging_spike/FINDINGS.md), so that finally
blocks run:

1. Raise the stop once, and again only if the code is still running STOP_GRACE seconds later.
2. Never raise on a NOP: CPython leaves some NOPs (the one of an inner `try:` line) outside the enclosing
   exception-table range, so an exception raised there skips the outer except/finally. Wait for the next line,
   but at most NOP_DEFER seconds, because a loop of only `pass` has nothing but NOPs.
3. Read the stop flag once per decision: a stop can arrive between two reads.
4. Set the stop timestamps before the flag.
"""

import dis
import sys
import threading
import traceback
import time

HAS_MONITORING = sys.version_info >= (3, 12)

TOOL_NAME = "pyri"
STOP_GRACE = 0.5
NOP_DEFER = 0.2
MAX_BLOCK_STACK = 64
# State updates sent to clients at most this often while a procedure runs
MIN_PUBLISH_INTERVAL = 0.05

_NOP = dis.opmap["NOP"]

# ProcedureRunStateCode
RUN_STATE_IDLE = 0
RUN_STATE_RUNNING = 1
RUN_STATE_COMPLETED = 2
RUN_STATE_ERROR = 3
RUN_STATE_STOPPED = 4
RUN_STATE_PAUSED = 5


class PyriSandboxStoppedError(BaseException):
    """Raised in the procedure to stop it. A BaseException, so `except Exception` in procedures does not catch it."""


def parse_source(filename):
    """("procedure" | "user_module", name) for the code filename of a procedure or stored user module, else None"""
    if filename.startswith("<procedure ") and filename.endswith(">"):
        return "procedure", filename[11:-1]
    if filename.startswith("<user_module ") and filename.endswith(">"):
        return "user_module", filename[13:-1]
    return None


def _at_nop(frame):
    i = frame.f_lasti
    return i >= 0 and frame.f_code.co_code[i] == _NOP


class _Frame:
    __slots__ = ("frame", "source_type", "source_name", "function_name", "line", "block_ids")

    def __init__(self, frame):
        self.frame = frame
        src = parse_source(frame.f_code.co_filename) or ("", frame.f_code.co_filename)
        self.source_type, self.source_name = src
        self.function_name = frame.f_code.co_name
        self.line = frame.f_lineno or 0
        self.block_ids = []

    def info(self):
        return {
            "source_type": self.source_type,
            "source_name": self.source_name,
            "function_name": self.function_name,
            "line_number": self.line,
            "block_ids": list(self.block_ids),
        }


class ExecutionTracker:
    """The execution state of the sandbox (one procedure runs at a time) and its stop trap.

    The run thread calls begin_run, then runs the procedure, then end_run. Any thread may call stop and read the
    state. Code of procedures and stored user modules must be passed to instrument before it runs."""

    def __init__(self):
        self._cond = threading.Condition()
        self._seq = 0
        self._run_state = RUN_STATE_IDLE
        self._procedure_name = ""
        self._run_number = 0
        self._error_message = ""
        self._stack = []
        self._final_frames = []
        self._unwind_snapshot = None
        self._thread_id = None
        self._instrumented = set()
        self._old_trace = None
        self._stop_requested = False
        self._stop_requested_at = 0.0
        self._stop_raised_at = None
        # Called (with no arguments, in the thread that changed it) when a run begins or ends: see add_listener
        self._listeners = []

    def close(self):
        """Release the tracker (it no longer receives monitoring events)"""
        _monitor.deactivate(self)
        self._clear_instrumented()

    def instrument(self, code):
        """Trace the code of a procedure or stored user module, including its nested functions"""
        tool = _monitor.tool()
        if tool is None:
            return code
        mon = sys.monitoring
        E = mon.events
        events = E.PY_START | E.PY_RESUME | E.PY_RETURN | E.PY_YIELD | E.LINE
        todo = [code]
        while todo:
            c = todo.pop()
            if c in self._instrumented:
                continue
            mon.set_local_events(tool, c, events)
            self._instrumented.add(c)
            todo.extend(k for k in c.co_consts if isinstance(k, type(code)))
        return code

    def _clear_instrumented(self):
        tool = _monitor.tool()
        if tool is not None:
            for c in self._instrumented:
                try:
                    sys.monitoring.set_local_events(tool, c, 0)
                except Exception:
                    pass
        self._instrumented = set()

    # --- run lifecycle, in the run thread ---

    def begin_run(self, procedure_name, run_number):
        with self._cond:
            self._thread_id = threading.get_ident()
            self._stack = []
            self._final_frames = []
            self._unwind_snapshot = None
            self._stop_raised_at = None
            self._stop_requested = False
            self._procedure_name = procedure_name
            self._run_number = run_number
            self._error_message = ""
            self._run_state = RUN_STATE_RUNNING
            self._seq += 1
            self._cond.notify_all()
        self._call_listeners()
        if HAS_MONITORING:
            _monitor.activate(self)
        else:
            self._old_trace = sys.gettrace()
            sys.settrace(self._settrace_global)

    def end_run(self, run_state, error_message=""):
        """End the run: run_state is RUN_STATE_COMPLETED, RUN_STATE_ERROR or RUN_STATE_STOPPED. An error or stop keeps
        the frames where it happened, so editors can show the location."""
        if HAS_MONITORING:
            _monitor.deactivate(self)
        else:
            sys.settrace(self._old_trace)
            self._old_trace = None
        with self._cond:
            if run_state == RUN_STATE_COMPLETED:
                final = []
            else:
                snap = self._unwind_snapshot
                final = snap if snap is not None else [f.info() for f in self._stack]
            self._final_frames = final
            self._stack = []
            self._unwind_snapshot = None
            self._thread_id = None
            self._run_state = run_state
            self._error_message = error_message
            self._seq += 1
            self._clear_instrumented()
            self._cond.notify_all()
        self._call_listeners()

    def stop(self):
        """Stop the running procedure (any thread). Raises PyriSandboxStoppedError in it at the next line."""
        with self._cond:
            # Timestamps before the flag: the run thread may act as soon as it sees the flag
            self._stop_raised_at = None
            self._stop_requested_at = time.monotonic()
            self._stop_requested = True
            self._cond.notify_all()

    @property
    def stop_requested(self):
        return self._stop_requested

    # --- state for clients ---

    @property
    def seqno(self):
        return self._seq

    def snapshot(self):
        """The execution state as a dict: seqno, run_state, procedure_name, procedure_run_number, frames (outermost
        first), error_message"""
        with self._cond:
            if self._run_state in (RUN_STATE_RUNNING, RUN_STATE_PAUSED):
                frames = [f.info() for f in list(self._stack)]
            else:
                frames = list(self._final_frames)
            return {
                "seqno": self._seq,
                "run_state": self._run_state,
                "procedure_name": self._procedure_name,
                "procedure_run_number": self._run_number,
                "frames": frames,
                "error_message": self._error_message,
            }

    def publish_delay(self, last_seqno, last_sent, deadline, now=None):
        """How long a client that was last sent last_seqno, at last_sent (a time.monotonic() value), waits before it
        is sent the state again: 0 to send it now. It is sent when the state is newer, at least MIN_PUBLISH_INTERVAL
        after last_sent, or unchanged at deadline (a heartbeat).

        Line changes bump the seqno without calling the listeners (that would cost a lock per line), so while a
        procedure runs the client checks again every MIN_PUBLISH_INTERVAL."""
        if now is None:
            now = time.monotonic()
        if self._seq != last_seqno:
            return max(0.0, MIN_PUBLISH_INTERVAL - (now - last_sent))
        remaining = deadline - now
        if remaining <= 0:
            return 0.0
        if self._run_state == RUN_STATE_RUNNING:
            return min(remaining, MIN_PUBLISH_INTERVAL)
        return remaining

    def add_listener(self, listener):
        """Call listener() when a run begins or ends. It is called in the thread that made the change (such as the
        procedure's run thread), so it must return quickly: pass the work to another thread."""
        with self._cond:
            self._listeners = self._listeners + [listener]

    def remove_listener(self, listener):
        with self._cond:
            self._listeners = [x for x in self._listeners if x is not listener]

    def _call_listeners(self):
        for listener in self._listeners:
            try:
                listener()
            except Exception:
                traceback.print_exc()

    # --- Blockly statement markers (called from compiled Blockly procedures) ---

    def begin_blockly_statement(self, block_id):
        if threading.get_ident() != self._thread_id:
            return
        e = self._top_for(sys._getframe(1))
        if e is None:
            return
        ids = e.block_ids
        ids.append(str(block_id))
        if len(ids) > MAX_BLOCK_STACK:
            del ids[0]
        self._seq += 1

    def end_blockly_statement(self, block_id):
        if threading.get_ident() != self._thread_id:
            return
        e = self._top_for(sys._getframe(1))
        if e is None:
            return
        ids = e.block_ids
        block_id = str(block_id)
        if block_id not in ids:
            return
        while ids and ids.pop() != block_id:
            pass
        self._seq += 1

    # --- frame stack ---

    def _top_for(self, frame):
        stack = self._stack
        if stack and stack[-1].frame is frame:
            return stack[-1]
        for e in reversed(stack):
            if e.frame is frame:
                return e
        return None

    def _push(self, frame):
        e = _Frame(frame)
        self._stack.append(e)
        self._seq += 1
        return e

    def _pop(self, frame):
        stack = self._stack
        for i in range(len(stack) - 1, -1, -1):
            if stack[i].frame is frame:
                del stack[i:]
                self._seq += 1
                return

    # --- stop rules ---

    def _stop_point(self, frame):
        # One read of the flag per decision (rule 3)
        if not self._stop_requested:
            return
        now = time.monotonic()
        if now - self._stop_requested_at < NOP_DEFER and _at_nop(frame):
            return  # rule 2
        raised = self._stop_raised_at
        if raised is None or now - raised > STOP_GRACE:  # rule 1
            self._stop_raised_at = now
            raise PyriSandboxStoppedError()

    # --- sys.monitoring callbacks (3.12+) ---

    def _on_start(self, code, frame):
        if threading.get_ident() != self._thread_id:
            return
        self._push(frame)
        self._stop_point(frame)

    def _on_resume(self, code, frame):
        if threading.get_ident() != self._thread_id:
            return
        self._push(frame)

    def _on_return(self, code, frame):
        if threading.get_ident() != self._thread_id:
            return
        self._pop(frame)

    def _on_unwind(self, code, frame):
        if threading.get_ident() != self._thread_id:
            return
        if self._unwind_snapshot is None:
            # Where the exception happened: kept for the error location until a line runs again (it was caught)
            self._unwind_snapshot = [f.info() for f in self._stack]
        self._pop(frame)

    def _on_line(self, code, line, frame):
        if threading.get_ident() != self._thread_id:
            return
        e = self._top_for(frame)
        if e is None:
            e = self._push(frame)
        e.line = line
        self._unwind_snapshot = None
        self._seq += 1
        self._stop_point(frame)

    # --- sys.settrace stop trap (Python 3.11) ---

    def _settrace_global(self, frame, event, arg):
        if self._stop_requested:
            self._stop_point(frame)
        # Procedure and user module code is traced line by line, so a loop that calls no function can be stopped.
        # Other code (plugins, libraries) is only checked when it calls a function, which is cheaper.
        if event == "call" and parse_source(frame.f_code.co_filename) is not None:
            return self._settrace_local
        return None

    def _settrace_local(self, frame, event, arg):
        if event == "line":
            self._stop_point(frame)
        return self._settrace_local


class _Monitor:
    """The sandbox's sys.monitoring tool, one per process. It forwards events to the tracker of the active run (runs
    are serialized process-wide: user modules load under one lock)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._tool = None
        self._active = None

    def tool(self):
        if not HAS_MONITORING:
            return None
        with self._lock:
            if self._tool is None:
                self._install()
            return self._tool

    def _install(self):
        mon = sys.monitoring
        for tool in (3, 4):
            if mon.get_tool(tool) is None:
                mon.use_tool_id(tool, TOOL_NAME)
                break
        else:
            raise RuntimeError("No free sys.monitoring tool id for the PyRI sandbox (3 and 4 are in use)")
        E = mon.events
        mon.register_callback(tool, E.PY_START, self._on_start)
        mon.register_callback(tool, E.PY_RESUME, self._on_resume)
        mon.register_callback(tool, E.PY_RETURN, self._on_return)
        mon.register_callback(tool, E.PY_YIELD, self._on_return)
        mon.register_callback(tool, E.PY_UNWIND, self._on_unwind)
        mon.register_callback(tool, E.LINE, self._on_line)
        # PY_UNWIND is not a local event: it can only be enabled for all code. The callbacks ignore other code.
        mon.set_events(tool, E.PY_UNWIND)
        self._tool = tool

    def activate(self, tracker):
        self.tool()
        self._active = tracker

    def deactivate(self, tracker):
        if self._active is tracker:
            self._active = None

    # sys._getframe(1) in a callback is the monitored frame

    def _on_start(self, code, offset):
        t = self._active
        if t is not None:
            t._on_start(code, sys._getframe(1))

    def _on_resume(self, code, offset):
        t = self._active
        if t is not None:
            t._on_resume(code, sys._getframe(1))

    def _on_return(self, code, offset, value):
        t = self._active
        if t is not None:
            t._on_return(code, sys._getframe(1))

    def _on_unwind(self, code, offset, exc):
        t = self._active
        # PY_UNWIND fires for all code: only procedure and user module code is tracked
        if t is not None and code in t._instrumented:
            t._on_unwind(code, sys._getframe(1))

    def _on_line(self, code, line):
        t = self._active
        if t is not None:
            t._on_line(code, line, sys._getframe(1))


_monitor = _Monitor()
