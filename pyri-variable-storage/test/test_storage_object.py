import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC
from pyri.plugins import robdef as robdef_plugins
from pyri.variable_storage.storage import VariableStorageDB
from pyri.util.variable_storage import new_variable_definition

import pytest
import os
import tempfile


def test_storage_object_basic():
    node = RR.RobotRaconteurNode()
    node.Init(1)

    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)

    db = VariableStorageDB("sqlite:///:memory:", node=node)
    db.RRServiceObjectInit(None, "")

    _run_test_on_db(node, None, db)


def test_storage_object_rr():

    with tempfile.TemporaryDirectory() as tmpdirname:
        tmpdbfile = os.path.join(tmpdirname, "tempdb.db")

        node = RR.RobotRaconteurNode()

        node.SetNodeName("test_variable_db")
        node.Init()
        node.SetLogLevelFromString("INFO")

        RRC.RegisterStdRobDefServiceTypes(node)
        robdef_plugins.register_all_plugin_robdefs(node)

        node_transport = RR.IntraTransport(node)
        node.RegisterTransport(node_transport)
        node_transport.StartServer()
        db = VariableStorageDB(f"sqlite:///{tmpdbfile}?check_same_thread=False", node=node)
        node.RegisterService("db", "tech.pyri.variable_storage.VariableStorage", db)

        client_node = RR.RobotRaconteurNode()
        client_node.Init()
        client_node.SetLogLevelFromString("INFO")

        client_node_transport = RR.IntraTransport(client_node)
        client_node.RegisterTransport(client_node_transport)

        client_db = client_node.ConnectService("rr+intra:///?nodename=test_variable_db&service=db")

        _run_test_on_db(node, client_db, client_db)

        node.Shutdown()
        client_node.Shutdown()
        db.close()


def _run_test_on_db(node, obj, db: VariableStorageDB):

    storage_consts = node.GetConstants("tech.pyri.variable_storage", obj)
    variable_persistence = storage_consts["VariablePersistence"]
    variable_protection_level = storage_consts["VariableProtectionLevel"]

    def definition(device, name, value, tags, **kwargs):
        return new_variable_definition(node, obj, device, name, "string", RR.VarValue(value, "string"), tags, **kwargs)

    # Test add_variable3
    db.add_variable3(
        definition("test_device1", "test_var1", "This is a test string", ["bundle:t1", "bundle:t2"]), False
    )
    with pytest.raises(RR.InvalidOperationException):
        db.add_variable3(
            definition("test_device1", "test_var1", "This is a test string", ["bundle:t1", "bundle:t2"]), False
        )

    db.add_variable3(definition("test_device2", "test_var1", "1342543", ["bundle:t1", "bundle:t7", "bundle:t9"]), False)

    db.add_variable3(
        definition(
            "test_device1",
            "test_var2",
            "This is another test string",
            ["bundle:t3", "bundle:t2"],
            persistence=variable_persistence["persistent"],
            reset_value=RR.VarValue("This has been reset!", "string"),
            default_protection=variable_protection_level["read_write"],
            doc="This is a doc string",
        ),
        True,
    )

    # Test filter_variables

    filter_res = db.filter_variables("test_device1", "^test_var[0-9]+$", ["bundle:t1", "bundle:t2"])

    assert set(filter_res) == set(["test_var1", "test_var2"])

    # Test getf_device_names
    device_names = db.getf_device_names()
    assert set(device_names) == set(["test_device1", "test_device2"])

    # Test getf_variable_names
    var_names = db.getf_variable_names("test_device1")
    assert set(var_names) == set(["test_var1", "test_var2"])

    # Test getf_variable_value
    test_var1 = db.getf_variable_value("test_device1", "test_var1")
    assert test_var1.data == "This is a test string"
    assert test_var1.datatype == "string"

    # Test setf_variable_value
    db.setf_variable_value("test_device1", "test_var1", RR.VarValue("This is a different test string!", "string"))
    test_var1_2 = db.getf_variable_value("test_device1", "test_var1")
    assert test_var1_2.data == "This is a different test string!"
    assert test_var1_2.datatype == "string"

    # Test getf_variable_reset_value
    test_var2_reset = db.getf_variable_reset_value("test_device1", "test_var2")
    assert test_var2_reset.data == "This has been reset!"
    assert test_var2_reset.datatype == "string"

    # Test setf_variable_reset_value
    db.setf_variable_reset_value("test_device1", "test_var2", RR.VarValue("This is a different reset!", "string"))
    test_var2_reset_2 = db.getf_variable_reset_value("test_device1", "test_var2")
    assert test_var2_reset_2.data == "This is a different reset!"
    assert test_var2_reset_2.datatype == "string"

    # Test getf_variable_tags
    test_var1_tags = db.getf_variable_tags("test_device1", "test_var1")
    assert set(test_var1_tags) == set(["bundle:t1", "bundle:t2"])

    # Test add_variable_tags
    db.add_variable_tags("test_device1", "test_var1", ["bundle:t11", "bundle:t12", "bundle:t13", "bundle:t1"])
    test_var1_tags_2 = db.getf_variable_tags("test_device1", "test_var1")
    assert set(test_var1_tags_2) == set(["bundle:t1", "bundle:t2", "bundle:t11", "bundle:t12", "bundle:t13"])

    # Test query_tag_values
    all_tags = db.query_tag_values("{}", "bundle")
    assert dict(all_tags) == {"t1": 2, "t2": 2, "t3": 1, "t7": 1, "t9": 1, "t11": 1, "t12": 1, "t13": 1}

    # Test remove_variable_tags
    db.remove_variable_tags("test_device1", "test_var1", ["bundle:t1", "bundle:t12"])
    test_var1_tags_3 = db.getf_variable_tags("test_device1", "test_var1")
    assert set(test_var1_tags_3) == set(["bundle:t2", "bundle:t11", "bundle:t13"])

    # Test clear_variable_tags
    db.clear_variable_tags("test_device1", "test_var1")
    test_var1_tags_4 = db.getf_variable_tags("test_device1", "test_var1")
    assert len(test_var1_tags_4) == 0

    # Test doc
    test_var2_doc1 = db.getf_variable_doc("test_device1", "test_var2")
    assert test_var2_doc1 == "This is a doc string"
    db.setf_variable_doc("test_device1", "test_var2", "This is a changed doc string")
    test_var2_doc2 = db.getf_variable_doc("test_device1", "test_var2")
    assert test_var2_doc2 == "This is a changed doc string"

    # Test delete_variable
    db.delete_variable("test_device1", "test_var1")
    var_names_2 = db.getf_variable_names("test_device1")
    assert set(var_names_2) == set(["test_var2"])

    # Test delete_device
    db.delete_device("test_device1")
    device_names_2 = db.getf_device_names()
    assert set(device_names_2) == set(["test_device2"])


