"""Importing and exporting variables as files: export_variables and import_variables of the variable storage service.

The file formats are pyri.plugins.variable_format plugins (the built-in ones are in .formats). Files are sent in parts
through generators (VariableFilePart), so no message is large; the plugins work on the whole file as bytes.

Export reads the variables under the storage lock, then converts them outside it, and sends the file in parts.
Import collects the parts; when the last arrives it reads the file, checks each variable against the database, and,
unless it is a dry run or a variable has an error, stores them all in one transaction (add_variables).
"""

import threading
import time
from typing import Dict, List, Optional, Tuple

import numpy as np
import RobotRaconteur as RR

from pyri.plugins import variable_format as format_plugins
from pyri.plugins.variable_format import (
    ExportVariable,
    ImportedVariable,
    VariableFormatContext,
    VariableFormatError,
)
from pyri.util import simple_values
from pyri.util.variable_files import (
    CHUNK_SIZE,
    FILE_HAS_METADATA,
    MAX_PART_SIZE,
    PERSISTENCE_NAMES,
    PROTECTION_NAMES,
    VARIABLE_NAME_RE,
    PartAssembler,
    default_export_filename,
    file_extension,
    format_for_filename,
    make_part,
    name_from_filename,
    new_file_info,
    plain_option,
)
from pyri.util.variable_storage import new_variable_definition

DEFAULT_FORMAT = "rr-json"
# The largest file export_variables makes or import_variables accepts
DEFAULT_MAX_FILE_SIZE = 64 * 1024 * 1024
# Uploads in progress at once, to bound memory. An upload idle for IDLE_UPLOAD_SECONDS is dropped to make room
MAX_ACTIVE_UPLOADS = 8
IDLE_UPLOAD_SECONDS = 300

# Import options the service applies to every imported variable, replacing what the file says
METADATA_OPTIONS = ("doc", "tags", "persistence", "default_protection")


