"""The pyri.plugins.mcp_tools plugin type: tools that plugins add to the PyRI MCP server (pyri-mcp).

pyri-mcp doesn't add these to its own tool list. It lists them with list_plugin_tools and runs them through
plugin_read and plugin_action, so installing a plugin doesn't make the MCP client's tool list longer. They are
called subtools, and are named "<prefix>.<name>", such as "robotics.get_robot_state".

A subtool is a plain Python function. Its type hints give the argument schema (pyri-mcp makes the JSON schema, so
plugins don't depend on the MCP SDK), and its docstring is the description the model reads. It returns data that can
be written as JSON: dicts, lists, strings, numbers, bools and None. numpy arrays and numbers are converted to lists
and numbers. A client subtool's result can also hold McpImage values, which the model sees as images.

Each subtool has a kind, the same as pyri-mcp's own tools:

- "read": doesn't change anything (reading a robot's state);
- "run": moves hardware or runs something (a robot motion);
- "write": changes stored data (saving an image to a global);
- "stop": stops something (stopping a jog). Allowed even when pyri-mcp is read-only.

and runs in one of two places:

- "client": in pyri-mcp's process. The function's first argument is an McpToolContext: device clients by nickname
  and the variable storage. For reads, and for operations that must not wait for the sandbox, such as jogging. A run
  subtool that moves hardware for a while returns an McpBackgroundAction; pyri-mcp refuses run client subtools while
  the sandbox runs something.
- "sandbox": in the PyRI sandbox, as a run of its own, like a procedure, with PyriSandboxContext (the device manager,
  the action runner, print). For anything that moves hardware through the motion service: the sandbox's stop button,
  stop_all, the one-action-per-device rule and the run's output apply. The function takes only its own arguments.
  Plugin code isn't traced like procedures, so stopping the run reaches the function only through the action runner:
  run_action, run_call, cancel_scope and time_wait. A loop that uses none of them can't be stopped. The debugger
  doesn't pause these runs. Mark functions that move hardware with pyri.sandbox_context.physical_action: read
  subtools run with physical actions refused.

    def get_robot_state(ctx: McpToolContext, robot: str = "robot") -> dict:
        \"\"\"The robot's joint positions and command mode\"\"\"
        state, _ = ctx.device(robot).robot_state.PeekInValue()
        return {"joint_position": state.joint_position}

    class MyMcpTools(PyriMcpToolsPluginFactory):
        def get_plugin_name(self):
            return "my-plugin"

        def get_tool_prefix(self):
            return "my"

        def get_tools(self):
            return [McpTool("get_robot_state", get_robot_state, "read", "client")]

    def get_mcp_tools_factory():
        return MyMcpTools()

and registers it in pyproject.toml:

    [project.entry-points."pyri.plugins.mcp_tools"]
    my-plugin-mcp-tools = "my_plugin.mcp_tools:get_mcp_tools_factory"
"""

import re
from typing import Any, Callable, Dict, List, NamedTuple, Optional

from . import util as plugin_util

KINDS = ("read", "run", "write", "stop")
RUNS_IN = ("client", "sandbox")

_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")


class McpTool(NamedTuple):
    # The subtool's name in its plugin, such as "get_robot_state" (lowercase letters, digits and "_")
    name: str
    function: Callable
    # "read", "run", "write" or "stop"
    kind: str
    # "client" or "sandbox"
    runs_in: str


class McpToolContext:
    """What a client subtool gets as its first argument, from pyri-mcp"""

    @property
    def node(self):
        """The Robot Raconteur node"""
        raise NotImplementedError()

    def device(self, nickname: str, timeout: float = 5) -> Any:
        """The client of an active device, by its nickname. Raises if it isn't connected within timeout seconds."""
        raise NotImplementedError()

    def variable_storage(self) -> Any:
        """The variable storage client"""
        raise NotImplementedError()

    @property
    def max_jog_speed(self) -> float:
        """The highest speed, in percent of the maximum, at which client subtools may move hardware (pyri-mcp's
        --max-jog-speed). Subtools refuse a faster speed."""
        return 100.0


