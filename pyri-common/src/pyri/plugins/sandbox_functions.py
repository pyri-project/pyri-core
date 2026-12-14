from typing import Callable, List, Dict
from . import util as plugin_util


class PyriSandboxFunctionsPluginFactory:
    def __init__(self):
        super().__init__()

    def get_plugin_name(self) -> str:
        return ""

    def get_sandbox_function_names(self) -> List[str]:
        return []

    def get_sandbox_functions(self) -> Dict[str, Callable]:
        return {}


def get_sandbox_functions_plugin_factories() -> List[PyriSandboxFunctionsPluginFactory]:
    return plugin_util.get_plugin_factories("pyri.plugins.sandbox_functions")


def get_all_plugin_sandbox_functions() -> Dict[str, Callable]:
    return plugin_util.merge_plugin_dicts(
        "sandbox function",
        ((f.get_plugin_name(), f.get_sandbox_functions()) for f in get_sandbox_functions_plugin_factories()),
    )


def sandbox_functions_info(functions: Dict[str, Callable]) -> List[dict]:
    """name, full_signature, docstring and physical (marked @physical_action) of each sandbox function, for editors"""
    import inspect
    import re

    from pyri.sandbox_context import is_physical_action

    ret = []
    for f, v in functions.items():
        name = re.sub("[^0-9a-zA-Z_]+", "", f)
        try:
            sig = str(inspect.signature(v))
        except (TypeError, ValueError):
            sig = "(...)"
        ret.append(
            {
                "name": name,
                "full_signature": name + sig,
                "docstring": inspect.getdoc(v) or "",
                "physical": is_physical_action(v),
            }
        )
    return ret
