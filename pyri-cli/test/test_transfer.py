"""Tests of pyri-cli procedure export and import, with an in-memory variable storage"""

import json
from types import SimpleNamespace

import pytest

from pyri.cli import __main__ as cli
from pyri.cli import transfer

PROC_SRC = "def pick():\n    print('pick')\n"
BLOCKLY = {
    "blocks": {
        "languageVersion": 0,
        "blocks": [{"type": "procedures_defnoreturn", "id": "a", "fields": {"NAME": "place"}}],
    }
}
MODULE_SRC = "from pyri.user_module import procedure\n\n\n@procedure\ndef go():\n    pass\n"


class FakeVariableStorage:
    def __init__(self):
        self.vars = {}  # (device, name) -> dict
        self._uid = 0

    def add(self, device, name, value, tags, doc=""):
        self._uid += 1
        self.vars[(device, name)] = {"value": value, "tags": list(tags), "doc": doc, "uid": f"uid{self._uid}"}

    def query_variables_info(self, filter):
        f = json.loads(filter)
        out = []
        for (device, name), v in self.vars.items():
            if device != f["device"]:
                continue
            if not set(v["tags"]) & set(f["tags"]["$in"]):
                continue
            out.append(SimpleNamespace(device=device, name=name, tags=list(v["tags"]), doc=v["doc"], uid=v["uid"]))
        return out

    def getf_variable_value(self, device, name):
        return SimpleNamespace(data=self.vars[(device, name)]["value"])

    def getf_variable_names(self, device):
        return [n for d, n in self.vars if d == device]

    def getf_variable_tags(self, device, name):
        return list(self.vars[(device, name)]["tags"])

    def setf_variable_value(self, device, name, value):
        self.vars[(device, name)]["value"] = value.data

    def update_variable_tags(self, device, name, remove, add):
        if any(t.startswith("undefined:") for t in add):
            raise Exception("the tag category 'undefined' is not defined")
        v = self.vars[(device, name)]
        v["tags"] = [t for t in v["tags"] if t not in remove] + list(add)

    def add_variable3(self, d, overwrite):
        assert d.persistence == 3 and d.datatype == "string"
        self.add(d.device, d.name, d.value.data, d.tags, d.doc)


class FakeNode:
    def NewStructure(self, type_name, client):
        return SimpleNamespace()


def make_storage():
    s = FakeVariableStorage()
    s.add("procedure", "pick", PROC_SRC, ["procedure:pyri", "project:cell"], "Pick a part")
    s.add("procedure", "place", json.dumps(BLOCKLY), ["procedure:blockly"])
    s.add("user_module", "cell_utils", MODULE_SRC, ["user_module:python"])
    # Not a procedure: no procedure tag
    s.add("procedure", "other", "x", ["something"])
    return s


def run_import(storage, folder, **kw):
    lines = []
    result = transfer.import_items(storage, folder, node=FakeNode(), out=lines.append, **kw)
    return result, lines


def test_export_writes_files_and_manifest(tmp_path):
    out = tmp_path / "out"
    items = transfer.export_items(make_storage(), out, out=lambda s: None)
    assert [(i["kind"], i["name"]) for i in items] == [
        ("procedure", "pick"),
        ("procedure", "place"),
        ("user_module", "cell_utils"),
    ]
    assert (out / "procedures" / "pick.py").read_text() == PROC_SRC
    assert json.loads((out / "procedures" / "place.blockly.json").read_text()) == BLOCKLY
    assert (out / "user_modules" / "cell_utils.py").read_text() == MODULE_SRC
    manifest = json.loads((out / "pyri_export.json").read_text())
    assert manifest["format"] == "pyri-export"
    pick = manifest["items"][0]
    assert pick["tags"] == ["project:cell"] and pick["doc"] == "Pick a part" and pick["language"] == "pyri"


