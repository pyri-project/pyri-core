"""The pyri.plugins.variable_tags plugin type: plugins declare variable tag categories and tag definitions.

The variable storage service writes them into its database when it starts (insert or update). See
pyri.util.variable_tags for the tag format, and PLAN_0.5.md, section 2.

A category (TagCategoryInfo) says what its tags are for:

* cardinality: "one" or "many" tags of the category per variable.
* open_names: names are created as they are used (such as bundle names). Otherwise each name must be defined
  (TagDefinitionInfo) before it is used.
* bundle_attribute: a tag of the category names a bundle and says what kind of bundle it is, such as
  image_sequence:seq1. Every variable with it must also have the bundle tag, bundle:seq1.
* param_type: the param type of open names ("none", "string", "number", "numbers" or "bool").
* color: from pyri.util.variable_tags.TAG_COLOR_PALETTE, or any #rrggbb.
"""

from typing import List, NamedTuple, Optional, Tuple

from . import util as plugin_util


class TagCategoryInfo(NamedTuple):
    category: str
    doc: str
    color: str
    cardinality: str = "many"
    open_names: bool = False
    bundle_attribute: bool = False
    param_type: str = "none"


class TagDefinitionInfo(NamedTuple):
    category: str
    name: str
    doc: str
    param_type: str = "none"
    # Overrides the category's color
    color: Optional[str] = None


class PyriVariableTagsPluginFactory:
    def __init__(self):
        super().__init__()

    def get_plugin_name(self) -> str:
        return ""

    def get_tag_categories(self) -> List[TagCategoryInfo]:
        return []

    def get_tag_definitions(self) -> List[TagDefinitionInfo]:
        return []


def get_all_variable_tags_plugin_factories() -> List[PyriVariableTagsPluginFactory]:
    return plugin_util.get_plugin_factories("pyri.plugins.variable_tags")


def get_all_tag_categories() -> List[Tuple[str, TagCategoryInfo]]:
    """(plugin name, category) for every plugin's categories"""
    ret = []
    for factory in get_all_variable_tags_plugin_factories():
        for c in factory.get_tag_categories():
            ret.append((factory.get_plugin_name(), c))
    return ret


def get_all_tag_definitions() -> List[Tuple[str, TagDefinitionInfo]]:
    """(plugin name, tag definition) for every plugin's tags"""
    ret = []
    for factory in get_all_variable_tags_plugin_factories():
        for d in factory.get_tag_definitions():
            ret.append((factory.get_plugin_name(), d))
    return ret
