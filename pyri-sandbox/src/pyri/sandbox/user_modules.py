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
import traceback
from typing import Callable, Dict, List

from pyri.plugins.blockly import PyriBlocklyBlock, add_blockly_block, add_blockly_category
from pyri.sandbox_context import PyriSandboxContext, call_procedure
from pyri import user_module as um

USER_MODULE_DEVICE = "user_module"
USER_MODULE_TAG = "user_module:python"
PROCEDURE_DEVICE = "procedure"
PROCEDURE_TAGS = ("procedure:pyri", "procedure:blockly")

_module_name_re = re.compile(r"[a-z][a-z0-9_]*")

# One run loads user modules at a time: the finder and sys.modules are process-wide
_load_lock = threading.Lock()


def is_valid_module_name(name):
    return _module_name_re.fullmatch(name) is not None and not name.endswith("_")


def _module_print(*args, sep=" ", end="\n", file=None, flush=False):
    """print() in user modules: goes to the procedure output during a run (like print in procedures)"""
    print_func = PyriSandboxContext.print_func
    if file is not None or print_func is None:
        return builtins.print(*args, sep=sep, end=end, file=file, flush=flush)
    text = sep.join(str(a) for a in args)
    if end != "\n":
        text += end
    print_func(text)


class UserModuleFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Finds pyri_user_modules.<name> in a dict of module sources"""

    def __init__(self, sources: Dict[str, str]):
        self._sources = sources

    def find_spec(self, fullname, path, target=None):
        if fullname == um.USER_MODULES_PACKAGE:
            return importlib.util.spec_from_loader(fullname, self, is_package=True)
        prefix = um.USER_MODULES_PACKAGE + "."
        if fullname.startswith(prefix) and fullname[len(prefix) :] in self._sources:
            return importlib.util.spec_from_loader(fullname, self, origin=f"<user_module {fullname[len(prefix) :]}>")
        return None

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        if module.__name__ == um.USER_MODULES_PACKAGE:
            module.__path__ = []
            return
        name = module.__name__[len(um.USER_MODULES_PACKAGE) + 1 :]
        code = compile(self._sources[name], f"<user_module {name}>", "exec")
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


class UserModuleRegistry:
    """The user modules of one run. Use it as a context manager: modules are importable only inside it."""

    def __init__(self, sources: Dict[str, str]):
        self.sources = dict(sources)
        self.modules = {}
        self.diagnostics: List[str] = []
        self.sandbox_functions: Dict[str, Callable] = {}
        self.sandbox_function_infos: Dict[str, um.SandboxFunctionInfo] = {}
        self.procedures: Dict[str, Dict[str, um.ProcedureInfo]] = {}
        self.blockly_categories = {}
        self._finder = None
        self._locked = False

    @classmethod
    def from_variable_storage(cls, var_storage):
        names = query_names(var_storage, USER_MODULE_DEVICE, [USER_MODULE_TAG])
        sources = {}
        for n in names:
            sources[n] = var_storage.getf_variable_value(USER_MODULE_DEVICE, n).data
        return cls(sources)

    def __enter__(self):
        _load_lock.acquire()
        self._locked = True
        try:
            self._remove_modules()
            self._finder = UserModuleFinder(self.sources)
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

    def load_all(self, reserved_names=()):
        """Import every module and collect its decorated functions. Errors become diagnostics, not exceptions."""
        reserved = set(reserved_names)
        for name in sorted(self.sources):
            if not is_valid_module_name(name):
                self.diagnostics.append(f'User module "{name}": invalid name, use lowercase letters, digits and _')
                continue
            try:
                self.modules[name] = importlib.import_module(f"{um.USER_MODULES_PACKAGE}.{name}")
            except BaseException as e:
                if not isinstance(e, Exception):
                    raise
                self.diagnostics.append(f'User module "{name}" failed to load:\n{traceback.format_exc()}')

        for name, module in self.modules.items():
            if name in reserved:
                self.diagnostics.append(f'User module "{name}": the name is already used by a procedure or function')
                continue
            self.procedures[name] = {p.name: p for p in um.get_procedures(module)}
            for c_name, c_colour in um.get_blockly_categories(module):
                self.blockly_categories[c_name] = c_colour
            for f in um.get_sandbox_functions(module):
                if f.name in reserved or f.name in self.sandbox_functions or f.name in self.modules:
                    self.diagnostics.append(
                        f'User module "{name}": sandbox function "{f.name}" conflicts with another name, not loaded'
                    )
                    continue
                self.sandbox_functions[f.name] = f.func
                self.sandbox_function_infos[f.name] = f

    def module_proxies(self):
        return {
            name: UserModuleProxy(name, {p_name: p.func for p_name, p in procs.items()})
            for name, procs in self.procedures.items()
        }

    def get_procedure(self, qualified_name) -> um.ProcedureInfo:
        module_name, _, proc_name = qualified_name.partition(".")
        if module_name not in self.sources:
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
                self.diagnostics.append(f'Sandbox function "{f.name}": invalid Blockly block: {e}')
        return blocks

    def blockly_category_objects(self):
        categories = {}
        for name, colour in self.blockly_categories.items():
            add_blockly_category(categories, name, colour)
        return categories


def query_names(var_storage, device, tags) -> List[str]:
    res = var_storage.query_variables(json.dumps({"device": device, "tags": {"$in": list(tags)}}))
    return [r.name for r in res]
