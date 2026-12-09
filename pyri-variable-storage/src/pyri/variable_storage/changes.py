"""Change notifications for the variable storage: a journal of changes, and the getf_variable_changes generator.

Every change to a variable is added to a bounded journal in memory. Each getf_variable_changes generator keeps its
own position in the journal, and returns the changes after it that match its filter. A filter is a MongoDB query,
evaluated by mingo in QuickJS (an embedded JavaScript engine, the quickjs-ng package), with the same allowed
operators as robotraconteur_mcp. The JavaScript is in the filter_js directory: mingo (vendored by
tools/update_filter_js.py) and pyri_variable_filter.js.

A client starts a generator, then reads the variables it needs with getf_variable (the value and info together),
then applies the changes Next() returns. A change only names the variable, with its updated_on: the client reads
the variable again if it is newer than the one it has, so a change seen twice is harmless.
"""

import collections
import importlib.resources
import json
import threading
import time

import quickjs
import RobotRaconteur as RR

# Changes kept in the journal. A generator that falls further behind gets complete = false and must reload
MAX_JOURNAL_CHANGES = 10000
# The most changes one Next() returns
MAX_CHANGES_PER_NEXT = 1000
# How long Next() waits for a change before returning an empty list
NEXT_TIMEOUT_SECONDS = 10.0

# Limits for the filter engine, so a filter cannot hang or exhaust the variable storage service
_FILTER_TIME_LIMIT_SECONDS = 1.0
_FILTER_MEMORY_LIMIT_BYTES = 64 * 1024 * 1024

_FILTER_JS = ["mingo.min.js", "pyri_variable_filter.js"]

CHANGE_TYPES = ("added", "value", "info", "deleted", "reset", "configuration", "renamed")


# The largest filter accepted, in characters
MAX_FILTER_LENGTH = 64 * 1024


class VariableFilterError(Exception):
    pass


def check_filter_json(filter_json: str):
    """Check that a filter is a JSON object of a reasonable size, with an error that says where it does not parse"""
    if len(filter_json) > MAX_FILTER_LENGTH:
        raise VariableFilterError(
            f"The filter is too large ({len(filter_json)} characters; at most {MAX_FILTER_LENGTH})"
        )
    try:
        f = json.loads(filter_json)
    except json.JSONDecodeError as e:
        raise VariableFilterError(
            f"The filter is not valid JSON: {e.msg} at line {e.lineno}, column {e.colno}"
        ) from None
    if not isinstance(f, dict):
        raise VariableFilterError('The filter must be a JSON object: a MongoDB query, such as {"device": "procedure"}.')


class VariableChangeFilters:
    """Compiles and tests filters in one QuickJS context. Thread safe."""

    def __init__(self):
        self._lock = threading.Lock()
        self._context = None
        self._next_id = 1

    def _get_context(self):
        # CALL LOCKED!
        if self._context is None:
            ctx = quickjs.Context()
            ctx.set_memory_limit(_FILTER_MEMORY_LIMIT_BYTES)
            for f in _FILTER_JS:
                ctx.eval(importlib.resources.files(__package__).joinpath("filter_js", f).read_text(encoding="utf-8"))
            self._context = ctx
        return self._context

    def _call(self, fn_name, *args):
        # CALL LOCKED!
        ctx = self._get_context()
        ctx.set_time_limit(_FILTER_TIME_LIMIT_SECONDS)
        try:
            return ctx.get(fn_name)(*args)
        except quickjs.JSException as e:
            raise VariableFilterError(str(e).removeprefix("Error: ")) from e
        finally:
            ctx.set_time_limit(-1)

    def compile(self, filter_json: str):
        """Check a filter and return its id, or None for an empty filter, which matches every change"""
        if filter_json is None or len(filter_json.strip()) == 0:
            return None
        check_filter_json(filter_json)
        with self._lock:
            filter_id = self._next_id
            self._next_id += 1
            self._call("pyri_filter_compile", filter_id, filter_json)
            return filter_id

    def query(self, filter_json: str, docs_json):
        """Test documents, given as JSON texts, against a filter used once. Returns a list of booleans. An empty
        filter matches every document"""
        if filter_json is None or len(filter_json.strip()) == 0:
            return [True] * len(docs_json)
        check_filter_json(filter_json)
        with self._lock:
            return json.loads(self._call("pyri_filter_query", filter_json, "[" + ",".join(docs_json) + "]"))

    def test(self, filter_id, docs):
        """Test change documents against a filter. Returns a list of booleans"""
        if filter_id is None:
            return [True] * len(docs)
        if len(docs) == 0:
            return []
        with self._lock:
            return json.loads(self._call("pyri_filter_test", filter_id, json.dumps(docs)))

    def release(self, filter_id):
        if filter_id is None:
            return
        with self._lock:
            if self._context is not None:
                self._call("pyri_filter_release", filter_id)

    def close(self):
        with self._lock:
            self._context = None


