"""Alert, confirm and prompt dialogs drawn in the page.

Use these instead of window.alert, window.confirm and window.prompt. Those block the browser's JavaScript thread
while open, which stops Pyodide's event loop and Robot Raconteur: the connections to the services drop if the user
takes a few seconds to answer.

Each function shows the dialog and returns an asyncio Future for the answer at once:

    name = await dialogs.prompt("New procedure name")   # the text, or None if canceled
    if await dialogs.confirm("Delete?"): ...
    dialogs.alert("Saved")                                # no need to await an alert

    values = await dialogs.form("New tag type", [
        {"name": "category", "label": "Category", "value": "station"},
        {"name": "color", "label": "Color", "type": "color", "value": "#4e79a7"},
        {"name": "open", "label": "Any name", "type": "checkbox", "value": False},
        {"name": "kind", "label": "Kind", "type": "select", "options": [("one", "One"), ("many", "Many")]},
        {"name": "notes", "label": "Notes", "type": "textarea", "rows": 4},
        {"name": "size", "label": "Size", "type": "number", "step": "any", "value": 1.5},
    ], error="Shown in red above the fields")                                                     # a dict of the values, or None if canceled

The dialog elements have the class pyri-dialog; the input is pyri-dialog-input and the buttons pyri-dialog-ok and
pyri-dialog-cancel. Form fields have the class pyri-dialog-field-<name>, and a form's error text pyri-dialog-error.
Enter is OK, except in a textarea, where Ctrl+Enter is.
"""

import asyncio

import js
from pyodide.ffi import create_proxy

try:
    from pyodide.ffi import jsnull
except ImportError:  # Pyodide before 0.26 converts JavaScript null to None
    jsnull = None

# Each dialog carries this style, in its backdrop, rather than a <style> in <head>: the VS Code extension copies the
# page's body to its webviews (with the stylesheets the WebUI loads by URL), not styles added to <head>
_STYLE = """
.pyri-dialog-backdrop { position: fixed; inset: 0; z-index: 20000; background: rgba(0, 0, 0, 0.4);
    display: flex; align-items: center; justify-content: center; }
.pyri-dialog { background: #fff; border-radius: 0.3rem; box-shadow: 0 0.5rem 1rem rgba(0, 0, 0, 0.3);
    min-width: 22rem; max-width: min(48rem, 90vw); max-height: 85vh; display: flex; flex-direction: column;
    padding: 1rem; font-family: inherit; }
.pyri-dialog-message { white-space: pre-wrap; overflow: auto; margin-bottom: 1rem; }
.pyri-dialog-input { margin-bottom: 1rem; }
.pyri-dialog-buttons { display: flex; justify-content: flex-end; gap: 0.5rem; }
.pyri-dialog-field { margin-bottom: 0.75rem; }
.pyri-dialog-field label { display: block; margin-bottom: 0.25rem; font-weight: 500; }
.pyri-dialog-field textarea { font-family: monospace; }
.pyri-dialog-error { color: #dc3545; white-space: pre-wrap; margin-bottom: 0.75rem; }
.pyri-dialog-field input[type=color] { width: 4rem; height: 2.2rem; padding: 0.1rem; }
.pyri-dialog-field .form-check-input { margin-left: 0; position: static; margin-right: 0.4rem; width: auto;
    padding: 0; vertical-align: middle; }
"""


def _button(text, cls, variant):
    b = js.document.createElement("button")
    b.type = "button"
    b.className = f"btn btn-{variant} {cls}"
    b.textContent = text
    return b