def test_export_filters(tmp_path):
    items = transfer.export_items(make_storage(), tmp_path / "a", user_modules=False, out=lambda s: None)
    assert {i["name"] for i in items} == {"pick", "place"}
    items = transfer.export_items(make_storage(), tmp_path / "b", names=["cell_utils"], out=lambda s: None)
    assert [i["name"] for i in items] == ["cell_utils"]
    with pytest.raises(transfer.TransferError, match="Not found: nope"):
        transfer.export_items(make_storage(), tmp_path / "c", names=["nope"], out=lambda s: None)


def test_export_refuses_non_empty_folder(tmp_path):
    (tmp_path / "x").write_text("")
    with pytest.raises(transfer.TransferError, match="not empty"):
        transfer.export_items(make_storage(), tmp_path, out=lambda s: None)
    transfer.export_items(make_storage(), tmp_path, force=True, out=lambda s: None)


def test_round_trip(tmp_path):
    transfer.export_items(make_storage(), tmp_path, out=lambda s: None)
    target = FakeVariableStorage()
    (imported, skipped, failed), _ = run_import(target, tmp_path)
    assert sorted(imported) == ["cell_utils", "pick", "place"] and not skipped and not failed
    assert target.vars[("procedure", "pick")]["value"] == PROC_SRC
    assert target.vars[("procedure", "pick")]["tags"] == ["procedure:pyri", "project:cell"]
    assert target.vars[("procedure", "pick")]["doc"] == "Pick a part"
    # Blockly is stored compact
    assert target.vars[("procedure", "place")]["value"] == json.dumps(BLOCKLY)
    assert target.vars[("user_module", "cell_utils")]["tags"] == ["user_module:python"]


def test_import_skips_existing_unless_overwrite(tmp_path):
    transfer.export_items(make_storage(), tmp_path, out=lambda s: None)
    (tmp_path / "procedures" / "pick.py").write_text("def pick():\n    pass\n")
    target = make_storage()
    uid = target.vars[("procedure", "pick")]["uid"]
    (imported, skipped, failed), lines = run_import(target, tmp_path, names=["pick"])
    assert skipped == ["pick"] and "use --overwrite" in lines[0]
    assert target.vars[("procedure", "pick")]["value"] == PROC_SRC

    (imported, skipped, failed), _ = run_import(target, tmp_path, names=["pick"], overwrite=True)
    assert imported == ["pick"]
    assert target.vars[("procedure", "pick")]["value"] == "def pick():\n    pass\n"
    assert target.vars[("procedure", "pick")]["uid"] == uid


def test_import_warns_about_undefined_tags(tmp_path):
    transfer.export_items(make_storage(), tmp_path, names=["pick"], out=lambda s: None)
    manifest = json.loads((tmp_path / "pyri_export.json").read_text())
    manifest["items"][0]["tags"].append("undefined:x")
    (tmp_path / "pyri_export.json").write_text(json.dumps(manifest))
    target = FakeVariableStorage()
    (imported, _, failed), lines = run_import(target, tmp_path)
    assert imported == ["pick"] and not failed
    assert target.vars[("procedure", "pick")]["tags"] == ["procedure:pyri", "project:cell"]
    assert any("tag undefined:x not added" in line for line in lines)


def test_import_dry_run_stores_nothing(tmp_path):
    transfer.export_items(make_storage(), tmp_path, out=lambda s: None)
    target = FakeVariableStorage()
    (imported, _, _), lines = run_import(target, tmp_path, dry_run=True)
    assert len(imported) == 3 and not target.vars
    assert lines[0].startswith("Would import")


def test_import_without_manifest(tmp_path):
    (tmp_path / "procedures").mkdir()
    (tmp_path / "procedures" / "pick.py").write_text(PROC_SRC)
    (tmp_path / "procedures" / "place.blockly.json").write_text(json.dumps(BLOCKLY))
    (tmp_path / "procedures" / "README.txt").write_text("ignored")
    (tmp_path / "user_modules").mkdir()
    (tmp_path / "user_modules" / "cell_utils.py").write_text(MODULE_SRC)
    target = FakeVariableStorage()
    (imported, _, failed), _ = run_import(target, tmp_path)
    assert sorted(imported) == ["cell_utils", "pick", "place"] and not failed
    assert target.vars[("procedure", "place")]["tags"] == ["procedure:blockly"]


