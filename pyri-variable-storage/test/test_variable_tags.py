"""Structured tags (category:name=param), tag categories and definitions, and queries over the metadata cache"""

import pytest
import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC

from pyri.plugins import robdef as robdef_plugins
from pyri.util.variable_storage import new_variable_definition
from pyri.util.variable_tags import TAG_COLOR_PALETTE
from pyri.variable_storage.storage import VariableStorageDB


@pytest.fixture
def node():
    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    yield node
    node.Shutdown()


def _open(node, url="sqlite:///:memory:"):
    db = VariableStorageDB(url, node=node)
    db.RRServiceObjectInit(None, "")
    return db


@pytest.fixture
def db(node):
    db = _open(node)
    yield db
    db.close()


def _add(db, device, name, tags=(), value="x"):
    db.add_variable3(new_variable_definition(db._node, None, device, name, "string", value, tags), False)


def _category(
    node, category, doc="", color="", cardinality="many", open_names=False, bundle_attribute=False, param_type="none"
):
    c = node.NewStructure("tech.pyri.variable_storage.TagCategory")
    c.category = category
    c.doc = doc
    c.color = color
    c.cardinality = cardinality
    c.open_names = open_names
    c.bundle_attribute = bundle_attribute
    c.param_type = param_type
    c.source = ""
    c.extended = {}
    return c


def _definition(node, category, name, doc="", color="", param_type="none"):
    d = node.NewStructure("tech.pyri.variable_storage.TagDefinition")
    d.category = category
    d.name = name
    d.doc = doc
    d.color = color
    d.param_type = param_type
    d.source = ""
    d.extended = {}
    return d


# Definitions


def test_plugin_definitions_are_loaded(db):
    cats = {c.category: c for c in db.getf_tag_categories()}
    assert {"kind", "procedure", "bundle", "display", "system"} <= set(cats)
    assert cats["procedure"].cardinality == "one"
    assert cats["bundle"].open_names and cats["bundle"].param_type == "numbers"
    assert cats["kind"].source == "pyri-common"
    defs = {(d.category, d.name): d for d in db.getf_tag_definitions("")}
    assert ("procedure", "pyri") in defs and ("display", "quiet") in defs
    assert defs[("display", "quiet_bundle")].param_type == "string"
    assert {d.name for d in db.getf_tag_definitions("procedure")} == {"pyri", "blockly"}


def test_undefined_tags_are_refused(db):
    with pytest.raises(RR.RobotRaconteurException, match="category 'nope' is not defined") as e:
        _add(db, "globals", "a", ["nope:x"])
    assert e.value.errorname == "tech.pyri.variable_storage.VariableTagNotDefined"
    with pytest.raises(RR.RobotRaconteurException, match="'weird' is not a defined tag of category 'kind'"):
        _add(db, "globals", "a", ["kind:weird"])
    with pytest.raises(RR.InvalidArgumentException, match="Invalid tag"):
        _add(db, "globals", "a", ["no_category"])
    with pytest.raises(RR.InvalidArgumentException, match="Invalid tag"):
        _add(db, "globals", "a", ["bundle:has-hyphen"])
    assert db.getf_variable_names("globals") == []
    # Open names need no definition
    _add(db, "globals", "a", ["bundle:anything"])


def test_params(db):
    _add(db, "globals", "a", ["bundle:seq1=02", "display:quiet_bundle=seq1 x"])
    assert db.getf_variable_tags("globals", "a") == ["bundle:seq1=2", "display:quiet_bundle=seq1 x"]
    db.add_variable_tags("globals", "a", ["bundle:grid=2,7.50,-1e1"])
    assert "bundle:grid=2,7.5,-10" in db.getf_variable_tags("globals", "a")
    for bad in ["bundle:x=1, 2", "bundle:x=abc", "bundle:x=", "procedure:pyri=1"]:
        with pytest.raises(RR.InvalidArgumentException):
            db.add_variable_tags("globals", "a", [bad])
    # A tag that is there already with another param gets the new param: tags are unique on (category, name)
    db.add_variable_tags("globals", "a", ["bundle:seq1=5"])
    tags = db.getf_variable_tags("globals", "a")
    assert "bundle:seq1=5" in tags and "bundle:seq1=2" not in tags


