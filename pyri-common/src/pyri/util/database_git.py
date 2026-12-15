"""git for database trees: a working copy that the variable storage service (and pyri-cli --repo) export to, commit,
push, and read history and commits from. Runs the git command line.

The service gives a token for https remotes. It goes to git as an HTTP Authorization header through git's
environment configuration (GIT_CONFIG_COUNT/KEY/VALUE, git 2.31 or later), so it is never on a command line, in a
URL or in .git/config, and the host's credential helpers are turned off. Without a token (pyri-cli), git uses the
user's own credentials: SSH keys, credential helpers, and so on.

A tree is exported without updated_on, updated_by and created_by by default, so a value change touches only its
payload file. An import from git gets them back from the history (file_history, fill_times).
"""

import base64
import os
import posixpath
import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import unquote, urlsplit

from . import database_tree as dt

DEFAULT_BRANCH = "main"
DEFAULT_TIMEOUT = 300
_BRANCH_RE = re.compile(r"^(?!-)(?!.*\.\.)(?!.*//)[A-Za-z0-9._/\-]+(?<!\.lock)(?<!/)(?<!\.)$")
_REF_RE = re.compile(r"^[A-Za-z0-9._/\-~^]+$")


class GitError(Exception):
    """A git command failed. The message is shown to the user"""


def git_available() -> bool:
    return shutil.which("git") is not None


def lfs_available() -> bool:
    """git LFS (git-lfs) is installed: needed for trees exported with lfs (images stored with git LFS)"""
    if not git_available():
        return False
    try:
        r = subprocess.run(["git", "lfs", "version"], capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


_WINDOWS_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\[^\\])")


def is_local_path(url: str) -> bool:
    """url is a plain absolute path on this computer (/srv/git/cell.git, C:\\git\\cell.git or \\\\server\\share\\cell.git),
    not a URL"""
    return url.startswith("/") or bool(_WINDOWS_PATH_RE.match(url))


def local_remote_path(url: str) -> Optional[Path]:
    """The folder of a remote on this computer (a plain path or a file:// URL), or None"""
    if is_local_path(url):
        return Path(url)
    if url.startswith("file://"):
        path = unquote(urlsplit(url).path)
        if re.match(r"^/[A-Za-z]:/", path):
            path = path[1:]  # file:///C:/git/cell.git
        return Path(path) if path else None
    return None


def check_remote_url(url: str) -> str:
    """url, checked: an https, http, ssh or file URL, scp-like user@host:path, or an absolute path on this computer,
    with no password or token in it. Raises ValueError"""
    url = (url or "").strip()
    if not url:
        raise ValueError("The remote URL is empty")
    if is_local_path(url):
        if any(c in url for c in "\n\r\0"):
            raise ValueError(f"Invalid path {url!r}")
        return url
    if url.startswith("-") or any(c in url for c in "\n\r\0 "):
        raise ValueError(f"Invalid remote URL {url!r}")
    if "://" in url:
        u = urlsplit(url)
        if u.scheme not in ("https", "http", "ssh", "file"):
            raise ValueError(f"Unsupported remote URL scheme {u.scheme!r}: use https, ssh or file")
        if u.password is not None or (u.scheme in ("https", "http") and u.username is not None):
            raise ValueError("Don't put a user name or token in the remote URL: set the token instead")
        return url
    if re.match(r"^[A-Za-z0-9._\-]+@[A-Za-z0-9.\-]+:[^:]", url):
        return url  # scp-like SSH, such as git@github.com:org/repo.git
    raise ValueError(
        f"Invalid remote URL {url!r}: use https://, ssh://, user@host:path, or an absolute path on the PyRI computer"
    )


def check_branch(branch: str) -> str:
    branch = (branch or "").strip() or DEFAULT_BRANCH
    if not _BRANCH_RE.match(branch):
        raise ValueError(f"Invalid branch name {branch!r}")
    return branch


