"""Configurations and per-configuration values"""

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


def _open(node, url="sqlite:///:memory:"):
    db = VariableStorageDB(url, node=node)
    db.RRServiceObjectInit(None, "")
    return db


@pytest.fixture
def db(node):
    db = _open(node)
    yield db
    db.close()


@pytest.fixture
def names(node):
    return {v: k for k, v in node.GetConstants("tech.pyri.variable_storage")["VariableChangeType"].items()}


def _add(db, name, value, per_configuration=False, tags=(), device="globals"):
    db.add_variable3(
        new_variable_definition(
            db._node, None, device, name, "string", value, tags, per_configuration=per_configuration
        ),
        False,
    )


def _value(db, name, device="globals"):
    return db.getf_variable_value(device, name).data


def _not_found(db):
    return db._variable_configuration_value_not_found


def test_new_database_has_default(db):
    configs = db.getf_configurations()
    assert [(c.name, c.is_current) for c in configs] == [("default", True)]
    assert db.getf_current_configuration() == "default"


def test_add_and_delete_configurations(db):
    db.add_configuration("sim", "The simulator")
    db.add_configuration("real", "The real cell")
    assert [c.name for c in db.getf_configurations()] == ["default", "real", "sim"]
    assert {c.name: c.doc for c in db.getf_configurations()}["sim"] == "The simulator"
    with pytest.raises(RR.InvalidOperationException):
        db.add_configuration("sim", "")
    with pytest.raises(RR.InvalidArgumentException):
        db.add_configuration("1bad", "")
    with pytest.raises(RR.InvalidOperationException):
        db.delete_configuration("default")  # The current one
    with pytest.raises(RR.InvalidArgumentException):
        db.delete_configuration("missing")
    with pytest.raises(RR.InvalidArgumentException):
        db.setf_current_configuration("missing")
    db.delete_configuration("real")
    assert [c.name for c in db.getf_configurations()] == ["default", "sim"]


def test_per_configuration_values(db):
    db.add_configuration("sim", "")
    _add(db, "plain", "p")
    _add(db, "speed", "real speed", per_configuration=True)
    info = db.getf_variable_info("globals", "speed")
    assert info.per_configuration and info.configuration == "default"
    plain = db.getf_variable_info("globals", "plain")
    assert not plain.per_configuration and plain.configuration == ""

    db.setf_current_configuration("sim")
    assert db.getf_current_configuration() == "sim"
    assert [(c.name, c.is_current) for c in db.getf_configurations()] == [("default", False), ("sim", True)]
    assert _value(db, "plain") == "p"  # The same in every configuration
    with pytest.raises(_not_found(db)) as e:
        _value(db, "speed")
    assert "default" in str(e.value)
    with pytest.raises(_not_found(db)):
        db.getf_variable("globals", "speed")

    # Writing writes the current configuration's value (and its reset value, the first time)
    db.setf_variable_value("globals", "speed", RR.VarValue("sim speed", "string"))
    assert _value(db, "speed") == "sim speed"
    assert db.getf_variable_reset_value("globals", "speed").data == "sim speed"
    assert db.getf_variable_configurations("globals", "speed") == ["default", "sim"]
    assert db.getf_variable_info("globals", "speed").configuration == "sim"

    db.setf_current_configuration("default")
    assert _value(db, "speed") == "real speed"
    assert db.getf_variable_reset_value("globals", "speed").data == "real speed"

    # The advanced functions, for a configuration that isn't current
    assert db.getf_variable_value_for_configuration("globals", "speed", "sim").data == "sim speed"
    assert db.getf_variable_value_for_configuration("globals", "plain", "sim").data == "p"
    db.setf_variable_value_for_configuration("globals", "speed", "sim", RR.VarValue("sim 2", "string"))
    assert db.getf_variable_value_for_configuration("globals", "speed", "sim").data == "sim 2"
    assert _value(db, "speed") == "real speed"
    with pytest.raises(RR.InvalidOperationException):
        db.setf_variable_value_for_configuration("globals", "plain", "sim", RR.VarValue("x", "string"))
    with pytest.raises(RR.InvalidArgumentException):
        db.getf_variable_value_for_configuration("globals", "speed", "missing")
    db.delete_variable_value_for_configuration("globals", "speed", "sim")
    assert db.getf_variable_configurations("globals", "speed") == ["default"]
    with pytest.raises(_not_found(db)):
        db.getf_variable_value_for_configuration("globals", "speed", "sim")
    assert db.getf_variable_configurations("globals", "plain") == []

    assert db.query_variables_count('{"per_configuration": true}') == 1


