"""PyriSandboxActionRunner: device actions (Robot Raconteur generators) run by sandbox procedures"""

import threading
import time

import pytest
import RobotRaconteur as RR

from pyri.sandbox_context import PyriSandboxActionRunner, PyriSandboxContextScope, cancel_scope
from pyri.sandbox_functions.sandbox_functions import time_wait


class FakeGen:
    """A Robot Raconteur generator. AsyncNext keeps the handler; the test calls step, finish or fail to answer it, as
    the service would."""

    def __init__(self, steps=0):
        # For Next (wait=True): how many steps before StopIterationException
        self.steps = steps
        self.next_calls = 0
        self.async_next_calls = 0
        self.async_abort_calls = 0
        self.handler = None
        # Raised by AsyncNext, from its next call on
        self.async_next_error = None

    def Next(self):
        self.next_calls += 1
        if self.next_calls > self.steps:
            raise RR.StopIterationException("done")

    def AsyncNext(self, param, handler):
        self.async_next_calls += 1
        if self.async_next_error is not None:
            raise self.async_next_error
        self.handler = handler

    def AsyncAbort(self, handler):
        self.async_abort_calls += 1

    def _answer(self, err):
        h = self.handler
        assert h is not None, "no AsyncNext pending"
        self.handler = None
        h(None, err)

    def step(self):
        """The pending AsyncNext returns: the action goes on"""
        self._answer(None)

    def finish(self):
        """The pending AsyncNext ends the generator normally"""
        self._answer(RR.StopIterationException("done"))

    def fail(self, err):
        """The pending AsyncNext fails, as when the robot faults"""
        self._answer(err)


def test_wait_true_runs_to_end():
    runner = PyriSandboxActionRunner()
    gen = FakeGen(steps=3)
    runner.run_action("robot", gen, True)
    assert gen.next_calls == 4
    assert runner._runners == {}


def test_background_normal_end():
    """A background action ends with StopIterationException: the wait returns, and AsyncNext isn't called again"""
    runner = PyriSandboxActionRunner()
    gen = FakeGen()
    runner.run_action("robot", gen, False)
    gen.step()
    gen.step()
    assert gen.async_next_calls == 3
    gen.finish()
    assert gen.async_next_calls == 3
    assert gen.handler is None
    assert runner._runners == {}
    runner.wait_for_completion("robot", 1)
    runner.wait_for_completion_all(1)


def test_async_next_raises_after_step():
    """AsyncNext raising ends the action once: no KeyError, and the device is free again"""
    runner = PyriSandboxActionRunner()
    gen = FakeGen()
    runner.run_action("robot", gen, False)
    gen.async_next_error = RR.ConnectionException("lost")
    gen.step()
    assert runner._runners == {}
    with pytest.raises(RR.ConnectionException):
        runner.wait_for_completion("robot", 1)
    gen2 = FakeGen()
    runner.run_action("robot", gen2, False)
    assert runner._runners["robot"].running


def test_async_next_raises_after_end():
    """The generator ended; AsyncNext would raise if called again. No KeyError from ending twice."""
    runner = PyriSandboxActionRunner()
    gen = FakeGen()
    runner.run_action("robot", gen, False)
    gen.async_next_error = RR.InvalidOperationException("generator ended")
    gen.finish()
    assert gen.async_next_calls == 1
    assert runner._runners == {}
    runner.wait_for_completion("robot", 1)


def test_late_callback_keeps_newer_entry():
    """A callback from an ended instance doesn't remove a newer action on the same device"""
    runner = PyriSandboxActionRunner()
    gen1 = FakeGen()
    runner.run_action("robot", gen1, False)
    old_handler = gen1.handler
    gen1.finish()
    gen2 = FakeGen()
    runner.run_action("robot", gen2, False)
    new = runner._runners["robot"]
    old_handler(None, RR.StopIterationException("late"))
    old_handler(None, RR.ConnectionException("late"))
    assert runner._runners["robot"] is new
    old = gen1  # the old instance's generator got no more requests
    assert old.async_next_calls == 1


def test_already_running():
    runner = PyriSandboxActionRunner()
    runner.run_action("robot", FakeGen(), False)
    with pytest.raises(RR.InvalidOperationException):
        runner.run_action("robot", FakeGen(), False)


