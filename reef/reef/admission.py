"""Per-namespace query admission for one app instance."""

from contextlib import contextmanager
from threading import Condition

LIMIT = 16


class QueryBusy(Exception):
    pass


def slots(body):
    def weight(query):
        rank = query.get("rank_by") if isinstance(query, dict) else None
        return 2 if isinstance(rank, (list, tuple)) and len(rank) == 3 and rank[1] == "kNN" else 1

    queries = body.get("queries")
    return max(1, sum(map(weight, queries))) if isinstance(queries, list) else weight(body)


class QueryGate:
    def __init__(self, timeout=0.8):
        self.timeout = timeout
        self._active = {}
        self._changed = Condition()

    @contextmanager
    def admit(self, name, *, pinned=False, weight=1):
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
