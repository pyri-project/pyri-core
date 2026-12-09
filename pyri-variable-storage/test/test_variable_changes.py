import threading
import time

import pytest
import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC
from pyri.plugins import robdef as robdef_plugins
from pyri.variable_storage import changes
from pyri.variable_storage.changes import VariableChangeFilters, VariableChangeJournal, VariableFilterError
from pyri.variable_storage.storage import VariableStorageDB
from pyri.util.variable_storage import new_variable_definition


def _string(s):
    return RR.VarValue(s, "string")


def _add(db, device, name, value, tags=(), doc="", reset_value=None, overwrite=False, node=None, client=None):
    """Add a string variable with add_variable3"""
    node = node if node is not None else db._node
    d = new_variable_definition(node, client, device, name, "string", value, tags, doc=doc, reset_value=reset_value)
    db.add_variable3(d, overwrite)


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
    yield db
    db.close()


@pytest.fixture
def change_type_names(node):
    return {v: k for k, v in node.GetConstants("tech.pyri.variable_storage")["VariableChangeType"].items()}


def _summary(change_list, names):
    return [(names[c.change_type], c.device, c.name) for c in change_list.changes]


def _seconds(dt):
    return (int(dt[0]["seconds"]), int(dt[0]["nanoseconds"]))


# The filter engine


def test_filter_matching():
    filters = VariableChangeFilters()
    docs = [
        {"device": "procedure", "name": "Pick_And_Place", "tags": ["procedure:pyri"], "change_type": "value"},
        {"device": "procedure", "name": "b", "tags": ["bundle:other"], "change_type": "value"},
        {"device": "globals", "name": "c", "tags": ["procedure:pyri"], "change_type": "value"},
        {"device": "procedure", "name": "d", "tags": ["procedure:blockly"], "change_type": "deleted"},
    ]
    f = filters.compile('{"device": "procedure", "tags": {"$in": ["procedure:pyri", "procedure:blockly"]}}')
    assert filters.test(f, docs) == [True, False, False, True]
    f2 = filters.compile('{"change_type": {"$ne": "deleted"}, "tags": "procedure:pyri"}')
    assert filters.test(f2, docs) == [True, False, True, False]
    # Case-insensitive matching uses $expr, not regular expressions
    f3 = filters.compile('{"$expr": {"$eq": [{"$toLower": "$name"}, "pick_and_place"]}}')
    assert filters.test(f3, docs) == [True, False, False, False]
    assert filters.test(None, docs) == [True] * 4
    filters.release(f)
    filters.release(f2)
    filters.release(f3)
    filters.close()


def test_filter_empty_matches_everything():
    filters = VariableChangeFilters()
    assert filters.compile("") is None
    assert filters.compile("   ") is None
    assert filters.test(filters.compile("{}"), [{"device": "a"}]) == [True]


@pytest.mark.parametrize(
    "filter_json,message",
    [
        ('{"name": {"$regex": "^a"}}', "$regex is not allowed"),
        ('{"$where": "true"}', "$where is not allowed"),
        ('{"$expr": {"$function": {"body": "1", "args": [], "lang": "js"}}}', "$function is not allowed"),
        ('{"$expr": {"$map": {"input": [1], "in": 1}}}', "$map is not allowed"),
        ('{"device": ', "not valid JSON"),
        ("[1, 2]", "must be a JSON object"),
        ('{"name": {"$bogus": 1}}', "$bogus is not allowed"),
    ],
)
def test_filter_refused(filter_json, message):
    filters = VariableChangeFilters()
    with pytest.raises(VariableFilterError, match=message.replace("$", r"\$")):
        filters.compile(filter_json)


def test_filter_regex_hint():
    filters = VariableChangeFilters()
    with pytest.raises(VariableFilterError, match="toLower"):
        filters.compile('{"name": {"$regex": "^a", "$options": "i"}}')


# Changes from the storage, called directly