def test_abort_background_action():
    """Abort sends AsyncAbort, and a wait raises OperationAbortedException"""
    runner = PyriSandboxActionRunner()
    gen = FakeGen()
    runner.run_action("robot", gen, False)
    errors = []

    def wait():
        try:
            runner.wait_for_completion("robot", 10)
        except Exception as e:
            errors.append(e)

    t = threading.Thread(target=wait)
    t.start()
    runner.abort()
    t.join(2)
    assert not t.is_alive()
    assert gen.async_abort_calls >= 1
    assert len(errors) == 1 and isinstance(errors[0], RR.OperationAbortedException)
    # The service answers the pending AsyncNext after the abort: no more requests
    gen.step()
    assert gen.async_next_calls == 1
    assert runner._runners == {}
    with pytest.raises(RR.OperationAbortedException):
        runner.run_action("robot", FakeGen(), False)


def _wait_in_thread(fn):
    """Start fn in a thread; returns (thread, list that gets fn's exception)"""
    errors = []

    def run():
        try:
            fn()
        except Exception as e:
            errors.append(e)

    t = threading.Thread(target=run)
    t.start()
    return t, errors


def test_background_fails_before_wait():
    """The robot faults before the procedure waits: the wait raises the error, once"""
    runner = PyriSandboxActionRunner()
    gen = FakeGen()
    runner.run_action("robot", gen, False)
    gen.step()
    fault = RR.OperationFailedException("robot fault")
    gen.fail(fault)
    assert runner._runners == {}
    with pytest.raises(RR.OperationFailedException) as e:
        runner.wait_for_completion("robot", 1)
    assert e.value is fault
    runner.wait_for_completion("robot", 1)
    runner.wait_for_completion_all(1)
    runner.raise_unreported_errors()


def test_background_fails_during_wait():
    runner = PyriSandboxActionRunner()
    gen = FakeGen()
    runner.run_action("robot", gen, False)
    t, errors = _wait_in_thread(lambda: runner.wait_for_completion("robot", 10))
    gen.step()
    gen.fail(RR.OperationFailedException("robot fault"))
    t.join(2)
    assert not t.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], RR.OperationFailedException)
    runner.raise_unreported_errors()


def test_wait_all_fails_during_wait():
    runner = PyriSandboxActionRunner()
    gen1 = FakeGen()
    gen2 = FakeGen()
    runner.run_action("robot", gen1, False)
    runner.run_action("gripper", gen2, False)
    t, errors = _wait_in_thread(lambda: runner.wait_for_completion_all(10))
    gen2.finish()
    gen1.fail(RR.OperationFailedException("robot fault"))
    t.join(2)
    assert not t.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], RR.OperationFailedException)
    runner.wait_for_completion_all(1)


def test_wait_all_several_failures():
    """wait_for_completion_all raises the first failure and prints the others. The first failure stops the other
    actions, so their own later faults are replaced by why they were stopped."""
    printed = []
    runner = PyriSandboxActionRunner()
    with PyriSandboxContextScope(None, None, printed.append, runner):
        gen1 = FakeGen()
        gen2 = FakeGen()
        runner.run_action("robot", gen1, False)
        runner.run_action("gripper", gen2, False)
        gen1.fail(RR.OperationFailedException("robot fault"))
        assert gen2.async_abort_calls == 1
        gen2.fail(RR.OperationFailedException("gripper fault"))
        with pytest.raises(RR.OperationFailedException, match="robot fault"):
            runner.wait_for_completion_all(1)
        assert len(printed) == 1
        assert 'device "gripper"' in printed[0] and 'Stopped because the action on device "robot" failed' in printed[0]
        runner.wait_for_completion_all(1)
        runner.raise_unreported_errors()


def test_next_action_raises_pending_error():
    """The next action on a device whose background action failed raises that error, once"""
    runner = PyriSandboxActionRunner()
    gen = FakeGen()
    runner.run_action("robot", gen, False)
    gen.fail(RR.OperationFailedException("robot fault"))
    gen2 = FakeGen()
    with pytest.raises(RR.OperationFailedException, match="robot fault"):
        runner.run_action("robot", gen2, False)
    assert gen2.async_next_calls == 0
    runner.run_action("robot", gen2, False)
    assert gen2.async_next_calls == 1
    # Other devices aren't affected
    runner.run_action("gripper", FakeGen(), True)


