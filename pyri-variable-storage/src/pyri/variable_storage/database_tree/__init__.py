"""Database trees: the variable database as a folder of files for git, and back (see doc/database_tree.md).

- snapshot: a consistent copy of an SQLite database (the backup API), taken under the storage lock.
- codec: values to payload files and back, with the pyri.plugins.database_value_format plugins.
- export: a database (a snapshot copy) to a tree.
- importer: a tree into the live database: a plan (what each entry would do), then one transaction.
- service: the variable storage service functions (export_database_tree, import_database_tree, ...).
- git_service: the service's git functions (snapshot, history, import from a commit).

The file layout and the helpers the clients share are in pyri.util.database_tree.
"""
