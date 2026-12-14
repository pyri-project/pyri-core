"""export_variables and import_variables: the file formats, the import rules, and the parts protocol"""

import json

import numpy as np
import pytest
import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC

from pyri.plugins import robdef as robdef_plugins
from pyri.plugins.variable_format import (
    ImportedVariable,
    PyriVariableFormatPluginFactory,
    VariableFormatInfo,
)
from pyri.util.variable_files import (
    PartAssembler,
    import_options,
    make_part,
    new_file_info,
    result_flags,
    split_parts,
)
from pyri.util.variable_storage import new_variable_definition
from pyri.variable_storage import exchange as exchange_mod
from pyri.variable_storage.storage import VariableStorageDB

DEV = "globals"


@pytest.fixture
def env():
    # A node of its own, so nothing falls back to RobotRaconteurNode.s
    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    db = VariableStorageDB("sqlite:///:memory:", node=node)
    db.RRServiceObjectInit(None, "")
    yield node, db
    db.close()
    node.Shutdown()


def add(node, db, name, datatype, value, **kw):
    db.add_variable3(new_variable_definition(node, None, DEV, name, datatype, value, **kw), False)


def export(db, names, fmt, options=None):
    g = db.export_variables(DEV, names, fmt, options or {})
    asm = PartAssembler()
    try:
        while True:
            asm.add(g.Next())
    except RR.StopIterationException:
        pass
    return asm.bytes(), asm.info


def do_import(
    node,
    db,
    data,
    filename,
    name="",
    datatype="",
    select=(),
    overwrite=False,
    dry_run=False,
    fmt="",
    chunk=1000,
    options=None,
):
    g = db.import_variables(DEV, name, datatype, list(select), overwrite, dry_run, options or {})
    res = None
    for off, c in split_parts(data, chunk):
        info = new_file_info(node, None, filename, fmt, "", len(data)) if off == 0 else None
        res = g.Next(make_part(node, None, off, c, info))
    g.Close()
    return res


def value(db, name):
    return db.getf_variable_value(DEV, name).data


def actions(res):
    return {i.name: i.action for i in res.items}


# --- Formats


def test_formats(env):
    _, db = env
    all_formats = {f.format: f for f in db.getf_variable_formats([])}
    assert {"rr-json", "rr-json-b64", "txt", "csv"} <= set(all_formats)
    assert all_formats["csv"].needs_datatype and not all_formats["csv"].multiple
    assert "double[*]" in all_formats["csv"].import_datatypes
    assert {f.format for f in db.getf_variable_formats(["string"])} >= {"txt", "rr-json"}
    assert "csv" not in {f.format for f in db.getf_variable_formats(["string"])}
    # Several variables: only formats that hold several
    assert {f.format for f in db.getf_variable_formats(["double", "double"])} == {"rr-json", "rr-json-b64"}
    assert "csv" not in {f.format for f in db.getf_variable_formats(["com.robotraconteur.geometry.Pose"])}


# --- JSON round trips

VALUES = [
    ("d", "double", np.array([1.5])),
    ("tiny", "double", np.array([1e-300])),
    ("third", "double[]", np.array([1 / 3, 2 / 3, np.nan, np.inf, -np.inf])),
    ("sg", "single", np.array([0.1], dtype=np.float32)),
    ("big", "int64[]", np.array([2**62 + 1, -(2**63)], dtype=np.int64)),
    ("ubig", "uint64", np.array([2**64 - 1], dtype=np.uint64)),
    ("u8", "uint8[]", np.arange(10, dtype=np.uint8)),
    ("flag", "bool", np.array([True])),
    ("text", "string", "line1\nline2 é"),
    ("mat", "double[*]", np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])),
]


