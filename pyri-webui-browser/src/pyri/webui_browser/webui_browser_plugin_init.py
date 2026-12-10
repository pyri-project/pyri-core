from typing import List, Dict, Callable, Any, NamedTuple, TYPE_CHECKING, Tuple, Awaitable
from .plugins.plugin_init import PyriWebUIPluginInitFactory

import js

if TYPE_CHECKING:
    from . import PyriWebUIBrowser


async def plugin_init(core: "PyriWebUIBrowser"):

    await core.js_loader.load_js_src("/deps/golden-layout/dist/bundle/umd/golden-layout.js", script_type="module")
    await core.js_loader.load_js_src("/deps/golden-layout/dist/css/goldenlayout-base.css")
    await core.js_loader.load_js_src("/deps/golden-layout/dist/css/themes/goldenlayout-light-theme.css")
    await core.js_loader.load_js_src("./style.css")
    await core.js_loader.load_js_src("/deps/bootstrap/dist/css/bootstrap.min.css")
    await core.js_loader.load_js_src("/deps/bootstrap-vue/dist/bootstrap-vue.min.css")
    await core.js_loader.load_js_src("/deps/bootstrap-table/dist/bootstrap-table.min.css")
    await core.js_loader.load_js_src("/deps/@fortawesome/fontawesome-free/css/all.min.css")
    await core.js_loader.load_js_src("/deps/vue/dist/vue.js")
    await core.js_loader.load_js_src("/deps/bootstrap-vue/dist/bootstrap-vue.js")
    await core.js_loader.load_js_src("/deps/bootstrap-table/dist/bootstrap-table.js")
    await core.js_loader.load_js_src("/deps/bootstrap-table/dist/bootstrap-table-vue.js")
    # bootstrap-table picks its icons from the Bootstrap JavaScript version. The WebUI loads Bootstrap 4's CSS with
    # bootstrap-vue, not Bootstrap's JavaScript, so it guesses Bootstrap 5 and its icons (bi-*), which aren't loaded:
    # the toolbar buttons (search, toggle) were blank. Use Font Awesome, which is
    js.window.jQuery.fn.bootstrapTable.defaults.iconsPrefix = "fa"

    # The in-page dialogs (dialogs.py) can open over a b-modal: let them take the focus
    bv_config = js.JSON.parse('{"BModal": {"ignoreEnforceFocusSelector": ".pyri-dialog"}}')
    js.window.Vue.use(js.window.BootstrapVue, bv_config)


class PyriBrowserWebUIPluginInitFactory(PyriWebUIPluginInitFactory):
    def get_plugin_name(self) -> str:
        return "pyri-webui-browser"

    def get_plugin_init(self) -> Tuple[Callable[["PyriWebUIBrowser"], Awaitable], List[str]]:
        return plugin_init, []


def get_webui_browser_plugin_init_factory():
    return PyriBrowserWebUIPluginInitFactory()
