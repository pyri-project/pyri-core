import functools
import logging
import threading
import RobotRaconteur as RR
import time

_log = logging.getLogger(__name__)


class _PyriSandboxContext(threading.local):
    """The procedure run of the current thread: set by PyriSandboxContextScope in the run's thread, and copied to the
    threads the run starts (run_call, cancel callbacks). In other threads, everything is None or empty."""

    def __init__(self):
        self.node = None
        self.device_manager = None
        self.print_func = None
        self.action_runner = None
        self.context_vars = dict()
        self.proc_result = None
        self.proc_last_result = None
        self.call_stack = []
        self.error_call_path = None


PyriSandboxContext = _PyriSandboxContext()
"""The sandbox context of the current thread's procedure run"""

_CONTEXT_FIELDS = (
    "node",
    "device_manager",
    "print_func",
    "action_runner",
    "context_vars",
    "proc_result",
    "proc_last_result",
    "call_stack",
    "error_call_path",
)


class _ContextCopy:
    """The current thread's sandbox context, to run code with it in another thread"""

    def __init__(self):
        self._values = {f: getattr(PyriSandboxContext, f) for f in _CONTEXT_FIELDS}
        self._values["call_stack"] = list(self._values["call_stack"])

    def run(self, fn, *args):
        saved = {f: getattr(PyriSandboxContext, f) for f in _CONTEXT_FIELDS}
        for f, v in self._values.items():
            setattr(PyriSandboxContext, f, v)
        try:
            return fn(*args)
        finally:
            for f, v in saved.items():
                setattr(PyriSandboxContext, f, v)


MAX_PROCEDURE_CALL_DEPTH = 64
"""How deeply procedures may call other procedures in one run"""


def call_procedure(name, fn, args=()):
    """Call a procedure from inside a running procedure.

    Shared with the caller: the run's services (node, device_manager, print_func, action_runner) and context_vars.
    Per call: proc_result. The called procedure starts with no result, the caller's result is restored on return, and
    the called procedure's result code (default "SUCCESS") becomes the caller's proc_last_result. Procedures don't
    return data, so the return value is always None.
    """
    ctx = PyriSandboxContext
    stack = ctx.call_stack
    if len(stack) >= MAX_PROCEDURE_CALL_DEPTH:
        raise RecursionError(
            f"Procedure calls are nested more than {MAX_PROCEDURE_CALL_DEPTH} deep: {' > '.join(stack[:3])} > ..."
        )
    saved_result = ctx.proc_result
    saved_last_result = ctx.proc_last_result
    stack.append(name)
    ctx.proc_result = None
    ctx.proc_last_result = None
    try:
        fn(*args)
        callee_result = ctx.proc_result
        if callee_result is not None and not isinstance(callee_result, str):
            raise TypeError(f'The result of procedure "{name}" must be a string')
    except BaseException:
        if ctx.error_call_path is None:
            ctx.error_call_path = list(stack)
        raise
    finally:
        stack.pop()
        ctx.proc_result = saved_result
        ctx.proc_last_result = saved_last_result
    ctx.proc_last_result = callee_result if callee_result is not None else "SUCCESS"
    return None


class PyriSandboxContextScope:
    def __init__(self, node, device_manager, print_func, action_runner, procedure_name=None):
        self._node = node
        self._device_manager = device_manager
        self._print_func = print_func
        self._action_runner = action_runner
        self._procedure_name = procedure_name

    def __enter__(self):
        PyriSandboxContext.node = self._node
        PyriSandboxContext.device_manager = self._device_manager
        PyriSandboxContext.print_func = self._print_func
        PyriSandboxContext.action_runner = self._action_runner
        PyriSandboxContext.context_vars = dict()
        PyriSandboxContext.proc_result = None
        PyriSandboxContext.proc_last_result = None
        PyriSandboxContext.call_stack = [self._procedure_name] if self._procedure_name is not None else []
        PyriSandboxContext.error_call_path = None

    def __exit__(self, type_, value, traceback):
        PyriSandboxContext.node = None
        PyriSandboxContext.device_manager = None
        PyriSandboxContext.print_func = None
        PyriSandboxContext.action_runner = None
        PyriSandboxContext.context_vars = dict()
        PyriSandboxContext.proc_result = None
        PyriSandboxContext.proc_last_result = None
        PyriSandboxContext.call_stack = []
        PyriSandboxContext.error_call_path = None


