"""PyriClient: a running PyRI, from a Python script or a notebook. See pyri.client's documentation."""

import json
import threading
import time
from typing import Any, Dict, Iterator, List, Optional

from .connection import DEFAULT_TIMEOUT, DeviceManagerConnection
from .database_git import DatabaseGit
from .errors import (
    InvalidArgument,
    NotFound,
    ProcedureFailed,
    PyriError,
    ServiceUnavailable,
    Timeout,
)
from .procedures import Procedures, motion_refused
from .program import MainProgram
from .sandbox import STOP_TIMEOUT
from .system import GLOBALS_DEVICE, SystemTools
from .tools import ClientAction, ConnectionContext, ToolSet

__all__ = ["connect", "PyriClient", "Devices", "Globals", "Configurations", "Tools", "CORE_SERVICES"]

# The services every PyRI runs, by nickname
CORE_SERVICES = ("variable_storage", "devices_states", "sandbox", "program_master")


def connect(
    url: Optional[str] = None,
    identifier: Optional[str] = None,
    timeout: float = DEFAULT_TIMEOUT,
    max_jog_speed: float = 25.0,
) -> "PyriClient":
    """A client of a running PyRI.

    url: the device manager's Robot Raconteur URL. identifier: find the device manager by discovery instead (such as
    pyri_device_manager). With neither, the environment variables PYRI_DEVICE_MANAGER_URL and
    PYRI_DEVICE_MANAGER_IDENTIFIER are used, then rr+tcp://localhost:59902?service=device_manager. timeout: seconds to
    wait for a connection. max_jog_speed: the fastest jog the plugins' tools may make, in percent (1 to 100).

    Nothing connects until the first call, so connect() works while PyRI starts: call wait_ready() to wait for it."""
    from .database_git import RRGitService
    from .program import RRProgramMaster
    from .sandbox import RRSandbox
    from .system import RRSystem
    from .variables import RRVariableStore

    if not 1 <= max_jog_speed <= 100:
        raise InvalidArgument("max_jog_speed must be between 1 and 100")
    connection = DeviceManagerConnection(url, identifier, timeout)
    return PyriClient(
        RRVariableStore(connection),
        sandbox=RRSandbox(connection),
        program_master=RRProgramMaster(connection),
        system=RRSystem(connection),
        tool_context=ConnectionContext(connection, max_jog_speed),
        connection=connection,
        git=RRGitService(connection),
    )


class Devices:
    """The active devices: robots, cameras, PyRI's own services"""

    def __init__(self, tools: SystemTools):
        self._tools = tools

    def list(self, quiet: bool = False) -> List[dict]:
        """The active devices: [{nickname, device (its identifier name; "" for a raw service), status (ready, error,
        connected or disconnected), display_flags, tags, and quiet (True) or raw_service (True) when they apply}].
        quiet: also PyRI's own services and the other quiet devices."""
        return self._tools.list_devices(quiet)

    def detected(self, services: bool = False, quiet: bool = False, query: Optional[str] = None) -> List[dict]:
        """The devices found by discovery, that can be added: [{device, node, service_name, manufacturer, model,
        serial_number, user_description, urls, root_object_type, implements, is_device, tags, added_as (the nicknames
        it is active as)}]. services: every detected service, the raw services too. query: only those whose names and
        description have every word of it."""
        return self._tools.find_devices(services, quiet, query)["found"]

    def add(
        self,
        nickname: str,
        device: Optional[str] = None,
        *,
        url: Optional[str] = None,
        node: Optional[str] = None,
        service_name: Optional[str] = None,
        associated_devices: Optional[List[str]] = None,
        replace: bool = False,
    ) -> dict:
        """Add a device, as the WebUI's Add Device does: by a detected device's identifier (device), a detected
        service's node and service_name, or a URL. replace: replace the device that has this nickname. Refused
        (Conflict) while the main program runs. It connects in a few seconds. Returns {nickname, added, note}."""
        return self._tools.add_device(nickname, device, node, service_name, url, associated_devices, replace)

    def remove(self, nickname: str, force: bool = False) -> dict:
        """Remove a device. A quiet device (one of PyRI's own services) needs force. Refused (Conflict) while the main
        program runs. Returns {nickname, removed}."""
        return self._tools.remove_device(nickname, force)

    def info(self, nickname: str) -> dict:
        """The device's info: {nickname, device_info, standard_device_info, extended_device_info}"""
        return self._tools.get_device_info(nickname)