def test_git_objref_rr(tmp_path):
    """The git functions are the objref "git", a tech.pyri.git.DatabaseGit"""
    node = RR.RobotRaconteurNode()
    node.SetNodeName("test_variable_db_git")
    node.Init()
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    transport = RR.IntraTransport(node)
    node.RegisterTransport(transport)
    transport.StartServer()
    db = VariableStorageDB(f"sqlite:///{tmp_path / 'db.db'}?check_same_thread=False", node=node)
    db.git_dir = tmp_path / "git"
    node.RegisterService("db", "tech.pyri.variable_storage.VariableStorage", db)
    client_node = RR.RobotRaconteurNode()
    client_node.Init()
    client_transport = RR.IntraTransport(client_node)
    client_node.RegisterTransport(client_transport)
    try:
        c = client_node.ConnectService("rr+intra:///?nodename=test_variable_db_git&service=db")
        git = c.get_git()
        assert client_node.GetObjectType(git) == "tech.pyri.git.DatabaseGit"
        status = git.getf_status()
        assert status.enabled and not status.configured
        s = client_node.NewStructure("tech.pyri.git.DatabaseGitSettings", git)
        s.remote_url = ""
        s.branch = ""
        s.author_name = "Cell"
        s.author_email = ""
        s.token_username = ""
        s.has_token = False
        s.extended = {}
        git.setf_settings(s)
        git.setf_token("secret")
        assert git.getf_settings().author_name == "Cell" and git.getf_settings().has_token
        r = git.snapshot("first", False, {})
        assert r.commit and not r.pushed
        assert [h.message for h in git.getf_history(0)] == ["first"]
        res = git.import_commit(r.commit, [], False, False, True, {})
        assert res.ok and res.dry_run and all(e.action == "unchanged" for e in res.entries)
    finally:
        client_node.Shutdown()
        node.Shutdown()
        db.close()
