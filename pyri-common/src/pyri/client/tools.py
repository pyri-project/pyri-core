"""Tools: listing them, checking their arguments and running them.

Plugins such as pyri-robotics give tools (the pyri.plugins.tools plugin type), named "<prefix>.<name>", and user
modules give tools named "<module>.<name>" (@tool). Client tools run in the client's process (pyri-cli, pyri-mcp, a
script); the others run in the sandbox, which lists them. Each tool has a kind: read (reads only), write (changes
PyRI's data), run (can move hardware) or stop."""

import inspect
import logging
import threading
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from pyri.plugins.tools import BackgroundAction, ToolImage, PyriTool, ToolContext
from pyri.util import tool_schema
from pyri.util.tool_schema import json_value

from .errors import InvalidArgument, NotFound, ServiceUnavailable

__all__ = ["TOOL_KINDS", "Tool", "ToolSet", "ClientAction", "ConnectionContext", "result_value", "json_value"]

log = logging.getLogger(__name__)

TOOL_KINDS = ("read", "write", "run", "stop")


def result_value(value: Any) -> Any:
    """A client tool's result as JSON data, keeping its ToolImage values"""
    if isinstance(value, ToolImage):
        return value
    if isinstance(value, dict):
        return {str(k): result_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [result_value(v) for v in value]
    return json_value(value)


def _summary(doc: str) -> str:
    return doc.split("\n\n", 1)[0].replace("\n", " ").strip()


class Tool:
    """A tool: a client tool of a plugin installed here (function set), or a tool the sandbox runs (a plugin's or a
    user module's, from its getf_tools)"""

    def __init__(
        self,
        name: str,
        kind: str,
        runs_in: str,
        description: str,
        input_schema: dict,
        function: Optional[Callable] = None,
        source: str = "plugin",
        module: Optional[str] = None,
    ):
        self.name = name
        self.kind = kind
        self.runs_in = runs_in
        self.description = description
        self.input_schema = input_schema
        self.function = function
        self.source = source
        self.module = module

    @classmethod
    def from_plugin(cls, name: str, tool: PyriTool) -> "Tool":
        """A client tool of a plugin installed here. Its first argument is the ToolContext. It returns JSON data, or a
        BackgroundAction."""
        tool_schema.function_parameters(tool.function, skip_first=True)
        return cls(
            name,
            tool.kind,
            "client",
            inspect.getdoc(tool.function) or "",
            tool_schema.function_schema(tool.function, skip_first=True),
            function=tool.function,
        )

    @classmethod
    def from_sandbox(cls, entry: dict) -> "Tool":
        return cls(
            entry["name"],
            entry["kind"],
            "sandbox",
            entry.get("description") or "",
            entry.get("input_schema") or {"type": "object"},
            source=entry.get("source") or "plugin",
            module=entry.get("module"),
        )

    @property
    def plugin(self) -> str:
        """The first part of the name: the plugin's prefix or the user module"""
        return self.name.split(".", 1)[0]

    def bind(self, arguments: Optional[dict]) -> Dict[str, Any]:
        """The arguments, checked and converted to the function's types. Raises InvalidArgument. The sandbox checks its
        tools' arguments itself."""
        if self.function is None:
            if arguments is not None and not isinstance(arguments, dict):
                raise InvalidArgument(f"Bad arguments for {self.name}: they must be an object")
            return dict(arguments or {})
        try:
            return tool_schema.bind_arguments(self.function, arguments, skip_first=True)
        except tool_schema.ArgumentError as e:
            raise InvalidArgument(f"Bad arguments for {self.name}: {e}") from e

    def entry(self, full: bool = True) -> dict:
        """{name, kind, runs_in (client or sandbox), user_module (for a user module's tool), and description and
        input_schema (its JSON Schema), or with full=False summary (the description's first paragraph)}"""
        ret = {"name": self.name, "kind": self.kind, "runs_in": self.runs_in}
        if self.source == "user_module":
            ret["user_module"] = self.module
        if full:
            ret["description"] = self.description
            ret["input_schema"] = self.input_schema
        else:
            ret["summary"] = _summary(self.description)
        return ret


class ToolSet:
    """The tools a client may use: the client tools of the plugins installed here, and the tools the sandbox runs,
    which it lists (asked each time, so a user module's new tools appear at once).

    tools: the installed plugins' tools by full name, from pyri.plugins.tools.get_all_tools(); only the client ones are
    used. context: the ToolContext given to client tools. allowed_kinds: the kinds this client allows.
    check_program_stopped(what): raises if the main program is running, else returns an optional warning (for run and
    write tools). sandbox_tools(): the sandbox's getf_tools() entries; it raises if the sandbox can't be reached."""

    def __init__(
        self,
        tools: Dict[str, PyriTool],
        context: Optional[ToolContext],
        allowed_kinds: Iterable[str] = TOOL_KINDS,
        check_program_stopped: Optional[Callable[[str], Optional[str]]] = None,
        sandbox_tools: Optional[Callable[[], List[dict]]] = None,
    ):
        self._context = context
        self._allowed = frozenset(allowed_kinds)
        self._check_program_stopped = check_program_stopped
        self._sandbox_tools = sandbox_tools
        self.tools: Dict[str, Tool] = {}
        # Tools that couldn't be loaded, by name: why
        self.errors: Dict[str, str] = {}
        for name, tool in sorted(tools.items()):
            if tool.runs_in != "client":
                # The sandbox lists the tools it runs, its plugins' and the user modules'
                continue
            try:
                self.tools[name] = Tool.from_plugin(name, tool)
            except Exception as e:
                self.errors[name] = str(e)

    def _all(self) -> Tuple[Dict[str, Tool], Optional[str]]:
        """The client tools and the sandbox's, and why the sandbox's couldn't be listed (or None)"""
        ret = dict(self.tools)
        if self._sandbox_tools is None:
            return ret, None
        try:
            entries = self._sandbox_tools()
        except Exception as e:
            return ret, f"The sandbox's tools can't be listed: {getattr(e, 'message', None) or e}"
        for e in entries:
            name = e.get("name")
            if name and name not in ret:
                try:
                    ret[name] = Tool.from_sandbox(e)
                except Exception as ex:
                    self.errors[name] = str(ex)
        return ret, None

    def list(self, plugin: Optional[str] = None, query: Optional[str] = None, full: bool = True) -> dict:
        """{tools: the allowed tools (see Tool.entry), of one plugin or user module (the first part of their names) or all, whose
        name or description has every word of query; sandbox_error: why the sandbox's tools are missing}"""
        words = (query or "").lower().split()
        tools, error = self._all()
        ret = []
        for s in sorted(tools.values(), key=lambda s: s.name):
            if s.kind not in self._allowed:
                continue
            if plugin and s.plugin != plugin:
                continue
            text = f"{s.name} {s.description}".lower()
            if not all(w in text for w in words):
                continue
            ret.append(s.entry(full))
        out = {"tools": ret}
        if error:
            out["sandbox_error"] = error
        return out

    # The error messages, which a client may change to name its own commands

    def not_found_message(self, name: str) -> str:
        return f"There is no tool {name}."

    def wrong_kind_message(self, tool: Tool, kinds: frozenset) -> str:
        """A tool of another kind than asked for is called"""
        return f"{tool.name} is a {tool.kind} tool, not a {' or '.join(sorted(kinds))} tool"

    def not_allowed_message(self, tool: Tool) -> str:
        return f"{tool.name} is a {tool.kind} tool, which isn't allowed here"

    def get(self, name: str, kinds: Optional[Iterable[str]] = None) -> Tool:
        """The tool, if it exists and its kind is allowed (and one of kinds, if given). Raises NotFound or
        InvalidArgument."""
        s = self.tools.get(name)
        error = None
        if s is None:
            tools, error = self._all()
            s = tools.get(name)
        if s is None:
            if name in self.errors:
                raise NotFound(f"Tool {name} could not be loaded: {self.errors[name]}")
            msg = self.not_found_message(name)
            if error:
                msg += f" {error}."
            raise NotFound(msg)
        if kinds is not None:
            kinds = frozenset(kinds)
            if s.kind not in kinds:
                raise InvalidArgument(self.wrong_kind_message(s, kinds))
        if s.kind not in self._allowed:
            raise InvalidArgument(self.not_allowed_message(s))
        return s

    def run_client(self, s: Tool, arguments: Dict[str, Any]) -> Any:
        """Run a client tool (in this thread) and return its result as JSON data, or the BackgroundAction it
        returned"""
        if self._context is None:
            raise ServiceUnavailable("There is no connection to PyRI for the plugins' tools")
        result = s.function(self._context, **arguments)
        if isinstance(result, BackgroundAction):
            return result
        try:
            return result_value(result)
        except TypeError as e:
            raise TypeError(f"The tool returned a value that can't be written as JSON: {e}") from None

    def prepare(self, name: str, arguments: Optional[dict], kinds: Optional[Iterable[str]] = None):
        """The tool, its checked arguments, and a warning (or None), before running it. Raises NotFound or
        InvalidArgument, or the main program's Conflict for run and write tools."""
        s = self.get(name, kinds)
        args = s.bind(arguments)
        warning = None
        if s.kind in ("run", "write") and self._check_program_stopped is not None:
            warning = self._check_program_stopped(f"{name} is a {s.kind} tool")
        return s, args, warning


class ClientAction:
    """A client tool's BackgroundAction, running in a thread of its own. Thread-safe."""

    def __init__(self, name: str, action_id: str, action: BackgroundAction):
        self.name = name
        self.action_id = action_id
        self._action = action
        self._finished = threading.Event()
        self._stop_lock = threading.Lock()
        self._stopped = False
        self._result = None
        self._error = None
        threading.Thread(target=self._run, daemon=True, name=f"pyri-client {action_id}").start()

    def _run(self):
        try:
            self._result = result_value(self._action.run())
        except BaseException as e:  # noqa: B036
            self._error = e
        finally:
            self._finished.set()

    @property
    def running(self) -> bool:
        return not self._finished.is_set()

    def wait(self, timeout: float) -> bool:
        return self._finished.wait(max(float(timeout), 0.0))

    def stop(self, timeout: float = 10.0) -> bool:
        """Stop the action (once), and wait up to timeout seconds for it to end. Returns whether it ended."""
        with self._stop_lock:
            if self._finished.is_set() or self._stopped:
                return self._finished.wait(timeout)
            self._stopped = True
        try:
            self._action.stop()
        except Exception:
            log.exception("Stopping %s failed", self.name)
        return self._finished.wait(timeout)

    def result(self) -> dict:
        """{status: running, success, failed or stopped; result; progress (while running); error}"""
        if not self._finished.is_set():
            ret = {"status": "running", "result": None, "error": None}
            if self._action.progress is not None:
                try:
                    ret["progress"] = json_value(self._action.progress())
                except Exception as e:
                    ret["progress"] = None
                    ret["progress_error"] = getattr(e, "message", None) or str(e)
            return ret
        if self._error is not None:
            e = self._error
            message = getattr(e, "message", None) or str(e)
            # Stopped from elsewhere too (robotics.stop_jog, the WebUI): the action was aborted
            aborted = "OperationAborted" in ((getattr(e, "errorname", "") or "") + type(e).__name__)
            return {
                "status": "stopped" if self._stopped or aborted else "failed",
                "result": None,
                "error": f"{type(e).__name__}: {message}",
            }
        return {"status": "stopped" if self._stopped else "success", "result": self._result, "error": None}


class ConnectionContext(ToolContext):
    """The ToolContext of client tools: the devices through a DeviceManagerConnection. max_jog_speed: the fastest jog
    the tools allow, in percent of the robot's speed limits"""

    def __init__(self, connection, max_jog_speed: float = 25.0):
        self._connection = connection
        self._max_jog_speed = float(max_jog_speed)

    @property
    def max_jog_speed(self) -> float:
        return self._max_jog_speed

    @property
    def node(self):
        from RobotRaconteur.Client import RRN

        return RRN

    def device(self, nickname: str, timeout: float = 5) -> Any:
        return self._connection.client(nickname, f'the device "{nickname}"')

    def variable_storage(self) -> Any:
        return self._connection.client("variable_storage", "the PyRI variable storage")
