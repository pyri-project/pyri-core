"""Database snapshots in git: settings, snapshot and push to a git server (a local bare repository), history, and
importing from a commit"""

import base64
import json
import os
import shutil
import stat
import subprocess

import numpy as np
import pytest
import RobotRaconteur as RR

from pyri.util import database_git as dg
from pyri.util import database_tree as dt
from pyri.util.variable_storage import new_variable_definition

from test_database_tree import make_db

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def gitobj(db):
    """The objref "git" (as a client gets it)"""
    obj, type_name = db.get_git()
    assert type_name == "tech.pyri.git.DatabaseGit"
    return obj


def git(*args, cwd):
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", HOME=str(cwd))
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True, env=env).stdout


@pytest.fixture
def env(tmp_path):
    node, db = make_db()
    db.git_dir = tmp_path / "state"
    remote = tmp_path / "remote.git"
    git("init", "-q", "--bare", "-b", "main", str(remote), cwd=tmp_path)
    yield node, db, remote, tmp_path
    db.close()
    node.Shutdown()


def settings(node, db, url="", branch="", token_username="", lfs=False, include_timestamps=False):
    s = node.NewStructure("tech.pyri.git.DatabaseGitSettings")
    s.remote_url = url
    s.branch = branch
    s.author_name = "Robot Cell"
    s.author_email = "cell@example.com"
    s.token_username = token_username
    s.has_token = False
    s.lfs = lfs
    s.include_timestamps = include_timestamps
    s.extended = {}
    gitobj(db).setf_settings(s)


def add(node, db, name, value):
    db.add_variable3(new_variable_definition(node, None, "globals", name, "double", np.array([value])), True)


def remote_files(remote, tmp_path, ref="main"):
    return git("--git-dir", str(remote), "ls-tree", "-r", "--name-only", ref, cwd=tmp_path).split()


def test_status_and_settings(env):
    node, db, remote, tmp_path = env
    st = gitobj(db).getf_status()
    assert st.enabled and st.git_found and not st.configured
    settings(node, db, remote.as_uri())
    gitobj(db).setf_token("secret-token")
    s = gitobj(db).getf_settings()
    assert s.remote_url == remote.as_uri() and s.branch == "main" and s.has_token
    assert not hasattr(s, "token")
    cfg = db.git_dir / "config.json"
    if os.name == "posix":  # Windows has no mode bits: the file is in the user's own folder
        assert stat.S_IMODE(cfg.stat().st_mode) == 0o600
    assert json.loads(cfg.read_text())["token"] == "secret-token"
    gitobj(db).clear_token()
    assert not gitobj(db).getf_settings().has_token
    assert gitobj(db).getf_status().configured
    with pytest.raises(RR.InvalidArgumentException):
        settings(node, db, "https://user:pw@example.com/x.git")
    with pytest.raises(RR.InvalidArgumentException):
        settings(node, db, remote.as_uri(), branch="bad..branch")


def test_off(env):
    node, db, _, _ = env
    db.git_dir = None
    db._VariableStorageDB__database_git = None
    assert not gitobj(db).getf_status().enabled
    with pytest.raises(RR.InvalidOperationException, match="off"):
        gitobj(db).snapshot("x", False, {})


def test_local_snapshots_without_remote(env):
    node, db, _, _ = env
    add(node, db, "x", 1.0)
    r = gitobj(db).snapshot("first", False, {})
    assert r.commit and not r.nothing_to_commit and not r.pushed and r.added > 0
    r2 = gitobj(db).snapshot("again", False, {})
    assert r2.nothing_to_commit and r2.commit == r.commit
    with pytest.raises(RR.InvalidOperationException, match="No remote"):
        gitobj(db).snapshot("x", True, {})
    h = gitobj(db).getf_history(10)
    assert [c.message for c in h] == ["first"]
    assert h[0].author == "PyRI" or h[0].author


