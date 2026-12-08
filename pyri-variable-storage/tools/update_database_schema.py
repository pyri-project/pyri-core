"""Write test/database_schema_v1.json, the schema of a new database, which the schema freeze test compares with.

    python tools/update_database_schema.py

Only run this together with a schema change that has its own database format version (storage.py,
PYRI_DATABASE_FORMAT_VERSION), or before format version 1 is released with PyRI 0.5.
"""

import json
import tempfile
from pathlib import Path

import RobotRaconteur as RR
import RobotRaconteurCompanion as RRC
from sqlalchemy import create_engine

from pyri.plugins import robdef as robdef_plugins
from pyri.variable_storage.schema import describe_schema
from pyri.variable_storage.storage import PYRI_DATABASE_FORMAT_VERSION, VariableStorageDB

OUT = Path(__file__).resolve().parent.parent / "test" / f"database_schema_v{PYRI_DATABASE_FORMAT_VERSION}.json"


def main():
    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "schema.db"
        VariableStorageDB(f"sqlite:///{path}", node=node).close()
        engine = create_engine(f"sqlite:///{path}")
        schema = describe_schema(engine)
        engine.dispose()
    node.Shutdown()
    OUT.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
