"""Saving and opening files in the browser: a download of bytes, and a file picked by the user. Binary-safe.

Use them through the core (PyriWebUIBrowser.save_file and open_file), which a host such as the VS Code extension
overrides with its own file dialogs.
"""

import asyncio

import js
from pyodide.ffi import create_proxy, to_js


def download_bytes(filename: str, data: bytes, mime_type: str = "application/octet-stream") -> None:
    """Have the browser download data as a file named filename"""
    u8 = js.Uint8Array.new(len(data))
    u8.assign(data)
    blob = js.Blob.new(
        to_js([u8]), to_js({"type": mime_type or "application/octet-stream"}, dict_converter=js.Object.fromEntries)
    )
    url = js.URL.createObjectURL(blob)
    a = js.document.createElement("a")
    a.href = url
    a.download = filename
    a.style.display = "none"
    js.document.body.appendChild(a)
    a.click()
    a.remove()

    def revoke(*args):
        js.URL.revokeObjectURL(url)

    js.setTimeout(create_proxy(revoke), 1000)


def pick_file(accept: str = ""):
    """Ask the user for a file. Returns a Future: (file name, bytes), or None if canceled"""
    fut = asyncio.get_event_loop().create_future()
    inp = js.document.createElement("input")
    inp.type = "file"
    if accept:
        inp.accept = accept
    inp.style.display = "none"
    proxies = []

    def done(result):
        for p in proxies:
            p.destroy()
        proxies.clear()
        inp.remove()
        if not fut.done():
            fut.set_result(result)

    async def read():
        try:
            files = inp.files
            if files is None or files.length == 0:
                done(None)
                return
            f = files.item(0)
            buf = await f.arrayBuffer()
            done((str(f.name), buf.to_bytes()))
        except Exception as e:
            for p in proxies:
                p.destroy()
            proxies.clear()
            inp.remove()
            if not fut.done():
                fut.set_exception(e)

    def on_change(evt):
        asyncio.ensure_future(read())

    def on_cancel(evt):
        done(None)

    p1 = create_proxy(on_change)
    p2 = create_proxy(on_cancel)
    proxies += [p1, p2]
    inp.addEventListener("change", p1)
    inp.addEventListener("cancel", p2)
    js.document.body.appendChild(inp)
    inp.click()
    return fut