def test_unreported_error_at_end_of_run():
    runner = PyriSandboxActionRunner()
    gen = FakeGen()
    runner.run_action("robot", gen, False)
    gen.fail(RR.OperationFailedException("robot fault"))
    with pytest.raises(RR.OperationFailedException, match='device "robot" failed.*robot fault'):
        runner.raise_unreported_errors()
    runner.raise_unreported_errors()


def test_errors_raised_directly_arent_reported_again():
    """wait=True, or a background action whose first AsyncNext raises: run_action raises the error itself"""
    runner = PyriSandboxActionRunner()

    class FailingGen(FakeGen):
        def Next(self):
            raise RR.OperationFailedException("robot fault")

    with pytest.raises(RR.OperationFailedException):
        runner.run_action("robot", FailingGen(), True)
    gen = FakeGen()
    gen.async_next_error = RR.ConnectionException("lost")
    with pytest.raises(RR.ConnectionException):
        runner.run_action("gripper", gen, False)
    runner.wait_for_completion("robot", 1)
    runner.wait_for_completion_all(1)
    runner.raise_unreported_errors()
    runner.run_action("robot", FakeGen(), True)


def test_abort_during_blocking_action():
    """abort() reaches an action run with wait=True while Next blocks in the procedure's thread"""
    runner = PyriSandboxActionRunner()
    in_next = threading.Event()
    aborted = threading.Event()

    class BlockingGen(FakeGen):
        def Next(self):
            in_next.set()
            if not aborted.wait(5):
                raise RR.StopIterationException("done")
            raise RR.OperationAbortedException("aborted by the service")

        def AsyncAbort(self, handler):
            super().AsyncAbort(handler)
            aborted.set()

    gen = BlockingGen()
    t, errors = _wait_in_thread(lambda: runner.run_action("robot", gen, True))
    assert in_next.wait(2)
    t_abort, abort_errors = _wait_in_thread(runner.abort)
    t_abort.join(1)
    assert not t_abort.is_alive(), "abort() blocked until the action ended"
    assert gen.async_abort_calls == 1
    t.join(2)
    assert not t.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], RR.OperationAbortedException)
    assert runner._runners == {}


def test_sleep_wakes_on_abort():
    runner = PyriSandboxActionRunner()
    t0 = time.monotonic()
    t, errors = _wait_in_thread(lambda: runner.sleep(30))
    time.sleep(0.1)
    runner.abort()
    t.join(2)
    assert not t.is_alive()
    assert time.monotonic() - t0 < 1
    assert len(errors) == 1 and isinstance(errors[0], RR.OperationAbortedException)
    # Already stopped: raises at once
    with pytest.raises(RR.OperationAbortedException):
        runner.sleep(30)


def test_sleep_runs_full_time():
    runner = PyriSandboxActionRunner()
    t0 = time.monotonic()
    runner.sleep(0.2)
    assert time.monotonic() - t0 >= 0.15  # Windows clocks tick every ~16 ms
    runner.sleep(0)
    runner.sleep(-1)


def test_time_wait_wakes_on_abort():
    runner = PyriSandboxActionRunner()

    def proc():
        with PyriSandboxContextScope(None, None, print, runner):
            time_wait(30)

    t0 = time.monotonic()
    t, errors = _wait_in_thread(proc)
    time.sleep(0.1)
    runner.abort()
    t.join(2)
    assert not t.is_alive()
    assert time.monotonic() - t0 < 1
    assert len(errors) == 1 and isinstance(errors[0], RR.OperationAbortedException)


def test_time_wait_without_action_runner():
    t0 = time.monotonic()
    time_wait(0.2)
    assert time.monotonic() - t0 >= 0.15  # Windows clocks tick every ~16 ms


def test_failure_stops_other_actions():
    """A failed action stops the other devices' actions; a wait for one of them raises why it was stopped"""
    runner = PyriSandboxActionRunner()
    robot = FakeGen()
    gripper = FakeGen()
    conveyor = FakeGen()
    runner.run_action("robot", robot, False)
    runner.run_action("gripper", gripper, False)
    runner.run_action("conveyor", conveyor, False)
    gripper.fail(RR.OperationFailedException("gripper fault"))
    assert robot.async_abort_calls == 1 and conveyor.async_abort_calls == 1
    assert gripper.async_abort_calls == 0
    # The robot's service answers its pending AsyncNext: no new step
    robot.step()
    assert robot.async_next_calls == 1
    with pytest.raises(RR.OperationAbortedException, match='Stopped because the action on device "gripper" failed'):
        runner.wait_for_completion("robot", 1)
    with pytest.raises(RR.OperationFailedException, match="gripper fault"):
        runner.wait_for_completion("gripper", 1)
    # The conveyor was stopped too, and never answered: the wait doesn't hang
    with pytest.raises(RR.OperationAbortedException):
        runner.wait_for_completion("conveyor", 1)
    # New actions can start: the procedure may recover
    runner.run_action("robot", FakeGen(), True)