class Globals:
    """The global variables"""

    def __init__(self, tools: SystemTools):
        self._tools = tools

    def list(self, filter=None, quiet: bool = False) -> List[dict]:
        """The global variables, as the WebUI's Globals list shows them: [{kind "variable", name, uid, datatype, doc,
        tags, per_configuration, configuration, updated_on, source and updated_by when known}] and the bundles that
        group them: [{kind "bundle", name, members: [{name, key, datatype}], attributes}]. filter: a MongoDB-style
        query on the variables (dict or JSON text). quiet: also the quiet variables and bundles."""
        return self._tools.list_globals(filter, quiet)

    def get(self, name: str, configuration: Optional[str] = None) -> dict:
        """A variable's info (as list() gives it) and its value as JSON-compatible data ("value"; numbers in radians
        and meters, structures as dicts). configuration: a per-configuration variable's value in that configuration
        (default: the current one). Raises VariableNotFound."""
        return self._tools.get_global(name, configuration)

    def info(self, name: str) -> dict:
        """A variable's info, without its value: {name, uid, datatype, doc, tags, per_configuration, configuration,
        updated_on, and source and updated_by when known}. Raises VariableNotFound."""
        return self._tools.global_info(name).to_dict()

    def value(self, name: str, configuration: Optional[str] = None) -> Any:
        """A variable's value, as get() gives it"""
        return self.get(name, configuration)["value"]

    def set(
        self,
        name: str,
        value,
        configuration: Optional[str] = None,
        create: Optional[str] = None,
        expected_updated_on: Optional[str] = None,
    ) -> dict:
        """Set a variable of a simple type: string, bool, the numeric types and their arrays (a list; a list of lists
        for a matrix). Other types are imported from files (pyri-cli global import). create: the datatype (such as
        double or string) to create the variable with if it doesn't exist. expected_updated_on: raise Conflict if the
        variable changed since it was read. Returns {name, datatype, updated_on, and set or created}."""
        if create:
            infos = self._tools.store.query_variables_info({"device": GLOBALS_DEVICE, "name": name})
            if not infos:
                return self._tools.create_global(name, create, value)
        return self._tools.set_global(name, value, configuration, expected_updated_on)

    def delete(self, *names: str) -> List[dict]:
        """Delete variables. Raises VariableNotFound for the first one that doesn't exist (the ones before it are
        deleted). Returns [{name, deleted}]."""
        return [self._tools.delete_global(n) for n in names]


class Configurations:
    """The configurations: sets of active devices and per-configuration values, one of them current"""

    def __init__(self, tools: SystemTools):
        self._tools = tools

    def list(self) -> List[dict]:
        """[{name, doc, is_current, created_on}]"""
        return self._tools.list_configurations()

    def current(self) -> Optional[str]:
        """The current configuration's name (None if there is none)"""
        return next((c["name"] for c in self.list() if c["is_current"]), None)

    def use(self, name: str) -> dict:
        """Make a configuration current: this switches the active devices. Refused (Conflict) while the main program
        runs. Returns {current_configuration}."""
        if name not in [c["name"] for c in self.list()]:
            raise NotFound(f"There is no configuration {name}")
        return self._tools.set_current_configuration(name)