_PHYSICAL_ACTION_ATTR = "_pyri_physical_action"


class PhysicalActionNotAllowedError(RR.InvalidOperationException):
    """A function marked @physical_action was called in a run that doesn't allow physical actions (an MCP read
    subtool)"""


def physical_action(func):
    """Mark a sandbox function that moves hardware (a robot motion, a gripper). Optional, but plugins should mark
    theirs.

    Runs that don't allow physical actions, such as the MCP server's read subtools, refuse a marked function before it
    does anything: it raises PhysicalActionNotAllowedError. Editors and the MCP server show the mark.

        @physical_action
        def robot_movej(...):
            ...
    """

    if is_physical_action(func):
        return func

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        check_physical_action_allowed(getattr(func, "__name__", "This function"))
        return func(*args, **kwargs)

    setattr(wrapper, _PHYSICAL_ACTION_ATTR, True)
    return wrapper


def is_physical_action(func) -> bool:
    """Whether func is marked @physical_action"""
    return bool(getattr(func, _PHYSICAL_ACTION_ATTR, False))


def check_physical_action_allowed(what="This function"):
    """Raise PhysicalActionNotAllowedError if the current run doesn't allow physical actions. Outside a run (no
    action runner), nothing is checked."""
    runner = PyriSandboxContext.action_runner
    if runner is not None and not runner.allow_physical_actions:
        raise PhysicalActionNotAllowedError(
            f"{what} moves hardware, which this run doesn't allow (it is a read subtool): use a run subtool or a "
            "procedure"
        )


