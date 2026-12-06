import asyncio
import js

class JsLoader:
    def __init__(self):
        # url -> Future done when the script or stylesheet is loaded
        self._loading = {}
        self.loaded_url = set()

    async def load_js_src(self, script_url, script_type = None):
        """Load a script (or a stylesheet, for a .css URL) once. Every caller waits until it is loaded, also when another
        caller started loading it."""
        fut = self._loading.get(script_url)
        if fut is not None:
            await asyncio.shield(fut)
            return

        fut = asyncio.get_event_loop().create_future()
        self._loading[script_url] = fut

        def onload(evt):
            if not fut.done():
                fut.set_result(True)

        def onerror(evt):
            if not fut.done():
                fut.set_exception(Exception(f"Could not load script {script_url}"))

        if script_url.endswith(".css"):
            script = js.document.createElement('link')
            script.rel = "stylesheet"
            script.href = script_url
            script.type = "text/css"
        else:
            script = js.document.createElement('script')
            script.src = script_url
            if script_type is not None:
                script.type = script_type
        script.onload = onload
        script.onerror = onerror

        js.document.head.appendChild(script)

        try:
            await asyncio.shield(fut)
        except Exception:
            # Allow a later call to try again
            self._loading.pop(script_url, None)
            raise
        self.loaded_url.add(script_url)

    def load_js_text(self, name: str, script_text: str) -> None:
        """Run JavaScript source, for example a file in a Python package read with importlib.resources. name
        identifies the script: a script is only run once."""
        key = "text:" + name
        if key in self.loaded_url:
            return
        script = js.document.createElement('script')
        script.dataset.pyriScript = name
        script.textContent = script_text
        # A script with textContent runs when it is added to the document
        js.document.head.appendChild(script)
        self.loaded_url.add(key)

    