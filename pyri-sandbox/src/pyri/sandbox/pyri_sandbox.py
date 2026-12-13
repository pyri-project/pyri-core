import re
from RestrictedPython import compile_restricted
import threading
import RobotRaconteur as RR
from RobotRaconteur.RobotRaconteurPythonError import StopIterationException
from pyri.device_manager_client import DeviceManagerClient
from .restricting_transformer import PyriRestrictingNodeTransformer
from .blockly_compiler import BlocklyCompiler
from . import guards
from pyri.sandbox_context import PyriSandboxContext, PyriSandboxContextScope, PyriSandboxActionRunner
from pyri.plugins.sandbox_functions import get_all_plugin_sandbox_functions
from pyri.plugins.blockly import get_all_blockly_blocks
from pyri.sandbox_context import call_procedure  # noqa: F401  (re-exported for plugins)
from pyri import user_module as um
from pyri.plugins.blockly import get_all_blockly_categories, blockly_block_to_json, build_blockly_toolbox
from pyri.plugins.sandbox_functions import sandbox_functions_info
from pyri.plugins.mcp_tools import get_all_mcp_tools
from pyri.util import mcp_schema
import inspect
from .execution_state import (
    DebugClients,
    ExecutionTracker,
    HAS_MONITORING,
    PyriSandboxStoppedError,
    RUN_STATE_COMPLETED,
    RUN_STATE_ERROR,
    RUN_STATE_STOPPED,
)
from .diagnostics import Diagnostic
from pyri.util.procedures import ACTION_STATUS_COMPLETE, ACTION_STATUS_RUNNING
from .user_modules import (
    UserModuleRegistry,
    StoredProcedureProxy,
    query_names,
    PROCEDURE_DEVICE,
    PROCEDURE_TAGS,
    USER_MODULE_DEVICE,
    stored_procedure_info,
    module_procedure_info,
    procedure_call_block,
    procedures_toolbox_category,
    format_print,
)
import json
import numpy

import copy
import traceback
import time

from RobotRaconteurCompanion.Util.DateTimeUtil import DateTimeUtil