class PyriSandboxActionRunner:
    def __init__(self, allow_physical_actions=True):
        self.lock = threading.RLock()
        # Whether functions marked @physical_action may run: false for the MCP server's read subtools
        self.allow_physical_actions = bool(allow_physical_actions)
        # Notified, with the lock held, when an action ends or is stopped, and by abort() and wake()
        self._cond = threading.Condition(self.lock)
        self._runners = dict()
        # Background actions that ended with an error the procedure hasn't seen yet, by device nickname, in the order
        # they failed. The next wait for the device, the next action on it, or the end of the run raises the error.
        self._failed = dict()
        self._abort = False
        # Set by wake(): the waits call pause_point
        self._wake = False
        # Called in the procedure's thread by a wait that wake() woke, with no arguments: pauses the procedure there
        # if a pause was requested, and returns the seconds it was paused (0 if it wasn't). Set by the sandbox.
        self.pause_point = None
        # Open cancel scopes: abort() calls their callbacks
        self._cancel_scopes = []
        # The actions abort() stopped, for wait_aborted()
        self._aborted = []

    def run_action(self, nickname, gen, wait=False):
        with self.lock:
            if self._abort:
                raise RR.OperationAbortedException("Procedure has been aborted")
            failed = self._failed.pop(nickname, None)
            if failed is not None:
                failed.reported = True
                raise failed.error
            current_r = self._runners.get(nickname, None)
            if current_r is not None:
                if current_r.running:
                    raise RR.InvalidOperationException(f"Device {nickname} already running action")
            r = PyriSandboxActionRunnerInst(self, nickname, gen, wait)
            self._runners[nickname] = r
        # Outside the lock: with wait=True this blocks for the whole action, and abort() needs the lock
        r.run()

    def _run_complete(self, inst, err):
        with self.lock:
            # Only if the entry is still this instance: a newer action on the device may have replaced it
            if self._runners.get(inst.nickname) is inst:
                del self._runners[inst.nickname]
            if inst.error is not None and not inst.reported:
                self._failed[inst.nickname] = inst
            if inst.error is not None and not inst.stopping and not self._abort:
                # The action failed on its own (a robot fault): stop the other devices' actions too
                for v in list(self._runners.values()):
                    v.abort(
                        RR.OperationAbortedException(f'Stopped because the action on device "{inst.nickname}" failed')
                    )

    def _report(self, insts):
        """Raise the first error of insts the procedure hasn't seen, and print the others (only one can be raised)"""
        with self.lock:
            errors = []
            for inst in insts:
                if inst.error is None or inst.reported:
                    continue
                inst.reported = True
                if self._failed.get(inst.nickname) is inst:
                    del self._failed[inst.nickname]
                errors.append(inst)
        if not errors:
            return
        print_func = PyriSandboxContext.print_func
        if print_func is not None:
            for inst in errors[1:]:
                print_func(f'Action on device "{inst.nickname}" failed: {type(inst.error).__name__}: {inst.error}')
        raise errors[0].error

    def wake(self):
        """Wake the procedure's waits (sleep and the waits for actions), so the procedure can pause in the debugger
        while it waits: each calls pause_point, then waits on. Any thread."""
        with self.lock:
            self._wake = True
            self._cond.notify_all()

    def _wait_until(self, done, timeout):
        """Wait in the procedure's thread until done() (called with the lock held) is true, or timeout seconds pass.
        The time the procedure is paused (pause_point) doesn't count. Returns whether done() is true. Raises
        OperationAbortedException if the procedure is stopped first."""
        deadline = time.monotonic() + max(float(timeout), 0.0)
        while True:
            with self.lock:
                while True:
                    if done():
                        return True
                    if self._abort:
                        raise RR.OperationAbortedException("Procedure has been stopped")
                    if self._wake:
                        self._wake = False
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return False
                    self._cond.wait(remaining)
            # Outside the lock: the procedure may stay paused for a long time
            pause_point = self.pause_point
            if pause_point is not None:
                deadline += pause_point()

    def wait_for_completion(self, nickname, timeout):
        with self.lock:
            d = self._runners.get(nickname, None) or self._failed.get(nickname, None)
            if d is None:
                return
        d.wait_for_completion(timeout)
        self._report([d])

    def wait_for_completion_all(self, timeout):
        with self.lock:
            runners = list(self._failed.values()) + list(self._runners.values())
        if not self._wait_until(lambda: all(r.evt.is_set() for r in runners), timeout):
            raise RR.OperationTimeoutException("Timeout waiting for all actions to finish")
        self._report(runners)

    def raise_unreported_errors(self):
        """At the end of a run: fail it if a background action failed and the procedure never waited for it. Actions
        stopped because another one failed don't count: the run fails for the one that failed, if it wasn't seen."""
        with self.lock:
            failed = [inst for inst in self._failed.values() if not inst.stopping]
        try:
            self._report(failed)
        except Exception as e:
            nickname = next(inst.nickname for inst in failed if inst.error is e)
            raise RR.OperationFailedException(
                f'Action on device "{nickname}" failed, and the procedure didn\'t wait for it: {type(e).__name__}: {e}'
            ) from e

    def stop_running_actions(self):
        """At the end of a run: stop the actions still running. The procedure ended without waiting for them."""
        with self.lock:
            running = [v for v in self._runners.values() if v.running and not v.stopping]
            for v in running:
                v.abort(RR.OperationAbortedException("Stopped because the procedure ended"))
                v.reported = True
        print_func = PyriSandboxContext.print_func
        if print_func is not None:
            for v in running:
                print_func(f'Stopped the action on device "{v.nickname}": the procedure ended without waiting for it')

    def sleep(self, seconds):
        """Wait, waking as soon as the procedure is stopped (OperationAbortedException). The time the procedure is
        paused in the debugger doesn't count."""
        self._wait_until(lambda: False, seconds)

    def run_call(self, nickname, func, wait=True, cancel=None):
        """Run a blocking call as an action of a device, for a sandbox function. It is handled like a device action
        (run_action): one action per device at a time, its error is raised once (at once with wait=True, else at the
        next wait for the device or action on it, or at the end of the run), it stops the other devices' actions when
        it fails, and it is stopped when another device's action fails, when the procedure is stopped and, with
        wait=False, when the procedure ends.

        func is a function, run with no arguments, or an object with a run() method and an optional cancel() method.
        cancel (for a function) or func.cancel() is called when the call is stopped: it must make the call return.
        It is called at most once, in its own thread, and not at all if the call was stopped before it started. The
        call, and with it the device's action, ends only after cancel has returned.

        With wait=True the call runs in the procedure's thread, and run_call returns its result; a stopped call
        raises OperationAbortedException. With wait=False it runs in a new thread, run_call returns None at once, and
        cancel is required. The result of a background call isn't kept: the object can keep it.
        """
        run = getattr(func, "run", None)
        if callable(run):
            obj_cancel = getattr(func, "cancel", None)
            if cancel is not None and obj_cancel is not None:
                raise TypeError("run_call: pass cancel or an object with a cancel() method, not both")
            cancel = cancel if cancel is not None else obj_cancel
        elif callable(func):
            run = func
        else:
            raise TypeError("run_call: func must be callable, or an object with a run() method")
        if not wait and cancel is None:
            raise RR.InvalidArgumentException(
                "run_call with wait=False needs a cancel function: a background call must be stoppable"
            )
        call = _CallAction(run, cancel)
        self.run_action(nickname, call, wait)
        if wait:
            return call.result
        return None

    def cancel_scope(self, on_cancel):
        """A context manager for a sandbox function that makes a blocking call. If the procedure is stopped while the
        block runs, on_cancel() is called once, in the thread that stops the procedure; it must make the blocking call
        return (a cancel request, a halt, closing a connection). The block then raises OperationAbortedException, as a
        stopped action does. Entering the block after the procedure was stopped raises at once.

            with PyriSandboxContext.action_runner.cancel_scope(lambda: camera.cancel_capture()):
                image = camera.capture()
        """
        return _CancelScope(self, on_cancel)

    def wait_aborted(self, timeout=5.0):
        """After abort(): wait until the devices answered the aborts of their actions, at most timeout seconds. For
        a process that exits next (pyri-run), so the aborts are sent before it closes its connections."""
        with self.lock:
            insts = list(self._aborted)
        deadline = time.monotonic() + timeout
        for inst in insts:
            inst.abort_sent.wait(max(deadline - time.monotonic(), 0))

    def abort(self):
        with self.lock:
            self._abort = True
            self._aborted.extend(v for v in self._runners.values() if v.running)
            self._cond.notify_all()
            for v in self._runners.values():
                v.abort(RR.OperationAbortedException("Procedure has been stopped"))
            scopes = [c for c in self._cancel_scopes if not c.cancelled]
            for c in scopes:
                c.cancelled = True
        # Outside the lock: a callback may make a request that waits for the procedure's thread
        for c in scopes:
            try:
                # With the procedure's context, as the scope's block has
                c.context.run(c.on_cancel)
            except Exception:
                _log.exception("Cancel callback of a sandbox function failed")