def test_snapshot_push_history_import(env):
    node, db, remote, tmp_path = env
    settings(node, db, remote.as_uri())
    add(node, db, "x", 1.0)
    r = gitobj(db).snapshot("first", True, {})
    assert r.pushed and not r.nothing_to_commit
    files = remote_files(remote, tmp_path)
    assert "pyri_database.json" in files and "variables/globals/x.meta.json" in files
    author = git("--git-dir", str(remote), "log", "-1", "--format=%an <%ae>", "main", cwd=tmp_path).strip()
    assert author == "Robot Cell <cell@example.com>"
    r2 = gitobj(db).snapshot("nothing", True, {})
    assert r2.nothing_to_commit and r2.pushed

    add(node, db, "x", 2.0)
    add(node, db, "y", 3.0)
    r3 = gitobj(db).snapshot("second", True, {})
    assert r3.pushed and r3.changed >= 1 and r3.added >= 2
    h = gitobj(db).getf_history(0)
    assert [c.message for c in h] == ["second", "first"]
    assert h[0].entries == 2  # x changed, y added
    assert h[0].id == r3.commit

    # Import the first commit: a dry run, then x only, with overwrite
    res = gitobj(db).import_commit(h[1].id, [], False, True, True, {})
    acts = {e.name: e.action for e in res.entries if e.table == "variables"}
    assert acts == {"x": "changed", "y": "deleted"}
    assert not res.ok and not res.applied
    res = gitobj(db).import_commit(h[1].id, ["globals/x"], True, False, False, {})
    assert res.ok and res.applied
    assert db.getf_variable_value("globals", "x").data[0] == 1.0
    assert "y" in db.getf_variable_names("globals")
    with pytest.raises(RR.InvalidArgumentException):
        gitobj(db).import_commit("--upload-pack=evil", [], False, False, True, {})


def test_local_commit_kept_then_pushed(env):
    node, db, remote, tmp_path = env
    settings(node, db, remote.as_uri())
    add(node, db, "x", 1.0)
    gitobj(db).snapshot("local only", False, {})
    add(node, db, "x", 2.0)
    r = gitobj(db).snapshot("pushed", True, {})
    assert r.pushed
    log = git("--git-dir", str(remote), "log", "--format=%s", "main", cwd=tmp_path).split("\n")
    assert [x for x in log if x] == ["pushed", "local only"]


def test_push_rejected_is_retried(env, monkeypatch):
    node, db, remote, tmp_path = env
    settings(node, db, remote.as_uri())
    add(node, db, "x", 1.0)
    gitobj(db).snapshot("first", True, {})
    # Someone else pushes to the remote while the next snapshot is being made
    other = tmp_path / "other"
    git("clone", "-q", remote.as_uri(), str(other), cwd=tmp_path)
    (other / "README.md").write_text("Cell project\n")
    git("add", "README.md", cwd=other)
    git("-c", "user.name=Other", "-c", "user.email=o@example.com", "commit", "-q", "-m", "readme", cwd=other)
    svc = db._database_tree
    orig = svc.export_tree
    calls = []

    def export_tree(options):
        calls.append(1)
        if len(calls) == 1:
            git("push", "-q", "origin", "main", cwd=other)
        return orig(options)

    monkeypatch.setattr(svc, "export_tree", export_tree)
    add(node, db, "x", 2.0)
    r = gitobj(db).snapshot("second", True, {})
    assert r.pushed and len(calls) == 2
    assert r.warnings == []
    log = git("--git-dir", str(remote), "log", "--format=%s", "main", cwd=tmp_path).split()
    assert log[:2] == ["second", "readme"]
    # The README (not a tree file) is kept
    assert "README.md" in remote_files(remote, tmp_path)


def test_token_is_an_http_header():
    repo = dg.GitRepo("/tmp", token="tok123", token_username="user")
    env = repo._env()
    keys = {env[f"GIT_CONFIG_KEY_{i}"]: env[f"GIT_CONFIG_VALUE_{i}"] for i in range(int(env["GIT_CONFIG_COUNT"]))}
    assert keys["credential.helper"] == ""
    assert keys["http.extraHeader"] == "Authorization: Basic " + base64.b64encode(b"user:tok123").decode()
    assert dg.GitRepo("/tmp")._env()["GIT_CONFIG_COUNT"] == "0"
    assert "tok123" not in repo._message(("push",), b"fatal: bad token tok123")


