"""A database (a snapshot copy, never the live database) as a tree: {path: bytes}.

One folder per top-level table: variables/<device>/, configurations/, tag_categories/. The child tables are in
their parent's entry: a variable's tags, per-configuration values and permissions in the variable's meta file (and
its payload files), tag definitions in their category's file. The database info and capabilities are in
pyri_database.json. Nothing is written that the database doesn't hold (no export time), so exporting an unchanged
database again gives the same files.
"""

import hashlib
import importlib.metadata
import uuid
from typing import Dict, List, Optional, Tuple

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from pyri.plugins.database_value_format import DatabaseValueFormat, DatabaseValuePart
from pyri.util import database_tree as dt
from pyri.util import variable_tags as vt
from pyri.util.variable_files import PERSISTENCE_NAMES, PROTECTION_NAMES

from .. import models
from ..database_formats import RR_BINARY
from ..storage import check_database
from ..tags import USER_SOURCE
from .codec import EncodedValue, ValueCodec

TEMPORARY = 0


def exporter_version() -> str:
    try:
        return f"pyri-variable-storage {importlib.metadata.version('pyri-variable-storage')}"
    except importlib.metadata.PackageNotFoundError:
        return "pyri-variable-storage"


class ExportOptions:
    """include_temporary: export temporary variables too. verify: check that each value reads back exactly (else a
    fallback format). lfs: .gitattributes stores binary payloads with git LFS. b64_threshold: Robot Raconteur JSON
    writes numeric arrays longer than this as base64 (-1: never). include_timestamps: write updated_on, updated_by
    and created_by too (an exact backup). Without them, a value change touches only its payload file, and git's
    history is the record of who changed what, when (an import from git derives them from it)"""

    def __init__(self, options: Optional[dict] = None):
        o = dict(options or {})
        self.include_temporary = bool(o.get("include_temporary", False))
        self.verify = bool(o.get("verify", True))
        self.lfs = bool(o.get("lfs", False))
        self.include_timestamps = bool(o.get("include_timestamps", False))
        t = o.get("b64_threshold", dt.DEFAULT_B64_THRESHOLD)
        try:
            self.b64_threshold = int(t)
        except (TypeError, ValueError):
            raise ValueError(f"b64_threshold must be an integer, not {t!r}") from None

    def tree_options(self) -> dict:
        """The options that change the files: recorded in pyri_database.json"""
        return {
            "include_temporary": self.include_temporary,
            "include_timestamps": self.include_timestamps,
            "b64_threshold": self.b64_threshold,
            "lfs": self.lfs,
        }


def node_doc(name, uuid_bytes) -> dict:
    return {"name": name, "uuid": str(uuid.UUID(bytes=uuid_bytes)) if uuid_bytes else None}


def _set_source(meta, name, uuid_bytes):
    """The device that wrote the value, when there is one (most values have none)"""
    if name or uuid_bytes:
        meta["source"] = node_doc(name, uuid_bytes)


def node_from_doc(d) -> Tuple[Optional[str], Optional[bytes]]:
    """(name, uuid bytes) of a node_doc. Raises ValueError for an invalid uuid"""
    if d is None:
        return None, None
    if not isinstance(d, dict):
        raise ValueError("expected {name, uuid}")
    name = d.get("name")
    u = d.get("uuid")
    if name is not None and not isinstance(name, str):
        raise ValueError("name must be a string or null")
    if u is not None and (not isinstance(u, str) or not u):
        raise ValueError("uuid must be a string or null")
    return name, (uuid.UUID(u).bytes if u else None)


def tag_string(t) -> str:
    return vt.format_tag(t.category, t.name, t.param)


def enum_name(names, v) -> str:
    v = int(v if v is not None else 0)
    return names[v] if 0 <= v < len(names) else str(v)


def variable_base_names(variables) -> Dict[Tuple[str, str], Tuple[str, str]]:
    """{(device, name): (device folder, file base name)} for variables (rows or anything with device, name, uid).
    Names are escaped (dt.escape_name); names that differ only in case get "~" and a suffix, except the first"""
    devices = sorted({v.device for v in variables})
    device_dirs = _unique(devices, dt.escape_name, lambda d: hashlib.sha256(d.encode("utf-8")).hexdigest()[:8])
    out = {}
    by_device: Dict[str, list] = {}
    for v in variables:
        by_device.setdefault(v.device, []).append(v)
    for device, vs in by_device.items():
        uids = {v.name: v.uid for v in vs}
        bases = _unique(sorted(uids), dt.escape_name, lambda n: uids[n])
        for v in vs:
            out[(v.device, v.name)] = (device_dirs[device], bases[v.name])
    return out


def _unique(keys, base_of, suffix_of) -> Dict[str, str]:
    groups: Dict[str, list] = {}
    for k in keys:
        groups.setdefault(base_of(k).lower(), []).append(k)
    out = {}
    for ks in groups.values():
        for i, k in enumerate(sorted(ks, key=lambda k: str(suffix_of(k)))):
            out[k] = base_of(k) if i == 0 else f"{base_of(k)}~{suffix_of(k)}"
    return out