class VariableExchange:
    """The import and export functions of a VariableStorageDB"""

    def __init__(self, db, max_file_size: int = DEFAULT_MAX_FILE_SIZE, factories=None):
        self._db = db
        self._node = db._node
        self.max_file_size = max_file_size
        # The format plugins, loaded on first use (or given, for tests)
        self._factories = factories
        self._formats = None
        self._registry = None
        self._registry_key = None
        self._uploads_lock = threading.Lock()
        self._uploads = set()

    # --- Formats and types

    def formats(self) -> Dict[str, tuple]:
        if self._formats is None:
            self._formats = format_plugins.get_all_variable_formats(self._factories)
        return self._formats

    def registry(self):
        """A robotraconteur_json TypeRegistry of the node's service types, rebuilt when they change"""
        from robotraconteur_json import TypeRegistry

        key = tuple(sorted(self._node.GetRegisteredServiceTypes()))
        if self._registry is None or key != self._registry_key:
            self._registry = TypeRegistry.from_node(self._node)
            self._registry_key = key
        return self._registry

    def check_datatype(self, datatype: str) -> None:
        from robotraconteur_json import parse_type
        from robotraconteur_json.types import PRIMITIVES

        try:
            t = parse_type(datatype)
        except (ValueError, TypeError):
            raise VariableFormatError(f"{datatype!r} isn't a valid datatype") from None
        if t.base in PRIMITIVES or t.base == "varvalue":
            return
        if "." not in t.base or t.base not in self.registry().types:
            raise VariableFormatError(f"the type {t.base} is unknown here: install the PyRI plugin that defines it")

    def _context(self, device, options):
        return VariableFormatContext(
            node=self._node,
            registry=self.registry(),
            device=device,
            options={k: plain_option(v) for k, v in dict(options or {}).items()},
            check_datatype=self.check_datatype,
        )

    def _format(self, format_id: str, export: bool):
        f = self.formats().get(format_id)
        if f is None:
            raise RR.InvalidArgumentException(
                f"Unknown variable file format {format_id!r} (known: {', '.join(sorted(self.formats()))})"
            )
        factory, info = f
        if export and not info.can_export:
            raise RR.InvalidArgumentException(f"The format {format_id} can't export")
        if not export and not info.can_import:
            raise RR.InvalidArgumentException(f"The format {format_id} can't import")
        return factory, info

    def getf_variable_formats(self, datatypes: List[str]):
        datatypes = list(datatypes or [])
        res = []
        for format_id in sorted(self.formats()):
            factory, info = self.formats()[format_id]
            if datatypes:
                if not info.can_export or (len(datatypes) > 1 and not info.multiple):
                    continue
                try:
                    if not all(factory.can_export(format_id, dt, ()) for dt in datatypes):
                        continue
                except Exception:
                    continue
            s = self._node.NewStructure("tech.pyri.variable_storage.VariableFormatInfo")
            s.format = info.format
            s.display_name = info.display_name
            s.extensions = list(info.extensions)
            s.mime_type = info.mime_type
            s.can_import = bool(info.can_import)
            s.can_export = bool(info.can_export)
            s.multiple = bool(info.multiple)
            s.needs_datatype = bool(info.needs_datatype)
            s.binary = bool(info.binary)
            try:
                s.import_datatypes = list(factory.get_import_datatypes(format_id)) if info.can_import else []
            except Exception:
                s.import_datatypes = []
            s.extended = {}
            res.append(s)
        return res

    # --- Export

    def export_bytes(self, device: str, names: List[str], format_id: str, options) -> Tuple[bytes, dict]:
        """(file data, {filename, format, mime_type})"""
        db = self._db
        if not device:
            raise RR.InvalidArgumentException("device is empty")
        format_id = format_id or DEFAULT_FORMAT
        factory, info = self._format(format_id, True)
        with db._lock:
            names = list(names or []) or sorted(k[1] for k in db._cache if k[0] == device)
            if not names:
                raise RR.InvalidArgumentException(f"No variables to export from {device}")
            if len(set(names)) != len(names):
                raise RR.InvalidArgumentException("A variable is named twice")
            if len(names) > 1 and not info.multiple:
                raise RR.InvalidArgumentException(f"The format {format_id} holds one variable, not {len(names)}")
            items = []
            for name in names:
                m = db._meta(device, name)
                var = db._query_variable(device, name)
                value = db._value_of(var)
                items.append(
                    ExportVariable(
                        name=name,
                        datatype=m.datatype,
                        value=value.data if isinstance(value, RR.VarValue) else value,
                        doc=m.doc or "",
                        tags=tuple(m.tag_strings()),
                        persistence=_enum_name(PERSISTENCE_NAMES, m.persistence),
                        default_protection=_enum_name(PROTECTION_NAMES, m.default_protection),
                    )
                )
        for it in items:
            try:
                ok = factory.can_export(format_id, it.datatype, it.tags)
            except Exception as e:
                raise RR.InvalidArgumentException(f"Variable {it.name}: {e}")
            if not ok:
                raise RR.InvalidArgumentException(
                    f"Variable {it.name} ({it.datatype}) can't be exported as {info.display_name}"
                )
        try:
            data = factory.export_variables(format_id, self._context(device, options), items)
        except RR.RobotRaconteurException:
            raise
        except Exception as e:
            raise RR.InvalidArgumentException(f"Export as {info.display_name} failed: {e}")
        data = bytes(data)
        if len(data) > self.max_file_size:
            raise RR.InvalidArgumentException(
                f"The file would be {len(data)} bytes, more than the {self.max_file_size} allowed"
            )
        ext = info.extensions[0] if info.extensions else ""
        return data, {
            "filename": default_export_filename(device, names, ext),
            "format": format_id,
            "mime_type": info.mime_type,
        }

    def export_variables(self, device, names, format_id, options):
        data, meta = self.export_bytes(device, names, format_id, options)
        return ExportPartsGenerator(self._node, data, meta)

    # --- Import

    def import_variables(self, device, name, datatype, select, overwrite, dry_run, options):
        if not device:
            raise RR.InvalidArgumentException("device is empty")
        if name and not VARIABLE_NAME_RE.match(name):
            raise RR.InvalidArgumentException(f"Invalid variable name {name!r}")
        if datatype:
            try:
                self.check_datatype(datatype)
            except VariableFormatError as e:
                raise RR.InvalidArgumentException(str(e))
        try:
            metadata_options(options)
        except ValueError as e:
            raise RR.InvalidArgumentException(str(e))
        gen = ImportPartsGenerator(
            self,
            dict(
                device=device,
                name=name or "",
                datatype=datatype or "",
                select=list(select or []),
                overwrite=bool(overwrite),
                dry_run=bool(dry_run),
                options=dict(options or {}),
            ),
        )
        self._start_upload(gen)
        return gen

    def _start_upload(self, gen):
        with self._uploads_lock:
            if len(self._uploads) >= MAX_ACTIVE_UPLOADS:
                now = time.monotonic()
                for g in list(self._uploads):
                    if now - g.last_activity > IDLE_UPLOAD_SECONDS:
                        g._asm = None  # dropped: its Next fails
                        self._uploads.discard(g)
            if len(self._uploads) >= MAX_ACTIVE_UPLOADS:
                raise RR.InvalidOperationException("Too many imports in progress: try again later")
            self._uploads.add(gen)

    def _end_upload(self, gen):
        with self._uploads_lock:
            self._uploads.discard(gen)

    @property
    def active_uploads(self) -> int:
        with self._uploads_lock:
            return len(self._uploads)

    def import_bytes(
        self,
        data: bytes,
        filename: str,
        format_id: str,
        device: str,
        name: str,
        datatype: str,
        select,
        overwrite: bool,
        dry_run: bool,
        options,
    ):
        """The VariableImportResult of importing a whole file"""
        res = self._node.NewStructure("tech.pyri.variable_storage.VariableImportResult")
        res.complete = True
        res.received = len(data)
        res.dry_run = bool(dry_run)
        res.items = []
        res.extended = {}
        if not format_id:
            format_id = format_for_filename(filename, [f[1] for f in self.formats().values()], can_import=True)
            if format_id is None:
                raise RR.InvalidArgumentException(f"The format of {filename or 'the file'} is unknown: give the format")
        res.format = format_id
        factory, info = self._format(format_id, False)
        if info.needs_datatype and not datatype:
            raise RR.InvalidArgumentException(f"Importing {info.display_name} needs the datatype")

        try:
            overrides = metadata_options(options)
        except ValueError as e:
            raise RR.InvalidArgumentException(str(e))
        ctx = self._context(device, options)
        try:
            imported = factory.import_variables(format_id, ctx, data, filename or "", datatype or "", name or "")
        except (VariableFormatError, ValueError) as e:
            res.items = [self._error_item(name or name_from_filename(filename), str(e))]
            res.ok = False
            return res
        except RR.RobotRaconteurException:
            raise
        except Exception as e:
            res.items = [self._error_item(name or name_from_filename(filename), f"reading the file failed: {e}")]
            res.ok = False
            return res
        finally:
            res.extended = _flags(ctx.file_info)
        res.extended.update(
            _flags(
                {
                    FILE_HAS_METADATA: any(
                        x is not None
                        for iv in imported
                        for x in (iv.doc, iv.tags, iv.persistence, iv.default_protection)
                    )
                }
            )
        )
        if overrides:
            imported = [iv._replace(**overrides) for iv in imported]

        plans = self._plan(imported, info, filename, device, name, datatype, select, overwrite)
        res.items = [p["item"] for p in plans]
        res.ok = not any(p["item"].action == "error" for p in plans)
        if dry_run or not res.ok:
            return res
        defs = [p["definition"] for p in plans if p["item"].action in ("add", "overwrite")]
        if defs:
            self._db.add_variables(defs, bool(overwrite))
        return res

    def _new_item(self, name):
        item = self._node.NewStructure("tech.pyri.variable_storage.VariableImportItem")
        item.name = name or ""
        item.datatype = ""
        item.file_datatype = ""
        item.exists = False
        item.existing_datatype = ""
        item.action = "error"
        item.message = ""
        item.doc = ""
        item.tags = []
        item.extended = {}
        return item

    def _error_item(self, name, message):
        item = self._new_item(name)
        item.message = message
        return item

    def _plan(self, imported: List[ImportedVariable], info, filename, device, name, datatype, select, overwrite):
        """For each variable of the file: {"item": VariableImportItem, "definition": VariableDefinition or None}"""
        db = self._db
        single = len(imported) == 1
        if not single and name:
            # The name is for a file of one variable
            name = ""
        if not single and datatype and not info.needs_datatype:
            return [
                {
                    "item": self._error_item("", "a datatype can only be given for a file of one variable"),
                    "definition": None,
                }
            ]
        plans = []
        seen = set()
        for iv in imported:
            vname = (name if single and name else None) or iv.name or (name_from_filename(filename) if single else "")
            if select and vname not in select:
                continue
            item = self._new_item(vname)
            plans.append({"item": item, "definition": None})
            item.file_datatype = "" if info.needs_datatype else (iv.datatype or "")
            item.doc = iv.doc or ""
            item.tags = list(iv.tags or [])
            messages = list(iv.warnings or ())
            if not vname or not VARIABLE_NAME_RE.match(vname):
                item.message = f"invalid variable name {vname!r}" if vname else "the variable needs a name"
                continue
            if vname in seen:
                item.message = "the file has this variable twice"
                continue
            seen.add(vname)

            with db._lock:
                existing = db._find_variable(device, vname)
                if existing is not None:
                    item.exists = True
                    item.existing_datatype = existing.datatype
                    ex_doc, ex_tags = existing.doc or "", [str(t) for t in db._meta(device, vname).tags]
                    ex_persistence, ex_protection = int(existing.persistence), int(existing.default_protection)
                    ex_per_config = bool(existing.per_configuration)

            # The datatype to store
            target = datatype or ""
            if not target and existing is not None and existing.datatype != iv.datatype and overwrite:
                try:
                    coerce_value(iv.value, iv.datatype, existing.datatype)
                    target = existing.datatype
                except ValueError:
                    target = ""
            target = target or iv.datatype
            item.datatype = target
            try:
                self.check_datatype(target)
                value = iv.value
                if target != iv.datatype:
                    value = coerce_value(value, iv.datatype, target)
                    messages.append(f"converted from {iv.datatype}")
                value = normalize_value(value, target)
            except (VariableFormatError, ValueError) as e:
                item.message = str(e)
                continue
            if existing is not None and target != existing.datatype:
                messages.append(f"the datatype changes from {existing.datatype}")

            if existing is not None and not overwrite:
                item.action = "skip"
                item.message = "; ".join(["it exists"] + messages)
                continue
            if existing is not None:
                if ex_per_config:
                    item.message = (
                        "it has a value per configuration: make it a plain variable first, or set its value in the "
                        "editor"
                    )
                    continue
                if ex_persistence == 3 or ex_protection != 2:
                    item.message = "it is protected (const, or not read_write)"
                    continue

            # Tags: the file's, or the existing variable's. Undefined tags are left out
            tags = list(iv.tags) if iv.tags is not None else (ex_tags if existing is not None else [])
            kept = []
            with db._lock:
                for t in tags:
                    try:
                        db._check_tags([t])
                        kept.append(t)
                    except Exception as e:
                        messages.append(f"tag {t} left out ({_last_line(e)})")
            item.tags = kept
            doc = iv.doc if iv.doc is not None else (ex_doc if existing is not None else "")
            item.doc = doc
            try:
                persistence = _enum_value(
                    PERSISTENCE_NAMES, iv.persistence, ex_persistence if existing is not None else 1, "persistence"
                )
                protection = _enum_value(
                    PROTECTION_NAMES,
                    iv.default_protection,
                    ex_protection if existing is not None else 2,
                    "default_protection",
                )
            except ValueError as e:
                item.message = str(e)
                continue
            item.action = "overwrite" if existing is not None else "add"
            item.message = "; ".join(messages)
            plans[-1]["definition"] = new_variable_definition(
                self._node,
                None,
                device,
                vname,
                target,
                RR.VarValue(value, target),
                tags=kept,
                persistence=persistence,
                default_protection=protection,
                doc=doc,
            )
        if select:
            missing = [n for n in select if n not in {p["item"].name for p in plans}]
            for n in missing:
                plans.append({"item": self._error_item(n, "not in the file"), "definition": None})
        if not plans:
            plans.append({"item": self._error_item("", "the file has no variables"), "definition": None})
        return plans


