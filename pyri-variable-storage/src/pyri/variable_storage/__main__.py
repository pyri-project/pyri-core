import sys
import RobotRaconteur as RR

RRN = RR.RobotRaconteurNode.s
import RobotRaconteurCompanion as RRC
from .storage import VariableStorageDB, VariableStorageDatabaseError
import argparse
from RobotRaconteurCompanion.Util.InfoFileLoader import InfoFileLoader
from RobotRaconteurCompanion.Util.AttributesUtil import AttributesUtil
from pyri.plugins import robdef as robdef_plugins
from pyri.util.service_setup import PyriServiceNodeSetup, PyriService_NodeSetup_Default_Flags
import importlib.metadata

PyriService_VariableStorage_NodeSetup_Default_Flags = (
    PyriService_NodeSetup_Default_Flags | RR.RobotRaconteurNodeSetupFlags_JUMBO_MESSAGE
)


def main():
    parser = argparse.ArgumentParser(description="PyRI Variable Storage Service Node")
    parser_group = parser.add_mutually_exclusive_group(required=True)
    parser_group.add_argument("--db-file", type=str, default=None, help="Variable database filename")
    parser_group.add_argument(
        "--db-url", type=str, default=None, help="SQLAlchemy connections string (use --db-file for SQLite)"
    )

    # Add version here so it doesn't raise an error...
    version1 = importlib.metadata.version("pyri-variable-storage")
    parser.add_argument("-V", "--version", action="version", version=f"%(prog)s {version1}")
    parser.add_argument(
        "--max-transfer-mb",
        type=float,
        default=64,
        help="The largest file of variables to import or export, in MiB (default 64)",
    )
    parser.add_argument(
        "--max-tree-mb",
        type=float,
        default=1024,
        help="The largest database tree (zip) to export or import, in MiB (default 1024)",
    )
    git_group = parser.add_mutually_exclusive_group()
    git_group.add_argument(
        "--git-dir",
        type=str,
        default=None,
        help="The folder for database snapshots in git (default: <db file>.pyri-git next to the database file)",
    )
    git_group.add_argument("--no-git", action="store_true", help="Turn off database snapshots in git")
    args, _ = parser.parse_known_args()

    if args.db_file:
        db_url = f"sqlite:///{args.db_file}?check_same_thread=False"
    else:
        db_url = args.db_url

    try:
        db = VariableStorageDB(db_url, node=RRN)
    except VariableStorageDatabaseError as e:
        # A clear message instead of a traceback: the user must choose another database
        print(f"Variable storage: {e}", file=sys.stderr)
        sys.exit(1)

    db.max_transfer_size = int(args.max_transfer_mb * 1024 * 1024)
    db._database_tree.max_tree_size = int(args.max_tree_mb * 1024 * 1024)
    if not args.no_git:
        from .database_tree.git_service import default_git_dir

        db.git_dir = args.git_dir or default_git_dir(args.db_file)

    with PyriServiceNodeSetup(
        "tech.pyri.variable_storage",
        59901,
        flags=PyriService_VariableStorage_NodeSetup_Default_Flags,
        default_info=(__package__, "pyri_variable_storage_default_info.yml"),
        arg_parser=parser,
        no_device_manager=True,
        register_plugin_robdef=True,
    ) as service_node_setup:
        extra_imports = RRN.GetRegisteredServiceTypes()
        db.device_info = service_node_setup.device_info_struct

        service_ctx = service_node_setup.register_service(
            "variable_storage", "tech.pyri.variable_storage.VariableStorage", db
        )
        for e in extra_imports:
            service_ctx.AddExtraImport(e)

        service_node_setup.wait_exit()

        db.close()


if __name__ == "__main__":
    sys.exit(main() or 0)