class Tools:
    """The tools of the installed plugins (robot state, moves, jogs, camera capture) and of the user modules (@tool)"""

    def __init__(self, toolset: ToolSet, sandbox):
        self._toolset = toolset
        self._sandbox = sandbox
        self._lock = threading.Lock()
        self._actions: List[ClientAction] = []
        self._counter = 0

    def list(self, query: Optional[str] = None, plugin: Optional[str] = None) -> List[dict]:
        """[{name, kind (read, write, run or stop), runs_in (client or sandbox), summary, user_module (for a user
        module's tool)}], of one plugin or user module (the first part of the names) or all, whose name or
        description has every word of query. The sandbox's tools are missing if it can't be reached."""
        return self._toolset.list(plugin, query, full=False)["tools"]

    def show(self, name: str) -> dict:
        """A tool: {name, kind, runs_in, description, input_schema (the JSON Schema of its arguments)}. Raises
        NotFound."""
        return self._toolset.get(name).entry(full=True)

    def run(
        self,
        name: str,
        arguments: Optional[Dict[str, Any]] = None,
        *,
        timeout: Optional[float] = None,
        allow_motion: bool = False,
        **kwargs,
    ) -> dict:
        """Run a tool and wait for it. arguments (or keyword arguments): its arguments, as its input_schema says. A
        run tool can move hardware, so it needs allow_motion=True (MotionNotAllowed without it). Run and write tools
        are refused (Conflict) while the main program runs.

        Returns {tool, status "success", result, and run_number and printed for a tool that runs in the sandbox}.
        Images in the result are pyri.plugins.tools.ToolImage values (data: the PNG or JPEG bytes, mime_type).
        Raises ProcedureFailed if the tool failed or was stopped, Timeout if it didn't end in timeout seconds (it is
        stopped). Ctrl-C (KeyboardInterrupt) stops it, then is raised again."""
        args = dict(arguments or {})
        args.update(kwargs)
        tool, args, _ = self._toolset.prepare(name, args)
        if tool.kind == "run" and not allow_motion:
            raise motion_refused(f"The tool {name}")
        if tool.runs_in != "client":
            return self._run_in_sandbox(name, args, timeout)
        try:
            result = self._toolset.run_client(tool, args)
        except PyriError:
            raise
        except Exception as e:
            message = getattr(e, "message", None) or str(e)
            raise ProcedureFailed(f"{name} failed: {type(e).__name__}: {message}") from e
        from pyri.plugins.tools import BackgroundAction

        if not isinstance(result, BackgroundAction):
            return {"tool": name, "status": "success", "result": result}
        return self._follow_action(name, result, timeout)

    def _run_in_sandbox(self, name, args, timeout):
        if self._sandbox is None:
            raise ServiceUnavailable("There is no connection to the PyRI sandbox")
        run = self._sandbox.start_tool(name, args)
        try:
            ended = run.wait(timeout if timeout is not None else 1e9)
        except BaseException:
            run.abort(STOP_TIMEOUT)
            raise
        r = run.result()
        if not ended:
            stopped = run.abort(STOP_TIMEOUT)
            r = run.result()
            raise Timeout(f"{name} didn't finish in {timeout:g} s and was stopped", r, stopped)
        if r["status"] != "success":
            what = "was stopped" if r["status"] == "stopped" else "failed"
            raise ProcedureFailed(f"{name} {what}: {r['error']}", r)
        try:
            result = json.loads(r["value"]) if r["value"] else None
        except ValueError:
            result = r["value"]
        ret = {"tool": name, "status": "success", "result": result, "run_number": run.run_number}
        if r["printed"]:
            ret["printed"] = r["printed"]
        return ret

    def _follow_action(self, name, action, timeout):
        with self._lock:
            self._counter += 1
            a = ClientAction(name, f"action-{self._counter}", action)
            self._actions.append(a)
        try:
            try:
                ended = a.wait(timeout if timeout is not None else 1e9)
            except BaseException:
                a.stop(STOP_TIMEOUT)
                raise
            if not ended:
                stopped = a.stop(STOP_TIMEOUT)
                raise Timeout(f"{name} didn't finish in {timeout:g} s and was stopped", a.result(), stopped)
            r = a.result()
            if r["status"] != "success":
                what = "was stopped" if r["status"] == "stopped" else "failed"
                raise ProcedureFailed(f"{name} {what}: {r['error']}", r)
            return {"tool": name, "status": "success", "result": r["result"]}
        finally:
            with self._lock:
                self._actions.remove(a)

    def stop_actions(self, timeout: float = STOP_TIMEOUT) -> int:
        """Stop the tools' background actions (jogs) this client runs. Returns how many were running."""
        with self._lock:
            running = [a for a in self._actions if a.running]
        for a in running:
            a.stop(timeout)
        return len(running)


