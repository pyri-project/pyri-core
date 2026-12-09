import sanic.response as res
import re
from pyri.plugins.sandbox_functions import get_all_plugin_sandbox_functions
import importlib.resources
import json
import inspect
from sanic.exceptions import NotFound


class PryiWebUISandboxFunctionsRouteHandler:
    def __init__(self, sandbox_lists=None):
        # SandboxListsClient: the functions from the sandbox, with the user modules' functions
        self._sandbox_lists = sandbox_lists

        all_functions = get_all_plugin_sandbox_functions()

        self._functions = dict()
        for f, v in all_functions.items():
            function_safe_name = re.sub("[^0-9a-zA-Z_]+", "", f)
            self._functions[function_safe_name] = v

    def get_function_names(self):
        return list(self._functions.keys())

    def get_function_signatures(self):
        ret_list = []
        for f, v in self._functions.items():
            ret_list.append({"name": f, "full_signature": v.__name__ + str(inspect.signature(v))})

        return {"function_signatures": ret_list}

    def get_all_functions(self):
        ret_list = []
        for f, v in self._functions.items():
            ret_list.append(
                {
                    "name": f,
                    "full_signature": v.__name__ + str(inspect.signature(v)),
                    "docstring": inspect.getdoc(v) or "",
                }
            )

        return {"all_functions": ret_list}

    async def handler(self, request, path=None):
        if path is None:
            raise NotFound(path)

        if "/" in path or "\\" in path:
            raise NotFound(path)

        if path == "function_signatures.json":
            return res.json(self.get_function_signatures())

        if path == "all_functions.json":
            if self._sandbox_lists is not None:
                text = await self._sandbox_lists.async_call("getf_sandbox_functions")
                if text is not None:
                    return res.raw(text, content_type="application/json")
            return res.json(self.get_all_functions())

        if path == "procedures.json":
            # The procedures execute_procedure runs, including user module procedures (module.name)
            text = None
            if self._sandbox_lists is not None:
                text = await self._sandbox_lists.async_call("getf_procedures")
            if text is None:
                raise NotFound("The sandbox is not available")
            return res.raw(text, content_type="application/json")

        if path == "user_module_diagnostics.json":
            text = None
            if self._sandbox_lists is not None:
                text = await self._sandbox_lists.async_call("getf_user_module_diagnostics")
            if text is None:
                raise NotFound("The sandbox is not available")
            return res.raw(text, content_type="application/json")

        sandbox_function_match = re.match("^sandbox_function_([0-9a-zA-Z_]+)\\.json$", path)
        if sandbox_function_match is not None:
            function_name = sandbox_function_match.group(1)
            f = self._functions.get(function_name, None)
            if f is None:
                raise NotFound(path)

            f_info = {"name": f.__name__, "signature": str(inspect.signature(f)), "docstring": inspect.getdoc(f) or ""}
            # return res.raw(block.json, content_type = "application/json")
            return res.json(f_info)

        raise NotFound("")
