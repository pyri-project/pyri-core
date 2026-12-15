"""The live commands (status, stop, device, config, procedure, output, program, global, tool) against a PyriClient
made of the fakes of pyri.client.testing: argument parsing, the human and --json output, and the exit codes"""

import io
import json
import sys
import threading
from typing import List

import pytest

import pyri.client
from pyri.cli import __main__ as cli
from pyri.cli import live
from pyri.client import ProcedureRun, PyriClient, ServiceUnavailable
from pyri.client.testing import FakeGitService, FakeProgramMaster, FakeSandbox, FakeSystem, example_store
from pyri.plugins.tools import BackgroundAction, PyriTool, ToolImage

MAIN_YAML = """\
steps:
  - name: first
    procedure: hello
    next:
      - {result: DEFAULT, op: next}
"""


def get_state(ctx) -> dict:
    """The robot's state"""
    return {"joints": [0.0, 1.0], "image": ToolImage(b"png", "image/png")}


def jog_to(ctx, joint_position: List[float]) -> BackgroundAction:
    """Jog to a joint position"""
    stop = threading.Event()

    def run():
        if stop.wait(0.0):
            raise RuntimeError("OperationAborted: stopped")
        return {"arrived": joint_position}

    return BackgroundAction(run, stop.set)


PLUGIN_TOOLS = {
    "robotics.get_state": PyriTool("get_state", get_state, "read", "client"),
    "robotics.jog_to": PyriTool("jog_to", jog_to, "run", "client"),
}


class System(FakeSystem):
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


class Context:
    hold = 0.0


class Connection:
    """The device manager connection (status checks it): reachable or not"""

    reachable = True

    def where(self):
        return "the device manager at rr+tcp://fake"

    def device_manager(self):
        if not self.reachable:
            raise ServiceUnavailable("Could not connect to the device manager at rr+tcp://fake. Is PyRI running?")

    def close(self):
        pass


@pytest.fixture
def parts():
    store = example_store()
    sandbox = FakeSandbox(store)
    return store, sandbox, FakeProgramMaster(store), System(store), Connection(), FakeGitService()


@pytest.fixture
def cli_run(parts, monkeypatch):
    """Runs pyri-cli with argv: returns (exit code, stdout, stderr)"""
    store, sandbox, program_master, system, connection, git = parts
    made = []

    def make_client(args):
        c = PyriClient(
            store,
            sandbox,
            program_master,
            system,
            tool_context=Context(),
            plugin_tools=PLUGIN_TOOLS,
            connection=connection,
            git=git,
        )
        made.append(args)
        return c

    monkeypatch.setattr(live, "make_client", make_client)

    def run(*argv):
        with pytest.raises(SystemExit) as e:
            cli.main(list(argv))
        return e.value.code

    run.made = made
    return run


def call(cli_run, capsys, *argv):
    code = cli_run(*argv)
    out, err = capsys.readouterr()
    return code, out, err


def test_connection_options(cli_run, capsys):
    code, _, _ = call(cli_run, capsys, "config", "current", "--device-manager-url", "rr+tcp://h:1?service=dm",
                      "--connect-timeout", "2")  # fmt: skip
    assert code == 0
    args = cli_run.made[-1]
    assert (args.device_manager_url, args.device_manager_identifier, args.timeout) == (
        "rr+tcp://h:1?service=dm",
        None,
        2,
    )
    call(cli_run, capsys, "config", "current", "--device-manager-identifier", "pyri_device_manager")
    assert cli_run.made[-1].device_manager_identifier == "pyri_device_manager"
    # The URL and the identifier exclude each other: a usage error
    code, _, err = call(cli_run, capsys, "status", "--device-manager-url", "u", "--device-manager-identifier", "i")
    assert code == 2 and "not allowed with" in err


def test_status(cli_run, parts, capsys):
    system = parts[3]
    code, out, _ = call(cli_run, capsys, "status")
    assert code == 0
    assert "ready:" in out and "sandbox" in out and "robot" in out
    code, out, _ = call(cli_run, capsys, "status", "--json")
    s = json.loads(out)
    assert s["ready"] and s["services"]["sandbox"] == "ready"

    system.core_status = "connected"
    assert call(cli_run, capsys, "status")[0] == 1
    code, out, err = call(cli_run, capsys, "status", "--wait", "0.2", "--json")
    assert code == 4 and not json.loads(out)["ready"]

    parts[4].reachable = False
    code, out, _ = call(cli_run, capsys, "status", "--json")
    assert code == 3 and not json.loads(out)["reachable"]
    code, out, _ = call(cli_run, capsys, "status")
    assert code == 3 and "not reachable" in out


