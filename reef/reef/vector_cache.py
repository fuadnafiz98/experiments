"""Whole vector columns kept in memory between queries, for the exact scan in ann.py.

A cached Column holds the vectors of a column as of one revision of its namespace. A query with a
newer snapshot reads the keys that changed since from the log that ivf.py writes, and their vectors
from its own snapshot. An entry is trusted only for the index identity it was read under, which
every rebuild and copy renews, and only if the log goes back to its revision. Every Store has a
cache of its own, because opening a database empties the log (ivf.restart_logs).

A column that was used within IN_USE_SECONDS is not pushed out by another, because two columns that
fit the memory one at a time would then be read from the database again for every search. Only a column
that was searched OFTEN times since the last use of the other one takes its place. The columns of deleted namespaces leave with forget(), or at the latest when their memory is needed.

A search first estimates all distances with one float32 matrix product, which is several times as fast
as the exact arithmetic. Bounds of the rounding error tell which rows can be on the page, and only
those are computed exactly (proofs/FirstPass.lean). ROUNDING_SLACK allows for the rounding of the
query, the norms and the exact arithmetic. Outside USUAL_NORMS a float32 product could overflow, or
lose digits that the bound does not count.

SCORE_ROWS is small enough for the rows to stay in the processor's cache until they are scored.
Looking a vector up by its key costs several times as much as reading it in a scan, hence
RELOAD_SHARE.
"""

import logging
import math
import os
from bisect import bisect_left
from collections import OrderedDict, deque
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cached_property
from threading import Lock
from time import monotonic
from typing import NamedTuple
from weakref import WeakKeyDictionary

import numpy as np

from . import bodies, bulk, ivf
from .attributes import select_keys
from .config import env_int
from .config import index_settings as settings
from .deadline import check
from .ranking import dense_distances

logger = logging.getLogger(__name__)
THREADS_VARIABLES = "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS"
BYTES_VARIABLE = "REEF_VECTOR_CACHE_BYTES"
DEFAULT_BYTES = 512 * 1024 * 1024
SCORE_ROWS = 512
LOAD_ROWS = 2048
CHANGED_SHARE = 0.02
RELOAD_SHARE = 0.25
KEY_BYTES = 110
IN_USE_SECONDS = 120.0
OFTEN = 8
COUNTED_PLACES = 1000
SWEEP_SECONDS = 1.0
PRODUCT_NUMBERS = 4_000_000
LEAST_ESTIMATED = 50_000
RECOUNT_SHARE = 0.25
FLOAT32_ROUNDING = 2.0**-24
FLOAT64_ROUNDING = 2.0**-50
ROUNDING_SLACK = 8
USUAL_NORMS = 1e-25, 1e30


def warn_about_threads():
    """Log a warning if every search may use a thread per processor, as parallel searches then compete."""
    if os.cpu_count() != 1 and not any(map(os.environ.get, THREADS_VARIABLES)):
        logger.warning(
            "%s is not set, so parallel vector searches compete for the processors; set it to 1",
            THREADS_VARIABLES[0],
        )


def _norms(matrix):
    """The length of every row of a float32 matrix."""
    parts = [np.zeros(0)]
    for start in range(0, len(matrix), SCORE_ROWS):
        parts.append(np.linalg.norm(matrix[start : start + SCORE_ROWS].astype(np.float64), axis=1))
    return np.concatenate(parts)


@dataclass(frozen=True, eq=False)
class Column:
    """The vectors of a column at one revision: row i of `matrix` (float32) belongs to `keys[i]`.

    The rows are in key order, as SQLite returns them, and never change once stored.
    """

    identity: bytes
    revision: int
    keys: list
    matrix: np.ndarray

    @property
    def size(self):
        """Approximate bytes of memory."""
        return _size(len(self.keys), self.matrix.shape[1])

    @cached_property
    def norms(self):
        """The length of every vector."""
        return _norms(self.matrix)


class State(NamedTuple):
    """What decides whether a cached column applies to a snapshot."""

    identity: bytes
    revision: int
    floor: int

    def follows(self, column):
        """Whether the snapshot is that of `column`, or a later one that the log leads to."""
        return column.identity == self.identity and self.floor <= column.revision <= self.revision