@pytest.mark.parametrize("fmt", ["rr-json", "rr-json-b64"])
def test_json_roundtrip(env, fmt):
    node, db = env
    for name, dt, v in VALUES:
        add(node, db, name, dt, v, doc=f"doc of {name}")
    pose = np.zeros((1,), dtype=node.GetNamedArrayDType("com.robotraconteur.geometry.Pose"))
    pose[0]["orientation"]["w"] = 1
    pose[0]["position"]["x"] = 0.25
    add(node, db, "pose", "com.robotraconteur.geometry.Pose", pose)
    names = [n for n, _, _ in VALUES] + ["pose"]
    data, info = export(db, [], fmt)
    assert info.filename == "globals.json" and info.format == fmt
    doc = json.loads(data)
    assert doc["$type"] == "varvalue{string}" and doc["$pyri-export"]["device"] == DEV
    # Each item has the variable's own datatype, not the varvalue's
    assert doc["$value"]["d"]["$type"] == "double"
    assert doc["$value"]["d"]["$pyri-variable"]["doc"] == "doc of d"
    assert "uid" not in doc["$value"]["d"]["$pyri-variable"]
    if fmt == "rr-json-b64":
        assert "$b64value" in doc["$value"]["third"]

    for n in names:
        db.delete_variable(DEV, n)
    res = do_import(node, db, data, "globals.json", chunk=97)
    assert res.ok and res.complete, [(i.name, i.message) for i in res.items]
    assert set(actions(res).values()) == {"add"}
    for name, dt, v in VALUES:
        assert db.getf_variable_info(DEV, name).datatype == dt
        assert db.getf_variable_info(DEV, name).doc == f"doc of {name}"
        got = value(db, name)
        if dt == "string":
            assert got == v
        else:
            np.testing.assert_array_equal(np.asarray(got), v)
            assert np.asarray(got).dtype == v.dtype
    p = value(db, "pose")
    assert p[0]["position"]["x"] == 0.25 and p[0]["orientation"]["w"] == 1


def test_single_variable_file(env):
    node, db = env
    add(node, db, "x", "double[]", np.array([1.0, 2.0]), doc="xx")
    data, info = export(db, ["x"], "rr-json")
    assert info.filename == "x.json"
    doc = json.loads(data)
    assert doc["$type"] == "double[]" and doc["$pyri-variable"]["name"] == "x"
    assert doc["$value"] == [1.0, 2.0]
    # The file's name, or the one given
    res = do_import(node, db, data, "whatever.json")
    assert actions(res) == {"x": "skip"}
    res = do_import(node, db, data, "whatever.json", name="x2")
    assert res.ok and actions(res) == {"x2": "add"}
    np.testing.assert_array_equal(value(db, "x2"), [1.0, 2.0])
    assert db.getf_variable_info(DEV, "x2").doc == "xx"


def test_plain_rr_json_document(env):
    # A value document from any Robot Raconteur JSON writer: the name from the file name
    node, db = env
    doc = {"$type": "int32[]", "$value": [1, 2, 3]}
    res = do_import(node, db, json.dumps(doc).encode(), "my-values.json")
    assert res.ok and actions(res) == {"my_values": "add"}
    np.testing.assert_array_equal(value(db, "my_values"), [1, 2, 3])
    # Unknown $ metadata is ignored
    doc = {"$type": "double", "$value": 2.5, "$other-tool": {"a": 1}}
    res = do_import(node, db, json.dumps(doc).encode(), "v.json")
    assert res.ok and value(db, "v")[0] == 2.5


def test_map_from_elsewhere(env):
    # A varvalue{string} without $pyri-export: one variable per entry, or (split False) one variable
    node, db = env
    doc = {
        "$type": "varvalue{string}",
        "$value": {"a": {"$type": "double", "$value": 1.5}, "b": {"$type": "string", "$value": "x"}},
    }
    data = json.dumps(doc).encode()
    res = do_import(node, db, data, "m.json", dry_run=True)
    assert res.ok and actions(res) == {"a": "add", "b": "add"}
    assert result_flags(res) == {"map": True, "metadata": False}
    res = do_import(node, db, data, "m.json", options=import_options(split=False))
    assert res.ok and actions(res) == {"m": "add"}
    assert db.getf_variable_info(DEV, "m").datatype == "varvalue{string}"
    assert value(db, "m")["b"].data == "x"
    # A PyRI export isn't a map from elsewhere
    add(node, db, "e1", "double", np.array([1.0]))
    add(node, db, "e2", "double", np.array([2.0]))
    exported, _ = export(db, ["e1", "e2"], "rr-json")
    res = do_import(node, db, exported, "e.json", dry_run=True, overwrite=True)
    assert result_flags(res) == {"metadata": True}