def test_blocking_failure_stops_background_actions():
    """An action run with wait=True that fails raises in the procedure and stops the background actions"""
    runner = PyriSandboxActionRunner()
    gripper = FakeGen()
    runner.run_action("gripper", gripper, False)

    class FailingGen(FakeGen):
        def Next(self):
            raise RR.OperationFailedException("robot fault")

    with pytest.raises(RR.OperationFailedException, match="robot fault"):
        runner.run_action("robot", FailingGen(), True)
    assert gripper.async_abort_calls == 1
    gripper.step()
    with pytest.raises(RR.OperationAbortedException, match='device "robot" failed'):
        runner.wait_for_completion("gripper", 1)


def test_actions_stopped_by_a_seen_failure_dont_fail_the_run():
    """The procedure saw the failure (and handled it): the actions it stopped don't fail the run at the end"""
    runner = PyriSandboxActionRunner()
    robot = FakeGen()
    gripper = FakeGen()
    runner.run_action("robot", robot, False)
    runner.run_action("gripper", gripper, False)
    gripper.fail(RR.OperationFailedException("gripper fault"))
    robot.step()
    with pytest.raises(RR.OperationFailedException):
        runner.wait_for_completion("gripper", 1)
    runner.raise_unreported_errors()


def test_unseen_failure_fails_the_run_not_the_stopped_actions():
    runner = PyriSandboxActionRunner()
    robot = FakeGen()
    gripper = FakeGen()
    runner.run_action("robot", robot, False)
    runner.run_action("gripper", gripper, False)
    gripper.fail(RR.OperationFailedException("gripper fault"))
    robot.step()
    with pytest.raises(RR.OperationFailedException, match='device "gripper" failed.*gripper fault'):
        runner.raise_unreported_errors()


def test_stop_running_actions_at_end():
    """The procedure ends without waiting: its running actions are stopped, with a message, and that isn't an error"""
    printed = []
    runner = PyriSandboxActionRunner()
    with PyriSandboxContextScope(None, None, printed.append, runner):
        robot = FakeGen()
        runner.run_action("robot", robot, False)
        done = FakeGen()
        runner.run_action("gripper", done, False)
        done.finish()
        runner.stop_running_actions()
        assert robot.async_abort_calls == 1 and done.async_abort_calls == 0
        assert printed == ['Stopped the action on device "robot": the procedure ended without waiting for it']
        robot.step()
        assert robot.async_next_calls == 1
        assert runner._runners == {}
        runner.raise_unreported_errors()
        runner.stop_running_actions()
        assert len(printed) == 1


def test_procedure_stop_keeps_its_reason():
    """Stopping the procedure after an action failed: the stopped actions keep the first reason"""
    runner = PyriSandboxActionRunner()
    robot = FakeGen()
    gripper = FakeGen()
    runner.run_action("robot", robot, False)
    runner.run_action("gripper", gripper, False)
    gripper.fail(RR.OperationFailedException("gripper fault"))
    runner.abort()
    assert robot.async_abort_calls == 1
    with pytest.raises(RR.OperationAbortedException, match='device "gripper" failed'):
        runner.wait_for_completion("robot", 1)


class _BlockingCall:
    """A synchronous call that blocks until cancelled (or 10 s); cancel makes it raise, as a cancelled request does"""

    def __init__(self):
        self.cancelled = threading.Event()
        self.cancel_calls = 0

    def __call__(self):
        if self.cancelled.wait(10):
            raise RR.OperationAbortedException("request cancelled")
        return "done"

    def cancel(self):
        self.cancel_calls += 1
        self.cancelled.set()


