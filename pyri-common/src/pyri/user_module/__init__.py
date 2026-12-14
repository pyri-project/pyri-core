"""Decorators and helpers for writing PyRI user modules.

A user module is a single Python file, stored in variable storage (device "user_module", tag "user_module:python").
It is normal, unrestricted Python. Decorated functions become visible to procedures:

* ``@sandbox_function`` functions are called by procedures like plugin sandbox functions, and may have a Blockly block.
* ``@procedure`` functions are procedures: they run with execute_procedure as ``module.name`` and procedures call them
  as ``module.name(...)``.
* ``@mcp_tool`` functions are subtools of the PyRI MCP server, named ``module.name``: Claude lists them with
  list_plugin_tools and runs them with plugin_read or plugin_action, in the sandbox.

User modules import each other with ``from pyri_user_modules import other`` or ``import_user_module("other")``.
"""

import functools
import importlib
import inspect
import re
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

from pyri.sandbox_context import call_procedure, physical_action
from pyri.util import mcp_schema

USER_MODULES_PACKAGE = "pyri_user_modules"

_SANDBOX_FUNCTION_ATTR = "_pyri_user_module_sandbox_function"
_PROCEDURE_ATTR = "_pyri_user_module_procedure"
_CATEGORIES_ATTR = "_pyri_user_module_blockly_categories"
_QUALIFIED_NAME_ATTR = "_pyri_user_module_qualified_name"
_MCP_TOOL_ATTR = "_pyri_user_module_mcp_tool"

# The kinds of a user module's MCP subtools. "stop" subtools must run while something else runs, which a sandbox run
# can't.
MCP_TOOL_KINDS = ("read", "run", "write")
_MCP_TOOL_NAME_RE = re.compile(r"[a-z][a-z0-9_]*")

PROCEDURE_PARAMETER_TYPES = (str, int, float, bool)

_MODULE_NAME_RE = re.compile(r"[a-z][a-z0-9_]*")


def is_valid_module_name(name: str) -> bool:
    """User module names: lowercase letters, digits and _, starting with a letter, not ending with _"""
    return isinstance(name, str) and _MODULE_NAME_RE.fullmatch(name) is not None and not name.endswith("_")


class SandboxFunctionInfo:
    def __init__(self, func, name, blockly, category, fields):
        self.func = func
        self.name = name
        self.blockly = blockly
        self.category = category
        self.fields = tuple(fields)


class McpToolInfo:
    def __init__(self, func, name, kind):
        self.func = func
        self.name = name
        self.kind = kind


class ProcedureInfo:
    def __init__(self, func, name, parameters, defaults=None):
        self.func = func
        self.name = name
        # (name, type) for each parameter
        self.parameters = parameters
        # The default values of the parameters that have one: they can be left out
        self.defaults = dict(defaults or {})

    @property
    def required_count(self):
        return sum(1 for n, _ in self.parameters if n not in self.defaults)


def sandbox_function(
    func: Optional[Callable] = None,
    *,
    name: Optional[str] = None,
    blockly: Optional[Dict[str, Any]] = None,
    category: Optional[str] = None,
    fields: Tuple[str, ...] = (),
    physical: bool = False,
):
    """Mark a function that procedures can call, like a plugin sandbox function.

    * name: the name procedures use; defaults to the function's name
    * blockly: optional Blockly block JSON. The block calls this function; see add_blockly_block
    * category: the Blockly category of the block
    * fields: the block inputs or fields that give the function's arguments, in order
    * physical: the function moves hardware (see pyri.sandbox_context.physical_action): runs that don't allow physical
      actions, such as MCP read subtools, refuse it
    """

    def decorate(f):
        if blockly is not None and category is None:
            raise ValueError(f"Sandbox function {f.__name__}: a Blockly block needs a category")
        if physical:
            f = physical_action(f)
        setattr(f, _SANDBOX_FUNCTION_ATTR, SandboxFunctionInfo(f, name or f.__name__, blockly, category, fields))
        return f

    if func is not None:
        return decorate(func)
    return decorate


def procedure(func: Callable):
    """Mark a procedure. It runs with execute_procedure as "module.name", and procedures call it as module.name(...).

    Parameters must be annotated str, int, float or bool: execute_procedure passes strings, which are converted by
    the annotation. Give parameters default values so the procedure can run without arguments, as it does from the
    procedure list or as a program step: def go_home(speed: float = 50). A procedure doesn't return data; its result
    is a string result code set with proc_result_set.
    """

    sig = inspect.signature(func)
    parameters = []
    defaults = {}
    for p in sig.parameters.values():
        if p.kind not in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD):
            raise TypeError(f"Procedure {func.__name__}: only plain parameters are allowed, not {p.name}")
        if p.annotation not in PROCEDURE_PARAMETER_TYPES:
            raise TypeError(f"Procedure {func.__name__}: parameter {p.name} must be annotated str, int, float or bool")
        parameters.append((p.name, p.annotation))
        if p.default is not p.empty:
            if not _default_matches(p.default, p.annotation):
                raise TypeError(
                    f"Procedure {func.__name__}: the default of parameter {p.name} must be of type "
                    f"{p.annotation.__name__}, not {p.default!r}"
                )
            defaults[p.name] = p.default

    module_name = func.__module__
    if module_name.startswith(USER_MODULES_PACKAGE + "."):
        module_name = module_name[len(USER_MODULES_PACKAGE) + 1 :]
    qualified_name = f"{module_name}.{func.__name__}"

    @functools.wraps(func)
    def wrapper(*args):
        return call_procedure(getattr(wrapper, _QUALIFIED_NAME_ATTR), func, args)

    # The loader sets the name the module is loaded as (a wheel module's name is its entry point's)
    setattr(wrapper, _QUALIFIED_NAME_ATTR, qualified_name)
    setattr(wrapper, _PROCEDURE_ATTR, ProcedureInfo(wrapper, func.__name__, parameters, defaults))
    return wrapper


