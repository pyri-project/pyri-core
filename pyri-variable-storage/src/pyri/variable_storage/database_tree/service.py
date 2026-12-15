"""The variable storage service's database tree functions: getf_database_value_formats, export_database_tree (the
tree as a zip, sent in parts) and import_database_tree (a zip received in parts, then planned and applied)."""

import tempfile
import threading
import time
from pathlib import Path
from typing import Dict, List, Tuple

import RobotRaconteur as RR

from pyri.plugins import database_value_format as dvf
from pyri.util import database_tree as dt
from pyri.util.variable_files import MAX_PART_SIZE, PartAssembler, plain_option

from ..exchange import ExportPartsGenerator
from .codec import ValueCodec
from .export import ExportOptions, export_database_file
from .importer import ImportResult, import_tree
from .snapshot import snapshot_session

TREE_FILE_FORMAT = "pyri-database-tree"
TREE_FILENAME = "pyri_database.zip"
TREE_MIME_TYPE = "application/zip"


def _plain_options(options) -> dict:
    return {k: plain_option(v) for k, v in dict(options or {}).items()}


class DatabaseTreeService:
    def __init__(self, db, factories=None):
        self._db = db
        self._node = db._node
        # [(factory, package, version)] for tests; None: the installed plugins
        self._factories = factories
        self._formats = None
        self.max_tree_size = dt.DEFAULT_MAX_TREE_SIZE

    def formats(self) -> Dict[str, dvf.DatabaseValueFormat]:
        if self._formats is None:
            self._formats = dvf.get_all_database_value_formats(self._factories)
        return self._formats

    def codec(self, options=None) -> ValueCodec:
        ex = self._db._exchange
        o = dict(options or {})
        return ValueCodec(
            self._node,
            ex.registry(),
            self.formats(),
            options={"b64_threshold": int(o.get("b64_threshold", dt.DEFAULT_B64_THRESHOLD))},
            check_datatype=ex.check_datatype,
        )

    # --- Formats

    def getf_database_value_formats(self):
        res = []
        for fid in sorted(self.formats()):
            f = self.formats()[fid]
            s = self._node.NewStructure("tech.pyri.variable_storage.DatabaseValueFormatInfo")
            s.format = fid
            s.display_name = f.info.display_name
            s.extensions = list(f.info.extensions)
            s.binary = bool(f.info.binary)
            s.plugin = f.plugin
            s.package = f.package
            s.version = f.version
            s.extended = {}
            res.append(s)
        return res

    # --- Export

    def export_tree(self, options=None) -> Tuple[Dict[str, bytes], List[str]]:
        """The tree of the database now: a snapshot copy is taken under the storage lock, and exported from it"""
        options = _plain_options(options)
        try:
            eo = ExportOptions(options)
        except ValueError as e:
            raise RR.InvalidArgumentException(str(e))
        codec = self.codec({"b64_threshold": eo.b64_threshold})
        with tempfile.TemporaryDirectory(prefix="pyri-db-snapshot-") as d:
            path = Path(d) / "snapshot.db"
            with self._db._lock:
                try:
                    snapshot_session(self._db._session, path)
                except dt.DatabaseTreeError as e:
                    raise RR.InvalidOperationException(str(e))
            try:
                return export_database_file(path, codec, eo)
            except ValueError as e:
                raise RR.InvalidOperationException(f"Export failed: {e}")

    def export_database_tree(self, options):
        tree, warnings = self.export_tree(options)
        data = dt.zip_bytes(tree)
        if len(data) > self.max_tree_size:
            raise RR.InvalidOperationException(
                f"The database tree is {len(data)} bytes, more than the {self.max_tree_size} allowed"
            )
        return _TreePartsGenerator(
            self._node,
            data,
            {"filename": TREE_FILENAME, "format": TREE_FILE_FORMAT, "mime_type": TREE_MIME_TYPE},
            warnings,
        )

    # --- Import

    def import_tree(self, tree, select, overwrite, prune, dry_run, options) -> ImportResult:
        options = _plain_options(options)
        try:
            dt.check_lfs_pointers(tree)
            return import_tree(
                self._db,
                self.codec(),
                tree,
                list(select or []),
                bool(overwrite),
                bool(prune),
                bool(dry_run),
                bool(options.get("set_current_configuration", False)),
            )
        except dt.DatabaseTreeError as e:
            raise RR.InvalidArgumentException(str(e))

    def import_database_tree(self, select, overwrite, prune, dry_run, options):
        return _TreeImportGenerator(
            self, dict(select=select, overwrite=overwrite, prune=prune, dry_run=dry_run, options=options)
        )

    def result_struct(self, res: ImportResult, complete=True, received=0):
        r = self._node.NewStructure("tech.pyri.variable_storage.DatabaseTreeImportResult")
        r.complete = complete
        r.received = int(received)
        r.ok = bool(res.ok) if complete else True
        r.dry_run = bool(res.dry_run)
        r.applied = bool(res.applied)
        r.entries = [self.entry_struct(e) for e in res.entries]
        r.warnings = list(res.warnings)
        r.extended = {}
        return r

    def entry_struct(self, e, type_name="tech.pyri.variable_storage.DatabaseTreeEntry"):
        """An entry of an import result, as type_name (DatabaseTreeEntry, or a struct with its fields)"""
        s = self._node.NewStructure(type_name)
        s.path = e.path
        s.table = e.table
        s.device = e.device or ""
        s.name = e.name or ""
        s.action = e.action
        s.message = e.message or ""
        s.files = list(e.files)
        s.extended = {}
        return s


class _TreePartsGenerator(ExportPartsGenerator):
    """export_database_tree: the zip's parts. The first part's info has the export's warnings in extended
    ("warnings", a string{list})"""

    def __init__(self, node, data, meta, warnings):
        super().__init__(node, data, meta)
        self._warnings = list(warnings)

    def Next(self):
        part = super().Next()
        if part.info is not None:
            part.info.extended = {"warnings": RR.VarValue(self._warnings, "string{list}")}
        return part


class _TreeImportGenerator:
    """import_database_tree: Next(part) collects the zip, returning the progress; the last part's Next returns the
    result"""

    def __init__(self, service: DatabaseTreeService, args: dict):
        self._service = service
        self._args = args
        self._asm = PartAssembler(max_size=service.max_tree_size, max_part_size=MAX_PART_SIZE)
        self._done = False
        self._lock = threading.Lock()
        self.last_activity = time.monotonic()

    def Next(self, part):
        with self._lock:
            self.last_activity = time.monotonic()
            if self._done:
                raise RR.StopIterationException("")
            if self._asm is None:
                raise RR.InvalidOperationException("The import was discarded")
            if part is None:
                self._asm = None
                raise RR.InvalidArgumentException("A file part is missing")
            try:
                self._asm.add(part)
            except ValueError as e:
                self._asm = None
                raise RR.InvalidArgumentException(f"Import: {e}")
            a = self._args
            if not self._asm.complete:
                res = ImportResult()
                res.dry_run = bool(a["dry_run"])
                return self._service.result_struct(res, complete=False, received=self._asm.received)
            data = self._asm.bytes()
            self._done = True
            self._asm = None
            try:
                tree = dt.read_zip(data, max_size=self._service.max_tree_size)
            except dt.DatabaseTreeError as e:
                raise RR.InvalidArgumentException(str(e))
            res = self._service.import_tree(tree, a["select"], a["overwrite"], a["prune"], a["dry_run"], a["options"])
            return self._service.result_struct(res, received=len(data))

    def Close(self):
        with self._lock:
            self._done = True
            self._asm = None

    def Abort(self):
        self.Close()
