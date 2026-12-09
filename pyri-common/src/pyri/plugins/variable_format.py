"""The pyri.plugins.variable_format plugin type: file formats for importing and exporting variables.

The variable storage service (tech.pyri.variable_storage) uses these plugins in its export_variables and
import_variables functions, so every client (the WebUI, pyri-cli, ...) gets the same formats. A plugin works on the
whole file as bytes; the service sends and receives files in parts.

A factory declares its formats (VariableFormatInfo), says which variables it can export, and converts:

    class MyFormats(PyriVariableFormatPluginFactory):
        def get_plugin_name(self):
            return "my-plugin"

        def get_formats(self):
            return [VariableFormatInfo("png", "PNG image", [".png"], "image/png", binary=True)]

        def can_export(self, format, datatype, tags):
            return datatype == "com.robotraconteur.image.CompressedImage"

        def export_variables(self, format, ctx, items):
            return encode_png(items[0].value)

        def import_variables(self, format, ctx, data, filename, datatype, name):
            return [ImportedVariable(name or None, "com.robotraconteur.image.CompressedImage", decode_png(ctx, data))]

    def get_variable_format_factory():
        return MyFormats()

and registers it in pyproject.toml:

    [project.entry-points."pyri.plugins.variable_format"]
    my-plugin-formats = "my_plugin.formats:get_variable_format_factory"

Values are what the Robot Raconteur Python bindings use for the datatype: a numeric or bool scalar is a 1-element
numpy array, a structure is from node.NewStructure, and so on. The service wraps them in RR.VarValue(value, datatype).
"""

from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from . import util as plugin_util


class VariableFormatInfo(NamedTuple):
    # The format id, such as "rr-json" (lowercase letters, digits and "-")
    format: str
    display_name: str
    # The file extensions, with the dot, such as [".json"]. The first is used for exported files
    extensions: List[str]
    mime_type: str
    can_import: bool = True
    can_export: bool = True
    # A file can hold several variables
    multiple: bool = False
    # Importing needs the datatype from the user (the file doesn't say)
    needs_datatype: bool = False
    binary: bool = False


class ExportVariable(NamedTuple):
    """A variable to export"""

    name: str
    datatype: str
    value: Any
    doc: str = ""
    tags: Tuple[str, ...] = ()
    # "temporary", "normal", "persistent" or "const"
    persistence: str = "normal"
    # "private", "read_only" or "read_write"
    default_protection: str = "read_write"


class ImportedVariable(NamedTuple):
    """A variable read from a file. None means the file doesn't say"""

    name: Optional[str]
    datatype: str
    value: Any
    doc: Optional[str] = None
    tags: Optional[Tuple[str, ...]] = None
    persistence: Optional[str] = None
    default_protection: Optional[str] = None
    # Messages for the user, such as a value that was converted
    warnings: Tuple[str, ...] = ()


class VariableFormatError(ValueError):
    """The file isn't valid for the format, or a value can't be written in it. The message is shown to the user"""


class VariableFormatContext:
    """What the service gives the plugin for one call"""

    def __init__(
        self, node=None, registry=None, device: str = "", options: Optional[Dict[str, Any]] = None, check_datatype=None
    ):
        # The service's Robot Raconteur node, with every service type registered
        self.node = node
        # A robotraconteur_json.TypeRegistry of the node's types, or None
        self.registry = registry
        self.device = device
        # The format options of the call, as plain values, such as {"robdefs": True}. Import: "split" (bool) is for a
        # map of variables without PyRI's metadata: one variable per entry (True, the default), or one variable
        self.options = dict(options or {})
        # Import: what the plugin found out about the file, for the client (VariableImportResult.extended), with the
        # keys of pyri.util.variable_files: FILE_IS_MAP, FILE_NEEDS_DATATYPE (set it before raising
        # VariableFormatError when the file doesn't give the datatype and none was given). The service sets
        # FILE_HAS_METADATA itself
        self.file_info: Dict[str, bool] = {}
        self._check_datatype = check_datatype

    def check_datatype(self, datatype: str) -> None:
        """Raises VariableFormatError if datatype isn't valid, or names a type the service doesn't know"""
        if self._check_datatype is not None:
            self._check_datatype(datatype)


class PyriVariableFormatPluginFactory:
    def __init__(self):
        super().__init__()

    def get_plugin_name(self) -> str:
        return ""

    def get_formats(self) -> List[VariableFormatInfo]:
        return []

    def can_export(self, format: str, datatype: str, tags) -> bool:
        """True if a variable of datatype (with the tags) can be written in the format"""
        return False

    def get_import_datatypes(self, format: str) -> List[str]:
        """The datatypes to offer the user when importing (needs_datatype formats); [] if the file gives the type"""
        return []

    def export_variables(self, format: str, ctx: VariableFormatContext, items: List[ExportVariable]) -> bytes:
        """The file holding the variables. items has one variable unless the format is multiple"""
        raise VariableFormatError(f"{format} can't export")

    def import_variables(
        self, format: str, ctx: VariableFormatContext, data: bytes, filename: str, datatype: str, name: str
    ) -> List[ImportedVariable]:
        """The variables in the file. datatype and name are what the user gave ("" if not given): the datatype
        to read the file as (needs_datatype formats), and the name of a single variable"""
        raise VariableFormatError(f"{format} can't import")


def get_all_variable_format_plugin_factories() -> List[PyriVariableFormatPluginFactory]:
    return plugin_util.get_plugin_factories("pyri.plugins.variable_format")


def get_all_variable_formats(factories=None) -> Dict[str, Tuple[PyriVariableFormatPluginFactory, VariableFormatInfo]]:
    """{format id: (factory, info)} for every plugin's formats. If two plugins provide a format, the later is used,
    with a warning"""
    if factories is None:
        factories = get_all_variable_format_plugin_factories()
    return plugin_util.merge_plugin_dicts(
        "variable format",
        ((f.get_plugin_name(), {info.format: (f, info) for info in f.get_formats()}) for f in factories),
    )