def test_remote_url_rules():
    for ok in (
        "https://github.com/o/r.git",
        "git@github.com:o/r.git",
        "ssh://git@host/r.git",
        "file:///tmp/r.git",
        "/media/usb drive/cell.git",
        "C:\\backups\\cell.git",
        "\\\\server\\share\\cell.git",
    ):
        assert dg.check_remote_url(ok) == ok
    bad_urls = ("https://u:p@github.com/o/r", "https://token@github.com/o/r", "ext::sh -c x", "-oProxy", "ftp://x/y")
    for bad in (*bad_urls, "relative/cell.git", "cell.git"):
        with pytest.raises(ValueError):
            dg.check_remote_url(bad)


def test_import_times_from_git_history(env, monkeypatch):
    """A tree without timestamps (the default): an import from a commit gets updated_on/by from the latest commit
    that changed the variable's files, and created_by from the commit that added it"""
    import time

    node, db, remote, tmp_path = env
    settings(node, db, remote.as_uri())
    # A reset value of its own, so a value change changes only x.json (the first one otherwise adds x.reset.json)
    db.add_variable3(
        new_variable_definition(node, None, "globals", "x", "double", np.array([1.0]), reset_value=np.array([0.0])),
        True,
    )
    add(node, db, "y", 2.0)
    t1, t2 = int(time.time()) + 1000, int(time.time()) + 2000
    for k in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
        monkeypatch.setenv(k, f"@{t1} +0000")
    gitobj(db).snapshot("first", True, {})
    # Only x's value: only its payload file changes, not its meta file
    db.setf_variable_value("globals", "x", RR.VarValue(np.array([5.0]), "double"))
    for k in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
        monkeypatch.setenv(k, f"@{t2} +0000")
    r = gitobj(db).snapshot("second", True, {})
    assert r.changed == 1
    db.delete_variable("globals", "x")
    db.delete_variable("globals", "y")
    res = gitobj(db).import_commit(r.commit, [], False, False, False, {})
    assert res.ok and res.applied
    tree, _ = db._database_tree.export_tree({"include_timestamps": True})
    x = json.loads(tree["variables/globals/x.meta.json"])
    y = json.loads(tree["variables/globals/y.meta.json"])
    cell = {"name": "Robot Cell", "uuid": None}
    assert x["updated_on"] == t2 * 10**9 and x["updated_by"] == cell and x["created_by"] == cell
    assert y["updated_on"] == t1 * 10**9 and y["updated_by"] == cell


def test_fill_times():
    s_meta = {
        "name": "s",
        "device": "globals",
        "created_on": 5,
        "configurations": {
            "a": {"payload": {"files": {"main": "s.config.a.json"}}},
            "b": {"payload": {"files": {"main": "s.config.b.json"}}},
        },
    }
    k_meta = {"name": "k", "created_on": 5, "updated_on": 7, "payload": {"files": {"main": "k.json"}}}
    g = "variables/globals/"
    tree = {g + "s.meta.json": dt.dumps(s_meta), g + "k.meta.json": dt.dumps(k_meta)}
    history = {
        g + "s.meta.json": {"changed": (10, "Ann"), "added": (10, "Ann")},
        g + "s.config.a.json": {"changed": (30, "Bo"), "added": (10, "Ann")},
        g + "s.config.b.json": {"changed": (20, "Cy"), "added": (10, "Ann")},
        g + "k.json": {"changed": (40, "Di"), "added": (40, "Di")},
    }
    k_before = tree[g + "k.meta.json"]
    # A file changed since the commit: the entry keeps no times from the history
    assert dg.fill_times(dict(tree), history, dirty={g + "s.config.a.json"}) == 0
    assert dg.fill_times(tree, history) == 1
    m = json.loads(tree[g + "s.meta.json"])
    assert m["updated_on"] == 30 * 10**9 and m["updated_by"] == {"name": "Bo", "uuid": None}
    assert m["configurations"]["a"]["updated_on"] == 30 * 10**9
    assert m["configurations"]["b"]["updated_on"] == 20 * 10**9
    assert m["configurations"]["b"]["updated_by"] == {"name": "Cy", "uuid": None}
    assert m["created_by"] == {"name": "Ann", "uuid": None}
    # An entry with its timestamps keeps them
    assert tree[g + "k.meta.json"] == k_before


