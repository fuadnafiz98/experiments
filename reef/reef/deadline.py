"""When a query stops early: its deadline has passed, or its client has left.

Query entry points open ``query_deadline()``; long row loops call ``check()`` or iterate
through ``checked()``, which raise ``QueryTimeout`` once the deadline has passed. Under
``until_client_leaves()`` they also raise ``QueryCancelled`` once the client of the HTTP
request has disconnected. Code running outside both (writes, maintenance) pays only
context-variable lookups.

A row loop cannot check while SQLite works on one long statement. ``watch(db)`` therefore
registers the connection of a query with a watchdog thread, which interrupts its running
statement, and ``interruptible()`` turns the resulting error into one of the two exceptions.
Only that connection is interrupted: a call to a model provider, or a statement on another
connection, runs to its end and the query stops at the next check.
"""

import itertools
import math
import os
import sqlite3
import threading
import time
import traceback
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

TIMEOUT_VARIABLE = "REEF_QUERY_TIMEOUT_SECONDS"
DEFAULT_TIMEOUT_SECONDS = 30.0
TIMEOUT_MESSAGE = (
    f"Query exceeded the {TIMEOUT_VARIABLE} limit; "
    "see explain_query for whether the query reads every document"
)
# Rows (or calls) between clock reads in hot loops; keeps the overhead negligible.
CHECK_INTERVAL = 16
# An interrupt has no effect between two statements, so the watchdog repeats it at this interval
# until the query has ended.
INTERRUPT_INTERVAL_SECONDS = 0.005

_deadline = ContextVar("reef_query_deadline", default=None)
# Why the current query reads every document, or None as long as it does not.
_scan_reason = ContextVar("reef_scan_reason", default=None)
# The threading.Event that stops the current query when set, or None.
_cancelled = ContextVar("reef_query_cancelled", default=None)
# The threading.Event that AccessMiddleware sets through client_left() when the client of the
# current HTTP request disconnects. Only until_client_leaves() acts on it, so writes always finish.
client_event = ContextVar("reef_client_event", default=None)


class QueryTimeout(Exception):
    """A query ran longer than the configured REEF_QUERY_TIMEOUT_SECONDS."""

    # Response headers. A repeated query would do the same work and time out again.
    headers = {"x-should-retry": "false"}
    # Why the query read every document, or None if it did not.
    reason = None


class QueryCancelled(Exception):
    """The client of a query disconnected before its answer was ready."""


def configured_timeout():
    """Return the query timeout in seconds from the environment; 0 disables it."""
    raw = os.environ.get(TIMEOUT_VARIABLE, "").strip()
    if not raw:
        return DEFAULT_TIMEOUT_SECONDS
    try:
        seconds = float(raw)
    except ValueError:
        raise ValueError(f"{TIMEOUT_VARIABLE} must be a number, got {raw!r}") from None
    if not seconds >= 0 or seconds == float("inf"):
        raise ValueError(f"{TIMEOUT_VARIABLE} must be a finite number of seconds, at least 0")
    return seconds


@contextmanager
def query_deadline(seconds=None):
    """Run the enclosed query under a deadline; a nested deadline never extends an outer one."""
    seconds = configured_timeout() if seconds is None else seconds
    outer = _deadline.get()
    if outer is None:
        _scan_reason.set(None)
    deadline = monotonic() + seconds if seconds else None
    if outer is not None and (deadline is None or outer < deadline):
        deadline = outer
    token = _deadline.set(deadline)
    try:
        yield
        check()
    finally:
        _deadline.reset(token)


@contextmanager
def until_client_leaves():
    """Stop the enclosed query once the client of the current HTTP request has disconnected."""
    token = _cancelled.set(client_event.get())
    try:
        yield
    finally:
        _cancelled.reset(token)


def scanning(reason):
    """Note that the current query reads every document, for the message of a timeout.

    The note outlives query_deadline(), because interruptible() may raise the timeout outside it.
    """
    _scan_reason.set(reason)


def _timed_out():
    reason = _scan_reason.get()
    timeout = QueryTimeout(
        TIMEOUT_MESSAGE if reason is None else f"{TIMEOUT_MESSAGE} (it does: {reason})"
    )
    timeout.reason = reason
    return timeout


def client_left(event):
    """Record that the client of a request disconnected, and stop its query."""
    event.set()
    _watchdog.wake()


def active():
    """Return whether the current context's query can be stopped early."""
    return _deadline.get() is not None or _cancelled.get() is not None


