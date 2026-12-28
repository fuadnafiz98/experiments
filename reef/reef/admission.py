"""Per-namespace and process-wide query admission for one app instance.

A refused client is told to wait up to RETRY_SPREAD_MS longer, at random, so that clients do not
return together.
"""

import random
import time
from collections import OrderedDict, deque
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Condition

from .config import env_choice, env_int

LIMIT = 16
ADMISSION_TIMEOUT_SECONDS = 0.8
RETRY_SPREAD_MS = 400

_gate_wait = ContextVar("reef_gate_wait", default=0.0)
_ticket = ContextVar("reef_query_ticket", default=None)
asking_key = ContextVar("reef_asking_key", default=None)

NAMESPACE_BUSY = "Namespace query concurrency limit reached"
SERVER_BUSY = "Server query concurrency limit reached"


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
    otherwise they would keep a request for many slots out for as long as they overlap. A request
    that lost its place in the server to another namespace stops waiting here.
    """

    def __init__(self, timeout=ADMISSION_TIMEOUT_SECONDS):
        self.timeout = timeout
        self._active = {}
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
        waited, ticket = 0.0, _ticket.get()
        with self._changed:
            if name in self._waiting or not self._fits(name, weight):
                arrived = time.monotonic()
                if ticket is not None and ticket.lost:
                    raise QueryBusy(SERVER_BUSY)
                if not self.timeout or not self._wait_for_turn(name, weight, ticket):
                    raise QueryBusy(
                        SERVER_BUSY if ticket is not None and ticket.lost else NAMESPACE_BUSY
                    )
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

    def _wait_for_turn(self, name, weight, ticket):
        """Queue until the request is first and fits; return False when it did not within the timeout."""
        queue = self._waiting.setdefault(name, deque())
        place = object()
        queue.append(place)
        if ticket is not None:
            ticket.gate = self

        def lost():
            return ticket is not None and ticket.lost

        try:
            turn = self._changed.wait_for(
                lambda: lost() or (queue[0] is place and self._fits(name, weight)), self.timeout
            )
            return turn and not lost()
        finally:
            if ticket is not None:
                ticket.gate = None
            queue.remove(place)
            if queue:
                self._changed.notify_all()
            else:
                del self._waiting[name]

    def look_again(self):
        """Wake the waiting requests, because one of them has lost its place in the server."""
        with self._changed:
            self._changed.notify_all()


DEFAULT_MAX_EXECUTING = 8
DEFAULT_MAX_WAITING = 16
SHARES = ("namespace", "key", "off")
SHARED_PARTS = 4
RECENT_SECONDS = 1.0


def env_count(variable, default, minimum=1):
    """Positive integer setting; alias of config.env_int kept for api.py."""
    return env_int(variable, default, minimum)


class _Owner:
    """The queries in the server that share places as one: those of a namespace or of a key."""

    def __init__(self):
        self.tickets = []
        self.line = []
        self.running = 0


class _Ticket:
    """The place of one query in the server; `lost` once another owner has taken it."""

    __slots__ = ("owner", "running", "lost", "gate")

    def __init__(self, owner):
        self.owner = owner
        self.running = self.lost = False
        self.gate = None


class QueryLimit:
    """Process-wide cap on executing queries and on request threads waiting to execute.

    A request takes a ticket, passes the QueryGate of its namespace and then waits for an executing
    slot. Tickets bound executing and waiting queries together, and so the worker threads that
    queries occupy. The wait at the gate does not count against the deadline for a slot, since a
    request that queued behind a larger one would otherwise have no time left.

    With `share` "namespace" or "key", the places are shared among the namespaces, or the API keys,
    that have queries in the server. A free executing slot goes to the one that runs the fewest, and
    among equals to the one that started a query least recently; within one the order of arrival
    counts. While another has a query, or had one in the last RECENT_SECONDS, none starts more once
    it holds one of SHARED_PARTS equal parts of the executing slots. The pause between two searches
    of a person would otherwise be enough for a loud one to fill every slot. When every ticket is
    taken, one that holds fewer gets the ticket of the newest query that waits for the one that
    holds the most. One that is alone may use every place. `off` leaves only the order of arrival.

    The share delays a query but refuses none: one whose time to wait is over starts in a place that
    is still free after the query whose turn it is.
    """

    def __init__(self, executing=DEFAULT_MAX_EXECUTING, waiting=DEFAULT_MAX_WAITING, share=SHARES[0]):
        if executing < 1 or waiting < 0:
            raise ValueError("Invalid query limits")
        self.executing = executing
        self.waiting = waiting
        self.share = share
        self._tickets = 0
        self._running = 0
        self._owners = OrderedDict()
        self._left = []
        self._changed = Condition()

    @classmethod
    def from_env(cls):
        """Build the limit from REEF_MAX_CONCURRENT_QUERIES, REEF_MAX_QUEUED_QUERIES and REEF_QUERY_SHARE."""
        return cls(
            env_int("REEF_MAX_CONCURRENT_QUERIES", DEFAULT_MAX_EXECUTING, minimum=1),
            env_int("REEF_MAX_QUEUED_QUERIES", DEFAULT_MAX_WAITING, minimum=0),
            env_choice("REEF_QUERY_SHARE", SHARES, SHARES[0]),
        )

    def stats(self):
        """Return the current number of ticket holders and executing queries."""
        with self._changed:
            return {"tickets": self._tickets, "executing": self._running}

    @contextmanager
    def ticket(self, namespace=None):
        """Hold one of the bounded places in the query path, or raise QueryBusy at once.

        Queries without a namespace, such as those of background operations, share as one.
        """
        name = {"namespace": namespace, "key": asking_key.get(), "off": None}[self.share]
        with self._changed:
            loser = None
            if self._tickets >= self.executing + self.waiting:
                loser = self._loser(name)
                if loser is None:
                    raise QueryBusy(SERVER_BUSY)
                self._take_away(loser)
            ticket = _Ticket(name)
            self._owners.setdefault(name, _Owner()).tickets.append(ticket)
            self._tickets += 1
        if loser is not None and (gate := loser.gate) is not None:
            gate.look_again()
        token = _ticket.set(ticket)
        try:
            yield
        finally:
            _ticket.reset(token)
            with self._changed:
                if not ticket.lost:
                    self._give_back(ticket)

    def _loser(self, name):
        """The waiting ticket that a query of `name` may take: the newest of the owner that holds the most."""
        held = len(self._owners[name].tickets) if name in self._owners else 0
        waiting = [
            (len(owner.tickets), ticket)
            for owner in self._owners.values()
            if (ticket := next((one for one in reversed(owner.tickets) if not one.running), None))
        ]
        most, ticket = max(waiting, key=lambda found: found[0], default=(0, None))
        return ticket if most > held + 1 else None

    def _take_away(self, ticket):
        ticket.lost = True
        line = self._owners[ticket.owner].line
        if ticket in line:
            line.remove(ticket)
        self._give_back(ticket)
        self._changed.notify_all()

    def _give_back(self, ticket):
        self._tickets -= 1
        owner = self._owners[ticket.owner]
        owner.tickets.remove(ticket)
        if not owner.tickets:
            del self._owners[ticket.owner]
            earlier = [one for one in self._left if one[0] != ticket.owner]
            self._left = [*earlier[-1:], (ticket.owner, time.monotonic())]

    def _shares_until(self, name):
        """The first time at which an owner that has a query can count as alone.

        `_left` has the two owners that were the last to have no query left, and when. That is
        enough, since at least one of them is another than `name`.
        """
        if len(self._owners) > 1:
            return time.monotonic() + RECENT_SECONDS
        return max((left + RECENT_SECONDS for other, left in self._left if other != name), default=0.0)

    def _most(self, name):
        """How many queries an owner may run now."""
        if self._shares_until(name) <= time.monotonic():
            return self.executing
        return max(1, self.executing // SHARED_PARTS)

    def _next(self):
        """The waiting ticket that may start now, or None.

        The owners are kept in the order in which they last started a query, so that `min` finds the
        least recent of those that run equally few.
        """
        if self._running >= self.executing:
            return None
        ready = [
            owner
            for name, owner in self._owners.items()
            if owner.line and owner.running < self._most(name)
        ]
        return min(ready, key=lambda owner: owner.running).line[0] if ready else None

    def _wait_for_turn(self, ticket, deadline):
        """Wait in line until the query may start; return False if there is no place for it in time.

        Nobody wakes the waiting queries when an owner begins to count as alone, so none sleeps
        longer than that.
        """
        while not ticket.lost and self._next() is not ticket:
            now = time.monotonic()
            if now >= deadline:
                return self._running + (self._next() is not None) < self.executing
            alone = self._shares_until(ticket.owner)
            self._changed.wait((min(deadline, alone) if alone > now else deadline) - now)
        return not ticket.lost

    @contextmanager
    def execute(self, deadline):
        """Wait for an executing slot until ``deadline`` (a monotonic time) plus the wait at the gate.

        The block has to run inside `ticket`.
        """
        deadline += _gate_wait.get()
        ticket = _ticket.get()
        with self._changed:
            if ticket.lost:
                raise QueryBusy(SERVER_BUSY)
            owner = self._owners[ticket.owner]
            owner.line.append(ticket)
            try:
                if not self._wait_for_turn(ticket, deadline):
                    raise QueryBusy(SERVER_BUSY)
            finally:
                if not ticket.lost:
                    owner.line.remove(ticket)
            ticket.running = True
            owner.running += 1
            self._running += 1
            self._owners.move_to_end(ticket.owner)
            if self._next() is not None:
                self._changed.notify_all()
        try:
            yield
        finally:
            with self._changed:
                ticket.running = False
                owner.running -= 1
                self._running -= 1
                self._changed.notify_all()
