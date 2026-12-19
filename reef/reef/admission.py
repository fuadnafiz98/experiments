"""Per-namespace and process-wide query admission for one app instance."""

import time
from contextlib import contextmanager
from threading import Condition

from .config import env_int

LIMIT = 16
# How long a query waits for its namespace's slots before QueryBusy (HTTP 429).
ADMISSION_TIMEOUT_SECONDS = 0.8


class QueryBusy(Exception):
    """No query slot became free in time (HTTP 429)."""


def is_knn(query):
    """Whether a query part ranks by exact kNN."""
    rank = query.get("rank_by") if isinstance(query, dict) else None
    return isinstance(rank, (list, tuple)) and len(rank) == 3 and rank[1] == "kNN"


def slots(body):
    """Return the namespace slots a query reserves, capped at the whole budget.

    A valid multi-query of 9 to 16 kNN subqueries costs more than LIMIT; it takes the
    whole namespace budget instead of being rejected outright.
    """
    queries = body.get("queries")
    if isinstance(queries, list):
        return min(LIMIT, max(1, sum(1 + is_knn(query) for query in queries)))
    return 1 + is_knn(body)


class QueryGate:
    """Per-namespace bound on concurrent query slots."""

    def __init__(self, timeout=ADMISSION_TIMEOUT_SECONDS):
        self.timeout = timeout
        self._active = {}
        self._changed = Condition()

    @contextmanager
    def admit(self, name, *, pinned=False, weight=1):
        """Hold `weight` slots of the namespace while the block runs, or raise QueryBusy after the timeout."""
        if not 1 <= weight <= LIMIT:
            raise ValueError(f"Query requires more than {LIMIT} slots")
        if pinned:
            yield
            return
        with self._changed:
            available = self._changed.wait_for(
                lambda: self._active.get(name, 0) + weight <= LIMIT, self.timeout
            )
            if not available:
                raise QueryBusy("Namespace query concurrency limit reached")
            self._active[name] = self._active.get(name, 0) + weight
        try:
            yield
        finally:
            with self._changed:
                self._active[name] -= weight
                if self._active[name] == 0:
                    del self._active[name]
                self._changed.notify_all()


DEFAULT_MAX_EXECUTING = 8
DEFAULT_MAX_WAITING = 16


def env_count(variable, default, minimum=1):
    """Positive integer setting; alias of config.env_int kept for api.py."""
    return env_int(variable, default, minimum)


class QueryLimit:
    """Process-wide cap on executing queries and on request threads waiting to execute.

    A request first takes a ticket (executing + waiting is bounded, so queries can never
    occupy more than ``executing + waiting`` worker threads), then passes the per-namespace
    QueryGate, then waits for one of the ``executing`` slots until the shared deadline.
    """

    def __init__(self, executing=DEFAULT_MAX_EXECUTING, waiting=DEFAULT_MAX_WAITING):
        if executing < 1 or waiting < 0:
            raise ValueError("Invalid query limits")
        self.executing = executing
        self.waiting = waiting
        self._tickets = 0
        self._running = 0
        self._changed = Condition()

    @classmethod
    def from_env(cls):
        """Build the limit from REEF_MAX_CONCURRENT_QUERIES and REEF_MAX_QUEUED_QUERIES."""
        return cls(
            env_int("REEF_MAX_CONCURRENT_QUERIES", DEFAULT_MAX_EXECUTING, minimum=1),
            env_int("REEF_MAX_QUEUED_QUERIES", DEFAULT_MAX_WAITING, minimum=0),
        )

    def stats(self):
        """Return the current number of ticket holders and executing queries."""
        with self._changed:
            return {"tickets": self._tickets, "executing": self._running}

    @contextmanager
    def ticket(self):
        """Hold one of the bounded places in the query path, or raise QueryBusy at once."""
        with self._changed:
            if self._tickets >= self.executing + self.waiting:
                raise QueryBusy("Server query concurrency limit reached")
            self._tickets += 1
        try:
            yield
        finally:
            with self._changed:
                self._tickets -= 1

    @contextmanager
    def execute(self, deadline):
        """Wait until ``deadline`` (a monotonic time) for an executing slot."""
        with self._changed:
            available = self._changed.wait_for(
                lambda: self._running < self.executing, max(0.0, deadline - time.monotonic())
            )
            if not available:
                raise QueryBusy("Server query concurrency limit reached")
            self._running += 1
        try:
            yield
        finally:
            with self._changed:
                self._running -= 1
                self._changed.notify_all()
