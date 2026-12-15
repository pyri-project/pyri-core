"""Database trees: export (layout, formats, stability, consistency) and import (plan, selection, apply)"""

import json
import threading

import numpy as np
import pytest
import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC

from pyri.plugins import robdef as robdef_plugins
from pyri.plugins.database_value_format import (
    DatabaseValueFormatError,
    DatabaseValueFormatInfo,
    DatabaseValuePart,
    PyriDatabaseValueFormatPluginFactory,
)
from pyri.util import database_tree as dt
from pyri.util.variable_files import PartAssembler, make_part, new_file_info, split_parts
from pyri.util.variable_storage import new_variable_definition
from pyri.variable_storage.database_formats import BuiltinDatabaseValueFormats
from pyri.variable_storage.database_tree.service import DatabaseTreeService
from pyri.variable_storage.storage import VariableStorageDB

BUILTIN = (BuiltinDatabaseValueFormats(), "pyri-variable-storage", "0.5.0")


def make_db(extra_factories=(), url="sqlite:///:memory:"):
    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    db = VariableStorageDB(url, node=node)
    db.RRServiceObjectInit(None, "")
    db._VariableStorageDB__database_tree = DatabaseTreeService(db, factories=[BUILTIN, *extra_factories])
    return node, db


@pytest.fixture
def env():
    node, db = make_db()
    yield node, db
    db.close()
    node.Shutdown()


@pytest.fixture
def env2():
    node, db = make_db()
    yield node, db
    db.close()
    node.Shutdown()


def add(node, db, device, name, datatype, value, **kw):
    db.add_variable3(new_variable_definition(node, None, device, name, datatype, value, **kw), False)


def export(db, **options):
    tree, warnings = db._database_tree.export_tree(options)
    return tree, warnings


def do_import(db, tree, select=(), overwrite=False, prune=False, dry_run=False, **options):
    return db._database_tree.import_tree(tree, list(select), overwrite, prune, dry_run, options)


def actions(res):
    return {(e.table, e.device, e.name): e.action for e in res.entries}


def meta(tree, path):
    return json.loads(tree[path])


def add_tag_category(node, db, category, open_names=True):
    c = node.NewStructure("tech.pyri.variable_storage.TagCategory")
    c.category = category
    c.doc = f"{category} doc"
    c.color = "#112233"
    c.cardinality = "many"
    c.open_names = open_names
    c.bundle_attribute = False
    c.param_type = "none"
    c.source = ""
    c.extended = {}
    db.add_tag_category(c)


def populate(node, db):
    add(node, db, "globals", "x", "double", np.array([1.5]))
    add(node, db, "globals", "short_array", "double[]", np.arange(128, dtype=np.float64))
    add(node, db, "globals", "long_array", "double[]", np.arange(129, dtype=np.float64))
    add(node, db, "globals", "msg", "string", "hello\r\nworld")
    add(
        node,
        db,
        "globals",
        "with_reset",
        "int32",
        np.array([5], dtype=np.int32),
        reset_value=np.array([1], dtype=np.int32),
    )
    add(node, db, "procedure", "pick", "string", "def pick():\n    pass\n", tags=["procedure:pyri"])
    add(node, db, "procedure", "place", "string", '{"blocks": {}}', tags=["procedure:blockly"])
    add(node, db, "user_module", "helpers", "string", "X = 1\n", tags=["user_module:python"])
    add(node, db, "globals", "tmp", "double", np.array([2.0]), persistence="temporary")
    db.add_configuration("sim", "The simulator")
    add(node, db, "globals", "speed", "double", np.array([0.5]), per_configuration=True)
    db.setf_variable_value_for_configuration("globals", "speed", "sim", RR.VarValue(np.array([0.25]), "double"))
    add_tag_category(node, db, "station")
    db.update_variable_tags("globals", "x", [], ["station:cell1"])


# --- Export