class _Export:
    def __init__(self, codec: ValueCodec, options: ExportOptions):
        self.codec = codec
        self.options = options
        self.warnings: List[str] = []
        self.used: Dict[str, DatabaseValueFormat] = {}
        self.binary_extensions = set()

    # --- Payloads

    def _payload(self, enc: EncodedValue, base: str, qualifier: str, files: Dict[str, bytes]) -> dict:
        """The meta's payload object for an encoded value, adding its files to files. qualifier: "", ".reset",
        ".config.<c>" or ".config.<c>.reset". Raises ValueError if a file name clashes"""
        names = {}
        new = {}
        for part in sorted(enc.parts, key=lambda p: (p != "main", p)):
            p = enc.parts[part]
            fname = f"{base}{qualifier}{p.extension}" if part == "main" else f"{base}{qualifier}.{part}{p.extension}"
            if fname in files or fname in new or fname == f"{base}{dt.META_SUFFIX}":
                raise ValueError(f"two files named {fname}")
            new[fname] = bytes(p.data)
            names[part] = fname
        files.update(new)
        for p in enc.parts.values():
            if p.binary or enc.format.info.binary:
                self.binary_extensions.add(p.extension)
        self.used[enc.format.info.format] = enc.format
        return {"plugin": enc.format.plugin, "format": enc.format.info.format, "files": names}

    def _binary(self, packed: bytes) -> EncodedValue:
        return EncodedValue(
            self.codec.formats[RR_BINARY], {"main": DatabaseValuePart(bytes(packed or b""), ".rrbin", True)}, []
        )

    def _encode(self, v, tags, packed, what, base, qualifier, files, raw) -> dict:
        if raw:
            # A value that needs a capability this version doesn't have: kept packed, exactly
            return self._payload(self._binary(packed), base, qualifier, files)
        try:
            enc = self.codec.encode(v.datatype, tags, packed, what, verify=self.options.verify, device=v.device)
        except Exception as e:
            raise ValueError(f"{what}: {e}") from None
        self.warnings.extend(enc.warnings)
        try:
            return self._payload(enc, base, qualifier, files)
        except ValueError as e:
            self.warnings.append(f"{what}: {e}: using {RR_BINARY}")
            return self._payload(self._binary(packed), base, qualifier, files)

    def _value_payload(self, v, tags, packed, reset_packed, base, qualifier, what, files, raw) -> dict:
        p = self._encode(v, tags, packed, what, base, qualifier, files, raw)
        if reset_packed is not None and reset_packed != packed:
            p["reset"] = self._encode(
                v, tags, reset_packed, f"{what} (reset value)", base, qualifier + ".reset", files, raw
            )
        return p

    # --- Entries

    def variable(self, v: models.Variable, base: str) -> Tuple[dict, Dict[str, bytes]]:
        tags = sorted(tag_string(t) for t in v.tags)
        what = f"Variable {v.device},{v.name}"
        raw = bool(v.required_capabilities)
        files: Dict[str, bytes] = {}
        meta = {
            "name": v.name,
            "device": v.device,
            "uid": v.uid,
            "datatype": v.datatype,
            "doc": v.doc or "",
            "persistence": enum_name(PERSISTENCE_NAMES, v.persistence),
            "default_protection": enum_name(PROTECTION_NAMES, v.default_protection),
            "tags": tags,
            "per_configuration": bool(v.per_configuration),
            "required_capabilities": v.required_capabilities or "",
            "created_on": v.created_on,
        }
        stamps = self.options.include_timestamps
        if stamps:
            meta["updated_on"] = v.updated_on
            meta["created_by"] = node_doc(v.created_by_name, v.created_by_uuid)
            meta["updated_by"] = node_doc(v.updated_by_name, v.updated_by_uuid)
        if v.per_configuration:
            configs = {}
            for row in sorted(v.configuration_values, key=lambda r: r.configuration):
                q = f".config.{dt.escape_name(row.configuration, '.')}"
                cm = {}
                if stamps:
                    cm["updated_on"] = row.updated_on
                    cm["updated_by"] = node_doc(row.updated_by_name, row.updated_by_uuid)
                _set_source(cm, row.source_name, row.source_uuid)
                cm["payload"] = self._value_payload(
                    v, tags, row.value, row.reset_value, base, q, f"{what} ({row.configuration})", files, raw
                )
                configs[row.configuration] = cm
            meta["configurations"] = configs
        else:
            _set_source(meta, v.source_name, v.source_uuid)
            meta["payload"] = self._value_payload(v, tags, v.value, v.reset_value, base, "", what, files, raw)
        users = sorted((p.username, int(p.permission)) for p in v.user_permissions)
        groups = sorted((p.groupname, int(p.permission)) for p in v.group_permissions)
        if users:
            meta["user_permissions"] = [{"username": u, "permission": p} for u, p in users]
        if groups:
            meta["group_permissions"] = [{"groupname": g, "permission": p} for g, p in groups]
        return meta, files

    def run(self, session) -> Dict[str, bytes]:
        tree: Dict[str, bytes] = {}
        info = {r.key: r.value for r in session.query(models.DatabaseInfo)}
        capabilities = [
            {
                "name": c.name,
                "version": c.version,
                "doc": c.doc,
                "required_since": c.required_since,
                "database_required": bool(c.database_required),
            }
            for c in session.query(models.DatabaseCapability).order_by(models.DatabaseCapability.name)
        ]
        configurations = session.query(models.Configuration).order_by(models.Configuration.name).all()
        current = next((c.name for c in configurations if c.is_current), "")

        for c in configurations:
            tree[configuration_path(c.name)] = dt.dumps(
                {"name": c.name, "doc": c.doc or "", "created_on": c.created_on}
            )

        definitions: Dict[str, list] = {}
        for d in session.query(models.TagDefinition).order_by(models.TagDefinition.category, models.TagDefinition.name):
            definitions.setdefault(d.category, []).append(d)
        for c in session.query(models.TagCategory).order_by(models.TagCategory.category):
            doc = category_doc(c, definitions.get(c.category, []))
            if doc is not None:
                tree[tag_category_path(c.category)] = dt.dumps(doc)

        query = session.query(models.Variable).order_by(models.Variable.device, models.Variable.name)
        variables = [v for v in query if self.options.include_temporary or int(v.persistence or 0) != TEMPORARY]
        names = variable_base_names(variables)
        for v in variables:
            device_dir, base = names[(v.device, v.name)]
            folder = f"{dt.VARIABLES_DIR}/{device_dir}"
            meta, files = self.variable(v, base)
            tree[f"{folder}/{base}{dt.META_SUFFIX}"] = dt.dumps(meta)
            for fname, data in files.items():
                tree[f"{folder}/{fname}"] = data

        root = {
            "format": dt.TREE_FORMAT,
            "format_version": dt.TREE_FORMAT_VERSION,
            "database": {k: info[k] for k in sorted(info)},
            "capabilities": capabilities,
            "current_configuration": current,
            "exported_by": exporter_version(),
            "options": self.options.tree_options(),
            "plugins": self._plugins(),
        }
        tree[dt.ROOT_FILE] = dt.dumps(root)
        tree[dt.GITATTRIBUTES] = dt.gitattributes(self.binary_extensions, self.options.lfs)
        return tree

    def _plugins(self) -> list:
        by_plugin: Dict[str, dict] = {}
        for fid in sorted(self.used):
            f = self.used[fid]
            p = by_plugin.setdefault(
                f.plugin, {"plugin": f.plugin, "package": f.package, "version": f.version, "formats": []}
            )
            p["formats"].append(fid)
        return [by_plugin[k] for k in sorted(by_plugin)]