def test_snapshot_settings(env):
    """lfs and include_timestamps are settings: the snapshots' defaults"""
    node, db, remote, tmp_path = env
    add(node, db, "x", 1.0)
    settings(node, db, remote.as_uri(), include_timestamps=True)
    s = gitobj(db).getf_settings()
    assert s.include_timestamps and not s.lfs
    gitobj(db).snapshot("stamped", True, {})
    meta = json.loads(git("--git-dir", str(remote), "show", "main:variables/globals/x.meta.json", cwd=tmp_path))
    assert "updated_on" in meta
    # A snapshot's options win over the settings
    gitobj(db).snapshot("plain", True, {"include_timestamps": False})
    meta = json.loads(git("--git-dir", str(remote), "show", "main:variables/globals/x.meta.json", cwd=tmp_path))
    assert "updated_on" not in meta
    assert gitobj(db).getf_status().lfs_found == dg.lfs_available()


@pytest.mark.skipif(dg.lfs_available(), reason="git-lfs is installed")
def test_lfs_needs_git_lfs(env):
    node, db, remote, tmp_path = env
    with pytest.raises(RR.InvalidArgumentException, match="git-lfs"):
        settings(node, db, remote.as_uri(), lfs=True)
    settings(node, db, remote.as_uri())
    with pytest.raises(RR.InvalidOperationException, match="git-lfs"):
        gitobj(db).snapshot("lfs", True, {"lfs": True})


def test_lfs_pointers_are_refused(env):
    """A tree stored with LFS but read without git-lfs has pointer files: the import says so"""
    node, db, remote, tmp_path = env
    add(node, db, "x", 1.0)
    tree, _ = db._database_tree.export_tree({})
    tree["variables/globals/x.json"] = (
        b"version https://git-lfs.github.com/spec/v1\noid sha256:" + b"0" * 64 + b"\nsize 12\n"
    )
    with pytest.raises(RR.InvalidArgumentException, match="git LFS pointers"):
        db._database_tree.import_tree(tree, [], True, False, True, {})


def test_local_folder_remote_is_made(env):
    """A remote that is a plain path: history is empty until the first snapshot makes the bare repository"""
    node, db, remote, tmp_path = env
    folder = tmp_path / "usb drive" / "cell1.git"
    settings(node, db, str(folder))
    assert gitobj(db).getf_status().configured
    assert list(gitobj(db).getf_history(0)) == []
    assert not folder.exists()
    add(node, db, "x", 1.0)
    r = gitobj(db).snapshot("first", True, {})
    assert r.pushed
    assert git("--git-dir", str(folder), "rev-parse", "main", cwd=tmp_path).strip() == r.commit
    assert git("--git-dir", str(folder), "rev-parse", "--is-bare-repository", cwd=tmp_path).strip() == "true"
    add(node, db, "x", 2.0)
    assert gitobj(db).snapshot("second", True, {}).pushed
    assert [c.message for c in gitobj(db).getf_history(0)] == ["second", "first"]

    # A folder with other files isn't made a repository
    other = tmp_path / "not_empty"
    other.mkdir()
    (other / "notes.txt").write_text("x")
    settings(node, db, str(other))
    with pytest.raises(RR.InvalidOperationException):
        gitobj(db).snapshot("third", True, {})
    assert sorted(p.name for p in other.iterdir()) == ["notes.txt"]
