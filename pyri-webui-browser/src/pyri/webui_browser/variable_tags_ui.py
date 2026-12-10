"""Variable tags in the WebUI: tag chips in their category's color, the tag editor, and the dialog that creates a new
tag type when a tag is not defined yet (PLAN_0.5.md, section 2)."""

import html
import traceback

from pyri.util import variable_tags as vt
from RobotRaconteur.Client import RRN

from . import dialogs

_TAG_NOT_DEFINED = "tech.pyri.variable_storage.VariableTagNotDefined"


class TagStyles:
    """The tag categories and definitions of the variable storage, for coloring tags"""

    def __init__(self, categories=None, definitions=None):
        # category -> dict(color, doc, open_names, bundle_attribute, cardinality, param_type)
        self.categories = categories or {}
        # (category, name) -> dict(color, doc, param_type)
        self.definitions = definitions or {}

    def color(self, category, name=None):
        d = self.definitions.get((category, name))
        if d is not None and d["color"]:
            return d["color"]
        c = self.categories.get(category)
        return c["color"] if c is not None and c["color"] else "#79706e"

    def is_bundle_attribute(self, category):
        c = self.categories.get(category)
        return c is not None and c["bundle_attribute"]

    def chip_html(self, tag: str) -> str:
        try:
            t = vt.parse_tag(tag)
            color = self.color(t.category, t.name)
            title = (self.definitions.get((t.category, t.name)) or self.categories.get(t.category) or {}).get("doc", "")
        except vt.TagError:
            color = "#79706e"
            title = ""
        text = vt.text_color_for(color)
        return (
            f'<span class="badge pyri-tag" style="background-color:{color};color:{text};margin:0 0.15rem 0.15rem 0;'
            f'font-weight:500" title="{html.escape(title)}">{html.escape(tag)}</span>'
        )

    def tags_html(self, tags) -> str:
        return "".join(self.chip_html(t) for t in tags)


async def load_tag_styles(core, db=None) -> TagStyles:
    """Read the tag categories and definitions (kept on core, and read again on each call)"""
    if db is None:
        db = core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
    categories = {}
    definitions = {}
    try:
        for c in await db.async_getf_tag_categories(None):
            categories[c.category] = {
                "color": c.color,
                "doc": c.doc,
                "open_names": bool(c.open_names),
                "bundle_attribute": bool(c.bundle_attribute),
                "cardinality": c.cardinality,
                "param_type": c.param_type,
            }
        for d in await db.async_getf_tag_definitions("", None):
            definitions[(d.category, d.name)] = {"color": d.color, "doc": d.doc, "param_type": d.param_type}
    except Exception:
        traceback.print_exc()
    styles = TagStyles(categories, definitions)
    core.tag_styles = styles
    return styles


def is_tag_not_defined(e) -> bool:
    return getattr(e, "errorname", "") == _TAG_NOT_DEFINED or _TAG_NOT_DEFINED in str(e)


def _new_struct(name, db):
    s = RRN.NewStructure(f"tech.pyri.variable_storage.{name}", db)
    s.extended = {}
    s.source = ""
    return s


async def define_tag_type(core, db, tag: str) -> bool:
    """Ask the user whether to create the tag type for an undefined tag: its category (if new), color and
    description. Returns True if it was created"""
    try:
        t = vt.parse_tag(tag)
    except vt.TagError as e:
        dialogs.alert(str(e))
        return False
    styles = await load_tag_styles(core, db)
    new_category = t.category not in styles.categories
    used = [c["color"] for c in styles.categories.values()]
    free = [c for c in vt.TAG_COLOR_PALETTE if c not in used]
    if new_category:
        fields = [
            {"name": "doc", "label": f'What is the tag category "{t.category}" for?', "value": ""},
            {"name": "color", "label": "Color", "type": "color", "value": free[0] if free else vt.TAG_COLOR_PALETTE[0]},
            {
                "name": "open_names",
                "label": f"Any name is allowed in {t.category} (names are created as they are used)",
                "type": "checkbox",
                "value": False,
            },
            {
                "name": "cardinality",
                "label": "Tags of this category per variable",
                "type": "select",
                "options": [("many", "Many"), ("one", "One")],
                "value": "many",
            },
            {"name": "tag_doc", "label": f'What does "{t.category}:{t.name}" mean?', "value": ""},
        ]
        message = f'The tag "{tag}" is not defined: its category "{t.category}" is new. Create the tag type?'
    else:
        fields = [
            {"name": "tag_doc", "label": f'What does "{t.category}:{t.name}" mean?', "value": ""},
            {
                "name": "color",
                "label": "Color (leave it to use the category's)",
                "type": "color",
                "value": styles.color(t.category),
            },
        ]
        message = f'The tag "{t.category}:{t.name}" is not defined in category "{t.category}". Create it?'
    values = await dialogs.form(message, fields)
    if values is None:
        return False
    param_type = "string" if t.param is not None else "none"
    try:
        if new_category:
            c = _new_struct("TagCategory", db)
            c.category = t.category
            c.doc = values["doc"]
            c.color = values["color"]
            c.cardinality = values["cardinality"]
            c.open_names = values["open_names"]
            c.bundle_attribute = False
            c.param_type = param_type if values["open_names"] else "none"
            await db.async_add_tag_category(c, None)
            if values["open_names"]:
                await load_tag_styles(core, db)
                return True
        d = _new_struct("TagDefinition", db)
        d.category = t.category
        d.name = t.name
        d.doc = values["tag_doc"]
        color = values["color"]
        d.color = "" if new_category or color == styles.color(t.category) else color
        d.param_type = param_type
        await db.async_add_tag_definition(d, None)
    except Exception as e:
        dialogs.alert(f"Could not create the tag type: {e}")
        return False
    await load_tag_styles(core, db)
    return True


