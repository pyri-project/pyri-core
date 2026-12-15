"""pyri-cli db git: database snapshots in git, kept by the variable storage service on the PyRI computer (the WebUI's
Git dialog). Unlike db export/import --repo, git runs in the service, with its settings and token."""

import argparse
import sys
from collections import Counter

from . import live

TOKEN_HELP = "Pipe the token on standard input, such as: pyri-cli db git set-token < token.txt"


def add_arguments(db_sub):
    """db_sub: the db group's subparsers"""
    g = db_sub.add_parser(
        "git",
        help="Database snapshots in git, kept by the PyRI service (the WebUI's Git dialog)",
        description="Database snapshots in git, kept by the variable storage service on the PyRI computer with its own "
        "remote, branch, author and token: the WebUI's Git dialog. (db export and import --repo run git here instead.)",
    )
    sub = g.add_subparsers(dest="git_command", required=True)

    live.add_command(sub, "status", "Whether snapshots in git can be used, and why not", status)

    p = live.add_command(
        sub, "settings", "Print the git settings; with options, change those (the others are kept)", settings
    )
    p.add_argument(
        "--remote-url",
        default=None,
        metavar="URL",
        help='The remote: https://github.com/org/repo.git, a folder on the PyRI computer, or "" for none',
    )
    p.add_argument("--branch", default=None)
    p.add_argument("--author-name", default=None)
    p.add_argument("--author-email", default=None)
    p.add_argument(
        "--token-username", default=None, help="The user name sent with the token (GitHub and GitLab ignore it)"
    )
    _tree_options(p, "Store images with git LFS", "Write when and by whom each variable was last changed")

    live.add_command(sub, "set-token", f"Set the access token for an https remote. {TOKEN_HELP}", set_token)
    live.add_command(sub, "clear-token", "Remove the access token", clear_token)

    p = live.add_command(
        sub, "snapshot", "Export the database and commit it, then push it when a remote is set", snapshot
    )
    p.add_argument("-m", "--message", required=True, help="The commit message")
    p.add_argument("--no-push", action="store_true", help="Commit, but don't push")
    _tree_options(
        p, "Store images with git LFS (default: the settings')", "Include timestamps (default: the settings')"
    )
    _timeout(p)

    p = live.add_command(sub, "history", "The latest snapshots, newest first", history)
    p.add_argument("-n", "--count", type=int, default=20, help="At most this many (default 20)")

    p = live.add_command(
        sub,
        "import",
        "Import from a snapshot. Nothing is stored (exit 1) if an entry has an error, or differs from the database "
        "without --overwrite",
        import_,
    )
    p.add_argument("commit", help="The commit's id, or its start (db git history shows them)")
    p.add_argument(
        "-s",
        "--select",
        action="append",
        default=[],
        metavar="ENTRY",
        help="Only these entries (repeatable): a path or path prefix (globals/), or a glob",
    )
    p.add_argument("--overwrite", action="store_true", help="Replace the entries that differ")
    p.add_argument("--prune", action="store_true", help="Delete what the snapshot doesn't have")
    p.add_argument("--dry-run", action="store_true", help="Show what would happen, and store nothing")
    p.add_argument("--show-unchanged", action="store_true", help="Also list the entries that are the same")
    _timeout(p)


def _tree_options(p, lfs_help, timestamps_help):
    p.add_argument("--lfs", action=argparse.BooleanOptionalAction, default=None, help=lfs_help)
    p.add_argument(
        "--timestamps",
        dest="include_timestamps",
        action=argparse.BooleanOptionalAction,
        default=None,
        help=timestamps_help,
    )


def _timeout(p):
    p.add_argument(
        "--timeout",
        dest="run_timeout",
        type=float,
        default=None,
        metavar="S",
        help="Give up after S seconds (exit 4; the service may still finish). Default: no limit",
    )


def _git(client):
    from pyri.client import PyriError

    if client.database_git is None:
        raise PyriError("This client has no database git functions")
    return client.database_git


