"""pyri.client's public surface, against the fakes of pyri.client.testing. These tests use only what pyri.client exports
(and the fakes), so that a change to the documented API fails them."""

import threading
import time
from typing import List

import pytest

import pyri.client
from pyri.client import (
    Conflict,
    InvalidArgument,
    MotionNotAllowed,
    NotFound,
    ProcedureFailed,
    ProgramError,
    PyriClient,
    PyriError,
    ServiceUnavailable,
    Timeout,
    VariableNotFound,
)
from pyri.client.testing import FakeProgramMaster, FakeRun, FakeSandbox, FakeSystem, example_store
from pyri.plugins.tools import BackgroundAction, PyriTool, ToolImage

MAIN_YAML = """\
steps:
  - name: first
    procedure: hello
    next:
      - {result: DEFAULT, op: next}
  - name: second
    procedure: cell.go
    args: ["3"]
    next:
      - {result: DEFAULT, op: jump, target: first}
"""


def get_state(ctx) -> dict:
    """The robot's state"""
    return {"joints": [0.0, 1.0], "image": ToolImage(b"png", "image/png")}


def jog_to(ctx, joint_position: List[float]) -> BackgroundAction:
    """Jog to a joint position"""
    stop = threading.Event()

    def run():
        if stop.wait(ctx.hold):
            raise RuntimeError("OperationAborted: stopped")
        return {"arrived": joint_position}

    return BackgroundAction(run, stop.set)


def fail(ctx) -> None:
    """Always fails"""
    raise RuntimeError("broken")


PLUGIN_TOOLS = {
    "robotics.get_state": PyriTool("get_state", get_state, "read", "client"),
    "robotics.jog_to": PyriTool("jog_to", jog_to, "run", "client"),
    "robotics.fail": PyriTool("fail", fail, "read", "client"),
}


class Context:
    hold = 0.0


class Devices(FakeSystem):
    """The fake system, with the core services among its devices"""

    def __init__(self, store):
        super().__init__(store)
        self.core_status = "ready"

    def devices(self):
        quiet = ["display:quiet"]
        core = [
            {"nickname": n, "device": f"pyri_{n}", "status": self.core_status, "display_flags": [], "tags": quiet}
            for n in pyri.client.CORE_SERVICES
        ]
        return [d for d in super().devices() if d["nickname"] not in ("variable_storage", "raw")] + core


@pytest.fixture
def parts():
    store = example_store()
    sandbox = FakeSandbox(store)
    sandbox.sandbox_subtools = [
        {"name": "cell.count", "kind": "read", "description": "Count parts", "input_schema": {"type": "object"},
         "source": "user_module", "module": "cell"},
        {"name": "cell.move", "kind": "run", "description": "Move", "input_schema": {"type": "object"},
         "source": "user_module", "module": "cell"},
    ]  # fmt: skip
    sandbox.subtool_results["cell.count"] = {"status": "success", "value": "7", "printed": ["counted"], "error": None}
    return store, sandbox, FakeProgramMaster(store), Devices(store)


@pytest.fixture
def client(parts):
    store, sandbox, program_master, system = parts
    ctx = Context()
    c = PyriClient(store, sandbox, program_master, system, tool_context=ctx, plugin_tools=PLUGIN_TOOLS)
    c.context = ctx
    return c


def test_exports_and_errors():
    for name in pyri.client.__all__:
        assert hasattr(pyri.client, name), name
    for cls in (ServiceUnavailable, NotFound, VariableNotFound, Conflict, InvalidArgument, MotionNotAllowed, Timeout,
                ProcedureFailed, ProgramError):  # fmt: skip
        assert issubclass(cls, PyriError)
    assert issubclass(VariableNotFound, NotFound) and issubclass(ProgramError, InvalidArgument)


