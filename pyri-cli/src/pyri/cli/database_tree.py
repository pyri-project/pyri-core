"""pyri-cli db: the variable database as a folder of files for git (a database tree), and back.

    pyri-cli db export cell_project                     write the tree to a folder (add, change, delete files)
    pyri-cli db export cell_project --commit -m "msg"   ... and commit it (the folder is a git work tree)
    pyri-cli db export cell_project --commit --push     ... and push it
    pyri-cli db export --repo git@github.com:me/cell.git    straight to a git server (a cached working copy)
    pyri-cli db import cell_project --dry-run           what would change
    pyri-cli db import cell_project -s variables/procedure/ --overwrite   only the procedures
    pyri-cli db import --repo URL --ref v1.2 -s globals/home_pose --overwrite
    pyri-cli db export tree --database pyri.db          without the service: read the database file
    pyri-cli db import tree --database new.db           restore into a database file (stop the service first), or
                                                        make a new one from a tree
    pyri-cli db check tree                              check a tree (one another tool wrote, say) without a database
    pyri-cli db formats                                 the payload file formats

The layout is in doc/database_tree.md. git commands use your own git setup: SSH keys, credential helpers.
"""

import sys
import tempfile
from pathlib import Path

from pyri.util import database_tree as dt

from .transfer import DEFAULT_DEVICE_MANAGER_URL, TransferError, connect_variable_storage

# Exports and imports of large databases take a while
REQUEST_TIMEOUT_MS = 600000


def add_arguments(subparsers):
    g = subparsers.add_parser("db", help="Export and import the variable database as files for git")
    sub = g.add_subparsers(dest="db_command", required=True)

    def common(p):
        p.add_argument(
            "--device-manager-url",
            default=DEFAULT_DEVICE_MANAGER_URL,
            help=f"Robot Raconteur URL of the device manager (default {DEFAULT_DEVICE_MANAGER_URL})",
        )
        p.add_argument("--timeout", type=float, default=10, help="Connection timeout in seconds (default 10)")
        p.add_argument(
            "--database",
            default=None,
            help="Work on this SQLite database file, without the service (import: stop the service first)",
        )

    def repo(p, ref):
        p.add_argument(
            "--repo",
            default=None,
            help="A git server URL, or the path of a bare repository (made if needed): use a working copy of it instead "
            "of a folder",
        )
        p.add_argument("--branch", default="main", help="The branch of --repo (default main)")
        if ref:
            p.add_argument(
                "--ref", default=None, help="The commit, tag or branch of --repo to import (default the branch)"
            )

    f = sub.add_parser("formats", help="List the payload file formats")
    common(f)

    e = sub.add_parser("export", help="Write the database to a folder (or a git server) as files")
    e.add_argument("folder", nargs="?", help="The folder (made if needed). Not with --repo")
    e.add_argument("--include-temporary", action="store_true", help="Export temporary variables too")
    e.add_argument(
        "--include-timestamps",
        action="store_true",
        help="Write when and by whom each variable was last changed (an exact backup; by default git's history records "
        "it, and an import from git gets it back from there)",
    )
    e.add_argument(
        "--b64-threshold",
        type=int,
        default=dt.DEFAULT_B64_THRESHOLD,
        help=f"Write numeric arrays longer than this as base64 (default {dt.DEFAULT_B64_THRESHOLD}; -1 never)",
    )
    e.add_argument("--lfs", action="store_true", help="Store binary files (images) with git LFS")
    e.add_argument("--no-verify", action="store_true", help="Don't check that each value's files read back exactly")
    e.add_argument("--commit", action="store_true", help="Commit the files (the folder must be a git work tree)")
    e.add_argument("-m", "--message", default="PyRI database snapshot", help="The commit message")
    e.add_argument("--push", action="store_true", help="Push the commit (with --commit)")
    e.add_argument("--no-push", action="store_true", help="--repo: commit, but don't push")
    repo(e, False)
    common(e)

    i = sub.add_parser("import", help="Import a tree (a folder or a zip file, or a git server) into the database")
    i.add_argument("source", nargs="?", help="The folder or zip file. Not with --repo")
    i.add_argument(
        "-s",
        "--select",
        action="append",
        default=None,
        help="Only these entries (repeatable): a path or path prefix (variables/procedure/), a glob, or device/name",
    )
    i.add_argument("--overwrite", action="store_true", help="Replace entries that differ from the database")
    i.add_argument("--prune", action="store_true", help="Delete the selected variables that the tree doesn't have")
    i.add_argument("--dry-run", action="store_true", help="Only show what would change")
    i.add_argument(
        "--set-current-configuration", action="store_true", help="Make the tree's current configuration current"
    )
    i.add_argument("-v", "--verbose", action="store_true", help="List the unchanged entries too")
    repo(i, True)
    common(i)

    c = sub.add_parser(
        "check",
        help="Check a tree (a folder or a zip file, or a git server) without a database: import it into an empty "
        "database in memory and report the errors",
    )
    c.add_argument("source", nargs="?", help="The folder or zip file. Not with --repo")
    c.add_argument("-v", "--verbose", action="store_true", help="List every entry, not only the errors")
    repo(c, True)