class ExportPartsGenerator:
    """The export_variables generator: the file's parts, CHUNK_SIZE each. The first has the file's info"""

    def __init__(self, node, data: bytes, meta: dict, chunk_size: int = CHUNK_SIZE):
        self._node = node
        self._data = np.frombuffer(data, dtype=np.uint8)
        self._meta = meta
        self._chunk_size = chunk_size
        self._offset = 0
        self._started = False
        self._lock = threading.Lock()

    def Next(self):
        with self._lock:
            if self._data is None or (self._started and self._offset >= len(self._data)):
                raise RR.StopIterationException("")
            info = None
            if not self._started:
                info = new_file_info(
                    self._node,
                    None,
                    self._meta["filename"],
                    self._meta["format"],
                    self._meta["mime_type"],
                    len(self._data),
                )
                self._started = True
            off = self._offset
            chunk = self._data[off : off + self._chunk_size]
            self._offset = off + len(chunk)
            if len(self._data) == 0:
                self._offset = 1
            return make_part(self._node, None, off, chunk.tobytes(), info)

    def Close(self):
        with self._lock:
            self._data = None

    def Abort(self):
        self.Close()


class ImportPartsGenerator:
    """The import_variables generator: Next(part) collects the file, and returns the progress, then the result"""

    def __init__(self, exchange: VariableExchange, args: dict):
        self._exchange = exchange
        self._args = args
        self._asm = PartAssembler(max_size=exchange.max_file_size, max_part_size=MAX_PART_SIZE)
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
                self._discard()
                raise RR.InvalidArgumentException("A file part is missing")
            try:
                self._asm.add(part)
            except ValueError as e:
                self._discard()
                raise RR.InvalidArgumentException(f"Import: {e}")
            if not self._asm.complete:
                res = self._exchange._node.NewStructure("tech.pyri.variable_storage.VariableImportResult")
                res.complete = False
                res.received = self._asm.received
                res.format = self._asm.info.format or ""
                res.ok = True
                res.dry_run = self._args["dry_run"]
                res.items = []
                res.extended = {}
                return res
            info = self._asm.info
            data = self._asm.bytes()
            self._done = True
            self._asm = None
            self._exchange._end_upload(self)
            a = self._args
            return self._exchange.import_bytes(
                data,
                info.filename or "",
                info.format or "",
                a["device"],
                a["name"],
                a["datatype"],
                a["select"],
                a["overwrite"],
                a["dry_run"],
                a["options"],
            )

    def _discard(self):
        self._asm = None
        self._exchange._end_upload(self)

    def Close(self):
        with self._lock:
            if not self._done:
                self._discard()
            self._done = True

    def Abort(self):
        self.Close()


