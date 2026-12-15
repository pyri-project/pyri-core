"""Importing a tree into the live database.

1. Read: the root file and every entry's meta file are checked, and the selected variables' payloads are decoded
   (with the plugins, without the storage lock).
2. Plan, under the storage lock: each selected entry gets an action, by comparing it with the database: added,
   changed, unchanged, deleted (prune: a variable of the selected scope that the tree doesn't have), skipped (a plugin
   tag category that isn't installed here) or error. Entries the selected ones need (a configuration, a user tag
   category) are selected with them.
3. Apply, under the same lock, unless it is a dry run, or an entry has an error, or an entry changed without
   overwrite: everything in one transaction, then the change notifications (as add_variables sends them).

An added variable keeps everything the tree records (uid, created_on/by, updated_on/by), so restoring a tree exported
with include_timestamps into an empty database gives back the same tree. A tree without them (the default) gets them
from git's history when it comes from git (pyri.util.database_git.fill_times); otherwise an added variable was
updated now, by the importing client. A changed variable is a new change: it keeps its uid and created_*, and gets
updated_on (later than before) and updated_by (the importing client).
"""

import posixpath
from typing import Dict, List, Optional, Set

import RobotRaconteur as RR

from pyri.util import database_tree as dt
from pyri.util import variable_tags as vt
from pyri.util.variable_files import PERSISTENCE_NAMES, PROTECTION_NAMES

from .. import models
from ..storage import SUPPORTED_CAPABILITIES, check_variable_uid, new_variable_uid, _SourceInfoCodec
from ..tags import USER_SOURCE, TagNotDefinedError
from .codec import ValueCodec
from .export import node_doc, node_from_doc, tag_string, variable_base_names

TABLE_VARIABLES = dt.VARIABLES_DIR
TABLE_CONFIGURATIONS = dt.CONFIGURATIONS_DIR
TABLE_TAG_CATEGORIES = dt.TAG_CATEGORIES_DIR

# A variable's meta fields a tree may leave out, and their values then. The uid, created_on and the updated_*
# fields may be left out too: see _plan_variable and _new_variable
VARIABLE_DEFAULTS = {
    "doc": "",
    "persistence": "normal",
    "default_protection": "read_write",
    "tags": [],
    "per_configuration": False,
    "required_capabilities": "",
}

ADDED, CHANGED, UNCHANGED, DELETED, SKIPPED, ERROR = "added", "changed", "unchanged", "deleted", "skipped", "error"


class ImportEntry:
    """An entry of the import, as the result reports it"""

    def __init__(self, path, table, device="", name=""):
        self.path = path
        self.table = table
        self.device = device
        self.name = name
        self.action = ""
        self.message = ""
        self.files: List[str] = []
        self.error: Optional[str] = None
        # Parsed data
        self.meta: dict = {}
        self.uid = ""
        self.value: Optional[bytes] = None
        self.reset: Optional[bytes] = None
        self.configs: Dict[str, dict] = {}
        self.needed_by: List[str] = []

    def fail(self, message):
        if self.error is None:
            self.error = message


class ImportResult:
    def __init__(self):
        self.entries: List[ImportEntry] = []
        self.warnings: List[str] = []
        self.ok = False
        self.applied = False
        self.dry_run = False


