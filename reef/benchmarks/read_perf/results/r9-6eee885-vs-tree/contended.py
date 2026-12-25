"""Measure shapes while another client writes: python contended.py <db> <out.json> <port>.

Run from a checkout's ``reef/`` directory. One client upserts batches of 500 documents with
384-dimension vectors into a second namespace without a pause; another sends each shape 8 times.
"""

import http.client
import json
import os
import random
import statistics
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, os.getcwd())
from benchmarks.read_perf import shapes  # noqa: E402

NAMES = (
    "count_eq count_range count_or sum_all sum_range_1 group_all group_tag group_sum group_two "
    "group_range order_asc order_asc_eq order_offset_1000 order_range order_limit_1000_vectors "
    "bm25_two_common bm25_two_offset_5000 count_not sum_not g_ann h_id_lookup"
).split()


def main():
    """Measure one server and write medians and maxima as JSON."""
    db, out, port = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
    rng = random.Random(3)
    batches = [shapes.write_body(shapes.documents(i, i + 500, rng), True) for i in range(0, 2000, 500)]
    stop, written = threading.Event(), []
    with out.with_suffix(".log").open("w") as log, shapes.Server(db, port, log) as server:

        def writer():
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=600)
            while not stop.is_set():
                body = batches[len(written) % len(batches)]
                status, _, data = server.request("POST", "/v2/namespaces/other", body, connection)
                if status != 200:
                    raise RuntimeError(f"{status} {data[:300]}")
                written.append(status)
            connection.close()

        thread = threading.Thread(target=writer)
        thread.start()
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=600)
        result, began = {}, time.perf_counter()
        for name in NAMES:
            taken, statuses = [], set()
            for _ in range(8):
                started = time.perf_counter()
                status, _, _ = server.request(
                    "POST", f"/v2/namespaces/{shapes.NAMESPACE}/query", shapes.SHAPES[name], connection
                )
                taken.append((time.perf_counter() - started) * 1000)
                statuses.add(status)
            result[name] = {
                "median_ms": round(statistics.median(taken), 1),
                "max_ms": round(max(taken), 1),
                "statuses": sorted(statuses),
            }
        elapsed = time.perf_counter() - began
        stop.set()
        thread.join()
        connection.close()
        result["writer_rows_per_s"] = round(500 * len(written) / elapsed, 1)
    out.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