def test_cardinality_one(db):
    _add(db, "procedure", "p", ["procedure:pyri"])
    with pytest.raises(RR.InvalidOperationException, match="one procedure tag"):
        db.add_variable_tags("procedure", "p", ["procedure:blockly"])
    with pytest.raises(RR.InvalidOperationException):
        _add(db, "procedure", "q", ["procedure:pyri", "procedure:blockly"])
    db.update_variable_tags("procedure", "p", ["procedure:pyri"], ["procedure:blockly"])
    assert db.getf_variable_tags("procedure", "p") == ["procedure:blockly"]


def test_remove_ignores_param(db):
    _add(db, "globals", "a", ["bundle:seq1=3", "kind:system_state"])
    db.remove_variable_tags("globals", "a", ["bundle:seq1"])
    assert db.getf_variable_tags("globals", "a") == ["kind:system_state"]


def test_bundle_attribute_consistency(db, node):
    db.add_tag_category(_category(node, "test_run", "A test run", open_names=True, bundle_attribute=True))
    with pytest.raises(RR.InvalidOperationException, match="not in the bundle"):
        _add(db, "globals", "a", ["test_run:r1"])
    _add(db, "globals", "a", ["bundle:r1", "test_run:r1"])
    with pytest.raises(RR.InvalidOperationException, match="not in the bundle"):
        db.remove_variable_tags("globals", "a", ["bundle:r1"])
    assert set(db.getf_variable_tags("globals", "a")) == {"bundle:r1", "test_run:r1"}
    db.remove_variable_tags("globals", "a", ["bundle:r1", "test_run:r1"])
    assert db.getf_variable_tags("globals", "a") == []
    with pytest.raises(RR.InvalidOperationException):
        db.add_variable_tags("globals", "a", ["test_run:r2", "bundle:r1"])
    db.add_variable_tags("globals", "a", ["test_run:r2", "bundle:r2"])


def test_user_categories_and_definitions(db, node):
    db.add_tag_category(_category(node, "station", "Work cell station", cardinality="one"))
    cat = {c.category: c for c in db.getf_tag_categories()}["station"]
    assert cat.source == "user" and cat.color in TAG_COLOR_PALETTE
    used = [c.color for c in db.getf_tag_categories() if c.category != "station"]
    assert cat.color not in used, "A user category gets an unused palette color"
    with pytest.raises(RR.RobotRaconteurException, match="not a defined tag"):
        _add(db, "globals", "a", ["station:left"])
    db.add_tag_definition(_definition(node, "station", "left", "The left station", color="#123456"))
    db.add_tag_definition(_definition(node, "station", "right"))
    _add(db, "globals", "a", ["station:left"])
    with pytest.raises(RR.InvalidArgumentException, match="already"):
        db.add_tag_category(_category(node, "station"))
    with pytest.raises(RR.InvalidArgumentException, match="in use"):
        db.delete_tag_definition("station", "left")
    db.delete_tag_definition("station", "right")
    with pytest.raises(RR.InvalidArgumentException, match="in use"):
        db.delete_tag_category("station")
    db.remove_variable_tags("globals", "a", ["station:left"])
    with pytest.raises(RR.InvalidArgumentException, match="has tag definitions"):
        db.delete_tag_category("station")
    db.delete_tag_definition("station", "left")
    db.delete_tag_category("station")
    assert "station" not in {c.category for c in db.getf_tag_categories()}
    with pytest.raises(RR.InvalidArgumentException, match="Invalid color"):
        db.add_tag_category(_category(node, "c2", color="red"))
    with pytest.raises(RR.InvalidArgumentException, match="cardinality"):
        db.add_tag_category(_category(node, "c3", cardinality="two"))