def test_cancel_scope_cancels_blocking_call():
    runner = PyriSandboxActionRunner()
    call = _BlockingCall()

    def proc():
        with runner.cancel_scope(call.cancel):
            return call()

    t, errors = _wait_in_thread(proc)
    time.sleep(0.1)
    t0 = time.monotonic()
    runner.abort()
    t.join(2)
    assert not t.is_alive()
    assert time.monotonic() - t0 < 0.5
    assert call.cancel_calls == 1
    assert len(errors) == 1 and isinstance(errors[0], RR.OperationAbortedException)
    assert "Procedure has been stopped" in str(errors[0])
    assert isinstance(errors[0].__cause__, RR.OperationAbortedException)
    runner.abort()
    assert call.cancel_calls == 1
    assert runner._cancel_scopes == []


def test_cancel_scope_call_returns_anyway():
    """The cancelled call returns normally (it ignored the cancel): the block still raises, the run was stopped"""
    runner = PyriSandboxActionRunner()
    called = []
    with pytest.raises(RR.OperationAbortedException):
        with runner.cancel_scope(lambda: called.append(1)):
            runner.abort()
    assert called == [1]


def test_cancel_scope_not_stopped():
    runner = PyriSandboxActionRunner()
    call = _BlockingCall()
    call.cancelled.set()
    with pytest.raises(RR.OperationAbortedException, match="request cancelled"):
        # The call's own error passes through
        with runner.cancel_scope(call.cancel):
            call()
    with runner.cancel_scope(call.cancel):
        pass
    assert runner._cancel_scopes == []
    # Closed scopes aren't called
    runner.abort()
    assert call.cancel_calls == 0


def test_cancel_scope_after_stop():
    runner = PyriSandboxActionRunner()
    runner.abort()
    ran = []
    with pytest.raises(RR.OperationAbortedException):
        with runner.cancel_scope(lambda: ran.append("cancel")):
            ran.append("body")
    assert ran == []


def test_cancel_scope_nested_and_failing_callback():
    """Every open scope is cancelled; a callback that raises doesn't keep the others, or the actions, from stopping"""
    runner = PyriSandboxActionRunner()
    gen = FakeGen()
    runner.run_action("robot", gen, False)
    called = []

    def bad():
        called.append("bad")
        raise RuntimeError("cancel failed")

    with pytest.raises(RR.OperationAbortedException):
        with runner.cancel_scope(lambda: called.append("outer")):
            with pytest.raises(RR.OperationAbortedException):
                with runner.cancel_scope(bad):
                    runner.abort()
    assert sorted(called) == ["bad", "outer"]
    assert gen.async_abort_calls == 1


def test_cancel_callback_runs_outside_lock():
    """The callback may wait for another thread that needs the runner's lock"""
    runner = PyriSandboxActionRunner()
    got_lock = []

    def cancel():
        def other():
            ok = runner.lock.acquire(timeout=1)
            got_lock.append(ok)
            if ok:
                runner.lock.release()

        t = threading.Thread(target=other)
        t.start()
        t.join(2)

    with pytest.raises(RR.OperationAbortedException):
        with runner.cancel_scope(cancel):
            runner.abort()
    assert got_lock == [True]


def test_cancel_scope_outside_run():
    """Outside a procedure run, the module-level cancel_scope just runs the block"""
    with cancel_scope(lambda: None):
        x = 1
    assert x == 1
    runner = PyriSandboxActionRunner()
    with PyriSandboxContextScope(None, None, print, runner):
        with pytest.raises(RR.OperationAbortedException):
            with cancel_scope(lambda: None):
                runner.abort()


class _Call:
    """A run_call object: run() blocks until cancelled, finished, or 10 s"""

    def __init__(self, cancel_delay=0.0):
        self.release = threading.Event()
        self.started = threading.Event()
        self.cancel_calls = 0
        self.cancel_done_at = None
        self.cancel_delay = cancel_delay
        self.fail_with = None
        self.cancelled = False

    def run(self):
        self.started.set()
        self.release.wait(10)
        if self.cancelled:
            raise RR.OperationAbortedException("request cancelled")
        if self.fail_with is not None:
            raise self.fail_with
        return "result"

    def cancel(self):
        self.cancel_calls += 1
        time.sleep(self.cancel_delay)
        self.cancelled = True
        self.cancel_done_at = time.monotonic()
        self.release.set()