def _datetime_doc(dt):
    if dt is None:
        return {"seconds": 0, "nanoseconds": 0}
    return {"seconds": int(dt[0]["seconds"]), "nanoseconds": int(dt[0]["nanoseconds"])}


class _Change:
    __slots__ = (
        "change_number",
        "change_type",
        "uid",
        "device",
        "name",
        "old_name",
        "datatype",
        "tags",
        "updated_on",
        "time",
        "subpath",
        "configuration",
        "updated_by",
        "doc",
    )

    def __init__(
        self,
        change_number,
        change_type,
        device,
        name,
        datatype,
        tags,
        updated_on,
        time,
        subpath="",
        var_doc=None,
        configuration="",
        updated_by=None,
        old_name="",
    ):
        self.change_number = change_number
        self.change_type = change_type
        self.old_name = old_name
        self.device = device
        self.name = name
        self.datatype = datatype
        self.tags = tags
        self.updated_on = updated_on
        self.time = time
        self.subpath = subpath
        self.configuration = configuration
        # The variable's uid comes from its query document; "" for a reset or configuration change
        self.uid = var_doc.get("uid", "") if var_doc is not None else ""
        # The node that made the change: (query document, com.robotraconteur.identifier.Identifier), or None
        self.updated_by = updated_by[1] if updated_by is not None else None
        # The document filters are tested against: the variable's document (the same as for queries), with the
        # change's fields. change_type by name, and times as seconds and nanoseconds
        self.doc = dict(var_doc) if var_doc is not None else {"device": device, "name": name, "datatype": datatype}
        self.doc.update(
            {
                "change_number": change_number,
                "change_type": change_type,
                "device": device,
                "name": name,
                "old_name": old_name,
                "datatype": datatype,
                "tags": tags,
                "updated_on": _datetime_doc(updated_on),
                "time": _datetime_doc(time),
                "subpath": subpath,
                "configuration": configuration,
            }
        )
        if updated_by is not None:
            # The change's writer, which for a deleted variable is not the variable's last updated_by
            self.doc["updated_by"] = updated_by[0]


class VariableChangeJournal:
    """The most recent changes, numbered from 1 each time the service starts. Thread safe."""

    def __init__(self, max_changes=MAX_JOURNAL_CHANGES):
        self._cond = threading.Condition()
        self._changes = collections.deque(maxlen=max_changes)
        self._last_number = 0
        self._closed = False
        self._waiters = set()

    @property
    def last_number(self):
        with self._cond:
            return self._last_number

    @property
    def closed(self):
        with self._cond:
            return self._closed

    def add(self, change_type, device, name, datatype, tags, updated_on, time, subpath=""):
        return self.add_many([(change_type, device, name, datatype, tags, updated_on, time, subpath)])

    def add_many(self, changes):
        """Add changes together, so that a Next sees all of them or none. Each change is (change_type, device, name,
        datatype, tags, updated_on, time[, subpath[, var_doc[, configuration[, updated_by[, old_name]]]]]): var_doc is
        the variable's query document, updated_by the node that made the change, as (query document, Identifier), and
        old_name the old name of a renamed variable. Returns the last change number"""
        if len(changes) == 0:
            return self.last_number
        with self._cond:
            for c in changes:
                change_type, device, name, datatype, tags, updated_on, time = c[:7]
                subpath = c[7] if len(c) > 7 else ""
                var_doc = c[8] if len(c) > 8 else None
                configuration = c[9] if len(c) > 9 else ""
                updated_by = c[10] if len(c) > 10 else None
                old_name = c[11] if len(c) > 11 else ""
                assert change_type in CHANGE_TYPES
                self._last_number += 1
                self._changes.append(
                    _Change(
                        self._last_number,
                        change_type,
                        device,
                        name,
                        datatype,
                        list(tags),
                        updated_on,
                        time,
                        subpath,
                        var_doc,
                        configuration,
                        updated_by,
                        old_name,
                    )
                )
            self._cond.notify_all()
            number = self._last_number
        self._wake_waiters()
        return number

    def add_waiter(self, wake):
        """Call wake() after every change, and on close, until remove_waiter. wake must not block"""
        with self._cond:
            self._waiters.add(wake)

    def remove_waiter(self, wake):
        with self._cond:
            self._waiters.discard(wake)

    def _wake_waiters(self):
        with self._cond:
            waiters = list(self._waiters)
        for wake in waiters:
            wake()

    def notify_all(self):
        with self._cond:
            self._cond.notify_all()

    def close(self):
        with self._cond:
            self._closed = True
            self._cond.notify_all()
        self._wake_waiters()

    def changes_after(self, after):
        """The changes numbered after `after`, without waiting. Returns (missed, changes): missed is True if the
        journal no longer has all of them"""
        with self._cond:
            if self._last_number <= after:
                return False, []
            first = self._changes[0].change_number
            start = max(after + 1 - first, 0)
            return first > after + 1, [self._changes[i] for i in range(start, len(self._changes))]

    def wait_after(self, after, timeout, is_closed):
        """Wait up to timeout for a change numbered after `after`, or for is_closed() or the journal to close"""
        deadline = time.monotonic() + timeout
        with self._cond:
            while not (is_closed() or self._closed or self._last_number > after):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return
                self._cond.wait(remaining)


