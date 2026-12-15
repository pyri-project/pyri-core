import collections
import threading
import time

import pytest
import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC
from pyri.plugins import robdef as robdef_plugins
from pyri.sandbox.pyri_sandbox import PyriSandboxOutputGenerator


class _Parent:
    def __init__(self, node):
        self._node = node
        self._output = collections.deque(maxlen=5)
        self._output_evt = threading.Condition()


@pytest.fixture
def parent():
    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    yield _Parent(node)
    node.Shutdown()


@pytest.mark.parametrize("end", ["Close", "Abort"])
def test_output_generator_close_while_waiting(parent, end):
    gen = PyriSandboxOutputGenerator(parent)
    gen.Next()  # the first call returns at once
    result = {}

    def wait():
        t = time.monotonic()
        try:
            gen.Next()
        except RR.StopIterationException:
            result["stopped"] = time.monotonic() - t

    th = threading.Thread(target=wait)
    th.start()
    time.sleep(0.2)
    getattr(gen, end)()
    th.join(5)
    assert "stopped" in result and result["stopped"] < 3
    with pytest.raises(RR.StopIterationException):
        gen.Next()


def _print(parent, text):
    """What PyriSandbox._send_print does to the output buffer"""
    with parent._output_evt:
        o = parent._node.NewStructure("tech.pyri.sandbox.ProcedureOutput")
        o.output_number = parent._output[-1].output_number + 1 if parent._output else 1
        o.output = text
        parent._output.append(o)
        parent._output_evt.notify_all()


def _texts(lst):
    return [o.output for o in lst.output_list]


def test_output_generator_first_next_returns_at_once(parent):
    _print(parent, "old")
    gen = PyriSandboxOutputGenerator(parent)
    t = time.monotonic()
    assert _texts(gen.Next()) == []
    assert time.monotonic() - t < 1


def test_output_generator_starts_when_created(parent):
    """Output made between getf_output and the first Next() is not skipped, and older output is not sent"""
    _print(parent, "old")
    gen = PyriSandboxOutputGenerator(parent)
    _print(parent, "a")
    _print(parent, "b")
    lst = gen.Next()
    assert _texts(lst) == ["a", "b"]
    assert lst.first_output_number == 2


def test_output_generator_waits_for_new_output(parent):
    gen = PyriSandboxOutputGenerator(parent)
    assert _texts(gen.Next()) == []
    threading.Timer(0.2, _print, (parent, "later")).start()
    t = time.monotonic()
    assert _texts(gen.Next()) == ["later"]
    assert time.monotonic() - t < 5


def test_output_generator_batches(parent):
    gen = PyriSandboxOutputGenerator(parent)
    gen._max_output = 2
    for i in range(5):
        _print(parent, str(i))
    assert _texts(gen.Next()) == ["0", "1"]
    assert _texts(gen.Next()) == ["2", "3"]
    assert _texts(gen.Next()) == ["4"]


def test_output_from_history(parent):
    """getf_output_from: the kept output from a number on, then the new output; a gap shows as first_output_number"""
    for i in range(3):
        _print(parent, f"old{i}")
    gen = PyriSandboxOutputGenerator(parent, 0)
    assert _texts(gen.Next()) == ["old0", "old1", "old2"]
    _print(parent, "new")
    assert _texts(gen.Next()) == ["new"]

    gen = PyriSandboxOutputGenerator(parent, 3)
    lst = gen.Next()
    assert _texts(lst) == ["old2", "new"] and lst.first_output_number == 3

    # The buffer keeps the last 5: asking for number 1 gets the oldest kept, number 3
    for i in range(3):
        _print(parent, f"more{i}")
    lst = PyriSandboxOutputGenerator(parent, 1).Next()
    assert lst.first_output_number == 3
    assert _texts(lst) == ["old2", "new", "more0", "more1", "more2"]
