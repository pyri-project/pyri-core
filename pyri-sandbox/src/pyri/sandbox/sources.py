"""Where the procedures and user modules of a run come from.

The sandbox service reads them from the variable storage (VariableStorageSource). pyri-run reads them from folders in
the layout of ``pyri-cli procedure export`` (FolderSource), optionally falling back to the variable storage
(ChainedSource):

    procedures/<name>.py            a PyRI procedure
    procedures/<name>.blockly.json  a Blockly procedure
    user_modules/<name>.py          a user module

Sources are read when asked, so a run sees the current files or variables.
"""

from pathlib import Path
from typing import Dict, List, NamedTuple, Optional

from .user_modules import PROCEDURE_DEVICE, PROCEDURE_TAGS, USER_MODULE_DEVICE, USER_MODULE_TAG, query_names
from pyri.util.procedures import check_procedure_name

PROCEDURES_DIR = "procedures"
USER_MODULES_DIR = "user_modules"
BLOCKLY_SUFFIX = ".blockly.json"
# Where pyri-run writes the Python of Blockly procedures, in a folder root, so a debugger can step through it
BLOCKLY_CACHE_DIR = ".pyri_cache"


class ProcedureText(NamedTuple):
    """A procedure's source. kind: "pyri" or "blockly". filename: the file name compiled code gets (a real path for
    a file, "<procedure name>" for a variable). generated_filename: where to write the Python of a Blockly procedure,
    or None to compile it from memory."""

    kind: str
    text: str
    filename: str
    generated_filename: Optional[str] = None


class ModuleText(NamedTuple):
    """A user module's source, and the file name its code gets"""

    text: str
    filename: str


class ProcedureSource:
    """Procedures and user modules by name. warnings: problems found reading the source (such as shadowed names)"""

    def __init__(self):
        self.warnings: List[str] = []

    def procedure_names(self) -> List[str]:
        raise NotImplementedError

    def procedure(self, name) -> ProcedureText:
        """The procedure's source. KeyError if there is no procedure with this name."""
        raise NotImplementedError

    def user_modules(self) -> Dict[str, ModuleText]:
        raise NotImplementedError


class VariableStorageSource(ProcedureSource):
    """The stored procedures and user modules (devices "procedure" and "user_module" of the variable storage)"""

    def __init__(self, var_storage):
        super().__init__()
        self._var_storage = var_storage

    def procedure_names(self):
        return query_names(self._var_storage, PROCEDURE_DEVICE, PROCEDURE_TAGS)

    def procedure(self, name):
        tags = self._var_storage.getf_variable_tags(PROCEDURE_DEVICE, name)
        if "procedure:pyri" in tags:
            kind = "pyri"
        elif "procedure:blockly" in tags:
            kind = "blockly"
        else:
            raise AssertionError("Invalid procedure type (must be pyri or blockly)")
        src = self._var_storage.getf_variable_value(PROCEDURE_DEVICE, name)
        assert isinstance(src.data, str), "Procedure variable must be string"
        return ProcedureText(kind, src.data, f"<procedure {name}>")

    def user_modules(self):
        ret = {}
        for n in query_names(self._var_storage, USER_MODULE_DEVICE, [USER_MODULE_TAG]):
            ret[n] = ModuleText(self._var_storage.getf_variable_value(USER_MODULE_DEVICE, n).data, f"<user_module {n}>")
        return ret


class FolderSource(ProcedureSource):
    """The procedures and user modules of a folder in the export layout. Files whose names aren't valid procedure or
    module names are skipped with a warning."""

    def __init__(self, root):
        super().__init__()
        self.root = Path(root).resolve()
        self._warned = set()

    def _warn(self, text):
        if text not in self._warned:
            self._warned.add(text)
            self.warnings.append(text)

    def _procedure_files(self) -> Dict[str, Path]:
        """{name: file}; a PyRI procedure wins over a Blockly one with the same name"""
        folder = self.root / PROCEDURES_DIR
        files = {}
        if not folder.is_dir():
            return files
        for p in sorted(folder.iterdir()):
            if not p.is_file():
                continue
            if p.name.endswith(BLOCKLY_SUFFIX):
                name = p.name[: -len(BLOCKLY_SUFFIX)]
            elif p.suffix == ".py":
                name = p.stem
            else:
                continue
            try:
                check_procedure_name(name)
            except ValueError:
                self._warn(f"{p}: not a valid procedure name, skipped")
                continue
            if name in files:
                py, blockly = (files[name], p) if files[name].suffix == ".py" else (p, files[name])
                self._warn(f'Procedure "{name}" is in both {py.name} and {blockly.name}: using {py.name}')
                files[name] = py
                continue
            files[name] = p
        return files

    def procedure_names(self):
        return list(self._procedure_files())

    def procedure(self, name):
        p = self._procedure_files().get(name)
        if p is None:
            raise KeyError(f'There is no procedure "{name}" in {self.root}')
        text = p.read_text(encoding="utf-8")
        if p.suffix == ".py":
            return ProcedureText("pyri", text, str(p))
        return ProcedureText("blockly", text, str(p), str(self.root / BLOCKLY_CACHE_DIR / f"{name}.py"))

    def user_modules(self):
        from pyri.user_module import is_valid_module_name

        folder = self.root / USER_MODULES_DIR
        ret = {}
        if not folder.is_dir():
            return ret
        for p in sorted(folder.glob("*.py")):
            if not is_valid_module_name(p.stem):
                self._warn(f"{p}: not a valid user module name (lowercase letters, digits and _), skipped")
                continue
            ret[p.stem] = ModuleText(p.read_text(encoding="utf-8"), str(p))
        return ret


class ChainedSource(ProcedureSource):
    """Several sources, the first one with a name wins. A name in more than one source is a warning."""

    def __init__(self, sources):
        super().__init__()
        self.sources = list(sources)
        self._warned = set()

    def _warn(self, text):
        if text not in self._warned:
            self._warned.add(text)
            self.warnings.append(text)

    def _collect_warnings(self):
        for s in self.sources:
            for w in s.warnings:
                self._warn(w)

    def _where(self, s):
        return str(s.root) if isinstance(s, FolderSource) else "the variable storage"

    def procedure_names(self):
        owners = {}
        for s in self.sources:
            for n in s.procedure_names():
                if n in owners:
                    self._warn(f'Procedure "{n}" in {self._where(s)} is hidden by the one in {self._where(owners[n])}')
                    continue
                owners[n] = s
        self._collect_warnings()
        return list(owners)

    def procedure(self, name):
        for s in self.sources:
            if name in s.procedure_names():
                ret = s.procedure(name)
                self._collect_warnings()
                return ret
        raise KeyError(f'There is no procedure "{name}"')

    def user_modules(self):
        ret = {}
        owners = {}
        for s in self.sources:
            for n, m in s.user_modules().items():
                if n in ret:
                    self._warn(
                        f'User module "{n}" in {self._where(s)} is hidden by the one in {self._where(owners[n])}'
                    )
                    continue
                ret[n] = m
                owners[n] = s
        self._collect_warnings()
        return ret
