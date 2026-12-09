"""The built-in variable file formats (pyri.plugins.variable_format): Robot Raconteur JSON, with numbers as JSON
arrays (rr-json) or as base64 (rr-json-b64), and text (txt) and csv for the simple types."""

from typing import List

from pyri.plugins.variable_format import PyriVariableFormatPluginFactory, VariableFormatInfo

from . import rr_json, text

_MODULES = {"rr-json": rr_json, "rr-json-b64": rr_json, "txt": text, "csv": text}


class BuiltinVariableFormats(PyriVariableFormatPluginFactory):
    def get_plugin_name(self) -> str:
        return "pyri-variable-storage"

    def get_formats(self) -> List[VariableFormatInfo]:
        return rr_json.FORMATS + text.FORMATS

    def can_export(self, format, datatype, tags):
        return _MODULES[format].can_export(format, datatype)

    def get_import_datatypes(self, format):
        return _MODULES[format].import_datatypes(format)

    def export_variables(self, format, ctx, items):
        return _MODULES[format].export_variables(format, ctx, items)

    def import_variables(self, format, ctx, data, filename, datatype, name):
        return _MODULES[format].import_variables(format, ctx, data, filename, datatype, name)


def get_variable_format_factory():
    return BuiltinVariableFormats()
