"""Robot Raconteur JSON files of variables (see the robotraconteur_json package and the draft Robot Raconteur JSON
encoding).

A file of one variable is a value document whose root envelope also has "$pyri-variable":

    {"$schema": "https://robotraconteur.com/schemas/json/1.0/robotraconteur.schema.json",
     "$type": "double[]",
     "$pyri-variable": {"name": "x", "datatype": "double[]", "tags": [], "doc": "", "persistence": "normal",
                        "default_protection": "read_write"},
     "$value": [1.5, 2.0]}

A file of several variables is a varvalue{string} document, with "$pyri-export" at the root and the variables'
envelopes in its map (named by their keys):

    {"$schema": "...", "$type": "varvalue{string}",
     "$pyri-export": {"format": 1, "device": "globals", "exported_on": "...", "exported_by": "..."},
     "$value": {"x": {"$type": "double[]", "$pyri-variable": {...}, "$value": [1.5, 2.0]}, ...}}

Each envelope's "$type" is the variable's datatype (so a double is "double", not "double[]" as a varvalue would
report it). rr-json-b64 writes numeric and namedarray arrays as "$b64value", which keeps every bit; scalars are
written as plain numbers, as the other Robot Raconteur codecs write them. Other readers ignore the "$pyri-"
metadata, as the encoding allows. Service definitions embedded in a file ("$robotraconteur-robdef") are never
registered: the types must be known to the service.

Import also reads files from elsewhere: any value document (a varvalue is the same envelope), a varvalue{string}
map without "$pyri-export" (one variable per entry, or with the "split" option False, one varvalue{string} variable),
and plain JSON without "$type" when the user gives the datatype.
"""

import datetime
import importlib.metadata
import json
from decimal import Decimal

from pyri.plugins.variable_format import ImportedVariable, VariableFormatError, VariableFormatInfo
from pyri.util.variable_files import FILE_IS_MAP, FILE_NEEDS_DATATYPE

EXPORT_KEY = "$pyri-export"
VARIABLE_KEY = "$pyri-variable"
EXPORT_FORMAT_VERSION = 1
ROBDEF_KEY = "$robotraconteur-robdef"

FORMATS = [
    VariableFormatInfo("rr-json", "Robot Raconteur JSON", [".json"], "application/json", multiple=True),
    VariableFormatInfo(
        "rr-json-b64", "Robot Raconteur JSON (base64 numbers)", [".json"], "application/json", multiple=True
    ),
]


def can_export(format, datatype):
    from robotraconteur_json import parse_type

    try:
        t = parse_type(datatype)
    except (ValueError, TypeError):
        return False
    # A varvalue can't be the root of a document
    return not (t.base == "varvalue" and not t.array and not t.container)


def import_datatypes(format):
    return []


def _exported_by():
    try:
        return f"pyri-variable-storage {importlib.metadata.version('pyri-variable-storage')}"
    except importlib.metadata.PackageNotFoundError:
        return "pyri-variable-storage"


def _metadata(item, with_name):
    m = {"name": item.name} if with_name else {}
    m.update(
        datatype=item.datatype,
        tags=list(item.tags),
        doc=item.doc,
        persistence=item.persistence,
        default_protection=item.default_protection,
    )
    return m


def _encode(ctx, item, b64):
    import robotraconteur_json as rj

    try:
        doc = rj.encode(item.value, item.datatype, node=ctx.node, reg=ctx.registry, b64=b64)
    except Exception as e:
        raise VariableFormatError(f"variable {item.name}: {e}") from None
    doc.pop("$schema", None)
    return doc


def _with_metadata(env, meta):
    # $type first, then $pyri-variable, then the value
    out = {"$type": env["$type"], VARIABLE_KEY: meta}
    out.update((k, v) for k, v in env.items() if k != "$type")
    return out


