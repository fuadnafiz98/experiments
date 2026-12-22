"""Local namespace pinning. Workers share an immutable, versioned read snapshot."""

from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import asynccontextmanager
from contextvars import copy_context
from threading import Lock
from typing import NamedTuple

from .deadline import check, checked
from .layout import Codec, read_layout
from .models import search
from .query import _parse_limit, query
from .schema import embedding_aliases
from .source import RowsNeeded, UnloadedSource, mentioned

MAX_PINNED_NAMESPACES = 256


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
    """Reader thread pools of pinned namespaces, each serving an in-memory snapshot."""

    def __init__(self, store):
        self.store = store
        self.lock = Lock()
        self.pools = {}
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
        """Shut down a namespace's reader pool, if any."""
        with self.lock:
            self.releases += 1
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
            current = self.pools.get(name)
            if current is None or current.generation != generation:
                return {"ready_replicas": 0, "replicas": 0, "utilization": 0.0}
            used = self.active.get(current.pool, 0)
            return {"ready_replicas": workers, "replicas": workers, "utilization": used / workers}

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

    def submit(self, db, info, body):
        """Check the persisted generation in the caller's SQLite snapshot before every reuse."""
        name = info["name"]
        args = info["schema"], info["metric"]
        pin = db.execute("SELECT generation,workers FROM pins WHERE name=?", (name,)).fetchone()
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
                    return rows, size, False, self._submit(current.pool, rows, body, args)
            return rows, size, False, solved(rows, body, args)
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
        return rows, size, False, future or solved(rows, body, args)
