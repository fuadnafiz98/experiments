"""Per-namespace query admission for one app instance."""

from contextlib import contextmanager
from threading import Condition

LIMIT = 16


class QueryBusy(Exception):
    pass


def is_knn(query):
    rank = query.get("rank_by") if isinstance(query, dict) else None
    return isinstance(rank, (list, tuple)) and len(rank) == 3 and rank[1] == "kNN"


def slots(body):
    queries = body.get("queries")
    if isinstance(queries, list):
        return max(1, sum(1 + is_knn(query) for query in queries))
    return 1 + is_knn(body)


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