def test_changes_from_each_function(db, change_type_names):
    gen = db.getf_variable_changes("")

    _add(db, "dev1", "var1", _string("a"), ["bundle:tag1"])
    db.setf_variable_value("dev1", "var1", _string("b"))
    db.setf_variable_reset_value("dev1", "var1", _string("c"))
    db.add_variable_tags("dev1", "var1", ["bundle:tag2"])
    db.add_variable_tags("dev1", "var1", ["bundle:tag2"])  # No change: the tag is there already
    db.remove_variable_tags("dev1", "var1", ["bundle:tag2"])
    db.remove_variable_tags("dev1", "var1", ["bundle:tag_not_there"])  # No change
    db.clear_variable_tags("dev1", "var1")
    db.setf_variable_doc("dev1", "var1", "doc")
    _add(db, "dev1", "var1", _string("d"), ["bundle:tag3"], doc="doc2", overwrite=True)  # Overwrite
    _add(db, "dev1", "var2", _string("e"), ["bundle:tag4"], overwrite=True)
    db.delete_variable("dev1", "var1")
    _add(db, "dev2", "var3", _string("f"), [])
    db.delete_device("dev2")
    db.delete_device("dev_not_there")  # No change

    res = gen.Next()
    assert res.complete
    assert _summary(res, change_type_names) == [
        ("added", "dev1", "var1"),
        ("value", "dev1", "var1"),
        ("value", "dev1", "var1"),
        ("info", "dev1", "var1"),
        ("info", "dev1", "var1"),
        ("info", "dev1", "var1"),
        ("info", "dev1", "var1"),
        ("value", "dev1", "var1"),
        ("info", "dev1", "var1"),
        ("added", "dev1", "var2"),
        ("deleted", "dev1", "var1"),
        ("added", "dev2", "var3"),
        ("reset", "dev2", ""),
    ]
    numbers = [c.change_number for c in res.changes]
    assert numbers == list(range(numbers[0], numbers[0] + len(numbers)))

    # The change carries the variable's datatype and tags, and for deleted, the ones it had
    assert res.changes[0].datatype == "string"
    assert list(res.changes[0].tags) == ["bundle:tag1"]
    assert list(res.changes[3].tags) == ["bundle:tag1", "bundle:tag2"]
    assert list(res.changes[10].tags) == ["bundle:tag3"]
    assert _seconds(res.changes[12].updated_on) == (0, 0)
    gen.Close()


def test_updated_on_increases_and_matches_info(db):
    gen = db.getf_variable_changes('{"name": "var1"}')
    _add(db, "dev1", "var1", _string("a"), [])
    for i in range(50):
        db.setf_variable_value("dev1", "var1", _string(str(i)))
    db.add_variable_tags("dev1", "var1", ["bundle:t"])
    db.setf_variable_doc("dev1", "var1", "doc")

    res = gen.Next()
    assert len(res.changes) == 53
    times = [_seconds(c.updated_on) for c in res.changes]
    assert all(a < b for a, b in zip(times, times[1:])), "updated_on must increase with every change"
    # The last change's updated_on is what getf_variable_info gives, so a client can tell it has the latest
    assert times[-1] == _seconds(db.getf_variable_info("dev1", "var1").updated_on)
    gen.Close()


def test_getf_variable(db):
    gen = db.getf_variable_changes("")
    _add(db, "dev1", "var1", _string("a"), ["bundle:t1"], doc="doc1", reset_value=_string("r"))
    db.setf_variable_value("dev1", "var1", _string("b"))
    v = db.getf_variable("dev1", "var1")
    assert v.value.data == "b" and v.value.datatype == "string"
    assert v.doc == "doc1"
    assert v.info.name == "var1" and v.info.device == "dev1" and v.info.datatype == "string"
    assert list(v.info.tags) == ["bundle:t1"]
    # The value comes with the updated_on of the last change, which the change stream gives too
    res = gen.Next()
    assert _seconds(v.info.updated_on) == _seconds(res.changes[-1].updated_on)
    _add(db, "dev1", "var2", _string("c"), [])
    assert db.getf_variable("dev1", "var2").doc == ""
    with pytest.raises(RR.RobotRaconteurException):
        db.getf_variable("dev1", "not_there")
    gen.Close()


def test_filter_and_reset(db, change_type_names):
    gen = db.getf_variable_changes('{"device": "procedure", "tags": {"$in": ["procedure:pyri", "procedure:blockly"]}}')
    _add(db, "procedure", "p1", _string("a"), ["procedure:pyri"])
    _add(db, "procedure", "p2", _string("a"), ["bundle:other"])
    _add(db, "globals", "g1", _string("a"), ["procedure:pyri"])
    db.setf_variable_value("procedure", "p1", _string("b"))
    db.delete_device("globals")  # A reset is returned whatever the filter
    res = gen.Next()
    assert _summary(res, change_type_names) == [
        ("added", "procedure", "p1"),
        ("value", "procedure", "p1"),
        ("reset", "globals", ""),
    ]
    gen.Close()