def configuration_path(name: str) -> str:
    return f"{dt.CONFIGURATIONS_DIR}/{dt.escape_name(name)}{dt.META_SUFFIX}"


def tag_category_path(category: str) -> str:
    return f"{dt.TAG_CATEGORIES_DIR}/{dt.escape_name(category)}{dt.META_SUFFIX}"


def category_doc(c: models.TagCategory, defs) -> Optional[dict]:
    """A tag category's file: a user's category with all its definitions; a plugin's category only for the user's
    edits (user_doc, user_color) and the user's definitions in it. None if there is nothing to keep"""
    user = c.source == USER_SOURCE
    kept = [d for d in defs if user or d.source == USER_SOURCE or d.user_doc is not None or d.user_color is not None]
    if not user and c.user_doc is None and c.user_color is None and not kept:
        return None
    doc = {"category": c.category, "source": c.source}
    if user:
        doc.update(
            {
                "doc": c.doc or "",
                "color": c.color,
                "cardinality": c.cardinality,
                "open_names": bool(c.open_names),
                "bundle_attribute": bool(c.bundle_attribute),
                "param_type": c.param_type,
                "created_on": c.created_on,
            }
        )
    else:
        doc.update({"user_doc": c.user_doc, "user_color": c.user_color})
    doc["definitions"] = {}
    for d in kept:
        if d.source == USER_SOURCE:
            doc["definitions"][d.name] = {
                "source": d.source,
                "doc": d.doc or "",
                "color": d.color,
                "param_type": d.param_type,
                "created_on": d.created_on,
            }
        else:
            doc["definitions"][d.name] = {"source": d.source, "user_doc": d.user_doc, "user_color": d.user_color}
    return doc


def export_session(session, codec: ValueCodec, options: ExportOptions) -> Tuple[Dict[str, bytes], List[str]]:
    """The tree of the database a session reads, and the warnings"""
    e = _Export(codec, options)
    tree = e.run(session)
    return tree, e.warnings


def export_database_file(path, codec: ValueCodec, options: ExportOptions):
    """The tree of a database file (a snapshot copy): (tree, warnings). The file is checked as a PyRI database"""
    engine = create_engine(f"sqlite:///{path}")
    try:
        check_database(engine)
        with Session(engine) as session:
            return export_session(session, codec, options)
    finally:
        engine.dispose()
