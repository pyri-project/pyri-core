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
        self._output = []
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