def test_layout(env):
    node, db = env
    populate(node, db)
    tree, warnings = export(db)
    assert warnings == []
    paths = set(tree)
    assert {
        "pyri_database.json",
        ".gitattributes",
        "variables/globals/x.meta.json",
        "variables/globals/x.json",
        "variables/globals/msg.txt",
        "variables/procedure/pick.py",
        "variables/procedure/place.blockly.json",
        "variables/user_module/helpers.py",
        "variables/globals/with_reset.json",
        "variables/globals/with_reset.reset.json",
        "variables/globals/speed.config.default.json",
        "variables/globals/speed.config.sim.json",
        "configurations/default.meta.json",
        "configurations/sim.meta.json",
        "tag_categories/station.meta.json",
    } <= paths
    # No folders for the child tables, no temporary variables, no plugin tag categories without user edits
    assert not any(p.startswith(("variable_values/", "tag_definitions/")) for p in paths)
    assert "variables/globals/tmp.meta.json" not in paths
    assert not any(p.startswith("tag_categories/procedure") for p in paths)
    # Exact strings
    assert tree["variables/globals/msg.txt"] == b"hello\r\nworld"
    assert tree["variables/procedure/pick.py"] == b"def pick():\n    pass\n"
    # Child rows in the parent's meta
    m = meta(tree, "variables/globals/x.meta.json")
    assert m["tags"] == ["station:cell1"]
    assert m["payload"] == {"plugin": "pyri-variable-storage", "format": "rr-json", "files": {"main": "x.json"}}
    s = meta(tree, "variables/globals/speed.meta.json")
    assert sorted(s["configurations"]) == ["default", "sim"]
    assert "payload" not in s
    assert s["configurations"]["sim"]["payload"]["files"] == {"main": "speed.config.sim.json"}
    r = meta(tree, "variables/globals/with_reset.meta.json")
    assert r["payload"]["reset"]["files"] == {"main": "with_reset.reset.json"}
    assert "reset" not in m["payload"]
    root = meta(tree, "pyri_database.json")
    assert root["format"] == "pyri-database-tree" and root["current_configuration"] == "default"
    assert root["options"] == {
        "include_temporary": False,
        "include_timestamps": False,
        "b64_threshold": 128,
        "lfs": False,
    }
    # No timestamps by default (git's history has them), and no empty source
    for k in ("updated_on", "updated_by", "created_by", "source"):
        assert k not in m and k not in s["configurations"]["sim"]
    assert isinstance(m["created_on"], int)
    assert root["plugins"] == [
        {
            "plugin": "pyri-variable-storage",
            "package": "pyri-variable-storage",
            "version": "0.5.0",
            "formats": ["blockly-json", "python", "rr-json", "text"],
        }
    ]
    # One value per line (indent 0)
    assert b"\n1.5\n" in tree["variables/globals/x.json"] or b"1.5\n" in tree["variables/globals/x.json"]
    assert all(not line.startswith(b" ") for line in tree["variables/globals/x.meta.json"].splitlines())


def test_b64_threshold(env):
    node, db = env
    populate(node, db)
    tree, _ = export(db)
    short = tree["variables/globals/short_array.json"].decode()
    long = tree["variables/globals/long_array.json"].decode()
    assert "$b64value" not in short and "\n127.0\n" in short
    assert "$b64value" in long
    tree2, _ = export(db, b64_threshold=-1)
    assert "$b64value" not in tree2["variables/globals/long_array.json"].decode()
    assert meta(tree2, "pyri_database.json")["options"]["b64_threshold"] == -1


def test_include_temporary(env):
    node, db = env
    populate(node, db)
    tree, _ = export(db, include_temporary=True)
    assert "variables/globals/tmp.meta.json" in tree


def test_export_is_stable(env, tmp_path):
    node, db = env
    populate(node, db)
    tree1, _ = export(db)
    tree2, _ = export(db)
    assert tree1 == tree2
    r = dt.sync_folder(tmp_path, tree1)
    assert r.added and not r.changed and not r.deleted
    (tmp_path / "README.md").write_text("mine")
    assert dt.sync_folder(tmp_path, tree2).count == 0
    db.delete_variable("globals", "msg")
    r = dt.sync_folder(tmp_path, export(db)[0])
    assert r.deleted == ["variables/globals/msg.meta.json", "variables/globals/msg.txt"]
    assert (tmp_path / "README.md").read_text() == "mine"
    assert dt.read_folder(tmp_path) == export(db)[0]


