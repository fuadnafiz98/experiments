"""Whole vector columns kept in memory between queries, for the exact scan in ann.py.

A cached Column holds the vectors of a column as of one revision of its namespace. A query whose
snapshot is newer reads the keys that changed in between from the log that ivf.py writes, and their
vectors from its own snapshot; both together are the column as the snapshot has it. A query that
finds no usable column reads the vectors from SQLite, and leaves them here for the next one.

An entry is trusted only for the index identity it was read under, which every rebuild and every
copy of a namespace renews, and only if the log goes back to its revision. Every Store has a cache of
its own, because opening a database empties the log (ivf.restart_logs).
"""

from bisect import bisect_left
from collections import OrderedDict
from contextlib import contextmanager
from threading import Lock
from typing import NamedTuple
from weakref import WeakKeyDictionary

import numpy as np

from . import bodies, bulk, ivf
from .attributes import select_keys
from .config import env_int
from .config import index_settings as settings
from .deadline import check
from .ranking import dense_distances

BYTES_VARIABLE = "REEF_VECTOR_CACHE_BYTES"
DEFAULT_BYTES = 512 * 1024 * 1024
# Rows converted to float64 and scored at a time: 2 MB at 512 dimensions, so that the processor's
# cache holds them until they are scored.
SCORE_ROWS = 512
# Rows read by one step of load().
LOAD_ROWS = 2048
# A query that finds more than this share of a column changed stores the column with the changes.
CHANGED_SHARE = 0.02
# Looking a vector up by its key costs about 4x as much as reading it in a scan of the column, so
# with more than this share changed the column is read again.
RELOAD_SHARE = 0.25
# Approximate memory of one key in the list of keys.
KEY_BYTES = 100


class Column(NamedTuple):
    """The vectors of a column at one revision: row i of `matrix` (float32) belongs to `keys[i]`.

    In key order, which is the order in which SQLite returns them. Never changed once stored.
    """

    identity: bytes
    revision: int
    keys: list
    matrix: np.ndarray

    @property
    def size(self):
        """Approximate bytes of memory."""
        return _size(len(self.keys), self.matrix.shape[1])


class State(NamedTuple):
    """What decides whether a cached column applies to a snapshot."""

    identity: bytes
    revision: int
    # The log of changes is complete after this revision.
    floor: int

    def follows(self, column):
        """Whether the snapshot is that of `column`, or a later one that the log leads to."""
        return column.identity == self.identity and self.floor <= column.revision <= self.revision


class View:
    """A column as one snapshot has it: a cached Column and the vectors changed since."""

    def __init__(self, column, changed):
        """`changed` maps changed keys to their vectors, or to None if they have none any more."""
        self.column = column
        # (start, stop, row): the cached rows from start to stop, then that row of `added`, if any.
        self._pieces = []
        added, last = [], 0
        for key in sorted(changed):
            place = bisect_left(column.keys, key)
            row = None
            if changed[key] is not None:
                row = len(added)
                added.append((key, changed[key]))
            self._pieces.append((last, place, row))
            last = place + (place < len(column.keys) and column.keys[place] == key)
        self._pieces.append((last, len(column.keys), None))
        self._added = dict(added)
        dims = column.matrix.shape[1]
        self._matrix = np.array([*self._added.values()], dtype=np.float32).reshape(-1, dims)
        self.keys = column.keys
        if changed:
            self.keys, new = [], [*self._added]
            for start, stop, row in self._pieces:
                self.keys += column.keys[start:stop]
                if row is not None:
                    self.keys.append(new[row])
        self._changed = changed

    def _merged(self, cached, added):
        """The rows of two arrays, one for the cached column and one for the changes, in key order."""
        if not self._changed:
            return cached
        merged = np.empty((len(self.keys), *cached.shape[1:]), dtype=cached.dtype)
        end = 0
        for start, stop, row in self._pieces:
            merged[end : end + stop - start] = cached[start:stop]
            end += stop - start
            if row is not None:
                merged[end] = added[row]
                end += 1
        return merged

    def distances(self, query, metric):
        """The float64 distance of every key, as the query engine computes it from the document."""

        def score(matrix):
            parts = [np.zeros(0)]
            for start in range(0, len(matrix), SCORE_ROWS):
                check()
                rows = matrix[start : start + SCORE_ROWS].astype(np.float64)
                parts.append(dense_distances(rows, query, metric))
            check()
            return np.concatenate(parts)

        return self._merged(score(self.column.matrix), score(self._matrix))

    def vectors(self, keys):
        """{key: float32 vector} of those `keys` that have one."""
        found = {}
        for key in keys:
            if key in self._changed:
                vector = self._changed[key]
            else:
                place = bisect_left(self.column.keys, key)
                present = place < len(self.column.keys) and self.column.keys[place] == key
                vector = self.column.matrix[place] if present else None
            if vector is not None:
                found[key] = vector
        return found

    def stored(self, revision):
        """The Column that a snapshot at `revision` reads."""
        merged = self._merged(self.column.matrix, self._matrix)
        return Column(self.column.identity, revision, self.keys, merged)