def test_run_call_function():
    runner = PyriSandboxActionRunner()
    assert runner.run_call("camera", lambda: 42) == 42
    assert runner._runners == {}
    with pytest.raises(ZeroDivisionError):
        runner.run_call("camera", lambda: 1 / 0)
    # Raised at once: not again at a wait
    runner.wait_for_completion("camera", 1)
    runner.raise_unreported_errors()


def test_run_call_object_wait():
    runner = PyriSandboxActionRunner()
    call = _Call()
    call.release.set()
    assert runner.run_call("camera", call) == "result"
    assert call.cancel_calls == 0


def test_run_call_stopped_while_running():
    """Stop calls cancel once; run_call returns after cancel has returned, raising why it was stopped"""
    runner = PyriSandboxActionRunner()
    call = _Call(cancel_delay=0.2)
    out = {}

    def proc():
        try:
            runner.run_call("camera", call)
        except Exception as e:
            out["err"] = e
        out["returned_at"] = time.monotonic()

    t = threading.Thread(target=proc)
    t.start()
    assert call.started.wait(2)
    runner.abort()
    t.join(2)
    assert not t.is_alive()
    assert call.cancel_calls == 1
    assert out["returned_at"] >= call.cancel_done_at
    assert isinstance(out["err"], RR.OperationAbortedException)
    assert "Procedure has been stopped" in str(out["err"])
    assert "request cancelled" in str(out["err"].__cause__)
    runner.abort()
    assert call.cancel_calls == 1


def test_run_call_function_with_cancel_argument():
    runner = PyriSandboxActionRunner()
    call = _Call()
    t, errors = _wait_in_thread(lambda: runner.run_call("camera", call.run, cancel=call.cancel))
    assert call.started.wait(2)
    runner.abort()
    t.join(2)
    assert call.cancel_calls == 1
    assert len(errors) == 1 and isinstance(errors[0], RR.OperationAbortedException)


def test_run_call_arguments():
    runner = PyriSandboxActionRunner()
    with pytest.raises(TypeError):
        runner.run_call("camera", _Call(), cancel=lambda: None)
    with pytest.raises(TypeError):
        runner.run_call("camera", 42)
    with pytest.raises(RR.InvalidArgumentException):
        runner.run_call("camera", lambda: None, wait=False)
    assert runner._runners == {}


def test_run_call_stopped_before_start():
    """Stopped before run(): neither run nor cancel is called"""
    runner = PyriSandboxActionRunner()
    runner.abort()
    call = _Call()
    with pytest.raises(RR.OperationAbortedException):
        runner.run_call("camera", call)
    assert not call.started.is_set() and call.cancel_calls == 0


def test_run_call_background():
    runner = PyriSandboxActionRunner()
    call = _Call()
    assert runner.run_call("camera", call, wait=False) is None
    assert call.started.wait(2)
    with pytest.raises(RR.InvalidOperationException):
        runner.run_call("camera", lambda: None)
    t, errors = _wait_in_thread(lambda: runner.wait_for_completion("camera", 5))
    time.sleep(0.1)
    assert t.is_alive()
    call.release.set()
    t.join(2)
    assert errors == []
    assert runner._runners == {}
    assert call.cancel_calls == 0


def test_run_call_background_failure():
    """A background call fails: the wait raises it, and the other devices' actions are stopped"""
    runner = PyriSandboxActionRunner()
    robot = FakeGen()
    runner.run_action("robot", robot, False)
    call = _Call()
    call.fail_with = RR.OperationFailedException("camera fault")
    runner.run_call("camera", call, wait=False)
    call.release.set()
    with pytest.raises(RR.OperationFailedException, match="camera fault"):
        runner.wait_for_completion("camera", 5)
    assert robot.async_abort_calls == 1


def test_run_call_cancelled_by_other_failure():
    """Another device's action fails: the background call is cancelled, and a wait for it raises why"""
    runner = PyriSandboxActionRunner()
    call = _Call()
    runner.run_call("camera", call, wait=False)
    assert call.started.wait(2)
    robot = FakeGen()
    runner.run_action("robot", robot, False)
    robot.fail(RR.OperationFailedException("robot fault"))
    with pytest.raises(RR.OperationAbortedException, match='Stopped because the action on device "robot" failed'):
        runner.wait_for_completion("camera", 5)
    assert _wait_for_value(lambda: call.cancel_calls == 1)
    # The device is free once the call has returned
    assert _wait_for_value(lambda: "camera" not in runner._runners)


