"""Local namespace pinning. Workers share an immutable, versioned read snapshot."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from threading import Lock

from .query import query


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


def scan(db, name):
    rows = []
    size = 0
    for (body,) in db.execute("SELECT body FROM docs JOIN payloads USING(pid) WHERE name=?", (name,)):
        rows.append(json.loads(body))
        size += len(body)
    return rows, size


class Readers:
    def __init__(self):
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
            rows, size = scan(db, name)
            return rows, size, False, None
        generation, workers = pin
        with self.lock:
            current = self.pools.get(name)
            hit = current is not None and current[0] == generation
            if not hit:
                rows, size = scan(db, name)
                if current:
                    current[1].shutdown(wait=False)
                pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="reef-read")
                self.pools[name] = (generation, pool, rows, size)
            else:
                _, pool, rows, size = current
            future = pool.submit(query, rows, body, info["schema"], info["metric"])
        return rows, size, hit, future
