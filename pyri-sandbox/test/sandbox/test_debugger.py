"""The sandbox's debug object: breakpoints, pause, step, exceptions and variables of procedures and stored user
modules (Python 3.12+)"""

import json
import threading
import time

import pytest
import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC

from pyri.plugins import robdef as robdef_plugins
from pyri.sandbox import execution_state
from pyri.sandbox.execution_state import (
    HAS_MONITORING,
    RUN_STATE_COMPLETED,
    RUN_STATE_ERROR,
    RUN_STATE_PAUSED,
    RUN_STATE_STOPPED,
    STEP_INTO,
    STEP_OUT,
    STEP_OVER,
)
from pyri.sandbox.pyri_sandbox import PyriSandbox
from pyri.util.procedures import ACTION_STATUS_COMPLETE, ACTION_STATUS_RUNNING
from test_execution_state import _FakeDeviceManager, _FakeVariableStorage

pytestmark = pytest.mark.skipif(not HAS_MONITORING, reason="debugging needs Python 3.12+")


def _new_sandbox(**kw):
    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    storage = _FakeVariableStorage()
    sb = PyriSandbox(_FakeDeviceManager(storage), node=node, **kw)
    sb.storage = storage
    return sb, node


@pytest.fixture
def sandbox():
    sb, node = _new_sandbox()
    yield sb
    sb.stop_all()
    sb._close()
    node.Shutdown()


def _debug(sandbox):
    return sandbox.get_debug()[0]


def _run(sandbox, name, stepping=False):
    gen = _debug(sandbox).execute_procedure_stepping(name, []) if stepping else sandbox.execute_procedure(name, [])
    out = {}
    # The first status comes at once, before the procedure starts, with the run's number
    first = gen.Next()
    assert first.action_status == ACTION_STATUS_RUNNING and first.procedure_run_number > 0
    out["run_number"] = first.procedure_run_number

    def body():
        try:
            out["result"] = gen.Next()
            assert out["result"].action_status == ACTION_STATUS_COMPLETE
            assert out["result"].procedure_run_number == out["run_number"]
        except BaseException as e:  # noqa: B036
            out["exc"] = e

    t = threading.Thread(target=body, daemon=True)
    t.start()
    return t, out


def _wait(sandbox, cond, timeout=10, what="state"):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        s = sandbox._execution_state()
        if cond(s):
            return s
        time.sleep(0.01)
    raise AssertionError(f"Timed out waiting for {what}: {sandbox._execution_state()}")


def _paused(sandbox, last_pause_id=0, **kw):
    return _wait(sandbox, lambda s: s.run_state == RUN_STATE_PAUSED and s.pause_id != last_pause_id, what="pause", **kw)


def _where(state):
    f = state.frames[-1]
    return (f.source_type, f.source_name, f.function_name, f.line_number)


def _vars(sandbox, state, path="locals", frame_index=None):
    if frame_index is None:
        frame_index = len(state.frames) - 1
    return {v.display_name: v for v in _debug(sandbox).getf_frame_variables(state.pause_id, frame_index, path)}


def _finish(t, out):
    t.join(10)
    assert not t.is_alive(), "the run did not end"
    return out


