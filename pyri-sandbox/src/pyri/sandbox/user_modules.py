"""Loading user modules and resolving the names that procedures can use.

User modules are stored in variable storage (device "user_module", tag "user_module:python"). They are unrestricted
Python, loaded fresh for every run through a meta path finder for the ``pyri_user_modules`` package.
"""

import builtins
import importlib
import json
import importlib.abc
import importlib.util
import re
import sys
import threading
from typing import Callable, Dict, List

from pyri.plugins.blockly import PyriBlocklyBlock, add_blockly_block, add_blockly_category
from pyri.sandbox_context import PyriSandboxContext, call_procedure
from pyri import user_module as um

from .diagnostics import Diagnostic, exception_diagnostic, function_line

USER_MODULE_DEVICE = "user_module"
USER_MODULE_TAG = "user_module:python"
PROCEDURE_DEVICE = "procedure"
PROCEDURE_TAGS = ("procedure:pyri", "procedure:blockly")


# One run loads user modules at a time: the finder and sys.modules are process-wide
_load_lock = threading.Lock()


is_valid_module_name = um.is_valid_module_name


def format_print(objects, sep=" ", end="\n"):
    """The text of print(*objects, sep=sep, end=end) for the procedure output: one output entry per call, so the
    usual end of line is left out"""
    if sep is None:
        sep = " "
    if end is None:
        end = "\n"
    if not isinstance(sep, str) or not isinstance(end, str):
        raise TypeError("print() sep and end must be strings")
    text = sep.join(str(o) for o in objects)
    if end != "\n":
        text += end
    return text


def _module_print(*objects, sep=" ", end="\n", file=None, flush=False):
    """print() in user modules: goes to the procedure output during a run (like print in procedures)"""
    print_func = PyriSandboxContext.print_func
    if file is not None or print_func is None:
        return builtins.print(*objects, sep=sep, end=end, file=file, flush=flush)
    print_func(format_print(objects, sep, end))


class UserModuleFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Finds pyri_user_modules.<name> in a dict of module sources. filenames: the file of each module that has one
    (pyri-run's folders): its code gets the real path, so debuggers and tracebacks find the file."""

    def __init__(self, sources: Dict[str, str], code_hook: Callable = None, filenames: Dict[str, str] = None):
        self._sources = sources
        self._filenames = dict(filenames or {})
        # Called with each module's compiled code before it runs (the sandbox instruments it for its execution trap)
        self._code_hook = code_hook

    def find_spec(self, fullname, path, target=None):
        if fullname == um.USER_MODULES_PACKAGE:
            return importlib.util.spec_from_loader(fullname, self, is_package=True)
        prefix = um.USER_MODULES_PACKAGE + "."
        if fullname.startswith(prefix) and fullname[len(prefix) :] in self._sources:
            name = fullname[len(prefix) :]
            filename = self._filenames.get(name)
            spec = importlib.util.spec_from_loader(fullname, self, origin=filename or f"<user_module {name}>")
            if filename is not None:
                # Sets the module's __file__
                spec.has_location = True
            return spec
        return None

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        if module.__name__ == um.USER_MODULES_PACKAGE:
            module.__path__ = []
            return
        name = module.__name__[len(um.USER_MODULES_PACKAGE) + 1 :]
        code = compile(self._sources[name], self._filenames.get(name, f"<user_module {name}>"), "exec")
        if self._code_hook is not None:
            self._code_hook(code)
        module.__dict__["print"] = _module_print
        exec(code, module.__dict__)


class UserModuleProxy:
    """What restricted procedures see for a user module: only its procedures, as attributes"""

    def __init__(self, name, procedures: Dict[str, Callable]):
        self.__name = name
        self.__procedures = procedures

    def _pyri_getattr_(self, name, default=None):
        try:
            return self.__procedures[name]
        except KeyError:
            raise AttributeError(f'User module "{self.__name}" has no procedure "{name}"') from None

    def __getattr__(self, name):
        # Unrestricted procedures (pyri-run): the same view as _pyri_getattr_. Only called for names the proxy
        # doesn't have, so its own attributes are unaffected.
        if name.startswith("__"):
            raise AttributeError(name)
        return self._pyri_getattr_(name)

    def __repr__(self):
        return f"<user module {self.__name}>"


class StoredProcedureProxy:
    """A stored procedure that other procedures call by name. The source is compiled the first time it is called."""

    def __init__(self, loader: Callable[[str], Callable], name: str):
        self.__loader = loader
        self.__name = name

    def __call__(self, *args):
        fn = self.__loader(self.__name)
        return call_procedure(self.__name, fn, args)

    def __repr__(self):
        return f"<procedure {self.__name}>"


USER_MODULES_ENTRY_POINT_GROUP = "pyri.user_modules"


def get_wheel_user_modules() -> Dict[str, str]:
    """The user modules that installed packages declare: entry point group pyri.user_modules, the entry point's name
    is the module name and its value the module to import, such as my_package.cell_utils"""
    from importlib.metadata import entry_points

    ret = {}
    for ep in entry_points(group=USER_MODULES_ENTRY_POINT_GROUP):
        ret.setdefault(ep.name, ep.value)
    return ret


class UserModuleRegistry:
    """The user modules of one run. Use it as a context manager: modules are importable only inside it.

    sources: the stored modules' source, by name. wheel_modules: the modules of installed packages, {name: module
    path}; by default, found with the pyri.user_modules entry points. Wheel modules are ordinary imports, cached by
    Python like plugins; they are also importable as pyri_user_modules.<name>. code_hook: called with the compiled
    code of each stored module before it runs."""

    def __init__(
        self,
        sources: Dict[str, str],
        wheel_modules: Dict[str, str] = None,
        code_hook: Callable = None,
        filenames: Dict[str, str] = None,
    ):
        self.sources = dict(sources)
        # The file of each stored module that has one (pyri-run's folders)
        self.filenames = dict(filenames or {})
        self._code_hook = code_hook
        self.wheel_modules = dict(get_wheel_user_modules() if wheel_modules is None else wheel_modules)
        self.modules = {}
        self.diagnostics: List[Diagnostic] = []
        self.sandbox_functions: Dict[str, Callable] = {}
        self.sandbox_function_infos: Dict[str, um.SandboxFunctionInfo] = {}
        self.sandbox_function_modules: Dict[str, str] = {}
        self.procedures: Dict[str, Dict[str, um.ProcedureInfo]] = {}
        # MCP subtools (@mcp_tool), by full name "module.name"
        self.mcp_tools: Dict[str, um.McpToolInfo] = {}
        self.blockly_categories = {}
        self._finder = None
        self._locked = False

    @classmethod
    def from_variable_storage(cls, var_storage, code_hook: Callable = None):
        from .sources import VariableStorageSource

        return cls.from_source(VariableStorageSource(var_storage), code_hook=code_hook)

    @classmethod
    def from_source(cls, source, code_hook: Callable = None, wheel_modules: Dict[str, str] = None):
        """The user modules of a sources.ProcedureSource"""
        modules = source.user_modules()
        filenames = {n: m.filename for n, m in modules.items() if not m.filename.startswith("<")}
        return cls(
            {n: m.text for n, m in modules.items()},
            wheel_modules=wheel_modules,
            code_hook=code_hook,
            filenames=filenames,
        )

    def enter(self, blocking=True, timeout=-1):
        """Enter the registry; with blocking=False (or after timeout seconds), return False instead of waiting for
        another run's modules"""
        if not _load_lock.acquire(blocking, timeout if blocking else -1):
            return False
        self._locked = True
        try:
            self._remove_modules()
            self._finder = UserModuleFinder(self.sources, self._code_hook, self.filenames)
            sys.meta_path.insert(0, self._finder)
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return True

    def __enter__(self):
        _load_lock.acquire()
        self._locked = True
        try:
            self._remove_modules()
            self._finder = UserModuleFinder(self.sources, self._code_hook, self.filenames)
            sys.meta_path.insert(0, self._finder)
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *args):
        try:
            if self._finder is not None and self._finder in sys.meta_path:
                sys.meta_path.remove(self._finder)
            self._finder = None
            self._remove_modules()
        finally:
            if self._locked:
                self._locked = False
                _load_lock.release()

    def _remove_modules(self):
        prefix = um.USER_MODULES_PACKAGE + "."
        for k in list(sys.modules.keys()):
            if k == um.USER_MODULES_PACKAGE or k.startswith(prefix):
                del sys.modules[k]

    def load_all(self, reserved_names=(), mcp_tool_prefixes=()):
        """Import every module and collect its decorated functions. Errors become diagnostics, not exceptions.
        reserved_names: names modules and sandbox functions can't have. mcp_tool_prefixes: the plugins' MCP subtool
        prefixes, which a module with MCP subtools can't be named."""
        reserved = set(reserved_names)
        mcp_prefixes = set(mcp_tool_prefixes)
        package = None
        for name in sorted(self.wheel_modules):
            if not is_valid_module_name(name):
                self.diagnostics.append(Diagnostic(f'User module "{name}" (package): invalid name'))
                continue
            try:
                module = importlib.import_module(self.wheel_modules[name])
            except Exception as e:
                self.diagnostics.append(
                    exception_diagnostic(e, f'User module "{name}" ({self.wheel_modules[name]}) failed to load')
                )
                continue
            # print() goes to the procedure output, as in stored modules (after the import: the module is cached)
            module.__dict__.setdefault("print", _module_print)
            if package is None:
                package = importlib.import_module(um.USER_MODULES_PACKAGE)
            sys.modules[f"{um.USER_MODULES_PACKAGE}.{name}"] = module
            setattr(package, name, module)
            self.modules[name] = module
        for name in sorted(self.sources):
            if name in self.wheel_modules:
                self.diagnostics.append(
                    Diagnostic(
                        f'User module "{name}": an installed package has a user module with this name, not loaded',
                        source_type="user_module",
                        source_name=name,
                    )
                )
                continue
            if not is_valid_module_name(name):
                self.diagnostics.append(
                    Diagnostic(
                        f'User module "{name}": invalid name, use lowercase letters, digits and _',
                        source_type="user_module",
                        source_name=name,
                    )
                )
                continue
            try:
                self.modules[name] = importlib.import_module(f"{um.USER_MODULES_PACKAGE}.{name}")
            except BaseException as e:
                if not isinstance(e, Exception):
                    raise
                self.diagnostics.append(
                    exception_diagnostic(e, f'User module "{name}" failed to load', "user_module", name)
                )

        for name, module in self.modules.items():
            if name in reserved:
                self.diagnostics.append(
                    self._module_diagnostic(
                        name, f'User module "{name}": the name is already used by a procedure or function'
                    )
                )
                continue
            self.procedures[name] = {p.name: p for p in um.get_procedures(module, name)}
            for c_name, c_colour in um.get_blockly_categories(module):
                self.blockly_categories[c_name] = c_colour
            for f in um.get_sandbox_functions(module):
                if f.name in reserved or f.name in self.sandbox_functions or f.name in self.modules:
                    self.diagnostics.append(
                        self._module_diagnostic(
                            name,
                            f'User module "{name}": sandbox function "{f.name}" conflicts with another name, not loaded',
                            function_line(f.func),
                        )
                    )
                    continue
                self.sandbox_functions[f.name] = f.func
                self.sandbox_function_infos[f.name] = f
                self.sandbox_function_modules[f.name] = name
            tools = um.get_mcp_tools(module)
            if tools and name in mcp_prefixes:
                self.diagnostics.append(
                    self._module_diagnostic(
                        name,
                        f'User module "{name}": a plugin\'s MCP subtools start with "{name}.", so this module\'s '
                        "MCP subtools are not loaded",
                    )
                )
                continue
            for t in tools:
                full = f"{name}.{t.name}"
                if full in self.mcp_tools:
                    self.diagnostics.append(
                        self._module_diagnostic(
                            name, f'User module "{name}": two MCP subtools are named "{t.name}"', function_line(t.func)
                        )
                    )
                    continue
                self.mcp_tools[full] = t

    def _module_diagnostic(self, name, message, line=0) -> Diagnostic:
        """A diagnostic about user module name: on its source (at line) if it is a stored module"""
        if name in self.sources and name not in self.wheel_modules:
            return Diagnostic(message, source_type="user_module", source_name=name, line=line)
        return Diagnostic(message)

    def module_proxies(self):
        return {
            name: UserModuleProxy(name, {p_name: p.func for p_name, p in procs.items()})
            for name, procs in self.procedures.items()
        }

    def get_procedure(self, qualified_name) -> um.ProcedureInfo:
        module_name, _, proc_name = qualified_name.partition(".")
        if module_name not in self.sources and module_name not in self.wheel_modules:
            raise KeyError(f'User module "{module_name}" not found')
        if module_name not in self.procedures:
            raise KeyError(f'User module "{module_name}" did not load')
        try:
            return self.procedures[module_name][proc_name]
        except KeyError:
            raise KeyError(f'User module "{module_name}" has no procedure "{proc_name}"') from None

    def blockly_blocks(self) -> Dict[str, PyriBlocklyBlock]:
        blocks = {}
        for f in self.sandbox_function_infos.values():
            if f.blockly is None:
                continue
            try:
                add_blockly_block(
                    blocks, category=f.category, blockly_json=f.blockly, sandbox_function=(f.func, *f.fields)
                )
            except Exception as e:
                self.diagnostics.append(
                    self._module_diagnostic(
                        self.sandbox_function_modules.get(f.name),
                        f'Sandbox function "{f.name}": invalid Blockly block: {e}',
                        function_line(f.func),
                    )
                )
        return blocks

    def blockly_category_objects(self):
        categories = {}
        for name, colour in self.blockly_categories.items():
            add_blockly_category(categories, name, colour)
        return categories


