"""Local namespace pinning. Workers share an immutable, versioned read snapshot."""

from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import asynccontextmanager
from threading import Lock

from .layout import read_layout
from .models import search
from .query import _parse_limit, query
from .schema import embedding_aliases


def configure(db, name, pin):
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
    db.execute("INSERT OR REPLACE INTO pins(name,workers) VALUES(?,?)", (name, count))


def scan(store, db, name):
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
    count = read_layout(db, name)[0]
    if count == 1 or db.execute("SELECT 1 FROM pins WHERE name=?", (name,)).fetchone():
        return None
    part = dict(body)
    part.pop("top_k", None)
    part.update(offset=0, limit=limit + offset)
    best = []
    size = total = 0
    for index in range(count):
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
    future = Future()
    future.set_result(search(rows, body, *args))
    return future


class Readers:
    def __init__(self, store):
        self.store = store
        self.lock = Lock()
        self.pools = {}
        self.loads = {}
        self.releases = 0

    @asynccontextmanager
    async def lifespan(self, app):
        try:
            yield
        finally:
            for _, pool, _, _ in self.pools.values():
                pool.shutdown()
            self.pools.clear()

    def release(self, name):
        with self.lock:
            self.releases += 1
            old = self.pools.pop(name, None)
            if old:
                old[1].shutdown(wait=False)

    def committed(self, name):
        with self.store.transaction() as db:
            row = db.execute("SELECT generation FROM pins WHERE name=?", (name,)).fetchone()
        return row and row[0]

    def submit(self, db, info, body):
        """Check the persisted generation in the caller's SQLite snapshot before every reuse."""
        name = info["name"]
        args = info["schema"], info["metric"]
        pin = db.execute("SELECT generation,workers FROM pins WHERE name=?", (name,)).fetchone()
        if pin is None:
            if name in self.pools:
                self.release(name)
            rows, size = scan(self.store, db, name)
            return rows, size, False, None
        generation, workers = pin
        key = name, generation
        with self.lock:
            current = self.pools.get(name)
            if current is not None and current[0] == generation:
                _, pool, rows, size = current
                return rows, size, True, pool.submit(search, rows, body, *args)
            load = self.loads.get(key)
            owner = load is None
            if owner:
                load = self.loads[key] = Future()
            epoch = self.releases
        if not owner:
            rows, size = load.result()
            with self.lock:
                current = self.pools.get(name)
                if current is not None and current[0] == generation:
                    return rows, size, False, current[1].submit(search, rows, body, *args)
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
                    current[1].shutdown(wait=False)
                pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="reef-read")
                self.pools[name] = (generation, pool, rows, size)
                future = pool.submit(search, rows, body, *args)
        load.set_result((rows, size))
        return rows, size, False, future or solved(rows, body, args)
