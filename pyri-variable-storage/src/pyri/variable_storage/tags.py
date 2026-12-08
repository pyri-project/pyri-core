"""Tag categories and tag definitions: kept in the database (pyri_tag_categories, pyri_tag_definitions) and in
memory, and used to check and normalize the tags of variables. See pyri.util.variable_tags for the tag format and
pyri.plugins.variable_tags for the plugins that declare categories and tags."""

import dataclasses
from typing import Dict, List, Optional, Tuple

from pyri.util import variable_tags as vt

from . import models

USER_SOURCE = "user"


class TagNotDefinedError(Exception):
    """A tag's category, or its name in a category whose names are not open, is not defined"""


@dataclasses.dataclass
class CategoryInfo:
    category: str
    doc: str
    color: str
    cardinality: str
    open_names: bool
    bundle_attribute: bool
    param_type: str
    source: str
    created_on: str
    extended: Optional[bytes]


@dataclasses.dataclass
class DefinitionInfo:
    category: str
    name: str
    doc: str
    color: str  # "" for the category's
    param_type: str
    source: str
    created_on: str
    extended: Optional[bytes]


def _category_info(r: models.TagCategory) -> CategoryInfo:
    return CategoryInfo(
        r.category,
        r.user_doc if r.user_doc is not None else (r.doc or ""),
        r.user_color if r.user_color is not None else (r.color or ""),
        r.cardinality,
        bool(r.open_names),
        bool(r.bundle_attribute),
        r.param_type,
        r.source,
        r.created_on or "",
        r.extended,
    )


def _definition_info(r: models.TagDefinition) -> DefinitionInfo:
    return DefinitionInfo(
        r.category,
        r.name,
        r.user_doc if r.user_doc is not None else (r.doc or ""),
        r.user_color if r.user_color is not None else (r.color or ""),
        r.param_type,
        r.source,
        r.created_on or "",
        r.extended,
    )


def _check_category_fields(category, cardinality, param_type):
    if not vt.is_identifier(category):
        raise vt.TagError(f"Invalid tag category {category!r}: use a letter, then letters, digits and _")
    if cardinality not in vt.CARDINALITIES:
        raise vt.TagError(f"Invalid cardinality {cardinality!r}: use one of {', '.join(vt.CARDINALITIES)}")
    if param_type not in vt.PARAM_TYPES:
        raise vt.TagError(f"Invalid param type {param_type!r}: use one of {', '.join(vt.PARAM_TYPES)}")