def test_file_names(env):
    node, db = env
    add(node, db, "my dev/1", "x", "double", np.array([1.0]))
    add(node, db, "globals", "pose", "double", np.array([1.0]))
    add(node, db, "globals", "Pose", "double", np.array([2.0]))
    add(node, db, "Globals", "y", "double", np.array([3.0]))
    tree, _ = export(db)
    assert "variables/my%20dev%2F1/x.meta.json" in tree
    pose = [
        p
        for p in tree
        if p.startswith("variables/globals/")
        and p.lower().startswith("variables/globals/pose")
        and p.endswith(".meta.json")
    ]
    assert len(pose) == 2
    assert len({p.lower() for p in pose}) == 2
    assert any("~" in p for p in pose)
    dirs = {p.split("/")[1] for p in tree if p.startswith("variables/")}
    assert len({d.lower() for d in dirs}) == len(dirs)
    for p in pose:
        m = meta(tree, p)
        assert m["name"] in ("pose", "Pose")
    assert dt.unescape_name("my%20dev%2F1") == "my dev/1"


class PartsFormats(PyriDatabaseValueFormatPluginFactory):
    """Writes a double[] as two parts; or, in lossy mode, drops values; or names a bad part"""

    def __init__(self, mode="ok"):
        self.mode = mode

    def get_plugin_name(self):
        return "test-parts"

    def get_formats(self):
        return [DatabaseValueFormatInfo("two-parts", "Two parts", [".bin"], binary=True)]

    def select_format(self, datatype, tags):
        return ("two-parts", 50) if datatype == "double[]" else None

    def export_value(self, format, ctx, datatype, tags, value):
        a = np.asarray(value, dtype=np.float64)
        if self.mode == "bad-name":
            return {"main": DatabaseValuePart(a.tobytes(), ".bin", True), "Bad": DatabaseValuePart(b"", ".txt")}
        if self.mode == "lossy":
            a = a[:1]
        return {
            "main": DatabaseValuePart(a.tobytes(), ".bin", True),
            "extra": DatabaseValuePart(f"{len(a)}\n".encode(), ".txt"),
        }

    def import_value(self, format, ctx, parts, datatype):
        n = int(parts["extra"].decode())
        a = np.frombuffer(parts["main"], dtype=np.float64)
        if len(a) != n:
            raise DatabaseValueFormatError("count mismatch")
        return a.copy()


def test_multi_part_plugin(env2):
    node, db = make_db([(PartsFormats(), "test-pkg", "1.0")])
    try:
        add(node, db, "globals", "a", "double[]", np.array([1.0, 2.0, 3.0]))
        tree, warnings = export(db)
        assert warnings == []
        m = meta(tree, "variables/globals/a.meta.json")
        assert m["payload"] == {
            "plugin": "test-parts",
            "format": "two-parts",
            "files": {"main": "a.bin", "extra": "a.extra.txt"},
        }
        assert tree["variables/globals/a.extra.txt"] == b"3\n"
        assert "*.bin binary" in tree[".gitattributes"].decode()
        root = meta(tree, "pyri_database.json")
        assert {"plugin": "test-parts", "package": "test-pkg", "version": "1.0", "formats": ["two-parts"]} in root[
            "plugins"
        ]
        # Round trip into another database with the plugin
        node2, db2 = make_db([(PartsFormats(), "test-pkg", "1.0")])
        try:
            res = do_import(db2, tree)
            assert res.ok and res.applied
            assert list(db2.getf_variable_value("globals", "a").data) == [1.0, 2.0, 3.0]
            # A missing part file is an error for the entry
            broken = dict(tree)
            del broken["variables/globals/a.extra.txt"]
            db2.delete_variable("globals", "a")
            res = do_import(db2, broken)
            assert not res.ok and actions(res)[("variables", "globals", "a")] == "error"
            assert "a.extra.txt is missing" in next(e.message for e in res.entries if e.name == "a")
        finally:
            db2.close()
            node2.Shutdown()
        # Without the plugin: an error that names the package
        node3, db3 = make_db()
        try:
            res = do_import(db3, tree)
            assert not res.ok
            msg = next(e.message for e in res.entries if e.name == "a")
            assert "test-pkg 1.0" in msg
        finally:
            db3.close()
            node3.Shutdown()
    finally:
        db.close()
        node.Shutdown()


