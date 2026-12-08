"""The variable storage stamps new SQLite databases with PyRI's application_id and database version, and refuses
databases it can't use: from before versioning (joint angles in degrees), from other applications, and from other
database versions."""

import sqlite3

import pytest
import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC
from sqlalchemy import create_engine

from pyri.plugins import robdef as robdef_plugins
from pyri.variable_storage import models
from pyri.variable_storage.storage import (
    PYRI_DATABASE_APPLICATION_ID,
    PYRI_DATABASE_VERSION,
    VariableStorageDB,
    VariableStorageDatabaseError,
)


@pytest.fixture(scope="module")
def node():
    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    yield node
    node.Shutdown()


def _open(node, path):
    db = VariableStorageDB(f"sqlite:///{path}?check_same_thread=False", node=node)
    db.close()


def _header(path):
    with sqlite3.connect(path) as c:
        return c.execute("PRAGMA application_id").fetchone()[0], c.execute("PRAGMA user_version").fetchone()[0]


def test_new_database_is_stamped_and_reopens(node, tmp_path):
    path = tmp_path / "new.db"
    _open(node, path)
    assert _header(path) == (PYRI_DATABASE_APPLICATION_ID, PYRI_DATABASE_VERSION)
    assert PYRI_DATABASE_APPLICATION_ID == int.from_bytes(b"PyRI", "big")
    _open(node, path)
    assert _header(path) == (PYRI_DATABASE_APPLICATION_ID, PYRI_DATABASE_VERSION)


def test_in_memory_database(node):
    VariableStorageDB("sqlite:///:memory:", node=node).close()


def test_empty_file_is_a_new_database(node, tmp_path):
    path = tmp_path / "empty.db"
    sqlite3.connect(path).close()
    _open(node, path)
    assert _header(path) == (PYRI_DATABASE_APPLICATION_ID, PYRI_DATABASE_VERSION)


def test_database_from_before_versioning_is_refused(node, tmp_path):
    # PyRI 0.3 and earlier created the tables without the header fields, and stored joint angles in degrees
    path = tmp_path / "old.db"
    models.Base.metadata.create_all(create_engine(f"sqlite:///{path}"))
    with pytest.raises(VariableStorageDatabaseError, match="PyRI 0.3 or earlier.*degrees.*radians"):
        _open(node, path)
    # Left as it was
    assert _header(path) == (0, 0)


def test_other_application_database_is_refused(node, tmp_path):
    path = tmp_path / "other.db"
    with sqlite3.connect(path) as c:
        c.execute("PRAGMA application_id = 1234")
        c.execute("CREATE TABLE t (x)")
    with pytest.raises(VariableStorageDatabaseError, match="not a PyRI variable database"):
        _open(node, path)


def test_unversioned_database_with_other_tables_is_refused(node, tmp_path):
    path = tmp_path / "tables.db"
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE t (x)")
    with pytest.raises(VariableStorageDatabaseError, match="not a PyRI variable database"):
        _open(node, path)


@pytest.mark.parametrize("version, match", [(PYRI_DATABASE_VERSION + 1, "newer version"), (0, "unknown version")])
def test_other_database_version_is_refused(node, tmp_path, version, match):
    path = tmp_path / "version.db"
    _open(node, path)
    with sqlite3.connect(path) as c:
        c.execute(f"PRAGMA user_version = {version}")
    with pytest.raises(VariableStorageDatabaseError, match=match):
        _open(node, path)
