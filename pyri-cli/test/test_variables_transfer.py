"""Tests of pyri-cli globals, with a fake variable storage that implements the file functions"""

import argparse
from types import SimpleNamespace

import pytest
import RobotRaconteur as RR

from pyri.cli import __main__ as cli
from pyri.cli import variables_transfer as vt
from pyri.util.variable_files import PartAssembler

FORMATS = [
    SimpleNamespace(
        format="csv",
        display_name="CSV",
        extensions=[".csv"],
        mime_type="text/csv",
        can_import=True,
        can_export=True,
        multiple=False,
        needs_datatype=True,
        binary=False,
        import_datatypes=["double[]"],
    ),
    SimpleNamespace(
        format="rr-json",
        display_name="Robot Raconteur JSON",
        extensions=[".json"],
        mime_type="application/json",
        can_import=True,
        can_export=True,
        multiple=True,
        needs_datatype=False,
        binary=False,
        import_datatypes=[],
    ),
    SimpleNamespace(
        format="rr-json-b64",
        display_name="Robot Raconteur JSON (base64 numbers)",
        extensions=[".json"],
        mime_type="application/json",
        can_import=True,
        can_export=True,
        multiple=True,
        needs_datatype=False,
        binary=False,
        import_datatypes=[],
    ),
]


class FakeNode:
    def NewStructure(self, type_name, client=None):
        return SimpleNamespace()


class ExportGen:
    def __init__(self, data, filename, fmt):
        self.parts = []
        for off in range(0, max(len(data), 1), 4):
            info = (
                SimpleNamespace(filename=filename, format=fmt, mime_type="", total_size=len(data)) if off == 0 else None
            )
            self.parts.append(SimpleNamespace(info=info, data_offset=off, data=data[off : off + 4]))

    def Next(self):
        if not self.parts:
            raise RR.StopIterationException("")
        return self.parts.pop(0)

    def Close(self):
        pass


class ImportGen:
    def __init__(self, storage, args):
        self.storage = storage
        self.args = args
        self.asm = PartAssembler()

    def Next(self, part):
        self.asm.add(part)
        if not self.asm.complete:
            return SimpleNamespace(complete=False, received=self.asm.received)
        self.storage.received = (self.asm.bytes(), self.asm.info, self.args)
        return self.storage.result

    def Close(self):
        pass


class FakeStorage:
    def __init__(self):
        self.exports = []
        self.received = None
        self.result = SimpleNamespace(
            complete=True,
            ok=True,
            dry_run=False,
            format="rr-json",
            items=[SimpleNamespace(name="x", action="add", datatype="double", message="")],
        )

    def getf_variable_formats(self, datatypes):
        return FORMATS if not datatypes else FORMATS[1:]

    def export_variables(self, device, names, fmt, options):
        self.exports.append((device, names, fmt, options))
        return ExportGen(b'{"$type": "double", "$value": 1.5}\n', "x.json", fmt)

    def import_variables(self, device, name, datatype, select, overwrite, dry_run, options):
        return ImportGen(
            self,
            dict(
                device=device,
                name=name,
                datatype=datatype,
                select=select,
                overwrite=overwrite,
                dry_run=dry_run,
                options=options,
            ),
        )


def parse(argv):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="command_name")
    vt.add_arguments(sub)
    return p.parse_args(argv)


def run(storage, argv):
    lines = []
    code = vt.main(parse(argv), storage, FakeNode(), out=lines.append)
    return code, lines


def test_formats():
    code, lines = run(FakeStorage(), ["globals", "formats"])
    assert code == 0 and len(lines) == 3
    assert lines[0].startswith("csv") and "import needs --type" in lines[0]