def test_breakpoint_variables_and_resume(sandbox):
    sandbox.storage.add(
        "procedure",
        "main",
        ["procedure:pyri"],
        "def main():\n    a = 1\n    b = {'k': [1, 2]}\n    c = a + 1\n    print(c)\n",
    )
    dbg = _debug(sandbox)
    # Line 7 has no code: only line 4 is verified
    assert list(dbg.setf_breakpoints("test", "procedure", "main", [4, 7], [])) == [4]
    t, out = _run(sandbox, "main")
    s = _paused(sandbox)
    assert s.pause_reason == "breakpoint"
    assert _where(s) == ("procedure", "main", "main", 4)
    assert s.debug_supported
    scopes = _vars(sandbox, s, "")
    assert list(scopes) == ["Locals"]
    v = _vars(sandbox, s)
    assert v["a"].value == "1" and v["a"].type_name == "int" and not v["a"].expandable
    assert v["b"].expandable and "c" not in v
    # RestrictedPython's helpers (such as _print) are hidden
    assert sorted(v) == ["a", "b"]
    b = _vars(sandbox, s, v["b"].path)
    assert list(b) == ["['k']"] and b["['k']"].expandable
    k = _vars(sandbox, s, b["['k']"].path)
    assert [(n, x.value) for n, x in k.items()] == [("[0]", "1"), ("[1]", "2")]
    dbg.resume()
    out = _finish(t, out)
    assert list(out["result"].printed) == ["2"]
    # A pause_id of an earlier pause is refused
    with pytest.raises(RR.InvalidOperationException):
        dbg.getf_frame_variables(s.pause_id, 0, "locals")
    with pytest.raises(RR.InvalidOperationException):
        dbg.resume()


UM_ADD = (
    "from pyri.user_module import sandbox_function\n\n@sandbox_function\ndef m_add(x):\n    y = x + 1\n    return y\n"
)


def test_stepping_into_over_and_out_of_a_user_module(sandbox):
    sandbox.storage.add("user_module", "m", ["user_module:python"], UM_ADD)
    sandbox.storage.add(
        "procedure", "main", ["procedure:pyri"], "def main():\n    a = m_add(1)\n    b = a + 1\n    print(b)\n"
    )
    dbg = _debug(sandbox)
    t, out = _run(sandbox, "main", stepping=True)
    # Paused before the procedure's first line (not in the module's top-level code, which runs first)
    s = _paused(sandbox)
    assert s.pause_reason == "entry" and _where(s) == ("procedure", "main", "main", 2)
    dbg.step(STEP_INTO)
    s = _paused(sandbox, s.pause_id)
    assert s.pause_reason == "step" and _where(s) == ("user_module", "m", "m_add", 5)
    assert [f.source_name for f in s.frames] == ["main", "m"]
    assert _vars(sandbox, s)["x"].value == "1"
    # The module frame has globals too (no modules or functions)
    assert list(_vars(sandbox, s, "")) == ["Locals", "Globals"]
    dbg.step(STEP_OVER)
    s = _paused(sandbox, s.pause_id)
    assert _where(s) == ("user_module", "m", "m_add", 6)
    dbg.step(STEP_OUT)
    s = _paused(sandbox, s.pause_id)
    # The call's line has run: the caller's next line
    assert _where(s) == ("procedure", "main", "main", 3) and len(s.frames) == 1
    assert _vars(sandbox, s)["a"].value == "2"
    dbg.step(STEP_OVER)
    s = _paused(sandbox, s.pause_id)
    assert _where(s)[3] == 4
    dbg.resume()
    assert list(_finish(t, out)["result"].printed) == ["3"]
    assert sandbox._execution_state().run_state == RUN_STATE_COMPLETED


def test_step_over_a_call_stays_in_the_frame(sandbox):
    sandbox.storage.add("user_module", "m", ["user_module:python"], UM_ADD)
    sandbox.storage.add(
        "procedure", "main", ["procedure:pyri"], "def main():\n    a = m_add(1)\n    b = a + 1\n    print(b)\n"
    )
    dbg = _debug(sandbox)
    t, out = _run(sandbox, "main", stepping=True)
    s = _paused(sandbox)
    dbg.step(STEP_OVER)
    s = _paused(sandbox, s.pause_id)
    assert _where(s) == ("procedure", "main", "main", 3)
    dbg.resume()
    _finish(t, out)