def test_connect_does_not_connect(monkeypatch):
    monkeypatch.delenv("PYRI_DEVICE_MANAGER_URL", raising=False)
    monkeypatch.delenv("PYRI_DEVICE_MANAGER_IDENTIFIER", raising=False)
    with pyri.client.connect(timeout=1) as c:
        assert isinstance(c, PyriClient)
        assert {"devices", "procedures", "program", "globals", "configurations", "tools"} <= set(vars(c))
    with pytest.raises(InvalidArgument):
        pyri.client.connect(max_jog_speed=500)


def test_status_and_wait_ready(client, parts):
    system = parts[3]
    s = client.status()
    assert s["reachable"] and s["ready"]
    assert s["services"] == {n: "ready" for n in pyri.client.CORE_SERVICES}
    assert [d["nickname"] for d in s["devices"]] == ["robot"]
    assert client.wait_ready(timeout=1)["ready"]
    system.core_status = "connected"
    assert not client.status()["ready"]
    with pytest.raises(Timeout, match="not ready: variable_storage") as e:
        client.wait_ready(timeout=0.1, poll=0.02)
    assert e.value.result["services"]["sandbox"] == "connected"


def test_devices(client, parts):
    system = parts[3]
    assert [d["nickname"] for d in client.devices.list()] == ["robot"]
    assert "sandbox" in [d["nickname"] for d in client.devices.list(quiet=True)]
    assert [d["service_name"] for d in client.devices.detected(query="cam")] == ["camera"]
    assert client.devices.add("camera", "sim_camera|bb")["added"]
    assert system.add_calls[-1] == ("camera", "sim_camera|bb", None, None, None, False)
    with pytest.raises(Conflict, match="already a device named robot"):
        client.devices.add("robot", "sim_robot|aa")
    with pytest.raises(InvalidArgument, match="exactly one"):
        client.devices.add("x")
    assert client.devices.remove("robot")["removed"]
    with pytest.raises(NotFound):
        client.devices.remove("nothing")
    with pytest.raises(Conflict, match="quiet"):
        client.devices.remove("sandbox")


def test_procedures_list_get_copy_rename_delete(client, parts):
    store = parts[0]
    names = [(p["name"], p["kind"]) for p in client.procedures.list()]
    assert names == [("blocks", "blockly"), ("hello", "pyri"), ("cell.go", "module")]
    assert [p["name"] for p in client.procedures.list(modules=False)] == ["blocks", "hello"]
    assert [p["name"] for p in client.procedures.list('{"name": "hello"}')] == ["hello"]
    assert client.procedures.get("hello")["source"].startswith("def hello():")
    with pytest.raises(VariableNotFound):
        client.procedures.get("nothing")
    with pytest.raises(InvalidArgument, match="user module procedure"):
        client.procedures.get("cell.go")

    assert client.procedures.copy("hello", "hello2")["kind"] == "pyri"
    assert client.procedures.get("hello2")["source"].startswith("def hello2():")
    with pytest.raises(Conflict, match="already exists"):
        client.procedures.copy("hello", "hello2")
    uid = client.procedures.get("hello2")["uid"]
    assert client.procedures.rename("hello2", "hello3") == {"name": "hello3", "old_name": "hello2", "kind": "pyri"}
    p = client.procedures.get("hello3")
    assert p["uid"] == uid and p["source"].startswith("def hello3():")
    assert client.procedures.delete("hello3") == {"name": "hello3", "deleted": True}
    assert ("procedure", "hello3") not in store.vars
    with pytest.raises(InvalidArgument, match="Invalid procedure name"):
        client.procedures.copy("hello", "bad name")