def test_generator_starts_at_now(db, change_type_names):
    _add(db, "dev1", "before", _string("a"), [])
    gen = db.getf_variable_changes("")
    _add(db, "dev1", "after", _string("a"), [])
    assert _summary(gen.Next(), change_type_names) == [("added", "dev1", "after")]
    gen.Close()


def test_next_timeout(db, monkeypatch):
    monkeypatch.setattr(changes, "NEXT_TIMEOUT_SECONDS", 0.2)
    gen = db.getf_variable_changes('{"device": "watched"}')
    _add(db, "other", "var1", _string("a"), [])  # Filtered out: Next keeps waiting
    t = time.monotonic()
    res = gen.Next()
    assert res.complete
    assert len(res.changes) == 0
    assert 0.15 < time.monotonic() - t < 2
    gen.Close()


def test_fall_behind(db, monkeypatch, change_type_names):
    db._journal = VariableChangeJournal(max_changes=5)
    gen = db.getf_variable_changes("")
    for i in range(10):
        _add(db, "dev1", f"var{i}", _string("a"), [])
    res = gen.Next()
    assert not res.complete, "Changes were missed, so the client must reload"
    assert [c.name for c in res.changes] == [f"var{i}" for i in range(5, 10)]
    _add(db, "dev1", "var10", _string("a"), [])
    res = gen.Next()
    assert res.complete
    assert _summary(res, change_type_names) == [("added", "dev1", "var10")]
    gen.Close()


def test_most_changes_per_next(db, monkeypatch):
    monkeypatch.setattr(changes, "MAX_CHANGES_PER_NEXT", 3)
    gen = db.getf_variable_changes("")
    for i in range(7):
        _add(db, "dev1", f"var{i}", _string("a"), [])
    assert [len(gen.Next().changes) for _ in range(3)] == [3, 3, 1]
    gen.Close()


@pytest.mark.parametrize("end", ["Close", "Abort"])
def test_close_while_waiting(db, end):
    gen = db.getf_variable_changes("")
    result = {}

    def wait():
        t = time.monotonic()
        try:
            gen.Next()
            result["ok"] = True
        except RR.StopIterationException:
            result["stopped"] = time.monotonic() - t

    th = threading.Thread(target=wait)
    th.start()
    time.sleep(0.2)
    getattr(gen, end)()
    th.join(5)
    assert "stopped" in result and result["stopped"] < 3
    with pytest.raises(RR.StopIterationException):
        gen.Next()


def test_close_storage_ends_generators(db):
    gen = db.getf_variable_changes("")
    db._journal.close()
    with pytest.raises(RR.OperationAbortedException):
        gen.Next()


# AsyncNext, which Robot Raconteur uses for clients, so that a waiting client holds no thread


def _async_next(gen):
    done = threading.Event()
    out = {}

    def handler(res, err):
        out["res"] = res
        out["err"] = err
        done.set()

    gen.AsyncNext(handler)
    return done, out


def test_async_next(db, change_type_names, monkeypatch):
    monkeypatch.setattr(changes, "NEXT_TIMEOUT_SECONDS", 0.5)
    gen = db.getf_variable_changes('{"device": "watched"}')

    # A change already there is returned at once
    _add(db, "watched", "v1", _string("a"), [])
    done, out = _async_next(gen)
    assert done.wait(2)
    assert out["err"] is None
    assert _summary(out["res"], change_type_names) == [("added", "watched", "v1")]

    # A change that does not match keeps it waiting; one that does ends the wait
    done, out = _async_next(gen)
    _add(db, "other", "v2", _string("a"), [])
    assert not done.wait(0.2)
    db.setf_variable_value("watched", "v1", _string("b"))
    assert done.wait(2)
    assert _summary(out["res"], change_type_names) == [("value", "watched", "v1")]

    # With no change, it returns an empty list after the timeout
    t = time.monotonic()
    done, out = _async_next(gen)
    assert done.wait(3)
    assert out["err"] is None and out["res"].complete and len(out["res"].changes) == 0
    assert time.monotonic() - t > 0.4
    gen.Close()


def test_async_next_busy(db):
    gen = db.getf_variable_changes("")
    done1, out1 = _async_next(gen)
    done2, out2 = _async_next(gen)
    assert done2.wait(2)
    assert isinstance(out2["err"], RR.InvalidOperationException)
    _add(db, "dev1", "v1", _string("a"), [])
    assert done1.wait(2) and out1["err"] is None
    gen.Close()


