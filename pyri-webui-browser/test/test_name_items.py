"""Items and code snippets of the name pickers (name_items, no browser needed)"""

import importlib.util
from collections import namedtuple
from pathlib import Path

import numpy as np
import pytest

# pyri.webui_browser needs Pyodide (js), so the module is loaded on its own
_spec = importlib.util.spec_from_file_location(
    "name_items", Path(__file__).parent.parent / "src" / "pyri" / "webui_browser" / "name_items.py"
)
ni = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ni)

Info = namedtuple("Info", ["name", "datatype", "tags", "persistence"], defaults=[1])


def test_global_items_quiet_last_and_detail():
    items = ni.global_items(
        [
            Info("zeta", "double", []),
            Info("img1", "Image", ["display:quiet", "bundle:seq1=1"]),
            Info("alpha", "JointPose", ["kind:joint_pose"]),
        ]
    )
    assert [i["name"] for i in items] == ["alpha", "zeta", "img1"]
    assert items[0]["detail"] == "JointPose  kind:joint_pose"
    assert "group" not in items[0]
    assert items[2]["group"] == "Quiet"
    assert "display:quiet" not in items[2]["detail"]


def test_procedure_items_kind():
    items = ni.procedure_items([Info("b", "string", ["procedure:blockly"]), Info("a", "string", ["procedure:pyri"])])
    assert items == [{"name": "a", "detail": "PyRI"}, {"name": "b", "detail": "Blockly"}]


def test_tag_items_strip_params_and_count():
    items = ni.tag_items([Info("a", "", ["bundle:poses=1", "kind:joint_pose"]), Info("b", "", ["bundle:poses=2"])])
    assert items == [
        {"name": "bundle:poses", "detail": "2 variables"},
        {"name": "kind:joint_pose", "detail": "1 variable"},
    ]


@pytest.mark.parametrize(
    "kind,expected",
    [
        ("get", 'global_variable_get("pose1")'),
        ("set", 'global_variable_set("pose1", value)'),
        ("name", '"pose1"'),
        ("delete", 'global_variable_delete("pose1")'),
    ],
)
def test_simple_snippets(kind, expected):
    assert ni.global_snippet(kind, "pose1") == expected


def test_add_snippet_number():
    info = Info("speed", "double", [], 2)
    assert ni.global_snippet("add", "speed", info, 0.5) == (
        'global_variable_add("speed", "number", 0.5, "persistent", None)'
    )


def test_add_snippet_array_with_tags_and_const():
    info = Info("q", "double[]", ["kind:joint_pose"], 3)
    assert ni.global_snippet("add", "q", info, np.array([1.0, 2.5])) == (
        'global_variable_add("q", "array", [1.0, 2.5], "constant", None, tags=["kind:joint_pose"])'
    )


def test_add_snippet_matrix_and_string():
    assert ni.global_snippet("add", "m", Info("m", "double[*]", [], 0), np.eye(2)) == (
        'global_variable_add("m", "matrix", [[1.0, 0.0], [0.0, 1.0]], "temporary", None)'
    )
    assert ni.global_snippet("add", "s", Info("s", "string", []), 'a "b"') == (
        'global_variable_add("s", "string", "a \\"b\\"", "normal", None)'
    )


def test_add_snippet_unknown_value_and_unsupported_type():
    assert ni.global_snippet("add", "x", Info("x", "double", []), object()).endswith("  # TODO: the value")
    assert not ni.can_add(Info("p", "com.robotraconteur.robotics.joints.JointPose", []))
    with pytest.raises(ValueError):
        ni.global_snippet("add", "p", Info("p", "Pose", []), None)


def test_name_regex():
    import re

    r = re.compile(ni.NAME_REGEX)
    assert r.match("pose_1") and r.match("a")
    assert not r.match("1pose") and not r.match("pose_") and not r.match("a b")


def test_add_snippet_numpy_scalar_values():
    info = Info("speed", "double", [])
    expected = 'global_variable_add("speed", "number", 1.5, "normal", None)'
    assert ni.global_snippet("add", "speed", info, np.float64(1.5)) == expected
    assert ni.global_snippet("add", "speed", info, np.array([1.5])) == expected