def check_ref(ref: str) -> str:
    ref = (ref or "").strip()
    if not ref or ref.startswith("-") or not _REF_RE.match(ref):
        raise ValueError(f"Invalid commit {ref!r}")
    return ref


class GitRepo:
    """A git working copy at path. token: for https remotes (see the module doc); None to use the user's own
    credentials"""

    def __init__(
        self,
        path,
        token: Optional[str] = None,
        token_username: str = "pyri",
        timeout: float = DEFAULT_TIMEOUT,
    ):
        self.path = Path(path)
        self.token = token or None
        self.token_username = token_username or "pyri"
        self.timeout = timeout

    def _env(self):
        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["LC_ALL"] = "C"
        env.pop("GIT_DIR", None)
        env.pop("GIT_WORK_TREE", None)
        config = []
        if self.token:
            basic = base64.b64encode(f"{self.token_username}:{self.token}".encode()).decode()
            config.append(("credential.helper", ""))
            config.append(("http.extraHeader", f"Authorization: Basic {basic}"))
        # Never wait for an SSH password or host key question: fail instead
        env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
        env["GIT_CONFIG_COUNT"] = str(len(config))
        for i, (k, v) in enumerate(config):
            env[f"GIT_CONFIG_KEY_{i}"] = k
            env[f"GIT_CONFIG_VALUE_{i}"] = v
        return env

    def run(self, *args, check=True, input=None, binary=False, cwd=None) -> subprocess.CompletedProcess:
        if not git_available():
            raise GitError("git is not installed: install git to use database snapshots")
        try:
            r = subprocess.run(
                ["git", *args],
                cwd=str(cwd or self.path),
                env=self._env(),
                input=input,
                capture_output=True,
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired:
            raise GitError(f"git {args[0]} took more than {self.timeout} seconds") from None
        if check and r.returncode != 0:
            raise GitError(self._message(args, r.stderr))
        if not binary:
            r = subprocess.CompletedProcess(
                r.args,
                r.returncode,
                r.stdout.decode("utf-8", errors="replace"),
                r.stderr.decode("utf-8", errors="replace"),
            )
        return r

    def _message(self, args, stderr) -> str:
        text = stderr.decode("utf-8", errors="replace") if isinstance(stderr, bytes) else str(stderr)
        if self.token:
            text = text.replace(self.token, "***")
        lines = [x.strip() for x in text.splitlines() if x.strip() and not x.startswith("hint:")]
        detail = "; ".join(lines[-3:]) if lines else "failed"
        return f"git {args[0]}: {detail}"

    # --- Setting up

    def is_repo(self) -> bool:
        return (self.path / ".git").exists()

    def install_lfs(self) -> None:
        """Set up git LFS in this working copy (its filters and hooks), so files that .gitattributes stores with LFS
        are committed, pushed, checked out and archived as their content. Needs git-lfs"""
        if not lfs_available():
            raise GitError("git LFS (git-lfs) is not installed: install it to store images with git LFS")
        self.run("lfs", "install", "--local")

    def ensure(self, url: str) -> None:
        """Make path a git repository with origin url"""
        self.path.mkdir(parents=True, exist_ok=True)
        if not self.is_repo():
            self.run("init", "-q")
        remotes = self.run("remote").stdout.split()
        if "origin" in remotes:
            if self.run("remote", "get-url", "origin").stdout.strip() != url:
                self.run("remote", "set-url", "origin", url)
        else:
            self.run("remote", "add", "origin", url)

    def _local_remote(self) -> Optional[Path]:
        """origin's folder, when it is on this computer"""
        r = self.run("remote", "get-url", "origin", check=False)
        return local_remote_path(r.stdout.strip()) if r.returncode == 0 else None

    def _create_local_remote(self, branch: str) -> None:
        """A remote on this computer that doesn't exist yet (or is an empty folder): make it a bare repository"""
        p = self._local_remote()
        if p is None or (p.exists() and (not p.is_dir() or any(p.iterdir()))):
            return
        p.mkdir(parents=True, exist_ok=True)
        self.run("init", "--bare", "-q", f"--initial-branch={check_branch(branch)}", str(p))

    def fetch(self, branch: str) -> bool:
        """Fetch branch from origin. False if the remote has no such branch (a new, empty repository, or a folder
        on this computer that push will make)"""
        p = self._local_remote()
        if p is not None and (not p.exists() or (p.is_dir() and not any(p.iterdir()))):
            return False
        r = self.run("ls-remote", "--heads", "origin", f"refs/heads/{branch}")
        if not r.stdout.strip():
            return False
        self.run("fetch", "-q", "--no-tags", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
        return True

    def update(self, branch: str, remote_exists: bool) -> Optional[str]:
        """Check out branch, clean (no local changes), and up to date with origin (after fetch): a branch behind
        origin is fast-forwarded, one ahead (commits not pushed yet) is kept. One that has diverged from origin is
        reset to it, and the warning says which commit was dropped. Without a remote branch, the local branch is
        kept, or started with no commits"""
        warning = None
        remote = f"refs/remotes/origin/{branch}"
        local = f"refs/heads/{branch}"
        local_exists = self._verify(local)
        if remote_exists and not local_exists:
            self.run("checkout", "-q", "-f", "-B", branch, remote)
        elif local_exists:
            self.run("checkout", "-q", "-f", branch)
            if remote_exists:
                if self._is_ancestor(remote, local):
                    pass  # up to date, or ahead
                elif self._is_ancestor(local, remote):
                    self.run("reset", "-q", "--hard", remote)
                else:
                    dropped = self.run("rev-parse", "--short", local).stdout.strip()
                    self.run("reset", "-q", "--hard", remote)
                    warning = (
                        f"The local snapshot {dropped} wasn't pushed, and the remote branch {branch} has changed "
                        "since: it was dropped (the remote's commits are kept)"
                    )
        else:
            self.run("symbolic-ref", "HEAD", local)
            self.run("read-tree", "--empty")
        if self._verify("HEAD"):
            self.run("reset", "-q", "--hard")
        self.run("clean", "-q", "-fdx")
        return warning

    def _verify(self, ref: str) -> bool:
        return self.run("rev-parse", "-q", "--verify", ref, check=False).returncode == 0

    def _is_ancestor(self, a: str, b: str) -> bool:
        return self.run("merge-base", "--is-ancestor", a, b, check=False).returncode == 0

    def has_commits(self) -> bool:
        return self._verify("HEAD")

    # --- Committing

    def commit(self, message: str, author_name: str = "", author_email: str = "") -> Optional[str]:
        """Commit every change of the tree's files. Returns the commit id, or None if nothing changed"""
        # Only the tree's files: a folder can hold other files (README.md, ...). git add refuses a path that is
        # neither in the folder nor tracked
        tracked = set(self.run("ls-files", "-z", "--", *dt.ROOT_FILES, *dt.TABLE_DIRS).stdout.split("\0"))
        paths = [
            p
            for p in (*dt.ROOT_FILES, *dt.TABLE_DIRS)
            if (self.path / p).exists() or p in tracked or any(t.startswith(p + "/") for t in tracked)
        ]
        if paths:
            self.run("add", "-A", "--", *paths)
            if (
                self.has_commits()
                and self.run("diff", "--cached", "--name-only", "--", dt.GITATTRIBUTES).stdout.strip()
            ):
                # .gitattributes changed (LFS turned on or off): store the files that didn't change as it now says.
                # git add skips them, since their content is the same
                self.run("add", "--renormalize", "--", *paths)
        if self.has_commits():
            if self.run("diff", "--cached", "--quiet", check=False).returncode == 0:
                return None
        elif not self.run("ls-files").stdout.strip():
            return None
        args = []
        if author_name:
            args += ["-c", f"user.name={author_name}"]
        if author_email:
            args += ["-c", f"user.email={author_email}"]
        if not author_name or not author_email:
            # The service may run where git has no identity: commit anyway
            if not self.run("config", "user.name", check=False).stdout.strip() and not author_name:
                args += ["-c", "user.name=PyRI"]
            if not self.run("config", "user.email", check=False).stdout.strip() and not author_email:
                args += ["-c", "user.email=pyri@localhost"]
        self.run(*args, "commit", "-q", "--no-verify", "-m", message or "PyRI database snapshot")
        return self.run("rev-parse", "HEAD").stdout.strip()

    def push(self, branch: str) -> bool:
        """Push branch to origin. False if it was rejected because origin has commits this one doesn't. A remote on
        this computer is made (a bare repository) if it doesn't exist yet"""
        self._create_local_remote(branch)
        r = self.run("push", "-q", "origin", f"HEAD:refs/heads/{branch}", check=False)
        if r.returncode == 0:
            return True
        text = r.stderr
        if "[rejected]" in text or "non-fast-forward" in text or "fetch first" in text:
            return False
        raise GitError(self._message(("push",), text))

    # --- Reading

    def log(self, ref: str, count: int) -> List[Dict]:
        """The latest count commits of ref: {id, message, author, email, time (Unix seconds), entries (the number of
        tree entries the commit changes)}"""
        sep, end = "\x1f", "\x1e"
        r = self.run(
            "log",
            f"-{int(count)}",
            f"--format={end}%H{sep}%an{sep}%ae{sep}%at{sep}%B{sep}",
            "--name-only",
            ref,
            "--",
        )
        commits = []
        for block in r.stdout.split(end):
            if not block.strip():
                continue
            fields = block.split(sep)
            if len(fields) < 6:
                continue
            files = [f.strip() for f in fields[5].splitlines() if f.strip()]
            commits.append(
                {
                    "id": fields[0].strip(),
                    "author": fields[1],
                    "email": fields[2],
                    "time": int(fields[3] or 0),
                    "message": fields[4].strip(),
                    "entries": len({entry_of(f) for f in files if dt.is_managed(f) and f not in dt.ROOT_FILES}),
                }
            )
        return commits

    def resolve(self, ref: str) -> str:
        return self.run("rev-parse", "--verify", "-q", f"{check_ref(ref)}^{{commit}}").stdout.strip()

    def fetch_ref(self, ref: str) -> str:
        """ref if the working copy has it, else fetch it from origin (a tag, another branch, or a commit id) and
        return FETCH_HEAD"""
        check_ref(ref)
        if self._verify(f"{ref}^{{commit}}"):
            return ref
        self.run("fetch", "-q", "--no-tags", "origin", ref)
        return "FETCH_HEAD"

    def file_history(self, ref: str, paths=(dt.VARIABLES_DIR,)) -> Dict[str, Dict]:
        """For each file under paths in the history of ref: {"changed": (time, author) of the latest commit that
        changed it, "added": (time, author) of the latest commit that added it, or None}. Times are Unix seconds.
        Paths are relative to the working copy's folder (self.path), which may be a subfolder of the repository"""
        r = self.run(
            "-c",
            "core.quotePath=false",
            "log",
            "--relative",
            "--no-renames",
            "--name-status",
            "--format=\x1e%at\x1f%an",
            self.resolve(ref),
            "--",
            *paths,
        )
        history: Dict[str, Dict] = {}
        commit = None
        # Newest first: the first time a file shows up is its latest change
        for line in r.stdout.split("\n"):
            if line.startswith("\x1e"):
                t, _, author = line[1:].partition("\x1f")
                commit = (int(t or 0), author)
                continue
            status, tab, path = line.partition("\t")
            if commit is None or not tab or not path:
                continue
            h = history.get(path)
            if h is None:
                h = history[path] = {"changed": commit, "added": None}
            if h["added"] is None and status.startswith("A"):
                h["added"] = commit
        return history

    def archive(self, ref: str) -> bytes:
        """The tree of a commit as a zip"""
        return self.run("archive", "--format=zip", self.resolve(ref), binary=True).stdout


def folder_history(folder) -> Optional[Tuple[Dict[str, Dict], Set[str]]]:
    """For a tree in a folder of a git working copy: the history of HEAD (GitRepo.file_history), and the files that
    differ from HEAD or that git doesn't track (changes not committed yet). None if the folder isn't in a working copy with commits, or git
    isn't installed. Raises GitError if git fails"""
    if not git_available():
        return None
    repo = GitRepo(folder)
    r = repo.run("rev-parse", "--is-inside-work-tree", check=False)
    if r.returncode != 0 or r.stdout.strip() != "true" or not repo.has_commits():
        return None
    history = repo.file_history("HEAD")
    diff = repo.run(
        "-c",
        "core.quotePath=false",
        "diff",
        "--name-only",
        "--relative",
        "--no-renames",
        "HEAD",
        "--",
        dt.VARIABLES_DIR,
    )
    # Files git doesn't track (ignored ones too) aren't the history's either, even if a deleted file had the path
    untracked = repo.run("-c", "core.quotePath=false", "ls-files", "--others", "--", dt.VARIABLES_DIR)
    return history, {line for line in (diff.stdout + untracked.stdout).splitlines() if line}


def fill_times(tree: Dict[str, bytes], history: Dict[str, Dict], dirty: Iterable[str] = ()) -> int:
    """Give the variables of a tree that has no timestamps (exported without include_timestamps) the ones git's
    history records (history: GitRepo.file_history of the tree's commit), so an import keeps them:

    - updated_on, updated_by: the latest commit that changed the entry's files (a configuration value: its own files)
    - created_by: the commit that added the meta file

    The times are commit times (seconds): when the snapshot with the change was made, a little after the change. The
    authors are the commits' authors, as {name, uuid: null}. Entries that have the fields keep them, and so do the
    entries with a file in dirty (changed since the commit: the history isn't theirs). Changes tree in place and
    returns the number of entries it filled"""
    dirty = set(dirty)
    filled = 0
    for path in dt.entry_paths(tree):
        if not path.startswith(dt.VARIABLES_DIR + "/"):
            continue
        try:
            meta = dt.loads(tree[path], path)
        except dt.DatabaseTreeError:
            continue  # the import reports it
        if not isinstance(meta, dict):
            continue
        if dirty.intersection(dt.entry_files(path, meta)):
            continue
        created = meta.get("created_on") if isinstance(meta.get("created_on"), int) else 0

        def stamp(m, files):
            if "updated_on" in m:
                return False
            found = [history[f]["changed"] for f in files if f in history]
            if not found:
                return False
            t, author = max(found)
            m["updated_on"] = max(t * 1_000_000_000, created)
            m["updated_by"] = {"name": author, "uuid": None}
            return True

        changed = stamp(meta, dt.entry_files(path, meta))
        for cm in (meta.get("configurations") or {}).values():
            if isinstance(cm, dict):
                changed = stamp(cm, dt.entry_files(path, {"payload": cm.get("payload")})[1:]) or changed
        added = (history.get(path) or {}).get("added")
        if "created_by" not in meta and added is not None:
            meta["created_by"] = {"name": added[1], "uuid": None}
            changed = True
        if changed:
            tree[path] = dt.dumps(meta)
            filled += 1
    return filled


def entry_of(path: str) -> str:
    """The entry a tree file belongs to: its folder and the name before the first ".", such as
    variables/globals/pose for variables/globals/pose.meta.json and variables/globals/pose.config.sim.json"""
    folder, name = posixpath.split(path)
    return posixpath.join(folder, name.split(".", 1)[0])


def clone_dir(cache_root, url: str, branch: str) -> Path:
    """The cache folder of pyri-cli's working copy of url and branch"""
    import hashlib

    h = hashlib.sha256(f"{url}\n{branch}".encode()).hexdigest()[:16]
    return Path(cache_root) / h