@pytest.mark.parametrize("mode", ["lossy", "bad-name"])
def test_fallback_when_not_exact(env2, mode):
    node, db = make_db([(PartsFormats(mode), "test-pkg", "1.0")])
    try:
        add(node, db, "globals", "a", "double[]", np.array([1.0, 2.0, 3.0]))
        tree, warnings = export(db)
        m = meta(tree, "variables/globals/a.meta.json")
        assert m["payload"]["format"] == "rr-json"
        assert len(warnings) == 1 and "using rr-json" in warnings[0]
        assert not any(p.endswith(".bin") for p in tree)
    finally:
        db.close()
        node.Shutdown()


def test_consistent_snapshot(tmp_path):
    # A database file, as the service uses, shared by the threads
    node, db = make_db(url=f"sqlite:///{tmp_path / 'db.sqlite'}?check_same_thread=False")
    add(node, db, "globals", "a", "int32", np.array([0], dtype=np.int32))
    add(node, db, "globals", "b", "int32", np.array([0], dtype=np.int32))
    stop = threading.Event()

    def writer():
        i = 0
        while not stop.is_set():
            i += 1
            db.add_variables(
                [
                    new_variable_definition(node, None, "globals", n, "int32", np.array([i], dtype=np.int32))
                    for n in ("a", "b")
                ],
                True,
            )

    t = threading.Thread(target=writer)
    t.start()
    try:
        seen = set()
        for _ in range(15):
            tree, _ = export(db)
            a = tree["variables/globals/a.json"]
            b = tree["variables/globals/b.json"]
            assert a == b
            seen.add(a)
    finally:
        stop.set()
        t.join()
        db.close()
        node.Shutdown()
    assert len(seen) > 1


def test_zip_round_trip(env):
    node, db = env
    populate(node, db)
    tree, _ = export(db)
    assert dt.read_zip(dt.zip_bytes(tree)) == tree
    assert dt.zip_bytes(tree) == dt.zip_bytes(dict(reversed(list(tree.items()))))


def test_export_parts(env):
    node, db = env
    populate(node, db)
    g = db.export_database_tree({"b64_threshold": RR.VarValue(np.array([64], dtype=np.int32), "int32")})
    asm = PartAssembler()
    try:
        while True:
            asm.add(g.Next())
    except RR.StopIterationException:
        pass
    assert asm.info.format == "pyri-database-tree"
    assert asm.info.extended["warnings"].data == []
    tree = dt.read_zip(asm.bytes())
    assert meta(tree, "pyri_database.json")["options"]["b64_threshold"] == 64


# --- Import


def tree_without_db_ids(tree):
    out = dict(tree)
    root = meta(out, "pyri_database.json")
    root.pop("database")
    out["pyri_database.json"] = json.dumps(root).encode()
    return out


def test_restore_into_empty_database(env, env2):
    node, db = env
    populate(node, db)
    tree, _ = export(db)
    node2, db2 = env2
    res = do_import(db2, tree)
    assert res.ok and res.applied, [(e.path, e.message) for e in res.entries if e.action == "error"]
    a = actions(res)
    assert a[("variables", "globals", "x")] == "added"
    assert a[("configurations", "", "default")] == "unchanged"
    assert a[("configurations", "", "sim")] == "added"
    assert a[("tag_categories", "", "station")] == "added"
    tree2, _ = export(db2)
    # Everything the same, but the new database's own identity and its default configuration's creation time
    for p in set(tree) | set(tree2):
        if p in ("pyri_database.json", "configurations/default.meta.json"):
            continue
        assert tree.get(p) == tree2.get(p), p
    assert tree_without_db_ids(tree)["pyri_database.json"] == tree_without_db_ids(tree2)["pyri_database.json"]
    assert db2.getf_variable_info("globals", "x").uid == db.getf_variable_info("globals", "x").uid
    # The values, as the service reads them
    assert db2.getf_variable_value("globals", "msg").data == "hello\r\nworld"
    assert db2.getf_variable_value_for_configuration("globals", "speed", "sim").data[0] == 0.25
    assert db2.getf_variable_reset_value("globals", "with_reset").data[0] == 1


