"""PyriSandboxActionRunner: device actions (Robot Raconteur generators) run by sandbox procedures"""

import threading

import pytest
import RobotRaconteur as RR

from pyri.sandbox_context import PyriSandboxActionRunner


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
