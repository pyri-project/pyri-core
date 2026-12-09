from typing import List, Dict, Any, NamedTuple, Optional, Tuple, TYPE_CHECKING
from pyri.plugins import util as plugin_util
import warnings

if TYPE_CHECKING:
    from .. import PyriWebUIBrowser


class PyriWebUIBrowserVariableDialogInfo(NamedTuple):
    name: str
    display_name: str
    variable_type: str
    variable_tags: List[str]
    doc: str


class PyriWebUIBrowserVariableDialogBase:
    pass


class PyriWebUIBrowserVariableDialogPluginFactory:
    def __init__(self):
        super().__init__()

    def get_plugin_name(self) -> str:
        return ""

    def get_variable_dialog_infos(self) -> Dict[Tuple[str, Tuple[str]], PyriWebUIBrowserVariableDialogInfo]:
        return {}

    def get_variable_edit_priority(self, variable_type: str, variable_tags: List[str]) -> Optional[int]:
        """How well the plugin's edit dialog fits a variable: None if it can't edit it, else a priority (the highest
        wins). By default, the number of tags of the best of the plugin's infos whose type is the variable's and whose
        tags the variable has, so a dialog for a kind of a type wins over a plugin's dialog for any value of the
        type. Override for a plugin that edits more types than it creates"""
        best = None
        tags = set(variable_tags)
        for info in self.get_variable_dialog_infos().values():
            if info.variable_type == variable_type and set(info.variable_tags).issubset(tags):
                if best is None or len(info.variable_tags) > best:
                    best = len(info.variable_tags)
        return best

    def show_variable_new_dialog(
        self, new_name: str, variable_type: str, variable_tags: List[str], core: "PyriWebUIBrowser"
    ) -> None:
        raise NotImplementedError()

    def show_variable_edit_dialog(
        self, variable_name: str, variable_type: str, variable_tags: List[str], core: "PyriWebUIBrowser"
    ) -> None:
        raise NotImplementedError()


def get_webui_browser_variable_dialog_factories() -> List[PyriWebUIBrowserVariableDialogPluginFactory]:
    return plugin_util.get_plugin_factories("pyri.plugins.webui_browser_variable_dialog")


def get_all_webui_browser_variable_dialog_infos() -> Dict[str, Any]:
    ret = dict()
    factories = get_webui_browser_variable_dialog_factories()
    for factory in factories:
        name = factory.get_plugin_name()
        if name in ret:
            warnings.warn(f"Two WebUI variable dialog plugins are named {name!r}: using the last one")
        ret[name] = factory.get_variable_dialog_infos()
    return ret


def get_all_webui_variable_new_options() -> Dict[str, str]:
    infos = get_all_webui_browser_variable_dialog_infos()
    ret = dict()
    for i in infos.values():
        for i2 in i.values():
            ret[i2.display_name] = (i2.variable_type, i2.variable_tags)
    return ret


def show_webui_browser_variable_new_dialog(
    new_name: str, variable_type: str, variable_tags: List[str], core: "PyriWebUIBrowser"
) -> None:

    # The info with the most of the tags wins: a tagged option (such as a kind of double[]) over an untagged one
    best = None
    best_count = -1
    for factory in get_webui_browser_variable_dialog_factories():
        for v in factory.get_variable_dialog_infos().values():
            if v.variable_type == variable_type and set(v.variable_tags).issubset(set(variable_tags)):
                if len(v.variable_tags) > best_count:
                    best, best_count = factory, len(v.variable_tags)
    if best is not None:
        best.show_variable_new_dialog(new_name, variable_type, variable_tags, core)
        return

    assert False, f'Unknown variable_type "{variable_type},{variable_tags}" specified'


def find_webui_browser_variable_edit_factory(
    variable_type: str, variable_tags: List[str]
) -> Optional[PyriWebUIBrowserVariableDialogPluginFactory]:
    """The plugin factory whose edit dialog fits the variable best (see get_variable_edit_priority), or None"""
    best = None
    best_priority = None
    for factory in get_webui_browser_variable_dialog_factories():
        try:
            priority = factory.get_variable_edit_priority(variable_type, list(variable_tags))
        except Exception:
            warnings.warn(f"WebUI variable dialog plugin {factory.get_plugin_name()!r} failed to check a variable")
            continue
        if priority is not None and (best_priority is None or priority > best_priority):
            best, best_priority = factory, priority
    return best


def has_webui_browser_variable_editor(variable_type: str, variable_tags: List[str]) -> bool:
    return find_webui_browser_variable_edit_factory(variable_type, variable_tags) is not None


def show_webui_browser_variable_edit_dialog(
    variable_name: str, variable_type: str, variable_tags: List[str], core: "PyriWebUIBrowser"
) -> bool:
    """Show the edit dialog of the plugin that fits the variable best. False if no plugin can edit it (a plugin whose
    show_variable_edit_dialog raises NotImplementedError can't)"""
    factory = find_webui_browser_variable_edit_factory(variable_type, variable_tags)
    if factory is None:
        return False
    try:
        factory.show_variable_edit_dialog(variable_name, variable_type, list(variable_tags), core)
    except NotImplementedError:
        return False
    return True