def test_restore_with_timestamps_is_exact(env, env2):
    """include_timestamps: the tree has updated_on/by and created_by, and a restore keeps them"""
    node, db = env
    populate(node, db)
    tree, _ = export(db, include_timestamps=True)
    x = meta(tree, "variables/globals/x.meta.json")
    assert {"updated_on", "updated_by", "created_by"} <= set(x)
    assert {"updated_on", "updated_by"} <= set(meta(tree, "variables/globals/speed.meta.json")["configurations"]["sim"])
    node2, db2 = env2
    res = do_import(db2, tree)
    assert res.ok and res.applied
    tree2, _ = export(db2, include_timestamps=True)
    for p in tree:
        if p.startswith("variables/"):
            assert tree[p] == tree2[p], p


def test_restore_without_timestamps(env, env2):
    """A tree without timestamps (and not from git): the added variables were updated now, by the importer. A
    changed variable keeps its created_by"""
    node, db = env
    populate(node, db)
    tree, _ = export(db)
    before = meta(export(db, include_timestamps=True)[0], "variables/globals/x.meta.json")
    node2, db2 = env2
    res = do_import(db2, tree)
    assert res.ok and res.applied
    x = meta(export(db2, include_timestamps=True)[0], "variables/globals/x.meta.json")
    assert x["created_on"] == before["created_on"]
    assert x["updated_on"] > before["updated_on"]
    assert x["created_by"] == x["updated_by"] != before["updated_by"]
    cfg = meta(export(db2, include_timestamps=True)[0], "variables/globals/speed.meta.json")["configurations"]["sim"]
    assert cfg["updated_by"] == x["updated_by"]

    db.setf_variable_value("globals", "x", RR.VarValue(np.array([9.0]), "double"))
    res = do_import(db, tree, select=["globals/x"], overwrite=True)
    assert res.ok and res.applied
    after = meta(export(db, include_timestamps=True)[0], "variables/globals/x.meta.json")
    assert after["created_by"] == before["created_by"] and after["created_on"] == before["created_on"]
    assert after["updated_on"] > before["updated_on"]


def test_import_again_is_unchanged(env):
    node, db = env
    populate(node, db)
    tree, _ = export(db)
    res = do_import(db, tree)
    assert res.ok and not res.applied
    assert set(actions(res).values()) == {"unchanged"}


def test_changed_needs_overwrite(env):
    node, db = env
    populate(node, db)
    tree, _ = export(db)
    before = db.getf_variable_info("globals", "x")
    db.setf_variable_value("globals", "x", RR.VarValue(np.array([9.0]), "double"))
    db.update_variable_tags("globals", "x", ["station:cell1"], [])
    res = do_import(db, tree)
    assert not res.ok and not res.applied
    e = next(e for e in res.entries if e.name == "x")
    assert e.action == "changed"
    assert "value" in e.message and "tags" in e.message and "overwrite" in e.message
    assert db.getf_variable_value("globals", "x").data[0] == 9.0
    changes = db.getf_variable_changes("")
    res = do_import(db, tree, overwrite=True)
    assert res.ok and res.applied
    assert db.getf_variable_value("globals", "x").data[0] == 1.5
    after = db.getf_variable_info("globals", "x")
    assert after.uid == before.uid
    assert after.tags == ["station:cell1"]
    # A changed variable is a new change: updated_on later than before
    assert (after.updated_on[0]["seconds"], after.updated_on[0]["nanoseconds"]) > (
        before.updated_on[0]["seconds"],
        before.updated_on[0]["nanoseconds"],
    )
    got = changes.Next()
    names = [(c.name, c.change_type) for c in got.changes]
    assert ("x", db._variable_change_type["value"]) in names