def test_procedure_runs(client, parts):
    sandbox = parts[1]
    with pytest.raises(MotionNotAllowed, match="allow_motion"):
        client.procedures.run("hello")
    assert sandbox.runs == []
    r = client.procedures.run("cell.go", 3, True, allow_motion=True)
    assert sandbox.runs == [("cell.go", ["3", "true"])]
    assert r["status"] == "success" and r["result_code"] == "SUCCESS" and r["printed"] == ["ran"] and r["run_number"]

    sandbox.run_result = {"status": "failed", "value": None, "printed": ["oops"], "error": "Traceback: boom"}
    with pytest.raises(ProcedureFailed, match="boom") as e:
        client.procedures.run("hello", allow_motion=True)
    assert e.value.result["status"] == "failed" and e.value.result["printed"] == ["oops"]

    sandbox.run_result = None
    sandbox.block_runs = True
    with pytest.raises(Timeout, match="was stopped") as e:
        client.procedures.run("hello", timeout=0.05, allow_motion=True)
    assert sandbox.last_run.aborted.is_set() and e.value.stopped and e.value.result["status"] == "timeout"


def test_procedure_run_with_block_stops_on_interrupt(client, parts):
    sandbox = parts[1]
    sandbox.block_runs = True
    with pytest.raises(KeyboardInterrupt):
        with client.procedures.start("hello", allow_motion=True) as run:
            assert run.running and run.result()["status"] == "running"
            raise KeyboardInterrupt()
    assert sandbox.last_run.aborted.is_set()
    assert run.result()["status"] == "stopped"

    # Left normally, the run goes on
    with client.procedures.start("hello", allow_motion=True) as run:
        pass
    assert not sandbox.last_run.aborted.is_set()
    sandbox.last_run.release.set()
    assert run.wait(1) and run.wait_result()["status"] == "success"


def test_procedure_stop(client, parts):
    client.procedures.stop()
    assert parts[1].stopped == 1


def test_program_export_import(client, parts):
    program_master = parts[2]
    assert client.program.export_text().startswith("# The PyRI main program")
    r = client.program.import_text(MAIN_YAML, dry_run=True)
    assert r == {"name": "main", "result": "created", "steps": 2, "dry_run": True}
    assert client.program.read() is None
    r = client.program.import_text(MAIN_YAML)
    assert r["result"] == "created" and r["reloaded"] is True
    assert ("reload_program",) in program_master.calls
    assert client.program.export_text() == MAIN_YAML
    ids = [s["id"] for s in client.program.read()["steps"]]
    assert client.program.import_text(MAIN_YAML)["result"] == "unchanged"
    changed = MAIN_YAML.replace("procedure: hello", "procedure: nothing")
    r = client.program.import_text(changed)
    assert r["result"] == "updated" and r["warnings"] == ["Step first runs nothing, which doesn't exist (yet)"]
    # Steps keep their UUIDs, so the step pointer stays put
    assert [s["id"] for s in client.program.read()["steps"]] == ids
    with pytest.raises(ProgramError, match="main.yaml, line"):
        client.program.import_text("steps:\n  - name: [\n")


def test_program_controls(client, parts):
    program_master = parts[2]
    client.program.import_text(MAIN_YAML)
    assert client.program.state()["steps"] == ["first", "second"]
    with pytest.raises(MotionNotAllowed):
        client.program.run()
    with pytest.raises(MotionNotAllowed):
        client.program.step()
    assert program_master.calls[-1] == ("reload_program",)
    assert client.program.goto("second")["current_step"] == "second"
    with pytest.raises(NotFound, match="no step third"):
        client.program.goto("third")
    s = client.program.run(allow_motion=True)
    assert s["running"]
    with pytest.raises(Conflict, match="running"):
        client.program.import_text(MAIN_YAML.replace("first", "one"))
    assert client.program.import_text(MAIN_YAML.replace("first", "one"), while_running=True)["reloaded"] is False
    with pytest.raises(Conflict, match="running"):
        client.configurations.use("real")
    with pytest.raises(Timeout) as e:
        client.program.wait(timeout=0.05, poll=0.01)
    assert e.value.stopped and program_master.calls[-1] == ("stop",)
    assert not client.program.wait(timeout=1)["running"]
    program_master.flags = ["ready", "stopped", "error"]
    with pytest.raises(ProcedureFailed, match="error"):
        client.program.wait()
    client.program.clear_errors()
    assert program_master.calls[-1] == ("clear_errors",)


