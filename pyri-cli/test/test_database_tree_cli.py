"""pyri-cli db: export and import database trees, with the service (an in-process variable storage), without it
(--database), and with a git server (--repo, a local bare repository)"""

import json
import argparse
import os
import shutil
import subprocess

import numpy as np
import pytest

pytest.importorskip("pyri.variable_storage")

import RobotRaconteur as RR  # noqa: E402
import RobotRaconteurCompanion as RRC  # noqa: E402

from pyri.cli import database_tree as cli_db  # noqa: E402
from pyri.plugins import robdef as robdef_plugins  # noqa: E402
from pyri.util import database_tree as dt  # noqa: E402
from pyri.util.variable_storage import new_variable_definition  # noqa: E402
from pyri.variable_storage.storage import VariableStorageDB  # noqa: E402

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def parse(argv):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="command_name", required=True)
    cli_db.add_arguments(sub)
    return p.parse_args(argv)


def make_db(url="sqlite:///:memory:"):
    node = RR.RobotRaconteurNode()
    node.Init(1)
    RRC.RegisterStdRobDefServiceTypes(node)
    robdef_plugins.register_all_plugin_robdefs(node)
    db = VariableStorageDB(url, node=node)
    db.RRServiceObjectInit(None, "")
    return node, db


def populate(node, db):
    def add(device, name, datatype, value, **kw):
        db.add_variable3(new_variable_definition(node, None, device, name, datatype, value, **kw), False)

    add("globals", "x", "double", np.array([1.5]))
    add("procedure", "pick", "string", "def pick():\n    pass\n", tags=["procedure:pyri"])


@pytest.fixture
def env():
    node, db = make_db()
    populate(node, db)
    yield node, db
    db.close()
    node.Shutdown()


def run(argv, db=None, node=None):
    lines = []
    code = cli_db.main(parse(argv), var_storage=db, node=node, out=lines.append)
    return code, lines


def git(*args, cwd):
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True, env=env).stdout


def test_export_import_with_service(env, tmp_path):
    node, db = env
    folder = tmp_path / "tree"
    code, lines = run(["db", "export", str(folder)], db, node)
    assert code == 0, lines
    assert (folder / "variables/procedure/pick.py").read_text() == "def pick():\n    pass\n"
    assert "added" in lines[-1]
    code, lines = run(["db", "export", str(folder)], db, node)
    assert lines[-1].endswith("0 added, 0 changed, 0 deleted file(s)")

    db.setf_variable_value("globals", "x", RR.VarValue(np.array([7.0]), "double"))
    code, lines = run(["db", "import", str(folder), "--dry-run"], db, node)
    assert code == 0, lines
    assert any(line.startswith("changed   variables/globals/x.meta.json: value changed") for line in lines)
    assert lines[-1].startswith("Dry run:") and "--overwrite" in lines[-1]
    code, lines = run(["db", "import", str(folder)], db, node)
    assert code == 1
    assert lines[-1].startswith("Nothing imported:") and "--overwrite" in lines[-1]
    assert db.getf_variable_value("globals", "x").data[0] == 7.0
    code, lines = run(["db", "import", str(folder), "-s", "globals/x", "--overwrite"], db, node)
    assert code == 0, lines
    assert lines[-1].startswith("Imported:")
    assert db.getf_variable_value("globals", "x").data[0] == 1.5
    code, lines = run(["db", "formats"], db, node)
    assert any(line.startswith("rr-json ") for line in lines)


def test_import_zip(env, tmp_path):
    node, db = env
    tree, _ = db._database_tree.export_tree({})
    z = tmp_path / "t.zip"
    z.write_bytes(dt.zip_bytes(tree))
    code, lines = run(["db", "import", str(z)], db, node)
    assert code == 0 and lines[-1].startswith("Nothing to import")


def test_offline(tmp_path):
    src = tmp_path / "src.db"
    node, db = make_db(f"sqlite:///{src}")
    populate(node, db)
    db.close()
    node.Shutdown()
    folder = tmp_path / "tree"
    code, lines = run(["db", "export", str(folder), "--database", str(src)])
    assert code == 0, lines
    assert (folder / "variables/globals/x.meta.json").is_file()
    new = tmp_path / "new.db"
    code, lines = run(["db", "import", str(folder), "--database", str(new)])
    assert code == 0, lines
    node2, db2 = make_db(f"sqlite:///{new}")
    try:
        assert db2.getf_variable_value("procedure", "pick").data == "def pick():\n    pass\n"
    finally:
        db2.close()
        node2.Shutdown()
    folder2 = tmp_path / "tree2"
    run(["db", "export", str(folder2), "--database", str(new)])
    t1, t2 = dt.read_folder(folder), dt.read_folder(folder2)
    assert {p for p in t1 if p.startswith("variables/")} == {p for p in t2 if p.startswith("variables/")}
    for p in t1:
        if p.startswith("variables/"):
            assert t1[p] == t2[p], p