class _Cache:
    """The columns of one database, the least recently used first."""

    def __init__(self):
        self._lock = Lock()
        self._columns = OrderedDict()
        # {(namespace, column): bytes} of the pairs that a query is reading or merging now.
        self._busy = {}

    def get(self, place):
        """The Column stored for a (namespace, column) pair, or None."""
        with self._lock:
            if place in self._columns:
                self._columns.move_to_end(place)
            return self._columns.get(place)

    def put(self, place, column, budget):
        """Store a Column unless a later one is there, and drop others until all fit the budget."""
        with self._lock:
            old = self._columns.get(place)
            if old and old.identity == column.identity and old.revision >= column.revision:
                return
            if column.size > budget:
                self._columns.pop(place, None)
                return
            self._columns[place] = column
            self._columns.move_to_end(place)
            used = sum(one.size for one in self._columns.values())
            while used > budget:
                used -= self._columns.popitem(last=False)[1].size

    def used(self):
        """Approximate bytes of memory in use."""
        with self._lock:
            return sum(column.size for column in self._columns.values())

    @contextmanager
    def alone(self, place, size, budget):
        """Yield whether a query may produce a column of `size` bytes; no other produces it meanwhile.

        It may not while another one does, nor when the columns that are being produced would
        together take more than `budget`. So those and the stored ones take at most twice as much.
        """
        with self._lock:
            free = place not in self._busy and sum(self._busy.values()) + size <= budget
            if free:
                self._busy[place] = size
        try:
            yield free
        finally:
            if free:
                with self._lock:
                    del self._busy[place]


_caches = WeakKeyDictionary()
_caches_lock = Lock()


def _of(store):
    with _caches_lock:
        return _caches.setdefault(store, _Cache())


def used(store):
    """Approximate bytes that the cached columns of a store take."""
    return _of(store).used()


def budget():
    """Most bytes of cached columns per database (REEF_VECTOR_CACHE_BYTES; 0 turns the cache off)."""
    return env_int(BYTES_VARIABLE, DEFAULT_BYTES)


def _size(rows, dims):
    return rows * (4 * dims + KEY_BYTES)


def _state(source, name):
    """The State of a vector column in the snapshot of an IndexedSource, or None for no caching."""
    if "vector-cache" in settings.disabled or not source.covered or not budget():
        return None
    if source.store.read_only or source.db.total_changes:
        # A read-only store may lack the log. What a transaction changed itself may be rolled back,
        # and another one could then reach the same revision with other vectors.
        return None
    row = source.db.execute(
        """SELECT identity,rev,(SELECT rev FROM vector_change_floor AS floor
            WHERE floor.name=index_meta.name AND floor.col=?)
        FROM index_meta JOIN namespace_sizes USING(name) WHERE name=?""",
        (name, source.name),
    ).fetchone()
    return row and State(row[0], row[1], row[2] or 0)


def view(source, name):
    """The View of a vector column for the snapshot of an IndexedSource, or None if none is cached."""
    state = _state(source, name)
    if state is None:
        return None
    cache, place = _of(source.store), (source.name, name)
    column = cache.get(place)
    if column is None or not state.follows(column):
        return None
    if column.revision == state.revision:
        return View(column, {})
    most = int(RELOAD_SHARE * len(column.keys)) + 1
    logged = """(SELECT DISTINCT key FROM vector_changes
        WHERE name=? AND col=? AND rev>? AND rev<=?) AS changed WHERE 1"""
    window = source.name, name, column.revision, state.revision
    changed = dict.fromkeys(bulk.keys(source.db, logged, window, limit=most))
    if len(changed) == most:
        return None
    check()
    read = bodies.resolved(source.db, "key,vec")
    for key, blob in select_keys(source.db, read, ivf.VECTORS, (source.name, name), [*changed]):
        changed[key] = bodies.vector(blob, column.matrix.shape[1])
    found = View(column, changed)
    if len(changed) > CHANGED_SHARE * len(column.keys):
        size, most = _size(len(found.keys), column.matrix.shape[1]), budget()
        with cache.alone(place, size, most) as free:
            if free:
                cache.put(place, found.stored(state.revision), budget())
    return found


class _Loading:
    """Collects a column that a query reads batch by batch, in key order."""

    def __init__(self, rows, dims):
        self.keys = []
        self.matrix = np.empty((rows, dims), dtype=np.float32)

    def add(self, keys, matrix):
        """Append the next rows."""
        end = len(self.keys) + len(keys)
        # A mismatch leaves the column incomplete, and loading() does not store it.
        if end <= len(self.matrix):
            self.matrix[len(self.keys) : end] = matrix
        self.keys += keys


@contextmanager
def loading(source, name, dims):
    """Yield a _Loading to fill with the column, stored at the end if it is complete, or None.

    None if the column is not to be cached: it does not fit, also not beside those that other queries
    are reading, another query is reading it, or a later revision of it is there already.
    """
    state, rows = _state(source, name), ivf.stored_count(source.db, source.name, name)
    if state is None or not rows or _size(rows, dims) > budget():
        yield None
        return
    cache, place = _of(source.store), (source.name, name)
    with cache.alone(place, _size(rows, dims), budget()) as free:
        old = cache.get(place)
        if not free or old and old.identity == state.identity and old.revision > state.revision:
            yield None
            return
        collected = _Loading(rows, dims)
        yield collected
        if len(collected.keys) == rows:
            column = Column(state.identity, state.revision, collected.keys, collected.matrix)
            cache.put(place, column, budget())


def load(source, name, dims):
    """Read a vector column into the cache, unless it is there; return whether it is there now.

    For columns that queries scan (ann.exact_planned); others are never read from the cache.
    """
    if view(source, name) is not None:
        return True
    with loading(source, name, dims) as collected:
        if collected is None:
            return False
        rows = source.db.execute(bodies.resolved(source.db, ivf.SCAN), (source.name, name))
        while batch := rows.fetchmany(LOAD_ROWS):
            check()
            collected.add([key for key, _ in batch], ivf._matrix([blob for _, blob in batch], dims))
    return view(source, name) is not None
