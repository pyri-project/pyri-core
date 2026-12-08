"""The current-configuration selector and per-configuration variables (PLAN_0.5.md, section 4), shared by the Globals
and Devices panels. Each panel shows a dropdown (see CONFIGURATION_DROPDOWN_HTML), with vue_data configurations and
configuration, and calls these functions from its vue_methods."""

from pyri.util import variable_tags as vt

from . import dialogs


def _db(core):
    return core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()


async def load_configurations(core):
    """[{name, doc, is_current}] and the current configuration's name"""
    db = _db(core)
    configs = [
        {"name": c.name, "doc": c.doc, "is_current": bool(c.is_current)}
        for c in await db.async_getf_configurations(None)
    ]
    current = next((c["name"] for c in configs if c["is_current"]), "")
    return configs, current


async def select_configuration(core, name):
    """Make name the current configuration. The variable storage refuses while a program runs"""
    try:
        await _db(core).async_setf_current_configuration(name, None)
    except Exception as e:
        await dialogs.alert(f'Could not change the configuration to "{name}": {_message(e)}')


async def add_configuration(core):
    """Ask for a new configuration's name and doc, add it, and offer to make it current"""
    values = await dialogs.form(
        "New configuration. A per-configuration variable (such as a robot in the Devices panel) has a value for each "
        "configuration, for example real and sim.",
        [
            {"name": "name", "label": "Name", "type": "text", "value": ""},
            {"name": "doc", "label": "Description", "type": "text", "value": ""},
            {"name": "make_current", "label": "Make it the current configuration", "type": "checkbox", "value": True},
        ],
    )
    if values is None:
        return
    name = values["name"].strip()
    if not vt.is_identifier(name):
        await dialogs.alert(f'The configuration name "{name}" is invalid: use a letter, then letters, digits and _')
        return
    db = _db(core)
    try:
        await db.async_add_configuration(name, values["doc"], None)
    except Exception as e:
        await dialogs.alert(f'Could not add the configuration "{name}": {_message(e)}')
        return
    if values["make_current"]:
        await select_configuration(core, name)


async def delete_configuration(core):
    configs, current = await load_configurations(core)
    others = [c["name"] for c in configs if not c["is_current"]]
    if not others:
        await dialogs.alert(f'"{current}" is the only configuration. The current configuration can\'t be deleted.')
        return
    values = await dialogs.form(
        "Delete a configuration, with the values the per-configuration variables have in it. The current "
        f'configuration ("{current}") can\'t be deleted.',
        [{"name": "name", "label": "Configuration", "type": "select", "options": [(n, n) for n in others]}],
    )
    if values is None:
        return
    try:
        await _db(core).async_delete_configuration(values["name"], None)
    except Exception as e:
        await dialogs.alert(f'Could not delete the configuration "{values["name"]}": {_message(e)}')


async def toggle_per_configuration(core, device, name):
    """Make a variable per-configuration, or back to plain (after confirming, as the other values are deleted)"""
    db = _db(core)
    info = await db.async_getf_variable_info(device, name, None)
    if info.per_configuration:
        configs = list(await db.async_getf_variable_configurations(device, name, None))
        others = [c for c in configs if c != info.configuration]
        message = f'Make "{name}" the same in every configuration? It keeps its value in "{info.configuration}"' + (
            f", and its values in {', '.join(others)} are deleted." if others else "."
        )
    else:
        message = (
            f'Give "{name}" a value for each configuration? Its value becomes the value in "{await _current(db)}", '
            "and the other configurations have none until one is set."
        )
    if not await dialogs.confirm(message):
        return
    try:
        await db.async_setf_variable_per_configuration(device, name, not info.per_configuration, None)
    except Exception as e:
        await dialogs.alert(f'Could not change "{name}": {_message(e)}')


async def _current(db):
    return await db.async_getf_current_configuration(None)


def _message(e):
    # A Robot Raconteur exception's message, without its type name
    s = str(e)
    return s.split(" ", 1)[1] if s.startswith("RobotRaconteur.") and " " in s else s


def configuration_label(info) -> str:
    """The Globals list's Configuration column: the configuration of a per-configuration variable's value"""
    return f"per configuration ({info.configuration})" if info.per_configuration else ""


# The selector, for a panel's toolbar. The panel has vue_data configurations and configuration, and vue_methods
# configuration_select(name), configuration_add() and configuration_delete()
CONFIGURATION_DROPDOWN_HTML = """
<b-dropdown class="pyri-configuration" variant="outline-primary" :text="'Configuration: ' + configuration"
    title="The current configuration: per-configuration variables, such as devices, have a value for each">
    <b-dropdown-item v-for="c in configurations" :key="c.name" :active="c.is_current"
        :title="c.doc" @click="configuration_select(c.name)">{{ c.name }}</b-dropdown-item>
    <b-dropdown-divider></b-dropdown-divider>
    <b-dropdown-item class="pyri-configuration-add" @click="configuration_add">New Configuration...</b-dropdown-item>
    <b-dropdown-item class="pyri-configuration-delete" @click="configuration_delete">Delete Configuration...</b-dropdown-item>
</b-dropdown>
"""