def test_arguments(env, tmp_path):
    node, db = env
    code, _ = run(["db", "export"], db, node)
    assert code == 1
    code, _ = run(["db", "export", str(tmp_path), "--repo", "file:///x"], db, node)
    assert code == 1
    code, _ = run(["db", "export", str(tmp_path), "--push"], db, node)
    assert code == 1


@needs_git
def test_commit_in_folder(env, tmp_path):
    node, db = env
    folder = tmp_path / "proj"
    folder.mkdir()
    git("init", "-q", "-b", "main", cwd=folder)
    git("config", "user.name", "T", cwd=folder)
    git("config", "user.email", "t@example.com", cwd=folder)
    (folder / "README.md").write_text("notes\n")
    code, lines = run(["db", "export", str(folder), "--commit", "-m", "snap"], db, node)
    assert code == 0, lines
    files = git("ls-files", cwd=folder).split()
    assert "variables/globals/x.meta.json" in files
    assert "README.md" not in files  # only the tree's files are committed
    code, lines = run(["db", "export", str(folder), "--commit"], db, node)
    assert "Nothing to commit" in lines


@needs_git
def test_import_folder_uses_git_history(env, tmp_path, monkeypatch):
    """A tree in a folder of a git working copy (here a subfolder): the variables get their timestamps from its
    history, except those with changes not committed yet"""
    import time

    node, db = env
    proj = tmp_path / "proj"
    proj.mkdir()
    git("init", "-q", "-b", "main", cwd=proj)
    git("config", "user.name", "T", cwd=proj)
    git("config", "user.email", "t@example.com", cwd=proj)
    folder = proj / "db"
    t1 = int(time.time()) + 1000
    for k in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
        monkeypatch.setenv(k, f"@{t1} +0000")
    code, lines = run(["db", "export", str(folder), "--commit", "-m", "snap"], db, node)
    assert code == 0, lines
    db.setf_variable_value("procedure", "pick", RR.VarValue("def pick():\n    return 1\n", "string"))
    code, lines = run(["db", "export", str(folder)], db, node)  # not committed
    assert code == 0, lines

    node2, db2 = make_db()
    try:
        code, lines = run(["db", "import", str(folder)], db2, node2)
        assert code == 0, lines
        tree, _ = db2._database_tree.export_tree({"include_timestamps": True})
        x = json.loads(tree["variables/globals/x.meta.json"])
        assert x["updated_on"] == t1 * 10**9
        assert x["updated_by"] == x["created_by"] == {"name": "T", "uuid": None}
        pick = json.loads(tree["variables/procedure/pick.meta.json"])
        assert pick["updated_on"] < t1 * 10**9 and pick["updated_by"]["name"] != "T"  # the import's
    finally:
        db2.close()
        node2.Shutdown()


@needs_git
def test_repo(env, tmp_path, monkeypatch):
    import platformdirs

    node, db = env
    monkeypatch.setattr(platformdirs, "user_cache_dir", lambda *a, **k: str(tmp_path / "cache"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "T")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "T")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@example.com")
    remote = tmp_path / "remote.git"
    git("init", "-q", "--bare", "-b", "main", str(remote), cwd=tmp_path)
    code, lines = run(["db", "export", "--repo", remote.as_uri(), "-m", "first"], db, node)
    assert code == 0, lines
    assert any(line.startswith("Pushed") for line in lines)
    first = git("--git-dir", str(remote), "rev-parse", "main", cwd=tmp_path).strip()
    db.setf_variable_value("globals", "x", RR.VarValue(np.array([3.0]), "double"))
    code, lines = run(["db", "export", "--repo", remote.as_uri(), "-m", "second"], db, node)
    assert code == 0, lines
    code, lines = run(["db", "import", "--repo", remote.as_uri(), "--ref", first, "--overwrite"], db, node)
    assert code == 0, lines
    assert db.getf_variable_value("globals", "x").data[0] == 1.5
    # A tag the working copy hasn't fetched
    git("--git-dir", str(remote), "tag", "v1", first, cwd=tmp_path)
    db.setf_variable_value("globals", "x", RR.VarValue(np.array([4.0]), "double"))
    code, lines = run(["db", "import", "--repo", remote.as_uri(), "--ref", "v1", "--overwrite"], db, node)
    assert code == 0, lines
    assert db.getf_variable_value("globals", "x").data[0] == 1.5
    code, lines = run(["db", "import", "--repo", remote.as_uri(), "--ref", "no-such-tag"], db, node)
    assert code != 0
    # Without timestamps in the tree, an added variable gets them from git's history
    db.delete_variable("globals", "x")
    code, lines = run(["db", "import", "--repo", remote.as_uri()], db, node)
    assert code == 0, lines
    tree, _ = db._database_tree.export_tree({"include_timestamps": True})
    x = json.loads(tree["variables/globals/x.meta.json"])
    assert x["updated_by"] == {"name": "T", "uuid": None} and x["created_by"] == {"name": "T", "uuid": None}


