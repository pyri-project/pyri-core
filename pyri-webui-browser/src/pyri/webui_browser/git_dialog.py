"""The Git dialog of the Globals page: database snapshots in git, through the variable storage service.

The variable storage service keeps a git working copy and does the git work, through its objref "git" (a
tech.pyri.git.DatabaseGit: snapshot, getf_history, import_commit, and the settings, with a write-only token). The dialog has three tabs:

- Snapshot: a message, then Commit and push (or Commit, without a remote).
- History: the branch's commits; Import... shows what importing a commit would change (a dry run), with a checkbox
  for each entry, then imports the checked ones.
- Settings: the remote URL, branch, author, and the access token (never shown: it can only be replaced or removed).

Like the dialogs of .dialogs, it is drawn in the page (no window.alert or window.prompt). Elements have pyri-git-*
classes, for tests.
"""

import asyncio
import traceback

from pyodide.ffi import create_proxy
from RobotRaconteur.Client import RRN

import js

from . import dialogs

# Git operations fetch and push: they can take a while
GIT_TIMEOUT = 600
TOO_OLD = "The variable storage service is too old for snapshots in git: update PyRI"

_STYLE = """
.pyri-git-dialog { min-width: min(46rem, 90vw); width: min(60rem, 92vw); }
.pyri-git-tabs { display: flex; gap: 0.25rem; border-bottom: 1px solid #dee2e6; margin-bottom: 0.75rem; }
.pyri-git-tabs button { border: 1px solid transparent; border-bottom: none; background: none; padding: 0.35rem 0.9rem;
    border-radius: 0.25rem 0.25rem 0 0; color: #007bff; }
.pyri-git-tabs button.active { border-color: #dee2e6; background: #fff; color: #495057; margin-bottom: -1px; }
.pyri-git-body { overflow: auto; min-height: 12rem; max-height: 60vh; }
.pyri-git-status { min-height: 1.5rem; margin: 0.5rem 0; white-space: pre-wrap; }
.pyri-git-status.error { color: #dc3545; }
.pyri-git-row { display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center; margin-bottom: 0.5rem; }
.pyri-git-row label { margin: 0 1rem 0 0; }
.pyri-git-option { display: inline-flex; align-items: center; white-space: nowrap; }
.pyri-git-option label { display: inline; margin: 0; font-weight: 500; }
.pyri-git-settings { display: grid; grid-template-columns: 1fr 1fr; column-gap: 1rem; }
.pyri-git-settings .pyri-git-wide { grid-column: 1 / -1; }
.pyri-git-dialog input[type=checkbox] { width: auto; height: auto; margin: 0 0.4rem 0 0; flex: none;
    vertical-align: middle; }
.pyri-git-table { width: 100%; font-size: 0.9em; border-collapse: collapse; }
.pyri-git-table td, .pyri-git-table th { padding: 0.25rem 0.4rem; border-bottom: 1px solid #eee; vertical-align: top; }
.pyri-git-group { background: #f1f3f5; font-weight: 600; }
.pyri-git-entry-error { color: #dc3545; }
.pyri-git-entry-muted { color: #6c757d; }
.pyri-git-mono { font-family: monospace; }
"""


async def _git(core):
    """The variable storage's objref "git", or None (a service without it)"""
    db = core.device_manager.get_device_subscription("variable_storage").GetDefaultClient()
    if not hasattr(db, "async_get_git"):
        return None
    return await db.async_get_git(None)


def _last_line(e):
    lines = [x for x in str(e).splitlines() if x.strip()]
    return lines[-1] if lines else type(e).__name__


def _el(tag, cls="", text=None, **attrs):
    e = js.document.createElement(tag)
    if cls:
        e.className = cls
    if text is not None:
        e.textContent = str(text)
    for k, v in attrs.items():
        e.setAttribute(k.replace("_", "-"), str(v))
    return e