# --- Values


def _flags(d):
    """{key: bool} as VariableImportResult.extended: string VarValues "true" or "false" """
    return {k: RR.VarValue("true" if v else "false", "string") for k, v in d.items()}


def metadata_options(options) -> dict:
    """The doc, tags, persistence and default_protection of import options, checked, as ImportedVariable fields.
    Raises ValueError"""
    out = {}
    for k, v in dict(options or {}).items():
        if k not in METADATA_OPTIONS:
            continue
        v = plain_option(v)
        if k == "tags":
            if isinstance(v, str):
                v = [t for t in v.replace(",", " ").split() if t]
            if not isinstance(v, (list, tuple)) or not all(isinstance(t, str) for t in v):
                raise ValueError("the tags option must be a list of strings")
            out[k] = tuple(v)
        elif not isinstance(v, str):
            raise ValueError(f"the {k} option must be a string")
        elif k == "persistence" and v and v not in PERSISTENCE_NAMES:
            raise ValueError(f"invalid persistence {v!r} (expected one of {', '.join(PERSISTENCE_NAMES)})")
        elif k == "default_protection" and v and v not in PROTECTION_NAMES:
            raise ValueError(f"invalid default_protection {v!r} (expected one of {', '.join(PROTECTION_NAMES)})")
        elif v or k == "doc":
            out[k] = v
    return out