def export_variables(format, ctx, items):
    import robotraconteur_json as rj
    from robotraconteur_json import parse_type

    b64 = format == "rr-json-b64"
    robdefs = bool(ctx.options.get("robdefs", False))
    head = {"$schema": rj.BASE}
    if robdefs and ctx.registry is not None:
        names = {parse_type(it.datatype).base for it in items}
        need = ctx.registry.required_robdefs(names)
        if need:
            head[ROBDEF_KEY] = [ctx.registry.robdefs[n] for n in need]
    if len(items) == 1 and not ctx.options.get("multiple", False):
        doc = {**head, **_with_metadata(_encode(ctx, items[0], b64), _metadata(items[0], True))}
    else:
        doc = {
            **head,
            "$type": "varvalue{string}",
            EXPORT_KEY: {
                "format": EXPORT_FORMAT_VERSION,
                "device": ctx.device,
                "exported_on": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                "exported_by": _exported_by(),
            },
            "$value": {it.name: _with_metadata(_encode(ctx, it, b64), _metadata(it, False)) for it in items},
        }
    return (dumps_readable(doc) + "\n").encode("utf-8")


def dumps_readable(v, indent: str = "  ", level: int = 0) -> str:
    """JSON with objects indented, and lists of plain values (numbers, strings, ...) on one line"""
    pad, inner = indent * level, indent * (level + 1)
    if isinstance(v, dict):
        if not v:
            return "{}"
        items = [
            f"{inner}{json.dumps(k, ensure_ascii=False)}: {dumps_readable(x, indent, level + 1)}" for k, x in v.items()
        ]
        return "{\n" + ",\n".join(items) + "\n" + pad + "}"
    if isinstance(v, list):
        if all(not isinstance(x, (dict, list)) for x in v):
            return json.dumps(v, allow_nan=False, ensure_ascii=False, separators=(", ", ": "))
        return "[\n" + ",\n".join(f"{inner}{dumps_readable(x, indent, level + 1)}" for x in v) + "\n" + pad + "]"
    return json.dumps(v, allow_nan=False, ensure_ascii=False)


def _str_list(v, what):
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise VariableFormatError(f"{what} must be a list of strings")
    return tuple(v)


def _decode_variable(ctx, env, name, path):
    import robotraconteur_json as rj

    if not isinstance(env, dict) or not isinstance(env.get("$type"), str):
        raise VariableFormatError(f"{path}: expected an envelope with $type")
    meta = env.get(VARIABLE_KEY, {})
    if not isinstance(meta, dict):
        raise VariableFormatError(f"{path}: {VARIABLE_KEY} must be an object")
    datatype = env["$type"]
    try:
        if "datatype" in meta and rj.parse_type(meta["datatype"]) != rj.parse_type(datatype):
            raise VariableFormatError(f"{path}: {VARIABLE_KEY} datatype {meta['datatype']!r} isn't $type {datatype!r}")
    except (ValueError, TypeError):
        raise VariableFormatError(f"{path}: invalid datatype {meta.get('datatype')!r}") from None
    ctx.check_datatype(datatype)
    # Embedded service definitions are never registered, and metadata isn't part of the value
    value_env = {k: v for k, v in env.items() if k not in (ROBDEF_KEY, VARIABLE_KEY, EXPORT_KEY)}
    try:
        value = rj.decode(value_env, datatype, node=ctx.node, reg=ctx.registry)
    except Exception as e:
        raise VariableFormatError(f"{path}: {e}") from None
    if name is None:
        name = meta.get("name")
        if name is not None and not isinstance(name, str):
            raise VariableFormatError(f"{path}: the name must be a string")
    doc = meta.get("doc")
    if doc is not None and not isinstance(doc, str):
        raise VariableFormatError(f"{path}: doc must be a string")
    tags = _str_list(meta["tags"], f"{path}: tags") if "tags" in meta else None
    for key in ("persistence", "default_protection"):
        if key in meta and not isinstance(meta[key], str):
            raise VariableFormatError(f'{path}: {key} must be a name, such as "normal"')
    return ImportedVariable(
        name=name or None,
        datatype=str(rj.parse_type(datatype)),
        value=value,
        doc=doc,
        tags=tags,
        persistence=meta.get("persistence"),
        default_protection=meta.get("default_protection"),
    )


