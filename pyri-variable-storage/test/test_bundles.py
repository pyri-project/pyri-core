"""Bundles: the bundle:<name>=<key> tag, and the bundle functions"""

import pytest
import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC

from pyri.plugins import robdef as robdef_plugins
from pyri.util.variable_storage import new_variable_definition
from pyri.variable_storage.storage import VariableStorageDB


@pytest.fixture
def node():
    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    yield node
    node.Shutdown()


@pytest.fixture
def db(node):
    db = VariableStorageDB("sqlite:///:memory:", node=node)
    db.RRServiceObjectInit(None, "")
    c = node.NewStructure("tech.pyri.variable_storage.TagCategory")
    c.category = "test_sequence"
    c.doc = "A test sequence"
    c.color = ""
    c.cardinality = "many"
    c.open_names = True
    c.bundle_attribute = True
    c.param_type = "none"
    c.source = ""
    c.extended = {}
    db.add_tag_category(c)
    yield db
    db.close()


def _add(db, name, tags=(), device="globals"):
    db.add_variable3(new_variable_definition(db._node, None, device, name, "string", "x", tags), False)


def _capture(db, seq, n):
    """A capture like pyri-vision's: a sequence bundle, and a quiet pair bundle per image and state"""
    defs = []
    for i in range(1, n + 1):
        pair = f"{seq}_capture_{i:02d}"
        for j, part in enumerate(("image", "state")):
            defs.append(
                new_variable_definition(
                    db._node,
                    None,
                    "globals",
                    f"{pair}_{part}",
                    "string",
                    "x",
                    [
                        f"bundle:{seq}={2 * i - 1 + j}",
                        f"test_sequence:{seq}",
                        f"bundle:{pair}",
                        "display:quiet",
                        f"display:quiet_bundle={pair}",
                    ],
                )
            )
    db.add_variables(defs, False)


def test_bundle_names_and_members(db):
    _add(db, "c", ["bundle:grid=2,10"])
    _add(db, "a", ["bundle:grid=2,9", "bundle:other"])
    _add(db, "b", ["bundle:grid=10"])
    _add(db, "d", ["bundle:grid"])
    _add(db, "e", ["bundle:grid=2"])
    _add(db, "p", ["bundle:grid=1"], device="procedure")
    assert db.getf_bundle_names("globals") == ["grid", "other"]
    assert db.getf_bundle_names("procedure") == ["grid"]
    assert db.getf_bundle_names("") == ["grid", "other"]
    members = db.getf_bundle_variables("globals", "grid")
    assert [(m.name, m.key) for m in members] == [("d", ""), ("e", "2"), ("a", "2,9"), ("c", "2,10"), ("b", "10")]
    assert [m.device for m in db.getf_bundle_variables("", "grid")].count("procedure") == 1


def test_add_and_remove(db):
    _add(db, "a")
    db.add_to_bundle("globals", "b1", "a", "3")
    db.add_to_bundle("globals", "b2", "a", "")
    assert db.getf_variable_tags("globals", "a") == ["bundle:b1=3", "bundle:b2"]
    db.add_to_bundle("globals", "b1", "a", "4")
    assert db.getf_variable_tags("globals", "a") == ["bundle:b1=4", "bundle:b2"]
    with pytest.raises(RR.InvalidArgumentException):
        db.add_to_bundle("globals", "b1", "a", "x")
    with pytest.raises(RR.InvalidArgumentException):
        db.add_to_bundle("globals", "bad-name", "a", "")
    db.add_variable_tags("globals", "a", ["test_sequence:b1"])
    # Removing a variable from a bundle also removes the bundle attribute tags that name it
    db.remove_from_bundle("globals", "b1", "a")
    assert db.getf_variable_tags("globals", "a") == ["bundle:b2"]
    db.remove_from_bundle("globals", "not_there", "a")  # Nothing to do
    with pytest.raises(RR.RobotRaconteurException):
        db.add_to_bundle("globals", "b1", "not_a_variable", "")


def test_capture_bundles(db):
    _capture(db, "seq1", 2)
    assert dict(db.query_tag_values("{}", "test_sequence")) == {"seq1": 4}
    assert [m.name for m in db.getf_bundle_variables("globals", "seq1")] == [
        "seq1_capture_01_image",
        "seq1_capture_01_state",
        "seq1_capture_02_image",
        "seq1_capture_02_state",
    ]
    assert db.getf_bundle_names("globals") == ["seq1", "seq1_capture_01", "seq1_capture_02"]


def test_delete_bundle_keeps_variables(db):
    _capture(db, "seq1", 1)
    db.delete_bundle("globals", "seq1", False)
    assert db.getf_bundle_names("globals") == ["seq1_capture_01"]
    tags = db.getf_variable_tags("globals", "seq1_capture_01_image")
    assert "bundle:seq1=1" not in tags and "test_sequence:seq1" not in tags
    assert "bundle:seq1_capture_01" in tags


def test_delete_bundle_and_variables(db, node):
    _capture(db, "seq1", 2)
    _add(db, "kept", ["bundle:seq1=9", "bundle:calibration_x"])  # In another bundle that shows
    _add(db, "alone", ["bundle:seq1=10"])
    names = {v: k for k, v in node.GetConstants("tech.pyri.variable_storage")["VariableChangeType"].items()}
    gen = db.getf_variable_changes("")
    db.delete_bundle("globals", "seq1", True)
    # The pair bundles are quiet, so they don't keep the captured variables
    assert db.getf_variable_names("globals") == ["kept"]
    assert db.getf_variable_tags("globals", "kept") == ["bundle:calibration_x"]
    res = gen.Next()
    assert sorted((names[c.change_type], c.name) for c in res.changes) == sorted(
        [
            ("deleted", n)
            for n in [
                "seq1_capture_01_image",
                "seq1_capture_01_state",
                "seq1_capture_02_image",
                "seq1_capture_02_state",
                "alone",
            ]
        ]
        + [("info", "kept")]
    )
    gen.Close()
    db.delete_bundle("globals", "not_there", True)
