"""PyriSandboxActionRunner: device actions (Robot Raconteur generators) run by sandbox procedures"""

import threading
import time

import pytest
import RobotRaconteur as RR

from pyri.sandbox_context import PyriSandboxActionRunner, PyriSandboxContextScope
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
    """wait_for_completion_all raises the first failure and prints the others"""
    printed = []
    runner = PyriSandboxActionRunner()
    with PyriSandboxContextScope(None, None, printed.append, runner):
        gen1 = FakeGen()
        gen2 = FakeGen()
        runner.run_action("robot", gen1, False)
        runner.run_action("gripper", gen2, False)
        gen1.fail(RR.OperationFailedException("robot fault"))
        gen2.fail(RR.OperationFailedException("gripper fault"))
        with pytest.raises(RR.OperationFailedException, match="robot fault"):
            runner.wait_for_completion_all(1)
        assert len(printed) == 1 and "gripper" in printed[0] and "gripper fault" in printed[0]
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
    assert time.monotonic() - t0 >= 0.19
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
    assert time.monotonic() - t0 >= 0.19