def test_plugin_definitions_can_be_edited_not_deleted(node, tmp_path):
    url = f"sqlite:///{tmp_path / 'db.db'}?check_same_thread=False"
    db = _open(node, url)
    with pytest.raises(RR.InvalidArgumentException, match="plugin"):
        db.delete_tag_category("kind")
    with pytest.raises(RR.InvalidArgumentException, match="plugin"):
        db.delete_tag_definition("procedure", "pyri")
    db.update_tag_category("kind", "My kinds", "#abcdef")
    db.update_tag_definition("procedure", "pyri", "Python", "")
    db.close()
    # The plugins are written again when the service starts: the user's edits stay
    db = _open(node, url)
    try:
        kind = {c.category: c for c in db.getf_tag_categories()}["kind"]
        assert kind.doc == "My kinds" and kind.color == "#abcdef"
        pyri = {d.name: d for d in db.getf_tag_definitions("procedure")}["pyri"]
        assert pyri.doc == "Python"
    finally:
        db.close()


# Queries


@pytest.fixture
def populated(db):
    _add(db, "globals", "seq1_capture_01_image", ["kind:system_state", "bundle:seq1=1", "display:quiet"])
    _add(db, "globals", "seq1_capture_01_state", ["kind:system_state", "bundle:seq1=2"])
    _add(db, "globals", "seq1_capture_02_image", ["bundle:seq1=10", "bundle:other"])
    _add(db, "globals", "plain")
    _add(db, "procedure", "main", ["procedure:pyri"])
    return db


def test_query_variables(populated):
    db = populated
    names = [(n.device, n.name) for n in db.query_variables('{"device": "globals"}')]
    assert names == [
        ("globals", "plain"),
        ("globals", "seq1_capture_01_image"),
        ("globals", "seq1_capture_01_state"),
        ("globals", "seq1_capture_02_image"),
    ]
    assert len(db.query_variables("")) == 5
    assert len(db.query_variables("{}")) == 5
    assert db.query_variables_count('{"tags": "kind:system_state"}') == 2
    infos = db.query_variables_info('{"tags": "procedure:pyri"}')
    assert [(i.device, i.name, list(i.tags)) for i in infos] == [("procedure", "main", ["procedure:pyri"])]
    # Number params are numbers in the document
    f = '{"tag": {"$elemMatch": {"category": "bundle", "name": "seq1", "param.0": {"$gte": 2}}}}'
    assert [n.name for n in db.query_variables(f)] == ["seq1_capture_01_state", "seq1_capture_02_image"]
    assert db.query_variables_count('{"persistence": "normal", "per_configuration": false}') == 5


def test_query_tag_values(populated):
    db = populated
    assert dict(db.query_tag_values("{}", "bundle")) == {"seq1": 3, "other": 1}
    assert dict(db.query_tag_values('{"tags": "display:quiet"}', "bundle")) == {"seq1": 1}
    assert dict(db.query_tag_values("{}", "nothing")) == {}


@pytest.mark.parametrize(
    "filter_json,message",
    [
        ('{"device": ', "line 1, column 12"),
        ('{"$where": "true"}', r"\$where is not allowed"),
        ('{"$expr": {"$function": {"body": "1", "args": [], "lang": "js"}}}', r"\$function is not allowed"),
        ("[1]", "must be a JSON object"),
        ('{"name": "' + "x" * 70000 + '"}', "too large"),
    ],
)
def test_bad_queries(populated, filter_json, message):
    with pytest.raises(RR.InvalidArgumentException, match=message):
        populated.query_variables(filter_json)


def test_filter_variables(populated):
    db = populated
    assert db.filter_variables("globals", "", ["bundle:seq1"]) == [
        "seq1_capture_01_image",
        "seq1_capture_01_state",
        "seq1_capture_02_image",
    ]
    assert db.filter_variables("globals", "", ["bundle:seq1=2"]) == ["seq1_capture_01_state"]
    assert db.filter_variables("globals", "", ["bundle:seq1=02"]) == ["seq1_capture_01_state"]
    assert db.filter_variables("globals", "image$", []) == ["seq1_capture_01_image", "seq1_capture_02_image"]
    assert db.filter_variables("globals", "^plain$", []) == ["plain"]
    # Any of the tags
    assert db.filter_variables("globals", "", ["bundle:other", "display:quiet"]) == [
        "seq1_capture_01_image",
        "seq1_capture_02_image",
    ]