def test_json_parsed_as_the_codec_does(env):
    # As robotraconteur_json.loads: duplicate properties are refused, deep nesting is an error, and decimals are
    # rounded once, straight to single (through a double, this value would round to 1.0)
    node, db = env
    res = do_import(node, db, b'{"$type": "double", "$value": 1.0, "$value": 2.0}', "dup.json")
    assert not res.ok and "twice" in res.items[0].message
    deep = b'{"$type": "string", "$value": "x", "$other": ' + b"[" * 5000 + b"]" * 5000 + b"}"
    res = do_import(node, db, deep, "deep.json")
    assert not res.ok and "nested" in res.items[0].message
    v = "1.000000059604644776257986737988403547205962240695953369140625"
    res = do_import(node, db, ('{"$type": "single", "$value": ' + v + "}").encode(), "s1.json")
    assert res.ok, res.items[0].message
    assert value(db, "s1")[0] == np.float32(1 + 2**-23)
    res = do_import(node, db, v.encode(), "s2.json", datatype="single")
    assert res.ok and value(db, "s2")[0] == np.float32(1 + 2**-23)
    # -0 is negative zero for a double, and not an integer; NaN and Infinity tokens are not JSON
    res = do_import(node, db, b'{"$type": "double[]", "$value": [-0, 1]}', "nz.json")
    assert res.ok, res.items[0].message
    assert np.signbit(value(db, "nz")[0])
    res = do_import(node, db, b'{"$type": "int32", "$value": -0}', "iz.json")
    assert not res.ok and "-0" in res.items[0].message
    res = do_import(node, db, b'{"$type": "double", "$value": NaN}', "nan.json")
    assert not res.ok and "not JSON" in res.items[0].message


def test_plain_json_needs_datatype(env):
    node, db = env
    res = do_import(node, db, b"[1, 2, 3]", "p.json", dry_run=True)
    assert not res.ok and result_flags(res).get("needs_datatype") is True
    res = do_import(node, db, b"[1, 2, 3]", "p.json", datatype="int32[]")
    assert res.ok and actions(res) == {"p": "add"}
    np.testing.assert_array_equal(value(db, "p"), [1, 2, 3])
    res = do_import(node, db, b"2.5", "s.json", datatype="double")
    assert res.ok and value(db, "s")[0] == 2.5
    # Nested lists are a multidimensional array, row by row
    res = do_import(node, db, b"[[1, 2, 3], [4, 5, 6]]", "md.json", datatype="double[*]")
    assert res.ok, res.items[0].message
    np.testing.assert_array_equal(value(db, "md"), [[1, 2, 3], [4, 5, 6]])
    res = do_import(node, db, b"[[1, 2], [3]]", "bad.json", datatype="double[*]")
    assert not res.ok and "rectangular" in res.items[0].message
    res = do_import(node, db, b'"hello"', "h.json", datatype="string")
    assert res.ok and value(db, "h") == "hello"


