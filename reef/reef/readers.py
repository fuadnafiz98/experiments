"""Local namespace pinning: a bounded number of read workers per version of a namespace.

A pinned namespace with an index is read through it, by at most as many requests at once as it has
workers. Without one (encrypted, or not indexed yet) its workers share a decoded read snapshot.
"""

from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar, copy_context
from threading import Condition, Lock
from time import monotonic
from typing import NamedTuple

from .config import index_settings
from .deadline import check, checked
from .index import indexed
from .layout import Codec, read_layout
from .models import search
from .query import _parse_limit, query
from .schema import embedding_aliases
from .source import RowsNeeded, UnloadedSource, mentioned

MAX_PINNED_NAMESPACES = 256
# How often a request that waits for a worker looks whether its client has left or its time is over.
WORKER_CHECK_SECONDS = 0.05

# Seconds of its time limit that the current query spent waiting for others: for a slot, and for a
# worker of a pinned namespace.
waited = ContextVar("reef_waited", default=0.0)


def configure(db, name, pin):
    """Store, change or remove a namespace's pinning configuration."""
    if pin is None or pin is False:
        db.execute("DELETE FROM pins WHERE name=?", (name,))
        return
    if pin is True:
        pin = {}
    if not isinstance(pin, dict) or pin.keys() - {"replicas"}:
        raise ValueError("Invalid pinning configuration")
    count = pin.get("replicas", 1)
    if type(count) is not int or not 1 <= count <= 8:
        raise ValueError("Pinning supports 1 to 8 local read workers")
    if not db.execute("SELECT 1 FROM pins WHERE name=?", (name,)).fetchone():
        if db.execute("SELECT count(*) FROM pins").fetchone()[0] >= MAX_PINNED_NAMESPACES:
            raise ValueError(f"At most {MAX_PINNED_NAMESPACES} namespaces can be pinned")
    db.execute("INSERT OR REPLACE INTO pins(name,workers) VALUES(?,?)", (name, count))


class Pin(NamedTuple):
    """The pinning of a namespace. A write to the namespace gives it another generation."""

    generation: bytes
    workers: int


def pin_of(db, name):
    """The Pin of a namespace, or None."""
    row = db.execute("SELECT generation,workers FROM pins WHERE name=?", (name,)).fetchone()
    return row and Pin(*row)


def through_index(db, info, pin):
    """Whether queries read the namespace through its index, given its Pin or None."""
    return indexed(db, info) and (pin is None or "pinned-index" not in index_settings.disabled)


def reject_invalid(store, db, info, body, run=search):
    """Raise the error of a query that is invalid whatever the documents, before loading them.

    Runs the query up to its first use of a document. That is a prefix of the evaluation that
    follows the load, depending only on the body and schema, so it raises exactly what the
    evaluation would and nothing for a query that gets further. An unavailable namespace key
    still wins, as it does when loading. Queries that embed text are left to the evaluation: their
    model call comes before the documents and must happen once.
    """
    Codec(read_layout(db, info["name"]), store.keys)
    if "Embed" in mentioned(body):
        return
    try:
        run(UnloadedSource(), body, info["schema"], info["metric"])
    except RowsNeeded:
        pass


def scan(store, db, name):
    """(every decoded row, total payload bytes) of a namespace."""
    rows = []
    size = 0
    for row, length in store.scan(db, name):
        rows.append(row)
        size += length
    return rows, size


def partitioned(store, db, info, body):
    """Bound peak memory for unpinned dense searches to one shard plus top-k."""
    expr = body.get("rank_by")
    if embedding_aliases(info["schema"]):
        return None
    if (
        not isinstance(expr, list)
        or len(expr) != 3
        or expr[1] not in ("ANN", "kNN")
        or isinstance(expr[2], list)
        and expr[2]
        and expr[2][0] == "Embed"
        or body.keys() & {"rerank_by", "compute_attributes", "queries", "aggregate_by"}
        or ("limit" in body and "top_k" in body)
    ):
        return None
    limit = body.get("limit", body.get("top_k"))
    offset = body.get("offset", 0)
    if type(limit) is not int or type(offset) is not int:
        return None
    try:
        _parse_limit(body, info["schema"], required=True)
    except ValueError:
        return None
    name = info["name"]
    count = read_layout(db, name).shards
    if count == 1 or db.execute("SELECT 1 FROM pins WHERE name=?", (name,)).fetchone():
        return None
    part = dict(body)
    part.pop("top_k", None)
    part.update(offset=0, limit=limit + offset)
    reject_invalid(store, db, info, part, query)
    best = []
    size = total = 0
    for index in checked(range(count), interval=1):
        rows = []
        for row, length in store.scan(db, name, index):
            rows.append(row)
            size += length
        total += len(rows)
        best.extend(query(rows, part, info["schema"], info["metric"])["rows"])
        best.sort(key=lambda hit: (hit["$dist"], hit["id"]))
        del best[offset + limit :]
    return {"rows": best[offset:]}, size, total


def solved(rows, body, args):
    """A completed Future holding the search result."""
    future = Future()
    future.set_result(search(rows, body, *args))
    return future


class Pinned(NamedTuple):
    """A pinned namespace's reader pool and the decoded snapshot of one pin generation."""

    generation: bytes
    pool: ThreadPoolExecutor
    rows: list
    size: int