class VariableChangesGenerator:
    """The getf_variable_changes generator: each Next() returns the changes since the previous one that match the
    filter, waiting up to NEXT_TIMEOUT_SECONDS for one, and otherwise returns an empty list. A reset change is
    always returned, whatever the filter, since the client must reload.

    Robot Raconteur calls AsyncNext for a client, so a waiting client holds no thread: the journal, a node timer,
    and Close or Abort post a check to the node's thread pool. Next, which blocks, is for calls in this process."""

    def __init__(self, node, journal, filters, filter_id, change_list_type, change_type, change_type_codes):
        self._node = node
        self._journal = journal
        self._filters = filters
        self._filter_id = filter_id
        self._change_list_type = change_list_type
        self._change_type = change_type
        self._change_type_codes = change_type_codes
        self._position = journal.last_number
        self._closed = False
        # Held while reading the journal and filtering, which never waits
        self._lock = threading.Lock()
        self._next_lock = threading.Lock()
        # The AsyncNext in progress: [handler, deadline, complete, timer]
        self._pending = None

    def _check(self, complete):
        """CALL LOCKED! Read and filter the new changes, without waiting. Returns (result or None, complete)"""
        if self._closed:
            raise RR.StopIterationException("")
        if self._journal.closed:
            raise RR.OperationAbortedException("The variable storage is shutting down")
        missed, changes = self._journal.changes_after(self._position)
        if missed:
            complete = False
        if len(changes) == 0:
            return (self._make_list(complete, []) if not complete else None), complete
        try:
            matched = self._filters.test(self._filter_id, [c.doc for c in changes])
        except VariableFilterError as e:
            raise RR.OperationFailedException(f"The filter failed: {e}")
        ret = []
        for c, m in zip(changes, matched):
            self._position = c.change_number
            if m or c.change_type in ("reset", "configuration"):
                ret.append(c)
                if len(ret) >= MAX_CHANGES_PER_NEXT:
                    break
        if len(ret) > 0 or not complete:
            return self._make_list(complete, ret), complete
        return None, complete

    def Next(self):
        with self._next_lock:
            deadline = time.monotonic() + NEXT_TIMEOUT_SECONDS
            complete = True
            while True:
                with self._lock:
                    res, complete = self._check(complete)
                if res is not None:
                    return res
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return self._make_list(complete, [])
                self._journal.wait_after(self._position, remaining, lambda: self._closed)

    def AsyncNext(self, handler):
        with self._lock:
            if self._pending is not None:
                busy = True
            else:
                busy = False
                timer = self._node.CreateTimer(NEXT_TIMEOUT_SECONDS, lambda _: self._wake(True), True)
                self._pending = [handler, time.monotonic() + NEXT_TIMEOUT_SECONDS, True, timer]
        if busy:
            self._node.PostToThreadPool(
                lambda: handler(None, RR.InvalidOperationException("Next is already in progress"))
            )
            return
        self._journal.add_waiter(self._wake)
        timer.Start()
        self._wake()

    def _wake(self, timed_out=False):
        self._node.PostToThreadPool(lambda: self._poll(timed_out))

    def _poll(self, timed_out):
        with self._lock:
            pending = self._pending
            if pending is None:
                return
            handler, deadline, complete, timer = pending
            res = None
            err = None
            try:
                res, complete = self._check(complete)
                pending[2] = complete
                if res is None:
                    if not timed_out and time.monotonic() < deadline:
                        return
                    res = self._make_list(complete, [])
            except Exception as e:
                err = e
            self._pending = None
        self._journal.remove_waiter(self._wake)
        timer.TryStop()
        handler(res, err)

    def _make_list(self, complete, changes):
        res = self._change_list_type()
        res.complete = complete
        res.changes = [self._to_rr(c) for c in changes]
        res.extended = {}
        return res

    def _to_rr(self, c):
        res = self._change_type()
        res.change_number = c.change_number
        res.change_type = self._change_type_codes[c.change_type]
        res.uid = c.uid
        res.device = c.device
        res.name = c.name
        res.old_name = c.old_name
        res.datatype = c.datatype
        res.tags = list(c.tags)
        res.updated_on = c.updated_on if c.updated_on is not None else _zero_like(c.time)
        res.time = c.time
        res.subpath = c.subpath
        res.configuration = c.configuration
        res.updated_by = c.updated_by
        res.extended = {}
        return res

    def _close(self):
        with self._lock:
            self._closed = True
            filter_id, self._filter_id = self._filter_id, None
            self._filters.release(filter_id)
            pending = self._pending is not None
        self._journal.notify_all()
        if pending:
            self._wake()

    def Close(self):
        self._close()

    def Abort(self):
        self._close()


def _zero_like(dt):
    z = dt.copy()
    z["seconds"] = 0
    z["nanoseconds"] = 0
    return z