def test_metadata_options(env):
    node, db = env
    doc = {"$type": "double", "$value": 1.0}
    opts = import_options(doc="from a test", tags=[], persistence="persistent", default_protection="read_only")
    res = do_import(node, db, json.dumps(doc).encode(), "md1.json", options=opts)
    assert res.ok and result_flags(res)["metadata"] is False
    info = db.getf_variable_info(DEV, "md1")
    assert info.doc == "from a test" and int(info.persistence) == 2 and int(info.default_protection) == 1
    # They replace the file's metadata too
    doc = {"$type": "double", "$pyri-variable": {"doc": "file doc", "persistence": "temporary"}, "$value": 1.0}
    res = do_import(node, db, json.dumps(doc).encode(), "md2.json", options=import_options(doc="mine"))
    assert res.ok and result_flags(res)["metadata"] is True
    info = db.getf_variable_info(DEV, "md2")
    assert info.doc == "mine" and int(info.persistence) == 0
    # Undefined tags are left out, as from a file
    res = do_import(node, db, json.dumps(doc).encode(), "md3.json", options=import_options(tags=["nope:x"]))
    assert res.ok and "left out" in res.items[0].message
    with pytest.raises(RR.InvalidArgumentException):
        do_import(node, db, json.dumps(doc).encode(), "md4.json", options=import_options(persistence="forever"))


def test_options_are_plain_for_plugins(env):
    # A VarValue(False) option is False for the plugin, not a truthy VarValue
    node, db = env
    ident = node.NewStructure("com.robotraconteur.identifier.Identifier")
    ident.name = "o"
    ident.uuid = np.zeros((1,), dtype=node.GetNamedArrayDType("com.robotraconteur.uuid.UUID"))
    add(node, db, "o", "com.robotraconteur.identifier.Identifier", ident)
    data, _ = export(db, ["o"], "rr-json", {"robdefs": RR.VarValue(False, "bool")})
    assert "$robotraconteur-robdef" not in json.loads(data)
    data, _ = export(db, ["o"], "rr-json", {"robdefs": RR.VarValue(True, "bool")})
    assert "$robotraconteur-robdef" in json.loads(data)


# --- Import rules


def test_overwrite_keeps_uid_and_all_or_none(env):
    node, db = env
    add(node, db, "a", "double", np.array([1.0]))
    uid = db.getf_variable_info(DEV, "a").uid
    data, _ = export(db, ["a"], "rr-json")
    db.setf_variable_value(DEV, "a", RR.VarValue(np.array([5.0]), "double"))
    res = do_import(node, db, data, "a.json", overwrite=True)
    assert res.ok and actions(res) == {"a": "overwrite"}
    assert value(db, "a")[0] == 1.0
    assert db.getf_variable_info(DEV, "a").uid == uid
    # New variables get new uids
    res = do_import(node, db, data, "a.json", name="b")
    assert db.getf_variable_info(DEV, "b").uid != uid

    # One bad variable: nothing is stored
    doc = {
        "$type": "varvalue{string}",
        "$pyri-export": {"format": 1},
        "$value": {"good": {"$type": "double", "$value": 1}, "bad": {"$type": "int8", "$value": 1000}},
    }
    res = do_import(node, db, json.dumps(doc).encode(), "f.json")
    assert not res.ok
    assert "good" not in db.getf_variable_names(DEV)


def test_dry_run(env):
    node, db = env
    add(node, db, "a", "double", np.array([1.0]))
    data, _ = export(db, ["a"], "rr-json")
    res = do_import(node, db, data, "a.json", name="new1", dry_run=True)
    assert res.ok and res.dry_run and actions(res) == {"new1": "add"}
    assert "new1" not in db.getf_variable_names(DEV)
    res = do_import(node, db, data, "a.json", dry_run=True, overwrite=True)
    assert actions(res) == {"a": "overwrite"}


def test_select(env):
    node, db = env
    for n in ("a", "b", "c"):
        add(node, db, n, "double", np.array([1.0]))
    data, _ = export(db, [], "rr-json")
    for n in ("a", "b", "c"):
        db.delete_variable(DEV, n)
    res = do_import(node, db, data, "g.json", select=["b"])
    assert res.ok and actions(res) == {"b": "add"}
    assert db.getf_variable_names(DEV) == ["b"]
    res = do_import(node, db, data, "g.json", select=["zz"])
    assert not res.ok and actions(res) == {"zz": "error"}