def _time_text(t):
    try:
        seconds = int((t[0] if getattr(t, "shape", ()) else t)["seconds"])
    except Exception:
        return ""
    return str(js.Date.new(seconds * 1000).toLocaleString())


def _entry_label(e):
    if e.table == "variables":
        return f"{e.device},{e.name}" if e.device else e.path
    return e.name or e.path


def summary_counts(entries):
    counts = {}
    for e in entries:
        counts[e.action] = counts.get(e.action, 0) + 1
    return ", ".join(f"{n} {a}" for a, n in sorted(counts.items())) or "nothing"


class GitDialog:
    def __init__(self, core, git, status):
        self.core = core
        self.git = git
        self.status = status
        self.fut = asyncio.get_event_loop().create_future()
        self.proxies = []
        self.busy = False
        self.settings = None
        # The tab shown, and a counter of the renders: a render that awaits drops its result if another started
        self.tab = None
        self.render = 0

    # --- Building

    def proxy(self, fn):
        p = create_proxy(fn)
        self.proxies.append(p)
        return p

    def on(self, el, event, fn):
        """Listen to an event: fn may be a coroutine function"""

        def handler(evt):
            r = fn(evt)
            if asyncio.iscoroutine(r):
                asyncio.ensure_future(r)

        el.addEventListener(event, self.proxy(handler))

    def button(self, text, cls, variant="secondary"):
        return _el("button", f"btn btn-{variant} btn-sm {cls}", text, type="button")

    def show(self):
        self.backdrop = _el("div", "pyri-dialog-backdrop")
        style = _el("style")
        style.textContent = dialogs._STYLE + _STYLE
        self.backdrop.appendChild(style)
        d = _el("div", "pyri-dialog pyri-git-dialog", role="dialog", aria_modal="true")
        d.appendChild(_el("div", "pyri-dialog-message", "Database snapshots in git"))
        self.tabs = _el("div", "pyri-git-tabs", role="tablist")
        self.tab_buttons = {}
        for name, label in (("snapshot", "Snapshot"), ("history", "History"), ("settings", "Settings")):
            b = _el("button", f"pyri-git-tab pyri-git-tab-{name}", label, type="button", role="tab")
            self.on(b, "click", lambda evt, name=name: self.show_tab(name, force=False))
            self.tabs.appendChild(b)
            self.tab_buttons[name] = b
        d.appendChild(self.tabs)
        self.body = _el("div", "pyri-git-body")
        d.appendChild(self.body)
        self.status_el = _el("div", "pyri-git-status", role="status")
        d.appendChild(self.status_el)
        buttons = _el("div", "pyri-dialog-buttons")
        close = self.button("Close", "pyri-dialog-cancel pyri-git-close")
        self.on(close, "click", lambda evt: self.close())
        buttons.appendChild(close)
        d.appendChild(buttons)

        def on_key(evt):
            if evt.key == "Escape" and not self.busy:
                evt.preventDefault()
                self.close()

        d.addEventListener("keydown", self.proxy(on_key))
        self.backdrop.appendChild(d)
        dialogs._keep_focus(self.backdrop, self.proxies)
        js.document.body.appendChild(self.backdrop)
        return self.fut

    def close(self):
        if self.fut.done() or self.busy:
            return
        self.backdrop.remove()
        for p in self.proxies:
            p.destroy()
        self.proxies = []
        self.fut.set_result(None)

    def clear(self):
        while self.body.firstChild:
            self.body.removeChild(self.body.firstChild)

    def set_status(self, text, error=False):
        self.status_el.textContent = text or ""
        self.status_el.className = "pyri-git-status" + (" error" if error else "")

    def set_busy(self, busy):
        self.busy = busy
        for b in self.backdrop.querySelectorAll("button"):
            b.disabled = busy

    async def run(self, what, coro_fn):
        """Run an operation with the dialog busy; errors go to the status line"""
        self.set_busy(True)
        self.set_status(what)
        try:
            return await coro_fn()
        except Exception as e:
            traceback.print_exc()
            self.set_status(_last_line(e), error=True)
            return None
        finally:
            self.set_busy(False)

    def new_render(self):
        self.render += 1
        return self.render

    def stale(self, render):
        """Another render started since this one (a tab clicked while this one awaited the service)"""
        return render != self.render

    async def show_tab(self, name, force=True):
        """Show tab name. force False (a tab button): nothing if the tab is already shown, so a click doesn't clear
        what was typed"""
        if self.busy or (not force and name == self.tab):
            return
        self.tab = name
        render = self.new_render()
        for n, b in self.tab_buttons.items():
            b.classList.toggle("active", n == name)
            b.setAttribute("aria-selected", "true" if n == name else "false")
        self.clear()
        self.set_status("")
        if name == "snapshot":
            await self.snapshot_tab()
        elif name == "history":
            await self.history_tab(render)
        else:
            await self.settings_tab(render)

    # --- Snapshot

    async def snapshot_tab(self):
        configured = bool(self.status.configured)
        s = self.settings
        if configured and s is not None:
            where = f"Remote: {s.remote_url} ({s.branch or 'main'})" + (", images with git LFS" if s.lfs else "")
        elif configured:
            where = "The snapshot is committed and pushed to the remote"
        else:
            where = "No remote: snapshots are commits on the PyRI computer only (set a remote in Settings)"
        self.body.appendChild(_el("p", "pyri-git-where", where))
        label = _el("label", "", "Message", **{"for": "pyri-git-message"})
        self.body.appendChild(label)
        msg = _el("textarea", "form-control pyri-git-message", id="pyri-git-message", rows="3")
        # Empty: the commit gets the placeholder's message
        msg.setAttribute("placeholder", "PyRI database snapshot")
        self.body.appendChild(msg)
        row = _el("div", "pyri-git-row")
        push = _el("input", "pyri-git-push", type="checkbox", id="pyri-git-push")
        push.checked = configured
        push.disabled = not configured
        row.appendChild(push)
        row.appendChild(_el("label", "", "Push to the remote", **{"for": "pyri-git-push"}))
        self.body.appendChild(row)
        go = self.button("Commit and push" if configured else "Commit", "pyri-git-snapshot", "primary")

        async def do_snapshot(evt):
            async def call():
                return await self.git.async_snapshot(
                    str(msg.value).strip() or "PyRI database snapshot", bool(push.checked), {}, None, GIT_TIMEOUT
                )

            r = await self.run("Exporting the database and committing...", call)
            if r is None:
                return
            files = f"{r.added} added, {r.changed} changed, {r.deleted} deleted file(s)"
            if r.nothing_to_commit:
                text = f"Nothing to commit: the database is the same as {r.commit[:10]}"
            else:
                text = f"Committed {r.commit[:10]} ({files})"
            if r.pushed:
                text += "; pushed"
            for w in r.warnings:
                text += f"\nWarning: {w}"
            self.set_status(text)

        self.on(go, "click", do_snapshot)
        self.body.appendChild(go)

    # --- History

    async def history_tab(self, render):
        top = _el("div", "pyri-git-row")
        refresh = self.button("Refresh", "pyri-git-refresh")
        self.on(refresh, "click", lambda evt: self.show_tab("history"))
        top.appendChild(refresh)
        self.body.appendChild(top)
        commits = await self.run("Reading the history...", lambda: self.git.async_getf_history(50, None, GIT_TIMEOUT))
        if commits is None or self.stale(render):
            return
        self.set_status("" if commits else "No snapshots yet")
        table = _el("table", "pyri-git-table pyri-git-history")
        head = _el("tr")
        for h in ("Time", "Message", "Author", "Entries", ""):
            head.appendChild(_el("th", "", h))
        table.appendChild(head)
        for c in commits:
            tr = _el("tr", "pyri-git-commit", data_commit=c.id)
            tr.appendChild(_el("td", "", _time_text(c.time)))
            msg = _el("td", "", c.message)
            msg.title = c.id
            tr.appendChild(msg)
            tr.appendChild(_el("td", "", c.author))
            tr.appendChild(_el("td", "", c.entries))
            cell = _el("td")
            b = self.button("Import...", "pyri-git-import")
            self.on(b, "click", lambda evt, c=c: self.import_view(c))
            cell.appendChild(b)
            tr.appendChild(cell)
            table.appendChild(tr)
        self.body.appendChild(table)

    async def import_view(self, commit, prune=False, overwrite=True, show_unchanged=False, checked=None):
        """What importing commit would change, with a checkbox per entry"""

        async def plan():
            return await self.git.async_import_commit(commit.id, [], True, prune, True, {}, None, GIT_TIMEOUT)

        # Not a tab of its own: the History tab button goes back to the list
        self.tab = "import"
        render = self.new_render()
        res = await self.run(f"Comparing {commit.id[:10]} with the database...", plan)
        if res is None or self.stale(render):
            return
        self.clear()
        self.body.appendChild(_el("p", "", f"Import from {commit.id[:10]}: {commit.message}"))
        opts = _el("div", "pyri-git-row")
        boxes = {}
        for name, label, value in (
            ("overwrite", "Replace entries that differ", overwrite),
            ("prune", "Delete variables that the snapshot doesn't have", prune),
            ("show-unchanged", "Show unchanged", show_unchanged),
        ):
            b = _el("input", f"pyri-git-{name}", type="checkbox", id=f"pyri-git-{name}")
            b.checked = value
            option = _el("span", "pyri-git-option")
            option.appendChild(b)
            option.appendChild(_el("label", "", label, **{"for": f"pyri-git-{name}"}))
            opts.appendChild(option)
            boxes[name] = b
        self.body.appendChild(opts)

        entry_boxes = []

        def current_checked():
            return {str(b.getAttribute("data-path")) for b, _ in entry_boxes if b.checked}

        def again(evt):
            return self.import_view(
                commit,
                bool(boxes["prune"].checked),
                bool(boxes["overwrite"].checked),
                bool(boxes["show-unchanged"].checked),
                current_checked(),
            )

        self.on(boxes["prune"], "change", again)
        self.on(boxes["show-unchanged"], "change", again)

        table = _el("table", "pyri-git-table pyri-git-plan")
        groups = {}
        for e in res.entries:
            key = (e.table, e.device) if e.table == "variables" else (e.table, "")
            groups.setdefault(key, []).append(e)
        for (tbl, device), entries in sorted(groups.items()):
            shown = [e for e in entries if show_unchanged or e.action != "unchanged"]
            if not shown:
                continue
            gr = _el("tr", "pyri-git-group")
            gcell = _el("td", "", colspan="3")
            gbox = _el("input", "pyri-git-group-check", type="checkbox")
            gcell.appendChild(gbox)
            gcell.appendChild(js.document.createTextNode(" " + (f"{tbl}: {device}" if device else tbl)))
            gr.appendChild(gcell)
            table.appendChild(gr)
            group_boxes = []
            for e in shown:
                tr = _el("tr", "pyri-git-entry")
                cb = _el("input", "pyri-git-entry-check", type="checkbox", data_path=e.path)
                selectable = e.action in ("added", "changed", "deleted")
                cb.disabled = not selectable
                cb.checked = selectable and (checked is None or e.path in checked)
                c0 = _el("td")
                c0.appendChild(cb)
                tr.appendChild(c0)
                tr.appendChild(_el("td", "pyri-git-mono", _entry_label(e)))
                cls = (
                    "pyri-git-entry-error"
                    if e.action == "error"
                    else ("pyri-git-entry-muted" if e.action in ("unchanged", "skipped") else "")
                )
                tr.appendChild(_el("td", cls, e.action + (f": {e.message}" if e.message else "")))
                table.appendChild(tr)
                if selectable:
                    entry_boxes.append((cb, e))
                    group_boxes.append(cb)
            gbox.checked = bool(group_boxes) and all(b.checked for b in group_boxes)
            gbox.disabled = not group_boxes

            def toggle(evt, gbox=gbox, group_boxes=group_boxes):
                for b in group_boxes:
                    b.checked = gbox.checked

            self.on(gbox, "change", toggle)
        self.body.appendChild(table)
        if not entry_boxes:
            self.body.appendChild(_el("p", "pyri-git-entry-muted", "Nothing to import: the database has this snapshot"))

        row = _el("div", "pyri-git-row")
        back = self.button("Back", "pyri-git-back")
        self.on(back, "click", lambda evt: self.show_tab("history"))
        row.appendChild(back)
        go = self.button("Import", "pyri-git-do-import", "primary")
        go.disabled = not entry_boxes

        async def do_import(evt):
            select = sorted(current_checked())
            if not select:
                self.set_status("Check the entries to import", error=True)
                return
            ok = await dialogs.confirm(
                f"Import {len(select)} entr{'y' if len(select) == 1 else 'ies'} from {commit.id[:10]} into the "
                "database?",
                ok_text="Import",
            )
            if not ok:
                return

            async def call():
                return await self.git.async_import_commit(
                    commit.id,
                    select,
                    bool(boxes["overwrite"].checked),
                    bool(boxes["prune"].checked),
                    False,
                    {},
                    None,
                    GIT_TIMEOUT,
                )

            r = await self.run("Importing...", call)
            if r is None:
                return
            if not r.ok:
                errors = [f"{_entry_label(e)}: {e.message}" for e in r.entries if e.action == "error"]
                if errors:
                    self.set_status("Nothing imported:\n" + "\n".join(errors[:10]), error=True)
                else:
                    self.set_status(
                        'Nothing imported: some entries differ from the database. Check "Replace entries that differ"',
                        error=True,
                    )
                return
            chosen = [e for e in r.entries if e.action in ("added", "changed", "deleted")]
            self.set_status(f"Imported: {summary_counts(chosen)}")
            for b, _ in entry_boxes:
                b.disabled = True
            go.disabled = True

        self.on(go, "click", do_import)
        row.appendChild(go)
        self.body.appendChild(row)
        self.set_status(f"{len(entry_boxes)} entr{'y' if len(entry_boxes) == 1 else 'ies'} to import")

    # --- Settings

    async def settings_tab(self, render):
        s = await self.run("Reading the settings...", lambda: self.git.async_getf_settings(None))
        if s is None or self.stale(render):
            return
        self.settings = s
        self.set_status("")
        inputs = {}
        grid = _el("div", "pyri-git-settings")
        self.body.appendChild(grid)
        wide = ("remote_url", "token", "lfs", "include_timestamps")
        for name, label, value, kind, help_text in (
            (
                "remote_url",
                "Remote URL",
                s.remote_url,
                "text",
                "https://github.com/org/repo.git, a folder on the PyRI computer (made on the first snapshot, such as "
                "/media/usb/cell1.git), or empty for none",
            ),
            ("branch", "Branch", s.branch or "main", "text", ""),
            ("token_username", "Token user name", s.token_username, "text", "GitHub and GitLab ignore it"),
            ("author_name", "Author name", s.author_name, "text", "The commits' author"),
            ("author_email", "Author email", s.author_email, "text", ""),
            (
                "token",
                "Access token",
                "",
                "password",
                ("A token is set: type a new one to replace it" if s.has_token else "No token")
                + ". It is kept on the PyRI computer and can't be read back",
            ),
        ):
            f = _el("div", "pyri-dialog-field" + (" pyri-git-wide" if name in wide else ""))
            f.appendChild(_el("label", "", label, **{"for": f"pyri-git-{name}"}))
            inp = _el("input", f"form-control pyri-git-setting-{name}", type=kind, id=f"pyri-git-{name}")
            inp.value = value or ""
            if kind == "password":
                inp.setAttribute("autocomplete", "new-password")
            f.appendChild(inp)
            if help_text:
                f.appendChild(_el("small", "form-text text-muted", help_text))
            grid.appendChild(f)
            inputs[name] = inp
        # How snapshots write the tree
        lfs_found = bool(getattr(self.status, "lfs_found", False))
        checks = {}
        for name, label, value, enabled, help_text in (
            (
                "lfs",
                "Store images with git LFS",
                s.lfs,
                lfs_found or s.lfs,
                "Images and other binary files go to the server's LFS storage, so the repository stays small. The "
                "server must support LFS"
                + ("" if lfs_found else ". git LFS (git-lfs) isn't installed on the PyRI computer"),
            ),
            (
                "include_timestamps",
                "Include timestamps",
                s.include_timestamps,
                True,
                "Write when and by whom each variable was last changed into its files. Off: git's history records "
                "it, a value change touches only the value's file, and Import gets the times back from the history",
            ),
        ):
            f = _el("div", "pyri-dialog-field pyri-git-wide")
            option = _el("span", "pyri-git-option")
            box = _el("input", f"pyri-git-setting-{name}", type="checkbox", id=f"pyri-git-{name}")
            box.checked = bool(value)
            box.disabled = not enabled
            option.appendChild(box)
            option.appendChild(_el("label", "", label, **{"for": f"pyri-git-{name}"}))
            f.appendChild(option)
            f.appendChild(_el("small", "form-text text-muted", help_text))
            grid.appendChild(f)
            checks[name] = box
        row = _el("div", "pyri-git-row")
        save = self.button("Save", "pyri-git-save-settings", "primary")
        clear = self.button("Remove token", "pyri-git-clear-token")
        clear.disabled = not s.has_token

        async def do_save(evt):
            async def call():
                n = RRN.NewStructure("tech.pyri.git.DatabaseGitSettings", self.git)
                for k in ("remote_url", "branch", "author_name", "author_email", "token_username"):
                    setattr(n, k, str(inputs[k].value).strip())
                n.has_token = False
                n.lfs = bool(checks["lfs"].checked)
                n.include_timestamps = bool(checks["include_timestamps"].checked)
                n.extended = {}
                await self.git.async_setf_settings(n, None)
                token = str(inputs["token"].value).strip()
                if token:
                    await self.git.async_setf_token(token, None)
                self.status = await self.git.async_getf_status(None)
                return True

            if await self.run("Saving...", call):
                inputs["token"].value = ""
                await self.show_tab("settings")
                self.set_status("Saved")

        async def do_clear(evt):
            async def call():
                await self.git.async_clear_token(None)
                return True

            if await self.run("Removing the token...", call):
                await self.show_tab("settings")
                self.set_status("The token was removed")

        self.on(save, "click", do_save)
        self.on(clear, "click", do_clear)
        row.appendChild(save)
        row.appendChild(clear)
        self.body.appendChild(row)


async def git_status(core):
    """The service's DatabaseGitStatus, or None (no service, or a service without git functions)"""
    try:
        git = await _git(core)
        return None if git is None else await git.async_getf_status(None)
    except Exception:
        return None


async def git_dialog(core):
    """Show the Git dialog. It opens on Settings when no remote is set"""
    try:
        git = await _git(core)
        if git is None:
            await dialogs.alert(TOO_OLD)
            return
        status = await git.async_getf_status(None)
        if not status.enabled or not status.git_found:
            await dialogs.alert(status.message or "Snapshots in git aren't available")
            return
        d = GitDialog(core, git, status)
        fut = d.show()
        try:
            d.settings = await git.async_getf_settings(None)
        except Exception:
            pass
        if d.tab is None:
            await d.show_tab("snapshot" if status.configured else "settings")
        await fut
    except Exception as e:
        traceback.print_exc()
        await dialogs.alert(f"Git: {_last_line(e)}")
