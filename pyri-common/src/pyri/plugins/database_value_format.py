"""The pyri.plugins.database_value_format plugin type: how variable values are written as files in a database tree.

A database tree is the variable database as a folder of files, for git (see pyri.util.database_tree and
doc/database_tree.md). Each variable is a meta file (<name>.meta.json) and one or more payload files that hold its
value. A plugin writes a value as named parts: "main" always, and any other parts it needs, such as an image's
image_info. Each part is a file, <name>.<ext> for "main" and <name>.<part>.<ext> for the others.

For each value, the exporter asks every plugin's select_format and uses the format with the highest priority. The
built-in "rr-json" format (priority 0) writes any value. After a plugin writes a value, the exporter reads the parts
back and compares the result with the value: if it differs, the value is written as "rr-json" instead, with a
warning. So a plugin can never lose data.

    class MyFormats(PyriDatabaseValueFormatPluginFactory):
        def get_plugin_name(self):
            return "my-plugin"

        def get_formats(self):
            return [DatabaseValueFormatInfo("my-format", "My format", [".my"], binary=True)]

        def select_format(self, datatype, tags):
            return ("my-format", 10) if datatype == "experimental.my.MyType" else None

        def export_value(self, format, ctx, datatype, tags, value):
            return {"main": DatabaseValuePart(encode(value), ".my")}

        def import_value(self, format, ctx, parts, datatype):
            return decode(ctx, parts["main"])

    def get_database_value_format_factory():
        return MyFormats()

and registers it in pyproject.toml:

    [project.entry-points."pyri.plugins.database_value_format"]
    my-plugin-database-formats = "my_plugin.database_formats:get_database_value_format_factory"

Values are what the Robot Raconteur Python bindings use for the datatype (see pyri.plugins.variable_format). The
context is a pyri.plugins.variable_format.VariableFormatContext: its options include "b64_threshold", the array
length above which Robot Raconteur JSON writes numbers as base64.
"""

import re
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from . import util as plugin_util

# The part every format writes
MAIN_PART = "main"
# Part names: lowercase letters, digits and _. "reset" and "config" are used by the tree itself
PART_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
RESERVED_PART_NAMES = ("reset", "config", "meta")
# A part's extension, with the dot, such as ".json" or ".blockly.json"
EXTENSION_RE = re.compile(r"^(\.[a-z0-9_]+)+$")


class DatabaseValueFormatInfo(NamedTuple):
    # The format id, such as "rr-json" (lowercase letters, digits and "-")
    format: str
    display_name: str
    # The extensions of the main part, with the dot, such as [".json"]
    extensions: List[str]
    # The files are binary (for .gitattributes)
    binary: bool = False


class DatabaseValuePart(NamedTuple):
    """A file of a value"""

    data: bytes
    # With the dot, such as ".png"
    extension: str
    binary: bool = False


class DatabaseValueFormatError(ValueError):
    """The value can't be written in the format, or the files aren't valid for it. The message is shown to the user"""


class PyriDatabaseValueFormatPluginFactory:
    def __init__(self):
        super().__init__()

    def get_plugin_name(self) -> str:
        return ""

    def get_formats(self) -> List[DatabaseValueFormatInfo]:
        return []

    def select_format(self, datatype: str, tags: Tuple[str, ...]) -> Optional[Tuple[str, int]]:
        """(format, priority) to write a value of datatype (with the variable's tags) in, or None. The highest
        priority wins: use more than 0 to take the place of rr-json"""
        return None

    def export_value(
        self, format: str, ctx, datatype: str, tags: Tuple[str, ...], value: Any
    ) -> Dict[str, DatabaseValuePart]:
        """The files of the value: {part name: DatabaseValuePart}, with "main". Return None if the format isn't for
        this value (the next format is used, silently), or raise DatabaseValueFormatError if the value can't be
        written (the next format is used, with a warning)"""
        raise DatabaseValueFormatError(f"{format} can't export")

    def import_value(self, format: str, ctx, parts: Dict[str, bytes], datatype: str) -> Any:
        """The value of datatype in the files ({part name: bytes}, every part that export wrote)"""
        raise DatabaseValueFormatError(f"{format} can't import")


class DatabaseValueFormat(NamedTuple):
    """A format, with the plugin and package that provide it"""

    factory: PyriDatabaseValueFormatPluginFactory
    info: DatabaseValueFormatInfo
    plugin: str
    package: str
    version: str


def get_all_database_value_formats(factories=None) -> Dict[str, DatabaseValueFormat]:
    """{format id: DatabaseValueFormat} for every plugin's formats. If two plugins provide a format, the later is
    used, with a warning. factories: [(factory, package, version)] instead of the installed plugins (for tests)"""
    if factories is None:
        factories = plugin_util.get_plugin_factories_with_dists("pyri.plugins.database_value_format")
    return plugin_util.merge_plugin_dicts(
        "database value format",
        (
            (
                f.get_plugin_name(),
                {
                    info.format: DatabaseValueFormat(f, info, f.get_plugin_name(), package, version)
                    for info in f.get_formats()
                },
            )
            for f, package, version in factories
        ),
    )


def check_parts(parts: Dict[str, DatabaseValuePart]) -> None:
    """Raises DatabaseValueFormatError if the parts a plugin returned aren't valid"""
    if not isinstance(parts, dict) or MAIN_PART not in parts:
        raise DatabaseValueFormatError('the format must return a dict of parts with "main"')
    for name, part in parts.items():
        if not isinstance(name, str) or not PART_NAME_RE.match(name) or name in RESERVED_PART_NAMES:
            raise DatabaseValueFormatError(f"invalid part name {name!r}")
        if not isinstance(part, DatabaseValuePart) or not isinstance(part.data, (bytes, bytearray)):
            raise DatabaseValueFormatError(f"part {name}: expected a DatabaseValuePart with bytes")
        if not isinstance(part.extension, str) or not EXTENSION_RE.match(part.extension):
            raise DatabaseValueFormatError(f"part {name}: invalid extension {part.extension!r}")
