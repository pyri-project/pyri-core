"""A consistent copy of the database, to export from.

The service copies its SQLite database with the SQLite backup API while it holds the storage lock: every change goes
through the lock and is committed before the lock is released, so the copy is one committed state. Copying a
database file takes milliseconds per megabyte; the export then reads the copy, and the lock is free meanwhile.
"""

import sqlite3

from pyri.util.database_tree import DatabaseTreeError


def snapshot_connection(dbapi_connection, dest_path) -> None:
    """Copy an open sqlite3 connection's database to dest_path"""
    dst = sqlite3.connect(str(dest_path))
    try:
        dbapi_connection.backup(dst)
    finally:
        dst.close()


def snapshot_session(session, dest_path) -> None:
    """Copy the database of an SQLAlchemy session (CALL with the storage lock held) to dest_path. The session's own
    connection is used, so an in-memory database works too"""
    conn = session.connection()
    if conn.engine.dialect.name != "sqlite":
        raise DatabaseTreeError(
            f"Database snapshots need SQLite: this database is {conn.engine.dialect.name}. Export from an SQLite "
            "database"
        )
    raw = conn.connection
    dbapi = getattr(raw, "driver_connection", None) or raw.dbapi_connection
    snapshot_connection(dbapi, dest_path)


def snapshot_file(db_path, dest_path) -> None:
    """Copy a database file, opened read-only, to dest_path (for exports without the service). The copy is
    consistent even while another process writes the database"""
    from pathlib import Path

    p = Path(db_path).resolve()
    if not p.is_file():
        raise DatabaseTreeError(f"{db_path} doesn't exist")
    src = sqlite3.connect(f"{p.as_uri()}?mode=ro", uri=True)
    try:
        snapshot_connection(src, dest_path)
    finally:
        src.close()