# A stored procedure, or "module.procedure" for a procedure in a user module
_valid_name_re = re.compile(r"[a-zA-Z][a-zA-Z0-9_]*(\.[a-zA-Z][a-zA-Z0-9_]*)?")
# An MCP subtool: "<plugin prefix or user module>.<name>"
_valid_mcp_tool_re = re.compile(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*")
# The names of MCP subtool runs: "mcp:<tool>"
MCP_RUN_PREFIX = "mcp:"
_policy = PyriRestrictingNodeTransformer

# Blocks the editor uses that are not in the toolbox (the Variables category is filled in by Blockly)
_BLOCKLY_EXTRA_TYPES = ["variables_get", "variables_set", "procedures_defnoreturn", "procedures_defreturn"]

# safe_builtins = copy.deepcopy(safe_builtins_zope)


class PrintCollector:
    def __init__(self):
        self.printed = []
        self.print_event = RR.EventHook()

    def __call__(self, _gettattr_=None):
        return self

    def write(self, text):
        self.printed.append(str(text))
        self.print_event.fire(str(text))

    def _call_print(self, *objects, sep=" ", end="\n", file=None, flush=False):
        """print() in procedures: print(a, b, sep=..., end=...) makes one output entry"""
        if file is not None:
            raise TypeError("print(file=...) is not allowed in procedures")
        self.write(format_print(objects, sep, end))


class PyriSandbox:
    def __init__(
        self,
        device_manager,
        device_info=None,
        node: RR.RobotRaconteurNode = None,
        blockly_compiler_dir=None,
        debug_enabled=True,
    ):
        self._lock = threading.RLock()
        if node is None:
            self._node = RR.RobotRaconteurNode.s
        else:
            self._node = node
        self.device_info = device_info
        self._blockly_compiler_dir = blockly_compiler_dir

        self._status_type = self._node.GetStructureType("tech.pyri.sandbox.ProcedureExecutionStatus")
        self._mcp_status_type = self._node.GetStructureType("tech.pyri.sandbox.McpToolStatus")
        self._action_const = self._node.GetConstants("com.robotraconteur.action")
        self._sandbox_const = self._node.GetConstants("tech.pyri.sandbox")
        self._output_codes = self._sandbox_const["ProcedureOutputTypeCode"]

        self._blockly_compiler = BlocklyCompiler(compiler_dir=self._blockly_compiler_dir)

        self._device_manager = device_manager

        self._executors = []
        self._stopped = False
        self._running = False

        self._output = []
        self._output_evt = threading.Condition()

        self._datetime_util = DateTimeUtil(node=self._node)
        self._run_number = 0

        self._procedure_output_type = self._node.GetStructureType("tech.pyri.sandbox.ProcedureOutput")
        self._procedure_output_list_type = self._node.GetStructureType("tech.pyri.sandbox.ProcedureOutputList")

        # Where the running procedure is (execution highlighting) and the stop trap
        self._tracker = ExecutionTracker()
        self._execution_state_type = self._node.GetStructureType("tech.pyri.sandbox.ProcedureExecutionState")
        self._execution_frame_type = self._node.GetStructureType("tech.pyri.sandbox.ProcedureExecutionFrame")

        # Debugging: the debug objref (Python 3.12+, unless disabled for this sandbox)
        self._debug_enabled = bool(debug_enabled)
        self._debug_clients = DebugClients(self._tracker)
        self._debug = PyriSandboxDebug(self)

        self._lists_lock = threading.Lock()
        self._lists = None
        # The user modules of the running procedure, once loaded
        self._active_registry = None
        self._lists_key_value = None

    def execute_procedure(self, procedure_name, params):
        return self._execute_procedure(procedure_name, params)

    def _execute_procedure(self, procedure_name, params, stepping=False):
        run_number = 0
        try:
            if _valid_name_re.fullmatch(procedure_name) is None:
                raise RR.InvalidArgumentException("Procedure name is invalid")

            variable_manager = self._device_manager.get_device_client("variable_storage", 1)

            if "." not in procedure_name:
                # Stored procedure: fail early if it doesn't exist. It is compiled when the run starts, after the
                # user modules load, so Blockly procedures can use blocks from user modules.
                procedure_tags = variable_manager.getf_variable_tags("procedure", procedure_name)
                assert any(t in procedure_tags for t in PROCEDURE_TAGS), (
                    "Invalid procedure type (must be pyri or blockly)"
                )

            print_collector = PrintCollector()
            self._run_number += 1
            run_number = self._run_number
            executor = ExecuteProcedureGenerator(
                self,
                procedure_name,
                variable_manager,
                params,
                print_collector,
                self._node,
                self._device_manager,
                self._status_type,
                run_number,
                stepping,
            )
            with self._lock:
                if self._stopped:
                    raise RR.InvalidOperationException("Sandbox is stopping")
                self._executors.append(executor)
            self._send_print(
                f'Procedure "{procedure_name}" started',
                procedure_name,
                self._output_codes["status"],
                run_number=run_number,
            )
            return executor
        except Exception:
            self._send_print(
                f'Execute procedure "{procedure_name}" failed:\n\n{traceback.format_exc()}',
                procedure_name,
                self._output_codes["error"],
                run_number=run_number,
            )
            raise

    def execute_mcp_tool(self, tool_name, arguments_json):
        run_name = MCP_RUN_PREFIX + str(tool_name)
        run_number = 0
        try:
            if _valid_mcp_tool_re.fullmatch(tool_name) is None:
                raise RR.InvalidArgumentException(f'Invalid MCP subtool name "{tool_name}"')
            try:
                arguments = json.loads(arguments_json) if arguments_json else {}
            except ValueError as e:
                raise RR.InvalidArgumentException(f"The arguments are not JSON: {e}") from None
            if not isinstance(arguments, dict):
                raise RR.InvalidArgumentException("The arguments must be a JSON object")
            prefix = tool_name.split(".", 1)[0]
            plugin_tools = get_all_mcp_tools()
            plugin_tool = plugin_tools.get(tool_name)
            if plugin_tool is not None:
                # Fail early, before a run starts
                if plugin_tool.runs_in != "sandbox":
                    raise RR.InvalidArgumentException(
                        f"MCP subtool {tool_name} runs in the MCP server, not in the sandbox"
                    )
                _bind_mcp_arguments(tool_name, plugin_tool.function, arguments)
            elif any(n.split(".", 1)[0] == prefix for n in plugin_tools):
                raise RR.InvalidArgumentException(f"There is no MCP subtool {tool_name}")

            variable_manager = self._device_manager.get_device_client("variable_storage", 1)
            print_collector = PrintCollector()
            self._run_number += 1
            run_number = self._run_number
            executor = ExecuteMcpToolGenerator(
                self,
                tool_name,
                arguments,
                variable_manager,
                print_collector,
                self._node,
                self._device_manager,
                self._mcp_status_type,
                run_number,
            )
            with self._lock:
                if self._stopped:
                    raise RR.InvalidOperationException("Sandbox is stopping")
                self._executors.append(executor)
            self._send_print(
                f'MCP subtool "{tool_name}" started',
                run_name,
                self._output_codes["status"],
                run_number=run_number,
            )
            return executor
        except Exception:
            self._send_print(
                f'MCP subtool "{tool_name}" failed:\n\n{traceback.format_exc()}',
                run_name,
                self._output_codes["error"],
                run_number=run_number,
            )
            raise

    # The lists of blocks, functions and procedures that editors use. They include the user modules and the generated
    # procedure call blocks, so they are built here and cached until a procedure or user module changes.

    def _lists_key(self, var_storage):
        infos = var_storage.query_variables_info(
            json.dumps({"device": {"$in": [PROCEDURE_DEVICE, USER_MODULE_DEVICE]}})
        )
        key = []
        for i in infos:
            t = i.updated_on
            key.append((i.device, i.name, i.uid, int(t[0]["seconds"]), int(t[0]["nanoseconds"]), tuple(sorted(i.tags))))
        return tuple(sorted(key))

    def _get_lists(self, registry=None):
        """The editor lists. registry: the user modules of the running procedure, already loaded"""
        var_storage = self._device_manager.get_device_client("variable_storage", 1)
        key = self._lists_key(var_storage)
        with self._lists_lock:
            if self._lists is not None and self._lists_key_value == key:
                return self._lists
        if registry is not None:
            lists = _SandboxLists(var_storage, registry)
        else:
            reg = UserModuleRegistry.from_variable_storage(var_storage)
            entered = reg.enter(blocking=False)
            # The modules are loaded by a running procedure, or by another call listing them (briefly): wait for
            # that one, so these lists have the current modules, unless a procedure runs
            deadline = time.monotonic() + LISTS_WAIT_TIMEOUT
            while not entered:
                with self._lists_lock:
                    active = self._active_registry
                if active is not None:
                    # A procedure is running with its own modules loaded: list them, as the run loaded them. Not
                    # cached: the run's modules may be older than the variables
                    return _SandboxLists(var_storage, active)
                if time.monotonic() >= deadline:
                    break
                entered = reg.enter(timeout=0.1)
            if entered:
                try:
                    reg.load_all(
                        reserved_names=self._reserved_names(var_storage), mcp_tool_prefixes=_mcp_tool_prefixes()
                    )
                    lists = _SandboxLists(var_storage, reg)
                finally:
                    reg.__exit__(None, None, None)
            else:
                with self._lists_lock:
                    if self._lists is not None:
                        return self._lists
                lists = _SandboxLists(var_storage, UserModuleRegistry({}, wheel_modules={}))
                lists.diagnostics.append(
                    Diagnostic(
                        "User modules are not listed while a procedure runs: refresh the lists after it finishes"
                    )
                )
                return lists
        with self._lists_lock:
            self._lists = lists
            self._lists_key_value = key
        return lists

    def _reserved_names(self, var_storage):
        return list(get_all_plugin_sandbox_functions().keys()) + query_names(
            var_storage, PROCEDURE_DEVICE, PROCEDURE_TAGS
        )

    def getf_blockly_blocks(self):
        return self._get_lists().blocks_json

    def getf_blockly_toolbox(self):
        return self._get_lists().toolbox_json

    def getf_sandbox_functions(self):
        return self._get_lists().functions_json

    def getf_blockly_block_catalog(self):
        lists = self._get_lists()
        categories = {}

        def walk(contents, category):
            for c in contents or []:
                kind = str(c.get("kind", "")).lower()
                if kind == "category":
                    walk(c.get("contents"), c.get("name") or category)
                elif kind == "block" and c.get("type"):
                    categories.setdefault(c["type"], category)

        walk(json.loads(lists.toolbox_json).get("contents"), None)
        types = list(categories)
        types += [t for t in lists.blocks if t not in categories]
        types += [t for t in _BLOCKLY_EXTRA_TYPES if t not in types]
        catalog = self._blockly_compiler.block_catalog(types, lists.blocks)
        for c in catalog:
            b = lists.blocks.get(c["type"])
            c["category"] = b.category if b is not None else categories.get(c["type"], "Variables")
            if b is not None:
                c["doc"] = b.docstring or ""
                if b.sandbox_function_name:
                    c["sandbox_function"] = b.sandbox_function_name
                elif b.sandbox_function_name_selector:
                    sel = b.sandbox_function_name_selector
                    c["sandbox_function"] = {
                        "selector_field": sel.selector_field,
                        "functions": dict(sel.sandbox_function_names),
                    }
        return json.dumps(catalog)

    def compile_blockly_procedure(self, blockly_json):
        lists = self._get_lists()
        res = self._blockly_compiler.check_compile(blockly_json, lists.blocks)
        code = res.pop("code", None)
        if code is not None and not res["problems"]:
            try:
                compile_restricted(code, "<blockly procedure>", "exec", policy=_policy)
            except SyntaxError as e:
                res["problems"].append(f"The sandbox refuses the Python it compiles to: {e}")
        res["python"] = code
        return json.dumps(res)

    def getf_procedures(self):
        return self._get_lists().procedures_json

    def getf_mcp_tools(self):
        return self._get_lists().mcp_tools_json

    def getf_user_module_diagnostics(self):
        """A JSON list of diagnostic records (diagnostics.Diagnostic.to_json)"""
        return json.dumps([d.to_json() for d in self._get_lists().diagnostics])

    def stop_all(self):
        with self._lock:
            ex = self._executors
            if len(ex) != 0:
                self._stopped = True

        for e in ex:
            e._stopped()

    @property
    def debug_supported(self):
        return HAS_MONITORING and self._debug_enabled

    def get_debug(self):
        """The debug objref: the one gate for all debugging"""
        if not HAS_MONITORING:
            raise RR.InvalidOperationException("Debugging requires Python 3.12 or newer")
        if not self._debug_enabled:
            raise RR.InvalidOperationException("Debugging is disabled for this sandbox")
        return self._debug, "tech.pyri.sandbox.PyriSandboxDebug"

    def _close(self):
        try:
            self._blockly_compiler.close()
        except:
            pass
        self._debug_clients.close()
        self._tracker.close()

    def _execution_complete(self, executor):
        with self._lock:
            if executor in self._executors:
                self._executors.remove(executor)
                self._stopped = False
                self._running = False

    def _send_print(self, text, procedure_name, status, call_path=None, run_number=0):
        """Add an output. run_number is the run it belongs to (execute_procedure counts runs from 1), or 0."""
        with self._output_evt:
            o = self._procedure_output_type()
            o.output_number = 1
            if len(self._output) > 0:
                o.output_number = self._output[-1].output_number + 1
            o.output_type = status
            o.time = self._datetime_util.UtcNow(self.device_info)
            o.procedure_name = procedure_name
            o.procedure_run_number = run_number
            o.output = text
            o.call_path = list(call_path) if call_path else [procedure_name]

            self._output.append(o)
            while len(self._output) > 10000:
                self._output.pop(0)

            self._output_evt.notify_all()

    def getf_output(self):
        return PyriSandboxOutputGenerator(self)

    def getf_execution_state(self):
        return PyriSandboxExecutionStateGenerator(self)

    def _execution_state(self):
        """The tracker's state as a ProcedureExecutionState"""
        snap = self._tracker.snapshot()
        ret = self._execution_state_type()
        ret.seqno = snap["seqno"]
        ret.run_state = snap["run_state"]
        ret.procedure_name = snap["procedure_name"]
        ret.procedure_run_number = snap["procedure_run_number"]
        ret.error_message = snap["error_message"]
        ret.pause_reason = snap["pause_reason"]
        ret.pause_id = snap["pause_id"]
        ret.debug_supported = self.debug_supported
        frames = []
        for f in snap["frames"]:
            fr = self._execution_frame_type()
            fr.source_type = f["source_type"]
            fr.source_name = f["source_name"]
            fr.function_name = f["function_name"]
            fr.line_number = int(f["line_number"])
            fr.block_ids = list(f["block_ids"])
            frames.append(fr)
        ret.frames = frames
        return ret


class PyriSandboxOutputGenerator:
    """getf_output: the output made after the generator was created. The first Next() returns at once, with any output
    since then (possibly none), so a client knows it is attached before it starts a procedure. Later calls wait for new
    output, or return an empty list after 10 s (heartbeat)."""

    def __init__(self, parent):
        self.parent = parent
        self._max_output = 1000
        self._closed = False
        self._first = True
        self._node = self.parent._node
        self._procedure_output_type = self._node.GetStructureType("tech.pyri.sandbox.ProcedureOutput")
        self._procedure_output_list_type = self._node.GetStructureType("tech.pyri.sandbox.ProcedureOutputList")
        # Start from the output there is now, not from when the first Next() arrives: output made in between (for
        # example by a procedure the client starts right after getf_output) is not skipped
        with self.parent._output_evt:
            output = self.parent._output
            self._current_num = output[-1].output_number if output else 0

    def _take_output(self):
        """The output after _current_num, at most _max_output entries, or None. Call with _output_evt held."""
        output = self.parent._output
        if not output or self._current_num >= output[-1].output_number:
            return None
        start_ind = max(self._current_num + 1 - output[0].output_number, 0)
        end_ind = min(start_ind + self._max_output, len(output))
        ret = self._procedure_output_list_type()
        ret.first_output_number = output[start_ind].output_number
        ret.output_list = output[start_ind:end_ind]
        self._current_num = ret.output_list[-1].output_number
        return ret

    def _empty(self):
        ret = self._procedure_output_list_type()
        ret.output_list = []
        return ret

    def Next(self):
        with self.parent._output_evt:
            if self._closed:
                raise RR.StopIterationException("")
            if self._first:
                self._first = False
                return self._take_output() or self._empty()
            t_end = time.monotonic() + 10.0
            while True:
                if self._closed:
                    raise RR.StopIterationException("")
                ret = self._take_output()
                if ret is not None:
                    return ret
                remaining = t_end - time.monotonic()
                if remaining <= 0:
                    return self._empty()
                self.parent._output_evt.wait(remaining)

    def Close(self):
        with self.parent._output_evt:
            self._closed = True
            self.parent._output_evt.notify_all()

    def Abort(self):
        with self.parent._output_evt:
            self._closed = True
            self.parent._output_evt.notify_all()


# How long the editor lists wait for another call that is loading the user modules
LISTS_WAIT_TIMEOUT = 5.0


class PyriSandboxExecutionStateGenerator:
    """getf_execution_state: the first Next returns the current state, later ones wait until it changes (at most every
    MIN_PUBLISH_INTERVAL while a procedure runs), or return it unchanged after HEARTBEAT seconds.

    Next is asynchronous (AsyncNext), so a waiting client holds no thread: the request is kept until the tracker's
    listener (a run began or ended) or a node timer (the poll while a procedure runs, or the heartbeat) sends the
    state, from the node's thread pool."""

    HEARTBEAT = 10.0

    def __init__(self, parent):
        self._parent = parent
        self._node = parent._node
        self._tracker = parent._tracker
        self._lock = threading.Lock()
        self._last_seqno = None
        self._last_sent = 0.0
        self._closed = False
        # The waiting AsyncNext: its handler, and when it is sent the state unchanged
        self._handler = None
        self._deadline = 0.0
        self._timer = None
        self._timer_due = None
        self._tracker.add_listener(self._changed)

    def AsyncNext(self, handler):
        with self._lock:
            if self._closed:
                err = RR.StopIterationException("")
            elif self._handler is not None:
                err = RR.InvalidOperationException("Next is already waiting")
            else:
                err = None
                self._handler = handler
                self._deadline = time.monotonic() + self.HEARTBEAT
        if err is not None:
            handler(None, err)
            return
        self._check()

    def _changed(self):
        # In the thread that changed the state (such as the procedure's run thread): send from the thread pool
        try:
            self._node.PostToThreadPool(self._check)
        except Exception:
            pass  # The node is shutting down

    def _check(self, *args):
        """Send the state to the waiting AsyncNext if it is due, else check again when it will be"""
        with self._lock:
            handler = self._handler
            if handler is None:
                return
            if not self._closed:
                if self._last_seqno is not None:
                    delay = self._tracker.publish_delay(self._last_seqno, self._last_sent, self._deadline)
                    if delay > 0:
                        self._arm_timer(delay)
                        return
                try:
                    ret = self._parent._execution_state()
                except Exception as e:
                    self._handler = None
                    ret, err = None, e
                else:
                    self._handler = None
                    self._last_seqno = ret.seqno
                    self._last_sent = time.monotonic()
                    err = None
            else:
                self._handler = None
                ret, err = None, RR.StopIterationException("")
        handler(ret, err)

    def _arm_timer(self, delay):
        """A one-shot node timer that calls _check after delay seconds (unless an earlier one is armed). Holds
        self._lock."""
        due = time.monotonic() + delay
        if self._timer is not None and self._timer_due is not None and self._timer_due <= due:
            return
        self._stop_timer()

        def fired(ev):
            with self._lock:
                if self._timer is timer:
                    self._timer = None
                    self._timer_due = None
            self._check()

        try:
            timer = self._node.CreateTimer(max(delay, 0.001), fired, True)
            self._timer = timer
            self._timer_due = due
            timer.Start()
        except Exception:
            traceback.print_exc()
            self._timer = None
            self._timer_due = None

    def _stop_timer(self):
        if self._timer is not None:
            try:
                self._timer.TryStop()
            except Exception:
                pass
            self._timer = None
            self._timer_due = None

    def Close(self):
        with self._lock:
            self._closed = True
            self._stop_timer()
        self._tracker.remove_listener(self._changed)
        # A waiting AsyncNext ends with StopIteration
        self._check()

    def Abort(self):
        self.Close()


class PyriSandboxDebug:
    """The sandbox's debug object (objref debug): pause, step, breakpoints and variables of procedures and stored
    user modules. Calls only change the tracker's state: the paused run waits on its own thread."""

    def __init__(self, sandbox):
        self._sandbox = sandbox
        self._tracker = sandbox._tracker
        self._clients = sandbox._debug_clients
        self._variable_type = sandbox._node.GetStructureType("tech.pyri.sandbox.DebugVariable")

    def execute_procedure_stepping(self, procedure_name, parameters):
        return self._sandbox._execute_procedure(procedure_name, parameters, stepping=True)

    def pause(self):
        try:
            self._tracker.pause()
        except ValueError as e:
            raise RR.InvalidOperationException(str(e))

    def resume(self):
        try:
            self._tracker.resume()
        except ValueError as e:
            raise RR.InvalidOperationException(str(e))

    def step(self, kind):
        if int(kind) not in (0, 1, 2):
            raise RR.InvalidArgumentException("Invalid step kind")
        try:
            self._tracker.resume(int(kind))
        except ValueError as e:
            raise RR.InvalidOperationException(str(e))

    def setf_breakpoints(self, client_id, source_type, source_name, lines, block_ids):
        if source_type not in ("procedure", "user_module"):
            raise RR.InvalidArgumentException('source_type must be "procedure" or "user_module"')
        lines = [int(x) for x in (lines if lines is not None else [])]
        block_ids = [str(x) for x in (block_ids or [])]
        self._clients.set_breakpoints(str(client_id), source_type, str(source_name), lines, block_ids)
        code_lines = self._code_lines(source_type, str(source_name))
        return numpy.array([x for x in lines if x in code_lines], dtype=numpy.int32)

    def _code_lines(self, source_type, source_name):
        """The lines of a stored procedure or user module that have code: breakpoints elsewhere never pause"""
        try:
            var_storage = self._sandbox._device_manager.get_device_client("variable_storage", 1)
            device = PROCEDURE_DEVICE if source_type == "procedure" else USER_MODULE_DEVICE
            src = var_storage.getf_variable_value(device, source_name).data
            if source_type == "procedure":
                tags = var_storage.getf_variable_tags(device, source_name)
                if "procedure:pyri" not in tags:
                    return set()  # Blockly: breakpoints are on blocks
                code = compile_restricted(src, f"<procedure {source_name}>", "exec", policy=_policy)
            else:
                code = compile(src, f"<user_module {source_name}>", "exec")
        except Exception:
            return set()
        lines = set()
        todo = [code]
        while todo:
            c = todo.pop()
            lines.update(ln for _, _, ln in c.co_lines() if ln is not None)
            todo.extend(k for k in c.co_consts if isinstance(k, type(code)))
        return lines

    def setf_exception_breakpoints(self, client_id, filters):
        try:
            self._clients.set_exception_filters(str(client_id), [str(f) for f in (filters or [])])
        except ValueError as e:
            raise RR.InvalidArgumentException(str(e))

    def clear_breakpoints(self, client_id):
        self._clients.clear(str(client_id))

    def keepalive(self, client_id):
        self._clients.keepalive(str(client_id))

    def getf_frame_variables(self, pause_id, frame_index, path):
        try:
            variables = self._tracker.frame_variables(pause_id, frame_index, path)
        except (ValueError, KeyError) as e:
            raise RR.InvalidOperationException(str(e))
        except IndexError as e:
            raise RR.InvalidArgumentException(str(e))
        except TimeoutError as e:
            raise RR.OperationTimeoutException(str(e))
        ret = []
        for v in variables:
            d = self._variable_type()
            d.name = v["name"]
            d.display_name = v["display_name"]
            d.type_name = v["type_name"]
            d.value = v["value"]
            d.expandable = v["expandable"]
            d.path = v["path"]
            ret.append(d)
        return ret


class _SandboxLists:
    """Blocks, toolbox, sandbox functions and procedures, with the user modules of a loaded registry"""

    def __init__(self, var_storage, registry):
        plugin_functions = get_all_plugin_sandbox_functions()
        self.diagnostics = list(registry.diagnostics)

        procedures = []
        for name in query_names(var_storage, PROCEDURE_DEVICE, PROCEDURE_TAGS):
            try:
                tags = var_storage.getf_variable_tags(PROCEDURE_DEVICE, name)
                kind = "pyri" if "procedure:pyri" in tags else "blockly"
                src = var_storage.getf_variable_value(PROCEDURE_DEVICE, name).data
                info = stored_procedure_info(name, kind, src)
            except Exception as e:
                info = {"name": name, "kind": "unknown", "module": None, "parameters": [], "doc": "", "error": str(e)}
            line = info.pop("error_line", 0)
            column = info.pop("error_column", 0)
            if "error" in info:
                self.diagnostics.append(
                    Diagnostic(
                        f'Procedure "{name}": {info["error"]}',
                        source_type="procedure",
                        source_name=name,
                        line=line,
                        column=column,
                    )
                )
            procedures.append(info)
        for module_name in sorted(registry.procedures):
            for p_name in sorted(registry.procedures[module_name]):
                procedures.append(module_procedure_info(module_name, registry.procedures[module_name][p_name]))
        self.procedures = procedures

        self.call_blocks = {}
        for info in procedures:
            b = procedure_call_block(info)
            self.call_blocks[b.name] = b

        module_blocks = registry.blockly_blocks()
        self.diagnostics.extend(d for d in registry.diagnostics if d not in self.diagnostics)
        blocks = dict(get_all_blockly_blocks())
        for n, b in module_blocks.items():
            if n in blocks:
                self.diagnostics.append(
                    Diagnostic(f'Blockly block "{n}" of a user module conflicts with a plugin block')
                )
                continue
            blocks[n] = b
        categories = dict(get_all_blockly_categories())
        for n, c in registry.blockly_category_objects().items():
            categories.setdefault(n, c)
        toolbox = build_blockly_toolbox(blocks, categories, [procedures_toolbox_category(self.call_blocks, procedures)])

        self.blocks = dict(blocks)
        self.blocks.update(self.call_blocks)
        functions = dict(registry.sandbox_functions)
        functions.update(plugin_functions)

        self.blocks_json = json.dumps([blockly_block_to_json(b) for b in self.blocks.values()])
        self.toolbox_json = json.dumps(toolbox)
        functions_info = sandbox_functions_info(functions)
        for f in functions_info:
            # The user module of a function, or None for a plugin's
            f["module"] = (
                registry.sandbox_function_modules.get(f["name"]) if f["name"] not in plugin_functions else None
            )
        self.functions_json = json.dumps({"all_functions": functions_info})
        self.procedures_json = json.dumps(procedures)

        # The MCP subtools that run in the sandbox: the plugins', then the user modules'
        mcp_tools = []
        for name, t in sorted(get_all_mcp_tools().items()):
            if t.runs_in != "sandbox":
                continue
            try:
                mcp_tools.append(_mcp_tool_entry(name, t.kind, t.function, "plugin", None))
            except Exception as e:
                self.diagnostics.append(Diagnostic(f"MCP subtool {name} of a plugin: {e}"))
        for name, t in sorted(registry.mcp_tools.items()):
            try:
                mcp_tools.append(_mcp_tool_entry(name, t.kind, t.func, "user_module", name.split(".", 1)[0]))
            except Exception as e:
                self.diagnostics.append(Diagnostic(f"MCP subtool {name}: {e}"))
        self.mcp_tools_json = json.dumps(mcp_tools)


def _mcp_tool_prefixes():
    return {n.split(".", 1)[0] for n in get_all_mcp_tools()}


def _mcp_tool_entry(name, kind, func, source, module):
    return {
        "name": name,
        "kind": kind,
        "description": inspect.getdoc(func) or "",
        "input_schema": mcp_schema.function_schema(func),
        "source": source,
        "module": module,
    }


def _bind_mcp_arguments(tool_name, func, arguments):
    try:
        return mcp_schema.bind_arguments(func, arguments)
    except mcp_schema.ArgumentError as e:
        raise RR.InvalidArgumentException(f"Bad arguments for {tool_name}: {e}") from None


class _ProcedureRun:
    """The names one run's procedures can use, and the stored procedures it has compiled"""

    def __init__(self, sandbox, var_storage, registry, print_collector):
        self._sandbox = sandbox
        self._var_storage = var_storage
        self._registry = registry
        self._compiled = {}

        plugin_functions = get_all_plugin_sandbox_functions()
        stored_names = query_names(var_storage, PROCEDURE_DEVICE, PROCEDURE_TAGS)
        registry.load_all(
            reserved_names=list(plugin_functions.keys()) + list(stored_names), mcp_tool_prefixes=_mcp_tool_prefixes()
        )
        self.diagnostics = registry.diagnostics

        module_proxies = registry.module_proxies()
        protected = list(plugin_functions.keys()) + list(registry.sandbox_functions.keys()) + list(module_proxies)
        sandbox_builtins = guards.get_pyri_builtins_with_name_guard(protected)

        g = {"__builtins__": sandbox_builtins}
        for n in stored_names:
            g[n] = StoredProcedureProxy(self.load_stored, n)
        g.update(module_proxies)
        g.update(registry.sandbox_functions)
        g.update(plugin_functions)
        g["_print_"] = print_collector
        tracker = sandbox._tracker
        g["_begin_blockly_statement_"] = tracker.begin_blockly_statement
        g["_end_blockly_statement_"] = tracker.end_blockly_statement
        self._tracker = tracker
        self._globals = g

    def blockly_blocks(self):
        return self._sandbox._get_lists(self._registry).blocks

    def load_stored(self, name):
        """Compile a stored procedure in its own globals and return its function"""
        fn = self._compiled.get(name)
        if fn is not None:
            return fn
        src = self._var_storage.getf_variable_value(PROCEDURE_DEVICE, name)
        tags = self._var_storage.getf_variable_tags(PROCEDURE_DEVICE, name)
        assert isinstance(src.data, str), "Procedure variable must be string"
        if "procedure:pyri" in tags:
            pyri_src = src.data
            self._tracker.set_blockly_names(name, None)
        elif "procedure:blockly" in tags:
            pyri_src, names = self._sandbox._blockly_compiler.compile(
                name, src.data, self.blockly_blocks(), statement_markers=True, variable_names=True
            )
            # The Blockly names of the variables, for the debugger
            self._tracker.set_blockly_names(name, names)
        else:
            raise AssertionError("Invalid procedure type (must be pyri or blockly)")
        byte_code = compile_restricted(pyri_src, f"<procedure {name}>", "exec", policy=_policy)
        self._tracker.instrument(byte_code)
        g = dict(self._globals)
        exec(byte_code, g)
        fn = g.get(name)
        if not callable(fn) or isinstance(fn, StoredProcedureProxy):
            raise NameError(f'Procedure "{name}" must define a function named "{name}"')
        self._compiled[name] = fn
        return fn

    def resolve(self, procedure_name, params):
        """The function and arguments of the procedure a run starts with"""
        if "." in procedure_name:
            try:
                info = self._registry.get_procedure(procedure_name)
            except KeyError as e:
                raise RR.InvalidArgumentException(str(e.args[0])) from None
            return info.func.__wrapped__, um.convert_procedure_args(info, params)
        return self.load_stored(procedure_name), list(params or [])

    def resolve_mcp_tool(self, tool_name):
        """The kind and function of an MCP subtool: a plugin's that runs in the sandbox, or a user module's"""
        t = get_all_mcp_tools().get(tool_name)
        if t is not None and t.runs_in == "sandbox":
            return t.kind, t.function
        info = self._registry.mcp_tools.get(tool_name)
        if info is None:
            module = tool_name.split(".", 1)[0]
            if module in self._registry.sources or module in self._registry.wheel_modules:
                if module not in self._registry.modules:
                    raise RR.InvalidArgumentException(f'User module "{module}" did not load')
                raise RR.InvalidArgumentException(f'User module "{module}" has no MCP subtool {tool_name}')
            raise RR.InvalidArgumentException(f"There is no MCP subtool {tool_name}")
        return info.kind, info.func


class ExecuteProcedureGenerator:
    def __init__(
        self,
        parent,
        procedure_name,
        var_storage,
        params,
        print_collector,
        node,
        device_manager,
        status_type,
        run_number,
        stepping=False,
    ):
        self._parent = parent
        self._procedure_name = procedure_name
        self._var_storage = var_storage
        self._params = params
        self._status_type = status_type
        self._print_collector = print_collector
        self._node = node
        self._device_manager = device_manager
        self._run = False
        # The first Next() returns the running status with the run number, without starting the procedure
        self._running_status_sent = False
        self._action_runner = PyriSandboxActionRunner()
        self._is_stopped = False
        self._run_number = run_number
        # Start paused (debug.execute_procedure_stepping)
        self._stepping = stepping
        self._pausable = True

    @property
    def procedure_name(self):
        return self._procedure_name

    @property
    def run_number(self):
        return self._run_number

    def _local_print(self, text):
        stack = PyriSandboxContext.call_stack
        name = stack[-1] if stack else self._procedure_name
        self._parent._send_print(text, name, self._parent._output_codes["output"], stack, self._run_number)

    # What output messages call the run: 'Procedure "name"'
    def _label(self):
        return f'Procedure "{self._procedure_name}"'

    # The start of the run's failure output, which clients look for: 'Execute procedure "name"'
    def _failed_label(self):
        return f'Execute procedure "{self._procedure_name}"'

    def _running_status(self):
        ret = self._status_type()
        ret.action_status = ACTION_STATUS_RUNNING
        ret.printed = []
        ret.result_code = ""
        ret.procedure_run_number = self._run_number
        return ret

    def _complete_status(self, res):
        assert isinstance(res, str) or res is None, "Result of procedure must be string"
        ret = self._status_type()
        ret.action_status = ACTION_STATUS_COMPLETE
        ret.printed = self._print_collector.printed
        ret.result_code = res or "SUCCESS"
        ret.procedure_run_number = self._run_number
        return ret

    def _stepping_entry(self):
        if not self._stepping:
            return None
        if "." in self._procedure_name:
            module, _, function = self._procedure_name.partition(".")
            return ("user_module", module, function)
        # The procedure function (not the module-level code that defines it)
        return ("procedure", self._procedure_name, self._procedure_name)

    def _invoke(self, run):
        """Run the procedure (in the run's context) and return its result"""
        fn, args = run.resolve(self._procedure_name, self._params)
        fn(*args)
        return PyriSandboxContext.proc_result

    def Next(self):
        with self._parent._lock:
            if not self._running_status_sent and not self._run and not self._is_stopped:
                self._running_status_sent = True
                return self._running_status()
        error_path = None
        try:
            with self._parent._lock:
                if self._run:
                    raise StopIterationException("Procedure completed")
                self._run = True

            if self._is_stopped:
                raise RR.OperationAbortedException("Procedure has been stopped")

            with self._parent._lock:
                if self._parent._running:
                    raise RR.InvalidOperationException("Sandbox already running a procedure")
                self._parent._running = True
            tracker = self._parent._tracker
            final_state = RUN_STATE_ERROR
            error_message = ""
            try:
                self._print_collector.print_event += self._local_print
                with PyriSandboxContextScope(
                    self._node,
                    self._device_manager,
                    self._print_collector.write,
                    self._action_runner,
                    procedure_name=self._procedure_name,
                ):
                    tracker.begin_run(
                        self._procedure_name, self._run_number, self._stepping_entry(), pausable=self._pausable
                    )
                    # A pause wakes the procedure's waits (time_wait, the waits for device actions) to pause there
                    self._action_runner.pause_point = tracker.wait_point
                    tracker.set_waker(self._action_runner.wake)
                    try:
                        if self._is_stopped:
                            # Stopped between the checks above and begin_run
                            tracker.stop()
                        # TODO: Execute in different thread
                        with UserModuleRegistry.from_variable_storage(
                            self._var_storage, code_hook=tracker.instrument
                        ) as registry:
                            run = _ProcedureRun(self._parent, self._var_storage, registry, self._print_collector)
                            with self._parent._lists_lock:
                                self._parent._active_registry = registry
                            for d in run.diagnostics:
                                self._parent._send_print(
                                    str(d),
                                    self._procedure_name,
                                    self._parent._output_codes["error"],
                                    run_number=self._run_number,
                                )
                            res = self._invoke(run)
                        # A background action failed and the procedure never waited for it: the run fails
                        self._action_runner.raise_unreported_errors()
                        # Actions the procedure didn't wait for end with it
                        self._action_runner.stop_running_actions()
                    except PyriSandboxStoppedError:
                        final_state = RUN_STATE_STOPPED
                        raise
                    except BaseException as e:
                        error_path = PyriSandboxContext.error_call_path
                        # Before a debugger pauses on the error: the robot doesn't keep moving
                        self._action_runner.stop_running_actions()
                        if not self._is_stopped:
                            # A debugger's "uncaught" exception filter: pause where it was raised
                            tracker.post_mortem(e)
                        if self._is_stopped:
                            # Stop aborted an action: the procedure sees the action's error, but the run was stopped
                            final_state = RUN_STATE_STOPPED
                        else:
                            error_message = f"{type(e).__name__}: {e}"
                        raise
                    finally:
                        self._action_runner.stop_running_actions()

                    ret = self._complete_status(res)
                    final_state = RUN_STATE_COMPLETED
                    self._parent._send_print(
                        f"{self._label()} complete",
                        self._procedure_name,
                        self._parent._output_codes["status"],
                        run_number=self._run_number,
                    )

                    return ret
            except PyriSandboxStoppedError:
                raise RR.OperationAbortedException("Procedure has been stopped")
            finally:
                tracker.end_run(final_state, error_message)
                with self._parent._lists_lock:
                    self._parent._active_registry = None
                self._parent._execution_complete(self)
        except BaseException as exp:
            if not isinstance(exp, RR.StopIterationException):
                where = ""
                if error_path and len(error_path) > 1:
                    where = f" in {' > '.join(error_path)}"
                self._parent._send_print(
                    f"{self._failed_label()} failed{where}:\n\n{traceback.format_exc()}",
                    self._procedure_name,
                    self._parent._output_codes["error"],
                    error_path,
                    self._run_number,
                )
            raise

    def Close(self):
        self._do_abort()

    def Abort(self):
        self._do_abort()

    def _stopped(self):
        self._do_abort()

    def _do_abort(self):
        with self._parent._lock:
            if not self._run:
                self._run = True
                self._parent._execution_complete(self)
                return
        # Before the abort: a wait the abort wakes raises in the run thread, which then needs to see the run stopped
        self._is_stopped = True
        self._action_runner.abort()
        self._parent._tracker.stop()


class ExecuteMcpToolGenerator(ExecuteProcedureGenerator):
    """A run of an MCP subtool (execute_mcp_tool), named "mcp:<tool>". It runs like a procedure (context, output,
    stop, the action runner, one run at a time), but the debugger doesn't pause it, and a read subtool can't make
    physical actions."""

    def __init__(
        self,
        parent,
        tool_name,
        arguments,
        var_storage,
        print_collector,
        node,
        device_manager,
        status_type,
        run_number,
    ):
        super().__init__(
            parent,
            MCP_RUN_PREFIX + tool_name,
            var_storage,
            [],
            print_collector,
            node,
            device_manager,
            status_type,
            run_number,
        )
        self._tool_name = tool_name
        self._arguments = arguments
        self._pausable = False

    def _label(self):
        return f'MCP subtool "{self._tool_name}"'

    def _failed_label(self):
        return self._label()

    def _running_status(self):
        ret = self._status_type()
        ret.action_status = ACTION_STATUS_RUNNING
        ret.printed = []
        ret.result_json = ""
        ret.procedure_run_number = self._run_number
        return ret

    def _complete_status(self, res):
        ret = self._status_type()
        ret.action_status = ACTION_STATUS_COMPLETE
        ret.printed = self._print_collector.printed
        ret.result_json = res
        ret.procedure_run_number = self._run_number
        return ret

    def _stepping_entry(self):
        return None

    def _invoke(self, run):
        kind, func = run.resolve_mcp_tool(self._tool_name)
        kwargs = _bind_mcp_arguments(self._tool_name, func, self._arguments)
        # Read subtools change nothing: functions marked @physical_action raise
        self._action_runner.allow_physical_actions = kind != "read"
        result = func(**kwargs)
        try:
            return json.dumps(mcp_schema.json_value(result))
        except TypeError as e:
            raise TypeError(f"MCP subtool {self._tool_name} returned a value that isn't JSON: {e}") from None