def import_variables(format, ctx, data, filename, datatype, name):
    import robotraconteur_json as rj

    try:
        doc = loads_document(bytes(data).decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as e:
        raise VariableFormatError(f"not a JSON file: {e}") from None
    if not isinstance(doc, dict) or "$type" not in doc:
        # Plain JSON, such as 2.5 or [1, 2, 3]: the value, without the envelope that says its type
        if not datatype:
            ctx.file_info[FILE_NEEDS_DATATYPE] = True
            raise VariableFormatError("the file doesn't say its datatype (it has no $type): give the datatype")
        return [_decode_variable(ctx, {"$type": datatype, "$value": _plain_value(doc, datatype)}, None, "the file")]
    if not isinstance(doc["$type"], str):
        raise VariableFormatError("not a Robot Raconteur JSON document: $type must be a string")
    try:
        rj.schema_version(doc)
    except Exception as e:
        raise VariableFormatError(str(e)) from None
    if doc["$type"].startswith("$"):
        raise VariableFormatError(f"a {doc['$type']} document holds no variables")
    if doc["$type"] == "varvalue{string}" and VARIABLE_KEY not in doc:
        if EXPORT_KEY in doc:
            exp = doc[EXPORT_KEY]
            if isinstance(exp, dict) and isinstance(exp.get("format"), int) and exp["format"] > EXPORT_FORMAT_VERSION:
                raise VariableFormatError(
                    f"the file is a newer PyRI export (format {exp['format']}): update PyRI to import it"
                )
        else:
            # A map of values from elsewhere: one variable per entry, unless the user wants it as one variable
            ctx.file_info[FILE_IS_MAP] = True
            if not ctx.options.get("split", True):
                return [_decode_variable(ctx, doc, None, "the variable")]
        values = doc.get("$value")
        if not isinstance(values, dict):
            raise VariableFormatError("$value must be an object of variables")
        return [_decode_variable(ctx, env, k, k) for k, env in values.items()]
    return [_decode_variable(ctx, doc, None, "the variable")]


def _no_duplicates(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError(f"the property {k!r} is given twice")
        d[k] = v
    return d


def _parse_int(s):
    # -0 is kept as Decimal, so that the codec reads it as negative zero for a floating point number and rejects it
    # as an integer; very long integers too, which int() refuses
    if s == "-0" or len(s) > 40:
        return Decimal(s)
    return int(s)


def _no_constants(name):
    raise ValueError(f"{name} is not JSON: write NaN and the infinities as strings")


def loads_document(text: str):
    """Parse a JSON document as robotraconteur_json.loads does, keeping the document (for the $pyri- metadata):
    duplicate property names are rejected, NaN and Infinity tokens are not JSON, and numbers written with a fraction
    or an exponent are kept exact as Decimal, so that single values are rounded once and are not taken for integers.
    Raises ValueError"""
    try:
        return json.loads(
            text,
            object_pairs_hook=_no_duplicates,
            parse_float=Decimal,
            parse_int=_parse_int,
            parse_constant=_no_constants,
        )
    except RecursionError:
        raise ValueError("the JSON is nested too deeply") from None


def _plain_value(v, datatype):
    """The "$value" for a plain JSON value read as datatype: nested lists for a multidimensional array become the
    encoding's {"dims", "array"} (column-major)"""
    from robotraconteur_json import parse_type

    try:
        t = parse_type(datatype)
    except (ValueError, TypeError):
        raise VariableFormatError(f"{datatype!r} isn't a valid datatype") from None
    if t.array == "multidim" and isinstance(v, list):
        import numpy as np

        try:
            a = np.array(v, dtype=object)
        except ValueError:
            a = None
        if a is None or any(isinstance(x, list) for x in a.reshape(-1)):
            raise VariableFormatError(f"the file's lists aren't a rectangular array, as {datatype} needs")
        return {"dims": list(a.shape), "array": a.reshape(-1, order="F").tolist()}
    return v
