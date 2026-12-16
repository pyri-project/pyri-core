"""Database snapshots in git, through the variable storage service: the WebUI's Git dialog.

The service keeps a git working copy of the database tree on the PyRI computer, with the remote, branch, author and
access token as its settings (tech.pyri.git.DatabaseGit, the variable storage's objref "git"). Snapshots and imports
run there, with the service's credentials.
"""

import threading
from typing import Iterable, List, Optional, Protocol

from .connection import DeviceManagerConnection, call_rr, datetime_utc_to_iso
from .errors import InvalidArgument, PyriError, ServiceUnavailable, Timeout

__all__ = ["DatabaseGit", "GitService", "RRGitService"]

# The settings configure() can change
SETTING_FIELDS = ("remote_url", "branch", "author_name", "author_email", "token_username", "lfs", "include_timestamps")


class GitService(Protocol):
    """The service's git functions, as plain data (see RRGitService; pyri.client.testing has a fake)"""

    def status(self) -> dict: ...

    def settings(self) -> dict: ...

    def set_settings(self, settings: dict) -> None: ...

    def set_token(self, token: str) -> None: ...

    def clear_token(self) -> None: ...

    def snapshot(self, message: str, push: bool, options: dict, timeout: Optional[float]) -> dict: ...

    def history(self, count: int) -> List[dict]: ...

    def import_commit(
        self, commit: str, select: List[str], overwrite: bool, prune: bool, dry_run: bool, timeout: Optional[float]
    ) -> dict: ...


def _fields(s, names) -> dict:
    return {n: getattr(s, n) for n in names}


def _commit(c) -> dict:
    return {
        "id": c.id,
        "message": c.message,
        "author": c.author,
        "author_email": c.author_email,
        "time": datetime_utc_to_iso(c.time),
        "entries": int(c.entries),
    }


def _import_result(r) -> dict:
    return {
        "ok": bool(r.ok),
        "dry_run": bool(r.dry_run),
        "applied": bool(r.applied),
        "entries": [
            _fields(e, ("path", "table", "device", "name", "action", "message")) | {"files": list(e.files or [])}
            for e in (r.entries or [])
        ],
        "warnings": list(r.warnings or []),
    }


def _options(**kw) -> dict:
    """export_database_tree options as a varvalue{string}, for the ones given"""
    import RobotRaconteur as RR

    return {k: RR.VarValue(bool(v), "bool") for k, v in kw.items() if v is not None}


class RRGitService:
    """The variable storage's git objref, through the PyRI device manager"""

    def __init__(self, connection: DeviceManagerConnection):
        self.connection = connection

    def _git(self):
        vs = self.connection.client("variable_storage", "the PyRI variable storage")
        if not hasattr(vs, "get_git"):
            raise ServiceUnavailable("The variable storage service is too old to have git snapshots")
        return call_rr(vs.get_git)

    def _call_long(self, fn, args, timeout: Optional[float], what: str):
        """Call a long function with the async form, for a timeout of its own (None: no limit) instead of the node's
        request timeout"""
        import RobotRaconteur as RR

        done = threading.Event()
        box = {}

        def handler(ret, err):
            box["ret"], box["err"] = ret, err
            done.set()

        fn(*args, handler, -1 if timeout is None else timeout)
        done.wait()
        err = box["err"]
        if err is not None:
            if isinstance(err, RR.RequestTimeoutException):
                raise Timeout(f"{what} didn't finish in {timeout} seconds (it may still finish in the service)")

            def raise_err():
                raise err

            call_rr(raise_err)
        return box["ret"]

    def status(self) -> dict:
        s = call_rr(self._git().getf_status)
        return _fields(s, ("enabled", "git_found", "configured", "lfs_found", "message"))

    def settings(self) -> dict:
        s = call_rr(self._git().getf_settings)
        return _fields(s, SETTING_FIELDS + ("has_token",))

    def set_settings(self, settings: dict) -> None:
        import RobotRaconteur as RR

        git = self._git()
        s = RR.RobotRaconteurNode.s.NewStructure("tech.pyri.git.DatabaseGitSettings", git)
        for k in SETTING_FIELDS:
            setattr(s, k, settings[k])
        s.has_token = False
        s.extended = {}
        call_rr(lambda: git.setf_settings(s))

    def set_token(self, token: str) -> None:
        git = self._git()
        call_rr(lambda: git.setf_token(token))

    def clear_token(self) -> None:
        call_rr(self._git().clear_token)

    def snapshot(self, message, push, options, timeout) -> dict:
        git = self._git()
        r = self._call_long(git.async_snapshot, (message, push, _options(**options)), timeout, "The snapshot")
        return {
            "commit": r.commit,
            "nothing_to_commit": bool(r.nothing_to_commit),
            "pushed": bool(r.pushed),
            "added": int(r.added),
            "changed": int(r.changed),
            "deleted": int(r.deleted),
            "warnings": list(r.warnings or []),
        }

    def history(self, count: int) -> List[dict]:
        git = self._git()
        return [_commit(c) for c in call_rr(lambda: git.getf_history(count)) or []]

    def import_commit(self, commit, select, overwrite, prune, dry_run, timeout) -> dict:
        git = self._git()
        r = self._call_long(
            git.async_import_commit, (commit, list(select), overwrite, prune, dry_run, {}), timeout, "The import"
        )
        return _import_result(r)