class TreeImporter:
    def __init__(self, db, codec: ValueCodec, tree: Dict[str, bytes]):
        self.db = db
        self.codec = codec
        self.tree = tree
        self.root: dict = {}
        self.variables: Dict[tuple, ImportEntry] = {}
        self.configurations: Dict[str, ImportEntry] = {}
        self.categories: Dict[str, ImportEntry] = {}
        self.entries: List[ImportEntry] = []

    # --- 1. Reading

    def read_root(self):
        if dt.ROOT_FILE not in self.tree:
            raise dt.DatabaseTreeError(f"The tree has no {dt.ROOT_FILE}")
        root = dt.loads(self.tree[dt.ROOT_FILE], dt.ROOT_FILE)
        if not isinstance(root, dict) or root.get("format") != dt.TREE_FORMAT:
            raise dt.DatabaseTreeError(f"{dt.ROOT_FILE} isn't a PyRI database tree")
        version = root.get("format_version")
        if not isinstance(version, int) or version > dt.TREE_FORMAT_VERSION:
            raise dt.DatabaseTreeError(
                f"The tree is a newer format (version {version}) than this PyRI reads ({dt.TREE_FORMAT_VERSION}): "
                "update PyRI"
            )
        info = root.get("database") or {}
        mine = self.db.database_info
        if "format_version" in info and str(info["format_version"]) != str(mine.get("format_version")):
            raise dt.DatabaseTreeError(
                f"The tree is of database format version {info.get('format_version')}, and this database is "
                f"version {mine.get('format_version')}"
            )
        for k in ("angular_units", "linear_units"):
            if info.get(k) and info.get(k) != mine.get(k):
                raise dt.DatabaseTreeError(f"The tree's {k} are {info.get(k)}, this database's {mine.get(k)}")
        self.root = root

    def _plugin_hint(self, format_id) -> str:
        for p in self.root.get("plugins") or []:
            if isinstance(p, dict) and format_id in (p.get("formats") or []):
                pkg = p.get("package") or p.get("plugin")
                ver = f" {p['version']}" if p.get("version") else ""
                return f"the format {format_id!r} is from {pkg}{ver}: install it"
        return f"the format {format_id!r} isn't installed"

    def read_entries(self):
        for path in dt.entry_paths(self.tree):
            table = path.split("/", 1)[0]
            try:
                meta = dt.loads(self.tree[path], path)
                if not isinstance(meta, dict):
                    raise ValueError("expected a JSON object")
            except ValueError as e:
                entry = ImportEntry(path, table)
                entry.fail(str(e))
                self.entries.append(entry)
                continue
            if table == TABLE_VARIABLES:
                entry = self._read_variable(path, meta)
                if entry.error is None and (entry.device, entry.name) in self.variables:
                    entry.fail(f"the tree has variable {entry.device},{entry.name} twice")
                else:
                    self.variables.setdefault((entry.device, entry.name), entry)
            elif table == TABLE_CONFIGURATIONS:
                entry = self._read_configuration(path, meta)
                if entry.error is None:
                    self.configurations.setdefault(entry.name, entry)
            else:
                entry = self._read_category(path, meta)
                if entry.error is None:
                    self.categories.setdefault(entry.name, entry)
            entry.files = dt.entry_files(path, meta)
            self.entries.append(entry)

    def _read_variable(self, path, meta) -> ImportEntry:
        name, device = meta.get("name"), meta.get("device")
        entry = ImportEntry(
            path, TABLE_VARIABLES, device if isinstance(device, str) else "", name if isinstance(name, str) else ""
        )
        meta = {**VARIABLE_DEFAULTS, **meta}
        entry.meta = meta
        try:
            if not entry.name or not entry.device:
                raise ValueError("the variable needs a name and a device")
            if meta.get("uid") is not None:
                try:
                    entry.uid = check_variable_uid(meta["uid"])
                except Exception as e:
                    raise ValueError(_last_line(e)) from None
            for k in ("datatype", "doc", "required_capabilities"):
                if not isinstance(meta.get(k, ""), str):
                    raise ValueError(f"{k} must be a string")
            if not meta.get("datatype"):
                raise ValueError("the datatype is missing")
            if meta.get("persistence") not in PERSISTENCE_NAMES:
                raise ValueError(f"invalid persistence {meta.get('persistence')!r}")
            if meta.get("default_protection") not in PROTECTION_NAMES:
                raise ValueError(f"invalid default_protection {meta.get('default_protection')!r}")
            tags = meta.get("tags", [])
            if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
                raise ValueError("tags must be a list of strings")
            for t in tags:
                vt.parse_tag(t)
            for k in ("created_on", "updated_on"):
                if k in meta and not isinstance(meta[k], int):
                    raise ValueError(f"{k} must be an integer (nanoseconds)")
            for k in ("created_by", "updated_by", "source"):
                try:
                    node_from_doc(meta.get(k))
                except ValueError as e:
                    raise ValueError(f"{k}: {e}") from None
            for cap in [c.strip() for c in (meta.get("required_capabilities") or "").split(",") if c.strip()]:
                if cap not in SUPPORTED_CAPABILITIES:
                    raise ValueError(f"the value needs the capability {cap!r}, which this version of PyRI doesn't have")
            for key, field in (("user_permissions", "username"), ("group_permissions", "groupname")):
                perms = meta.get(key, [])
                if not isinstance(perms, list) or not all(
                    isinstance(p, dict) and isinstance(p.get(field), str) and isinstance(p.get("permission"), int)
                    for p in perms
                ):
                    raise ValueError(f"{key} must be a list of {{{field}, permission}}")
            per_config = meta.get("per_configuration", False)
            if not isinstance(per_config, bool):
                raise ValueError("per_configuration must be true or false")
            if per_config:
                configs = meta.get("configurations")
                if not isinstance(configs, dict):
                    raise ValueError("a per-configuration variable needs its configurations")
                for c, cm in configs.items():
                    if not isinstance(cm, dict) or not isinstance(cm.get("payload"), dict):
                        raise ValueError(f"configuration {c}: expected {{payload, ...}}")
                    if "updated_on" in cm and not isinstance(cm["updated_on"], int):
                        raise ValueError(f"configuration {c}: updated_on must be an integer (nanoseconds)")
                    for k in ("updated_by", "source"):
                        try:
                            node_from_doc(cm.get(k))
                        except ValueError as e:
                            raise ValueError(f"configuration {c}: {k}: {e}") from None
            elif not isinstance(meta.get("payload"), dict):
                raise ValueError("the payload is missing")
        except (ValueError, vt.TagError) as e:
            entry.fail(str(e))
        return entry

    def _read_configuration(self, path, meta) -> ImportEntry:
        entry = ImportEntry(
            path, TABLE_CONFIGURATIONS, "", meta.get("name") if isinstance(meta.get("name"), str) else ""
        )
        entry.meta = meta
        if not vt.is_identifier(entry.name):
            entry.fail(f"invalid configuration name {meta.get('name')!r}")
        elif not isinstance(meta.get("doc", ""), str) or not isinstance(meta.get("created_on", 0), int):
            entry.fail("doc must be a string and created_on an integer")
        return entry

    def _read_category(self, path, meta) -> ImportEntry:
        cat = meta.get("category")
        entry = ImportEntry(path, TABLE_TAG_CATEGORIES, "", cat if isinstance(cat, str) else "")
        meta = {"source": USER_SOURCE, "cardinality": "many", "param_type": "none", **meta}
        if isinstance(meta.get("definitions"), dict):
            meta["definitions"] = {
                n: {"source": USER_SOURCE, **d} if isinstance(d, dict) else d for n, d in meta["definitions"].items()
            }
        entry.meta = meta
        try:
            if not vt.is_identifier(entry.name):
                raise ValueError(f"invalid tag category {cat!r}")
            if not isinstance(meta.get("source"), str) or not meta.get("source"):
                raise ValueError("source is missing")
            if meta["source"] == USER_SOURCE:
                if meta.get("cardinality") not in vt.CARDINALITIES:
                    raise ValueError(f"invalid cardinality {meta.get('cardinality')!r}")
                if meta.get("param_type") not in vt.PARAM_TYPES:
                    raise ValueError(f"invalid param_type {meta.get('param_type')!r}")
                if meta.get("color"):
                    vt.check_color(meta["color"])
            for k in ("user_color",):
                if meta.get(k):
                    vt.check_color(meta[k])
            defs = meta.get("definitions", {})
            if not isinstance(defs, dict):
                raise ValueError("definitions must be an object")
            for n, d in defs.items():
                if not vt.is_identifier(n) or not isinstance(d, dict) or not isinstance(d.get("source"), str):
                    raise ValueError(f"invalid tag definition {n!r}")
                if d["source"] == USER_SOURCE and d.get("param_type", "none") not in vt.PARAM_TYPES:
                    raise ValueError(f"tag {n}: invalid param_type {d.get('param_type')!r}")
                for k in ("color", "user_color"):
                    if d.get(k):
                        vt.check_color(d[k])
        except (ValueError, vt.TagError) as e:
            entry.fail(str(e))
        return entry

    def decode(self, entry: ImportEntry):
        """Decode a variable entry's payloads (no lock needed)"""
        if entry.error is not None:
            return
        meta = entry.meta
        datatype = meta["datatype"]
        folder = posixpath.dirname(entry.path)
        try:
            self.db._exchange.check_datatype(datatype)
        except Exception as e:
            entry.fail(_last_line(e))
            return

        def payload(p, what):
            if not isinstance(p, dict) or not isinstance(p.get("format"), str) or not isinstance(p.get("files"), dict):
                raise ValueError(f"{what}: expected {{plugin, format, files}}")
            fmt = p["format"]
            if fmt not in self.codec.formats:
                raise ValueError(f"{what}: {self._plugin_hint(fmt)}")
            parts = {}
            for part, fname in p["files"].items():
                if not isinstance(fname, str) or "/" in fname or fname in ("", ".", ".."):
                    raise ValueError(f"{what}: invalid file name {fname!r}")
                fpath = posixpath.join(folder, fname)
                if fpath not in self.tree:
                    raise ValueError(f"{what}: the file {fpath} is missing")
                parts[part] = self.tree[fpath]
            if "main" not in parts:
                raise ValueError(f"{what}: the main file is missing")
            try:
                value = self.codec.decode(fmt, parts, datatype, entry.device)
            except ValueError as e:
                raise ValueError(f"{what}: {e}") from None
            reset = None
            if p.get("reset") is not None:
                reset, _ = payload(p["reset"], f"{what} (reset value)")
            return value, reset

        try:
            if meta.get("per_configuration"):
                for c, cm in sorted(meta["configurations"].items()):
                    value, reset = payload(cm.get("payload"), f"configuration {c}")
                    entry.configs[c] = {"value": value, "reset": reset if reset is not None else value, "meta": cm}
            else:
                entry.value, entry.reset = payload(meta["payload"], "the value")
                if entry.reset is None:
                    entry.reset = entry.value
        except ValueError as e:
            entry.fail(str(e))

    # --- 2. Planning

    def _db_tag_defined(self, tag: str) -> bool:
        try:
            self.db._tags.check_tag(tag)
            return True
        except TagNotDefinedError:
            return False
        except vt.TagError:
            return True  # an invalid param: reported when applied

    def _tree_tag_defined(self, tag: str) -> Optional[ImportEntry]:
        """The tree's category entry that defines the tag (the category, and the name unless the category has open
        names), or None"""
        t = vt.parse_tag(tag)
        entry = self.categories.get(t.category)
        if entry is None:
            return None
        meta = entry.meta
        db_cat = self.db._tags.category(t.category)
        open_names = (
            meta.get("open_names") if meta.get("source") == USER_SOURCE else (db_cat.open_names if db_cat else False)
        )
        if open_names or t.name in (meta.get("definitions") or {}):
            return entry
        if db_cat is not None and self.db._tags.definition(t.category, t.name) is not None:
            return entry
        return None

    def plan(self, select, overwrite: bool, prune: bool, include_temporary: Optional[bool] = None) -> List[ImportEntry]:
        """CALL LOCKED! The entries of the import, with their actions"""
        db = self.db
        chosen = []
        for e in self.entries:
            if dt.selected(e.path, e.device if e.table == TABLE_VARIABLES else None, e.name, select):
                chosen.append(e)
        chosen_set = set(map(id, chosen))

        def need(entry, by):
            if id(entry) not in chosen_set:
                chosen.append(entry)
                chosen_set.add(id(entry))
            if by not in entry.needed_by:
                entry.needed_by.append(by)

        # What the selected variables need
        for e in [x for x in chosen if x.table == TABLE_VARIABLES and x.error is None]:
            label = f"{e.device},{e.name}"
            for c in e.meta.get("configurations", {}) if e.meta.get("per_configuration") else {}:
                if db._find_configuration(c) is None:
                    ce = self.configurations.get(c)
                    if ce is None:
                        e.fail(f"the configuration {c} isn't in this database or the tree")
                    else:
                        need(ce, label)
            for t in e.meta.get("tags", []):
                if self._db_tag_defined(t):
                    continue
                ce = self._tree_tag_defined(t)
                if ce is None:
                    e.fail(f"the tag {t} isn't defined here: install the plugin that defines it, or add it")
                else:
                    need(ce, label)

        for e in chosen:
            if e.table == TABLE_VARIABLES:
                self._plan_variable(e)
            elif e.table == TABLE_CONFIGURATIONS:
                self._plan_configuration(e)
            elif e.table == TABLE_TAG_CATEGORIES:
                self._plan_category(e)
            if e.error is not None:
                e.action, e.message = ERROR, e.error
            elif e.needed_by and e.action != UNCHANGED:
                e.message = "; ".join(x for x in (e.message, f"needed by {', '.join(e.needed_by)}") if x)

        if prune:
            if include_temporary is None:
                include_temporary = bool((self.root.get("options") or {}).get("include_temporary", False))
            metas = list(db._cache.values())
            names = variable_base_names(metas)
            for m in sorted(metas, key=lambda m: (m.device, m.name)):
                if (m.device, m.name) in self.variables:
                    continue
                if int(m.persistence) == 0 and not include_temporary:
                    continue
                device_dir, base = names[(m.device, m.name)]
                path = f"{dt.VARIABLES_DIR}/{device_dir}/{base}{dt.META_SUFFIX}"
                if not dt.selected(path, m.device, m.name, select):
                    continue
                e = ImportEntry(path, TABLE_VARIABLES, m.device, m.name)
                e.action, e.message = DELETED, "not in the tree"
                chosen.append(e)

        for e in chosen:
            if e.action == CHANGED and not overwrite:
                e.message = "; ".join(x for x in (e.message, "import with overwrite to replace it") if x)
        return chosen

    def _plan_variable(self, e: ImportEntry):
        if e.error is not None:
            return
        db = self.db
        existing = db._find_variable(e.device, e.name)
        if not e.uid:
            # The tree doesn't give one: keep the variable's, or make one when it's added
            e.uid = existing.uid if existing is not None else new_variable_uid()
        holder = db._session.query(models.Variable).filter(models.Variable.uid == e.uid).one_or_none()
        if holder is not None and (holder.device, holder.name) != (e.device, e.name):
            e.fail(f"its uid {e.uid} belongs to variable {holder.device},{holder.name} here")
            return
        if existing is None:
            e.action = ADDED
            return
        changes = self._variable_changes(existing, e)
        e.action = CHANGED if changes else UNCHANGED
        e.message = ", ".join(changes) + (" changed" if changes else "")

    def _variable_changes(self, v: models.Variable, e: ImportEntry) -> List[str]:
        meta = e.meta
        changes = []
        if v.uid != e.uid:
            changes.append("uid")
        if v.datatype != meta["datatype"]:
            changes.append("datatype")
        if (v.doc or "") != meta.get("doc", ""):
            changes.append("doc")
        if (
            PERSISTENCE_NAMES[int(v.persistence)] != meta["persistence"]
            or PROTECTION_NAMES[int(v.default_protection)] != meta["default_protection"]
            or (v.required_capabilities or "") != (meta.get("required_capabilities") or "")
        ):
            changes.append("metadata")
        if sorted(tag_string(t) for t in v.tags) != sorted(meta.get("tags", [])):
            changes.append("tags")
        perms = (
            sorted((p.username, int(p.permission)) for p in v.user_permissions),
            sorted((p.groupname, int(p.permission)) for p in v.group_permissions),
        )
        tree_perms = (
            sorted((p["username"], p["permission"]) for p in meta.get("user_permissions", [])),
            sorted((p["groupname"], p["permission"]) for p in meta.get("group_permissions", [])),
        )
        if perms != tree_perms:
            changes.append("permissions")
        if bool(v.per_configuration) != bool(meta.get("per_configuration")):
            changes.append("per_configuration")
            return changes
        datatype = meta["datatype"]

        def same(packed, tree_packed):
            try:
                return self.codec.repack(packed, datatype) == tree_packed
            except Exception:
                return False

        if v.per_configuration:
            rows = {r.configuration: r for r in v.configuration_values}
            for c in sorted(set(rows) | set(e.configs)):
                r, t = rows.get(c), e.configs.get(c)
                if r is None or t is None:
                    changes.append(f"config:{c}")
                    continue
                if (
                    not same(r.value, t["value"])
                    or not same(r.reset_value, t["reset"])
                    or node_doc(r.source_name, r.source_uuid) != _node(t["meta"].get("source"))
                ):
                    changes.append(f"config:{c}")
        else:
            if not same(v.value, e.value):
                changes.append("value")
            if not same(v.reset_value, e.reset):
                changes.append("reset value")
            if node_doc(v.source_name, v.source_uuid) != _node(meta.get("source")):
                changes.append("source")
        return changes

    def _plan_configuration(self, e: ImportEntry):
        if e.error is not None:
            return
        c = self.db._find_configuration(e.name)
        if c is None:
            e.action = ADDED
        elif (c.doc or "") != e.meta.get("doc", ""):
            e.action, e.message = CHANGED, "doc changed"
        else:
            e.action = UNCHANGED

    def _plan_category(self, e: ImportEntry):
        if e.error is not None:
            return
        meta = e.meta
        row = self.db._session.get(models.TagCategory, e.name)
        if meta["source"] == USER_SOURCE:
            if row is None:
                e.action = ADDED
                return
            if row.source != USER_SOURCE:
                e.fail(f"{e.name} is plugin {row.source}'s tag category here, not a user's")
                return
        elif row is None:
            e.action = SKIPPED
            e.message = f"the tag category comes from plugin {meta['source']}, which isn't installed here"
            if e.needed_by:
                e.fail(f"{e.message} (needed by {', '.join(e.needed_by)})")
            return
        changes = _category_changes(self.db._session, row, meta)
        e.action = CHANGED if changes else UNCHANGED
        e.message = ", ".join(changes) + (" changed" if changes else "")

    # --- 3. Applying

    def apply(self, entries: List[ImportEntry], set_current_configuration: bool = False):
        """CALL LOCKED! Apply the planned entries in one transaction, then send the changes"""
        db = self.db
        session = db._session
        writer = db._writer()
        changes = []
        new_current = None
        try:
            for e in entries:
                if e.table == TABLE_TAG_CATEGORIES and e.action in (ADDED, CHANGED):
                    _apply_category(session, e.meta, db._now_ns())
            session.flush()
            db._tags.load(session)
            configs_changed = False
            for e in entries:
                if e.table == TABLE_CONFIGURATIONS and e.action in (ADDED, CHANGED):
                    c = db._find_configuration(e.name)
                    if c is None:
                        c = models.Configuration(
                            name=e.name, created_on=e.meta.get("created_on") or db._now_ns(), is_current=False
                        )
                        session.add(c)
                    c.doc = e.meta.get("doc", "")
                    configs_changed = True
            session.flush()
            for e in entries:
                if e.table != TABLE_VARIABLES:
                    continue
                if e.action == DELETED:
                    var = db._find_variable(e.device, e.name)
                    if var is not None:
                        m = db._meta(e.device, e.name)
                        session.delete(var)
                        changes.append(("deleted", m, m.updated_on))
                elif e.action in (ADDED, CHANGED):
                    prev = db._find_variable(e.device, e.name)
                    if prev is not None:
                        updated_ns = _ns(db._now_after(prev.updated_on))
                        session.delete(prev)
                        session.flush()
                    if prev is None:
                        updated_ns = db._now_ns()
                    var = self._new_variable(e, prev, writer, updated_ns)
                    session.add(var)
                    session.flush()
                    ts = db._ns_datetime(var.updated_on)
                    if prev is not None:
                        changes += [("value", var, ts), ("info", var, ts)]
                    else:
                        changes.append(("added", var, ts))
            if set_current_configuration:
                name = self.root.get("current_configuration") or ""
                if name and name != db._current_configuration:
                    c = db._find_configuration(name)
                    if c is None:
                        raise RR.InvalidOperationException(f"The tree's current configuration {name} isn't here")
                    if any(
                        vt.Tag("system", "program_running") in [vt.Tag(t.category, t.name) for t in m.tags]
                        for m in db._cache.values()
                    ):
                        raise RR.InvalidOperationException(
                            "A program is running: stop it before changing the configuration"
                        )
                    for other in session.query(models.Configuration):
                        other.is_current = other is c
                    for var in session.query(models.Variable).filter(models.Variable.per_configuration == True):  # noqa: E712
                        changes.append(("value", var, db._touch(var), name))
                    new_current = name
            session.commit()
        except Exception:
            session.rollback()
            db._tags.load(session)
            raise
        db._tags.load(session)
        if new_current is not None:
            db._current_configuration = new_current
            configs_changed = True
        if configs_changed:
            changes.insert(0, ("configuration", None, None, db._current_configuration))
        db._record_changes(changes)

    def _new_variable(self, e: ImportEntry, prev, writer, updated_ns) -> models.Variable:
        """prev: the variable it replaces (a changed entry: updated now, by writer), or None (an added entry: the
        tree's times, or now and writer when the tree has none)"""
        db = self.db
        meta = e.meta
        var = models.Variable()
        var.uid = e.uid
        var.name = e.name
        var.device = e.device
        var.datatype = meta["datatype"]
        var.doc = meta.get("doc", "")
        var.persistence = PERSISTENCE_NAMES.index(meta["persistence"])
        var.default_protection = PROTECTION_NAMES.index(meta["default_protection"])
        var.required_capabilities = meta.get("required_capabilities") or ""
        if "created_on" in meta:
            var.created_on = meta["created_on"]
        elif prev is not None:
            var.created_on = prev.created_on
        else:
            var.created_on = updated_ns
        if "created_by" in meta:
            var.created_by_name, var.created_by_uuid = node_from_doc(meta["created_by"])
        elif prev is not None:
            var.created_by_name, var.created_by_uuid = prev.created_by_name, prev.created_by_uuid
        else:
            var.created_by_name, var.created_by_uuid = writer

        def updated(m):
            """(updated_on, (name, uuid)) of the variable or a configuration value, from its meta m"""
            if prev is None and "updated_on" in m:
                return m["updated_on"], node_from_doc(m.get("updated_by"))
            return max(updated_ns, var.created_on), writer

        var.updated_on, (var.updated_by_name, var.updated_by_uuid) = updated(meta)
        if meta.get("per_configuration"):
            var.per_configuration = True
            var.value = None
            var.reset_value = None
            _SourceInfoCodec.set_columns(var, _SourceInfoCodec.columns_of(None))
            for c, cv in sorted(e.configs.items()):
                cm = cv["meta"]
                row = models.VariableValue(configuration=c, value=cv["value"], reset_value=cv["reset"])
                row.updated_on, (row.updated_by_name, row.updated_by_uuid) = updated(cm)
                row.source_name, row.source_uuid = node_from_doc(cm.get("source"))
                var.configuration_values.append(row)
        else:
            var.per_configuration = False
            var.value = e.value
            var.reset_value = e.reset
            var.source_name, var.source_uuid = node_from_doc(meta.get("source"))
        for p in meta.get("user_permissions", []):
            var.user_permissions.append(
                models.VariableUserPermission(username=p["username"], permission=p["permission"])
            )
        for p in meta.get("group_permissions", []):
            var.group_permissions.append(
                models.VariableGroupPermission(groupname=p["groupname"], permission=p["permission"])
            )
        tags = db._check_tags(meta.get("tags", []))
        db._apply_tags(var, [], tags, f"Variable {e.device},{e.name}")
        return var


