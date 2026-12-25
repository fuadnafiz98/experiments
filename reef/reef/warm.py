"""One background thread that prepares namespaces for queries after a cache warm hint.

A run loads the vector columns that queries scan into vector_cache.py, and reads the parts of the
index that queries start from, so that the operating system keeps them in memory. It reads no
document and changes no data.
"""

import logging
import math
import threading
import time
from collections import deque

from . import index, metrics, vector_cache
from .ann import exact_planned
from .deadline import (
    QueryCancelled,
    check,
    client_event,
    client_left,
    interruptible,
    until_client_leaves,
    watch,
)
from .index_meta import columns
from .source import IndexedSource
from .store import Missing

logger = logging.getLogger(__name__)

# Tables whose rows of a namespace are read, in primary key order. SQLite would count the rows of most
# of them in a smaller index that few queries use, so the statement names the primary key.
TABLES = ("docs", "attrs", "ordered", "postings", "text_lengths")
TOUCH = "SELECT count(*) FROM {table} INDEXED BY sqlite_autoindex_{table}_1 WHERE name=?"
# A namespace is not warmed again for hints that arrive this soon after its last run.
REPEAT_SECONDS = 5.0
# Between two steps, a run waits up to this long for queries that wait for a slot.
PATIENCE_SECONDS = 1.0
PATIENCE_INTERVAL_SECONDS = 0.01


def _load_column(source, name):
    """Load a vector column into the cache if queries scan it; others are read cluster by cluster."""
    column = columns(source.info["schema"], source.info["metric"]).get(name)
    if column is not None and exact_planned(source.db, source.name, name):
        vector_cache.load(source, name, column.dims)


def _touch(source, table):
    """Read the rows of the namespace in one of TABLES."""
    source.db.execute(TOUCH.format(table=table), (source.name,)).fetchone()


class Warmer:
    """Warms the namespaces it was given hints for, one at a time, in the order of the hints."""

    def __init__(self, store):
        self.store = store
        self._changed = threading.Condition()
        self._stop = threading.Event()
        self._waiting = deque()
        # {namespace: time until which its hints are ignored}, without end while it waits or runs.
        self._ignored = {}
        self._thread = None

    def start(self):
        """Start the thread unless it runs."""
        if self._thread is None:
            # An event of its own, so that a thread that stop() abandoned still ends.
            self._stop = threading.Event()
            self._thread = threading.Thread(
                target=self._run, args=(self._stop,), name="reef-warm", daemon=True
            )
            self._thread.start()

    def stop(self, timeout):
        """Interrupt the current run and wait up to `timeout` seconds for the thread to end."""
        client_left(self._stop)
        with self._changed:
            self._changed.notify_all()
        if self._thread is not None:
            self._thread.join(timeout)
            if self._thread.is_alive():
                logger.warning("cache warming still running after %.1f s; abandoning it", timeout)
            self._thread = None

    def hint(self, name):
        """Queue a namespace unless it is waiting, being warmed, or was warmed just now."""
        with self._changed:
            if self._ignored.get(name, 0.0) <= time.monotonic():
                self._ignored[name] = math.inf
                self._waiting.append(name)
                self._changed.notify_all()

    def wait_idle(self, timeout=None):
        """Block until no namespace waits or is being warmed; return whether that is so."""
        with self._changed:
            return self._changed.wait_for(lambda: math.inf not in self._ignored.values(), timeout)

    def gauges(self):
        """(name, help, value) of the state shown by /metrics."""
        return [
            ("reef_warm_waiting", "Namespaces waiting to be warmed after a hint", len(self._waiting))
        ]

    def _next(self, stop):
        """Wait for a namespace to warm; None once `stop` is set."""
        with self._changed:
            self._changed.wait_for(lambda: self._waiting or stop.is_set())
            return None if stop.is_set() else self._waiting.popleft()

    def _run(self, stop):
        # A run stops like a query whose client has left.
        client_event.set(stop)
        while (name := self._next(stop)) is not None:
            metrics.inc("reef_warm_runs_total")
            try:
                with until_client_leaves():
                    self._warm(name)
            except (Missing, QueryCancelled):
                pass  # The namespace was deleted after the hint, or the application stops.
            except Exception:
                metrics.inc("reef_warm_failures_total")
                logger.exception("warming namespace %s failed", name)
            finally:
                now = time.monotonic()
                with self._changed:
                    self._ignored = {one: end for one, end in self._ignored.items() if end > now}
                    self._ignored[name] = now + REPEAT_SECONDS
                    self._changed.notify_all()

    def _warm(self, name):
        """Warm a namespace in steps with a snapshot each, so that none holds back a checkpoint for long."""
        with self.store.transaction() as db:
            info = self.store.info(db, name)
            if not index.indexed(db, info):
                return
        steps = [(_load_column, column) for column in columns(info["schema"], info["metric"])]
        steps += [(_touch, table) for table in TABLES]
        for step, target in steps:
            self._make_way()
            with interruptible(), self.store.transaction() as db, watch(db):
                step(IndexedSource(self.store, db, self.store.info(db, name)), target)

    def _make_way(self):
        """Wait while queries wait for a slot, up to PATIENCE_SECONDS."""
        end = time.monotonic() + PATIENCE_SECONDS
        while time.monotonic() < end:
            check()
            stats = self.store.query_limit.stats()
            if stats["tickets"] <= stats["executing"]:
                return
            self._stop.wait(PATIENCE_INTERVAL_SECONDS)
