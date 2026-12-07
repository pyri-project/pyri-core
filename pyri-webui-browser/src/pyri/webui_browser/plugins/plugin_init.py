from typing import List, Dict, Callable, Any, NamedTuple, TYPE_CHECKING, Tuple, Awaitable, Set
from pyri.plugins import util as plugin_util
import logging
import warnings

if TYPE_CHECKING:
    from .. import PyriWebUIBrowser

_log = logging.getLogger("pyri.webui_browser.plugins")


class PyriWebUIPluginInitFactory:
    def __init__(self):
        pass

    def get_plugin_name(self) -> str:
        return ""

    async def get_plugin_init(self) -> Tuple[Callable[["PyriWebUIBrowser"], Awaitable], List[str]]:
        pass


def get_webui_browser_plugin_init_factories() -> List[PyriWebUIPluginInitFactory]:
    return plugin_util.get_plugin_factories("pyri.plugins.webui_browser_plugin_init")


async def plugin_init_all_webui_plugins(core: "PyriWebUIBrowser") -> None:
    """Run the init functions of the WebUI plugins, each after the plugins it requires. A plugin that requires a plugin
    that is not installed is initialized anyway, with a warning. Plugins in a dependency cycle are not initialized, and
    an error is logged. A plugin whose init fails is logged, and the other plugins are still initialized."""
    factories = get_webui_browser_plugin_init_factories()
    init_funcs = dict()
    init_requires = dict()
    for factory in factories:
        plugin_name = factory.get_plugin_name()
        init_func, init_require = factory.get_plugin_init()
        if plugin_name in init_funcs:
            warnings.warn(f"Two WebUI plugins are named {plugin_name!r}: using the last one")
        init_funcs[plugin_name] = init_func
        init_requires[plugin_name] = set(init_require)

    for plugin_name, init_require in init_requires.items():
        for r in init_require - init_requires.keys():
            warnings.warn(f"WebUI plugin {plugin_name!r} requires plugin {r!r}, which is not installed")

    for plugin_name in plugin_init_order(init_requires):
        try:
            await init_funcs[plugin_name](core)
        except Exception:
            _log.exception("WebUI plugin %r init failed", plugin_name)


def plugin_init_order(init_requires: Dict[str, Set[str]]) -> List[str]:
    """The order to initialize the plugins in: each after the plugins it requires (init_requires: plugin name -> the
    names of the plugins it requires; requirements that are not in init_requires are ignored). The plugins in a
    dependency cycle, and the plugins that require them, are left out, and an error is logged."""
    remaining = {name: set(requires) & init_requires.keys() for name, requires in init_requires.items()}
    order = []
    while remaining:
        ready = sorted(name for name, requires in remaining.items() if not requires)
        if not ready:
            _log.error("WebUI plugins %s are not initialized: their requirements form a cycle", sorted(remaining))
            break
        for name in ready:
            del remaining[name]
            order.append(name)
        for requires in remaining.values():
            requires.difference_update(ready)
    return order
