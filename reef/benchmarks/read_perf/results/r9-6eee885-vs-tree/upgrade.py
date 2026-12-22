"""First start on a database another build wrote: python upgrade.py <db copy> <out.json> <port>.

Run from a checkout's ``reef/`` directory. Starts Uvicorn, then until ``/healthz`` reports the startup
work as done keeps sending three reads and one single-document upsert, each on its own thread.
Prints when the server first answered, when the upgrade ended and the latencies during it and after.
"""

import json
import os
import statistics
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, os.getcwd())
from benchmarks.read_perf import shapes  # noqa: E402

READS = {name: shapes.SHAPES[name] for name in ("bm25_mid_term", "count_eq", "order_asc")}
UPSERT = {"upsert_rows": [{"id": 1, "price": 5, "cat": "blue", "vec": shapes.QUERY_VECTOR}]}


def main():
    """Measure one first start and write the result as JSON."""
    db, out, port = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
    path = f"/v2/namespaces/{shapes.NAMESPACE}"
    calls = {name: (path + "/query", body) for name, body in READS.items()}
    calls["upsert"] = (path, UPSERT)
    samples = {name: [] for name in calls}
    stop = threading.Event()
    with db.with_suffix(".log").open("w") as log:
        started = time.perf_counter()
        server = shapes.Server(db, port, log)

        def answers():
            try:
                return server.request("GET", "/healthz")[1].get("x-reef-startup")
            except OSError:
                return None

        def client(name):
            while not stop.is_set():
                sent = time.perf_counter()
                status, _, _ = server.request("POST", *calls[name])
                now = time.perf_counter()
                samples[name].append((sent - started, (now - sent) * 1000, status))
                time.sleep(0.05)

        while answers() is None:
            time.sleep(0.02)
        listening = time.perf_counter() - started
        threads = [threading.Thread(target=client, args=(name,)) for name in calls]
        for thread in threads:
            thread.start()
        while answers() != "done":
            time.sleep(0.05)
        done = time.perf_counter() - started
        time.sleep(4)
        stop.set()
        for thread in threads:
            thread.join()
        server.__exit__()
    result = {"listening_s": round(listening, 2), "startup_done_s": round(done, 2)}
    for name, taken in samples.items():
        result[name] = {"statuses": sorted({status for _, _, status in taken})}
        for label, chosen in (
            ("during", [ms for at, ms, _ in taken if at < done]),
            ("after", [ms for at, ms, _ in taken if at >= done]),
        ):
            result[name][label] = {
                "n": len(chosen),
                "median_ms": round(statistics.median(chosen), 1) if chosen else None,
                "max_ms": round(max(chosen), 1) if chosen else None,
            }
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
