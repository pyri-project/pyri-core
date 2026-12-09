"""Convert the values of the simple variable types to and from the text a user edits.

The simple types are string, bool, the numeric scalars (double, single, int8 to uint64), their arrays (double[]) and
their multidimensional arrays (double[*]). Robot Raconteur returns a numeric or bool scalar as a 1-element numpy array,
and takes one the same way, so parse_simple_value returns one.

    text = format_simple_value("double[]", value.data)      # "1.5, 2, 3"
    data = parse_simple_value("double[]", "1.5 2 3")        # np.array([1.5, 2., 3.])
    RR.VarValue(data, "double[]")

Used by the WebUI variable editors and the VS Code extension, so both accept the same text.
"""

import json
import re

import numpy as np

# The numeric Robot Raconteur types and their numpy dtypes
SIMPLE_NUMERIC = {
    "double": "float64",
    "single": "float32",
    "int8": "int8",
    "uint8": "uint8",
    "int16": "int16",
    "uint16": "uint16",
    "int32": "int32",
    "uint32": "uint32",
    "int64": "int64",
    "uint64": "uint64",
}

_SEPARATORS = re.compile(r"[,\s;]+")


def _split_datatype(datatype):
    """(base, shape): shape is "" for a scalar, "[]" for an array, "[*]" for a multidimensional array; None if the
    datatype isn't simple"""
    for shape in ("[*]", "[]"):
        if datatype.endswith(shape):
            base = datatype[: -len(shape)]
            return (base, shape) if base in SIMPLE_NUMERIC or base == "bool" else None
    if datatype == "string" or datatype == "bool" or datatype in SIMPLE_NUMERIC:
        return datatype, ""
    return None


def is_simple_datatype(datatype: str) -> bool:
    """True if format_simple_value and parse_simple_value handle the datatype"""
    return _split_datatype(datatype) is not None


def _check(datatype):
    s = _split_datatype(datatype)
    if s is None:
        raise ValueError(f"{datatype} isn't a simple type")
    return s


def _format_number(x) -> str:
    # str of a numpy scalar is the shortest text that reads back as the same value (also nan and inf)
    return str(x)


def _format_items(a) -> str:
    return ", ".join(_format_number(x) for x in a)


def format_simple_value(datatype: str, data):
    """The text a user edits for a value: a str, or a bool for a bool scalar. A matrix has one row per line"""
    base, shape = _check(datatype)
    if base == "string":
        return "" if data is None else str(data)
    a = np.asarray(data)
    if base == "bool":
        a = a.astype(bool)
        if shape == "":
            return bool(a.reshape(-1)[0]) if a.size else False
        return ", ".join("true" if x else "false" for x in a.reshape(-1))
    if shape == "":
        return _format_number(a.reshape(-1)[0]) if a.size else ""
    if shape == "[]" or a.ndim <= 1:
        return _format_items(a.reshape(-1))
    a2 = a.reshape(a.shape[0], -1)
    return "\n".join(_format_items(row) for row in a2)


_TRUE = {"true", "1", "yes", "on"}
_FALSE = {"false", "0", "no", "off"}


def _parse_bool(text):
    if isinstance(text, (bool, np.bool_)):
        return bool(text)
    t = str(text).strip().lower()
    if t in _TRUE:
        return True
    if t in _FALSE:
        return False
    raise ValueError(f'"{text}" isn\'t true or false')


def _parse_number(text, base):
    t = str(text).strip()
    dtype = np.dtype(SIMPLE_NUMERIC[base])
    if dtype.kind == "f":
        try:
            v = float(t)
        except ValueError:
            raise ValueError(f'"{t}" isn\'t a number') from None
        if dtype == np.float32 and np.isfinite(v) and abs(v) > float(np.finfo(np.float32).max):
            raise ValueError(f"{t} is out of range for {base}")
        return v
    try:
        v = int(t)
    except ValueError:
        try:
            f = float(t)
        except ValueError:
            raise ValueError(f'"{t}" isn\'t an integer') from None
        if not f.is_integer():
            raise ValueError(f'"{t}" isn\'t an integer') from None
        v = int(f)
    info = np.iinfo(dtype)
    if v < info.min or v > info.max:
        raise ValueError(f"{t} is out of range for {base} ({info.min} to {info.max})")
    return v