def _node(d) -> dict:
    name, u = node_from_doc(d)
    return node_doc(name, u)


def _ns(dt_value) -> int:
    from ..storage import _datetime_ns

    return _datetime_ns(dt_value)


def _category_changes(session, row: models.TagCategory, meta: dict) -> List[str]:
    changes = []
    if row.source == USER_SOURCE:
        for k in ("doc", "color", "cardinality", "param_type"):
            if getattr(row, k) != meta.get(k) and not (k == "doc" and (row.doc or "") == (meta.get(k) or "")):
                changes.append(k)
        for k in ("open_names", "bundle_attribute"):
            if bool(getattr(row, k)) != bool(meta.get(k)):
                changes.append(k)
    else:
        for k in ("user_doc", "user_color"):
            if getattr(row, k) != meta.get(k):
                changes.append(k)
    for n, d in (meta.get("definitions") or {}).items():
        drow = session.get(models.TagDefinition, (row.category, n))
        if drow is None:
            if d.get("source") == USER_SOURCE:
                changes.append(f"tag {n}")
            continue
        if drow.source == USER_SOURCE:
            differs = (
                d.get("source") != USER_SOURCE
                or (drow.doc or "") != (d.get("doc") or "")
                or drow.color != d.get("color")
                or drow.param_type != d.get("param_type", "none")
            )
        else:
            differs = drow.user_doc != d.get("user_doc") or drow.user_color != d.get("user_color")
        if differs:
            changes.append(f"tag {n}")
    return changes


