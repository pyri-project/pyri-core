"""Follow changes to variables in the variable storage, with its getf_variable_changes generator."""

import asyncio
import traceback

from RobotRaconteur.Client import RR


class VariableChangeWatcher:
    """Calls `on_change()` (async) when variables that match `filter` change, and when it starts or reconnects, so
    that a component can reload what it shows. `filter` is a MongoDB query in JSON, as getf_variable_changes takes.

    Changes that arrive while `on_change()` runs are returned by the next Next(), so they are not lost, and changes
    that arrive together cause one call."""

    def __init__(self, core, filter: str, on_change):
        self._core = core
        self._filter = filter
        self._on_change = on_change
        self._stopped = False
        self._gen = None
        self._task = None

    def start(self):
        self._task = self._core.create_task(self._run())

    def stop(self):
        self._stopped = True
        gen, self._gen = self._gen, None
        if gen is not None:
            self._core.create_task(self._close(gen))

    async def _close(self, gen):
        try:
            await gen.AsyncClose(None)
        except Exception:
            pass

    async def _changed(self):
        try:
            await self._on_change()
        except Exception:
            traceback.print_exc()

    async def _run(self):
        while not self._stopped:
            try:
                sub = self._core.device_manager.get_device_subscription("variable_storage")
            except Exception:
                # Right after the page loads, the device manager client may not have its list of devices yet:
                # wait for it, rather than stop following changes for good
                await asyncio.sleep(1)
                continue
            res, db = sub.TryGetDefaultClient()
            if not res:
                await asyncio.sleep(1)
                continue
            if not hasattr(db, "async_getf_variable_changes"):
                # A variable storage service from before change notifications: reload once, then only on request
                await self._changed()
                return
            try:
                self._gen = await db.async_getf_variable_changes(self._filter, None)
            except Exception:
                traceback.print_exc()
                await asyncio.sleep(2)
                continue
            gen = self._gen
            try:
                # Reload now that the generator has started, so no change between the two is missed
                await self._changed()
                while not self._stopped:
                    changes = await gen.AsyncNext(None, None)
                    if self._stopped:
                        break
                    if len(changes.changes) > 0 or not changes.complete:
                        await self._changed()
            except RR.StopIterationException:
                pass
            except Exception:
                if not self._stopped:
                    traceback.print_exc()
                    await asyncio.sleep(2)
            finally:
                if self._gen is gen:
                    self._gen = None
                    await self._close(gen)