def _items(text):
    """The items of a row: a JSON list, or values separated by commas, spaces or semicolons"""
    if isinstance(text, (list, tuple, np.ndarray)):
        return list(text)
    t = str(text).strip()
    if t.startswith("["):
        try:
            v = json.loads(t)
        except ValueError:
            raise ValueError(f'"{t}" isn\'t a valid list') from None
        if not isinstance(v, list) or any(isinstance(x, list) for x in v):
            raise ValueError(f'"{t}" must be a list of values')
        return v
    return [x for x in _SEPARATORS.split(t) if x]


def _rows(text):
    """The rows of a matrix: a JSON list of lists, or one row per line"""
    if isinstance(text, (list, tuple, np.ndarray)):
        return [list(r) if isinstance(r, (list, tuple, np.ndarray)) else [r] for r in text]
    t = str(text).strip()
    if t.startswith("[["):
        try:
            v = json.loads(t)
        except ValueError:
            raise ValueError("The matrix isn't a valid list of lists") from None
        if not isinstance(v, list) or not all(isinstance(r, list) for r in v):
            raise ValueError("The matrix must be a list of rows")
        return v
    return [_items(line) for line in t.splitlines() if line.strip()]


def parse_simple_value(datatype: str, text):
    """The value of the text a user entered (or a bool for a bool scalar, or a list), ready for
    RR.VarValue(value, datatype). Raises ValueError with a message for the user if the text isn't valid"""
    base, shape = _check(datatype)
    if base == "string":
        return "" if text is None else str(text)
    parse = _parse_bool if base == "bool" else (lambda x: _parse_number(x, base))
    dtype = bool if base == "bool" else SIMPLE_NUMERIC[base]
    if shape == "":
        if not isinstance(text, (bool, np.bool_)) and str(text).strip() == "":
            raise ValueError("Enter a value")
        return np.array([parse(text)], dtype=dtype)
    if shape == "[]":
        return np.array([parse(x) for x in _items(text)], dtype=dtype)
    rows = _rows(text)
    if len(rows) == 0:
        return np.zeros((0, 0), dtype=dtype)
    widths = {len(r) for r in rows}
    if len(widths) != 1:
        raise ValueError(f"Every row of the matrix must have the same number of values (found {sorted(widths)})")
    return np.array([[parse(x) for x in r] for r in rows], dtype=dtype)


def _format_cell(base, x) -> str:
    if base == "bool":
        return "true" if bool(x) else "false"
    return _format_number(x)


def format_simple_rows(datatype: str, data):
    """The value as rows of text cells, for csv: a scalar is one cell, an array one row, and a matrix one row per
    row. Not for strings. Raises ValueError for a multidimensional array of more than 2 dimensions"""
    base, shape = _check(datatype)
    if base == "string":
        raise ValueError("a string can't be written as rows")
    a = np.asarray(data)
    if base == "bool":
        a = a.astype(bool)
    if shape == "":
        if a.size != 1:
            raise ValueError(f"expected one value, got {a.size}")
        return [[_format_cell(base, a.reshape(-1)[0])]]
    if shape == "[]":
        return [[_format_cell(base, x) for x in a.reshape(-1)]]
    if a.ndim > 2:
        raise ValueError(f"the array has {a.ndim} dimensions: only 1 or 2 can be written as rows")
    if a.ndim <= 1:
        return [[_format_cell(base, x) for x in a.reshape(-1)]]
    return [[_format_cell(base, x) for x in row] for row in a]


def parse_simple_rows(datatype: str, rows):
    """The value of rows of text cells (from csv), the reverse of format_simple_rows. An array may also be one
    column. Raises ValueError with a message for the user"""
    base, shape = _check(datatype)
    if base == "string":
        raise ValueError("a string can't be read from rows")
    rows = [[c.strip() for c in r] for r in rows]
    rows = [r for r in rows if any(c != "" for c in r)]
    if shape == "":
        cells = [c for r in rows for c in r if c != ""]
        if len(cells) != 1:
            raise ValueError(f"expected one value, found {len(cells)}")
        return parse_simple_value(datatype, cells[0])
    if shape == "[]":
        if len(rows) == 0:
            return parse_simple_value(datatype, [])
        if len(rows) == 1:
            return parse_simple_value(datatype, [c for c in rows[0] if c != ""])
        if all(len([c for c in r if c != ""]) == 1 for r in rows):
            return parse_simple_value(datatype, [next(c for c in r if c != "") for r in rows])
        raise ValueError("an array must be one row or one column")
    return parse_simple_value(datatype, rows)