def _apply_category(session, meta: dict, now_ns: int):
    category = meta["category"]
    row = session.get(models.TagCategory, category)
    if meta["source"] == USER_SOURCE:
        if row is None:
            row = models.TagCategory(category=category, source=USER_SOURCE, created_on=meta.get("created_on") or now_ns)
            session.add(row)
        row.doc = meta.get("doc") or ""
        row.color = meta.get("color")
        row.cardinality = meta.get("cardinality", "many")
        row.open_names = bool(meta.get("open_names"))
        row.bundle_attribute = bool(meta.get("bundle_attribute"))
        row.param_type = meta.get("param_type", "none")
    elif row is not None:
        row.user_doc = meta.get("user_doc")
        row.user_color = meta.get("user_color")
    else:
        return
    for n, d in (meta.get("definitions") or {}).items():
        drow = session.get(models.TagDefinition, (category, n))
        if d.get("source") == USER_SOURCE:
            if drow is None:
                drow = models.TagDefinition(
                    category=category, name=n, source=USER_SOURCE, created_on=d.get("created_on") or now_ns
                )
                session.add(drow)
            if drow.source == USER_SOURCE:
                drow.doc = d.get("doc") or ""
                drow.color = d.get("color")
                drow.param_type = d.get("param_type", "none")
        elif drow is not None and drow.source != USER_SOURCE:
            drow.user_doc = d.get("user_doc")
            drow.user_color = d.get("user_color")


