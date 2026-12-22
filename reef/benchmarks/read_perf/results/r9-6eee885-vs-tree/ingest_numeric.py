"""Write cost of five numeric attributes over HTTP: python ingest_numeric.py <workdir> <out.json> <port>.

Run from a checkout's ``reef/`` directory. Posts 10,000 documents with a 384-dimension vector and int,
uint, two float and datetime attributes in batches of 1,000, then 300 single upserts of existing
documents, then 4 batches that overwrite documents; reports rates, latencies and database size.
"""

import datetime
import http.client
import json
import os
import random
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, os.getcwd())
from benchmarks.read_perf.shapes import Server  # noqa: E402

EPOCH = datetime.datetime(2024, 1, 1)
SCHEMA = {
    "id": "uint",
    "cat": "string",
    "price": "int",
    "stock": "uint",
    "score": "float",
    "weight": "float",
    "at": "datetime",
    "vec": {"type": "[384]f32", "ann": True},
}


def document(rng, key):
    """One document; every numeric attribute is present."""
    moment = EPOCH + datetime.timedelta(seconds=rng.randrange(10**8))
    return {
        "id": key,
        "cat": rng.choice("abcde"),
        "price": rng.randint(0, 100000),
        "stock": rng.randrange(500),
        "score": rng.random(),
        "weight": round(rng.uniform(0, 100), 2),
        "at": moment.isoformat() + "Z",
        "vec": [round(rng.uniform(-1, 1), 4) for _ in range(384)],
    }


def main():
    """Measure one fresh database and write the result as JSON."""
    work, out, port = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
    work.mkdir(parents=True)
    rng = random.Random(11)
    first = {"schema": SCHEMA, "distance_metric": "cosine_distance"}
    load = [
        {**first, "upsert_rows": [document(rng, key) for key in range(start, start + 1000)]}
        for start in range(0, 10000, 1000)
    ]
    singles = [{"upsert_rows": [document(rng, rng.randrange(10000))]} for _ in range(300)]
    overwrites = [
        {"upsert_rows": [document(rng, key) for key in range(start, start + 1000)]}
        for start in range(0, 4000, 1000)
    ]
    with (work / "server.log").open("w") as log, Server(work / "i.db", port, log) as server:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=600)

        def post(body):
            started = time.perf_counter()
            status, _, data = server.request("POST", "/v2/namespaces/n", body, connection)
            if status != 200:
                raise RuntimeError(f"{status} {data[:300]}")
            return time.perf_counter() - started

        result = {"rows_per_s": 10000 / sum(map(post, load))}
        latencies = sorted(post(body) * 1000 for body in singles)
        result |= {"single_p50_ms": latencies[150], "single_p95_ms": latencies[285]}
        result["overwrite_rows_per_s"] = 4000 / sum(map(post, overwrites))
        connection.close()
    db = sqlite3.connect(work / "i.db")
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    pages, free, size = (
        db.execute(f"PRAGMA {name}").fetchone()[0]
        for name in ("page_count", "freelist_count", "page_size")
    )
    db.close()
    result |= {"db_bytes": pages * size, "used_bytes": (pages - free) * size}
    result = {name: round(value, 2) for name, value in result.items()}
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    main()