def test_globals(client):
    names = [g["name"] for g in client.globals.list()]
    assert names == ["count", "pose1"] or sorted(names) == ["count", "pose1"]
    g = client.globals.get("count")
    assert g["value"] == [3.0] and g["datatype"] == "double"
    assert client.globals.value("pose1") == [0.0, 1.0]
    assert client.globals.set("count", [4.0])["set"]
    assert client.globals.value("count") == [4.0]
    with pytest.raises(VariableNotFound):
        client.globals.set("nothing", 1.0)
    assert client.globals.set("nothing", 1.5, create="double")["created"]
    assert client.globals.value("nothing") == 1.5
    with pytest.raises(Conflict, match="changed since"):
        client.globals.set("count", [5.0], expected_updated_on="2000-01-01T00:00:00.000000000Z")
    assert client.globals.delete("nothing", "count") == [
        {"name": "nothing", "deleted": True},
        {"name": "count", "deleted": True},
    ]
    with pytest.raises(VariableNotFound):
        client.globals.get("count")


def test_configurations(client):
    assert [c["name"] for c in client.configurations.list()] == ["real", "sim"]
    assert client.configurations.current() == "sim"
    assert client.configurations.use("real") == {"current_configuration": "real"}
    assert client.configurations.current() == "real"
    with pytest.raises(NotFound):
        client.configurations.use("nothing")


def test_tools(client, parts):
    sandbox = parts[1]
    assert [t["name"] for t in client.tools.list()] == [
        "cell.count",
        "cell.move",
        "robotics.fail",
        "robotics.get_state",
        "robotics.jog_to",
    ]
    assert [t["name"] for t in client.tools.list("jog")] == ["robotics.jog_to"]
    assert client.tools.show("robotics.jog_to")["input_schema"]["required"] == ["joint_position"]
    with pytest.raises(NotFound):
        client.tools.show("robotics.nothing")

    r = client.tools.run("robotics.get_state")
    assert r["status"] == "success" and r["result"]["joints"] == [0.0, 1.0]
    assert isinstance(r["result"]["image"], ToolImage)
    with pytest.raises(ProcedureFailed, match="RuntimeError: broken"):
        client.tools.run("robotics.fail")
    with pytest.raises(InvalidArgument, match="joint_position: required"):
        client.tools.run("robotics.jog_to", allow_motion=True)

    with pytest.raises(MotionNotAllowed):
        client.tools.run("robotics.jog_to", joint_position=[1, 2])
    r = client.tools.run("robotics.jog_to", {"joint_position": [1, 2]}, allow_motion=True)
    assert r["result"] == {"arrived": [1.0, 2.0]}
    client.context.hold = 5.0
    t0 = time.monotonic()
    with pytest.raises(Timeout, match="was stopped") as e:
        client.tools.run("robotics.jog_to", joint_position=[1], timeout=0.05, allow_motion=True)
    assert e.value.stopped and time.monotonic() - t0 < 2

    r = client.tools.run("cell.count")
    assert r == {"tool": "cell.count", "status": "success", "result": 7, "run_number": 1, "printed": ["counted"]}
    with pytest.raises(MotionNotAllowed):
        client.tools.run("cell.move")
    assert sandbox.runs == [("cell.count", {})]


def test_stop_all(client, parts):
    sandbox, program_master = parts[1], parts[2]
    r = client.stop_all()
    assert r == {"actions_stopped": 0, "errors": [], "sandbox_stopped": True, "program_stopped": True}
    assert sandbox.stopped == 1 and program_master.calls[-1] == ("stop",)
    sandbox.available = False
    r = client.stop_all()
    assert r["program_stopped"] and not r["sandbox_stopped"] and r["errors"]
    program_master.available = False
    with pytest.raises(ServiceUnavailable, match="Nothing could be stopped"):
        client.stop_all()


