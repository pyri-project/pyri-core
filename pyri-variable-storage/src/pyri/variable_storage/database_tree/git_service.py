"""The variable storage service's git functions (the objref "git", a tech.pyri.git.DatabaseGit): database snapshots
committed to a git repository and pushed to a git server (GitHub, GitLab, ...), the history, and importing from a
commit.

The state is in the git folder (--git-dir; by default <database file>.pyri-git next to an SQLite file):

    config.json   remote URL, branch, author, token user name and token (mode 0600; never exported or returned), and
                  the snapshots' lfs and include_timestamps
    repo/         the working copy

Git runs outside the storage lock: only the snapshot copy of the database takes it (see .service). A separate lock
lets one git operation run at a time. Without a remote URL, snapshots are commits in the local repository only.
"""

import json
import os
import threading
from pathlib import Path
from typing import Optional

import RobotRaconteur as RR

from pyri.util import database_git as dg
from pyri.util import database_tree as dt
from pyri.util.variable_files import plain_option

CONFIG_FILE = "config.json"
REPO_DIR = "repo"
DEFAULT_HISTORY = 50
MAX_HISTORY = 1000

_SETTINGS_KEYS = ("remote_url", "branch", "author_name", "author_email", "token_username")


class DatabaseGit:
    def __init__(self, db, git_dir):
        self._db = db
        self._node = db._node
        self.git_dir = Path(git_dir) if git_dir else None
        self._lock = threading.Lock()

    # --- Settings

    def _require(self):
        if self.git_dir is None:
            raise RR.InvalidOperationException(
                "Database snapshots in git are off: start the variable storage with --git-dir (or without --no-git)"
            )
        if not dg.git_available():
            raise RR.InvalidOperationException("git is not installed on the PyRI computer: install git")

    def _config_path(self) -> Path:
        return self.git_dir / CONFIG_FILE

    def _load(self) -> dict:
        p = self._config_path()
        if not p.is_file():
            return {}
        try:
            c = json.loads(p.read_text("utf-8"))
            return c if isinstance(c, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, config: dict):
        self.git_dir.mkdir(parents=True, exist_ok=True)
        p = self._config_path()
        tmp = p.with_name(CONFIG_FILE + ".tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, p)

    def getf_status(self):
        s = self._node.NewStructure("tech.pyri.git.DatabaseGitStatus")
        s.enabled = self.git_dir is not None
        s.git_found = dg.git_available()
        c = self._load() if s.enabled else {}
        s.configured = bool(c.get("remote_url"))
        s.lfs_found = s.git_found and dg.lfs_available()
        if not s.enabled:
            s.message = "Snapshots in git are off for this variable storage"
        elif not s.git_found:
            s.message = "git is not installed on the PyRI computer"
        elif not s.configured:
            s.message = "No remote: snapshots stay on the PyRI computer"
        else:
            s.message = ""
        s.extended = {}
        return s

    def getf_settings(self):
        self._require()
        c = self._load()
        s = self._node.NewStructure("tech.pyri.git.DatabaseGitSettings")
        s.remote_url = c.get("remote_url", "")
        s.branch = c.get("branch", dg.DEFAULT_BRANCH)
        s.author_name = c.get("author_name", "")
        s.author_email = c.get("author_email", "")
        s.token_username = c.get("token_username", "")
        s.has_token = bool(c.get("token"))
        s.lfs = bool(c.get("lfs", False))
        s.include_timestamps = bool(c.get("include_timestamps", False))
        s.extended = {}
        return s

    def setf_settings(self, settings):
        self._require()
        new = {}
        try:
            url = (settings.remote_url or "").strip()
            new["remote_url"] = dg.check_remote_url(url) if url else ""
            new["branch"] = dg.check_branch(settings.branch or "")
        except ValueError as e:
            raise RR.InvalidArgumentException(str(e))
        for k in ("author_name", "author_email", "token_username"):
            v = (getattr(settings, k) or "").strip()
            if any(c in v for c in "\n\r\0<>"):
                raise RR.InvalidArgumentException(f"Invalid {k}")
            new[k] = v
        new["lfs"] = bool(settings.lfs)
        new["include_timestamps"] = bool(settings.include_timestamps)
        if new["lfs"] and not dg.lfs_available():
            raise RR.InvalidArgumentException(
                "git LFS (git-lfs) is not installed on the PyRI computer: install it first"
            )
        with self._lock:
            c = self._load()
            c.update(new)
            self._save(c)

    def setf_token(self, token: str):
        self._require()
        token = (token or "").strip()
        if not token:
            raise RR.InvalidArgumentException("The token is empty: use clear_token to remove it")
        if any(c.isspace() for c in token):
            raise RR.InvalidArgumentException("The token must not contain spaces")
        with self._lock:
            c = self._load()
            c["token"] = token
            self._save(c)

    def clear_token(self):
        self._require()
        with self._lock:
            c = self._load()
            c.pop("token", None)
            self._save(c)

    # --- Operations

    def _repo(self, c) -> dg.GitRepo:
        return dg.GitRepo(
            self.git_dir / REPO_DIR, token=c.get("token"), token_username=c.get("token_username") or "pyri"
        )

    def _prepare(self, c) -> tuple:
        """The repository, checked out and up to date: (repo, branch, has_remote, remote_exists, warning)"""
        repo = self._repo(c)
        branch = dg.check_branch(c.get("branch") or "")
        url = c.get("remote_url") or ""
        repo.path.mkdir(parents=True, exist_ok=True)
        if not repo.is_repo():
            repo.run("init", "-q")
        if dg.lfs_available():
            # So files stored with LFS (this tree's, or an earlier one's) are checked out and archived as content
            repo.install_lfs()
        if url:
            repo.ensure(url)
            remote_exists = repo.fetch(branch)
        else:
            remote_exists = False
        warning = repo.update(branch, remote_exists)
        return repo, branch, bool(url), remote_exists, warning

    def snapshot(self, message: str, push: bool, options):
        """Export the database, commit it with message, and with push, push it. One retry if the push is rejected
        because the remote changed meanwhile"""
        self._require()
        options = {k: plain_option(v) for k, v in dict(options or {}).items()}
        with self._lock:
            c = self._load()
            # The settings are the defaults
            options = {"lfs": bool(c.get("lfs")), "include_timestamps": bool(c.get("include_timestamps")), **options}
            if options["lfs"] and not dg.lfs_available():
                raise RR.InvalidOperationException(
                    "Snapshots use git LFS, which isn't installed on the PyRI computer: install git-lfs, or turn LFS off"
                )
            if push and not c.get("remote_url"):
                raise RR.InvalidOperationException("No remote is set: set the remote URL first, or commit without push")
            warnings = []
            try:
                for attempt in range(2):
                    repo, branch, has_remote, _, w = self._prepare(c)
                    if w and attempt == 0:
                        # (On the retry, the commit that was rejected is dropped and made again: not worth a warning)
                        warnings.append(w)
                    tree, export_warnings = self._db._database_tree.export_tree(options)
                    sync = dt.sync_folder(repo.path, tree)
                    commit = repo.commit(
                        message or "PyRI database snapshot", c.get("author_name", ""), c.get("author_email", "")
                    )
                    pushed = False
                    if push and repo.has_commits():
                        remote = f"refs/remotes/origin/{branch}"
                        head = repo.run("rev-parse", "HEAD").stdout.strip()
                        if repo._verify(remote) and repo.run("rev-parse", remote).stdout.strip() == head:
                            pushed = True  # the remote has it already
                        elif repo.push(branch):
                            pushed = True
                        elif attempt == 0:
                            continue  # the remote changed meanwhile: again from its new state
                        else:
                            raise RR.InvalidOperationException(
                                "The remote branch changed while pushing: try the snapshot again"
                            )
                    return self._snapshot_result(commit, pushed, sync, warnings + export_warnings, repo)
            except dg.GitError as e:
                raise RR.InvalidOperationException(str(e))

    def _snapshot_result(self, commit, pushed, sync, warnings, repo):
        r = self._node.NewStructure("tech.pyri.git.DatabaseGitSnapshotResult")
        r.commit = commit or (repo.run("rev-parse", "HEAD").stdout.strip() if repo.has_commits() else "")
        r.nothing_to_commit = commit is None
        r.pushed = bool(pushed)
        r.added = len(sync.added)
        r.changed = len(sync.changed)
        r.deleted = len(sync.deleted)
        r.warnings = list(warnings)
        r.extended = {}
        return r

    def getf_history(self, count: int):
        self._require()
        count = int(count) if count else DEFAULT_HISTORY
        count = max(1, min(count, MAX_HISTORY))
        with self._lock:
            c = self._load()
            try:
                repo, branch, _, _, _ = self._prepare(c)
                if not repo.has_commits():
                    return []
                commits = repo.log("HEAD", count)
            except dg.GitError as e:
                raise RR.InvalidOperationException(str(e))
        res = []
        for cm in commits:
            s = self._node.NewStructure("tech.pyri.git.DatabaseGitCommit")
            s.id = cm["id"]
            s.message = cm["message"]
            s.author = cm["author"]
            s.author_email = cm["email"]
            s.time = self._db._ns_datetime(int(cm["time"]) * 1000000000)
            s.entries = int(cm["entries"])
            s.extended = {}
            res.append(s)
        return res

    def import_commit(self, commit: str, select, overwrite: bool, prune: bool, dry_run: bool, options):
        self._require()
        try:
            dg.check_ref(commit)
        except ValueError as e:
            raise RR.InvalidArgumentException(str(e))
        with self._lock:
            c = self._load()
            try:
                repo, _, _, _, _ = self._prepare(c)
                data = repo.archive(commit)
                history = repo.file_history(commit)
            except dg.GitError as e:
                raise RR.InvalidOperationException(str(e))
        svc = self._db._database_tree
        try:
            tree = dt.read_zip(data, max_size=svc.max_tree_size)
        except dt.DatabaseTreeError as e:
            raise RR.InvalidArgumentException(str(e))
        # Variables without timestamps (the default) get them from the history
        dg.fill_times(tree, history)
        res = svc.import_tree(tree, select, overwrite, prune, dry_run, options)
        r = self._node.NewStructure("tech.pyri.git.DatabaseGitImportResult")
        r.ok = bool(res.ok)
        r.dry_run = bool(res.dry_run)
        r.applied = bool(res.applied)
        r.entries = [svc.entry_struct(e, "tech.pyri.git.DatabaseGitImportEntry") for e in res.entries]
        r.warnings = list(res.warnings)
        r.extended = {}
        return r


def default_git_dir(db_file: Optional[str]) -> Optional[Path]:
    """The default git folder for an SQLite database file: <file>.pyri-git next to it"""
    if not db_file:
        return None
    p = Path(db_file)
    return p.with_name(p.name + ".pyri-git")