class McpImage:
    """An image in a client subtool's result, which the model sees as an image: a camera frame, a stored image. It can
    be anywhere in the result (a dict's value, a list's item); pyri-mcp sends it as image content and puts
    {"image": <its number in the result's images, from 1>, "mime_type": ...} in its place in the JSON. Keep images
    small (about 1000 pixels across): each one fills the conversation. data: the encoded image (JPEG or PNG)."""

    def __init__(self, data: bytes, mime_type: str = "image/jpeg"):
        self.data = bytes(data)
        self.mime_type = mime_type


class McpBackgroundAction:
    """What a client subtool returns when its action goes on for a while, such as a jog that blocks until the robot
    arrives. pyri-mcp runs run() in a thread of its own and waits for it like a sandbox subtool's run: up to the call's
    wait, then it returns run()'s result (as JSON data), or that the action is still running, with progress() and an
    action id that get_plugin_action follows.

    stop() makes run() return soon (halting the hardware). pyri-mcp calls it, from another thread, when the call is
    cancelled, by stop_all, and when the server closes. While an action runs, pyri-mcp refuses to start procedures, the
    main program, sandbox subtools and other run subtools.

        def jog_to(ctx: McpToolContext, joint_position_deg: List[float]) -> McpBackgroundAction:
            jog = ctx.device("robotics_jog").get_jog("robot")
            return McpBackgroundAction(
                lambda: jog.jog_joints_to_angles(np.deg2rad(joint_position_deg), 10), jog.stop_joints
            )
    """

    def __init__(
        self,
        run: Callable[[], Any],
        stop: Callable[[], None],
        progress: Optional[Callable[[], Any]] = None,
    ):
        self.run = run
        self.stop = stop
        self.progress = progress


class PyriMcpToolsPluginFactory:
    def get_plugin_name(self) -> str:
        return ""

    def get_tool_prefix(self) -> str:
        """The first part of the plugin's subtool names, such as "robotics" (lowercase letters, digits and "_")"""
        return ""

    def get_tools(self) -> List[McpTool]:
        return []


def get_mcp_tools_plugin_factories() -> List[PyriMcpToolsPluginFactory]:
    return plugin_util.get_plugin_factories("pyri.plugins.mcp_tools")


def _check_tool(prefix: str, tool: McpTool) -> None:
    if not _NAME_RE.match(tool.name):
        raise ValueError(f"MCP subtool {prefix}.{tool.name}: names are lowercase letters, digits and _")
    if tool.kind not in KINDS:
        raise ValueError(f"MCP subtool {prefix}.{tool.name}: kind must be one of {KINDS}, not {tool.kind!r}")
    if tool.runs_in not in RUNS_IN:
        raise ValueError(f"MCP subtool {prefix}.{tool.name}: runs_in must be one of {RUNS_IN}, not {tool.runs_in!r}")
    if not callable(tool.function):
        raise ValueError(f"MCP subtool {prefix}.{tool.name}: function is not callable")


def get_all_mcp_tools() -> Dict[str, McpTool]:
    """The subtools of the installed plugins, by full name ("<prefix>.<name>"). A plugin with a bad prefix or subtool is
    skipped, with a warning, so it doesn't stop the others. If two plugins give the same full name, the later one is
    used, with a warning."""
    import logging

    log = logging.getLogger("pyri.plugins")

    def plugin_dicts():
        for f in get_mcp_tools_plugin_factories():
            try:
                prefix = f.get_tool_prefix()
                if not _NAME_RE.match(prefix or ""):
                    raise ValueError(f"MCP tool prefix {prefix!r}: lowercase letters, digits and _")
                tools = {}
                for t in f.get_tools():
                    _check_tool(prefix, t)
                    tools[f"{prefix}.{t.name}"] = t
            except Exception:
                log.exception("Could not load the MCP subtools of plugin %r", f.get_plugin_name())
                continue
            yield f.get_plugin_name(), tools

    return plugin_util.merge_plugin_dicts("MCP subtool", plugin_dicts())