def check():
    """Raise QueryCancelled or QueryTimeout if the current context's query must stop."""
    cancelled = _cancelled.get()
    if cancelled is not None and cancelled.is_set():
        raise QueryCancelled("The client disconnected")
    deadline = _deadline.get()
    if deadline is not None and monotonic() > deadline:
        raise _timed_out()


def checked(items, interval=CHECK_INTERVAL):
    """Yield items, checking the deadline before every ``interval``-th item."""
    if not active():
        yield from items
        return
    for position, item in enumerate(items):
        if position % interval == 0:
            check()
        yield item


def guard(function, interval=CHECK_INTERVAL):
    """Wrap a per-row function so that every ``interval``-th call checks the deadline."""
    if not active():
        return function
    calls = itertools.count()

    def guarded(*args, **kwargs):
        if next(calls) % interval == 0:
            check()
        return function(*args, **kwargs)

    return guarded


class _Watchdog:
    """A thread that interrupts the running statement of each watched query that must stop.

    It sleeps until the earliest deadline. A query that ends earlier does not wake it, so in
    normal traffic it wakes about once per query timeout, not once per query.
    """

    def __init__(self):
        self._changed = threading.Condition(threading.Lock())
        # {token: (connection, time.monotonic() of its deadline, cancellation event or None)}
        self._watched = {}
        # The tokens among them whose connection was interrupted.
        self._interrupted = set()
        self._wakes_at = math.inf
        self._thread = None

    def add(self, db, seconds, cancelled):
        """Watch a connection whose query may run for `seconds`; return the token for remove()."""
        token = object()
        stops_at = time.monotonic() + seconds
        with self._changed:
            self._watched[token] = db, stops_at, cancelled
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="reef-watchdog", daemon=True)
                self._thread.start()
            elif stops_at < self._wakes_at or (cancelled is not None and cancelled.is_set()):
                self._changed.notify()
        return token

    def remove(self, token):
        """Stop watching a connection; it is not interrupted after this returns."""
        with self._changed:
            del self._watched[token]
            self._interrupted.discard(token)

    def interrupted(self, token):
        """Whether a connection was interrupted since add()."""
        with self._changed:
            return token in self._interrupted

    def wake(self):
        """Look at the cancellation events now."""
        with self._changed:
            if self._watched:
                self._changed.notify()

    def _run(self):
        with self._changed:
            while True:
                now = time.monotonic()
                self._wakes_at = math.inf
                for token, (db, stops_at, cancelled) in self._watched.items():
                    if now > stops_at or (cancelled is not None and cancelled.is_set()):
                        # Under the lock, so the connection cannot be removed and closed meanwhile.
                        self._interrupted.add(token)
                        db.interrupt()
                        stops_at = now + INTERRUPT_INTERVAL_SECONDS
                    self._wakes_at = min(self._wakes_at, stops_at)
                self._changed.wait(min(self._wakes_at - now, threading.TIMEOUT_MAX))


_watchdog = _Watchdog()


@contextmanager
def watch(db):
    """Interrupt the statements of `db` once the current context's query must stop.

    Enclose it, and the transaction it runs in, in interruptible(). `db` must serve this query only.
    """
    if not active():
        yield
        return
    deadline = _deadline.get()
    seconds = math.inf if deadline is None else deadline - monotonic()
    token = _watchdog.add(db, seconds, _cancelled.get())
    try:
        yield
    except (sqlite3.OperationalError, QueryTimeout, QueryCancelled) as exc:
        # An interrupted connection refuses every statement, ROLLBACK too, while a cursor is open.
        # Cursors live in the frames of the stopped query; closing them here also keeps its
        # generators from being closed on another thread.
        traceback.clear_frames(exc.__traceback__)
        # SQLite may report an interrupt as another error, such as "vtable constructor failed".
        if isinstance(exc, sqlite3.OperationalError) and _watchdog.interrupted(token):
            check()
            raise _timed_out() from exc
        raise
    finally:
        _watchdog.remove(token)


@contextmanager
def interruptible():
    """Raise QueryCancelled or QueryTimeout instead of the error of an interrupted statement.

    Only the watchdog interrupts connections, so its decision that the time is over stands. Any
    other error of a statement counts as that of an interrupt once the query must stop: SQLite does
    not always report SQLITE_INTERRUPT.
    """
    try:
        yield
    except sqlite3.OperationalError as exc:
        check()
        if getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_INTERRUPT:
            raise _timed_out() from exc
        raise
