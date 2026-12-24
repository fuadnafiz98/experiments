"""Per-namespace and process-wide query admission for one app instance."""

import random
import time
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Condition

from .config import env_int

LIMIT = 16
# How long a query waits for its namespace's slots before QueryBusy (HTTP 429).
ADMISSION_TIMEOUT_SECONDS = 0.8
# Refused clients are told to wait this much longer, at random, so they do not return together.
RETRY_SPREAD_MS = 400

# Seconds the current request waited at its QueryGate. They extend its wait for an executing slot:
# otherwise a request that queued behind a larger one would reach QueryLimit with no time left.
_gate_wait = ContextVar("reef_gate_wait", default=0.0)


class QueryBusy(Exception):
    """No query slot became free in time (HTTP 429)."""

    def __init__(self, *args):
        super().__init__(*args)
        wait = round(ADMISSION_TIMEOUT_SECONDS * 1000) + random.randint(0, RETRY_SPREAD_MS)
        self.headers = {"Retry-After": "1", "retry-after-ms": str(wait), "x-should-retry": "true"}


def is_knn(query):
    """Whether a query part ranks by exact kNN."""
    rank = query.get("rank_by") if isinstance(query, dict) else None
    return isinstance(rank, (list, tuple)) and len(rank) == 3 and rank[1] == "kNN"


def slots(body):
    """Return the total namespace slots requested by all query parts."""
    queries = body.get("queries")
    if isinstance(queries, list):
        return max(1, sum(1 + is_knn(query) for query in queries))
    return 1 + is_knn(body)


class QueryGate:
    """Per-namespace bound on concurrent query slots, given out in order of arrival.

    A request that does not fit holds back later, smaller ones, for at most its own timeout;
    otherwise they would keep a request for many slots out for as long as they overlap.
    """

    def __init__(self, timeout=ADMISSION_TIMEOUT_SECONDS):
        self.timeout = timeout
        self._active = {}
        # {namespace: deque of waiting requests, first come first}; no entry when none wait.
        self._waiting = {}
        self._changed = Condition()

    @contextmanager
    def admit(self, name, *, pinned=False, weight=1):
        """Hold `weight` slots of the namespace while the block runs, or raise QueryBusy after the timeout."""
        if not 1 <= weight <= LIMIT:
            raise ValueError(
                f"Query requires more than {LIMIT} slots: "
                f"a request can hold at most {LIMIT} queries, and a kNN query counts twice"
            )
        if pinned:
            yield
            return
        waited = 0.0
        with self._changed:
            if name in self._waiting or not self._fits(name, weight):
                arrived = time.monotonic()
                if not self.timeout or not self._wait_for_turn(name, weight):
                    raise QueryBusy("Namespace query concurrency limit reached")
                waited = time.monotonic() - arrived
            self._active[name] = self._active.get(name, 0) + weight
        token = _gate_wait.set(waited)
        try:
            yield
        finally:
            _gate_wait.reset(token)
            with self._changed:
                self._active[name] -= weight
                if self._active[name] == 0:
                    del self._active[name]
                self._changed.notify_all()

    def _fits(self, name, weight):
        """Whether `weight` slots of the namespace are free."""
        return self._active.get(name, 0) + weight <= LIMIT

    def _wait_for_turn(self, name, weight):
        """Queue until the request is first and fits; return False when it did not within the timeout."""
        queue = self._waiting.setdefault(name, deque())
        place = object()
        queue.append(place)
        try:
            return self._changed.wait_for(
                lambda: queue[0] is place and self._fits(name, weight), self.timeout
            )
        finally:
            queue.remove(place)
            if queue:
                self._changed.notify_all()  # The next in line may fit as well.
            else:
                del self._waiting[name]


DEFAULT_MAX_EXECUTING = 8
DEFAULT_MAX_WAITING = 16


def env_count(variable, default, minimum=1):
    """Positive integer setting; alias of config.env_int kept for api.py."""
    return env_int(variable, default, minimum)


class QueryLimit:
    """Process-wide cap on executing queries and on request threads waiting to execute.

    A request first takes a ticket (executing + waiting is bounded, so queries can never
    occupy more than ``executing + waiting`` worker threads), then passes the per-namespace
    QueryGate, then waits for one of the ``executing`` slots until a deadline that does not
    count the wait at the gate.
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
        """Wait for an executing slot until ``deadline`` (a monotonic time) plus the wait at the gate."""
        deadline += _gate_wait.get()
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
