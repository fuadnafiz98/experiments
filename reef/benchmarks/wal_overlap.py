"""Measure WAL growth and writer latency under overlapping SQLite snapshots."""

import argparse
import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
from threading import Event
from time import perf_counter
from unittest.mock import patch

from reef.store import Store

THRESHOLD = 256 * 1024
ROWS_PER_WRITE = 40
HOLD_SECONDS = 0.03


def run(path, writes, threshold, pinned):
    with patch.dict("os.environ", {"REEF_WAL_CHECKPOINT_BYTES": str(threshold)}):
        store = Store(path)
    store.submit("mixed", {"upsert_rows": [{"id": 0, "text": "first"}]})
    wal = Path(f"{path}-wal")
    stop, release_pinned = Event(), Event()
    ready = [Event() for _ in range(3)]

    def size():
        return wal.stat().st_size if wal.exists() else 0

    def reader(slot):
        stop.wait(slot * HOLD_SECONDS / len(ready))
        reads = 0
        while not stop.is_set():
            with store.transaction() as db:
                db.execute("SELECT count(*) FROM docs WHERE name='mixed'").fetchone()
                ready[slot].set()
                if pinned and slot == 0 and reads == 0:
                    if not release_pinned.wait(30):
                        raise TimeoutError("Pinned read did not finish")
                else:
                    stop.wait(HOLD_SECONDS)
            reads += 1
        return reads

    peaks, latencies = [], []
    original = store.checkpoint_wal

    def checkpoint():
        before = size()
        original()
        peaks.append(max(before, size()))

    with ThreadPoolExecutor(max_workers=len(ready)) as pool:
        readers = [pool.submit(reader, slot) for slot in range(len(ready))]
        try:
            if not all(event.wait(5) for event in ready):
                raise TimeoutError("Readers did not start")
            with patch.object(store, "checkpoint_wal", checkpoint):
                for batch in range(writes):
                    rows = [
                        {"id": 1 + batch * ROWS_PER_WRITE + i, "text": "x" * 500}
                        for i in range(ROWS_PER_WRITE)
                    ]
                    start = perf_counter()
                    store.submit("mixed", {"upsert_rows": rows})
                    latencies.append((perf_counter() - start) * 1000)
            end = size()
        finally:
            stop.set()
            release_pinned.set()
            reads = sum(future.result(timeout=5) for future in readers)
    with store.transaction() as db:
        count = db.execute("SELECT count(*) FROM docs WHERE name='mixed'").fetchone()[0]
        assert count == writes * ROWS_PER_WRITE + 1
    return {
        "threshold_bytes": threshold,
        "held_snapshot": pinned,
        "writes": writes,
        "read_snapshots": reads,
        "wal_peak_bytes": max(peaks),
        "wal_bytes_at_last_write": end,
        "median_write_ms": round(median(latencies), 2),
        "max_write_ms": round(max(latencies), 2),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--writes", type=int, default=120)
    args = parser.parse_args()
    if args.writes < 1:
        parser.error("--writes must be positive")
    with tempfile.TemporaryDirectory(prefix="reef-wal-overlap-") as directory:
        print(
            json.dumps(
                [
                    run(Path(directory) / f"wal-{pinned}-{limit}.db", args.writes, limit, pinned)
                    for pinned in (False, True)
                    for limit in (0, THRESHOLD)
                ],
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
