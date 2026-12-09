from typing import List, Dict, Callable, Any, Union, Tuple
import importlib.resources
import js
import traceback
import asyncio

from ..util import to_js2
from .. import name_sources
from ..save_shortcut import SaveShortcut
from ..modified_tracker import ModifiedTracker
from .. import dialogs
from pyodide.ffi import create_proxy

from ..pyri_vue import PyriVue, VueComponent, vue_register_component, vue_data, vue_method, vue_prop
from RobotRaconteur.Client import *
from RobotRaconteurCompanion.Util.UuidUtil import UuidUtil
from .procedure_util import do_stop_all, run_procedure
import io
import json


@VueComponent
class PyriBlocklyEditorComponent(PyriVue):
    vue_template = (
        importlib.resources.files(__package__).joinpath("procedure_blockly_component.html").read_text(encoding="utf-8")
    )

    procedure_name = vue_prop()

    component_info = vue_prop()

    def __init__(self):
        super().__init__()
        self._select_name_proxy = None
        self._save_shortcut = SaveShortcut(self, lambda: self.save(None))
        self._modified = ModifiedTracker(
            self, lambda: str(self.refs.procedure_blockly_iframe.contentWindow.getBlocklyJsonText())
        )
        self._workspace_changed_proxy = create_proxy(self._workspace_changed)
        self._workspace = None

    def _workspace_changed(self, evt):
        # Selecting, scrolling or opening the toolbox changes nothing that's saved
        if getattr(evt, "isUiEvent", False):
            return
        self._modified.update()

    def _remove_workspace_listener(self):
        if self._workspace is not None:
            try:
                self._workspace.removeChangeListener(self._workspace_changed_proxy)
            except Exception:
                pass  # The frame may be gone
            self._workspace = None

    def _select_name(self, source, options_json, value):
        """window.pyriSelectName of the Blockly frame, for its name picker fields (field_pyri_name). Returns a
        Future, a Promise in JavaScript, of the name or None"""
        options = json.loads(options_json) if options_json else {}
        return asyncio.ensure_future(
            name_sources.pick(
                self.core,
                str(source),
                value=str(value or ""),
                tags=options.get("tags"),
                device_types=options.get("device_types"),
            )
        )

    def before_destroy(self):
        super().before_destroy()
        self._save_shortcut.destroy()
        self._remove_workspace_listener()
        self._workspace_changed_proxy.destroy()
        if self._select_name_proxy is not None:
            try:
                self.refs.procedure_blockly_iframe.contentWindow.pyriSelectName = None
            except Exception:
                pass
            self._select_name_proxy.destroy()
            self._select_name_proxy = None

    @vue_method
    async def iframe_load(self, *evt):
        try:
            if self.procedure_name:
                self._procedure_name = self.procedure_name
            else:
                self._procedure_name = self.component_info.procedure_name

            variable_manager = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()

            procedure_src = await variable_manager.async_getf_variable_value("procedure", self._procedure_name, None)

            iframe = self.refs.procedure_blockly_iframe.contentWindow
            # Ctrl+S in the Blockly frame saves the procedure, instead of opening the browser's save dialog
            self._save_shortcut.attach(iframe)

            delay_count = 0
            while not iframe.blocklyReady():
                delay_count += 1
                assert delay_count < 100
                await asyncio.sleep(0.1)

            if self._select_name_proxy is None:
                self._select_name_proxy = create_proxy(self._select_name)
            iframe.pyriSelectName = self._select_name_proxy

            iframe.setBlocklyJsonText(procedure_src.data)
            # Blockly may write the loaded procedure differently, so the saved copy is read back from Blockly
            self._modified.mark_saved()
            # Each change of the blocks updates the tab's unsaved-changes mark
            self._remove_workspace_listener()
            self._workspace = iframe.blockly_workspace
            self._workspace.addChangeListener(self._workspace_changed_proxy)
        except:
            traceback.print_exc()

    @vue_method
    async def save(self, evt):
        """Save the procedure. Returns True when it saved"""
        iframe = self.refs.procedure_blockly_iframe.contentWindow

        blockly_json = str(iframe.getBlocklyJsonText())

        try:
            variable_manager = self.core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
            await variable_manager.async_setf_variable_value(
                "procedure", self._procedure_name, RR.VarValue(blockly_json, "string"), None
            )
        except:
            dialogs.alert(f"Save procedure {self._procedure_name} failed:\n\n{traceback.format_exc()}")
            return False
        self._modified.mark_saved(blockly_json)
        return True

    async def _run(self):
        if not await self._modified.save_first(f"Procedure {self._procedure_name}", lambda: self.save(None)):
            return
        await run_procedure(self.core.device_manager, self._procedure_name, self)

    @vue_method
    def run(self, evt):
        self.core.create_task(self._run())

    @vue_method
    def stop_all(self, evt):
        do_stop_all(self.core, self.core.device_manager)


def register_vue_components():
    vue_register_component("pyri-blockly-editor", PyriBlocklyEditorComponent)


async def open_blockly_editor_panel(core, procedure_name, parent_panel_id="root"):

    # A subclass of PyriWebUIBrowser may open procedures in its own editor
    if await core.open_procedure(procedure_name, "blockly"):
        return

    from ..golden_layout import PyriGoldenLayoutPanelConfig

    pyri_panel_config = PyriGoldenLayoutPanelConfig(
        component_type="pyri-blockly-editor",
        panel_id=f"procedure_blockly_{procedure_name}",
        panel_title=procedure_name,
        closeable=True,
        component_info={"procedure_name": procedure_name},
    )

    await core.layout.add_panel(pyri_panel_config, parent_panel_id)
