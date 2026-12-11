"""The shared execution state monitor of the editors (execution_monitor, no browser needed)"""

import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace

from RobotRaconteur.Client import RR

# pyri.webui_browser needs Pyodide (js), so the module is loaded on its own
_spec = importlib.util.spec_from_file_location(
    "execution_monitor", Path(__file__).parent.parent / "src" / "pyri" / "webui_browser" / "execution_monitor.py"
)
em = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(em)


def _frame(source_name, line, block_ids=(), source_type="procedure", function_name="main"):
    return SimpleNamespace(
        source_type=source_type,
        source_name=source_name,
        function_name=function_name,
        line_number=line,
        block_ids=list(block_ids),
    )


def _state(seqno, run_state, frames, error_message=""):
    return SimpleNamespace(
        seqno=seqno,
        run_state=run_state,
        procedure_name="p1",
        procedure_run_number=3,
        frames=frames,
        error_message=error_message,
        pause_reason="",
        pause_id=0,
        debug_supported=False,
    )


def test_state_to_dict():
    d = em.state_to_dict(_state(7, 1, [_frame("p1", 4, ["a", "b"])]))
    assert d == {
        "seqno": 7,
        "run_state": "running",
        "procedure_name": "p1",
        "procedure_run_number": 3,
        "frames": [
            {
                "source_type": "procedure",
                "source_name": "p1",
                "function_name": "main",
                "line_number": 4,
                "block_ids": ["a", "b"],
            }
        ],
        "error_message": "",
        "pause_reason": "",
        "pause_id": 0,
        "debug_supported": False,
    }
    # No frames (Python 3.11 sandboxes) and the names from the service constants
    d = em.state_to_dict(_state(1, 3, None, "boom"), em._run_state_names({"ProcedureRunStateCode": {"error": 3}}))
    assert d["frames"] == [] and d["run_state"] == "error"


def test_locations():
    frames = [_frame("p1", 10), _frame("m", 3, source_type="user_module"), _frame("p1", 20), _frame("p2", 5)]
    state = em.state_to_dict(_state(1, 1, frames))
    loc = em.locations(state, "procedure", "p1")
    assert loc["kind"] == "running"
    assert loc["current"]["line_number"] == 20
    assert [f["line_number"] for f in loc["callers"]] == [10]
    assert em.locations(state, "user_module", "m")["current"]["line_number"] == 3
    assert em.locations(state, "procedure", "other")["kind"] is None
    assert em.locations(None, "procedure", "p1")["kind"] is None

    error = em.state_to_dict(_state(2, 3, [_frame("p1", 8)], "ValueError: x"))
    loc = em.locations(error, "procedure", "p1")
    assert loc["kind"] == "error" and loc["message"] == "ValueError: x"
    # A completed run shows nothing
    assert em.locations(em.state_to_dict(_state(3, 2, [])), "procedure", "p1")["kind"] is None


class _FakeGen:
    def __init__(self, states):
        self._states = list(states)

    async def AsyncNext(self, param, timeout):
        if self._states:
            return self._states.pop(0)
        await asyncio.sleep(10)


class _FakeSandbox:
    def __init__(self, states):
        self._states = states
        self.calls = 0

    async def async_getf_execution_state(self, timeout):
        self.calls += 1
        if self.calls == 1:
            # The first connection ends: the monitor reconnects
            gen = _FakeGen(self._states[:1])

            async def next_then_stop(param, timeout, _n=gen.AsyncNext):
                if gen._states:
                    return await _n(param, timeout)
                raise RR.StopIterationException("")

            gen.AsyncNext = next_then_stop
            return gen
        return _FakeGen(self._states[1:])


def test_monitor_listeners(monkeypatch):
    states = [_state(1, 1, [_frame("p1", 2)]), _state(2, 1, [_frame("p1", 2)]), _state(3, 2, [])]
    sandbox = _FakeSandbox(states)
    monkeypatch.setattr(em.SandboxExecutionMonitor, "_get_sandbox", lambda self: sandbox)
    monkeypatch.setattr(em.SandboxExecutionMonitor, "_get_run_state_names", lambda self, s: em._run_state_names({}))

    async def main():
        tasks = []
        core = SimpleNamespace(create_task=lambda coro: tasks.append(asyncio.ensure_future(coro)) or tasks[-1])
        mon = em.SandboxExecutionMonitor(core)
        seen = []
        mon.add_listener(seen.append)
        mon.add_listener(seen.append)  # One connection for all listeners
        assert len(tasks) == 1
        for _ in range(50):
            await asyncio.sleep(0.01)
        # The state with seqno 2 equals seqno 1 except the seqno: each change is sent
        assert [s["seqno"] for s in seen] == [1, 1, 2, 2, 3, 3]
        assert sandbox.calls == 2
        late = []
        mon.add_listener(late.append)
        assert late == [mon.state] and mon.state["run_state"] == "completed"
        mon.remove_listener(late.append)
        mon.remove_listener(late.append)
        tasks[0].cancel()

    asyncio.run(main())