def test_run_call_background_stopped_when_procedure_ends():
    printed = []
    runner = PyriSandboxActionRunner()
    with PyriSandboxContextScope(None, None, printed.append, runner):
        call = _Call()
        runner.run_call("camera", call, wait=False)
        assert call.started.wait(2)
        runner.stop_running_actions()
        assert _wait_for_value(lambda: call.cancel_calls == 1)
        assert printed == ['Stopped the action on device "camera": the procedure ended without waiting for it']
        assert _wait_for_value(lambda: runner._runners == {})
        runner.raise_unreported_errors()


def _wait_for_value(fn, timeout=2):
    t_end = time.monotonic() + timeout
    while time.monotonic() < t_end:
        if fn():
            return True
        time.sleep(0.01)
    return False


def test_sleep_pauses_on_wake():
    """wake() makes sleep call pause_point, and the time it was paused doesn't count"""
    runner = PyriSandboxActionRunner()
    paused = []

    def pause_point():
        paused.append(threading.get_ident())
        time.sleep(0.4)
        return 0.4

    runner.pause_point = pause_point
    t0 = time.monotonic()
    threading.Timer(0.1, runner.wake).start()
    runner.sleep(0.5)
    elapsed = time.monotonic() - t0
    assert paused == [threading.get_ident()]
    assert 0.85 < elapsed < 1.3, elapsed


def test_wake_without_pause_point_keeps_waiting():
    runner = PyriSandboxActionRunner()
    t0 = time.monotonic()
    threading.Timer(0.1, runner.wake).start()
    runner.sleep(0.4)
    assert 0.35 < time.monotonic() - t0 < 0.8


def test_wait_for_completion_pauses_on_wake():
    """A wait for an action pauses on wake(), then goes on waiting with the paused time left out of its timeout"""
    runner = PyriSandboxActionRunner()
    gen = FakeGen()
    runner.run_action("robot", gen, False)
    calls = []

    def pause_point():
        calls.append(1)
        time.sleep(0.5)
        return 0.5

    runner.pause_point = pause_point
    threading.Timer(0.1, runner.wake).start()
    threading.Timer(0.8, gen.finish).start()
    t0 = time.monotonic()
    # Without leaving out the paused time, this 0.5 s timeout would run out before the action ends at 0.8 s
    runner.wait_for_completion("robot", 0.5)
    assert calls == [1]
    assert 0.7 < time.monotonic() - t0 < 1.2


def test_wait_for_completion_all_pauses_on_wake():
    runner = PyriSandboxActionRunner()
    gens = [FakeGen(), FakeGen()]
    runner.run_action("robot", gens[0], False)
    runner.run_action("gripper", gens[1], False)
    runner.pause_point = lambda: (time.sleep(0.3), 0.3)[1]
    threading.Timer(0.1, runner.wake).start()
    threading.Timer(0.2, gens[0].finish).start()
    threading.Timer(0.5, gens[1].finish).start()
    runner.wait_for_completion_all(0.4)
    assert runner._runners == {}


def test_context_is_per_thread():
    """PyriSandboxContext belongs to the thread that runs the procedure: another thread sees no run"""
    from pyri.sandbox_context import PyriSandboxContext

    runner = PyriSandboxActionRunner()
    seen = {}
    entered = threading.Event()
    release = threading.Event()

    def procedure():
        with PyriSandboxContextScope("node", "dm", print, runner, procedure_name="main"):
            PyriSandboxContext.context_vars["active_robot"] = "robot2"
            entered.set()
            release.wait(5)
            seen["inside"] = (PyriSandboxContext.device_manager, PyriSandboxContext.call_stack)

    t = threading.Thread(target=procedure)
    t.start()
    assert entered.wait(5)
    seen["other"] = (
        PyriSandboxContext.device_manager,
        PyriSandboxContext.action_runner,
        dict(PyriSandboxContext.context_vars),
    )
    release.set()
    t.join(5)
    assert seen["other"] == (None, None, {})
    assert seen["inside"] == ("dm", ["main"])


