"""Alert, confirm and prompt dialogs drawn in the page.

Use these instead of window.alert, window.confirm and window.prompt. Those block the browser's JavaScript thread
while open, which stops Pyodide's event loop and Robot Raconteur: the connections to the services drop if the user
takes a few seconds to answer.

Each function shows the dialog and returns an asyncio Future for the answer at once:

    name = await dialogs.prompt("New procedure name")   # the text, or None if canceled
    if await dialogs.confirm("Delete?"): ...
    dialogs.alert("Saved")                                # no need to await an alert

The dialog elements have the class pyri-dialog; the input is pyri-dialog-input and the buttons pyri-dialog-ok and
pyri-dialog-cancel.
"""

import asyncio

import js
from pyodide.ffi import create_proxy

try:
    from pyodide.ffi import jsnull
except ImportError:  # Pyodide before 0.26 converts JavaScript null to None
    jsnull = None

_STYLE_ID = "pyri-dialog-style"
_STYLE = """
.pyri-dialog-backdrop { position: fixed; inset: 0; z-index: 20000; background: rgba(0, 0, 0, 0.4);
    display: flex; align-items: center; justify-content: center; }
.pyri-dialog { background: #fff; border-radius: 0.3rem; box-shadow: 0 0.5rem 1rem rgba(0, 0, 0, 0.3);
    min-width: 22rem; max-width: min(48rem, 90vw); max-height: 85vh; display: flex; flex-direction: column;
    padding: 1rem; font-family: inherit; }
.pyri-dialog-message { white-space: pre-wrap; overflow: auto; margin-bottom: 1rem; }
.pyri-dialog-input { margin-bottom: 1rem; }
.pyri-dialog-buttons { display: flex; justify-content: flex-end; gap: 0.5rem; }
"""


def _ensure_style():
    if js.document.getElementById(_STYLE_ID) in (None, jsnull):
        style = js.document.createElement("style")
        style.id = _STYLE_ID
        style.textContent = _STYLE
        js.document.head.appendChild(style)


def _button(text, cls, variant):
    b = js.document.createElement("button")
    b.type = "button"
    b.className = f"btn btn-{variant} {cls}"
    b.textContent = text
    return b


def _show(message, kind, default=""):
    """kind: alert, confirm or prompt. Returns a Future: None for alert, bool for confirm, str or None for prompt."""
    _ensure_style()
    fut = asyncio.get_event_loop().create_future()

    backdrop = js.document.createElement("div")
    backdrop.className = "pyri-dialog-backdrop"
    dialog = js.document.createElement("div")
    dialog.className = f"pyri-dialog pyri-dialog-{kind}"
    dialog.setAttribute("role", "alertdialog" if kind != "prompt" else "dialog")
    dialog.setAttribute("aria-modal", "true")
    msg = js.document.createElement("div")
    msg.className = "pyri-dialog-message"
    msg.textContent = str(message)
    dialog.appendChild(msg)

    text_input = None
    if kind == "prompt":
        text_input = js.document.createElement("input")
        text_input.type = "text"
        text_input.className = "form-control pyri-dialog-input"
        text_input.value = default or ""
        text_input.setAttribute("aria-label", str(message))
        dialog.appendChild(text_input)

    buttons = js.document.createElement("div")
    buttons.className = "pyri-dialog-buttons"
    ok = _button("OK", "pyri-dialog-ok", "primary")
    cancel = None
    if kind != "alert":
        cancel = _button("Cancel", "pyri-dialog-cancel", "secondary")
        buttons.appendChild(cancel)
    buttons.appendChild(ok)
    dialog.appendChild(buttons)
    backdrop.appendChild(dialog)

    proxies = []

    def close(result):
        if fut.done():
            return
        backdrop.remove()
        for p in proxies:
            p.destroy()
        fut.set_result(result)

    def on_ok(evt=None):
        if kind == "prompt":
            close(text_input.value)
        elif kind == "confirm":
            close(True)
        else:
            close(None)

    def on_cancel(evt=None):
        close(None if kind == "prompt" else (False if kind == "confirm" else None))

    def on_key(evt):
        if evt.key == "Enter":
            evt.preventDefault()
            on_ok()
        elif evt.key == "Escape":
            evt.preventDefault()
            on_cancel()

    ok_proxy = create_proxy(on_ok)
    key_proxy = create_proxy(on_key)
    proxies += [ok_proxy, key_proxy]
    ok.addEventListener("click", ok_proxy)
    dialog.addEventListener("keydown", key_proxy)
    if cancel is not None:
        cancel_proxy = create_proxy(on_cancel)
        proxies.append(cancel_proxy)
        cancel.addEventListener("click", cancel_proxy)

    js.document.body.appendChild(backdrop)
    if text_input is not None:
        text_input.focus()
        text_input.select()
    else:
        ok.focus()
    return fut


def alert(message):
    """Show a message. Returns a Future that completes when the user closes it."""
    return _show(message, "alert")


def confirm(message):
    """Ask the user to confirm. Returns a Future: True for OK, False for Cancel."""
    return _show(message, "confirm")


def prompt(message, default=""):
    """Ask the user for text. Returns a Future: the text, or None if canceled."""
    return _show(message, "prompt", default)
