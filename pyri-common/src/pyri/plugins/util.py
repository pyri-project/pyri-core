"""Loading PyRI plugins: the entry points of the pyri.plugins.* groups. Each entry point is a function that returns the
plugin's factory object."""

import logging
import warnings
from importlib.metadata import entry_points
from typing import Any, Dict, Iterable, List, Tuple

_log = logging.getLogger("pyri.plugins")

# The plugins that failed to load, so each failure is logged once (the plugins are loaded again on each call)
_failed = set()


def _entry_point_source(ep) -> str:
    """The distribution that provides the entry point, for messages"""
    dist = getattr(ep, "dist", None)
    if dist is not None:
        return f"{dist.name} {dist.version}"
    return ep.value


def get_plugin_factories(plugin_type: str) -> List[Any]:
    """The factories of the installed plugins of a group (plugin_type, for example "pyri.plugins.sandbox_functions").

    A plugin that fails to load is skipped, and the error is logged (once) with the package that provides it, so one
    broken plugin does not stop the others. If two entry points have the same name, the first is used, with a
    warning."""
    return [f for f, _, _ in get_plugin_factories_with_dists(plugin_type)]


def get_plugin_factories_with_dists(plugin_type: str) -> List[Tuple[Any, str, str]]:
    """As get_plugin_factories, with the distribution that provides each: (factory, package name, version). The
    name and version are "" when the entry point doesn't say"""
    found = dict()
    ret = []
    for ep in entry_points(group=plugin_type):
        if ep.name in found:
            # The same package found twice on sys.path (an editable install and a normal one, for example) is not
            # worth a warning
            if found[ep.name] == _entry_point_source(ep):
                continue
            warnings.warn(
                f"Duplicate {plugin_type} plugin {ep.name!r} from {_entry_point_source(ep)}: using the one "
                f"from {found[ep.name]}",
                stacklevel=2,
            )
            continue
        found[ep.name] = _entry_point_source(ep)
        dist = getattr(ep, "dist", None)
        try:
            factory_func = ep.load()
            ret.append(
                (factory_func(), dist.name if dist is not None else "", dist.version if dist is not None else "")
            )
        except Exception:
            if (plugin_type, ep.name) not in _failed:
                _failed.add((plugin_type, ep.name))
                _log.exception("Could not load %s plugin %r from %s", plugin_type, ep.name, _entry_point_source(ep))
    return ret


def merge_plugin_dicts(what: str, plugin_dicts: Iterable[Tuple[str, Dict[str, Any]]]) -> Dict[str, Any]:
    """Merge the dicts that the plugins provide ((plugin name, dict) pairs) into one. If two plugins provide the same
    key, the later one is used (as with dict.update), with a warning. what names the items in the warning, for example
    "sandbox function"."""
    ret = dict()
    source = dict()
    for plugin_name, d in plugin_dicts:
        for k, v in d.items():
            if k in ret:
                warnings.warn(
                    f"Plugin {plugin_name!r} provides {what} {k!r}, which plugin {source[k]!r} also "
                    f"provides: using the one from {plugin_name!r}",
                    stacklevel=2,
                )
            ret[k] = v
            source[k] = plugin_name
    return ret