class View:
    """A column as one snapshot has it: a cached Column and the vectors changed since."""

    def __init__(self, column, changed):
        """`changed` maps changed keys to their vectors, or to None if they have none any more."""
        self.column = column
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

    @cached_property
    def _origins(self):
        """The row in the cached column of every key, or -1 - i for the i-th changed vector."""
        return self._merged(np.arange(len(self.column.keys)), -1 - np.arange(len(self._matrix)))

    def _rows(self, places):
        """The float64 vectors of the keys at `places`, an array of positions in `keys`."""
        if not self._changed:
            return self.column.matrix[places].astype(np.float64)
        origins = self._origins[places]
        rows = np.empty((len(places), self.column.matrix.shape[1]))
        old = origins >= 0
        rows[old], rows[~old] = self.column.matrix[origins[old]], self._matrix[-1 - origins[~old]]
        return rows

    def exact(self, places, query, metric):
        """What distances() returns for the keys at `places`, an array of positions in `keys`."""
        parts = [np.zeros(0)]
        for start in range(0, len(places), SCORE_ROWS):
            check()
            parts.append(dense_distances(self._rows(places[start : start + SCORE_ROWS]), query, metric))
        check()
        return np.concatenate(parts)

    def bounds(self, query, metric):
        """(lower, upper) bounds of what distances() returns, or None where float32 is no use."""
        query = np.asarray(query, dtype=np.float64)
        length, dims = np.linalg.norm(query), len(query)
        least, most = USUAL_NORMS
        if len(self.keys) * dims < LEAST_ESTIMATED or not least <= length <= 1 / least:
            return None
        norms = self._merged(self.column.norms, _norms(self._matrix))
        present = norms[norms != 0]
        if not len(present) or not least <= present.min() <= present.max() <= most:
            return None
        direction = (query / length).astype(np.float32)

        def product(matrix):
            step = max(1, PRODUCT_NUMBERS // dims)
            parts = [np.zeros(0, dtype=np.float32)]
            for start in range(0, len(matrix), step):
                check()
                parts.append(matrix[start : start + step] @ direction)
            check()
            return np.concatenate(parts)

        products = self._merged(product(self.column.matrix), product(self._matrix)).astype(np.float64)
        share = 1.01 * (dims + ROUNDING_SLACK) * FLOAT32_ROUNDING
        if metric == "cosine_distance":
            cosines = np.divide(products, norms, where=norms != 0, out=np.zeros(len(norms)))
            estimates, error = 1 - np.clip(cosines, -1, 1), share
        elif metric == "dot_product":
            estimates, error = -length * products, share * length * norms
        else:
            squares = norms * norms + length * length
            estimates = squares - 2 * length * products
            error = 2 * share * length * norms + (dims + ROUNDING_SLACK) * FLOAT64_ROUNDING * squares
        return estimates - error, estimates + error

    def places(self, keys):
        """The positions in `self.keys` of those `keys` that have a vector, in the order given."""
        found, last = [], len(self.keys)
        for key in keys:
            place = bisect_left(self.keys, key)
            if place < last and self.keys[place] == key:
                found.append(place)
        return np.array(found, dtype=np.int64)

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


class Ranking:
    """The keys of a View in the order of their distance from a query, computed as far as it is read."""

    def __init__(self, view, query, metric):
        self.view, self.query, self.metric = view, query, metric
        self._bounds = view.bounds(query, metric)
        self._whole = self._known = None
        self._places = np.zeros(0, dtype=np.int64)
        self._distances = np.zeros(0)

    def __len__(self):
        return len(self.view.keys)

    def _exact(self, places):
        """What View.exact returns for `places`; no distance is computed twice."""
        if self._known is None:
            self._known = np.full(len(self), np.nan)
        new = places[np.isnan(self._known[places])]
        self._known[new] = self.view.exact(new, self.query, self.metric)
        return self._known[places]

    def nearest(self, count, margin):
        """(positions in the view's keys, float64 distances) of the `count` nearest keys and some others.

        Every key is among them whose distance is at most margin(d), where d is the distance of the
        last of the `count`. `margin` must not decrease.
        """
        if self._whole is None and self._bounds is not None and count <= RECOUNT_SHARE * len(self):
            lower, upper = self._bounds
            limit = margin(np.partition(upper, count - 1)[count - 1])
            places = np.flatnonzero(lower <= limit)
            if len(places) <= RECOUNT_SHARE * len(self):
                return places, self._exact(places)
        if self._whole is None:
            self._whole = self.view.distances(self.query, self.metric)
        return np.arange(len(self)), self._whole

    def part(self, start, stop):
        """(keys, float64 distances) at the positions from `start` to before `stop`.

        Keys at the same distance are in key order.
        """
        stop = min(stop, len(self))
        if stop > len(self._places):
            settled = min(stop + 1, len(self))
            places, distances = self.nearest(settled, float)
            order = np.argsort(distances, kind="stable")
            if len(places) < len(self):
                order = order[:settled]
            self._places, self._distances = places[order], distances[order]
        keys = self.view.keys
        return [keys[place] for place in self._places[start:stop].tolist()], self._distances[start:stop]


class Trial:
    """What is known of the share of right answers that probing finds in a column.

    `share` is None until a trial has ended. `spent` is how many seconds the last unfinished one took.
    """

    def __init__(self, key):
        self.key, self.share, self.spent = key, None, 0.0
        self.running = Lock()


class _Cache:
    """The columns of one database, the least recently used first."""

    def __init__(self):
        self._lock = Lock()
        self._columns = OrderedDict()
        self._last_use = {}
        self._searches = OrderedDict()
        self._busy = {}
        self._swept = -math.inf
        self._trials = {}

    def searched(self, place):
        """Count a search of a column, whether it is stored or not."""
        with self._lock:
            self._searches.setdefault(place, deque(maxlen=OFTEN)).append(monotonic())
            self._searches.move_to_end(place)
            if len(self._searches) > COUNTED_PLACES:
                self._searches.popitem(last=False)

    def get(self, place):
        """The Column stored for a (namespace, column) pair, or None. It counts as used now."""
        with self._lock:
            if place in self._columns:
                self._touch(place)
            return self._columns.get(place)

    def peek(self, place):
        """What get() returns, without counting as a use."""
        with self._lock:
            return self._columns.get(place)

    def _touch(self, place):
        self._columns.move_to_end(place)
        self._last_use[place] = monotonic()

    def _drop(self, place):
        self._last_use.pop(place, None)
        return self._columns.pop(place, None)

    def _in_use(self, place):
        """Bytes of the other columns that the one of `place` must not push out.

        They were used within IN_USE_SECONDS, and it was not searched OFTEN times since. The others
        are the first to be dropped, as they were all used before these.
        """
        since, searches = monotonic() - IN_USE_SECONDS, self._searches.get(place, ())
        overtaken = searches[0] if len(searches) == OFTEN else -math.inf
        return sum(
            column.size
            for other, column in self._columns.items()
            if other != place and self._last_use[other] > since and self._last_use[other] >= overtaken
        )

    def put(self, place, column, budget):
        """Store a Column unless a later one is there, and drop idle ones until all fit the budget.

        It is not stored if it does not fit beside those in use.
        """
        with self._lock:
            old = self._columns.get(place)
            if old and old.identity == column.identity and old.revision >= column.revision:
                return
            if column.size > budget:
                self._drop(place)
                return
            if self._in_use(place) + column.size > budget:
                return
            self._columns[place] = column
            self._touch(place)
            used = sum(one.size for one in self._columns.values())
            while used > budget:
                used -= self._drop(next(iter(self._columns))).size

    def used(self):
        """Approximate bytes of memory in use."""
        with self._lock:
            return sum(column.size for column in self._columns.values())

    def _free(self, place, size, budget):
        taken = self._in_use(place) + sum(self._busy.values())
        return place not in self._busy and taken + size <= budget

    def free(self, place, size, budget):
        """Whether alone() would let a query produce a column of `size` bytes now."""
        with self._lock:
            return self._free(place, size, budget)

    @contextmanager
    def alone(self, place, size, budget):
        """Yield whether a query may produce a column of `size` bytes; no other produces it meanwhile.

        It may not while another query produces the same column, nor when the columns that are being
        produced and those in use would together take more than `budget`. So the produced and the
        stored ones take at most twice as much.
        """
        with self._lock:
            free = self._free(place, size, budget)
            if free:
                self._busy[place] = size
        try:
            yield free
        finally:
            if free:
                with self._lock:
                    del self._busy[place]

    @contextmanager
    def trial(self, place, key, patience):
        """Yield the Trial of a column in the state `key`, to be completed if its share is None.

        One query at a time completes it; the others wait up to `patience` seconds and then get None.
        """
        with self._lock:
            found = self._trials.get(place)
            if found is None or found.key != key:
                found = self._trials[place] = Trial(key)
        if found.share is not None:
            yield found
        elif found.running.acquire(timeout=patience):
            try:
                yield found
            finally:
                found.running.release()
        else:
            yield None

    def forget(self, name):
        """Drop the columns of a namespace."""
        with self._lock:
            for place in [place for place in self._columns if place[0] == name]:
                self._drop(place)
            for noted in self._trials, self._searches:
                for place in [place for place in noted if place[0] == name]:
                    del noted[place]

    def sweep(self, db):
        """Drop the columns that a snapshot does not have, at most once in SWEEP_SECONDS.

        One that is newer than the snapshot is only read again.
        """
        with self._lock:
            if monotonic() - self._swept < SWEEP_SECONDS:
                return
            self._swept = monotonic()
            places = [*self._columns]
        exists = "SELECT 1 FROM ivf_state WHERE name=? AND col=?"
        gone = [place for place in places if db.execute(exists, place).fetchone() is None]
        with self._lock:
            for place in gone:
                self._drop(place)
                self._trials.pop(place, None)


_caches = WeakKeyDictionary()
_caches_lock = Lock()


def _of(store):
    with _caches_lock:
        return _caches.setdefault(store, _Cache())


def used(store):
    """Approximate bytes that the cached columns of a store take."""
    return _of(store).used()


def forget(store, name):
    """Drop the cached columns of a namespace that was deleted."""
    _of(store).forget(name)


def budget():
    """Most bytes of cached columns per database (REEF_VECTOR_CACHE_BYTES; 0 turns the cache off)."""
    return env_int(BYTES_VARIABLE, DEFAULT_BYTES)


def _size(rows, dims):
    return rows * (4 * dims + KEY_BYTES)


def _state(source, name):
    """The State of a vector column in the snapshot of an IndexedSource, or None for no caching.

    It is None for a read-only store, which may lack the log, and for a transaction that has
    written: after a rollback another one could reach the same revision with other vectors.
    """
    if "vector-cache" in settings.disabled or not source.covered or not budget():
        return None
    if source.store.read_only or source.db.total_changes:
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


def in_memory(source, name, dims):
    """Whether a query can compare a whole vector column in memory: it is there or may be loaded now.

    The answer may change before the query begins to load the column, see loading().
    """
    state = _state(source, name)
    if state is None:
        return False
    cache, place = _of(source.store), (source.name, name)
    column = cache.peek(place)
    if column is not None and state.follows(column):
        return True
    size, most = _size(ivf.stored_count(source.db, *place), dims), budget()
    if size > most:
        return False
    _make_room(cache, source, place, size, most)
    return cache.free(place, size, most)


def _make_room(cache, source, place, size, most):
    """Drop the columns of deleted namespaces if a column of `size` bytes does not fit beside them."""
    if not cache.free(place, size, most):
        cache.sweep(source.db)


def searched(source, name):
    """Count a search of a vector column, which decides whether it may push others out of the memory."""
    _of(source.store).searched((source.name, name))


def trial(source, name, key, patience):
    """A context with the Trial of a column, see _Cache.trial."""
    return _of(source.store).trial((source.name, name), key, patience)


class _Loading:
    """Collects a column that a query reads batch by batch, in key order."""

    def __init__(self, rows, dims):
        self.keys = []
        self.matrix = np.empty((rows, dims), dtype=np.float32)

    def add(self, keys, matrix):
        """Append the next rows."""
        end = len(self.keys) + len(keys)
        if end <= len(self.matrix):
            self.matrix[len(self.keys) : end] = matrix
        self.keys += keys


@contextmanager
def loading(source, name, dims):
    """Yield a _Loading to fill with the column, stored at the end if it is complete, or None.

    None means that the column is not to be cached: it does not fit beside those that are in use or
    that other queries are reading, another query is reading it, or a later revision of it is there
    already.
    """
    state, rows = _state(source, name), ivf.stored_count(source.db, source.name, name)
    cache, place = _of(source.store), (source.name, name)
    size, most = _size(rows, dims), budget()
    if state is None or not rows or size > most:
        yield None
        return
    _make_room(cache, source, place, size, most)
    with cache.alone(place, size, most) as free:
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

    For columns that queries scan (ann.way); others are never read from the cache.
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
