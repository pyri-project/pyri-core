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

Debugging (3.12+): the tracker is also a small debugger. A paused run waits in a monitoring callback (a LINE event of a
Python frame) or in a Blockly statement marker (Blockly frames pause at blocks, not lines), on the run thread; other
threads (the debug object's calls) only change the state and notify. Variables are read on the paused run thread,
which serves requests queued by getf_frame_variables. Pausing does not hold robots: it takes effect between lines or
blocks, so a motion that is running completes.
"""

import dis
import inspect
import reprlib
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

# DebugStepKind
STEP_OVER = 0
STEP_INTO = 1
STEP_OUT = 2

# Variables: values are shown as truncated reprs, and at most this many items of an expanded value
MAX_VALUE_REPR = 200
MAX_CHILDREN = 200
VARIABLES_TIMEOUT = 5.0
# A debug client's breakpoints and exception filters expire this long after its last call
DEBUG_LEASE = 30.0
EXCEPTION_FILTERS = ("uncaught", "raised")

_repr = reprlib.Repr()
_repr.maxstring = MAX_VALUE_REPR
_repr.maxother = MAX_VALUE_REPR
_repr.maxlist = _repr.maxtuple = _repr.maxset = _repr.maxfrozenset = _repr.maxdeque = _repr.maxarray = 20
_repr.maxdict = 20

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
    __slots__ = ("frame", "source_type", "source_name", "function_name", "line", "block_ids", "blockly")

    def __init__(self, frame, blockly_names=None):
        self.frame = frame
        src = parse_source(frame.f_code.co_filename) or ("", frame.f_code.co_filename)
        self.source_type, self.source_name = src
        self.function_name = frame.f_code.co_name
        self.line = frame.f_lineno or 0
        self.block_ids = []
        # The {python_name: blockly_name} of a Blockly procedure's variables, else None
        self.blockly = (
            blockly_names.get(self.source_name) if blockly_names and self.source_type == "procedure" else None
        )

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

        # Debugging. _dbg: something may pause (checked on each line, so the rest is read only when it is set)
        self._dbg = False
        self._pause_requested = False
        self._step = None  # (kind, depth where the step started)
        self._entry = None  # (source_type, source_name, function_name or None): pause there first
        self._breakpoint_lines = {}  # (source_type, source_name) -> frozenset of lines
        self._breakpoint_blocks = {}  # procedure name -> frozenset of block ids
        self._exception_filters = frozenset()
        self._paused = False
        self._pausable = True
        self._pause_id = 0
        self._pause_reason = ""
        self._resume_cmd = None
        self._requests = []
        self._inspecting = False
        # Blockly procedures: name -> {python_name: blockly_name}
        self._blockly_names = {}
        # Called by pause() to wake the run's waits (time_wait, waits for device actions): see set_waker
        self._waker = None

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

    def begin_run(self, procedure_name, run_number, entry=None, pausable=True):
        """Start a run. entry: (source_type, source_name, function_name or None) to pause at first, for a run that
        starts paused (debug.execute_procedure_stepping). pausable=False: the run never pauses (breakpoints, pause
        and exception filters are ignored), for MCP subtool runs"""
        with self._cond:
            self._pausable = bool(pausable)
            self._pause_requested = False
            self._step = None
            self._entry = entry
            self._paused = False
            self._pause_reason = ""
            self._update_dbg()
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
            self._waker = None
            self._pause_requested = False
            self._step = None
            self._entry = None
            self._paused = False
            self._pause_reason = ""
            self._update_dbg()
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
                "pause_reason": self._pause_reason if self._paused else "",
                "pause_id": self._pause_id if self._paused else 0,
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
        block_id = str(block_id)
        ids.append(block_id)
        if len(ids) > MAX_BLOCK_STACK:
            del ids[0]
        self._seq += 1
        if self._dbg and not self._inspecting:
            self._debug_point(e, block_id)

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
        e = _Frame(frame, self._blockly_names)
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
        if threading.get_ident() != self._thread_id or self._inspecting:
            return
        self._push(frame)
        self._stop_point(frame)

    def _on_resume(self, code, frame):
        if threading.get_ident() != self._thread_id or self._inspecting:
            return
        self._push(frame)

    def _on_return(self, code, frame):
        if threading.get_ident() != self._thread_id or self._inspecting:
            return
        self._pop(frame)

    def _on_unwind(self, code, frame):
        if threading.get_ident() != self._thread_id or self._inspecting:
            return
        if self._unwind_snapshot is None:
            # Where the exception happened: kept for the error location until a line runs again (it was caught)
            self._unwind_snapshot = [f.info() for f in self._stack]
        self._pop(frame)

    def _on_line(self, code, line, frame):
        if threading.get_ident() != self._thread_id or self._inspecting:
            return
        e = self._top_for(frame)
        if e is None:
            e = self._push(frame)
        e.line = line
        self._unwind_snapshot = None
        self._seq += 1
        # Blockly frames pause at blocks (the statement markers), not lines. A function's first line (its def or
        # decorator line) has only code RestrictedPython adds (such as the print collector): not a pause point.
        if self._dbg and e.blockly is None and (line != code.co_firstlineno or code.co_name == "<module>"):
            self._debug_point(e, None)
        self._stop_point(frame)

    def _on_raise(self, code, frame, exc):
        if threading.get_ident() != self._thread_id or self._inspecting:
            return
        if isinstance(exc, PyriSandboxStoppedError) or "raised" not in self._exception_filters:
            return
        e = self._top_for(frame)
        if e is None:
            return
        e.line = frame.f_lineno or e.line
        self._pause("exception", f"{type(exc).__name__}: {exc}")

    # --- debugging (3.12+) ---

    def _update_dbg(self):
        self._dbg = bool(
            self._pause_requested
            or self._step is not None
            or self._entry is not None
            or self._breakpoint_lines
            or self._breakpoint_blocks
        )

    def set_blockly_names(self, procedure_name, names):
        """The {python_name: blockly_name} of a Blockly procedure's variables, or None for a Python procedure"""
        with self._cond:
            d = dict(self._blockly_names)
            if names is None:
                d.pop(procedure_name, None)
            else:
                d[procedure_name] = dict(names)
            self._blockly_names = d

    def set_breakpoints(self, lines, blocks, exception_filters):
        """All breakpoints (DebugClients merges the clients'): lines {(source_type, source_name): set of lines},
        blocks {procedure name: set of block ids}, exception_filters a set of EXCEPTION_FILTERS"""
        lines = {k: frozenset(v) for k, v in lines.items() if v}
        blocks = {k: frozenset(v) for k, v in blocks.items() if v}
        filters = frozenset(exception_filters)
        with self._cond:
            self._breakpoint_lines = lines
            self._breakpoint_blocks = blocks
            self._exception_filters = filters
            self._update_dbg()
        _monitor.set_raise_events("raised" in filters)

    @property
    def paused(self):
        return self._paused

    def pause(self):
        """Pause the running procedure at its next line or block, or in the wait it is in (any thread)"""
        with self._cond:
            if self._run_state not in (RUN_STATE_RUNNING, RUN_STATE_PAUSED):
                raise ValueError("No procedure is running")
            if not self._pausable:
                raise ValueError("This run can't be paused: it is an MCP subtool")
            if self._paused:
                return
            self._pause_requested = True
            self._update_dbg()
            waker = self._waker
        # Outside the lock: the waker takes the action runner's lock
        if waker is not None:
            waker()

    def set_waker(self, waker):
        """waker: called with no arguments when a pause is requested, to wake the run's waits (time_wait, the waits
        for device actions), which then call wait_point. Set by the run thread after begin_run; end_run clears it."""
        with self._cond:
            self._waker = waker

    def wait_point(self):
        """In the run thread, from a wait in a sandbox function that the waker woke: pause there if a pause was
        requested. The paused location is the procedure line that called the function (sandbox functions aren't
        instrumented). Returns the seconds spent paused, so the wait can leave them out."""
        if threading.get_ident() != self._thread_id or not self._pause_requested or self._stop_requested:
            return 0.0
        t0 = time.monotonic()
        self._pause("pause")
        return time.monotonic() - t0

    def resume(self, step_kind=None):
        """Continue the paused procedure, or step it: STEP_OVER, STEP_INTO or STEP_OUT (any thread)"""
        with self._cond:
            if not self._paused:
                raise ValueError("The procedure is not paused")
            self._resume_cmd = ("continue",) if step_kind is None else ("step", int(step_kind))
            self._cond.notify_all()

    def frame_variables(self, pause_id, frame_index, path, timeout=VARIABLES_TIMEOUT):
        """The variables of a frame of the paused procedure, read on its run thread: a list of dicts (name,
        display_name, type_name, value, expandable, path). See PyriSandboxDebug.getf_frame_variables."""
        req = _VariablesRequest(int(frame_index), str(path or ""))
        with self._cond:
            if not self._paused or int(pause_id) != self._pause_id:
                raise ValueError("The procedure is not paused (or has run since pause_id)")
            if req.frame_index >= len(self._stack):
                raise IndexError(f"No frame {req.frame_index}")
            self._requests.append(req)
            self._cond.notify_all()
        if not req.done.wait(timeout):
            raise TimeoutError("Reading the variables timed out")
        if req.error is not None:
            raise req.error
        return req.result

    def post_mortem(self, exc):
        """In the run thread, when the run ends with exc: pause where it was raised if the "uncaught" exception
        filter is on, with its frames, until resumed or stopped"""
        if not HAS_MONITORING or "uncaught" not in self._exception_filters or self._stop_requested:
            return
        if isinstance(exc, PyriSandboxStoppedError):
            return
        frames = []
        tb = exc.__traceback__
        while tb is not None:
            if tb.tb_frame.f_code in self._instrumented:
                f = _Frame(tb.tb_frame, self._blockly_names)
                f.line = tb.tb_lineno
                frames.append(f)
            tb = tb.tb_next
        if not frames:
            return
        # The Blockly blocks where it happened, from the frames as they unwound
        snap = self._unwind_snapshot or []
        for f, info in zip(frames, snap):
            if info["source_name"] == f.source_name and info["function_name"] == f.function_name:
                f.block_ids = list(info["block_ids"])
        with self._cond:
            saved = self._stack
            self._stack = frames
        try:
            self._pause("exception", f"{type(exc).__name__}: {exc}")
        finally:
            with self._cond:
                self._stack = saved

    def _debug_point(self, e, block_id):
        """A line of a Python frame (block_id None) or a block of a Blockly frame: pause here?"""
        reason = None
        if self._pause_requested:
            reason = "pause"
        else:
            entry = self._entry
            if entry is not None and e.source_type == entry[0] and e.source_name == entry[1]:
                if entry[2] is None or e.function_name == entry[2]:
                    reason = "entry"
            step = self._step
            if reason is None and step is not None:
                kind, depth0 = step
                depth = len(self._stack)
                if (
                    kind == STEP_INTO
                    or (kind == STEP_OVER and depth <= depth0)
                    or (kind == STEP_OUT and depth < depth0)
                ):
                    reason = "step"
            if reason is None:
                if block_id is None:
                    lines = self._breakpoint_lines.get((e.source_type, e.source_name))
                    if lines and e.line in lines:
                        reason = "breakpoint"
                else:
                    ids = self._breakpoint_blocks.get(e.source_name)
                    if ids and block_id in ids:
                        reason = "breakpoint"
        if reason is not None:
            self._pause(reason)

    def _pause(self, reason, message=""):
        """Wait in the run thread until resumed, stepped or stopped, serving variable requests meanwhile"""
        with self._cond:
            if self._stop_requested:
                return
            if not self._pausable:
                self._pause_requested = False
                self._step = None
                self._entry = None
                self._update_dbg()
                return
            self._pause_requested = False
            self._step = None
            self._entry = None
            self._update_dbg()
            self._pause_id += 1
            self._paused = True
            self._pause_reason = reason
            self._resume_cmd = None
            saved_state = self._run_state
            saved_error = self._error_message
            self._run_state = RUN_STATE_PAUSED
            if message:
                self._error_message = message
            depth = len(self._stack)
            self._seq += 1
            self._cond.notify_all()
        self._call_listeners()
        cmd = None
        try:
            while True:
                with self._cond:
                    while self._resume_cmd is None and not self._stop_requested and not self._requests:
                        self._cond.wait()
                    requests = self._requests
                    self._requests = []
                    cmd = self._resume_cmd
                    stop = self._stop_requested
                for r in requests:
                    self._serve(r)
                if cmd is not None or stop:
                    break
        finally:
            with self._cond:
                for r in self._requests:
                    r.fail(ValueError("The procedure is no longer paused"))
                self._requests = []
                self._paused = False
                self._pause_reason = ""
                self._resume_cmd = None
                self._run_state = saved_state
                self._error_message = saved_error
                if cmd is not None and cmd[0] == "step":
                    self._step = (cmd[1], depth)
                self._update_dbg()
                self._seq += 1
                self._cond.notify_all()
            self._call_listeners()

    def _serve(self, req):
        self._inspecting = True
        try:
            req.result = _frame_variables(self._stack[req.frame_index], req.path)
        except BaseException as e:
            req.error = e if isinstance(e, Exception) else RuntimeError(repr(e))
        finally:
            self._inspecting = False
            req.done.set()

    # --- sys.settrace stop trap (Python 3.11) ---

    def _settrace_global(self, frame, event, arg):
        # A call event for every function in the thread
        sandbox_code = parse_source(frame.f_code.co_filename) is not None
        if self._stop_requested:
            # Only where procedure or user module code calls, or is called: raised in a call between library
            # functions, the stop would break the library's state (threading.Condition.wait, as a stopped time_wait
            # wakes, then fails with "release unlocked lock"). As with sys.monitoring, library code isn't stopped.
            caller = frame.f_back
            if sandbox_code or (caller is not None and parse_source(caller.f_code.co_filename) is not None):
                self._stop_point(frame)
        # Procedure and user module code is traced line by line, so a loop that calls no function can be stopped.
        if event == "call" and sandbox_code:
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
        self._raise_events = False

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
        mon.register_callback(tool, E.RAISE, self._on_raise)
        # PY_UNWIND and RAISE are not local events: they can only be enabled for all code. The callbacks ignore other
        # code. RAISE only while a debugger pauses on raised exceptions.
        mon.set_events(tool, E.PY_UNWIND | (E.RAISE if self._raise_events else 0))
        self._tool = tool

    def set_raise_events(self, enabled):
        """Enable the RAISE event (the "raised" exception filter)"""
        if not HAS_MONITORING:
            return
        with self._lock:
            self._raise_events = bool(enabled)
            if self._tool is not None:
                E = sys.monitoring.events
                sys.monitoring.set_events(self._tool, E.PY_UNWIND | (E.RAISE if enabled else 0))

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

    def _on_raise(self, code, offset, exc):
        t = self._active
        if t is not None and code in t._instrumented:
            t._on_raise(code, sys._getframe(1), exc)


class _VariablesRequest:
    def __init__(self, frame_index, path):
        self.frame_index = frame_index
        self.path = path
        self.done = threading.Event()
        self.result = None
        self.error = None

    def fail(self, error):
        self.error = error
        self.done.set()


def _value_repr(value):
    try:
        r = _repr.repr(value)
    except Exception as e:
        r = f"<repr failed: {type(e).__name__}>"
    if len(r) > MAX_VALUE_REPR:
        r = r[: MAX_VALUE_REPR - 3] + "..."
    return r


def _is_plain_object(value):
    return not (inspect.ismodule(value) or inspect.isclass(value) or inspect.isroutine(value))


def _children(value):
    """[(segment, name, child)] of an expandable value: items of a dict, list, tuple, set or array, else the
    attributes of an object"""
    if isinstance(value, dict):
        return [(f"#{i}", f"[{_value_repr(k)}]", v) for i, (k, v) in enumerate(list(value.items())[:MAX_CHILDREN])]
    if isinstance(value, (list, tuple)):
        return [(f"#{i}", f"[{i}]", v) for i, v in enumerate(value[:MAX_CHILDREN])]
    if isinstance(value, (set, frozenset)):
        return [(f"#{i}", f"[{i}]", v) for i, v in enumerate(list(value)[:MAX_CHILDREN])]
    if type(value).__module__ == "numpy" and type(value).__name__ == "ndarray":
        if value.ndim == 0:
            return []
        return [(f"#{i}", f"[{i}]", value[i]) for i in range(min(len(value), MAX_CHILDREN))]
    if _is_plain_object(value):
        try:
            attrs = vars(value)
        except TypeError:
            return []
        return [(f"@{k}", k, v) for k, v in list(attrs.items())[:MAX_CHILDREN] if not k.startswith("__")]
    return []


def _expandable(value):
    try:
        if isinstance(value, (dict, list, tuple, set, frozenset)):
            return len(value) > 0
        if type(value).__module__ == "numpy" and type(value).__name__ == "ndarray":
            return value.ndim > 0 and value.size > 0
        if _is_plain_object(value) and hasattr(value, "__dict__"):
            return any(not k.startswith("__") for k in vars(value))
    except Exception:
        pass
    return False


def _variable(name, display_name, value, path):
    return {
        "name": name,
        "display_name": display_name,
        "type_name": type(value).__name__,
        "value": _value_repr(value),
        "expandable": _expandable(value),
        "path": path,
    }


def _scope(e, scope):
    """[(name, display_name, value)] of a frame's scope ("locals" or "globals")"""
    frame = e.frame
    if scope == "locals":
        items = list(frame.f_locals.items())
        if e.blockly is not None:
            # Only the workspace variables, by their Blockly names: no generator helpers (such as i_list)
            return [(k, e.blockly[k], v) for k, v in items if k in e.blockly]
        if e.source_type == "procedure":
            # Procedures can't use names starting with _: those are RestrictedPython's helpers (such as _print)
            return [(k, k, v) for k, v in items if not k.startswith("_")]
        return [(k, k, v) for k, v in items if not k.startswith("__")]
    if scope == "globals" and e.source_type == "user_module":
        return [(k, k, v) for k, v in frame.f_globals.items() if not k.startswith("__") and _is_plain_object(v)]
    raise KeyError(f"No scope {scope}")


def _frame_variables(e, path):
    """The variables of a tracked frame at path: "" for its scopes, "locals" or "globals", or a variable's path"""
    if path == "":
        scopes = [("locals", "Locals")]
        if e.source_type == "user_module":
            scopes.append(("globals", "Globals"))
        return [
            {"name": n, "display_name": d, "type_name": "scope", "value": "", "expandable": True, "path": n}
            for n, d in scopes
        ]
    parts = path.split("/")
    items = _scope(e, parts[0])
    if len(parts) == 1:
        return [_variable(n, d, v, f"{parts[0]}/{n}") for n, d, v in items]
    value = None
    for n, d, v in items:
        if n == parts[1]:
            value = v
            break
    else:
        raise KeyError(f"No variable {parts[1]}")
    for seg in parts[2:]:
        for s, n, v in _children(value):
            if s == seg:
                value = v
                break
        else:
            raise KeyError(f"No item {seg} in {path}")
    return [_variable(n, n, v, f"{path}/{s}") for s, n, v in _children(value)]


class DebugClients:
    """The breakpoints and exception filters of the debug clients (debugger sessions), merged into the tracker's.
    A client's expire DEBUG_LEASE seconds after its last call (keepalive renews them), so a debugger that went away
    stops pausing runs."""

    def __init__(self, tracker, lease=DEBUG_LEASE):
        self._tracker = tracker
        self._lease = lease
        self._lock = threading.Lock()
        self._clients = {}  # client_id -> {"lines": {key: set}, "blocks": {name: set}, "filters": set, "expires": t}
        self._wake = threading.Event()
        self._closed = False
        self._thread = None

    def _client(self, client_id):
        c = self._clients.get(client_id)
        if c is None:
            c = self._clients[client_id] = {"lines": {}, "blocks": {}, "filters": set(), "expires": 0.0}
        c["expires"] = time.monotonic() + self._lease
        if self._thread is None:
            self._thread = threading.Thread(target=self._expire_loop, name="pyri-debug-lease", daemon=True)
            self._thread.start()
        return c

    def set_breakpoints(self, client_id, source_type, source_name, lines, block_ids):
        with self._lock:
            c = self._client(client_id)
            c["lines"][(source_type, source_name)] = set(int(x) for x in lines)
            if source_type == "procedure":
                c["blocks"][source_name] = set(str(x) for x in block_ids)
            self._apply()

    def set_exception_filters(self, client_id, filters):
        filters = set(filters)
        unknown = filters - set(EXCEPTION_FILTERS)
        if unknown:
            raise ValueError(f"Unknown exception filters: {sorted(unknown)}")
        with self._lock:
            self._client(client_id)["filters"] = filters
            self._apply()

    def clear(self, client_id):
        with self._lock:
            self._clients.pop(client_id, None)
            self._apply()

    def keepalive(self, client_id):
        with self._lock:
            self._client(client_id)

    def expire(self, now=None):
        """Remove the clients whose lease ran out"""
        now = time.monotonic() if now is None else now
        with self._lock:
            gone = [k for k, c in self._clients.items() if c["expires"] <= now]
            for k in gone:
                del self._clients[k]
            if gone:
                self._apply()
            return gone

    def close(self):
        self._closed = True
        self._wake.set()

    def _apply(self):
        lines, blocks, filters = {}, {}, set()
        for c in self._clients.values():
            for k, v in c["lines"].items():
                lines.setdefault(k, set()).update(v)
            for k, v in c["blocks"].items():
                blocks.setdefault(k, set()).update(v)
            filters |= c["filters"]
        self._tracker.set_breakpoints(lines, blocks, filters)

    def _expire_loop(self):
        while not self._closed:
            self._wake.wait(1.0)
            if self._closed:
                return
            try:
                self.expire()
            except Exception:
                traceback.print_exc()


_monitor = _Monitor()