def test_dry_run_changes_nothing(env, env2):
    node, db = env
    populate(node, db)
    tree, _ = export(db)
    node2, db2 = env2
    res = do_import(db2, tree, dry_run=True)
    assert res.ok and res.dry_run and not res.applied
    assert db2.getf_variable_names("globals") == []
    assert [c.name for c in db2.getf_configurations()] == ["default"]


def test_select(env, env2):
    node, db = env
    populate(node, db)
    tree, _ = export(db)
    node2, db2 = env2
    res = do_import(db2, tree, select=["variables/procedure/", "globals/speed"])
    assert res.ok and res.applied
    a = actions(res)
    assert set(k[1:] for k in a if k[0] == "variables") == {
        ("procedure", "pick"),
        ("procedure", "place"),
        ("globals", "speed"),
    }
    # speed needs the sim configuration: imported with it
    assert a[("configurations", "", "sim")] == "added"
    assert "needed by globals,speed" in next(e.message for e in res.entries if e.name == "sim")
    assert db2.getf_variable_names("globals") == ["speed"]
    # x needs the user tag category station
    res = do_import(db2, tree, select=["variables/*/x.meta.json"])
    assert res.ok and actions(res)[("tag_categories", "", "station")] == "added"
    assert db2.getf_variable_tags("globals", "x") == ["station:cell1"]


def test_prune(env):
    node, db = env
    populate(node, db)
    tree, _ = export(db)
    add(node, db, "globals", "extra", "double", np.array([1.0]))
    add(node, db, "procedure", "extra_proc", "string", "def extra_proc():\n    pass\n", tags=["procedure:pyri"])
    res = do_import(db, tree, select=["variables/procedure/"], prune=True)
    assert res.ok and res.applied
    assert actions(res)[("variables", "procedure", "extra_proc")] == "deleted"
    assert ("variables", "globals", "extra") not in actions(res)
    assert "extra_proc" not in db.getf_variable_names("procedure")
    assert "extra" in db.getf_variable_names("globals")
    # Temporary variables are kept: the tree doesn't have them
    assert "tmp" in db.getf_variable_names("globals")


def test_uid_conflict(env, env2):
    node, db = env
    add(node, db, "globals", "x", "double", np.array([1.0]))
    tree, _ = export(db)
    uid = db.getf_variable_info("globals", "x").uid
    node2, db2 = env2
    db2.add_variable3(
        new_variable_definition(node2, None, "globals", "other", "double", np.array([1.0]), uid=uid), False
    )
    res = do_import(db2, tree)
    assert not res.ok
    assert "belongs to variable globals,other" in next(e.message for e in res.entries if e.name == "x")


def test_undefined_tag(env, env2):
    node, db = env
    add_tag_category(node, db, "station")
    add(node, db, "globals", "x", "double", np.array([1.0]), tags=["station:a"])
    tree, _ = export(db)
    del tree["tag_categories/station.meta.json"]
    node2, db2 = env2
    res = do_import(db2, tree)
    assert not res.ok
    assert "station:a isn't defined" in next(e.message for e in res.entries if e.name == "x")


def test_import_parts_and_errors(env, env2):
    node, db = env
    populate(node, db)
    tree, _ = export(db)
    data = dt.zip_bytes(tree)
    node2, db2 = env2
    g = db2.import_database_tree([], False, False, False, {})
    res = None
    for off, c in split_parts(data, 4000):
        info = (
            new_file_info(node2, None, "t.zip", "pyri-database-tree", "application/zip", len(data))
            if off == 0
            else None
        )
        res = g.Next(make_part(node2, None, off, c, info))
        if off + len(c) < len(data):
            assert not res.complete
    assert res.complete and res.ok and res.applied
    assert {e.action for e in res.entries} <= {"added", "unchanged"}
    # A newer tree format is refused
    root = meta(tree, "pyri_database.json")
    root["format_version"] = 99
    bad = dict(tree, **{"pyri_database.json": dt.dumps(root)})
    with pytest.raises(RR.InvalidArgumentException, match="newer format"):
        do_import(db2, bad)
    # Paths that escape the tree
    with pytest.raises(dt.DatabaseTreeError):
        dt.check_path("variables/../../x")