def test_converting(db):
    db.add_configuration("sim", "")
    _add(db, "v", "a")
    db.setf_variable_per_configuration("globals", "v", True)
    assert db.getf_variable_configurations("globals", "v") == ["default"]
    assert _value(db, "v") == "a"
    db.setf_variable_value_for_configuration("globals", "v", "sim", RR.VarValue("b", "string"))

    # Back to plain: the current configuration's value stays
    db.setf_current_configuration("sim")
    db.setf_variable_per_configuration("globals", "v", False)
    assert not db.getf_variable_info("globals", "v").per_configuration
    assert db.getf_variable_configurations("globals", "v") == []
    db.setf_current_configuration("default")
    assert _value(db, "v") == "b"

    # With no value in the current configuration, it can't go back to plain
    db.setf_variable_per_configuration("globals", "v", True)
    db.setf_current_configuration("sim")
    with pytest.raises(_not_found(db)):
        db.setf_variable_per_configuration("globals", "v", False)
    assert db.getf_variable_info("globals", "v").per_configuration


def test_deleting_removes_values(db):
    db.add_configuration("sim", "")
    _add(db, "v", "a", per_configuration=True)
    db.setf_variable_value_for_configuration("globals", "v", "sim", RR.VarValue("b", "string"))
    db.delete_configuration("sim")
    assert db.getf_variable_configurations("globals", "v") == ["default"]
    db.delete_variable("globals", "v")
    from pyri.variable_storage import models

    assert db._session.query(models.VariableValue).count() == 0


def test_changes(db, names):
    db.add_configuration("sim", "")
    _add(db, "v", "a", per_configuration=True)
    _add(db, "plain", "p")
    gen = db.getf_variable_changes('{"device": "globals"}')
    db.setf_variable_value_for_configuration("globals", "v", "sim", RR.VarValue("b", "string"))
    db.setf_current_configuration("sim")
    db.setf_variable_value("globals", "v", RR.VarValue("c", "string"))
    res = gen.Next()
    got = [(names[c.change_type], c.device, c.name, c.configuration) for c in res.changes]
    # Configuration changes pass any filter, as reset changes do
    assert got == [
        ("value", "globals", "v", "sim"),
        ("configuration", "", "", "sim"),
        ("value", "globals", "v", "sim"),
        ("value", "globals", "v", "sim"),
    ]
    gen.Close()


def test_refused_while_a_program_runs(db):
    db.add_configuration("sim", "")
    _add(db, "program_master_running", "main", tags=["system:program_running"], device="program")
    with pytest.raises(RR.InvalidOperationException):
        db.setf_current_configuration("sim")
    db.delete_variable("program", "program_master_running")
    db.setf_current_configuration("sim")


def test_current_configuration_survives_restart(node, tmp_path):
    url = f"sqlite:///{tmp_path / 'db.sqlite'}"
    db = _open(node, url)
    db.add_configuration("sim", "")
    _add(db, "v", "real", per_configuration=True)
    db.setf_current_configuration("sim")
    db.setf_variable_value("globals", "v", RR.VarValue("sim", "string"))
    db.close()
    db = _open(node, url)
    assert db.getf_current_configuration() == "sim"
    assert _value(db, "v") == "sim"
    assert db.getf_variable_value_for_configuration("globals", "v", "default").data == "real"
    db.close()
