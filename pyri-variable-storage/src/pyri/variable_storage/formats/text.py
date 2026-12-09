"""Text (txt) and csv files of one variable of a simple type (pyri.util.simple_values): string, bool, the numeric
scalars, their arrays and their multidimensional arrays (up to 2 dimensions). The file doesn't say the datatype, so
the user gives it when importing.

txt is the text the variable editors use: a string as it is, numbers separated by commas, a matrix one row per line.
csv is one row (or for an array, one row or one column), or a matrix one row per line, without a header.
"""

import csv
import io

import numpy as np

from pyri.plugins.variable_format import ImportedVariable, VariableFormatError, VariableFormatInfo
from pyri.util import simple_values

FORMATS = [
    VariableFormatInfo("txt", "Text", [".txt"], "text/plain", needs_datatype=True),
    VariableFormatInfo("csv", "CSV", [".csv"], "text/csv", needs_datatype=True),
]

_BASES = ["double", "single", "int8", "uint8", "int16", "uint16", "int32", "uint32", "int64", "uint64", "bool"]


def can_export(format, datatype):
    s = simple_values._split_datatype(datatype)
    if s is None:
        return False
    return format == "txt" or s[0] != "string"


def import_datatypes(format):
    out = [] if format == "csv" else ["string"]
    for shape in ("", "[]", "[*]"):
        out += [b + shape for b in _BASES]
    return out


def _check_dims(datatype, value):
    a = np.asarray(value)
    if datatype.endswith("[*]") and a.ndim > 2:
        raise VariableFormatError(f"the array has {a.ndim} dimensions: text and csv hold at most 2 (use JSON)")


def export_variables(format, ctx, items):
    item = items[0]
    if not can_export(format, item.datatype):
        raise VariableFormatError(f"{item.datatype} can't be written as {format}")
    if format == "txt":
        if item.datatype == "string":
            return str(item.value if item.value is not None else "").encode("utf-8")
        _check_dims(item.datatype, item.value)
        t = simple_values.format_simple_value(item.datatype, item.value)
        if isinstance(t, bool):
            t = "true" if t else "false"
        return (t + "\n").encode("utf-8")
    _check_dims(item.datatype, item.value)
    try:
        rows = simple_values.format_simple_rows(item.datatype, item.value)
    except ValueError as e:
        raise VariableFormatError(str(e)) from None
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerows(rows)
    return out.getvalue().encode("utf-8")


def import_variables(format, ctx, data, filename, datatype, name):
    if not datatype:
        raise VariableFormatError(f"importing {format} needs the datatype")
    if not simple_values.is_simple_datatype(datatype) or (format == "csv" and datatype == "string"):
        raise VariableFormatError(f"{datatype} can't be read from {format}")
    try:
        text = bytes(data).decode("utf-8-sig")
    except UnicodeDecodeError:
        raise VariableFormatError("the file isn't UTF-8 text") from None
    try:
        if format == "txt":
            value = simple_values.parse_simple_value(datatype, text)
        else:
            rows = list(csv.reader(io.StringIO(text, newline="")))
            value = simple_values.parse_simple_rows(datatype, rows)
    except ValueError as e:
        raise VariableFormatError(str(e)) from None
    return [ImportedVariable(name or None, datatype, value)]