def _entry(text, run=1):
    return {"output_number": 0, "type": "output", "time": "", "procedure": "p", "run_number": run, "text": text,
            "call_path": []}  # fmt: skip


def test_output_history(client, parts):
    sandbox = parts[1]
    sandbox.put_output([_entry("a", 1), _entry("b", 2), _entry("c", 1), _entry("d", 2)])
    assert [e["text"] for e in client.output()] == ["a", "b", "c", "d"]
    assert [e["text"] for e in client.output(tail=3)] == ["b", "c", "d"]
    assert [e["text"] for e in client.output(run=2)] == ["b", "d"]
    assert [e["text"] for e in client.output(run=1, tail=1)] == ["c"]
    assert all(o.closed for o in sandbox.outputs)


def test_output_follow(client, parts):
    sandbox = parts[1]
    sandbox.put_output([_entry("old")])
    out = client.output(follow=True, history=False)
    threading.Timer(0.05, lambda: sandbox.put_output([_entry("hi"), _entry("there")])).start()
    assert next(out)["text"] == "hi"
    assert next(out)["text"] == "there"
    out.close()
    out = client.output(follow=True, run=1, tail=1)
    assert next(out)["text"] == "there"
    threading.Timer(0.05, lambda: sandbox.put_output([_entry("x", 2), _entry("new", 1)])).start()
    assert next(out)["text"] == "new"
    out.close()
    assert all(o.closed for o in sandbox.outputs)


def test_fake_run_is_a_sandbox_run():
    # pyri.client.testing's FakeRun has the SandboxRun methods the client uses
    r = FakeRun()
    assert r.wait(0) and r.result()["status"] == "success" and r.abort(0)


def test_database_git(parts):
    from pyri.client.testing import FakeGitService

    store = parts[0]
    git = FakeGitService()
    client = PyriClient(store, git=git, plugin_tools={})
    dg = client.database_git
    assert dg.status()["enabled"] and not dg.status()["configured"]

    s = dg.configure(remote_url="https://example.com/cell.git", author_name="Cell 1")
    assert s["remote_url"] == "https://example.com/cell.git" and s["branch"] == "main" and s["author_name"] == "Cell 1"
    with pytest.raises(InvalidArgument):
        dg.configure(colour="blue")
    with pytest.raises(PyriError, match="user name or token"):
        dg.configure(remote_url="https://u:secret@example.com/cell.git")
    dg.set_token("  tok \n")
    assert git.token == "tok" and dg.settings()["has_token"]
    with pytest.raises(InvalidArgument):
        dg.set_token(" ")
    dg.clear_token()
    assert not dg.settings()["has_token"]

    with pytest.raises(InvalidArgument):
        dg.snapshot(" ")
    first = dg.snapshot("first", lfs=True, timeout=30)
    assert first["pushed"] and first["added"] == 1
    assert git.calls[-1] == ("snapshot", "first", True, {"lfs": True, "include_timestamps": None}, 30)
    assert dg.snapshot("again")["nothing_to_commit"]
    git.tree["globals/count"] = "4"
    git.tree["globals/new"] = "x"
    second = dg.snapshot("second", push=False)
    assert not second["pushed"] and second["changed"] == 1 and second["added"] == 1
    assert [c["message"] for c in dg.history()] == ["second", "first"]
    assert len(dg.history(1)) == 1

    plan = dg.import_commit(first["commit"][:8], dry_run=True, prune=True)
    assert {e["name"]: e["action"] for e in plan["entries"]} == {"count": "changed", "new": "deleted"}
    assert not plan["ok"] and not plan["applied"]
    r = dg.import_commit(first["commit"], overwrite=True, prune=True)
    assert r["ok"] and r["applied"] and git.tree == {"globals/count": "3"}
    with pytest.raises(InvalidArgument):
        dg.import_commit("")

    git.enabled = False
    with pytest.raises(PyriError, match="no git folder"):
        dg.history()