def test_selected():
    assert dt.selected("variables/globals/x.meta.json", "globals", "x", [])
    assert dt.selected("variables/globals/x.meta.json", "globals", "x", ["variables/globals"])
    assert dt.selected("variables/globals/x.meta.json", "globals", "x", ["globals/x"])
    assert dt.selected("variables/globals/x.meta.json", "globals", "x", ["globals/"])
    assert dt.selected("variables/globals/x.meta.json", "globals", "x", ["variables/*/x.meta.json"])
    assert not dt.selected("variables/globals/x.meta.json", "globals", "x", ["globals/y"])
    assert not dt.selected("variables/globals/xy.meta.json", "globals", "xy", ["variables/globals/x"])
    assert dt.selected("configurations/sim.meta.json", None, "sim", ["configurations/"])


def minimal_tree():
    """A tree as another tool might write it: only the fields an import needs"""
    j = lambda d: json.dumps(d).encode()  # noqa: E731
    return {
        "pyri_database.json": j({"format": "pyri-database-tree", "format_version": 1}),
        "variables/procedure/pick.meta.json": j(
            {
                "name": "pick",
                "device": "procedure",
                "datatype": "string",
                "tags": ["procedure:pyri"],
                "payload": {"format": "python", "files": {"main": "pick.py"}},
            }
        ),
        "variables/procedure/pick.py": b"def pick():\n    pass\n",
        "variables/globals/target.meta.json": j(
            {
                "name": "target",
                "device": "globals",
                "datatype": "double[]",
                "tags": ["station:cell1"],
                "payload": {"format": "rr-json", "files": {"main": "target.json"}},
            }
        ),
        "variables/globals/target.json": j({"$type": "double[]", "$value": [0.5, 1.5]}),
        "tag_categories/station.meta.json": j({"category": "station", "open_names": True}),
        "configurations/sim.meta.json": j({"name": "sim"}),
    }


def test_minimal_tree(env, env2):
    node, db = env
    res = do_import(db, minimal_tree())
    assert res.ok, [(e.path, e.message) for e in res.entries]
    m = db._meta("globals", "target")
    assert list(db.getf_variable_value("globals", "target").data) == [0.5, 1.5]
    assert db.getf_variable_value("procedure", "pick").data == "def pick():\n    pass\n"
    assert len(m.uid) == 16
    assert db._find_variable("globals", "target").created_on > 0
    info = db.getf_variable_info("globals", "target")
    assert "station:cell1" in list(info.tags)
    assert db._find_configuration("sim") is not None
    # Importing it again is unchanged: the uid and the defaults match the database's
    res = do_import(db, minimal_tree())
    assert set(actions(res).values()) == {"unchanged"}, [(e.path, e.action, e.message) for e in res.entries]
    # Its full export imports into another database
    tree, _ = export(db)
    res = do_import(env2[1], tree)
    assert res.ok
    assert env2[1]._meta("globals", "target").uid == m.uid


@pytest.mark.parametrize("include_timestamps", [False, True])
def test_schemas(env, include_timestamps):
    """Exported trees, and a minimal one, follow the JSON Schemas in pyri-common"""
    jsonschema = pytest.importorskip("jsonschema")
    node, db = env
    populate(node, db)
    tree, _ = export(db, include_timestamps=include_timestamps)
    for t in (tree, minimal_tree()):
        kinds = set()
        for path, data in t.items():
            kind = dt.schema_kind(path)
            if kind is not None:
                kinds.add(kind)
                jsonschema.validate(json.loads(data), dt.schema(kind))
        assert kinds >= {"root", "variable", "configuration", "tag_category"}
    for kind in dt.SCHEMA_KINDS:
        jsonschema.Draft202012Validator.check_schema(dt.schema(kind))
    # A schema catches what the importer refuses
    bad = json.loads(tree["variables/globals/x.meta.json"])
    bad["persistence"] = "forever"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, dt.schema("variable"))
    del bad["persistence"], bad["payload"]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, dt.schema("variable"))
