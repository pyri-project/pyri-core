"""Unsaved-change tracking for the editor panels

An editor panel keeps a copy of its content as last loaded or saved, and compares the current content with it after
each change. A modified panel's tab shows "name •", and Run asks "Save first?". Undoing back to the saved content
clears the mark."""

import traceback

from . import dialogs

_UNSET = object()


class ModifiedTracker:
    """Tracks whether a panel's content differs from what was last loaded or saved

    read_current: a function with no arguments that returns the panel's content, as a value that compares with ==,
    such as the procedure text. The panel calls ``mark_saved`` after it loads or saves, and ``update`` after each
    change. Until the first ``mark_saved`` the panel counts as not modified."""

    def __init__(self, component, read_current):
        self._component = component
        self._read_current = read_current
        self._saved = _UNSET
        self._modified = False
        self._panel_id = None

    @property
    def modified(self) -> bool:
        return self._modified

    def mark_saved(self, content=_UNSET):
        """The content was loaded or saved: content, read before the save started, or else the current content"""
        try:
            self._saved = self._read_current() if content is _UNSET else content
        except Exception:
            traceback.print_exc()
            self._saved = _UNSET
        self.update()

    def update(self):
        """Compare the current content with the saved content, and update the tab's mark"""
        modified = False
        if self._saved is not _UNSET:
            try:
                modified = self._read_current() != self._saved
            except Exception:
                traceback.print_exc()
        if modified != self._modified:
            self._modified = modified
            self._show(modified)

    def _show(self, modified):
        core = getattr(self._component, "core", None)
        layout = getattr(core, "layout", None) if core is not None else None
        # An optional layout method: the VS Code layout has none
        set_panel_modified = getattr(layout, "set_panel_modified", None)
        if set_panel_modified is None:
            return
        try:
            if self._panel_id is None:
                self._panel_id = layout.find_panel_id(self._component)
            if self._panel_id is not None:
                set_panel_modified(self._panel_id, modified)
        except Exception:
            traceback.print_exc()

    async def save_first(self, name, save) -> bool:
        """Before Run: if the content is modified, ask "Save first?" and save. save: a coroutine function that
        returns True when it saved. Returns True to go on with Run, False when the user canceled or the save failed."""
        self.update()
        if not self._modified:
            return True
        if not await dialogs.confirm(f"{name} has unsaved changes.\n\nSave first?", ok_text="Yes"):
            return False
        return bool(await save())
