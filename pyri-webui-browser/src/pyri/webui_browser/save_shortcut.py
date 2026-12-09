"""Ctrl+S (Cmd+S on macOS) for the editor panels

The browser's own Ctrl+S opens its "Save page as" dialog. A panel that edits something, such as a procedure or the
main program, takes the key while the focus is inside it and saves its own content instead."""

import traceback

from pyodide.ffi import create_proxy


def is_save_shortcut(evt) -> bool:
    """True for a Ctrl+S or Cmd+S keydown event, without Alt or Shift"""
    try:
        return (
            bool(evt.ctrlKey or evt.metaKey)
            and not evt.altKey
            and not evt.shiftKey
            and str(evt.key or "").lower() == "s"
        )
    except Exception:
        return False


class SaveShortcut:
    """Listens for Ctrl+S on one event target, a window or an element, and calls ``on_save``

    ``on_save`` is a coroutine function with no arguments, started with ``component.core.create_task``. The browser's default
    action is always prevented, also for a held key, but a held key saves only once. Listens in the capture phase,
    so an editor inside the target, such as Monaco, can't swallow the key first. Call ``attach`` again when the
    target changes, for example when an iframe reloads, and ``detach`` before the panel is destroyed."""

    def __init__(self, component, on_save):
        self._component = component
        self._on_save = on_save
        self._target = None
        self._proxy = create_proxy(self._on_keydown)

    def _on_keydown(self, evt):
        if not is_save_shortcut(evt):
            return
        evt.preventDefault()
        evt.stopPropagation()
        if evt.repeat:
            return
        try:
            self._component.core.create_task(self._on_save())
        except Exception:
            traceback.print_exc()

    def attach(self, target):
        self.detach()
        target.addEventListener("keydown", self._proxy, True)
        self._target = target

    def detach(self):
        if self._target is None:
            return
        try:
            self._target.removeEventListener("keydown", self._proxy, True)
        except Exception:
            # The target may be gone, such as the window of a reloaded iframe
            pass
        self._target = None

    def destroy(self):
        self.detach()
        if self._proxy is not None:
            self._proxy.destroy()
            self._proxy = None