def test_cache_follows_changes(populated):
    db = populated
    db.setf_variable_doc("globals", "plain", "hello")
    assert db.query_variables_count('{"doc": "hello"}') == 1
    db.add_variable_tags("globals", "plain", ["kind:system_state"])
    assert db.query_variables_count('{"tags": "kind:system_state"}') == 3
    db.delete_variable("globals", "plain")
    assert db.query_variables_count('{"tags": "kind:system_state"}') == 2
    db.delete_device("globals")
    assert db.query_variables_count("{}") == 1
    assert db.getf_device_names() == ["procedure"]


def test_cache_is_loaded_at_start(node, tmp_path):
    url = f"sqlite:///{tmp_path / 'db.db'}?check_same_thread=False"
    db = _open(node, url)
    _add(db, "globals", "a", ["bundle:b=3", "kind:system_state"])
    db.setf_variable_doc("globals", "a", "the doc")
    info = db.getf_variable_info("globals", "a")
    db.close()
    db = _open(node, url)
    try:
        assert db.getf_variable_tags("globals", "a") == ["bundle:b=3", "kind:system_state"]
        assert db.query_variables_count('{"doc": "the doc", "tags": "bundle:b=3"}') == 1
        info2 = db.getf_variable_info("globals", "a")
        assert (int(info2.updated_on[0]["seconds"]), int(info2.updated_on[0]["nanoseconds"])) == (
            int(info.updated_on[0]["seconds"]),
            int(info.updated_on[0]["nanoseconds"]),
        )
    finally:
        db.close()


def test_change_filters_use_the_query_document(populated):
    db = populated
    gen = db.getf_variable_changes(
        '{"tag": {"$elemMatch": {"category": "bundle", "name": "seq1"}}, "change_type": "info"}'
    )
    db.setf_variable_doc("globals", "plain", "x")
    db.setf_variable_doc("globals", "seq1_capture_01_state", "y")
    res = gen.Next()
    assert [c.name for c in res.changes] == ["seq1_capture_01_state"]
    assert "bundle:seq1=2" in list(res.changes[0].tags)
    gen.Close()


def _ns(dt):
    return int(dt[0]["seconds"]) * 1000000000 + int(dt[0]["nanoseconds"])


def test_tag_and_configuration_times_stored_as_nanoseconds(node, tmp_path):
    # Every time in the database is nanoseconds since the Unix epoch, as the variables' are
    import sqlite3
    import time

    url = f"sqlite:///{tmp_path / 'vars.db'}"
    t0 = time.time_ns()
    db = VariableStorageDB(url, node=node)
    db.RRServiceObjectInit(None, "")
    db.add_configuration("c2", "")
    db.add_tag_category(_category(node, "test_run"))
    db.add_tag_definition(_definition(node, "test_run", "r1"))
    db.add_variable3(new_variable_definition(node, None, "globals", "a", "string", RR.VarValue("x", "string")), False)
    db.add_variable_tags("globals", "a", ["test_run:r1"])
    db.close()
    t1 = time.time_ns()

    c = sqlite3.connect(str(tmp_path / "vars.db"))
    stored = {
        table: [r[0] for r in c.execute(f"SELECT created_on FROM {table}")]
        for table in ("pyri_configurations", "pyri_tag_categories", "pyri_tag_definitions", "pyri_variables_tags")
    }
    category_ns = c.execute("SELECT created_on FROM pyri_tag_categories WHERE category = 'test_run'").fetchone()[0]
    definition_ns = c.execute("SELECT created_on FROM pyri_tag_definitions WHERE name = 'r1'").fetchone()[0]
    c2_ns = c.execute("SELECT created_on FROM pyri_configurations WHERE name = 'c2'").fetchone()[0]
    c.close()
    for table, times in stored.items():
        assert times, table
        assert all(isinstance(t, int) and t0 - 1000000000 <= t <= t1 + 1000000000 for t in times), (table, times)

    # Returned as DateTimeUTC, exactly as stored
    db = VariableStorageDB(url, node=node)
    db.RRServiceObjectInit(None, "")
    try:
        assert _ns(next(x for x in db.getf_configurations() if x.name == "c2").created_on) == c2_ns
        assert _ns(next(x for x in db.getf_tag_categories() if x.category == "test_run").created_on) == category_ns
        assert _ns(next(x for x in db.getf_tag_definitions("test_run") if x.name == "r1").created_on) == definition_ns
    finally:
        db.close()