def status(client, args, out):
    s = _git(client).status()
    out.data(s)
    if not s["enabled"] or not s["git_found"]:
        out.message(s["message"] or "Snapshots in git aren't available")
        return live.EXIT_FAILED
    return live.EXIT_OK


def _print_settings(out, s):
    s = dict(s, token="set" if s.get("has_token") else "not set")
    out.fields(
        s,
        ["remote_url", "branch", "author_name", "author_email", "token_username", "token", "lfs", "include_timestamps"],
    )


SETTING_ARGS = ("remote_url", "branch", "author_name", "author_email", "token_username", "lfs", "include_timestamps")


def settings(client, args, out):
    git = _git(client)
    changes = {k: getattr(args, k) for k in SETTING_ARGS if getattr(args, k) is not None}
    s = git.configure(**changes) if changes else git.settings()
    if changes:
        out.message("Saved the git settings")
    out.data(s, lambda: _print_settings(out, s))
    return live.EXIT_OK


def set_token(client, args, out):
    if sys.stdin is None or sys.stdin.isatty():
        out.message(f"Error: {TOKEN_HELP}")
        return live.EXIT_USAGE
    token = sys.stdin.readline().strip()
    _git(client).set_token(token)
    out.data({"has_token": True}, lambda: out.line("The token is set (it can't be read back)"))
    return live.EXIT_OK


def clear_token(client, args, out):
    _git(client).clear_token()
    out.data({"has_token": False}, lambda: out.line("The token is removed"))
    return live.EXIT_OK


def snapshot(client, args, out):
    out.message("Taking the snapshot (this can take a while)")
    r = _git(client).snapshot(
        args.message,
        not args.no_push,
        lfs=args.lfs,
        include_timestamps=args.include_timestamps,
        timeout=args.run_timeout,
    )
    for w in r["warnings"]:
        out.message(f"Warning: {w}")

    def human():
        short = r["commit"][:10]
        if r["nothing_to_commit"]:
            out.line(f"Nothing to commit: the database is the same as {short}")
        else:
            pushed = ", pushed" if r["pushed"] else ", not pushed"
            out.line(
                f"Committed {short}: {r['added']} added, {r['changed']} changed, {r['deleted']} deleted files{pushed}"
            )

    out.data(r, human)
    return live.EXIT_OK


def history(client, args, out):
    commits = _git(client).history(args.count)
    rows = [dict(c, commit=c["id"][:10], time=(c["time"] or "")[:19].replace("T", " ")) for c in commits]
    out.data(commits, lambda: out.table(rows, ["commit", "time", "author", "entries", "message"]))
    if not commits:
        out.message("No snapshots yet")
    return live.EXIT_OK


def _entry_name(e):
    return f"{e['device']}/{e['name']}" if e["device"] else (e["name"] or e["path"])


def import_(client, args, out):
    r = _git(client).import_commit(
        args.commit, args.select, args.overwrite, args.prune, args.dry_run, timeout=args.run_timeout
    )
    for w in r["warnings"]:
        out.message(f"Warning: {w}")
    counts = Counter(e["action"] for e in r["entries"])

    def human():
        shown = [e for e in r["entries"] if args.show_unchanged or e["action"] != "unchanged"]
        rows = [dict(e, entry=_entry_name(e)) for e in shown]
        if rows:
            out.table(rows, ["action", "table", "entry", "message"])
        out.line(", ".join(f"{n} {a}" for a, n in sorted(counts.items())) or "The snapshot has no entries")

    out.data(r, human)
    if not r["ok"]:
        if counts.get("error"):
            out.message("Nothing imported: some entries have errors")
        else:
            out.message("Nothing imported: some entries differ from the database. Add --overwrite to replace them")
        return live.EXIT_FAILED
    if r["dry_run"]:
        out.message("Dry run: nothing was stored")
    elif not r["applied"]:
        out.message("Nothing to import: the database has the snapshot's entries")
    else:
        out.message(f"Imported from {args.commit}")
    return live.EXIT_OK
