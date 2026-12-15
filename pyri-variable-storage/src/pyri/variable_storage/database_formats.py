"""The built-in database value formats (pyri.plugins.database_value_format): how a database tree stores values.

- rr-json (.json): any value, as a Robot Raconteur JSON document written one value per line. Numeric arrays longer
  than the b64_threshold option (128 by default) are written as base64, one line.
- text (.txt): a string.
- python (.py): a string tagged procedure:pyri or user_module:python.
- blockly-json (.blockly.json): a string tagged procedure:blockly (a Blockly workspace, kept exactly as stored).
- rr-binary (.rrbin): the value packed as a Robot Raconteur message element, exactly as the database stores it. Used
  only when no other format can store a value exactly.

The string formats store the string's UTF-8 bytes, unchanged.
"""

from typing import List

from pyri.plugins.database_value_format import (
    DatabaseValueFormatError,
    DatabaseValueFormatInfo,
    DatabaseValuePart,
    PyriDatabaseValueFormatPluginFactory,
)
from pyri.util.database_tree import DEFAULT_B64_THRESHOLD

RR_JSON = "rr-json"
RR_BINARY = "rr-binary"

FORMATS = [
    DatabaseValueFormatInfo(RR_JSON, "Robot Raconteur JSON", [".json"]),
    DatabaseValueFormatInfo("text", "Text", [".txt"]),
    DatabaseValueFormatInfo("python", "Python source", [".py"]),
    DatabaseValueFormatInfo("blockly-json", "Blockly workspace (JSON)", [".blockly.json"]),
    DatabaseValueFormatInfo(RR_BINARY, "Robot Raconteur message element (binary)", [".rrbin"], binary=True),
]

_STRING_FORMATS = {"text": ".txt", "python": ".py", "blockly-json": ".blockly.json"}
_PYTHON_TAGS = ("procedure:pyri", "user_module:python")
_BLOCKLY_TAGS = ("procedure:blockly",)


def _tag_keys(tags):
    # "category:name" of each tag, without its param
    return {t.split("=", 1)[0] for t in tags or ()}


def b64_threshold(ctx) -> int:
    v = ctx.options.get("b64_threshold", DEFAULT_B64_THRESHOLD)
    try:
        return int(v)
    except (TypeError, ValueError):
        return DEFAULT_B64_THRESHOLD


class BuiltinDatabaseValueFormats(PyriDatabaseValueFormatPluginFactory):
    def get_plugin_name(self) -> str:
        return "pyri-variable-storage"

    def get_formats(self) -> List[DatabaseValueFormatInfo]:
        return list(FORMATS)

    def select_format(self, datatype, tags):
        if datatype == "string":
            keys = _tag_keys(tags)
            if keys & set(_PYTHON_TAGS):
                return ("python", 20)
            if keys & set(_BLOCKLY_TAGS):
                return ("blockly-json", 20)
            return ("text", 10)
        return (RR_JSON, 0)

    def export_value(self, format, ctx, datatype, tags, value):
        if format in _STRING_FORMATS:
            if not isinstance(value, str):
                raise DatabaseValueFormatError(f"{format} stores strings, not {type(value).__name__}")
            return {"main": DatabaseValuePart(value.encode("utf-8"), _STRING_FORMATS[format])}
        if format == RR_JSON:
            import robotraconteur_json as rj

            try:
                text = rj.dumps(
                    value,
                    datatype,
                    node=ctx.node,
                    reg=ctx.registry,
                    b64_array_length_threshold=b64_threshold(ctx),
                    indent=0,
                )
            except Exception as e:
                raise DatabaseValueFormatError(str(e)) from None
            return {"main": DatabaseValuePart(text.encode("utf-8"), ".json")}
        if format == RR_BINARY:
            import RobotRaconteur as RR

            from .storage import _rr_varvalue_to_bytes

            return {
                "main": DatabaseValuePart(
                    _rr_varvalue_to_bytes(RR.VarValue(value, datatype), ctx.node), ".rrbin", binary=True
                )
            }
        raise DatabaseValueFormatError(f"unknown format {format}")

    def import_value(self, format, ctx, parts, datatype):
        data = parts["main"]
        if format in _STRING_FORMATS:
            if datatype != "string":
                raise DatabaseValueFormatError(f"{format} stores strings, not {datatype}")
            try:
                return bytes(data).decode("utf-8")
            except UnicodeDecodeError as e:
                raise DatabaseValueFormatError(f"not UTF-8 text: {e}") from None
        if format == RR_JSON:
            import robotraconteur_json as rj

            try:
                return rj.loads(bytes(data).decode("utf-8"), datatype, node=ctx.node, reg=ctx.registry)
            except UnicodeDecodeError as e:
                raise DatabaseValueFormatError(f"not UTF-8 text: {e}") from None
            except Exception as e:
                raise DatabaseValueFormatError(str(e)) from None
        if format == RR_BINARY:
            from .storage import _rr_varvalue_from_bytes

            try:
                return _rr_varvalue_from_bytes(bytes(data), ctx.node).data
            except Exception as e:
                raise DatabaseValueFormatError(f"not a packed Robot Raconteur value: {e}") from None
        raise DatabaseValueFormatError(f"unknown format {format}")


def get_database_value_format_factory():
    return BuiltinDatabaseValueFormats()