class Readers:
    """The read workers of pinned namespaces, and the in-memory snapshots of those without an index."""

    def __init__(self, store):
        self.store = store
        self.lock = Lock()
        self.pools = {}
        # {name: generation} of namespaces whose current generation was read through the index.
        self.warm = {}
        # {(name, generation): the requests that read through the index, the waiting ones last}.
        self.reading = {}
        self.worker_freed = Condition(self.lock)
        self.loads = {}
        self.active = {}
        self.releases = 0

    @asynccontextmanager
    async def lifespan(self, app):
        """App lifespan that shuts every reader pool down on exit."""
        try:
            yield
        finally:
            for pinned in self.pools.values():
                pinned.pool.shutdown()
            self.pools.clear()

    def release(self, name):
        """Forget that a namespace was read, and shut down its reader pool, if any."""
        with self.lock:
            self.releases += 1
            self.warm.pop(name, None)
            old = self.pools.pop(name, None)
            if old:
                old.pool.shutdown(wait=False)

    def committed(self, name):
        """The namespace's committed pin generation, or None when it is not pinned."""
        with self.store.transaction() as db:
            row = db.execute("SELECT generation FROM pins WHERE name=?", (name,)).fetchone()
        return row and row[0]

    def status(self, name, generation, workers):
        """Pinning status (replicas and utilization) of the namespace's current generation."""
        with self.lock:
            if not self._is_warm(name, generation):
                return {"ready_replicas": 0, "replicas": 0, "utilization": 0.0}
            used = len(self.reading.get((name, generation), ()))
            current = self.pools.get(name)
            if current is not None and current.generation == generation:
                used += self.active.get(current.pool, 0)
            used = min(used, workers)
            return {"ready_replicas": workers, "replicas": workers, "utilization": used / workers}

    def _is_warm(self, name, generation):
        """Whether a query has read this generation of the namespace. Called under the lock."""
        current = self.pools.get(name)
        return self.warm.get(name) == generation or (
            current is not None and current.generation == generation
        )

    def search_indexed(self, source, pin, body, *args):
        """(search result, whether an earlier query had read the generation) through the index.

        `source` reads the caller's SQLite snapshot, which `pin` was read from too. The query waits
        for one of the workers, in order of arrival.
        """
        name, generation = source.name, pin.generation
        with self.lock:
            warm = self._is_warm(name, generation)
            epoch = self.releases
            if old := self.pools.pop(name, None):
                # Loaded before the namespace had an index.
                old.pool.shutdown(wait=False)
                if warm:
                    self.warm[name] = generation
        with self._worker(name, pin):
            result = search(source, body, *args)
        if not warm and self.committed(name) == generation:
            with self.lock:
                if epoch == self.releases:
                    self.warm[name] = generation
        return result, warm

    @contextmanager
    def _worker(self, name, pin):
        """Hold one of the workers of a pinned namespace's generation."""
        key, place = (name, pin.generation), object()
        with self.worker_freed:
            places = self.reading.setdefault(key, [])
            places.append(place)
        arrived = monotonic()
        try:
            try:
                with self.worker_freed:
                    while place not in places[: pin.workers]:
                        self.worker_freed.wait(WORKER_CHECK_SECONDS)
                        check()
            finally:
                waited.set(waited.get() + monotonic() - arrived)
            yield
        finally:
            with self.worker_freed:
                places.remove(place)
                if places:
                    self.worker_freed.notify_all()
                else:
                    del self.reading[key]

    def _submit(self, pool, rows, body, args):
        def execute():
            with self.lock:
                self.active[pool] = self.active.get(pool, 0) + 1
            try:
                check()
                return search(rows, body, *args)
            finally:
                with self.lock:
                    self.active[pool] -= 1
                    if not self.active[pool]:
                        del self.active[pool]

        return pool.submit(copy_context().run, execute)

    def submit(self, db, info, body, *model_args):
        """Search the shared snapshot, or the documents of a namespace that is not pinned.

        Check the persisted generation in the caller's SQLite snapshot before every reuse.
        """
        name = info["name"]
        args = info["schema"], info["metric"], *model_args
        pin = pin_of(db, name)
        if pin is None:
            if name in self.pools:
                self.release(name)
            reject_invalid(self.store, db, info, body)
            rows, size = scan(self.store, db, name)
            return rows, size, False, None
        generation, workers = pin
        key = name, generation
        cached = self.pools.get(name)
        if cached is None or cached.generation != generation:
            reject_invalid(self.store, db, info, body)
        with self.lock:
            current = self.pools.get(name)
            if current is not None and current.generation == generation:
                return (
                    current.rows,
                    current.size,
                    True,
                    self._submit(current.pool, current.rows, body, args),
                )
            warm = self._is_warm(name, generation)
            load = self.loads.get(key)
            owner = load is None
            if owner:
                load = self.loads[key] = Future()
            epoch = self.releases
        if not owner:
            rows, size = load.result()
            with self.lock:
                current = self.pools.get(name)
                if current is not None and current.generation == generation:
                    return rows, size, warm, self._submit(current.pool, rows, body, args)
            return rows, size, warm, solved(rows, body, args)
        try:
            rows, size = scan(self.store, db, name)
            fresh = self.committed(name) == generation
        except BaseException as error:
            with self.lock:
                self.loads.pop(key, None)
            load.set_exception(error)
            raise
        future = None
        with self.lock:
            self.loads.pop(key, None)
            if fresh and epoch == self.releases:
                current = self.pools.get(name)
                if current:
                    current.pool.shutdown(wait=False)
                pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="reef-read")
                self.pools[name] = Pinned(generation, pool, rows, size)
                future = self._submit(pool, rows, body, args)
        load.set_result((rows, size))
        return rows, size, warm, future or solved(rows, body, args)