def test_datatype_rules(env):
    node, db = env
    doc = {"$type": "double[]", "$value": [3.0]}
    data = json.dumps(doc).encode()
    res = do_import(node, db, data, "a.json", datatype="int32")
    assert res.ok and value(db, "a").dtype == np.int32 and value(db, "a")[0] == 3
    assert "converted" in res.items[0].message
    res = do_import(node, db, json.dumps({"$type": "double", "$value": 1.5}).encode(), "b.json", datatype="int32")
    assert not res.ok and "integers" in res.items[0].message
    res = do_import(node, db, json.dumps({"$type": "double[]", "$value": [1, 2]}).encode(), "c.json", datatype="double")
    assert not res.ok
    res = do_import(node, db, data, "d.json", datatype="string")
    assert not res.ok
    # Overwriting keeps the existing datatype when the value converts
    add(node, db, "e", "double", np.array([0.0]))
    res = do_import(node, db, data, "e.json", overwrite=True)
    assert res.ok and db.getf_variable_info(DEV, "e").datatype == "double" and value(db, "e")[0] == 3.0


def test_unknown_type_and_embedded_robdef(env):
    node, db = env
    robdef = "service experimental.notregistered\n\nstdver 0.10\n\nstruct S\n    field double a\nend\n"
    doc = {
        "$robotraconteur-robdef": [robdef],
        "$type": "experimental.notregistered.S",
        "$value": {"a": 1.0},
    }
    res = do_import(node, db, json.dumps(doc).encode(), "s.json")
    assert not res.ok and "unknown" in res.items[0].message
    assert not node.IsServiceTypeRegistered("experimental.notregistered")


def test_tags_and_guards(env):
    node, db = env
    doc = {"$type": "double", "$pyri-variable": {"tags": ["no_such_category:x"]}, "$value": 1.0}
    res = do_import(node, db, json.dumps(doc).encode(), "t.json")
    assert res.ok and "left out" in res.items[0].message
    assert db.getf_variable_info(DEV, "t").tags == []

    add(node, db, "ro", "double", np.array([1.0]), default_protection="read_only")
    res = do_import(node, db, json.dumps({"$type": "double", "$value": 2.0}).encode(), "ro.json", overwrite=True)
    assert not res.ok and "protected" in res.items[0].message

    add(node, db, "pc", "double", np.array([1.0]), per_configuration=True)
    res = do_import(node, db, json.dumps({"$type": "double", "$value": 2.0}).encode(), "pc.json", overwrite=True)
    assert not res.ok and "configuration" in res.items[0].message


def test_bad_files(env):
    node, db = env
    for data in (
        b"not json",
        b"[1, 2]",
        json.dumps({"$type": "$message", "$value": {}}).encode(),
        json.dumps(
            {
                "$schema": "https://robotraconteur.com/schemas/json/9.0/robotraconteur.schema.json",
                "$type": "double",
                "$value": 1,
            }
        ).encode(),
    ):
        res = do_import(node, db, data, "x.json")
        assert not res.ok and res.items[0].action == "error"
    with pytest.raises(RR.InvalidArgumentException):
        do_import(node, db, b"1", "x.unknown")


# --- txt and csv


