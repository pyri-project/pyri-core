"""The variable storage sets up new databases with a pyri_database_info table (magic, format version, angular
and linear units, ...) and, for SQLite, PyRI's application_id. It refuses databases it can't use: from before the
table (PyRI 0.4 and earlier, joint angles in degrees), from other applications, and with other format versions."""

import sqlite3
import uuid

import pytest
import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC
from sqlalchemy import create_engine

from pyri.plugins import robdef as robdef_plugins
from pyri.variable_storage import models
from pyri.variable_storage.storage import (
    PYRI_DATABASE_APPLICATION_ID,
    PYRI_DATABASE_FORMAT_VERSION,
    PYRI_DATABASE_MAGIC,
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
    info = db.database_info
    db.close()
    return info


def _info_rows(path):
    with sqlite3.connect(path) as c:
        return dict(c.execute("SELECT key, value FROM pyri_database_info"))


def _application_id(path):
    with sqlite3.connect(path) as c:
        return c.execute("PRAGMA application_id").fetchone()[0]


def test_new_database_is_set_up_and_reopens(node, tmp_path):
    path = tmp_path / "new.db"
    info = _open(node, path)
    assert info["magic"] == PYRI_DATABASE_MAGIC
    assert info["format_version"] == str(PYRI_DATABASE_FORMAT_VERSION)
    assert info["angular_units"] == "radians"
    assert info["linear_units"] == "meters"
    uuid.UUID(info["database_id"])
    assert info["created_by"].startswith("pyri-variable-storage")
    assert info["created_on"]
    assert _info_rows(path) == info
    assert _application_id(path) == PYRI_DATABASE_APPLICATION_ID == int.from_bytes(b"PyRI", "big")
    # Reopening keeps the same info
    assert _open(node, path) == info


def test_in_memory_database(node):
    db = VariableStorageDB("sqlite:///:memory:", node=node)
    assert db.database_info["magic"] == PYRI_DATABASE_MAGIC
    db.close()


def test_empty_file_is_a_new_database(node, tmp_path):
    path = tmp_path / "empty.db"
    sqlite3.connect(path).close()
    assert _open(node, path)["magic"] == PYRI_DATABASE_MAGIC


def test_database_from_before_the_info_table_is_refused(node, tmp_path):
    # PyRI 0.4 and earlier created the variable tables only, and stored joint angles in degrees
    path = tmp_path / "old.db"
    engine = create_engine(f"sqlite:///{path}")
    models.Base.metadata.create_all(
        engine, tables=[t for t in models.Base.metadata.sorted_tables if t.name != "pyri_database_info"]
    )
    engine.dispose()
    with pytest.raises(VariableStorageDatabaseError, match="PyRI 0.4 or earlier.*degrees.*radians"):
        _open(node, path)
    # Left as it was
    with sqlite3.connect(path) as c:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert "pyri_database_info" not in tables
    assert _application_id(path) == 0


def test_other_database_is_refused(node, tmp_path):
    path = tmp_path / "other.db"
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE t (x)")
    with pytest.raises(VariableStorageDatabaseError, match="not a PyRI variable database"):
        _open(node, path)


def test_other_application_id_is_refused(node, tmp_path):
    path = tmp_path / "app_id.db"
    with sqlite3.connect(path) as c:
        c.execute("PRAGMA application_id = 1234")
    with pytest.raises(VariableStorageDatabaseError, match="not a PyRI variable database"):
        _open(node, path)


def test_wrong_magic_is_refused(node, tmp_path):
    path = tmp_path / "magic.db"
    _open(node, path)
    with sqlite3.connect(path) as c:
        c.execute("UPDATE pyri_database_info SET value = 'something-else' WHERE key = 'magic'")
    with pytest.raises(VariableStorageDatabaseError, match="not a PyRI variable database"):
        _open(node, path)


@pytest.mark.parametrize(
    "version, match",
    [(str(PYRI_DATABASE_FORMAT_VERSION + 1), "newer version"), ("0", "unknown version"), ("x", "unknown version")],
)
def test_other_format_version_is_refused(node, tmp_path, version, match):
    path = tmp_path / "version.db"
    _open(node, path)
    with sqlite3.connect(path) as c:
        c.execute("UPDATE pyri_database_info SET value = ? WHERE key = 'format_version'", (version,))
    with pytest.raises(VariableStorageDatabaseError, match=match):
        _open(node, path)