async def update_tags(core, db, device: str, name: str, remove, add) -> bool:
    """update_variable_tags, offering to define tags that are not defined. Returns True if the tags changed"""
    for _ in range(len(add) + 1):
        try:
            await db.async_update_variable_tags(device, name, list(remove), list(add), None)
            return True
        except Exception as e:
            if not is_tag_not_defined(e):
                dialogs.alert(f"Could not change the tags: {e}")
                return False
            undefined = next((t for t in add if f"'{t}'" in str(e) or f'"{t}"' in str(e)), None)
            if undefined is None:
                dialogs.alert(str(e))
                return False
            if not await define_tag_type(core, db, undefined):
                return False
    return False


async def edit_variable_tags(core, device: str, name: str) -> bool:
    """Let the user edit a variable's tags, as space-separated text"""
    db = core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
    current = list(await db.async_getf_variable_tags(device, name, None))
    text = await dialogs.prompt(
        f'Tags of "{name}", separated by spaces (category:name or category:name=param)', " ".join(current)
    )
    if text is None:
        return False
    wanted = [t for t in text.split() if t]
    for t in wanted:
        try:
            vt.parse_tag(t)
        except vt.TagError as e:
            dialogs.alert(str(e))
            return False
    remove = [t for t in current if t not in wanted]
    add = [t for t in wanted if t not in current]
    if not remove and not add:
        return False
    return await update_tags(core, db, device, name, remove, add)


# Bundle rows in the variable lists (see variable_rows)

BUNDLE_ACTIONS_HTML = (
    '<a class="pyri_bundle_toggle" title="Show or hide the members"><i class="fas fa-2x fa-layer-group"></i></a>'
    "&nbsp;"
    '<a class="pyri_bundle_delete" title="Delete Bundle"><i class="fas fa-2x fa-trash"></i></a>'
)


def bundle_cell(value, row, *args):
    """The formatter of the lists' Bundle column: a bundle row's ▸/▾ is a link that shows or hides the members, as
    the layer-group action does (the lists' click .pyri-bundle-twistie event). Only bundle rows change: their text
    is ours (see bundle_row), not a name"""
    if getattr(row, "row_kind", None) != "bundle" or not value or value[0] not in "▸▾":
        return value
    return (
        '<a class="pyri-bundle-twistie" title="Show or hide the members" role="button">'
        f"{value[0]}</a>{html.escape(value[1:])}"
    )


def bundle_row(entry, styles: TagStyles, name_field: str) -> dict:
    """The table row of a variable_rows.BundleEntry"""
    color = ""
    for t in entry.attribute_tags:
        color = styles.color(vt.parse_tag(t).category)
        break
    if not color:
        color = styles.color("bundle")
    n = len(entry.members)
    # A stripe in the bundle's color on the left of the first cell (pyri-bundle-row in the WebUI's style.css). Not a
    # bootstrap-table rowStyle: that puts its css on every cell of the row, which drew the stripe at each column. The
    # row's _class and _style go on the <tr>
    return {
        "row_kind": "bundle",
        name_field: entry.name,
        "bundle": f"{'▾' if entry.expanded else '▸'} {n} member{'s' if n != 1 else ''}"
        + (" (quiet)" if entry.quiet else ""),
        "tags": styles.tags_html(entry.attribute_tags),
        "_class": "pyri-bundle-row",
        # The tag colors are checked #rrggbb values (variable_tags.check_color)
        "_style": f"--pyri-bundle-color: {color}",
    }


async def delete_bundle_dialog(core, device: str, bundle: str) -> bool:
    values = await dialogs.form(
        f'Delete the bundle "{bundle}"? Its members lose the bundle:{bundle} tag.',
        [
            {
                "name": "delete_variables",
                "label": "Also delete the members that are in no other bundle",
                "type": "checkbox",
                "value": False,
            }
        ],
    )
    if values is None:
        return False
    db = core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
    try:
        await db.async_delete_bundle(device, bundle, bool(values["delete_variables"]), None)
    except Exception as e:
        dialogs.alert(f"Could not delete the bundle: {e}")
        return False
    return True