def test_unreachable_exits_3(cli_run, parts, capsys):
    parts[1].available = False
    code, out, err = call(cli_run, capsys, "procedure", "run", "hello", "--allow-motion")
    assert code == 3 and out == ""
    assert "Could not connect" in err


def test_stop(cli_run, parts, capsys):
    code, out, _ = call(cli_run, capsys, "stop", "--json")
    assert code == 0 and json.loads(out)["sandbox_stopped"]
    assert parts[1].stopped


def test_device_and_config(cli_run, capsys):
    code, out, _ = call(cli_run, capsys, "device", "list")
    assert code == 0 and "robot" in out.split() and "NICKNAME" in out
    code, out, _ = call(cli_run, capsys, "device", "list", "--json")
    assert "robot" in [d["nickname"] for d in json.loads(out)]
    code, out, _ = call(cli_run, capsys, "device", "list", "--quiet", "--json")
    assert "sandbox" in [d["nickname"] for d in json.loads(out)]

    code, _, err = call(cli_run, capsys, "device", "add", "cam", "--node", "n")
    assert code == 2 and "--service-name" in err

    code, out, _ = call(cli_run, capsys, "config", "list", "--json")
    assert code == 0 and any(c["is_current"] for c in json.loads(out))
    code, out, _ = call(cli_run, capsys, "conf", "current")
    assert code == 0 and out.strip()


def test_procedure_list(cli_run, capsys):
    code, out, _ = call(cli_run, capsys, "procedure", "list")
    assert code == 0 and "hello" in out and "blocks" in out
    code, out, _ = call(cli_run, capsys, "proc", "list", "--modules", "--json")
    assert {"hello", "blocks", "cell.go"} <= {p["name"] for p in json.loads(out)}


def test_procedure_run_needs_allow_motion(cli_run, parts, capsys):
    code, out, err = call(cli_run, capsys, "procedure", "run", "hello")
    assert code == 2 and out == ""
    assert "--allow-motion" in err
    assert parts[1].runs == []


def test_procedure_run(cli_run, parts, capsys):
    code, out, err = call(cli_run, capsys, "procedure", "run", "hello", "--allow-motion")
    assert code == 0, err
    assert out == "ran\n"
    assert "SUCCESS" in err
    assert parts[1].runs[-1][0] == "hello"

    code, out, _ = call(cli_run, capsys, "procedure", "run", "cell.go", "3", "--allow-motion", "--json")
    assert code == 0
    r = json.loads(out)
    assert r["status"] == "success" and r["result_code"] == "SUCCESS"
    assert parts[1].runs[-1] == ("cell.go", ["3"])


def test_procedure_run_failed(cli_run, parts, capsys):
    parts[1].run_result = {"status": "error", "value": None, "printed": ["before"], "error": "RuntimeError: broken"}
    code, out, err = call(cli_run, capsys, "procedure", "run", "hello", "--allow-motion")
    assert code == 1
    assert out == "before\n"
    assert "broken" in err


def test_procedure_run_timeout(cli_run, parts, capsys):
    parts[1].block_runs = True
    code, out, err = call(cli_run, capsys, "procedure", "run", "hello", "--allow-motion", "--timeout", "0.1")
    assert code == 4
    assert parts[1].last_run.aborted.is_set()


def test_procedure_run_interrupted(cli_run, parts, capsys, monkeypatch):
    def interrupted(self, timeout=None):
        raise KeyboardInterrupt

    monkeypatch.setattr(ProcedureRun, "wait_result", interrupted)
    parts[1].block_runs = True
    code, _, err = call(cli_run, capsys, "procedure", "run", "hello", "--allow-motion")
    assert code == 130
    assert "was stopped" in err
    assert parts[1].last_run.aborted.is_set()


def test_procedure_changes(cli_run, parts, capsys):
    store = parts[0]
    assert call(cli_run, capsys, "procedure", "copy", "hello", "hello2")[0] == 0
    assert call(cli_run, capsys, "procedure", "rename", "hello2", "hello3")[0] == 0
    code, out, _ = call(cli_run, capsys, "procedure", "delete", "hello3", "--json")
    assert code == 0 and len(json.loads(out)) == 1
    names = {i.name for i in store.query_variables_info({"device": "procedure"})}
    assert "hello" in names and not {"hello2", "hello3"} & names
    code, _, err = call(cli_run, capsys, "procedure", "delete", "missing")
    assert code == 1 and "missing" in err