class PyriClient:
    """A running PyRI. Make one with pyri.client.connect().

    devices: the active devices (Devices). procedures: stored and user module procedures, and runs
    (pyri.client.procedures.Procedures). program: the main program (pyri.client.program.MainProgram). globals: the
    global variables (Globals). configurations: the configurations (Configurations). tools: the plugins' and user
    modules' tools (Tools). database_git: database snapshots in git, kept by the variable storage service
    (pyri.client.database_git.DatabaseGit).

    The arguments are the services' clients (see pyri.client.testing for fakes): connect() makes them."""

    def __init__(
        self,
        store,
        sandbox=None,
        program_master=None,
        system=None,
        tool_context=None,
        plugin_tools: Optional[dict] = None,
        connection: Optional[DeviceManagerConnection] = None,
        git=None,
    ):
        self._connection = connection
        self._sandbox = sandbox
        self._program_master = program_master
        self._system_tools = SystemTools(
            store, system, (lambda: program_master.state()) if program_master is not None else None
        )
        self.procedures = Procedures(store, sandbox)
        self.program = MainProgram(program_master, self.procedures.known_names) if program_master is not None else None
        self.devices = Devices(self._system_tools)
        self.globals = Globals(self._system_tools)
        self.configurations = Configurations(self._system_tools)
        if plugin_tools is None:
            from pyri.plugins.tools import get_all_tools

            plugin_tools = get_all_tools()
        toolset = ToolSet(
            plugin_tools,
            tool_context,
            check_program_stopped=self._system_tools.check_program_stopped,
            sandbox_tools=sandbox.tools if sandbox is not None else None,
        )
        self.tools = Tools(toolset, sandbox)
        self.database_git = DatabaseGit(git) if git is not None else None

    # --- The system

    def status(self) -> dict:
        """Whether PyRI is up: {device_manager (where it is), reachable, services: {nickname: status} of the core
        services (variable_storage, devices_states, sandbox, program_master; status ready, error, connected,
        disconnected or missing), devices: the other active devices (as devices.list gives them), ready (True when
        every service and device is ready), and error (why the state couldn't be read, if it couldn't)}"""
        ret = {
            "device_manager": self._connection.where() if self._connection is not None else None,
            "reachable": True,
            "services": {n: "missing" for n in CORE_SERVICES},
            "devices": [],
            "ready": False,
        }
        if self._connection is not None:
            try:
                self._connection.device_manager()
            except PyriError as e:
                ret["reachable"] = False
                ret["error"] = str(e)
                return ret
        try:
            devices = self._system_tools.list_devices(show_quiet=True)
        except PyriError as e:
            ret["error"] = str(e)
            return ret
        for d in devices:
            if d["nickname"] in CORE_SERVICES:
                ret["services"][d["nickname"]] = d["status"]
            elif not d.get("quiet"):
                ret["devices"].append(d)
        ret["ready"] = all(s == "ready" for s in ret["services"].values()) and all(
            d["status"] == "ready" for d in ret["devices"]
        )
        return ret

    def wait_ready(self, timeout: float = 60.0, poll: float = 0.5) -> dict:
        """Wait until the core services and the active devices are ready, and return status(). Raises Timeout (with
        the last status as its result) if they aren't in timeout seconds."""
        deadline = time.monotonic() + timeout
        while True:
            s = self.status()
            if s["ready"]:
                return s
            if time.monotonic() >= deadline:
                not_ready = [n for n, v in s["services"].items() if v != "ready"]
                not_ready += [d["nickname"] for d in s["devices"] if d["status"] != "ready"]
                why = s.get("error") or f"not ready: {', '.join(not_ready)}"
                raise Timeout(f"PyRI wasn't ready in {timeout:g} s ({why})", s)
            time.sleep(poll)

    def stop_all(self) -> dict:
        """Stop everything: the tools' background actions of this client, every procedure the sandbox runs, and the
        main program. Each is tried even if another fails. Returns {actions_stopped, sandbox_stopped,
        program_stopped, errors}; raises ServiceUnavailable if neither the sandbox nor the program master could be
        reached."""
        ret = {"actions_stopped": self.tools.stop_actions(), "errors": []}
        for key, fn in (
            ("sandbox_stopped", self._sandbox.stop_all if self._sandbox is not None else None),
            ("program_stopped", self.program.stop if self.program is not None else None),
        ):
            if fn is None:
                ret[key] = False
                continue
            try:
                fn()
                ret[key] = True
            except PyriError as e:
                ret[key] = False
                ret["errors"].append(str(e))
        if not ret["sandbox_stopped"] and not ret["program_stopped"]:
            raise ServiceUnavailable("Nothing could be stopped: " + "; ".join(ret["errors"] or ["no services"]))
        return ret

    def output(
        self, follow: bool = False, tail: Optional[int] = None, run: Optional[int] = None, history: bool = True
    ) -> Iterator[dict]:
        """The sandbox's output: each entry {output_number, type (output, status, info, error, debug or generic),
        time, procedure, run_number, text, call_path}. The sandbox keeps the last 10000.

        history: first the kept output (False: only what comes from now on; implies follow). tail: only the last
        tail entries of it. run: only the entries of that procedure run (its run_number). follow: then the new
        output as it comes, until the caller stops iterating (or Ctrl-C); without it, the iteration ends after the
        kept output. Raises ServiceUnavailable if the sandbox goes away."""
        import collections

        from .sandbox import OUTPUT_PAGE

        if self._sandbox is None:
            raise ServiceUnavailable("There is no connection to the PyRI sandbox")

        def keep(e):
            return run is None or e["run_number"] == run

        gen = self._sandbox.open_output(0 if history else None)
        try:

            def next_page():
                try:
                    return gen.Next()
                except PyriError:
                    raise
                except Exception as e:
                    raise ServiceUnavailable(f"The sandbox's output stopped: {e}") from e

            if history:
                kept = collections.deque(maxlen=tail) if tail is not None else collections.deque()
                while True:
                    page = next_page()
                    kept.extend(e for e in page if keep(e))
                    if tail is None:
                        while kept:
                            yield kept.popleft()
                    if len(page) < OUTPUT_PAGE:
                        break
                yield from kept
                if not follow:
                    return
            while True:
                for e in next_page():
                    if keep(e):
                        yield e
        finally:
            try:
                gen.Close()
            except Exception:
                pass

    # --- The connection

    def close(self) -> None:
        """Stop this client's tool actions and forget the connection"""
        self.tools.stop_actions()
        if self._connection is not None:
            self._connection.close()

    def __enter__(self) -> "PyriClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