BLOCKLY = {
    "blocks": {
        "languageVersion": 0,
        "blocks": [
            {
                "type": "procedures_defnoreturn",
                "id": "proc",
                "fields": {"NAME": "bl"},
                "inputs": {
                    "STACK": {
                        "block": {
                            "type": "variables_set",
                            "id": "set",
                            "fields": {"VAR": {"id": "v1"}},
                            "inputs": {"VALUE": {"block": {"type": "math_number", "fields": {"NUM": 3}}}},
                            "next": {
                                "block": {
                                    "type": "controls_repeat_ext",
                                    "id": "repeat",
                                    "inputs": {
                                        "TIMES": {"shadow": {"type": "math_number", "fields": {"NUM": 2}}},
                                        "DO": {
                                            "block": {
                                                "type": "text_print",
                                                "id": "print",
                                                "inputs": {
                                                    "TEXT": {
                                                        "block": {
                                                            "type": "variables_get",
                                                            "fields": {"VAR": {"id": "v1"}},
                                                        }
                                                    }
                                                },
                                            }
                                        },
                                    },
                                }
                            },
                        }
                    }
                },
            }
        ],
    },
    "variables": [{"name": "my var", "id": "v1"}],
}


def test_blockly_breakpoint_step_and_names(sandbox):
    sandbox.storage.add("procedure", "bl", ["procedure:blockly"], json.dumps(BLOCKLY))
    dbg = _debug(sandbox)
    # Blockly procedures have no lines to verify: breakpoints are on blocks
    assert list(dbg.setf_breakpoints("test", "procedure", "bl", [], ["print"])) == []
    t, out = _run(sandbox, "bl")
    s = _paused(sandbox)
    assert s.pause_reason == "breakpoint" and s.frames[-1].block_ids[-1] == "print"
    v = _vars(sandbox, s)
    # The Blockly name, and none of the generator's helper variables
    assert list(v) == ["my var"] and v["my var"].name == "my_var" and v["my var"].value == "3"
    # Step over moves block by block: the loop's own marker, then the print block of the next iteration
    dbg.step(STEP_OVER)
    s = _paused(sandbox, s.pause_id)
    assert s.pause_reason == "step" and s.frames[-1].block_ids[-1] in ("repeat", "print")
    dbg.clear_breakpoints("test")
    dbg.resume()
    assert list(_finish(t, out)["result"].printed) == ["3", "3"]


def test_module_top_level_breakpoint(sandbox):
    sandbox.storage.add("user_module", "tl", ["user_module:python"], "X = 1\nY = X + 1\n")
    sandbox.storage.add("procedure", "main", ["procedure:pyri"], "def main():\n    pass\n")
    dbg = _debug(sandbox)
    assert list(dbg.setf_breakpoints("test", "user_module", "tl", [2], [])) == [2]
    for _ in range(2):
        # Stored modules load again on each run: the breakpoint is by module name, so it hits each time
        t, out = _run(sandbox, "main")
        s = _paused(sandbox)
        assert _where(s) == ("user_module", "tl", "<module>", 2)
        assert _vars(sandbox, s, "globals")["X"].value == "1"
        dbg.resume()
        _finish(t, out)


def test_stop_while_paused_runs_finally(sandbox):
    sandbox.storage.add(
        "procedure",
        "main",
        ["procedure:pyri"],
        "def main():\n    try:\n        a = 1\n        b = 2\n    finally:\n        print('cleanup')\n",
    )
    dbg = _debug(sandbox)
    dbg.setf_breakpoints("test", "procedure", "main", [3], [])
    t, out = _run(sandbox, "main")
    _paused(sandbox)
    sandbox.stop_all()
    out = _finish(t, out)
    assert "exc" in out
    assert sandbox._execution_state().run_state == RUN_STATE_STOPPED
    assert any(o.output == "cleanup" for o in sandbox._output)