def test_text_formats(env):
    node, db = env
    add(node, db, "m", "int32[*]", np.array([[1, 2, 3], [4, 5, 6]], dtype=np.int32))
    add(node, db, "s", "string", "a, b\nc")
    add(node, db, "f", "double[]", np.array([0.1, 1 / 3]))
    add(node, db, "b", "bool", np.array([True]))
    data, info = export(db, ["m"], "csv")
    assert info.filename == "m.csv" and data == b"1,2,3\n4,5,6\n"
    res = do_import(node, db, data, "m2.csv", datatype="double[*]")
    assert res.ok
    np.testing.assert_array_equal(value(db, "m2"), [[1, 2, 3], [4, 5, 6]])
    data, _ = export(db, ["s"], "txt")
    assert data == b"a, b\nc"
    do_import(node, db, data, "s2.txt", datatype="string")
    assert value(db, "s2") == "a, b\nc"
    data, _ = export(db, ["f"], "txt")
    do_import(node, db, data, "f2.txt", datatype="double[]")
    np.testing.assert_array_equal(value(db, "f2"), [0.1, 1 / 3])
    data, _ = export(db, ["b"], "txt")
    assert data == b"true\n"
    # A column, a BOM and CRLF
    res = do_import(node, db, b"\xef\xbb\xbf1\r\n2\r\n3\r\n", "col.csv", datatype="uint8[]")
    assert res.ok
    np.testing.assert_array_equal(value(db, "col"), [1, 2, 3])
    # The datatype is needed
    with pytest.raises(RR.InvalidArgumentException):
        do_import(node, db, b"1", "x.csv")
    # csv can't hold a string, and not several variables
    with pytest.raises(RR.InvalidArgumentException):
        export(db, ["s"], "csv")
    with pytest.raises(RR.InvalidArgumentException):
        export(db, ["m", "f"], "csv")


def test_csv_3d_refused(env):
    node, db = env
    add(node, db, "cube", "double[*]", np.zeros((2, 2, 2)))
    with pytest.raises(RR.InvalidArgumentException):
        export(db, ["cube"], "csv")


# --- Parts


def test_export_parts(env, monkeypatch):
    node, db = env
    big = (np.arange(700_000) % 251).astype(np.uint8)
    add(node, db, "big", "uint8[]", big)
    g = db.export_variables(DEV, ["big"], "rr-json-b64", {})
    parts = []
    try:
        while True:
            parts.append(g.Next())
    except RR.StopIterationException:
        pass
    assert len(parts) > 1 and parts[0].info is not None and parts[1].info is None
    asm = PartAssembler()
    for p in parts:
        asm.add(p)
    doc = json.loads(asm.bytes())
    assert len(doc["$b64value"]) > 900_000


def test_empty_export_part():
    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    g = exchange_mod.ExportPartsGenerator(node, b"", {"filename": "a", "format": "txt", "mime_type": "text/plain"})
    p = g.Next()
    assert p.info.total_size == 0 and len(p.data) == 0
    with pytest.raises(RR.StopIterationException):
        g.Next()
    node.Shutdown()


def test_import_part_errors(env):
    node, db = env
    data = json.dumps({"$type": "double", "$value": 1.0}).encode()

    def gen():
        return db.import_variables(DEV, "", "", [], False, False, {})

    # The first part needs the info
    g = gen()
    with pytest.raises(RR.InvalidArgumentException):
        g.Next(make_part(node, None, 0, data, None))
    # Parts in order
    g = gen()
    g.Next(make_part(node, None, 0, data[:5], new_file_info(node, None, "a.json", "", "", len(data))))
    with pytest.raises(RR.InvalidArgumentException):
        g.Next(make_part(node, None, 7, data[7:], None))
    # More than the file
    g = gen()
    with pytest.raises(RR.InvalidArgumentException):
        g.Next(make_part(node, None, 0, data + b"xx", new_file_info(node, None, "a.json", "", "", len(data))))
    # Too large
    db._exchange.max_file_size = 10
    g = gen()
    with pytest.raises(RR.InvalidArgumentException):
        g.Next(make_part(node, None, 0, data[:5], new_file_info(node, None, "a.json", "", "", len(data))))
    db._exchange.max_file_size = exchange_mod.DEFAULT_MAX_FILE_SIZE
    # Progress, then the result, then the end
    g = gen()
    r = g.Next(make_part(node, None, 0, data[:5], new_file_info(node, None, "a.json", "", "", len(data))))
    assert not r.complete and r.received == 5
    r = g.Next(make_part(node, None, 5, data[5:], None))
    assert r.complete and r.ok
    with pytest.raises(RR.StopIterationException):
        g.Next(make_part(node, None, len(data), b"", None))
    # Every upload above has ended
    assert db._exchange.active_uploads == 0