def _form_field(field):
    """A form field's element, and a function that reads its value"""
    name = field["name"]
    ftype = field.get("type", "text")
    wrap = js.document.createElement("div")
    wrap.className = f"pyri-dialog-field pyri-dialog-field-{name}"
    label = js.document.createElement("label")
    label.textContent = field.get("label", name)
    if ftype == "checkbox":
        inp = js.document.createElement("input")
        inp.type = "checkbox"
        inp.className = "form-check-input pyri-dialog-input"
        inp.checked = bool(field.get("value", False))
        label.prepend(inp)
        wrap.appendChild(label)
        return wrap, inp, lambda: bool(inp.checked)
    wrap.appendChild(label)
    if ftype == "select":
        inp = js.document.createElement("select")
        inp.className = "form-control pyri-dialog-input"
        for opt in field.get("options", []):
            value, text = opt if isinstance(opt, (tuple, list)) else (opt, opt)
            o = js.document.createElement("option")
            o.value = str(value)
            o.textContent = str(text)
            inp.appendChild(o)
        if field.get("value") is not None:
            inp.value = str(field["value"])
    elif ftype == "textarea":
        inp = js.document.createElement("textarea")
        inp.className = "form-control pyri-dialog-input"
        inp.rows = int(field.get("rows", 4))
        inp.value = str(field.get("value", ""))
    else:
        inp = js.document.createElement("input")
        inp.type = ftype
        inp.className = "form-control pyri-dialog-input" if ftype != "color" else "pyri-dialog-input"
        inp.value = str(field.get("value", ""))
        if field.get("step") is not None:
            inp.step = str(field["step"])
    inp.setAttribute("aria-label", field.get("label", name))
    if field.get("help"):
        help_el = js.document.createElement("small")
        help_el.className = "form-text text-muted"
        help_el.textContent = field["help"]
        wrap.appendChild(inp)
        wrap.appendChild(help_el)
    else:
        wrap.appendChild(inp)
    return wrap, inp, lambda: str(inp.value)


def _show(message, kind, default="", fields=None, error=None):
    """kind: alert, confirm, prompt or form. Returns a Future: None for alert, bool for confirm, str or None for prompt,
    a dict or None for form."""
    fut = asyncio.get_event_loop().create_future()

    backdrop = js.document.createElement("div")
    backdrop.className = "pyri-dialog-backdrop"
    style = js.document.createElement("style")
    style.textContent = _STYLE
    backdrop.appendChild(style)
    dialog = js.document.createElement("div")
    dialog.className = f"pyri-dialog pyri-dialog-{kind}"
    dialog.setAttribute("role", "alertdialog" if kind != "prompt" else "dialog")
    dialog.setAttribute("aria-modal", "true")
    msg = js.document.createElement("div")
    msg.className = "pyri-dialog-message"
    msg.textContent = str(message)
    dialog.appendChild(msg)
    if error:
        err = js.document.createElement("div")
        err.className = "pyri-dialog-error"
        err.setAttribute("role", "alert")
        err.textContent = str(error)
        dialog.appendChild(err)

    text_input = None
    readers = {}
    if kind == "form":
        for field in fields:
            el, inp, read = _form_field(field)
            dialog.appendChild(el)
            readers[field["name"]] = read
            if text_input is None:
                text_input = inp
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
        if kind == "form":
            close({k: read() for k, read in readers.items()})
        elif kind == "prompt":
            close(text_input.value)
        elif kind == "confirm":
            close(True)
        else:
            close(None)

    def on_cancel(evt=None):
        close(False if kind == "confirm" else None)

    def on_key(evt):
        if evt.key == "Enter":
            if getattr(evt.target, "tagName", "") == "TEXTAREA" and not (evt.ctrlKey or evt.metaKey):
                return  # a new line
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
        if kind == "prompt" or getattr(text_input, "type", "") == "text":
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


def form(message, fields, error=None):
    """Ask the user for several values. fields: dicts with name, label, type ("text", "number" (with an optional
    step), "textarea" (with optional rows), "color", "checkbox" or "select", with options: (value, text) pairs), value
    and help. error: text shown in red above the fields, such as why the last values were rejected. Returns a Future:
    a dict of name -> value (str, or bool for a checkbox), or None if canceled."""
    return _show(message, "form", fields=fields, error=error)