def test_export(tmp_path):
    s = FakeStorage()
    f = tmp_path / "out.json"
    code, lines = run(s, ["globals", "export", str(f), "--name", "x"])
    assert code == 0 and f.read_bytes().startswith(b'{"$type"')
    assert s.exports[-1] == ("globals", ["x"], "rr-json", {})
    assert not (tmp_path / "out.json.part").exists()
    # Exists: --force needed
    code, _ = run(s, ["globals", "export", str(f)])
    assert code == 1
    code, _ = run(s, ["globals", "export", str(f), "--force", "--b64"])
    assert code == 0 and s.exports[-1][2] == "rr-json-b64" and s.exports[-1][1] == []
    # The format from the extension, or given
    run(s, ["globals", "export", str(tmp_path / "x.csv"), "--name", "x"])
    assert s.exports[-1][2] == "csv"
    run(s, ["globals", "export", str(tmp_path / "x.dat"), "--format", "csv"])
    assert s.exports[-1][2] == "csv"
    # --b64 is for JSON
    assert run(s, ["globals", "export", str(tmp_path / "y.csv"), "--b64"])[0] == 1


def test_import(tmp_path):
    s = FakeStorage()
    f = tmp_path / "in.json"
    f.write_bytes(b'{"$type": "double", "$value": 1.5}')
    code, lines = run(s, ["globals", "import", str(f), "--overwrite", "--name", "x", "--as", "y"])
    assert code == 0 and lines[0] == "Added x (double)"
    data, info, args = s.received
    assert data == f.read_bytes() and info.filename == "in.json" and info.format == "rr-json"
    assert args["overwrite"] and args["select"] == ["x"] and args["name"] == "y"
    # csv needs --type
    c = tmp_path / "m.csv"
    c.write_text("1,2\n")
    assert run(s, ["globals", "import", str(c)])[0] == 1
    code, _ = run(s, ["globals", "import", str(c), "--type", "double[]"])
    assert code == 0 and s.received[2]["datatype"] == "double[]"
    # Unknown extension
    u = tmp_path / "m.xyz"
    u.write_text("1")
    assert run(s, ["globals", "import", str(u)])[0] == 1
    # Errors: exit 1
    s.result = SimpleNamespace(
        complete=True,
        ok=False,
        dry_run=True,
        format="rr-json",
        items=[SimpleNamespace(name="x", action="error", datatype="", message="bad")],
    )
    code, lines = run(s, ["globals", "import", str(f), "--dry-run"])
    assert code == 1 and lines[0] == "Error x: bad"


def test_import_options(tmp_path):
    from pyri.util.variable_files import plain_option

    s = FakeStorage()
    f = tmp_path / "in.json"
    f.write_bytes(b'{"$type": "varvalue{string}", "$value": {}}')
    run(s, ["globals", "import", str(f)])
    assert s.received[2]["options"] == {}
    args = ["--one-variable", "--doc", "d", "--tag", "a:b", "--tag", "c:d", "--persistence", "persistent"]
    run(s, ["globals", "import", str(f), *args, "--protection", "read_only"])
    o = {k: plain_option(v) for k, v in s.received[2]["options"].items()}
    assert o == {
        "split": False,
        "doc": "d",
        "tags": ["a:b", "c:d"],
        "persistence": "persistent",
        "default_protection": "read_only",
    }
    run(s, ["globals", "import", str(f), "--tag", ""])
    assert plain_option(s.received[2]["options"]["tags"]) == []
    # The service's notes about the file
    s.result.extended = {"map": RR.VarValue("true", "string")}
    _, lines = run(s, ["globals", "import", str(f)])
    assert "--one-variable" in lines[-2]
    s.result.extended = {"needs_datatype": RR.VarValue("true", "string")}
    s.result.ok = False
    _, lines = run(s, ["globals", "import", str(f)])
    assert any("--type" in x for x in lines)


def test_old_service(tmp_path):
    code = vt.main(parse(["globals", "formats"]), SimpleNamespace(), FakeNode(), out=lambda x: None)
    assert code == 1


def test_cli_arguments(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(vt, "main", lambda args: calls.append(args) or 0)
    with pytest.raises(SystemExit) as e:
        cli.main(["globals", "import", "a.csv", "--type", "double[*]", "--as", "m", "--dry-run"])
    assert e.value.code == 0
    a = calls[0]
    assert a.globals_command == "import" and a.datatype == "double[*]" and a.as_name == "m" and a.dry_run
    with pytest.raises(SystemExit):
        cli.main(["globals", "export", "a.json", "--bogus"])