def test_uncaught_exception_pauses_post_mortem(sandbox):
    sandbox.storage.add(
        "procedure",
        "main",
        ["procedure:pyri"],
        "def main():\n    x = 41\n    y = x + 1\n    raise ValueError('pm ' + str(y))\n",
    )
    dbg = _debug(sandbox)
    dbg.setf_exception_breakpoints("test", ["uncaught"])
    t, out = _run(sandbox, "main")
    s = _paused(sandbox)
    assert s.pause_reason == "exception" and s.error_message == "ValueError: pm 42"
    assert _where(s) == ("procedure", "main", "main", 4)
    assert _vars(sandbox, s)["y"].value == "42"
    dbg.resume()
    assert "exc" in _finish(t, out)
    s = sandbox._execution_state()
    assert s.run_state == RUN_STATE_ERROR and s.error_message == "ValueError: pm 42"


def test_raised_exception_filter(sandbox):
    sandbox.storage.add(
        "procedure",
        "main",
        ["procedure:pyri"],
        "def main():\n    try:\n        raise ValueError('caught')\n    except ValueError:\n        pass\n"
        "    print('after')\n",
    )
    dbg = _debug(sandbox)
    # Without the filter it doesn't pause
    assert list(_finish(*_run(sandbox, "main"))["result"].printed) == ["after"]
    dbg.setf_exception_breakpoints("test", ["raised"])
    assert execution_state._monitor._raise_events
    t, out = _run(sandbox, "main")
    s = _paused(sandbox)
    assert s.pause_reason == "exception" and _where(s)[3] == 3 and "caught" in s.error_message
    dbg.resume()
    assert list(_finish(t, out)["result"].printed) == ["after"]
    dbg.clear_breakpoints("test")
    assert not execution_state._monitor._raise_events
    with pytest.raises(RR.InvalidArgumentException):
        dbg.setf_exception_breakpoints("test", ["sometimes"])


def test_pause_a_running_procedure(sandbox):
    sandbox.storage.add(
        "procedure",
        "main",
        ["procedure:pyri"],
        "def main():\n    n = 0\n    while n < 100000000:\n        n = n + 1\n",
    )
    dbg = _debug(sandbox)
    with pytest.raises(RR.InvalidOperationException):
        dbg.pause()  # Nothing is running
    t, out = _run(sandbox, "main")
    _wait(sandbox, lambda s: s.run_state == 1 and s.frames, what="running")
    dbg.pause()
    s = _paused(sandbox)
    assert s.pause_reason == "pause" and _where(s)[3] in (3, 4)
    n = int(_vars(sandbox, s)["n"].value)
    dbg.step(STEP_OVER)
    s = _paused(sandbox, s.pause_id)
    assert s.pause_reason == "step"
    assert int(_vars(sandbox, s)["n"].value) in (n, n + 1)
    sandbox.stop_all()
    _finish(t, out)


def test_pause_during_time_wait(sandbox):
    """Pause takes effect in a time_wait at once, at the line that called it. The time paused doesn't count: after
    resume, the procedure waits the rest of the time."""
    sandbox.storage.add(
        "procedure",
        "main",
        ["procedure:pyri"],
        "def main():\n    n = 1\n    time_wait(1.5)\n    print('after')\n",
    )
    dbg = _debug(sandbox)
    t, out = _run(sandbox, "main")
    _wait(sandbox, lambda s: s.run_state == 1 and s.frames and s.frames[-1].line_number == 3, what="time_wait")
    time.sleep(0.5)
    t0 = time.monotonic()
    dbg.pause()
    s = _paused(sandbox, timeout=2)
    assert time.monotonic() - t0 < 0.5
    assert s.pause_reason == "pause" and _where(s) == ("procedure", "main", "main", 3)
    assert int(_vars(sandbox, s)["n"].value) == 1
    # Paused longer than the wait has left
    time.sleep(1.5)
    assert sandbox._execution_state().run_state == RUN_STATE_PAUSED
    t1 = time.monotonic()
    dbg.resume()
    _finish(t, out)
    waited = time.monotonic() - t1
    # About 1 s of the wait was left when it paused
    assert 0.6 < waited < 2.5, waited
    assert "exc" not in out, out
    assert sandbox._execution_state().run_state == RUN_STATE_COMPLETED