def _enum_name(names, v):
    v = int(v)
    return names[v] if 0 <= v < len(names) else str(v)


def _enum_value(names, given, default, what):
    if given is None or given == "":
        return default
    if isinstance(given, str):
        if given not in names:
            raise ValueError(f"invalid {what} {given!r} (expected one of {', '.join(names)})")
        return names.index(given)
    v = int(given)
    if not 0 <= v < len(names):
        raise ValueError(f"invalid {what} {given!r}")
    return v


def _last_line(e):
    lines = [x for x in str(e).splitlines() if x.strip()]
    return lines[-1] if lines else type(e).__name__


def _simple(datatype):
    return simple_values._split_datatype(datatype)


def normalize_value(value, datatype: str):
    """The value as the bindings take it for datatype: a numeric or bool scalar as a 1-element array"""
    s = _simple(datatype)
    if s is None:
        return value
    base, shape = s
    if base == "string":
        return value
    dtype = bool if base == "bool" else simple_values.SIMPLE_NUMERIC[base]
    a = np.asarray(value, dtype=dtype)
    if shape == "":
        if a.size != 1:
            raise ValueError(f"expected one value, got {a.size}")
        return a.reshape(1)
    if shape == "[]":
        return a.reshape(-1)
    return a


def coerce_value(value, from_datatype: str, to_datatype: str):
    """Convert a value between simple datatypes: numbers to other numbers (checking range and fractions), a scalar to
    and from a 1-element array, an array to and from a 1-dimensional multidimensional array. Raises ValueError"""
    if from_datatype == to_datatype:
        return value
    fs, ts = _simple(from_datatype), _simple(to_datatype)
    if fs is None or ts is None:
        raise ValueError(f"the file has {from_datatype}, which can't be stored as {to_datatype}")
    (fb, _), (tb, tshape) = fs, ts
    if (fb == "string") != (tb == "string") or (fb == "bool") != (tb == "bool"):
        raise ValueError(f"the file has {from_datatype}, which can't be stored as {to_datatype}")
    if fb == "string":
        return value
    a = np.asarray(value)
    if tshape == "":
        if a.size != 1:
            raise ValueError(f"the file has {a.size} values of {fb}, but {to_datatype} is one value")
        a = a.reshape(1)
    elif tshape == "[]":
        if a.ndim > 1 and sum(d > 1 for d in a.shape) > 1:
            raise ValueError(
                f"the file has a {'x'.join(map(str, a.shape))} array, which can't be stored as {to_datatype}"
            )
        a = a.reshape(-1)
    if tb == "bool":
        return a.astype(bool)
    dtype = np.dtype(simple_values.SIMPLE_NUMERIC[tb])
    if dtype.kind in "iu":
        if a.dtype.kind == "f":
            if not np.all(np.isfinite(a)) or not np.all(a == np.round(a)):
                raise ValueError(f"the file has values that aren't integers, which can't be stored as {to_datatype}")
        info = np.iinfo(dtype)
        if a.size and (a.min() < info.min or a.max() > info.max):
            raise ValueError(f"the file has values out of range for {tb}")
    elif dtype == np.float32 and a.dtype.kind == "f":
        finite = a[np.isfinite(a)]
        if finite.size and np.abs(finite).max() > np.finfo(np.float32).max:
            raise ValueError("the file has values out of range for single")
    return a.astype(dtype)