def query_names(var_storage, device, tags) -> List[str]:
    res = var_storage.query_variables(json.dumps({"device": device, "tags": {"$in": list(tags)}}))
    return [r.name for r in res]


PROCEDURES_CATEGORY = "Procedures"
PROCEDURES_COLOUR = 290


def stored_procedure_info(name, kind, src) -> dict:
    """The listing entry of a stored procedure: its parameters come from its def (PyRI) or its procedure block
    (Blockly). A source that can't be parsed gives no parameters and an error."""
    info = {"name": name, "kind": kind, "module": None, "parameters": [], "doc": ""}
    try:
        if kind == "pyri":
            import ast

            for node in ast.parse(src).body:
                if isinstance(node, ast.FunctionDef) and node.name == name:
                    info["parameters"] = [{"name": a.arg, "type": "any"} for a in node.args.args]
                    info["doc"] = ast.get_docstring(node) or ""
                    break
        else:
            workspace = json.loads(src)
            for b in workspace.get("blocks", {}).get("blocks", []):
                if b.get("type") in ("procedures_defnoreturn", "procedures_defreturn"):
                    if b.get("fields", {}).get("NAME") == name:
                        params = (b.get("extraState") or {}).get("params", [])
                        info["parameters"] = [{"name": p["name"], "type": "any"} for p in params]
                        break
    except Exception as e:
        info["error"] = f"Could not read the procedure: {e}"
        if isinstance(e, SyntaxError):
            # For the diagnostic (_SandboxLists removes them from the listing)
            info["error_line"] = e.lineno or 0
            info["error_column"] = e.offset or 0
    return info