class TagRegistry:
    """The tag categories and definitions in memory. Not thread safe: the storage calls it under its lock"""

    def __init__(self):
        self._categories: Dict[str, CategoryInfo] = {}
        self._definitions: Dict[Tuple[str, str], DefinitionInfo] = {}

    def load(self, session):
        self._categories = {r.category: _category_info(r) for r in session.query(models.TagCategory)}
        self._definitions = {(r.category, r.name): _definition_info(r) for r in session.query(models.TagDefinition)}

    # Reading

    def categories(self) -> List[CategoryInfo]:
        return [self._categories[k] for k in sorted(self._categories)]

    def category(self, category) -> Optional[CategoryInfo]:
        return self._categories.get(category)

    def definitions(self, category: str = "") -> List[DefinitionInfo]:
        return [self._definitions[k] for k in sorted(self._definitions) if not category or k[0] == category]

    def definition(self, category, name) -> Optional[DefinitionInfo]:
        return self._definitions.get((category, name))

    def param_type(self, category, name) -> str:
        """The param type of a tag that check_tag accepted"""
        d = self._definitions.get((category, name))
        if d is not None:
            return d.param_type
        c = self._categories.get(category)
        return c.param_type if c is not None else "none"

    def check_tag(self, tag: str) -> vt.Tag:
        """Parse a tag, check it is defined, and normalize its param. Raises vt.TagError or TagNotDefinedError"""
        t = vt.parse_tag(tag)
        c = self._categories.get(t.category)
        if c is None:
            raise TagNotDefinedError(
                f"Tag {tag!r}: the tag category {t.category!r} is not defined. Define it first (add_tag_category)"
            )
        d = self._definitions.get((t.category, t.name))
        if d is None and not c.open_names:
            raise TagNotDefinedError(
                f"Tag {tag!r}: {t.name!r} is not a defined tag of category {t.category!r}. Define it first "
                "(add_tag_definition)"
            )
        param_type = d.param_type if d is not None else c.param_type
        param = vt.normalize_param(param_type, t.param, f"Tag {tag!r}")
        return vt.Tag(t.category, t.name, param)

    def next_color(self) -> str:
        """The first palette color no category uses (or the least used one)"""
        used = [c.color for c in self._categories.values()]
        return min(vt.TAG_COLOR_PALETTE, key=lambda color: (used.count(color), vt.TAG_COLOR_PALETTE.index(color)))

    # Plugins

    def sync_plugins(self, session, plugin_categories, plugin_definitions, now_iso):
        """Write the plugins' categories and definitions into the database: insert or update. A user's edits of doc
        and color are kept. Nothing is deleted. Call load() after the commit"""
        for plugin_name, c in plugin_categories:
            source = plugin_name or "plugin"
            _check_category_fields(c.category, c.cardinality, c.param_type)
            color = vt.check_color(c.color)
            r = session.get(models.TagCategory, c.category)
            if r is None:
                r = models.TagCategory(category=c.category, created_on=now_iso)
                session.add(r)
            elif r.source == USER_SOURCE:
                # A plugin now defines a user's category: the user's doc and color become their edits
                if r.user_doc is None:
                    r.user_doc = r.doc
                if r.user_color is None:
                    r.user_color = r.color
            r.doc = c.doc
            r.color = color
            r.cardinality = c.cardinality
            r.open_names = bool(c.open_names)
            r.bundle_attribute = bool(c.bundle_attribute)
            r.param_type = c.param_type
            r.source = source
        session.flush()
        for plugin_name, d in plugin_definitions:
            source = plugin_name or "plugin"
            if not vt.is_identifier(d.name):
                raise vt.TagError(f"Invalid tag name {d.name!r} in plugin {source!r}")
            if d.param_type not in vt.PARAM_TYPES:
                raise vt.TagError(f"Invalid param type {d.param_type!r} for tag {d.category}:{d.name}")
            if session.get(models.TagCategory, d.category) is None:
                raise vt.TagError(f"Plugin {source!r} defines tag {d.category}:{d.name} of an unknown category")
            r = session.get(models.TagDefinition, (d.category, d.name))
            if r is None:
                r = models.TagDefinition(category=d.category, name=d.name, created_on=now_iso)
                session.add(r)
            elif r.source == USER_SOURCE:
                if r.user_doc is None:
                    r.user_doc = r.doc
                if r.user_color is None:
                    r.user_color = r.color
            r.doc = d.doc
            r.color = vt.check_color(d.color) if d.color else None
            r.param_type = d.param_type
            r.source = source
        session.flush()

    # Users

    def add_category(
        self, session, category, doc, color, cardinality, open_names, bundle_attribute, param_type, now_iso, extended
    ):
        _check_category_fields(category, cardinality, param_type)
        if category in self._categories:
            raise vt.TagError(f"The tag category {category!r} already exists")
        color = vt.check_color(color) if color else self.next_color()
        session.add(
            models.TagCategory(
                category=category,
                doc=doc or "",
                color=color,
                cardinality=cardinality,
                open_names=bool(open_names),
                bundle_attribute=bool(bundle_attribute),
                param_type=param_type,
                source=USER_SOURCE,
                created_on=now_iso,
                extended=extended,
            )
        )

    def add_definition(self, session, category, name, doc, color, param_type, now_iso, extended):
        c = self._categories.get(category)
        if c is None:
            raise TagNotDefinedError(f"The tag category {category!r} is not defined")
        if not vt.is_identifier(name):
            raise vt.TagError(f"Invalid tag name {name!r}: use a letter, then letters, digits and _")
        if param_type not in vt.PARAM_TYPES:
            raise vt.TagError(f"Invalid param type {param_type!r}: use one of {', '.join(vt.PARAM_TYPES)}")
        if (category, name) in self._definitions:
            raise vt.TagError(f"The tag {category}:{name} is already defined")
        session.add(
            models.TagDefinition(
                category=category,
                name=name,
                doc=doc or "",
                color=vt.check_color(color) if color else None,
                param_type=param_type,
                source=USER_SOURCE,
                created_on=now_iso,
                extended=extended,
            )
        )

    def update_category(self, session, category, doc, color):
        r = session.get(models.TagCategory, category)
        if r is None:
            raise TagNotDefinedError(f"The tag category {category!r} is not defined")
        color = vt.check_color(color) if color else None
        if r.source == USER_SOURCE:
            if doc:
                r.doc = doc
            if color:
                r.color = color
        else:
            if doc:
                r.user_doc = doc
            if color:
                r.user_color = color

    def update_definition(self, session, category, name, doc, color):
        r = session.get(models.TagDefinition, (category, name))
        if r is None:
            raise TagNotDefinedError(f"The tag {category}:{name} is not defined")
        color = vt.check_color(color) if color else None
        if r.source == USER_SOURCE:
            if doc:
                r.doc = doc
            if color:
                r.color = color
        else:
            if doc:
                r.user_doc = doc
            if color:
                r.user_color = color

    def delete_category(self, session, category, in_use: bool):
        r = session.get(models.TagCategory, category)
        if r is None:
            raise TagNotDefinedError(f"The tag category {category!r} is not defined")
        if r.source != USER_SOURCE:
            raise vt.TagError(f"The tag category {category!r} comes from plugin {r.source!r}: it can't be deleted")
        if in_use:
            raise vt.TagError(f"The tag category {category!r} is in use: remove its tags from the variables first")
        if any(k[0] == category for k in self._definitions):
            raise vt.TagError(f"The tag category {category!r} has tag definitions: delete them first")
        session.delete(r)

    def delete_definition(self, session, category, name, in_use: bool):
        r = session.get(models.TagDefinition, (category, name))
        if r is None:
            raise TagNotDefinedError(f"The tag {category}:{name} is not defined")
        if r.source != USER_SOURCE:
            raise vt.TagError(f"The tag {category}:{name} comes from plugin {r.source!r}: it can't be deleted")
        if in_use:
            raise vt.TagError(f"The tag {category}:{name} is in use: remove it from the variables first")
        session.delete(r)
