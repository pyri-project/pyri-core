"""A description of a database's schema, for the schema freeze test (test/test_database_schema.py).

Database format version 1 is frozen once PyRI 0.5 ships: a new database's schema must stay what
test/database_schema_v1.json records. Change the schema only together with a new format version, then update the
file with tools/update_database_schema.py.
"""

import sqlalchemy


def describe_schema(engine) -> dict:
    """Tables (columns, primary key, unique constraints, indexes, foreign keys) and, for SQLite, application_id"""
    res = {"tables": {}}
    with engine.connect() as conn:
        insp = sqlalchemy.inspect(conn)
        for table in sorted(insp.get_table_names()):
            pk = insp.get_pk_constraint(table)
            res["tables"][table] = {
                "columns": [
                    {
                        "name": c["name"],
                        "type": str(c["type"]),
                        "nullable": bool(c["nullable"]),
                    }
                    for c in insp.get_columns(table)
                ],
                "primary_key": list(pk.get("constrained_columns") or []),
                "unique": sorted(
                    [
                        {"name": u["name"], "columns": list(u["column_names"])}
                        for u in insp.get_unique_constraints(table)
                    ],
                    key=lambda u: (u["name"] or "", u["columns"]),
                ),
                "indexes": sorted(
                    [
                        {"name": i["name"], "columns": list(i["column_names"]), "unique": bool(i["unique"])}
                        for i in insp.get_indexes(table)
                    ],
                    key=lambda i: i["name"] or "",
                ),
                "foreign_keys": sorted(
                    [
                        {
                            "columns": list(f["constrained_columns"]),
                            "table": f["referred_table"],
                            "referred_columns": list(f["referred_columns"]),
                            "ondelete": (f.get("options") or {}).get("ondelete"),
                        }
                        for f in insp.get_foreign_keys(table)
                    ],
                    key=lambda f: f["columns"],
                ),
            }
        if engine.dialect.name == "sqlite":
            res["application_id"] = conn.exec_driver_sql("PRAGMA application_id").scalar()
    return res