@pytest.mark.parametrize("end", ["Close", "Abort"])
def test_async_next_close(db, end):
    gen = db.getf_variable_changes("")
    done, out = _async_next(gen)
    assert not done.wait(0.2)
    getattr(gen, end)()
    assert done.wait(2)
    assert isinstance(out["err"], RR.StopIterationException)


def test_async_next_storage_closed(db):
    gen = db.getf_variable_changes("")
    done, out = _async_next(gen)
    assert not done.wait(0.2)
    db._journal.close()
    assert done.wait(2)
    assert isinstance(out["err"], RR.OperationAbortedException)


def test_bad_filter(db):
    with pytest.raises(RR.InvalidArgumentException, match=r"\$where is not allowed"):
        db.getf_variable_changes('{"$where": "true"}')


# Changes over Robot Raconteur


def test_changes_rr(tmp_path, monkeypatch):
    # A client's Next must go through AsyncNext, so that it holds no thread while it waits
    def blocking_next(self):
        raise AssertionError("A Robot Raconteur client must use AsyncNext")

    monkeypatch.setattr(changes.VariableChangesGenerator, "Next", blocking_next)

    node = RR.RobotRaconteurNode()
    node.SetNodeName("test_variable_changes")
    node.Init()
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    node_transport = RR.IntraTransport(node)
    node.RegisterTransport(node_transport)
    node_transport.StartServer()
    db = VariableStorageDB(f"sqlite:///{tmp_path / 'db.db'}?check_same_thread=False", node=node)
    node.RegisterService("db", "tech.pyri.variable_storage.VariableStorage", db)

    client_node = RR.RobotRaconteurNode()
    client_node.Init()
    client_node_transport = RR.IntraTransport(client_node)
    client_node.RegisterTransport(client_node_transport)
    try:
        c = client_node.ConnectService("rr+intra:///?nodename=test_variable_changes&service=db")
        names = {
            v: k for k, v in client_node.GetConstants("tech.pyri.variable_storage", c)["VariableChangeType"].items()
        }

        gen = c.getf_variable_changes('{"device": "procedure"}')
        _add(c, "procedure", "p1", _string("a"), ["procedure:pyri"], node=client_node, client=c)
        _add(c, "globals", "g1", _string("a"), [], node=client_node, client=c)
        c.setf_variable_value("procedure", "p1", _string("b"))
        res = gen.Next()
        assert res.complete
        assert _summary(res, names) == [("added", "procedure", "p1"), ("value", "procedure", "p1")]
        v = c.getf_variable("procedure", "p1")
        assert v.value.data == "b"
        assert _seconds(res.changes[-1].updated_on) == _seconds(v.info.updated_on)

        # A Next that waits over Robot Raconteur, ended by a change
        def later():
            time.sleep(0.3)
            _add(c, "procedure", "p2", _string("a"), [], node=client_node, client=c)

        th = threading.Thread(target=later)
        th.start()
        res = gen.Next()
        th.join()
        assert _summary(res, names) == [("added", "procedure", "p2")]
        gen.Close()
        with pytest.raises(RR.StopIterationException):
            gen.Next()

        with pytest.raises(RR.InvalidArgumentException, match=r"\$regex is not allowed"):
            c.getf_variable_changes('{"name": {"$regex": "p"}}')
    finally:
        client_node.Shutdown()
        node.Shutdown()
        db.close()


def test_change_uid(db, change_type_names):
    gen = db.getf_variable_changes("")
    _add(db, "dev", "var1", _string("a"))
    uid = db.getf_variable_info("dev", "var1").uid
    db.setf_variable_value("dev", "var1", _string("b"))
    db.delete_variable("dev", "var1")
    _add(db, "dev", "var2", _string("c"))
    db.delete_device("dev")
    res = gen.Next()
    assert [(change_type_names[c.change_type], c.name, c.uid) for c in res.changes][:3] == [
        ("added", "var1", uid),
        ("value", "var1", uid),
        ("deleted", "var1", uid),
    ]
    added2, reset = res.changes[3:]
    assert change_type_names[added2.change_type] == "added" and len(added2.uid) == 16 and added2.uid != uid
    assert change_type_names[reset.change_type] == "reset" and reset.uid == ""

    # Filters can use the uid
    _add(db, "dev", "var3", _string("d"))
    _add(db, "dev", "var4", _string("e"))
    uid3 = db.getf_variable_info("dev", "var3").uid
    gen = db.getf_variable_changes('{"uid": "%s"}' % uid3)
    db.setf_variable_value("dev", "var4", _string("f"))
    db.setf_variable_value("dev", "var3", _string("g"))
    assert [(c.name, c.uid) for c in gen.Next().changes] == [("var3", uid3)]


