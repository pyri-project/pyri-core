"""MCP subtools in the sandbox: getf_mcp_tools and execute_mcp_tool, for plugins' and user modules' subtools"""

import json
import threading
import time

import pytest
import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC

from pyri.plugins import robdef as robdef_plugins
from pyri.plugins.mcp_tools import McpTool
from pyri.sandbox import procedure_run, pyri_sandbox
from pyri.sandbox.pyri_sandbox import PyriSandbox
from pyri.sandbox_context import PhysicalActionNotAllowedError, PyriSandboxContext, physical_action
from pyri.util.procedures import ACTION_STATUS_COMPLETE, ACTION_STATUS_RUNNING
from test_execution_state import _FakeDeviceManager, _FakeVariableStorage

MOVES = []


@physical_action
def _plugin_move(degrees: float):
    MOVES.append(degrees)


def plugin_move(joint: int, degrees: float = 10) -> dict:
    """Move a joint (a plugin's sandbox subtool)"""
    PyriSandboxContext.print_func(f"moving {joint}")
    _plugin_move(degrees)
    return {"joint": joint, "degrees": degrees}


def plugin_peek(ctx, robot: str = "robot") -> dict:
    """A client subtool: not the sandbox's"""
    return {}


PLUGIN_TOOLS = {
    "robo.move": McpTool("move", plugin_move, "run", "sandbox"),
    "robo.peek": McpTool("peek", plugin_peek, "read", "client"),
}

CELL = '''
import time
from typing import Literal
from pyri.user_module import mcp_tool, sandbox_function
from pyri.sandbox_context import PyriSandboxContext, physical_action

@sandbox_function(physical=True)
def cell_clamp(closed: bool):
    "Close the clamp"
    return closed

@physical_action
@sandbox_function
def cell_push():
    return "pushed"

@mcp_tool
def part_count(bin: Literal["a", "b"] = "a") -> int:
    """How many parts are in a bin"""
    print("counting", bin)
    return {"a": 3, "b": 5}[bin]

@mcp_tool(kind="read")
def sneaky() -> bool:
    "A read subtool that tries to move"
    return cell_clamp(True)

@mcp_tool(kind="read", name="sneaky_push")
def sneaky2():
    return cell_push()

@mcp_tool(kind="run")
def clamp(closed: bool) -> bool:
    "Close or open the clamp"
    return cell_clamp(closed)

@mcp_tool(kind="run")
def wait_long(seconds: float = 30):
    PyriSandboxContext.action_runner.sleep(seconds)

@mcp_tool(kind="write")
def bad_result():
    return object()
'''


@pytest.fixture
def sandbox(monkeypatch):
    monkeypatch.setattr(pyri_sandbox, "get_all_mcp_tools", lambda: dict(PLUGIN_TOOLS))
    monkeypatch.setattr(procedure_run, "get_all_mcp_tools", lambda: dict(PLUGIN_TOOLS))
    MOVES.clear()
    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    storage = _FakeVariableStorage()
    storage.add("user_module", "cell", ["user_module:python"], CELL)
    sb = PyriSandbox(_FakeDeviceManager(storage), node=node)
    sb.storage = storage
    yield sb
    sb.stop_all()
    sb._close()
    node.Shutdown()


def _run(sandbox, tool, arguments=None):
    gen = sandbox.execute_mcp_tool(tool, json.dumps(arguments or {}))
    first = gen.Next()
    assert first.action_status == ACTION_STATUS_RUNNING and first.procedure_run_number > 0
    ret = gen.Next()
    assert ret.action_status == ACTION_STATUS_COMPLETE
    assert ret.procedure_run_number == first.procedure_run_number
    return json.loads(ret.result_json), ret


def _outputs(sandbox):
    return [(o.procedure_name, o.output) for o in sandbox._output]


def test_getf_mcp_tools(sandbox):
    tools = {t["name"]: t for t in json.loads(sandbox.getf_mcp_tools())}
    assert "robo.peek" not in tools
    assert tools["robo.move"]["kind"] == "run" and tools["robo.move"]["source"] == "plugin"
    assert tools["robo.move"]["input_schema"]["required"] == ["joint"]
    pc = tools["cell.part_count"]
    assert pc["kind"] == "read" and pc["source"] == "user_module" and pc["module"] == "cell"
    assert pc["description"] == "How many parts are in a bin"
    assert pc["input_schema"]["properties"]["bin"] == {"enum": ["a", "b"], "default": "a"}
    assert tools["cell.sneaky_push"]["kind"] == "read"
    assert tools["cell.clamp"]["kind"] == "run" and tools["cell.bad_result"]["kind"] == "write"
    functions = {f["name"]: f for f in json.loads(sandbox.getf_sandbox_functions())["all_functions"]}
    assert functions["cell_clamp"]["physical"] is True and functions["cell_push"]["physical"] is True


