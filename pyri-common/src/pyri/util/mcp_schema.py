"""JSON schemas and argument checks for MCP subtools, from a function's type hints.

Used by the sandbox and by pyri-mcp, so plugin and user module subtools give the same schemas and errors. No
dependencies.

The supported types are JSON's: str, int, float, bool, None, list and dict (list[T], dict[str, T]), Optional[T] and
other unions of these, Literal[...] of strings, numbers and bools, and Any. A parameter without a hint is Any.
Annotated[T, "description"] gives a parameter a description.
"""

import inspect
import math
import types
import typing
from typing import Any, Callable, Dict, List, Optional, Tuple

__all__ = [
    "ArgumentError",
    "check_function",
    "function_parameters",
    "function_schema",
    "bind_arguments",
    "json_value",
    "type_schema",
]

_EMPTY = inspect.Parameter.empty


class ArgumentError(ValueError):
    """Arguments that don't match a subtool's schema"""


def _hints(func: Callable) -> Dict[str, Any]:
    try:
        return typing.get_type_hints(inspect.unwrap(func), include_extras=True)
    except Exception:
        return {}


def function_parameters(func: Callable, skip_first: bool = False) -> List[Tuple[str, Any, Any]]:
    """(name, type, default) of each parameter; default is inspect.Parameter.empty for a required one. skip_first:
    leave out the first parameter (a client subtool's context). Raises TypeError for *args, **kwargs and unsupported
    types."""
    name = getattr(func, "__name__", repr(func))
    hints = _hints(func)
    params = list(inspect.signature(func).parameters.values())
    if skip_first:
        if not params:
            raise TypeError(f"{name}: the first parameter must be the context")
        params = params[1:]
    ret = []
    for p in params:
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            raise TypeError(f"{name}: *args and **kwargs are not allowed ({p.name})")
        if p.kind == p.POSITIONAL_ONLY:
            raise TypeError(f"{name}: positional-only parameters are not allowed ({p.name})")
        t = hints.get(p.name, p.annotation)
        if t is _EMPTY:
            t = Any
        try:
            _check_type(t)
        except TypeError as e:
            raise TypeError(f"{name}: parameter {p.name}: {e}") from None
        if p.default is None and not _accepts_none(t):
            # def f(x: dict = None): x is optional
            t = Optional[t]
        if p.default is not _EMPTY:
            try:
                _convert(p.default, t, p.name)
            except ArgumentError as e:
                raise TypeError(f"{name}: the default of parameter {p.name} doesn't match its type: {e}") from None
        ret.append((p.name, t, p.default))
    return ret


def _accepts_none(t) -> bool:
    try:
        _convert(None, t, "")
        return True
    except ArgumentError:
        return False


def check_function(func: Callable, skip_first: bool = False) -> None:
    """Raise TypeError if func's parameters or return type aren't JSON types"""
    function_parameters(func, skip_first)
    ret = _hints(func).get("return", _EMPTY)
    if ret is not _EMPTY:
        try:
            _check_type(ret)
        except TypeError as e:
            raise TypeError(f"{getattr(func, '__name__', func)}: the return type: {e}") from None


def _strip_annotated(t) -> Tuple[Any, Optional[str]]:
    if typing.get_origin(t) is typing.Annotated:
        base, *meta = typing.get_args(t)
        desc = next((m for m in meta if isinstance(m, str)), None)
        return base, desc
    return t, None


def _is_union(t) -> bool:
    o = typing.get_origin(t)
    return o is typing.Union or (hasattr(types, "UnionType") and o is types.UnionType)


_LITERAL_TYPES = (str, int, float, bool, type(None))


def _check_type(t) -> None:
    t, _ = _strip_annotated(t)
    if t is Any or t in (str, int, float, bool, list, dict) or t is None or t is type(None):
        return
    origin = typing.get_origin(t)
    args = typing.get_args(t)
    if origin is list:
        if args:
            _check_type(args[0])
        return
    if origin is dict:
        if args:
            if args[0] is not str:
                raise TypeError(f"dict keys must be str, not {args[0]!r}")
            _check_type(args[1])
        return
    if _is_union(t):
        for a in args:
            _check_type(a)
        return
    if origin is typing.Literal:
        for a in args:
            if not isinstance(a, _LITERAL_TYPES):
                raise TypeError(f"Literal values must be strings, numbers or bools, not {a!r}")
        return
    raise TypeError(f"{t!r} is not a JSON type (str, int, float, bool, list, dict, Optional, Literal or Any)")


def type_schema(t) -> dict:
    """The JSON schema of a supported type"""
    t, desc = _strip_annotated(t)
    s = _type_schema(t)
    if desc:
        s = dict(s, description=desc)
    return s