def test_rename_variable(db, node, change_type_names):
    d = new_variable_definition(
        node, None, "dev", "old", "string", _string("a"), ["display:quiet"], doc="d", reset_value=_string("r")
    )
    db.add_variable3(d, False)
    _add(db, "dev", "other", _string("o"))
    before = db.getf_variable_info("dev", "old")
    gen = db.getf_variable_changes("")
    db.rename_variable("dev", "old", "new")

    # The same variable under the new name: uid, value, reset value, tags, doc and created_on kept
    info = db.getf_variable_info("dev", "new")
    assert info.uid == before.uid and info.name == "new"
    assert db.getf_variable_value("dev", "new").data == "a"
    assert db.getf_variable_reset_value("dev", "new").data == "r"
    assert "display:quiet" in info.tags and info.doc == "d"
    assert _seconds(info.created_on) == _seconds(before.created_on)
    assert _seconds(info.updated_on) > _seconds(before.updated_on)
    assert db.getf_variable_info_by_uid(before.uid).name == "new"
    assert db.getf_variable_names("dev") == ["new", "other"]
    with pytest.raises(Exception, match="not found"):
        db.getf_variable_info("dev", "old")
    assert [v.name for v in db.query_variables('{"name": "new"}')] == ["new"]
    assert db.query_variables('{"name": "old"}') == []

    # One renamed change, with the old name
    c = gen.Next().changes
    assert [(change_type_names[x.change_type], x.name, x.old_name, x.uid) for x in c] == [
        ("renamed", "new", "old", before.uid)
    ]
    assert _seconds(c[0].updated_on) == _seconds(info.updated_on)
    # Other changes have no old name, and filters can use it
    gen = db.getf_variable_changes('{"old_name": "new"}')
    db.setf_variable_value("dev", "new", _string("b"))
    db.rename_variable("dev", "new", "newer")
    assert [(change_type_names[x.change_type], x.name, x.old_name) for x in gen.Next().changes] == [
        ("renamed", "newer", "new")
    ]

    # Refused: a name in use, a missing variable, an empty name. Renaming to the same name does nothing
    with pytest.raises(RR.InvalidOperationException, match="already exists"):
        db.rename_variable("dev", "newer", "other")
    with pytest.raises(Exception, match="not found"):
        db.rename_variable("dev", "missing", "x")
    with pytest.raises(RR.InvalidArgumentException, match="empty"):
        db.rename_variable("dev", "newer", "")
    gen = db.getf_variable_changes("")
    db.rename_variable("dev", "newer", "newer")
    db.setf_variable_value("dev", "other", _string("p"))
    assert [change_type_names[x.change_type] for x in gen.Next().changes] == ["value"]
    assert db.getf_variable_value("dev", "newer").data == "b"


def test_rename_per_configuration_variable(node, tmp_path):
    url = f"sqlite:///{tmp_path / 'vars.db'}"
    db = VariableStorageDB(url, node=node)
    db.RRServiceObjectInit(None, "")
    try:
        _add(db, "dev", "old", _string("a"))
        db.setf_variable_per_configuration("dev", "old", True)
        db.add_configuration("c2", "")
        db.setf_variable_value_for_configuration("dev", "old", "c2", _string("b"))
        uid = db.getf_variable_info("dev", "old").uid
        db.rename_variable("dev", "old", "new")
    finally:
        db.close()
    # Kept in the database, with every configuration's value
    db = VariableStorageDB(url, node=node)
    db.RRServiceObjectInit(None, "")
    try:
        assert db.getf_variable_names("dev") == ["new"]
        assert db.getf_variable_info_by_uid(uid).name == "new"
        assert db.getf_variable_configurations("dev", "new") == ["c2", "default"]
        assert db.getf_variable_value_for_configuration("dev", "new", "c2").data == "b"
        assert db.getf_variable_value("dev", "new").data == "a"
    finally:
        db.close()