def mcp_tool(func: Optional[Callable] = None, *, kind: str = "read", name: Optional[str] = None):
    """Mark a subtool of the PyRI MCP server. It is named "module.name" and runs in the sandbox, as a run of its own,
    like a procedure: Claude lists it with list_plugin_tools and runs it with plugin_read (kind "read") or
    plugin_action (kind "run" or "write"). Its docstring is the description Claude reads.

    * kind: "read" (changes nothing: physical actions are refused while it runs), "run" (moves hardware or runs
      something) or "write" (changes stored data)
    * name: the subtool's name in the module; defaults to the function's name (lowercase letters, digits and _)

    Parameters and the result are JSON types: str, int, float, bool, None, lists and dicts of them, Optional, Literal
    and Any (see pyri.util.mcp_schema). Arguments are checked against the hints before the function runs, and passed
    by name. The result is returned to Claude as JSON.

        @mcp_tool(kind="read")
        def part_count(bin: Literal["a", "b"] = "a") -> int:
            "How many parts are in a bin"
            ...
    """

    if kind not in MCP_TOOL_KINDS:
        raise ValueError(f"MCP subtool: kind must be one of {MCP_TOOL_KINDS}, not {kind!r}")

    def decorate(f):
        tool_name = name or f.__name__
        if _MCP_TOOL_NAME_RE.fullmatch(tool_name) is None:
            raise ValueError(f"MCP subtool {tool_name}: names are lowercase letters, digits and _")
        mcp_schema.check_function(f)
        setattr(f, _MCP_TOOL_ATTR, McpToolInfo(f, tool_name, kind))
        return f

    if func is not None:
        return decorate(func)
    return decorate


def _default_matches(value, ptype):
    if ptype is float:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if ptype is int:
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, ptype)


def blockly_category(name: str, colour: int):
    """Declare a Blockly category for this module's blocks. Call it at module level."""
    module_globals = sys._getframe(1).f_globals
    module_globals.setdefault(_CATEGORIES_ATTR, []).append((name, colour))


def import_user_module(name: str):
    """Import another user module by name"""
    return importlib.import_module(f"{USER_MODULES_PACKAGE}.{name}")


def get_sandbox_functions(module) -> List[SandboxFunctionInfo]:
    """The @sandbox_function functions defined in a module (not ones it imported)"""
    ret = []
    for v in vars(module).values():
        info = getattr(v, _SANDBOX_FUNCTION_ATTR, None)
        if isinstance(info, SandboxFunctionInfo) and getattr(v, "__module__", None) == module.__name__:
            if info.func is not v:
                # A decorator above @sandbox_function (such as @physical_action) wrapped it: call the wrapper
                info = SandboxFunctionInfo(v, info.name, info.blockly, info.category, info.fields)
            ret.append(info)
    return ret


def get_mcp_tools(module) -> List[McpToolInfo]:
    """The @mcp_tool functions defined in a module (not ones it imported)"""
    ret = []
    for v in vars(module).values():
        info = getattr(v, _MCP_TOOL_ATTR, None)
        if isinstance(info, McpToolInfo) and getattr(v, "__module__", None) == module.__name__:
            if info.func is not v:
                info = McpToolInfo(v, info.name, info.kind)
            ret.append(info)
    return ret


def get_procedures(module, module_name: Optional[str] = None) -> List[ProcedureInfo]:
    """The @procedure functions defined in a module (not ones it imported). module_name: the user module name the
    module is loaded as; its procedures are then called module_name.procedure"""
    ret = []
    for v in vars(module).values():
        info = getattr(v, _PROCEDURE_ATTR, None)
        if isinstance(info, ProcedureInfo) and getattr(v, "__module__", None) == module.__name__:
            if module_name is not None:
                setattr(v, _QUALIFIED_NAME_ATTR, f"{module_name}.{info.name}")
            ret.append(info)
    return ret


def get_blockly_categories(module) -> List[Tuple[str, int]]:
    return list(vars(module).get(_CATEGORIES_ATTR, []))


def convert_procedure_args(info: ProcedureInfo, args) -> list:
    """Convert the string arguments of execute_procedure to a procedure's annotated types"""
    if args is None:
        args = []
    n, required = len(info.parameters), info.required_count
    if not required <= len(args) <= n:
        expected = str(n) if required == n else f"{required} to {n}"
        raise TypeError(f"Procedure {info.name} takes {expected} arguments, got {len(args)}")
    ret = []
    for (pname, ptype), a in zip(info.parameters, args):
        if not isinstance(a, str) or ptype is str:
            ret.append(a)
        elif ptype is bool:
            v = a.strip().lower()
            if v not in ("true", "false", "1", "0"):
                raise ValueError(f"Procedure {info.name}: parameter {pname} must be true or false, got {a!r}")
            ret.append(v in ("true", "1"))
        else:
            ret.append(ptype(a))
    return ret