class DatabaseGit:
    """Database snapshots in git, kept by the variable storage service on the PyRI computer (the WebUI's Git dialog).
    The service commits and pushes with its own settings and token, so the caller needs no git access."""

    def __init__(self, service: GitService):
        self._service = service

    def status(self) -> dict:
        """Whether git snapshots can be used: {enabled (the service has a git folder), git_found, configured (a remote
        is set), lfs_found, message (why not, or "")}"""
        return self._service.status()

    def _check(self) -> None:
        s = self._service.status()
        if not s["enabled"] or not s["git_found"]:
            raise PyriError(s["message"] or "Snapshots in git aren't available")

    def settings(self) -> dict:
        """{remote_url, branch, author_name, author_email, token_username, lfs, include_timestamps, has_token}. The
        token itself can't be read."""
        return self._service.settings()

    def configure(self, **changes) -> dict:
        """Change some settings (remote_url, branch, author_name, author_email, token_username, lfs,
        include_timestamps); the others are kept. remote_url "" keeps snapshots on the PyRI computer only. Returns the
        new settings."""
        unknown = set(changes) - set(SETTING_FIELDS)
        if unknown:
            raise InvalidArgument(f"Unknown git settings: {', '.join(sorted(unknown))}")
        s = self._service.settings()
        s.update({k: v for k, v in changes.items() if v is not None})
        self._service.set_settings(s)
        return self._service.settings()

    def set_token(self, token: str) -> None:
        """Set the access token for an https remote (one that can push). It is kept on the PyRI computer and can't be
        read back."""
        if not token or not token.strip():
            raise InvalidArgument("The token is empty")
        self._service.set_token(token.strip())

    def clear_token(self) -> None:
        self._service.clear_token()

    def snapshot(
        self,
        message: str,
        push: bool = True,
        lfs: Optional[bool] = None,
        include_timestamps: Optional[bool] = None,
        timeout: Optional[float] = None,
    ) -> dict:
        """Export the database and commit it; push it if push and a remote is set. lfs and include_timestamps change
        the settings' defaults for this snapshot. Returns {commit, nothing_to_commit, pushed, added, changed, deleted
        (files), warnings}. timeout: seconds (None: no limit); Timeout if it runs out."""
        if not message or not message.strip():
            raise InvalidArgument("The commit message is empty")
        self._check()
        return self._service.snapshot(message, push, {"lfs": lfs, "include_timestamps": include_timestamps}, timeout)

    def history(self, count: int = 50) -> List[dict]:
        """The latest commits of the branch, newest first, after a fetch: [{id, message, author, author_email, time,
        entries (the tree entries it changes)}]"""
        if count < 1:
            raise InvalidArgument("count must be at least 1")
        self._check()
        return self._service.history(count)

    def import_commit(
        self,
        commit: str,
        select: Iterable[str] = (),
        overwrite: bool = False,
        prune: bool = False,
        dry_run: bool = False,
        timeout: Optional[float] = None,
    ) -> dict:
        """Import from a commit of the history (an id, or its start). select: only these entries (paths, path prefixes
        such as globals/ or globs); overwrite: replace entries that differ; prune: delete what the commit doesn't
        have. Returns {ok, dry_run, applied, entries: [{path, table, device, name, action, message, files}],
        warnings}; action is added, changed, unchanged, deleted, skipped or error. Nothing is stored unless ok:
        entries have errors, or differ without overwrite."""
        if not commit:
            raise InvalidArgument("Give a commit")
        self._check()
        return self._service.import_commit(commit, list(select), overwrite, prune, dry_run, timeout)