def test_output(cli_run, parts, capsys):
    sandbox = parts[1]
    sandbox.put_output(
        [
            {"run_number": 1, "procedure": "hello", "type": "output", "text": "one"},
            {"run_number": 2, "procedure": "hello", "type": "output", "text": "two"},
            {"run_number": 2, "procedure": "hello", "type": "error", "text": "bad"},
        ]
    )
    code, out, _ = call(cli_run, capsys, "output")
    assert code == 0
    assert out.splitlines() == ["[run 1 hello] one", "[run 2 hello] two", "[run 2 hello] error: bad"]
    code, out, _ = call(cli_run, capsys, "output", "--run", "2", "--tail", "1", "--json")
    assert [e["text"] for e in json.loads(out)] == ["bad"]


def test_program(cli_run, parts, capsys, tmp_path):
    f = tmp_path / "main.yaml"
    f.write_text(MAIN_YAML)
    code, out, err = call(cli_run, capsys, "program", "import", str(f), "--dry-run")
    assert code == 0, err
    assert "Would be created" in out
    code, out, err = call(cli_run, capsys, "program", "import", str(f), "--json")
    assert code == 0, err
    assert json.loads(out)["result"] == "created"

    exported = tmp_path / "out.yaml"
    assert call(cli_run, capsys, "program", "export", str(exported))[0] == 0
    assert "hello" in exported.read_text()
    code, _, err = call(cli_run, capsys, "program", "export", str(exported))
    assert code == 1 and "--force" in err
    code, out, _ = call(cli_run, capsys, "program", "export", "-")
    assert "hello" in out

    code, _, err = call(cli_run, capsys, "program", "run")
    assert code == 2 and "--allow-motion" in err
    code, _, err = call(cli_run, capsys, "program", "step")
    assert code == 2
    code, out, _ = call(cli_run, capsys, "program", "state", "--json")
    assert code == 0 and "running" in json.loads(out)
    assert call(cli_run, capsys, "program", "run", "--allow-motion")[0] == 0
    assert call(cli_run, capsys, "program", "stop")[0] == 0


def test_global(cli_run, capsys):
    code, out, _ = call(cli_run, capsys, "global", "list")
    assert code == 0 and "pose1" in out and "count" in out
    code, out, _ = call(cli_run, capsys, "global", "get", "count")
    assert code == 0 and out.strip() == "3.0"
    code, out, _ = call(cli_run, capsys, "globals", "get", "pose1", "--json")
    assert json.loads(out)["value"] == [0.0, 1.0]

    assert call(cli_run, capsys, "global", "set", "count", "5")[0] == 0
    code, out, _ = call(cli_run, capsys, "global", "get", "count")
    assert float(out) == 5
    code, _, err = call(cli_run, capsys, "global", "set", "speed", "0.5")
    assert code == 1
    code, out, _ = call(cli_run, capsys, "global", "set", "speed", "0.5", "--create", "double")
    assert code == 0 and "Created" in out
    code, _, err = call(cli_run, capsys, "global", "get", "nothing")
    assert code == 1 and "nothing" in err

    assert call(cli_run, capsys, "global", "delete", "speed")[0] == 0
    assert call(cli_run, capsys, "global", "get", "speed")[0] == 1


def test_tool(cli_run, capsys, tmp_path):
    code, out, _ = call(cli_run, capsys, "tool", "list")
    assert code == 0 and "robotics.get_state" in out and "robotics.jog_to" in out
    code, out, _ = call(cli_run, capsys, "tool", "show", "robotics.jog_to")
    assert code == 0 and "joint_position" in out

    code, out, err = call(cli_run, capsys, "tool", "run", "robotics.get_state", "--json")
    assert code == 0, err
    value = json.loads(out)["result"]
    assert value["joints"] == [0.0, 1.0] and value["image"] == {"image": 1, "mime_type": "image/png"}
    assert "--out" in err
    png = tmp_path / "state.png"
    code, out, err = call(cli_run, capsys, "tool", "run", "robotics.get_state", "--out", str(png))
    assert code == 0, err
    assert png.read_bytes() == b"png"

    code, _, err = call(cli_run, capsys, "tool", "run", "robotics.jog_to", "--arg", "joint_position=[1, 2]")
    assert code == 2 and "--allow-motion" in err
    code, out, err = call(cli_run, capsys, "tool", "run", "robotics.jog_to", "--args", '{"joint_position": [1, 2]}',
                          "--allow-motion", "--json")  # fmt: skip
    assert code == 0, err
    assert json.loads(out)["result"] == {"arrived": [1, 2]}
    code, _, err = call(cli_run, capsys, "tool", "run", "robotics.nothing")
    assert code == 1