def module_procedure_info(module_name, p: um.ProcedureInfo) -> dict:
    import inspect

    return {
        "name": f"{module_name}.{p.name}",
        "kind": "module",
        "module": module_name,
        "parameters": [
            {"name": n, "type": t.__name__, **({"default": p.defaults[n]} if n in p.defaults else {})}
            for n, t in p.parameters
        ],
        "doc": inspect.getdoc(p.func) or "",
    }


def procedure_call_block_type(procedure_name):
    return "procedure_call_" + procedure_name.replace(".", "__")


def procedure_call_block(info) -> PyriBlocklyBlock:
    """A generated statement block that calls a procedure. Its inputs are the procedure's parameters."""
    from pyri.plugins.blockly import PyriBlocklyBlockArgument

    args0 = []
    message = f"call {info['name']}"
    for i, p in enumerate(info["parameters"]):
        message += f" {p['name']} %{i + 1}"
        args0.append({"type": "input_value", "name": p["name"].upper()})
    tooltip = info["doc"].strip().splitlines()[0] if info["doc"].strip() else f"Call procedure {info['name']}"
    block_type = procedure_call_block_type(info["name"])
    blockly_json = {
        "type": block_type,
        "message0": message,
        "args0": args0,
        "previousStatement": None,
        "nextStatement": None,
        "inputsInline": len(args0) <= 3,
        "colour": PROCEDURES_COLOUR,
        "tooltip": tooltip,
        "helpUrl": "",
    }
    category = PROCEDURES_CATEGORY if info["module"] is None else f"{PROCEDURES_CATEGORY}/{info['module']}"
    return PyriBlocklyBlock(
        name=block_type,
        category=category,
        docstring=info["doc"],
        blockly_json=blockly_json,
        python_generator=None,
        sandbox_function_name=info["name"],
        sandbox_function_arguments=[
            PyriBlocklyBlockArgument(a["name"], p["name"], "code") for a, p in zip(args0, info["parameters"])
        ],
    )


