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

    name = await dialogs.select_name("Global variable", [{"name": "pose1", "detail": "joint pose"}])  # or None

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


def _keep_focus(backdrop, proxies):
    """Keep an open b-modal from taking the focus back from the dialog: the modal moves the focus into itself when a
    focusin event outside it reaches the document. Its ignoreEnforceFocusSelector option (webui_browser_plugin_init)
    is not enough, since the BootstrapVue script installs itself with no options before PyRI can give them."""

    def stop(evt):
        evt.stopPropagation()

    p = create_proxy(stop)
    proxies.append(p)
    backdrop.addEventListener("focusin", p)


def _show(message, kind, default="", fields=None, error=None, ok_text="OK", cancel_text="Cancel"):
    """kind: alert, confirm, prompt or form. Returns a Future: None for alert, bool for confirm, str or None for prompt,
    a dict or None for form. ok_text, cancel_text: the buttons' labels"""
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
    ok = _button(ok_text, "pyri-dialog-ok", "primary")
    cancel = None
    if kind != "alert":
        cancel = _button(cancel_text, "pyri-dialog-cancel", "secondary")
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
    _keep_focus(backdrop, proxies)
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


def confirm(message, ok_text="OK", cancel_text="Cancel"):
    """Ask the user to confirm. Returns a Future: True for OK, False for Cancel. ok_text, cancel_text: the buttons'
    labels, such as "Yes" """
    return _show(message, "confirm", ok_text=ok_text, cancel_text=cancel_text)


def prompt(message, default=""):
    """Ask the user for text. Returns a Future: the text, or None if canceled."""
    return _show(message, "prompt", default)


def form(message, fields, error=None):
    """Ask the user for several values. fields: dicts with name, label, type ("text", "number" (with an optional
    step), "textarea" (with optional rows), "color", "checkbox" or "select", with options: (value, text) pairs), value
    and help. error: text shown in red above the fields, such as why the last values were rejected. Returns a Future:
    a dict of name -> value (str, or bool for a checkbox), or None if canceled."""
    return _show(message, "form", fields=fields, error=error)


_SELECT_STYLE = """
.pyri-dialog-select-list { overflow: auto; max-height: 50vh; min-height: 8rem; border: 1px solid #ced4da;
    border-radius: 0.25rem; margin-bottom: 0.75rem; }
.pyri-dialog-select-group { padding: 0.2rem 0.5rem; background: #f1f3f5; font-size: 0.85em; font-weight: 600;
    color: #495057; }
.pyri-dialog-select-item { padding: 0.25rem 0.5rem; cursor: pointer; display: flex; gap: 0.75rem;
    align-items: baseline; }
.pyri-dialog-select-item:hover { background: #e9ecef; }
.pyri-dialog-select-item.active { background: #007bff; color: #fff; }
.pyri-dialog-select-item.active .pyri-dialog-select-detail { color: #e9ecef; }
.pyri-dialog-select-name { font-family: monospace; }
.pyri-dialog-select-detail { color: #6c757d; font-size: 0.85em; overflow: hidden; text-overflow: ellipsis;
    white-space: nowrap; }
.pyri-dialog-select-empty { padding: 0.5rem; color: #6c757d; font-style: italic; }
"""


