"""The schema freeze test: a new database's schema must match the committed copy for its format version.

Database format version 1 is frozen once PyRI 0.5 ships. If this test fails, the schema changed: either undo the
change, or bump PYRI_DATABASE_FORMAT_VERSION (with a migration or a refusal of older databases) and write the new
copy with tools/update_database_schema.py."""

import json
from pathlib import Path

import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC
from sqlalchemy import create_engine

from pyri.plugins import robdef as robdef_plugins
from pyri.variable_storage.schema import describe_schema
from pyri.variable_storage.storage import PYRI_DATABASE_APPLICATION_ID, PYRI_DATABASE_FORMAT_VERSION, VariableStorageDB


def test_schema_is_frozen(tmp_path):
    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    try:
        path = tmp_path / "schema.db"
        VariableStorageDB(f"sqlite:///{path}", node=node).close()
    finally:
        node.Shutdown()
    engine = create_engine(f"sqlite:///{path}")
    schema = describe_schema(engine)
    engine.dispose()

    expected_file = Path(__file__).parent / f"database_schema_v{PYRI_DATABASE_FORMAT_VERSION}.json"
    expected = json.loads(expected_file.read_text(encoding="utf-8"))
    assert schema["application_id"] == PYRI_DATABASE_APPLICATION_ID
    assert sorted(schema["tables"]) == sorted(expected["tables"]), "Tables were added or removed"
    for table in expected["tables"]:
        assert schema["tables"][table] == expected["tables"][table], f"Table {table} changed"
    assert schema == expected