class _CallAction:
    """A blocking call (run_call), as a device action generator for PyriSandboxActionRunnerInst"""

    def __init__(self, run, cancel):
        self._run = run
        self._cancel = cancel
        self._lock = threading.Lock()
        self._started = False
        self._finished = False
        self._cancel_requested = False
        self._cancel_thread = None
        self._next_called = False
        self.result = None
        # Created in the procedure's thread: the call and its cancel run with the procedure's context
        self._context = _ContextCopy()

    def _execute(self):
        with self._lock:
            if self._cancel_requested:
                raise RR.OperationAbortedException("Stopped before it started")
            self._started = True
        try:
            self.result = self._run()
        finally:
            with self._lock:
                self._finished = True
                t = self._cancel_thread
            # The call ends only after its cancel has returned
            if t is not None:
                t.join()

    def _do_cancel(self):
        try:
            self._cancel()
        except Exception:
            _log.exception("Cancel callback of a sandbox function failed")

    # Generator, as PyriSandboxActionRunnerInst uses it

    def Next(self):
        # wait=True: the first Next runs the call, the second ends the action
        if self._next_called:
            raise RR.StopIterationException("")
        self._next_called = True
        self._execute()

    def AsyncNext(self, param, handler):
        # wait=False: the call runs in its own thread, then ends the action
        def run():
            try:
                self._context.run(self._execute)
            except Exception as e:
                handler(None, e)
                return
            handler(None, RR.StopIterationException(""))

        threading.Thread(target=run, daemon=True, name="pyri-sandbox-run-call").start()

    def AsyncAbort(self, handler):
        # Called with the action runner's lock held: cancel runs in its own thread
        with self._lock:
            if self._cancel_requested:
                return
            self._cancel_requested = True
            if not self._started or self._finished or self._cancel is None:
                return
            self._cancel_thread = threading.Thread(
                target=self._context.run, args=(self._do_cancel,), daemon=True, name="pyri-sandbox-cancel"
            )
            self._cancel_thread.start()


