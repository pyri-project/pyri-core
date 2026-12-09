"""Name pickers: let the user pick a global variable, procedure, device, tag, bundle or configuration from a list
instead of typing its name.

    name = await name_sources.pick(core, "global", value=current, tags=["kind:joint_pose"])  # or None if canceled

pick reads the names from the variable storage or the device manager and shows dialogs.select_name. The component
buttons, the Blockly picker field (field_pyri_name) and the sandbox editor all go through it.
"""

import json

from . import dialogs, name_items
from .util import get_devices_with_type

KINDS = ("global", "procedure", "device", "tag", "bundle", "config")

_TITLES = {
    "global": "Global variable",
    "procedure": "Procedure",
    "device": "Device",
    "tag": "Tag",
    "bundle": "Bundle",
    "config": "Configuration",
}


def _db(core):
    return core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()


def _globals_filter(tags=None):
    f = {"device": "globals"}
    if tags:
        f["tags"] = {"$in": list(tags)}
    return json.dumps(f)


async def global_infos(core, tags=None):
    """The VariableInfo of each global, or of each with any of tags"""
    return list(await _db(core).async_query_variables_info(_globals_filter(tags), None))


async def global_items(core, tags=None):
    return name_items.global_items(await global_infos(core, tags))


async def procedure_items(core):
    infos = await _db(core).async_query_variables_info(
        '{"device": "procedure", "tags": {"$in": ["procedure:pyri", "procedure:blockly"]}}', None
    )
    from .components.procedure_util import get_module_procedures

    items = name_items.procedure_items(infos)
    for p in await get_module_procedures(core.device_manager):
        items.append({"name": p["name"], "detail": "User module"})
    return items


def _device_type_text(core, nickname):
    try:
        info = core.device_infos[nickname]["device_info"]
        return info.root_object_type.split(".")[-1]
    except Exception:
        return ""


async def device_items(core, device_types=None):
    """The active devices, or those that implement any of device_types (fully qualified Robot Raconteur types)"""
    if device_types:
        names = get_devices_with_type(core, list(device_types))
    else:
        names = list(core.active_device_names)
    return name_items.device_items([(n, _device_type_text(core, n)) for n in names])


async def tag_items(core):
    return name_items.tag_items(await global_infos(core))


async def bundle_items(core):
    return [{"name": n} for n in sorted(await _db(core).async_getf_bundle_names("globals", None))]


async def config_items(core):
    configs = await _db(core).async_getf_configurations(None)
    return [{"name": c.name, "detail": "current" if c.is_current else (c.doc or "")} for c in configs]


async def items(core, kind, tags=None, device_types=None):
    """The picker items of a kind (one of KINDS)"""
    if kind == "global":
        return await global_items(core, tags)
    if kind == "procedure":
        return await procedure_items(core)
    if kind == "device":
        return await device_items(core, device_types)
    if kind == "tag":
        return await tag_items(core)
    if kind == "bundle":
        return await bundle_items(core)
    if kind == "config":
        return await config_items(core)
    raise ValueError(f"Unknown name kind {kind}")


async def pick(core, kind, value="", tags=None, device_types=None, title=None, allow_new=True):
    """Show a picker of the names of a kind (one of KINDS), with value in the text box. Returns the name, or None if
    canceled. With allow_new, a name not in the list is accepted (checked against the name rule for globals and
    procedures), since what it names may be added later."""
    try:
        found = await items(core, kind, tags=tags, device_types=device_types)
    except Exception as e:
        # Still let the user type the name, such as when the variable storage is not connected
        found = []
        title = f"{title or _TITLES.get(kind, kind)} (the list could not be read: {e})"
    regex = name_items.NAME_REGEX if kind in ("global", "procedure") else None
    return await dialogs.select_name(
        title or _TITLES.get(kind, kind),
        found,
        value=value or "",
        allow_new=allow_new,
        new_name_regex=regex,
        new_name_hint=name_items.NAME_HINT if regex else None,
    )
