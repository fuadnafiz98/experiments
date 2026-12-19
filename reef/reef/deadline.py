"""Cooperative per-request query deadline.

Query entry points open ``query_deadline()``; long row loops call ``check()`` or iterate
through ``checked()``, which raise ``QueryTimeout`` once the deadline has passed. Code
running outside a deadline (writes, maintenance) pays only a context-variable lookup.
"""

import itertools
import os
import time
from contextlib import contextmanager
from contextvars import ContextVar

TIMEOUT_VARIABLE = "REEF_QUERY_TIMEOUT_SECONDS"
DEFAULT_TIMEOUT_SECONDS = 30.0
# Rows (or calls) between clock reads in hot loops; keeps the overhead negligible.
CHECK_INTERVAL = 16

_deadline = ContextVar("reef_query_deadline", default=None)


class QueryTimeout(Exception):
    """A query ran longer than the configured REEF_QUERY_TIMEOUT_SECONDS."""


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
    deadline = time.monotonic() + seconds if seconds else None
    if outer is not None and (deadline is None or outer < deadline):
        deadline = outer
    token = _deadline.set(deadline)
    try:
        yield
    finally:
        _deadline.reset(token)


def active():
    """Return whether the current context runs under a deadline."""
    return _deadline.get() is not None


def check():
    """Raise QueryTimeout if the current context's deadline has passed."""
    deadline = _deadline.get()
    if deadline is not None and time.monotonic() > deadline:
        raise QueryTimeout(
            f"Query exceeded the {TIMEOUT_VARIABLE} limit; narrow the filters or ranking"
        )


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