def test_upload_limit(env, monkeypatch):
    node, db = env
    monkeypatch.setattr(exchange_mod, "MAX_ACTIVE_UPLOADS", 2)
    g1 = db.import_variables(DEV, "", "", [], False, False, {})
    db.import_variables(DEV, "", "", [], False, False, {})
    with pytest.raises(RR.InvalidOperationException):
        db.import_variables(DEV, "", "", [], False, False, {})
    # Close before the end discards the upload and frees its place
    g1.Close()
    db.import_variables(DEV, "", "", [], False, False, {})
    # Idle uploads are dropped to make room
    monkeypatch.setattr(exchange_mod, "IDLE_UPLOAD_SECONDS", -1)
    db.import_variables(DEV, "", "", [], False, False, {})


# --- A format plugin


class FakeBinaryFormats(PyriVariableFormatPluginFactory):
    def get_plugin_name(self):
        return "fake"

    def get_formats(self):
        return [VariableFormatInfo("raw", "Raw bytes", [".bin"], "application/octet-stream", binary=True)]

    def can_export(self, format, datatype, tags):
        return datatype == "uint8[]"

    def export_variables(self, format, ctx, items):
        return np.asarray(items[0].value, dtype=np.uint8).tobytes()

    def import_variables(self, format, ctx, data, filename, datatype, name):
        return [ImportedVariable(name or None, "uint8[]", np.frombuffer(data, dtype=np.uint8).copy())]


def test_format_plugin(env):
    node, db = env
    from pyri.variable_storage.formats import BuiltinVariableFormats

    db._exchange._factories = [BuiltinVariableFormats(), FakeBinaryFormats()]
    db._exchange._formats = None
    assert "raw" in {f.format for f in db.getf_variable_formats(["uint8[]"])}
    assert "raw" not in {f.format for f in db.getf_variable_formats(["double[]"])}
    raw = bytes(range(256)) * 3
    add(node, db, "blob", "uint8[]", np.frombuffer(raw, dtype=np.uint8))
    data, info = export(db, ["blob"], "raw")
    assert data == raw and info.filename == "blob.bin" and info.mime_type == "application/octet-stream"
    res = do_import(node, db, data, "blob2.bin")
    assert res.ok and value(db, "blob2").tobytes() == raw


# --- Over Robot Raconteur


def test_over_intra_transport(tmp_path):
    node = RR.RobotRaconteurNode()
    node.SetNodeName("test_variable_exchange")
    node.Init()
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    t = RR.IntraTransport(node)
    node.RegisterTransport(t)
    t.StartServer()
    db = VariableStorageDB(f"sqlite:///{tmp_path / 'db.db'}?check_same_thread=False", node=node)
    node.RegisterService("db", "tech.pyri.variable_storage.VariableStorage", db)
    cnode = RR.RobotRaconteurNode()
    cnode.Init()
    ct = RR.IntraTransport(cnode)
    cnode.RegisterTransport(ct)
    try:
        c = cnode.ConnectService("rr+intra:///?nodename=test_variable_exchange&service=db")
        from pyri.util.variable_files import receive_file, send_file

        big = (np.arange(3 * 1024 * 1024) % 253).astype(np.uint8)
        c.add_variable3(new_variable_definition(cnode, c, DEV, "big", "uint8[]", big), False)
        formats = c.getf_variable_formats([])
        assert "rr-json" in [f.format for f in formats]
        data, info = receive_file(c.export_variables(DEV, ["big"], "rr-json-b64", {}))
        assert info.format == "rr-json-b64"
        res = send_file(cnode, c, c.import_variables(DEV, "big2", "", [], False, False, {}), data, info.filename)
        assert res.ok and res.complete
        np.testing.assert_array_equal(c.getf_variable_value(DEV, "big2").data, big)
    finally:
        cnode.Shutdown()
        node.Shutdown()
        db.close()
