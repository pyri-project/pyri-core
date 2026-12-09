"""Gets the editor lists (Blockly blocks and toolbox, sandbox functions, procedures) from the sandbox service. The
sandbox includes the user modules and the generated procedure call blocks, which this process can't load itself."""

import asyncio
import logging
import threading
import time

_logger = logging.getLogger(__name__)


class SandboxListsClient:
    def __init__(self, device_manager_url, timeout=5):
        # The URL is the one given to the browser, where {{ HOSTNAME }} is the host the page came from. The device
        # manager runs on this computer, as the WebUI server does
        self._device_manager_url = device_manager_url.replace("{{ HOSTNAME }}", "localhost")
        self._timeout = timeout
        self._lock = threading.Lock()
        self._node_setup = None
        self._device_manager = None
        self._warned = False
        self._retry_after = 0.0
        self._retry_delay = 30.0

    def _client(self):
        with self._lock:
            if self._device_manager is None:
                import RobotRaconteur as RR
                from pyri.device_manager_client import DeviceManagerClient

                self._node_setup = RR.ClientNodeSetup(node_name="pyri_webui_server", argv=[])
                self._device_manager = DeviceManagerClient(self._device_manager_url, autoconnect=False)
            device_manager = self._device_manager
        if "sandbox" not in device_manager.get_device_names():
            device_manager.refresh_devices(self._timeout)
        # Only the sandbox is connected. Enabling an enabled subscription does nothing
        device_manager.connect_device("sandbox")
        return device_manager.get_device_client("sandbox", self._timeout)

    def call(self, function_name):
        """Call a sandbox getf_* function that returns JSON text. Returns None if the sandbox can't be reached. After
        a failure, the sandbox isn't tried again for a while, so the pages that use the lists don't wait each time."""
        if time.monotonic() < self._retry_after:
            return None
        try:
            ret = getattr(self._client(), function_name)()
            self._warned = False
            return ret
        except Exception as e:
            self._retry_after = time.monotonic() + self._retry_delay
            if not self._warned:
                _logger.warning(
                    "Could not get %s from the sandbox (%s): using the plugin lists only, without user modules",
                    function_name,
                    e,
                )
                self._warned = True
            return None

    async def async_call(self, function_name):
        return await asyncio.get_running_loop().run_in_executor(None, self.call, function_name)

    def close(self):
        with self._lock:
            if self._device_manager is not None:
                try:
                    self._device_manager.close()
                except Exception:
                    pass
            if self._node_setup is not None:
                try:
                    self._node_setup.ReleaseNode()
                except Exception:
                    pass
            self._device_manager = None
            self._node_setup = None