class _EndlessGen:
    """A device action that runs until it is aborted"""

    def __init__(self):
        self.aborted = threading.Event()

    def AsyncNext(self, param, handler):
        def run():
            if self.aborted.wait(10):
                handler(None, RR.OperationAbortedException("aborted"))
            else:
                handler(None, None)

        threading.Thread(target=run, daemon=True).start()

    def AsyncAbort(self, handler):
        self.aborted.set()


def test_pause_during_wait_for_completion(sandbox):
    """Pause takes effect in time_wait_for_completion at once, and stop while paused stops the action"""
    import sys
    import types

    from pyri.sandbox_context import PyriSandboxContext

    mod = types.ModuleType("actions_for_test_debugger")
    mod.gen = _EndlessGen()
    mod.start = lambda: PyriSandboxContext.action_runner.run_action("robot", mod.gen, False)
    sys.modules[mod.__name__] = mod
    try:
        sandbox.storage.add(
            "user_module",
            "acts",
            ["user_module:python"],
            "import actions_for_test_debugger\nfrom pyri.user_module import procedure\n\n@procedure\ndef start():\n"
            "    actions_for_test_debugger.start()\n",
        )
        sandbox.storage.add(
            "procedure",
            "main",
            ["procedure:pyri"],
            "def main():\n    acts.start()\n    time_wait_for_completion('robot', 30)\n",
        )
        dbg = _debug(sandbox)
        t, out = _run(sandbox, "main")
        _wait(sandbox, lambda s: s.run_state == 1 and s.frames and s.frames[-1].line_number == 3, what="the wait")
        time.sleep(0.3)
        t0 = time.monotonic()
        dbg.pause()
        s = _paused(sandbox, timeout=2)
        assert time.monotonic() - t0 < 0.5
        assert _where(s) == ("procedure", "main", "main", 3)
        # The action keeps running while paused
        assert not mod.gen.aborted.is_set()
        sandbox.stop_all()
        _finish(t, out)
        assert mod.gen.aborted.is_set()
        assert sandbox._execution_state().run_state == RUN_STATE_STOPPED
    finally:
        del sys.modules[mod.__name__]


def test_breakpoint_lease_expires(sandbox):
    sandbox.storage.add("procedure", "main", ["procedure:pyri"], "def main():\n    a = 1\n")
    dbg = _debug(sandbox)
    dbg.setf_breakpoints("gone", "procedure", "main", [2], [])
    dbg.setf_breakpoints("here", "procedure", "main", [2], [])
    tracker = sandbox._tracker
    assert tracker._breakpoint_lines == {("procedure", "main"): frozenset({2})}
    dbg.clear_breakpoints("here")
    assert tracker._breakpoint_lines  # "gone" still has its breakpoint
    assert sandbox._debug_clients.expire(time.monotonic() + 31) == ["gone"]
    assert tracker._breakpoint_lines == {} and not tracker._dbg
    # No breakpoints: the run doesn't pause
    assert "result" in _finish(*_run(sandbox, "main"))
    # An unknown source has no verified lines
    assert list(dbg.setf_breakpoints("x", "procedure", "nope", [1], [])) == []
    with pytest.raises(RR.InvalidArgumentException):
        dbg.setf_breakpoints("x", "plugin", "nope", [1], [])


def test_debugging_disabled():
    sb, node = _new_sandbox(debug_enabled=False)
    storage = sb.storage
    try:
        with pytest.raises(RR.InvalidOperationException, match="disabled"):
            sb.get_debug()
        assert sb._execution_state().debug_supported is False
        storage.add("procedure", "main", ["procedure:pyri"], "def main():\n    while True:\n        pass\n")
        t, out = _run(sb, "main")
        _wait(sb, lambda s: s.run_state == 1 and s.frames, what="running")
        # Highlighting and stop still work
        assert _where(sb._execution_state())[1] == "main"
        sb.stop_all()
        assert "exc" in _finish(t, out)
    finally:
        sb.stop_all()
        sb._close()
        node.Shutdown()