def select_name(title, items, value="", allow_new=True, new_name_regex=None, new_name_hint=None):
    """Ask the user to pick a name from a list, such as a global variable, a procedure or a device.

    items: dicts with "name", and optionally "detail" (shown muted beside the name) and "group" (items are shown
    under a header per group, in the order the groups first appear). The text box above the list filters it; clicking
    a row copies its name to the box, and double-clicking or Enter picks it. With allow_new, any text in the box is
    accepted, and new_name_regex (a regex string or compiled pattern) checks a name that is not in the list; otherwise
    only a listed name is. Returns a Future: the name, or None if canceled.

    The list has the class pyri-dialog-select-list and its rows pyri-dialog-select-item (with data-name)."""
    import re

    fut = asyncio.get_event_loop().create_future()
    items = [i if isinstance(i, dict) else {"name": str(i)} for i in (items or [])]
    names = {i["name"] for i in items}
    if isinstance(new_name_regex, str):
        new_name_regex = re.compile(new_name_regex)

    backdrop = js.document.createElement("div")
    backdrop.className = "pyri-dialog-backdrop"
    style = js.document.createElement("style")
    style.textContent = _STYLE + _SELECT_STYLE
    backdrop.appendChild(style)
    dialog = js.document.createElement("div")
    dialog.className = "pyri-dialog pyri-dialog-select"
    dialog.setAttribute("role", "dialog")
    dialog.setAttribute("aria-modal", "true")
    dialog.style.minWidth = "30rem"
    msg = js.document.createElement("div")
    msg.className = "pyri-dialog-message"
    msg.textContent = str(title)
    dialog.appendChild(msg)

    text_input = js.document.createElement("input")
    text_input.type = "text"
    text_input.className = "form-control pyri-dialog-input"
    text_input.value = value or ""
    text_input.placeholder = "Type to filter" + (" or enter a new name" if allow_new else "")
    text_input.setAttribute("aria-label", str(title))
    text_input.setAttribute("autocomplete", "off")
    dialog.appendChild(text_input)

    err = js.document.createElement("div")
    err.className = "pyri-dialog-error"
    err.setAttribute("role", "alert")
    err.style.display = "none"
    dialog.appendChild(err)

    listbox = js.document.createElement("div")
    listbox.className = "pyri-dialog-select-list"
    listbox.setAttribute("role", "listbox")
    dialog.appendChild(listbox)

    buttons = js.document.createElement("div")
    buttons.className = "pyri-dialog-buttons"
    ok = _button("OK", "pyri-dialog-ok", "primary")
    cancel = _button("Cancel", "pyri-dialog-cancel", "secondary")
    buttons.appendChild(cancel)
    buttons.appendChild(ok)
    dialog.appendChild(buttons)
    backdrop.appendChild(dialog)

    proxies = []
    rows = []  # (name, element) of the rows shown, in order

    def proxy(fn):
        p = create_proxy(fn)
        proxies.append(p)
        return p

    def close(result):
        if fut.done():
            return
        backdrop.remove()
        for p in proxies:
            p.destroy()
        fut.set_result(result)

    def show_error(text):
        err.textContent = text or ""
        err.style.display = "block" if text else "none"

    def set_active(name):
        for n, el in rows:
            if n == name:
                el.classList.add("active")
                el.setAttribute("aria-selected", "true")
                el.scrollIntoView(js.Object.fromEntries([["block", "nearest"]]))
            else:
                el.classList.remove("active")
                el.setAttribute("aria-selected", "false")

    def active_name():
        for n, el in rows:
            if el.classList.contains("active"):
                return n
        return None

    def on_ok(evt=None):
        name = str(text_input.value).strip()
        if not name:
            name = active_name() or ""
        if not name:
            show_error("Select or enter a name")
            return
        if name not in names:
            if not allow_new:
                show_error(f"'{name}' is not in the list")
                return
            if new_name_regex is not None and not new_name_regex.match(name):
                show_error(new_name_hint or f"'{name}' is not a valid name")
                return
        close(name)

    def on_cancel(evt=None):
        close(None)

    def make_row(item):
        name = item["name"]
        row = js.document.createElement("div")
        row.className = "pyri-dialog-select-item"
        row.setAttribute("role", "option")
        row.setAttribute("data-name", name)
        n = js.document.createElement("span")
        n.className = "pyri-dialog-select-name"
        n.textContent = name
        row.appendChild(n)
        if item.get("detail"):
            d = js.document.createElement("span")
            d.className = "pyri-dialog-select-detail"
            d.textContent = str(item["detail"])
            d.title = str(item["detail"])
            row.appendChild(d)

        def on_click(evt, name=name):
            text_input.value = name
            show_error(None)
            set_active(name)

        def on_dblclick(evt, name=name):
            text_input.value = name
            on_ok()

        row.addEventListener("click", proxy(on_click))
        row.addEventListener("dblclick", proxy(on_dblclick))
        return row

    row_elements = {}

    def render(filter_text=""):
        f = filter_text.strip().lower()
        while listbox.firstChild:
            listbox.removeChild(listbox.firstChild)
        rows.clear()
        current_group = object()
        for item in items:
            if f and f not in item["name"].lower():
                continue
            group = item.get("group")
            if group != current_group:
                current_group = group
                if group:
                    g = js.document.createElement("div")
                    g.className = "pyri-dialog-select-group"
                    g.textContent = str(group)
                    listbox.appendChild(g)
            el = row_elements.get(item["name"])
            if el is None:
                el = make_row(item)
                row_elements[item["name"]] = el
            listbox.appendChild(el)
            rows.append((item["name"], el))
        if not rows:
            e = js.document.createElement("div")
            e.className = "pyri-dialog-select-empty"
            e.textContent = "No match; OK uses the name typed" if allow_new and f else "Nothing to show"
            listbox.appendChild(e)
        exact = str(text_input.value).strip()
        if any(n == exact for n, _ in rows):
            set_active(exact)
        elif rows and f and not allow_new:
            set_active(rows[0][0])  # with allow_new the typed text may be a new name, so nothing is preselected
        else:
            set_active(None)

    # Rows are shown under their group even if the groups are interleaved in items
    group_order = []
    for i in items:
        if i.get("group") not in group_order:
            group_order.append(i.get("group"))
    items.sort(key=lambda i: group_order.index(i.get("group")))

    def on_input(evt):
        show_error(None)
        render(str(text_input.value))

    def on_key(evt):
        if evt.key == "Enter":
            evt.preventDefault()
            typed = str(text_input.value).strip()
            act = active_name()
            if act and typed != act and typed not in names:
                text_input.value = act  # Enter picks the highlighted row when the typed text is only a filter
            on_ok()
        elif evt.key == "Escape":
            evt.preventDefault()
            on_cancel()
        elif evt.key in ("ArrowDown", "ArrowUp") and rows:
            evt.preventDefault()
            order = [n for n, _ in rows]
            act = active_name()
            i = order.index(act) if act in order else -1
            i = min(i + 1, len(order) - 1) if evt.key == "ArrowDown" else max(i - 1, 0)
            set_active(order[i])

    _keep_focus(backdrop, proxies)
    text_input.addEventListener("input", proxy(on_input))
    dialog.addEventListener("keydown", proxy(on_key))
    ok.addEventListener("click", proxy(on_ok))
    cancel.addEventListener("click", proxy(on_cancel))

    js.document.body.appendChild(backdrop)
    render("")
    if value in names:
        set_active(value)
    text_input.focus()
    text_input.select()
    return fut