@needs_git
def test_repo_local_folder_is_made(env, tmp_path, monkeypatch):
    import platformdirs

    node, db = env
    monkeypatch.setattr(platformdirs, "user_cache_dir", lambda *a, **k: str(tmp_path / "cache"))
    for k, v in (("NAME", "T"), ("EMAIL", "t@example.com")):
        monkeypatch.setenv(f"GIT_AUTHOR_{k}", v)
        monkeypatch.setenv(f"GIT_COMMITTER_{k}", v)
    folder = tmp_path / "backup drive" / "cell.git"
    code, lines = run(["db", "export", "--repo", str(folder), "-m", "first"], db, node)
    assert code == 0, lines
    assert git("--git-dir", str(folder), "log", "-1", "--format=%s", "main", cwd=tmp_path).strip() == "first"
    db.setf_variable_value("globals", "x", RR.VarValue(np.array([3.0]), "double"))
    code, lines = run(["db", "import", "--repo", str(folder), "--overwrite"], db, node)
    assert code == 0, lines
    assert db.getf_variable_value("globals", "x").data[0] == 1.5


def write_minimal_tree(folder, current="sim"):
    """A tree as another tool might write it: only the fields an import needs"""
    files = {
        "pyri_database.json": {"format": "pyri-database-tree", "format_version": 1, "current_configuration": current},
        "variables/procedure/pick.meta.json": {
            "name": "pick",
            "device": "procedure",
            "datatype": "string",
            "tags": ["procedure:pyri"],
            "payload": {"format": "python", "files": {"main": "pick.py"}},
        },
        "variables/globals/speed.meta.json": {
            "name": "speed",
            "device": "globals",
            "datatype": "double",
            "payload": {"format": "rr-json", "files": {"main": "speed.json"}},
        },
        "variables/globals/speed.json": {"$type": "double", "$value": 0.25},
        "configurations/sim.meta.json": {"name": "sim"},
    }
    for path, d in files.items():
        p = folder / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d))
    (folder / "variables/procedure/pick.py").write_bytes(b"def pick():\n    pass\n")


def test_check(tmp_path):
    tree = tmp_path / "tree"
    write_minimal_tree(tree)
    code, lines = run(["db", "check", str(tree)])
    assert code == 0 and lines[-1] == "OK: 3 entries", lines
    # An error: a payload file is missing, an unknown format
    (tree / "variables/globals/speed.json").unlink()
    meta = json.loads((tree / "variables/procedure/pick.meta.json").read_text())
    meta["payload"]["format"] = "no-such-format"
    (tree / "variables/procedure/pick.meta.json").write_text(json.dumps(meta))
    code, lines = run(["db", "check", str(tree)])
    assert code == 1, lines
    text = "\n".join(lines)
    assert "speed.json is missing" in text and "no-such-format" in text and lines[-1] == "2 error(s) in 3 entries"


def test_build_new_database(tmp_path):
    tree = tmp_path / "tree"
    write_minimal_tree(tree)
    path = tmp_path / "new.db"
    # A dry run, or a failed import, leaves no file
    code, lines = run(["db", "import", str(tree), "--database", str(path), "--dry-run"])
    assert code == 0 and not path.exists(), lines
    code, lines = run(["db", "import", str(tree), "--database", str(tmp_path / "missing" / "new.db")])
    assert code == 1 and not (tmp_path / "missing").exists()
    code, lines = run(["db", "import", str(tree), "--database", str(path)])
    assert code == 0 and path.is_file(), lines
    assert f"Made the database {path}" in lines
    node, db = make_db(f"sqlite:///{path}")
    try:
        assert db.getf_variable_value("globals", "speed").data == 0.25
        assert db.getf_variable_value("procedure", "pick").data == "def pick():\n    pass\n"
        # The tree's current configuration is the new project's
        assert db._current_configuration == "sim"
    finally:
        db.close()
        node.Shutdown()
