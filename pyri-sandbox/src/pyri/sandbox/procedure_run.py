"""The names one run's procedures can use, and the procedures it compiles.

The sandbox service runs procedures restricted (RestrictedPython, the PyRI guards), with its execution tracker.
pyri-run (local_run) runs them the same way with restricted=True, or by default as plain Python, so a normal debugger
can step through them.
"""

import builtins
from pathlib import Path
from typing import Callable, Optional

from RestrictedPython import compile_restricted

from pyri import user_module as um
from pyri.plugins.mcp_tools import get_all_mcp_tools
from pyri.plugins.sandbox_functions import get_all_plugin_sandbox_functions

from . import guards
from .restricting_transformer import PyriRestrictingNodeTransformer
from .user_modules import StoredProcedureProxy, _module_print, format_print

POLICY = PyriRestrictingNodeTransformer


def mcp_tool_prefixes():
    return {n.split(".", 1)[0] for n in get_all_mcp_tools()}


class ContextPrintCollector:
    """The _print_ of restricted procedures outside the sandbox service: print() goes to the run's print_func"""

    def __call__(self, _getattr_=None):
        return self

    def _call_print(self, *objects, sep=" ", end="\n", file=None, flush=False):
        if file is not None:
            raise TypeError("print(file=...) is not allowed in procedures")
        _module_print(format_print(objects, sep, end))


class SandboxRestrictionError(SyntaxError):
    """A procedure the sandbox would refuse (pyri-run --strict)"""


class ProcedureRun:
    """The names one run's procedures can use, and the procedures it has compiled.

    source: a sources.ProcedureSource. registry: the run's UserModuleRegistry, entered. blockly_blocks: a function
    returning the blocks Blockly procedures can use (called only to compile one). blockly_compiler: a BlocklyCompiler.
    print_collector: the _print_ of restricted procedures (default: to the run's print_func). tracker: the sandbox's
    ExecutionTracker, or None (no instrumenting, no Blockly statement markers). restricted: compile procedures with
    RestrictedPython and run them with the PyRI guards, as the sandbox does. on_warning: called with the text of each
    warning, such as an unrestricted procedure the sandbox would refuse; strict: raise SandboxRestrictionError
    instead."""

    def __init__(
        self,
        source,
        registry,
        *,
        blockly_blocks: Callable[[], dict],
        blockly_compiler,
        print_collector=None,
        tracker=None,
        restricted: bool = True,
        on_warning: Optional[Callable[[str], None]] = None,
        strict: bool = False,
    ):
        self._source = source
        self._registry = registry
        self._blockly_blocks = blockly_blocks
        self._blockly_compiler = blockly_compiler
        self._tracker = tracker
        self._restricted = restricted
        self._on_warning = on_warning
        self._strict = strict
        self._compiled = {}

        plugin_functions = get_all_plugin_sandbox_functions()
        stored_names = source.procedure_names()
        registry.load_all(
            reserved_names=list(plugin_functions.keys()) + list(stored_names), mcp_tool_prefixes=mcp_tool_prefixes()
        )
        self.diagnostics = registry.diagnostics

        module_proxies = registry.module_proxies()
        if restricted:
            protected = list(plugin_functions.keys()) + list(registry.sandbox_functions.keys()) + list(module_proxies)
            g = {
                "__builtins__": guards.get_pyri_builtins_with_name_guard(protected),
                "_print_": print_collector if print_collector is not None else ContextPrintCollector(),
            }
        else:
            g = {"__builtins__": builtins, "print": _module_print}
        for n in stored_names:
            g[n] = StoredProcedureProxy(self.load_stored, n)
        g.update(module_proxies)
        g.update(registry.sandbox_functions)
        g.update(plugin_functions)
        if tracker is not None:
            g["_begin_blockly_statement_"] = tracker.begin_blockly_statement
            g["_end_blockly_statement_"] = tracker.end_blockly_statement
        self._globals = g

    def _warn(self, text):
        if self._on_warning is not None:
            self._on_warning(text)

    def _compile(self, name, src, filename):
        if self._restricted:
            return compile_restricted(src, filename, "exec", policy=POLICY)
        code = compile(src, filename, "exec")
        # The sandbox's checks, as a warning: the procedure runs here, but the sandbox would refuse it
        try:
            compile_restricted(src, filename, "exec", policy=POLICY)
        except SyntaxError as e:
            text = f'Procedure "{name}" will not run in the sandbox:\n' + restricted_errors_text(e)
            if self._strict:
                raise SandboxRestrictionError(text) from None
            self._warn(text)
        return code

    def load_stored(self, name):
        """Compile a procedure in its own globals and return its function"""
        fn = self._compiled.get(name)
        if fn is not None:
            return fn
        proc = self._source.procedure(name)
        if proc.kind == "pyri":
            src = proc.text
            filename = proc.filename
            if self._tracker is not None:
                self._tracker.set_blockly_names(name, None)
        elif proc.kind == "blockly":
            src, names = self._blockly_compiler.compile(
                name,
                proc.text,
                self._blockly_blocks(),
                statement_markers=self._tracker is not None,
                variable_names=True,
            )
            filename = proc.filename
            if self._tracker is not None:
                # The Blockly names of the variables, for the debugger
                self._tracker.set_blockly_names(name, names)
            if proc.generated_filename is not None:
                # Compile what is written, so lines match the file a debugger shows
                src = GENERATED_HEADER + src
                filename = write_generated_python(proc.generated_filename, src)
        else:
            raise AssertionError("Invalid procedure type (must be pyri or blockly)")
        byte_code = self._compile(name, src, filename)
        if self._tracker is not None:
            self._tracker.instrument(byte_code)
        g = dict(self._globals)
        exec(byte_code, g)
        fn = g.get(name)
        if not callable(fn) or isinstance(fn, StoredProcedureProxy):
            raise NameError(f'Procedure "{name}" must define a function named "{name}"')
        self._compiled[name] = fn
        return fn

    def resolve(self, procedure_name, params):
        """The function and arguments of the procedure a run starts with. KeyError if there is none."""
        if "." in procedure_name:
            info = self._registry.get_procedure(procedure_name)
            return info.func.__wrapped__, um.convert_procedure_args(info, params)
        if procedure_name not in self._source.procedure_names():
            raise KeyError(f'There is no procedure "{procedure_name}"')
        return self.load_stored(procedure_name), list(params or [])

    def resolve_mcp_tool(self, tool_name):
        """The kind and function of an MCP subtool: a plugin's that runs in the sandbox, or a user module's"""
        import RobotRaconteur as RR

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


def restricted_errors_text(e: SyntaxError) -> str:
    """The messages of compile_restricted's SyntaxError, one per line (it raises them as a tuple)"""
    errors = e.args[0] if e.args and isinstance(e.args[0], (tuple, list)) else [str(e)]
    return "\n".join(dict.fromkeys(str(m) for m in errors))


GENERATED_HEADER = "# Generated by pyri-run from a Blockly procedure: edit the .blockly.json, not this file\n"


def write_generated_python(path, src) -> str:
    """Write the Python of a Blockly procedure, for debuggers, in a folder with a .gitignore. Returns the path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ignore = path.parent / ".gitignore"
    if not ignore.exists():
        ignore.write_text("# Written by pyri-run\n*\n", encoding="utf-8")
    if not path.exists() or path.read_text(encoding="utf-8") != src:
        path.write_text(src, encoding="utf-8")
    return str(path)
