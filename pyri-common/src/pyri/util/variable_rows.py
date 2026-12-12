"""The rows of a variable list with bundles (PLAN_0.5.md, section 3), shared by the WebUI's Procedures and Globals lists,
the VS Code extension and pyri-mcp.

* A variable tagged display:quiet is not shown in the flat list: it shows under its bundles.
* Each bundle (bundle:<name>) gets a row, unless every member says display:quiet_bundle=<name> (or
  display:quiet_bundle with no param, for all its bundles).
* An expanded bundle shows its members under it, sorted by key, quiet or not.
* "Show quiet" shows every variable and every bundle.

This module has no browser dependencies, so it can be tested with CPython.
"""

from typing import Dict, Iterable, List, NamedTuple, Optional, Set

from pyri.util import variable_tags as vt


class VariableEntry(NamedTuple):
    info: object  # a VariableInfo (name, tags, doc, datatype, ...)
    # The bundle whose expanded row it is under, or None for the flat list
    member_of: Optional[str] = None
    key: Optional[str] = None


class BundleEntry(NamedTuple):
    name: str
    members: List[object]  # VariableInfo, sorted by key
    expanded: bool
    # The bundle attribute tags that name the bundle (such as image_sequence:seq1)
    attribute_tags: List[str]
    quiet: bool


def _parse(tags) -> List[vt.Tag]:
    res = []
    for t in tags:
        try:
            res.append(vt.parse_tag(t))
        except vt.TagError:
            pass
    return res


def build_entries(
    infos: Iterable[object],
    show_quiet: bool = False,
    expanded: Optional[Set[str]] = None,
    is_bundle_attribute=lambda category: False,
) -> list:
    """The entries of the list, in order: VariableEntry and BundleEntry. infos are sorted by name"""
    expanded = expanded or set()
    infos = sorted(infos, key=lambda i: i.name)
    parsed = {i.name: _parse(i.tags) for i in infos}

    members: Dict[str, list] = {}
    for i in infos:
        for t in parsed[i.name]:
            if t.category == "bundle":
                members.setdefault(t.name, []).append((t.param, i))

    def quiet_for(i, bundle):
        for t in parsed[i.name]:
            if t.category == "display" and t.name == "quiet_bundle" and (t.param is None or t.param == bundle):
                return True
        return False

    top = []
    for i in infos:
        quiet = any(t.category == "display" and t.name == "quiet" for t in parsed[i.name])
        if show_quiet or not quiet:
            top.append((i.name, "v", i))
    for b, ms in members.items():
        quiet = all(quiet_for(i, b) for _, i in ms)
        if show_quiet or not quiet:
            top.append((b, "b", (ms, quiet)))
    top.sort(key=lambda x: (x[0], x[1]))

    res = []
    for name, kind, item in top:
        if kind == "v":
            res.append(VariableEntry(item))
            continue
        ms, quiet = item
        ms = sorted(ms, key=lambda x: (vt.param_sort_key(vt.param_value("numbers", x[0])), x[1].name))
        attrs = sorted(
            {
                str(vt.Tag(t.category, t.name))
                for _, i in ms
                for t in parsed[i.name]
                if t.name == name and t.category != "bundle" and is_bundle_attribute(t.category)
            }
        )
        is_expanded = name in expanded
        res.append(BundleEntry(name, [i for _, i in ms], is_expanded, attrs, quiet))
        if is_expanded:
            for key, i in ms:
                res.append(VariableEntry(i, name, key))
    return res


def selected_variable_names(rows, infos) -> List[str]:
    """The names of the variables of selected table rows (with row_kind and variable_name), in order: a bundle row
    stands for its members"""
    names = []
    for r in rows:
        if getattr(r, "row_kind", None) == "bundle":
            members = [
                i.name
                for i in infos
                if any(t.category == "bundle" and t.name == r.variable_name for t in _parse(i.tags or []))
            ]
        else:
            members = [r.variable_name]
        for n in members:
            if n and n not in names:
                names.append(n)
    return names