def test_run_call_background_has_the_context():
    """A background call and its cancel run in other threads, with the procedure's context"""
    from pyri.sandbox_context import PyriSandboxContext

    runner = PyriSandboxActionRunner()
    seen = {}
    started = threading.Event()
    cancelled = threading.Event()

    class Call:
        def run(self):
            seen["run"] = (PyriSandboxContext.device_manager, PyriSandboxContext.context_vars.get("x"))
            started.set()
            cancelled.wait(5)

        def cancel(self):
            seen["cancel"] = PyriSandboxContext.device_manager
            cancelled.set()

    with PyriSandboxContextScope("node", "dm", print, runner, procedure_name="main"):
        PyriSandboxContext.context_vars["x"] = 1
        runner.run_call("camera", Call(), wait=False)
        assert started.wait(5)
    # The scope has ended in this thread; abort comes from another thread, as stop does
    t = threading.Thread(target=runner.abort)
    t.start()
    t.join(5)
    assert cancelled.wait(5)
    assert seen == {"run": ("dm", 1), "cancel": "dm"}


def test_cancel_scope_callback_has_the_context():
    from pyri.sandbox_context import PyriSandboxContext

    runner = PyriSandboxActionRunner()
    seen = {}
    done = threading.Event()

    def procedure():
        with PyriSandboxContextScope("node", "dm", print, runner, procedure_name="main"):
            try:
                with cancel_scope(lambda: seen.setdefault("cancel", PyriSandboxContext.device_manager)):
                    done.wait(5)
            except RR.OperationAbortedException:
                pass

    t = threading.Thread(target=procedure)
    t.start()
    assert _wait_for_value(lambda: runner._cancel_scopes)
    runner.abort()
    done.set()
    t.join(5)
    assert seen == {"cancel": "dm"}


def test_physical_action():
    from pyri.plugins.sandbox_functions import sandbox_functions_info
    from pyri.sandbox_context import PhysicalActionNotAllowedError, is_physical_action, physical_action

    calls = []

    @physical_action
    def robot_move(speed: float = 10):
        """Move"""
        calls.append(speed)
        return "moved"

    assert is_physical_action(robot_move) and physical_action(robot_move) is robot_move
    assert not is_physical_action(time_wait)
    info = {f["name"]: f for f in sandbox_functions_info({"robot_move": robot_move, "time_wait": time_wait})}
    assert info["robot_move"]["physical"] is True and info["time_wait"]["physical"] is False
    assert info["robot_move"]["full_signature"] == "robot_move(speed: float = 10)"

    # Outside a run: nothing to check
    assert robot_move(1) == "moved"

    runner = PyriSandboxActionRunner(allow_physical_actions=False)
    with PyriSandboxContextScope(None, None, print, runner):
        with pytest.raises(PhysicalActionNotAllowedError, match="robot_move moves hardware"):
            robot_move(2)
        runner.allow_physical_actions = True
        assert robot_move(3) == "moved"
    assert calls == [1, 3]
    assert PyriSandboxActionRunner().allow_physical_actions


class _InterruptedGen(FakeGen):
    """A blocking action whose Next is interrupted by Ctrl+C (KeyboardInterrupt in the procedure's thread)"""

    def __init__(self):
        super().__init__(steps=10)
        self.abort_calls = 0

    def Next(self):
        super().Next()
        if self.next_calls == 2:
            raise KeyboardInterrupt()

    def Abort(self):
        self.abort_calls += 1


def test_interrupted_blocking_action_is_aborted():
    """KeyboardInterrupt while a blocking action runs: the device's action is aborted (synchronously), then the
    interrupt goes on"""
    r = PyriSandboxActionRunner()
    gen = _InterruptedGen()
    with pytest.raises(KeyboardInterrupt):
        r.run_action("robot", gen, wait=True)
    assert gen.abort_calls == 1


class _AbortAnswerGen(FakeGen):
    """Keeps the AsyncAbort handler, to answer it later"""

    def AsyncAbort(self, handler):
        super().AsyncAbort(handler)
        self.abort_handler = handler


def test_wait_aborted():
    """wait_aborted waits until the devices answered the aborts that abort() sent"""
    r = PyriSandboxActionRunner()
    gen = _AbortAnswerGen()
    r.run_action("robot", gen, wait=False)
    r.abort()
    assert gen.async_abort_calls == 1
    t0 = time.monotonic()
    r.wait_aborted(timeout=0.3)
    assert time.monotonic() - t0 >= 0.25
    # The device answers: wait_aborted returns at once
    gen.abort_handler(None)
    t0 = time.monotonic()
    r.wait_aborted(timeout=5)
    assert time.monotonic() - t0 < 1
