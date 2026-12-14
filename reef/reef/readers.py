"""Local namespace pinning. Workers share an immutable, versioned read snapshot."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from threading import Lock

from .layout import read_layout
from .models import search
from .query import query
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
    if (
        type(limit) is not int
        or type(offset) is not int
        or limit < 1
        or offset < 0
        or limit + offset > 10000
    ):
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


class Readers:
    def __init__(self, store):
        self.store = store
        self.lock = Lock()
        self.pools = {}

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
            old = self.pools.pop(name, None)
            if old:
                old[1].shutdown(wait=False)

    def submit(self, db, info, body):
        """Check the persisted generation in the caller's SQLite snapshot before every reuse."""
        name = info["name"]
        pin = db.execute("SELECT generation,workers FROM pins WHERE name=?", (name,)).fetchone()
        if pin is None:
            self.release(name)
            rows, size = scan(self.store, db, name)
            return rows, size, False, None
        generation, workers = pin
        with self.lock:
            current = self.pools.get(name)
            hit = current is not None and current[0] == generation
            if not hit:
                rows, size = scan(self.store, db, name)
                if current:
                    current[1].shutdown(wait=False)
                pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="reef-read")
                self.pools[name] = (generation, pool, rows, size)
            else:
                _, pool, rows, size = current
            future = pool.submit(search, rows, body, info["schema"], info["metric"])
        return rows, size, hit, future