def _last_line(e) -> str:
    lines = [x for x in str(e).splitlines() if x.strip()]
    return lines[-1] if lines else type(e).__name__


def import_tree(
    db, codec: ValueCodec, tree: Dict[str, bytes], select, overwrite, prune, dry_run, set_current_configuration=False
) -> ImportResult:
    """Import a tree into db (a VariableStorageDB): plan, and unless dry_run (or not ok), apply"""
    res = ImportResult()
    res.dry_run = bool(dry_run)
    imp = TreeImporter(db, codec, tree)
    imp.read_root()
    imp.read_entries()
    # Decode what may be imported, before taking the lock (plugins can be slow)
    for e in imp.entries:
        if e.table == TABLE_VARIABLES:
            imp.decode(e)
    with db._lock:
        entries = imp.plan(list(select or []), bool(overwrite), bool(prune))
        res.entries = entries
        has_error = any(e.action == ERROR for e in entries)
        needs_overwrite = any(e.action == CHANGED for e in entries) and not overwrite
        res.ok = not has_error and not needs_overwrite
        if select and not entries:
            res.warnings.append("No entry of the tree matches the selection")
        if res.ok and not dry_run and any(e.action in (ADDED, CHANGED, DELETED) for e in entries):
            imp.apply(entries, set_current_configuration)
            res.applied = True
        elif res.ok and not dry_run and set_current_configuration:
            imp.apply(entries, set_current_configuration)
            res.applied = True
    return res
