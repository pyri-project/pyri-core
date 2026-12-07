"""The host of the WebUI: what shows it. By default, a browser tab loaded from pyri-webui-server, with the panels in
Golden Layout. Another host can show the same panels elsewhere, for example the PyRI VS Code extension, which shows
each panel in a VS Code tab and opens procedures in VS Code's editors. Such a host subclasses WebUIBrowserHost,
replaces the methods it handles differently, and passes an instance to PyriWebUIBrowser:

    PyriWebUIBrowser(loop, config, host=MyHost())

Each method's default is what the browser WebUI does."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from . import PyriWebUIBrowser
    from .js_loader import JsLoader


class WebUIBrowserHost:
    def create_js_loader(self) -> "JsLoader":
        """The loader of the JavaScript files and stylesheets the plugins use (PyriWebUIBrowser.js_loader). The
        default adds <script> and <link> elements to the page."""
        from .js_loader import JsLoader

        return JsLoader()

    def register_layout_component(self) -> str:
        """Register the Vue component that holds the panels, and return its tag name. It is called after the plugins
        are initialized (Vue is loaded). The component must have the API of golden_layout.PyriGoldenLayout
        (add_panel, select_panel, get_panel_pyobj, ...): it is PyriWebUIBrowser.layout. The default is Golden
        Layout."""
        from . import golden_layout

        golden_layout.register_vue_components()
        return "pyri-golden-layout"

    async def open_procedure(self, core: "PyriWebUIBrowser", procedure_name: str, procedure_type: str) -> bool:
        """Open a procedure for editing. procedure_type is "pyri" (PyRI Python source) or "blockly". Return True if
        the host opened it, or False to open the WebUI's editor panel for it (the default)."""
        return False