def _type_schema(t) -> dict:
    if t is Any:
        return {}
    if t is None or t is type(None):
        return {"type": "null"}
    if t is str:
        return {"type": "string"}
    if t is bool:
        return {"type": "boolean"}
    if t is int:
        return {"type": "integer"}
    if t is float:
        return {"type": "number"}
    if t is list:
        return {"type": "array"}
    if t is dict:
        return {"type": "object"}
    origin = typing.get_origin(t)
    args = typing.get_args(t)
    if origin is list:
        return {"type": "array", "items": type_schema(args[0])} if args else {"type": "array"}
    if origin is dict:
        return {"type": "object", "additionalProperties": type_schema(args[1])} if args else {"type": "object"}
    if _is_union(t):
        return {"anyOf": [type_schema(a) for a in args]}
    if origin is typing.Literal:
        return {"enum": list(args)}
    raise TypeError(f"{t!r} is not a JSON type")


def function_schema(func: Callable, skip_first: bool = False) -> dict:
    """The JSON schema of func's arguments, as an object"""
    props = {}
    required = []
    for name, t, default in function_parameters(func, skip_first):
        s = type_schema(t)
        if default is _EMPTY:
            required.append(name)
        else:
            try:
                s = dict(s, default=json_value(default))
            except TypeError:
                pass
        props[name] = s
    ret = {"type": "object", "properties": props, "additionalProperties": False}
    if required:
        ret["required"] = required
    return ret


def _json_type_name(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "a bool"
    if isinstance(v, int):
        return "an integer"
    if isinstance(v, float):
        return "a number"
    if isinstance(v, str):
        return "a string"
    if isinstance(v, list):
        return "a list"
    if isinstance(v, dict):
        return "an object"
    return type(v).__name__


def _convert(v, t, path):
    t, _ = _strip_annotated(t)
    if t is Any:
        return v
    if t is None or t is type(None):
        if v is None:
            return None
        raise ArgumentError(f"{path}: must be null, not {_json_type_name(v)}")
    if t is str:
        if isinstance(v, str):
            return v
        raise ArgumentError(f"{path}: must be a string, not {_json_type_name(v)}")
    if t is bool:
        if isinstance(v, bool):
            return v
        raise ArgumentError(f"{path}: must be true or false, not {_json_type_name(v)}")
    if t is int:
        if isinstance(v, int) and not isinstance(v, bool):
            return v
        if isinstance(v, float) and v.is_integer():
            return int(v)
        raise ArgumentError(f"{path}: must be an integer, not {_json_type_name(v)}")
    if t is float:
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if not math.isfinite(v):
                raise ArgumentError(f"{path}: must be a finite number")
            return float(v)
        raise ArgumentError(f"{path}: must be a number, not {_json_type_name(v)}")
    origin = typing.get_origin(t)
    args = typing.get_args(t)
    if t is list or origin is list:
        if not isinstance(v, list):
            raise ArgumentError(f"{path}: must be a list, not {_json_type_name(v)}")
        if not args:
            return list(v)
        return [_convert(x, args[0], f"{path}[{i}]") for i, x in enumerate(v)]
    if t is dict or origin is dict:
        if not isinstance(v, dict):
            raise ArgumentError(f"{path}: must be an object, not {_json_type_name(v)}")
        if not args:
            return dict(v)
        return {str(k): _convert(x, args[1], f"{path}.{k}") for k, x in v.items()}
    if _is_union(t):
        errors = []
        for a in args:
            try:
                return _convert(v, a, path)
            except ArgumentError as e:
                errors.append(str(e))
        raise ArgumentError(" or ".join(errors) if len(errors) <= 2 else f"{path}: doesn't match {type_schema(t)}")
    if origin is typing.Literal:
        for a in args:
            if v == a and type(v) is type(a) or (type(a) is float and type(v) is int and v == a):
                return a
        raise ArgumentError(f"{path}: must be one of {', '.join(repr(a) for a in args)}, not {v!r}")
    raise ArgumentError(f"{path}: unsupported type {t!r}")


def bind_arguments(func: Callable, arguments: Optional[dict], skip_first: bool = False) -> Dict[str, Any]:
    """arguments (a JSON object), checked against func's parameters and converted: keyword arguments for func.
    Raises ArgumentError, naming every problem."""
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ArgumentError(f"The arguments must be an object, not {_json_type_name(arguments)}")
    params = function_parameters(func, skip_first)
    names = {p[0] for p in params}
    problems = []
    unknown = [k for k in arguments if k not in names]
    if unknown:
        known = ", ".join(sorted(names)) or "none"
        problems.append(f"unknown arguments {', '.join(unknown)} (the arguments are: {known})")
    ret = {}
    for name, t, default in params:
        if name not in arguments:
            if default is _EMPTY:
                problems.append(f"{name}: required")
            continue
        try:
            ret[name] = _convert(arguments[name], t, name)
        except ArgumentError as e:
            problems.append(str(e))
    if problems:
        raise ArgumentError("; ".join(problems))
    return ret


def json_value(value: Any) -> Any:
    """value as data that can be written as JSON: numpy arrays and numbers become lists and numbers, tuples lists"""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_value(v) for v in value]
    tolist = getattr(value, "tolist", None)
    if callable(tolist):
        # numpy arrays and numpy scalars
        return json_value(tolist())
    raise TypeError(f"A {type(value).__name__} can't be written as JSON")
