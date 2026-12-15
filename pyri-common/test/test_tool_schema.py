from typing import Annotated, Any, Dict, List, Literal, Optional

import pytest

from pyri.util import tool_schema
from pyri.util.tool_schema import ArgumentError


def move(
    joints: List[float],
    speed: Annotated[float, "Percent of the maximum speed"] = 25,
    frame: Literal["robot", "world"] = "robot",
    label: Optional[str] = None,
    extra: Dict[str, int] = None,
    anything=None,
) -> dict:
    """Move the robot

    More text."""


def test_function_schema():
    s = tool_schema.function_schema(move)
    assert s["type"] == "object" and s["additionalProperties"] is False
    assert s["required"] == ["joints"]
    p = s["properties"]
    assert p["joints"] == {"type": "array", "items": {"type": "number"}}
    assert p["speed"] == {"type": "number", "description": "Percent of the maximum speed", "default": 25}
    assert p["frame"] == {"enum": ["robot", "world"], "default": "robot"}
    assert p["label"] == {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None}
    assert p["extra"]["anyOf"] == [{"type": "object", "additionalProperties": {"type": "integer"}}, {"type": "null"}]
    assert p["anything"] == {"default": None}


def test_skip_first_and_no_required():
    def tool(ctx, robot: str = "robot"):
        pass

    s = tool_schema.function_schema(tool, skip_first=True)
    assert list(s["properties"]) == ["robot"] and "required" not in s
    with pytest.raises(TypeError):
        tool_schema.function_schema(lambda: None, skip_first=True)


def test_bind_converts_and_checks():
    args = tool_schema.bind_arguments(move, {"joints": [1, 2.5], "speed": 10, "extra": {"a": 2.0}})
    assert args == {"joints": [1.0, 2.5], "speed": 10.0, "extra": {"a": 2}}
    assert isinstance(args["joints"][0], float)
    assert tool_schema.bind_arguments(move, {"joints": [], "label": None}) == {"joints": [], "label": None}


def test_bind_errors_name_every_problem():
    with pytest.raises(ArgumentError) as e:
        tool_schema.bind_arguments(move, {"speed": "fast", "frame": "tool", "bogus": 1, "joints": [1, "x"]})
    msg = str(e.value)
    assert "unknown arguments bogus" in msg
    assert "speed: must be a number, not a string" in msg
    assert "frame: must be one of 'robot', 'world', not 'tool'" in msg
    assert "joints[1]: must be a number" in msg
    with pytest.raises(ArgumentError, match="joints: required"):
        tool_schema.bind_arguments(move, {})
    with pytest.raises(ArgumentError, match="must be an object"):
        tool_schema.bind_arguments(move, [1])


def test_bool_is_not_a_number():
    def f(n: int, x: float, b: bool):
        pass

    with pytest.raises(ArgumentError) as e:
        tool_schema.bind_arguments(f, {"n": True, "x": False, "b": 1})
    assert "n: must be an integer" in str(e.value)
    assert "x: must be a number" in str(e.value)
    assert "b: must be true or false" in str(e.value)
    with pytest.raises(ArgumentError, match="must be an integer"):
        tool_schema.bind_arguments(f, {"n": 1.5, "x": 1, "b": True})
    assert tool_schema.bind_arguments(f, {"n": 2.0, "x": 1, "b": True}) == {"n": 2, "x": 1.0, "b": True}


def test_unsupported_types():
    class Pose:
        pass

    def f(p: Pose):
        pass

    def g(d: Dict[int, str]):
        pass

    def h(*args):
        pass

    def r() -> Pose:
        pass

    for fn in (f, g, h):
        with pytest.raises(TypeError):
            tool_schema.function_parameters(fn)
    tool_schema.function_parameters(r)
    with pytest.raises(TypeError, match="return type"):
        tool_schema.check_function(r)

    def bad_default(x: int = "a"):
        pass

    with pytest.raises(TypeError, match="default"):
        tool_schema.check_function(bad_default)


def test_any_and_builtin_generics():
    def f(a: Any, b: list[int], c: dict, d: int | None = None):
        pass

    s = tool_schema.function_schema(f)
    assert s["properties"]["a"] == {}
    assert s["properties"]["b"] == {"type": "array", "items": {"type": "integer"}}
    assert s["properties"]["d"]["anyOf"] == [{"type": "integer"}, {"type": "null"}]
    assert tool_schema.bind_arguments(f, {"a": {"x": 1}, "b": [1], "c": {}}) == {"a": {"x": 1}, "b": [1], "c": {}}


def test_json_value():
    class Arr:
        def tolist(self):
            return [1.0, 2.0]

    assert tool_schema.json_value({"a": (1, Arr()), 2: float("nan")}) == {"a": [1, [1.0, 2.0]], "2": None}
    with pytest.raises(TypeError):
        tool_schema.json_value(object())