@pytest.mark.parametrize(
    "path,content,message",
    [
        ("procedures/pick.py", "def other():\n    pass\n", "must define a function named pick"),
        ("procedures/pick.py", "def pick(:\n", "syntax error"),
        ("procedures/1pick.py", "def x(): pass\n", "1pick"),
        ("procedures/place.blockly.json", "{}", "not a Blockly workspace"),
        ("procedures/place.blockly.json", json.dumps({"blocks": {"blocks": []}}), "procedure block named place"),
        ("user_modules/Bad.py", "", "invalid name"),
        ("user_modules/good.py", "def (", "syntax error"),
    ],
)
def test_import_checks(tmp_path, path, content, message):
    p = tmp_path / path
    p.parent.mkdir(parents=True)
    p.write_text(content)
    target = FakeVariableStorage()
    (imported, _, failed), lines = run_import(target, tmp_path)
    assert failed and not imported and not target.vars
    assert message in lines[0]


def test_import_refuses_other_kind(tmp_path):
    (tmp_path / "procedures").mkdir()
    (tmp_path / "procedures" / "place.py").write_text("def place():\n    pass\n")
    target = make_storage()
    (_, _, failed), lines = run_import(target, tmp_path, overwrite=True)
    assert failed == ["place"] and "another kind" in lines[0]


def test_import_newer_manifest(tmp_path):
    (tmp_path / "pyri_export.json").write_text(json.dumps({"format": "pyri-export", "version": 99, "items": []}))
    with pytest.raises(transfer.TransferError, match="newer"):
        run_import(FakeVariableStorage(), tmp_path)


def test_cli_arguments(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(transfer, "main", lambda args: calls.append(args) or 0)
    with pytest.raises(SystemExit) as e:
        cli.main(["procedure", "import", str(tmp_path), "--overwrite", "--name", "a", "--name", "b", "--user-modules"])
    assert e.value.code == 0
    args = calls[0]
    assert args.procedure_command == "import" and args.overwrite and args.name == ["a", "b"]
    assert args.user_modules and not args.procedures and not args.dry_run
    # proc is the short name
    with pytest.raises(SystemExit) as e:
        cli.main(["proc", "export", str(tmp_path)])
    assert e.value.code == 0 and calls[1].procedure_command == "export"
    with pytest.raises(SystemExit):
        cli.main(["procedure", "export", str(tmp_path), "--procedures", "--user-modules"])
    with pytest.raises(SystemExit):
        cli.main(["procedure", "export", str(tmp_path), "--bogus"])
    # No longer top-level commands
    with pytest.raises(SystemExit) as e:
        cli.main(["export", str(tmp_path)])
    assert e.value.code == 2


def test_main_exit_codes(tmp_path, capsys):
    storage = make_storage()
    parse = lambda argv: _parse(argv)  # noqa: E731
    assert transfer.main(parse(["procedure", "export", str(tmp_path / "e")]), storage) == 0
    assert "Exported 3 item(s)" in capsys.readouterr().out
    # Everything exists: skipped, which is not a failure
    assert transfer.main(parse(["procedure", "import", str(tmp_path / "e")]), storage) == 0
    assert "skipped 3, failed 0" in capsys.readouterr().out
    assert transfer.main(parse(["procedure", "import", str(tmp_path / "missing")]), storage) == 1
    assert "is not a folder" in capsys.readouterr().err


def _parse(argv):
    import argparse

    parser = argparse.ArgumentParser()
    transfer.add_arguments(parser.add_subparsers(dest="command_name"))
    return parser.parse_args(argv)