def main(args, var_storage=None, node=None, out=print):
    """Run a db command. var_storage and node: a variable storage (client) and node to use instead of connecting (for
    tests). Returns the exit code"""
    try:
        if args.db_command in ("export", "import", "check"):
            _check_target(args)
        if args.db_command == "check":
            return _check(args, out)
        if args.database:
            return _offline(args, out)
        if var_storage is None:
            import RobotRaconteur as RR

            with RR.ClientNodeSetup(argv=[]):
                RR.RobotRaconteurNode.s.RequestTimeout = REQUEST_TIMEOUT_MS
                client = connect_variable_storage(args.device_manager_url, args.timeout)
                return _run(args, client, RR.RobotRaconteurNode.s, out)
        return _run(args, var_storage, node, out)
    except (TransferError, dt.DatabaseTreeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def _check_target(args):
    target = args.folder if args.db_command == "export" else args.source
    if args.repo and target:
        raise TransferError("Give a folder or --repo, not both")
    if not args.repo and not target:
        raise TransferError("Give a folder" + (" or zip file" if args.db_command != "export" else "") + ", or --repo")
    if args.db_command == "export" and args.push and not (args.commit or args.repo):
        raise TransferError("--push needs --commit")


def _message(e):
    lines = [x for x in str(e).splitlines() if x.strip()]
    return lines[-1] if lines else type(e).__name__


def _export_options(args) -> dict:
    return {
        "include_temporary": bool(args.include_temporary),
        "include_timestamps": bool(args.include_timestamps),
        "b64_threshold": int(args.b64_threshold),
        "lfs": bool(args.lfs),
        "verify": not args.no_verify,
    }


def _rr_options(d: dict):
    import RobotRaconteur as RR

    types = {bool: "bool", int: "int32", str: "string"}
    return {k: RR.VarValue(v, types[type(v)]) for k, v in d.items()}


def _run(args, var_storage, node, out):
    import RobotRaconteur as RR

    cmd = args.db_command
    try:
        if cmd == "formats":
            for f in var_storage.getf_database_value_formats():
                src = f"{f.package} {f.version}".strip() or f.plugin
                out(f"{f.format:14} {f.display_name} ({', '.join(f.extensions)}; {src})")
            return 0
        if cmd == "export":
            return _write(args, _receive_tree(var_storage, _rr_options(_export_options(args)), out), out)
        tree = _read_source(args, out)
        return _import_online(args, var_storage, node, tree, out)
    except AttributeError as e:
        if "database" in str(e):
            raise TransferError("The variable storage service is too old for database trees: update PyRI") from None
        raise
    except RR.RobotRaconteurException as e:
        raise TransferError(_message(e)) from None


def _receive_tree(var_storage, options, out):
    from pyri.util.variable_files import receive_file

    data, info = receive_file(var_storage.export_database_tree(options))
    warnings = []
    ext = getattr(info, "extended", None) or {}
    if "warnings" in ext:
        w = ext["warnings"]
        warnings = list(getattr(w, "data", w) or [])
    for w in warnings:
        out(f"Warning: {w}")
    return dt.read_zip(data)


def _write(args, tree, out) -> int:
    from pyri.util import database_git as dg

    if args.repo:
        repo = _repo(args)
        r = dt.sync_folder(repo.path, tree)
        out(_sync_summary(r, args.repo))
        commit = repo.commit(args.message)
        if commit is None:
            out("Nothing to commit")
        else:
            out(f"Committed {commit[:12]}")
        if not args.no_push and repo.has_commits():
            if not repo.push(args.branch):
                raise TransferError("The push was rejected: the remote changed meanwhile. Run the export again")
            out(f"Pushed to {args.repo} ({args.branch})")
        return 0
    folder = Path(args.folder)
    r = dt.sync_folder(folder, tree)
    out(_sync_summary(r, folder))
    if args.commit:
        repo = dg.GitRepo(folder)
        if repo.run("rev-parse", "--is-inside-work-tree", check=False).returncode != 0:
            raise TransferError(f"{folder} isn't in a git work tree: run git init there first")
        try:
            if args.lfs:
                repo.install_lfs()
            commit = repo.commit(args.message)
            out("Nothing to commit" if commit is None else f"Committed {commit[:12]}")
            if args.push:
                branch = repo.run("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
                r = repo.run("push", "origin", f"HEAD:refs/heads/{branch}", check=False)
                if r.returncode != 0:
                    raise TransferError(f"git push failed: {_message(r.stderr)}")
                out(f"Pushed {branch}")
        except dg.GitError as e:
            raise TransferError(str(e)) from None
    return 0


def _sync_summary(r, where) -> str:
    return f"Wrote {where}: {len(r.added)} added, {len(r.changed)} changed, {len(r.deleted)} deleted file(s)"


def _repo(args):
    """The cached working copy of --repo, fetched and on the branch"""
    import platformdirs

    from pyri.util import database_git as dg

    try:
        url = dg.check_remote_url(args.repo)
        branch = dg.check_branch(args.branch)
    except ValueError as e:
        raise TransferError(str(e)) from None
    path = dg.clone_dir(Path(platformdirs.user_cache_dir("pyri")) / "database-git", url, branch)
    repo = dg.GitRepo(path)
    lfs = bool(getattr(args, "lfs", False))
    try:
        repo.ensure(url)
        if lfs or dg.lfs_available():
            # Files stored with LFS are committed, pushed, checked out and archived as content
            repo.install_lfs()
        exists = repo.fetch(branch)
        repo.update(branch, exists)
    except dg.GitError as e:
        raise TransferError(str(e)) from None
    repo.remote_exists = exists
    return repo


def _read_source(args, out):
    from pyri.util import database_git as dg

    if args.repo:
        repo = _repo(args)
        try:
            if args.ref:
                ref = repo.fetch_ref(args.ref) if repo.remote_exists else args.ref
            else:
                ref = f"refs/remotes/origin/{args.branch}" if repo.remote_exists else "HEAD"
            data = repo.archive(ref)
            history = repo.file_history(ref)
        except (dg.GitError, ValueError) as e:
            raise TransferError(str(e)) from None
        tree = dt.read_zip(data)
        # Variables without timestamps (the default) get them from the history
        dg.fill_times(tree, history)
        return tree
    p = Path(args.source)
    if p.is_dir():
        tree = dt.read_folder(p)
        # A folder in a git working copy: variables without timestamps get them from its history, unless they have
        # changes not committed yet
        try:
            found = dg.folder_history(p)
        except dg.GitError as e:
            out(f"Warning: can't read the git history of {p}: {e}")
            found = None
        if found is not None:
            dg.fill_times(tree, *found)
        return tree
    if not p.is_file():
        raise TransferError(f"{p} doesn't exist")
    return dt.read_zip(p.read_bytes())


def _import_online(args, var_storage, node, tree, out) -> int:
    import RobotRaconteur as RR

    from pyri.util.variable_files import send_file

    if node is None:
        node = RR.RobotRaconteurNode.s
    options = _rr_options({"set_current_configuration": bool(args.set_current_configuration)})
    gen = var_storage.import_database_tree(args.select or [], args.overwrite, args.prune, args.dry_run, options)
    data = dt.zip_bytes(tree)
    # The structures are made for the client's connection (None: an in-process service object)
    client = var_storage if hasattr(var_storage, "rrinnerstub") else None
    res = send_file(node, client, gen, data, "pyri_database.zip", "pyri-database-tree", "application/zip")
    return _report(args, res.entries, res.warnings, res.ok, res.applied, out)


def _report(args, entries, warnings, ok, applied, out) -> int:
    counts = {}
    for e in entries:
        counts[e.action] = counts.get(e.action, 0) + 1
        if e.action == "unchanged" and not args.verbose:
            continue
        label = e.path
        out(f"{e.action:9} {label}" + (f": {e.message}" if e.message else ""))
    for w in warnings:
        out(f"Warning: {w}")
    summary = ", ".join(f"{n} {a}" for a, n in sorted(counts.items())) or "nothing selected"
    if not ok and args.dry_run and not counts.get("error"):
        # Only the changed entries stop the import: a plan, not a failure
        out(f"Dry run: {summary}; the changed entries need --overwrite")
        return 0
    if not ok:
        if counts.get("error"):
            out(f"Nothing imported: {counts['error']} error(s) ({summary})")
        else:
            out(f"Nothing imported: entries differ from the database: use --overwrite to replace them ({summary})")
        return 1
    if args.dry_run:
        out(f"Dry run: {summary}")
    elif applied:
        out(f"Imported: {summary}")
    else:
        out(f"Nothing to import: {summary}")
    return 0


# --- Without the service


def _local_node():
    import RobotRaconteur as RR
    import RobotRaconteurCompanion as RRC

    from pyri.plugins import robdef as robdef_plugins

    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    return node


def _offline(args, out) -> int:
    try:
        import pyri.variable_storage.storage  # noqa: F401
    except ImportError:
        raise TransferError("--database needs the pyri-variable-storage package") from None
    path = Path(args.database)
    node = _local_node()
    try:
        if args.db_command == "export":
            if not path.is_file():
                raise TransferError(f"{path} doesn't exist")
            return _write(args, _offline_export(node, path, _export_options(args), out), out)
        if args.db_command == "import":
            tree = _read_source(args, out)
            # A new file is a new project: it's removed again when the import fails (or is a dry run)
            new = not path.exists()
            if new and not path.parent.is_dir():
                raise TransferError(f"The folder {path.parent} doesn't exist")
            if new:
                # The new project starts in the tree's current configuration
                args.set_current_configuration = True
            res = None
            try:
                res = _import_local(node, f"sqlite:///{path}", tree, args)
            finally:
                if new and not (res is not None and res.applied):
                    path.unlink(missing_ok=True)
            if new and res.applied:
                out(f"Made the database {path}")
            return _report(args, res.entries, res.warnings, res.ok, res.applied, out)
        from pyri.plugins.database_value_format import get_all_database_value_formats

        for fid, f in sorted(get_all_database_value_formats().items()):
            out(f"{fid:14} {f.info.display_name} ({', '.join(f.info.extensions)}; {f.package} {f.version})")
        return 0
    finally:
        node.Shutdown()


def _import_local(node, url, tree, args, dry_run=None, overwrite=None):
    """Import the tree into the database at url, without the service. Returns the importer's result"""
    import RobotRaconteur as RR

    from pyri.variable_storage.storage import VariableStorageDB, VariableStorageDatabaseError

    try:
        db = VariableStorageDB(url, node=node)
    except VariableStorageDatabaseError as e:
        raise TransferError(str(e)) from None
    try:
        db.RRServiceObjectInit(None, "")
        try:
            return db._database_tree.import_tree(
                tree,
                getattr(args, "select", None) or [],
                args.overwrite if overwrite is None else overwrite,
                getattr(args, "prune", False),
                args.dry_run if dry_run is None else dry_run,
                {"set_current_configuration": bool(getattr(args, "set_current_configuration", False))},
            )
        except RR.RobotRaconteurException as e:
            raise TransferError(_message(e)) from None
    finally:
        db.close()


def _check(args, out) -> int:
    """db check: a dry-run import of the tree into an empty database in memory"""
    try:
        import pyri.variable_storage.storage  # noqa: F401
    except ImportError:
        raise TransferError("db check needs the pyri-variable-storage package") from None
    tree = _read_source(args, out)
    node = _local_node()
    try:
        res = _import_local(node, "sqlite:///:memory:", tree, args, dry_run=True, overwrite=True)
    finally:
        node.Shutdown()
    errors = 0
    for e in res.entries:
        if e.action == "error":
            errors += 1
        elif not args.verbose:
            continue
        out(f"{e.action:9} {e.path}" + (f": {e.message}" if e.message else ""))
    for w in res.warnings:
        out(f"Warning: {w}")
    if errors:
        out(f"{errors} error(s) in {len(res.entries)} entries")
        return 1
    out(f"OK: {len(res.entries)} entries")
    return 0


def _offline_export(node, path, options, out):
    from robotraconteur_json import TypeRegistry

    from pyri.plugins.database_value_format import get_all_database_value_formats
    from pyri.variable_storage.database_tree.codec import ValueCodec
    from pyri.variable_storage.database_tree.export import ExportOptions, export_database_file
    from pyri.variable_storage.database_tree.snapshot import snapshot_file
    from pyri.variable_storage.storage import VariableStorageDatabaseError

    eo = ExportOptions(options)
    codec = ValueCodec(
        node, TypeRegistry.from_node(node), get_all_database_value_formats(), {"b64_threshold": eo.b64_threshold}
    )
    with tempfile.TemporaryDirectory(prefix="pyri-db-snapshot-") as d:
        copy = Path(d) / "snapshot.db"
        snapshot_file(path, copy)
        try:
            tree, warnings = export_database_file(copy, codec, eo)
        except (VariableStorageDatabaseError, ValueError) as e:
            raise TransferError(str(e)) from None
    for w in warnings:
        out(f"Warning: {w}")
    return tree