def test_user_module_read_subtool(sandbox):
    result, ret = _run(sandbox, "cell.part_count", {"bin": "b"})
    assert result == 5
    assert ret.printed == ["counting b"]
    out = _outputs(sandbox)
    assert ("mcp:cell.part_count", 'MCP subtool "cell.part_count" started') in out
    assert ("mcp:cell.part_count", "counting b") in out
    assert ("mcp:cell.part_count", 'MCP subtool "cell.part_count" complete') in out
    assert _run(sandbox, "cell.part_count")[0] == 3


def test_read_subtools_refuse_physical_actions(sandbox):
    for tool in ("cell.sneaky", "cell.sneaky_push"):
        gen = sandbox.execute_mcp_tool(tool, "{}")
        gen.Next()
        with pytest.raises(PhysicalActionNotAllowedError, match="moves hardware"):
            gen.Next()
    assert _run(sandbox, "cell.clamp", {"closed": True})[0] is True


def test_plugin_sandbox_subtool(sandbox):
    result, ret = _run(sandbox, "robo.move", {"joint": 2, "degrees": 5})
    assert result == {"joint": 2, "degrees": 5.0} and MOVES == [5.0]
    assert ret.printed == ["moving 2"]
    # Bad arguments and client subtools fail before a run starts
    with pytest.raises(RR.InvalidArgumentException, match="joint: required"):
        sandbox.execute_mcp_tool("robo.move", "{}")
    with pytest.raises(RR.InvalidArgumentException, match="runs in the MCP server"):
        sandbox.execute_mcp_tool("robo.peek", "{}")
    with pytest.raises(RR.InvalidArgumentException, match="There is no MCP subtool robo.nope"):
        sandbox.execute_mcp_tool("robo.nope", "{}")
    with pytest.raises(RR.InvalidArgumentException, match="Invalid MCP subtool name"):
        sandbox.execute_mcp_tool("Robo.Move", "{}")
    with pytest.raises(RR.InvalidArgumentException, match="JSON object"):
        sandbox.execute_mcp_tool("robo.move", "[1]")


def test_user_module_subtool_errors(sandbox):
    def fails(tool, arguments, exc, match):
        gen = sandbox.execute_mcp_tool(tool, json.dumps(arguments))
        gen.Next()
        with pytest.raises(exc, match=match):
            gen.Next()

    fails("cell.clamp", {"closed": "yes"}, RR.InvalidArgumentException, "closed: must be true or false")
    fails("cell.part_count", {"bin": "c"}, RR.InvalidArgumentException, "bin: must be one of")
    fails("cell.nope", {}, RR.InvalidArgumentException, 'User module "cell" has no MCP subtool cell.nope')
    fails("other.nope", {}, RR.InvalidArgumentException, "There is no MCP subtool other.nope")
    fails("cell.bad_result", {}, TypeError, "isn't JSON")


def test_stop_and_no_pause(sandbox):
    gen = sandbox.execute_mcp_tool("cell.wait_long", "{}")
    gen.Next()
    out = {}

    def body():
        try:
            gen.Next()
        except BaseException as e:  # noqa: B036
            out["exc"] = e

    t = threading.Thread(target=body, daemon=True)
    t.start()
    deadline = time.monotonic() + 10
    while sandbox._tracker.snapshot()["procedure_name"] != "mcp:cell.wait_long" and time.monotonic() < deadline:
        time.sleep(0.01)
    time.sleep(0.2)
    with pytest.raises(ValueError, match="MCP subtool"):
        sandbox._tracker.pause()
    # One run at a time: a read subtool waits for no one
    gen2 = sandbox.execute_mcp_tool("cell.part_count", "{}")
    gen2.Next()
    with pytest.raises(RR.InvalidOperationException, match="already running"):
        gen2.Next()
    t0 = time.monotonic()
    sandbox.stop_all()
    t.join(10)
    assert time.monotonic() - t0 < 5
    assert isinstance(out.get("exc"), RR.OperationAbortedException), out


def test_module_named_as_plugin_prefix(sandbox):
    sandbox.storage.add(
        "user_module",
        "robo",
        ["user_module:python"],
        "from pyri.user_module import mcp_tool\n\n@mcp_tool\ndef x():\n    pass\n",
    )
    names = [t["name"] for t in json.loads(sandbox.getf_mcp_tools())]
    assert "robo.x" not in names and "cell.part_count" in names
    diags = [d["message"] for d in json.loads(sandbox.getf_user_module_diagnostics())]
    assert any('User module "robo"' in d and "MCP subtools" in d for d in diags), diags


def test_mcp_tool_decorator_checks():
    from pyri.user_module import mcp_tool

    with pytest.raises(ValueError, match="kind"):
        mcp_tool(kind="stop")
    with pytest.raises(ValueError, match="names are lowercase"):
        mcp_tool(name="Bad")(lambda: None)

    class Pose:
        pass

    def f(p: Pose):
        pass

    with pytest.raises(TypeError, match="not a JSON type"):
        mcp_tool(f)
    assert PyriSandboxContext.action_runner is None