def _default_shadow(value):
    """A shadow block holding a parameter's default value, for the toolbox"""
    if isinstance(value, bool):
        return {"type": "logic_boolean", "fields": {"BOOL": "TRUE" if value else "FALSE"}}
    if isinstance(value, (int, float)):
        return {"type": "math_number", "fields": {"NUM": value}}
    return {"type": "text", "fields": {"TEXT": str(value)}}


def procedure_toolbox_entry(info) -> dict:
    """The toolbox entry of a procedure's call block. Parameters with a default value get it as a shadow block, so
    the block works as it comes from the toolbox."""
    entry = {"kind": "block", "type": procedure_call_block_type(info["name"])}
    inputs = {
        p["name"].upper(): {"shadow": _default_shadow(p["default"])} for p in info["parameters"] if "default" in p
    }
    if inputs:
        entry["inputs"] = inputs
    return entry


def procedures_toolbox_category(call_blocks, procedures=None) -> dict:
    """The "Procedures" toolbox category: stored procedures, then one sub-category per user module. procedures: the
    procedure infos, for the default values of their parameters"""
    entries = {}
    for info in procedures or []:
        e = procedure_toolbox_entry(info)
        entries[e["type"]] = e
    contents = []
    modules = {}
    for b in call_blocks.values():
        entry = entries.get(b.name, {"kind": "block", "type": b.name})
        if b.category == PROCEDURES_CATEGORY:
            contents.append(entry)
        else:
            modules.setdefault(b.category.split("/", 1)[1], []).append(entry)
    for m in sorted(modules):
        contents.append({"kind": "category", "name": m, "colour": str(PROCEDURES_COLOUR), "contents": modules[m]})
    return {"kind": "category", "name": PROCEDURES_CATEGORY, "colour": str(PROCEDURES_COLOUR), "contents": contents}