class _CancelScope:
    def __init__(self, runner, on_cancel):
        self._runner = runner
        self.on_cancel = on_cancel
        self.cancelled = False
        # Created in the procedure's thread (cancel_scope): on_cancel runs with the procedure's context
        self.context = _ContextCopy()

    def __enter__(self):
        with self._runner.lock:
            if self._runner._abort:
                raise RR.OperationAbortedException("Procedure has been stopped")
            self._runner._cancel_scopes.append(self)
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        with self._runner.lock:
            self._runner._cancel_scopes.remove(self)
            cancelled = self.cancelled
        if cancelled:
            # Whatever the cancelled call returned or raised: the procedure was stopped
            raise RR.OperationAbortedException("Procedure has been stopped") from exc_value
        return False


class _NoCancelScope:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False


def cancel_scope(on_cancel):
    """PyriSandboxActionRunner.cancel_scope of the running procedure. Outside a procedure run (a sandbox function
    called from a test or a script) the block just runs."""
    runner = PyriSandboxContext.action_runner
    if runner is None:
        return _NoCancelScope()
    return runner.cancel_scope(on_cancel)


class PyriSandboxActionRunnerInst:
    def __init__(self, parent, nickname, gen, wait):
        self._parent = parent
        self._gen = gen
        self._wait = wait
        self.running = True
        self.nickname = nickname
        self.error = None
        # The procedure has seen self.error: raised from run(), a wait, or the next action on the device
        self.reported = False
        # The runner stopped the action (abort): self.error says why
        self.stopping = False
        self.evt = threading.Event()
        # Set when the device answered the abort (abort()), or there was nothing to abort
        self.abort_sent = threading.Event()
        self.abort_sent.set()

    def run(self):
        try:
            with self._parent.lock:
                self.running = True
            if self._wait is False:
                self._gen.AsyncNext(None, self._async_next_handler)
                return

            while True:
                with self._parent.lock:
                    if self.stopping:
                        raise self.error
                try:
                    # TODO: Watch for motion verification requests
                    self._gen.Next()
                except RR.StopIterationException:
                    break
        except BaseException as e:
            if not isinstance(e, Exception):
                # KeyboardInterrupt or SystemExit in the procedure's thread (pyri-run's Ctrl+C) while the action ran:
                # the device still runs it, so stop it before the process goes on (synchronously: it may exit next)
                self._abort_generator()
            with self._parent.lock:
                # Raised here, so the procedure sees it
                self.reported = True
                self._done(e)
                stopping = self.stopping
                error = self.error
            if stopping and isinstance(e, Exception) and error is not e:
                # Stopped: the procedure sees why, whatever the stopped action raised
                raise error from e
            raise
        else:
            with self._parent.lock:
                self._done(None)

    def _async_next_handler(self, state, err):
        with self._parent.lock:
            if not self.running:
                return
            if err:
                # StopIterationException is the normal end
                self._done(err)
                return
            if self.stopping:
                self._done(self.error)
                try:
                    self._gen.AsyncAbort(lambda e: None)
                except Exception:
                    pass
                return
            try:
                # TODO: Show user verification before Next?
                self._gen.AsyncNext(None, self._async_next_handler)
            except Exception as e:
                self._done(e)

    def _done(self, err):
        """End the action. Call with the parent's lock held. Only the first call has an effect."""
        if not self.running:
            return
        # A stopped action keeps the reason it was stopped, whatever the service answers
        if err is not None and self.error is None:
            if not isinstance(err, RR.StopIterationException):
                self.error = err
        self.running = False
        self._parent._run_complete(self, err)
        self.evt.set()
        self._parent._cond.notify_all()

    def wait_for_completion(self, timeout=15.0):
        """Wait in the procedure's thread for the action to end (or be aborted). The parent raises its error."""
        if not self._parent._wait_until(self.evt.is_set, timeout):
            raise RR.OperationTimeoutException(f"Wait for device {self.nickname} timed out")

    def abort(self, error):
        """Stop the action: error is why (call with the parent's lock held). Only the first call has an effect."""
        if self.stopping or not self.running:
            return
        self.stopping = True
        self.error = error
        self.evt.set()
        self._parent._cond.notify_all()
        self.abort_sent.clear()
        try:
            self._gen.AsyncAbort(lambda e: self.abort_sent.set())
        except Exception:
            self.abort_sent.set()

    def _abort_generator(self):
        """Abort the device's action and wait for the answer"""
        try:
            abort = getattr(self._gen, "Abort", None)
            if abort is not None:
                abort()
            else:
                done = threading.Event()
                self._gen.AsyncAbort(lambda e: done.set())
                done.wait(5)
        except Exception:
            pass
