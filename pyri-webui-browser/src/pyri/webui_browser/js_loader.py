import asyncio
import js

class JsLoader:
    def __init__(self):
        self.loading_url = set()
        self.loaded_url = set()

    async def load_js_src(self, script_url, script_type = None):

        if script_url in self.loading_url:
            return

        fut = asyncio.Future()

        def onload(evt):
            fut.set_result(True)

        def onerror(evt):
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

        self.loading_url.add(script_url)
        await fut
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

    