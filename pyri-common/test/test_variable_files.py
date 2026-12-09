"""pyri.util.variable_files and pyri.plugins.variable_format"""

import warnings
from types import SimpleNamespace

import numpy as np
import pytest

from pyri.plugins import variable_format as vf
from pyri.util import variable_files as f


class FakeNode:
    def NewStructure(self, type_name, client=None):
        return SimpleNamespace(type_name=type_name)


def parts_of(data, chunk):
    node = FakeNode()
    out = []
    for off, c in f.split_parts(data, chunk):
        info = f.new_file_info(node, None, "a.json", "rr-json", "application/json", len(data)) if off == 0 else None
        out.append(f.make_part(node, None, off, c, info))
    return out


@pytest.mark.parametrize("size", [0, 1, 10, 11, 25])
def test_split_and_assemble(size):
    data = bytes(range(size))
    parts = parts_of(data, 5)
    assert len(parts) == max(1, -(-size // 5))
    asm = f.PartAssembler()
    for p in parts:
        assert not asm.complete or size == 0
        asm.add(p)
    assert asm.complete and asm.bytes() == data and asm.info.filename == "a.json"


def test_assembler_errors():
    data = bytes(range(20))
    parts = parts_of(data, 5)
    asm = f.PartAssembler()
    with pytest.raises(ValueError, match="info"):
        asm.add(parts[1])
    asm = f.PartAssembler()
    asm.add(parts[0])
    with pytest.raises(ValueError, match="offset"):
        asm.add(parts[2])
    with pytest.raises(ValueError, match="incomplete"):
        asm.bytes()
    with pytest.raises(ValueError, match="allowed"):
        f.PartAssembler(max_size=10).add(parts[0])
    with pytest.raises(ValueError, match="allowed"):
        f.PartAssembler(max_part_size=4).add(parts[0])
    big = parts_of(data, 5)[0]
    big.data = np.zeros(30, dtype=np.uint8)
    with pytest.raises(ValueError, match="more than"):
        f.PartAssembler().add(big)


FORMATS = [
    SimpleNamespace(format="csv", extensions=[".csv"], mime_type="text/csv", can_import=True),
    SimpleNamespace(format="rr-json", extensions=[".json"], mime_type="application/json", can_import=True),
    SimpleNamespace(format="out", extensions=[".out"], mime_type="", can_import=False),
]


def test_dialog_helpers():
    assert f.file_extension("dir/a.b.CSV") == ".csv" and f.file_extension(".hidden") == ""
    assert f.format_for_filename("x.JSON", FORMATS) == "rr-json"
    assert f.format_for_filename("x.out", FORMATS, can_import=True) is None
    assert f.format_for_filename("x", FORMATS) is None
    assert f.name_from_filename("C:\\data\\my-values 2.json") == "my_values_2"
    assert f.name_from_filename("2x.json") == "x" and f.name_from_filename("___.csv") == ""
    assert f.default_export_filename("globals", ["x"], ".csv") == "x.csv"
    assert f.default_export_filename("globals", ["x", "y"], ".json") == "globals.json"
    assert f.accept_attribute(FORMATS) == ".csv,text/csv,.json,application/json"
    res = SimpleNamespace(
        dry_run=True,
        items=[
            SimpleNamespace(name="a", action="add", datatype="double", message=""),
            SimpleNamespace(name="b", action="skip", datatype="int32", message="it exists"),
        ],
    )
    assert f.import_summary_lines(res) == ["Would add a (double)", "Would skip b (int32): it exists"]
    assert f.import_summary(res).splitlines()[0] == "Would add: 1, would skip: 1"


class _Factory(vf.PyriVariableFormatPluginFactory):
    def __init__(self, name, ids):
        super().__init__()
        self.name, self.ids = name, ids

    def get_plugin_name(self):
        return self.name

    def get_formats(self):
        return [vf.VariableFormatInfo(i, i.upper(), ["." + i], "x/" + i) for i in self.ids]


def test_format_registry():
    a, b = _Factory("a", ["one", "two"]), _Factory("b", ["two", "three"])
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        formats = vf.get_all_variable_formats([a, b])
    assert sorted(formats) == ["one", "three", "two"]
    assert formats["two"][0] is b and len(w) == 1
    ctx = vf.VariableFormatContext(options={"robdefs": True})
    ctx.check_datatype("anything")  # no checker: accepts
    with pytest.raises(vf.VariableFormatError):
        a.export_variables("one", ctx, [])


def test_import_options_and_flags():
    import RobotRaconteur as RR

    from pyri.util.variable_files import import_options, parse_tags, plain_option, result_flags

    assert import_options() == {}
    o = import_options(split=False, doc="", tags=["a:b"], persistence="normal", default_protection="")
    assert set(o) == {"split", "doc", "tags", "persistence"}
    assert plain_option(o["split"]) is False and plain_option(o["tags"]) == ["a:b"] and plain_option(o["doc"]) == ""
    assert plain_option(np.array([3.5])) == 3.5 and plain_option(np.array([1, 2])) == [1, 2]

    class Res:
        extended = {"map": RR.VarValue("true", "string"), "metadata": RR.VarValue("false", "string")}

    assert result_flags(Res()) == {"map": True, "metadata": False}
    assert parse_tags(" a:b, c:d  e:f,") == ["a:b", "c:d", "e:f"]
