"""The device tags of Robot Raconteur services, and the quiet devices.

A service lists its device tags in its info file (``tags: [pyri.quiet]``). Robot Raconteur Companion puts them in the
``tags`` service attribute, a comma-separated list of identifier strings (``name``, ``uuid`` or ``name|uuid``). The
device manager reports them in ``PyriDeviceInfo.tags``.

A device tagged ``pyri.quiet`` (such as PyRI's own services) is hidden in the Add Device list unless the user shows
the quiet devices. When it is added, its device manager variable gets the variable tag ``display:quiet``, which hides
it in the devices list while it is ready."""

from typing import Iterable, List, Optional

QUIET_DEVICE_TAG = "pyri.quiet"
"""The device tag (in a service's info file) of a quiet device"""

QUIET_VARIABLE_TAG = "display:quiet"
"""The variable tag of a quiet device (or variable)"""


def parse_device_tags(attribute: Optional[str]) -> List[str]:
    """The tags of the ``tags`` service attribute (a comma-separated string)"""
    if not attribute:
        return []
    return [t.strip() for t in str(attribute).split(",") if t.strip()]


def device_tag_name(tag: str) -> str:
    """The name of a device tag identifier string (``name|uuid`` -> ``name``)"""
    return str(tag).split("|", 1)[0].strip()


def is_quiet_device_tags(tags: Optional[Iterable[str]]) -> bool:
    """True if the device tags (of a service) have ``pyri.quiet``, with or without a uuid"""
    return any(device_tag_name(t) == QUIET_DEVICE_TAG for t in (tags or []))


def is_quiet_variable_tags(tags: Optional[Iterable[str]]) -> bool:
    """True if the variable tags (of a device manager variable) have ``display:quiet``"""
    return any(str(t).strip() == QUIET_VARIABLE_TAG for t in (tags or []))


def device_visible(variable_tags: Optional[Iterable[str]], status: str, show_quiet: bool) -> bool:
    """Whether the devices list shows a device: a quiet device is hidden only while it is ready, so the user sees a
    quiet device that is connecting or has an error"""
    return show_quiet or status != "ready" or not is_quiet_variable_tags(variable_tags)