def test_db_git(cli_run, parts, capsys, monkeypatch):
    git = parts[5]
    code, out, _ = call(cli_run, capsys, "db", "git", "status", "--json")
    assert code == 0 and json.loads(out)["enabled"]

    code, out, err = call(cli_run, capsys, "db", "git", "settings", "--remote-url", "https://example.com/c.git",
                          "--no-lfs", "--timestamps")  # fmt: skip
    assert code == 0, err
    assert "Saved" in err and "https://example.com/c.git" in out
    s = git.settings()
    assert s["remote_url"] == "https://example.com/c.git" and s["include_timestamps"] and not s["lfs"]
    assert s["branch"] == "main"
    code, out, _ = call(cli_run, capsys, "db", "git", "settings")
    assert "token:" in out and "not set" in out

    # The token only from a pipe, never a prompt
    monkeypatch.setattr(sys, "stdin", type("Tty", (io.StringIO,), {"isatty": lambda self: True})(""))
    code, _, err = call(cli_run, capsys, "db", "git", "set-token")
    assert code == 2 and "standard input" in err
    monkeypatch.setattr(sys, "stdin", io.StringIO("tok123\n"))
    code, out, _ = call(cli_run, capsys, "db", "git", "set-token")
    assert code == 0 and git.token == "tok123" and "tok123" not in out
    assert call(cli_run, capsys, "db", "git", "clear-token")[0] == 0
    assert git.token is None

    code, _, err = call(cli_run, capsys, "db", "git", "snapshot")
    assert code == 2 and "--message" in err
    code, out, err = call(cli_run, capsys, "db", "git", "snapshot", "-m", "first", "--lfs", "--timeout", "30")
    assert code == 0, err
    assert out.startswith("Committed ") and "pushed" in out
    assert git.calls[-1] == ("snapshot", "first", True, {"lfs": True, "include_timestamps": None}, 30.0)
    first = git.commits[0]["id"]
    code, out, _ = call(cli_run, capsys, "db", "git", "snapshot", "-m", "same", "--no-push")
    assert "Nothing to commit" in out
    git.tree["globals/count"] = "9"
    r = json.loads(call(cli_run, capsys, "db", "git", "snapshot", "-m", "second", "--no-push", "--json")[1])
    assert r["changed"] == 1 and not r["pushed"]

    code, out, _ = call(cli_run, capsys, "db", "git", "history")
    assert code == 0 and "second" in out and "first" in out and first[:10] in out
    assert [
        c["message"] for c in json.loads(call(cli_run, capsys, "db", "git", "history", "-n", "1", "--json")[1])
    ] == ["second"]

    # Import: refused without --overwrite (exit 1), then done
    code, out, err = call(cli_run, capsys, "db", "git", "import", first[:8], "--dry-run")
    assert code == 1 and "--overwrite" in err and "changed" in out
    code, out, err = call(cli_run, capsys, "db", "git", "import", first[:8], "--overwrite", "-s", "globals/")
    assert code == 0, err
    assert git.tree["globals/count"] == "3"
    assert git.calls[-1] == ("import", first[:8], ["globals/"], True, False, False, None)
    code, out, err = call(cli_run, capsys, "db", "git", "import", first, "--json")
    assert code == 0 and json.loads(out)["ok"] and "Nothing to import" in err
    code, _, err = call(cli_run, capsys, "db", "git", "import", "nope")
    assert code == 1 and "No such commit" in err

    git.enabled = False
    code, _, err = call(cli_run, capsys, "db", "git", "status")
    assert code == 1 and "no git folder" in err
    assert call(cli_run, capsys, "db", "git", "history")[0] == 1


def test_help_parses():
    for argv in (["--help"], ["procedure", "run", "--help"], ["program", "run", "--help"], ["tool", "run", "--help"],
                 ["global", "set", "--help"], ["device", "add", "--help"], ["output", "--help"]):  # fmt: skip
        with pytest.raises(SystemExit) as e:
            cli.main(argv)
        assert e.value.code == 0
