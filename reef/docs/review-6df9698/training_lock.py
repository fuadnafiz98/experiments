"""Measure the write lock for a first bulk write that trains the vector index."""

import argparse
import sqlite3
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np

from reef import index
from reef.store import Store


def measure(count, workdir):
    with tempfile.TemporaryDirectory(prefix="reef-lock-", dir=workdir) as directory:
        store = Store(Path(directory) / "reef.sqlite3")
        store.submit("other", {"upsert_rows": [{"id": 0, "counter": 0}]})
        vectors = np.random.default_rng(0).integers(-8, 9, (count, 384), dtype=np.int8)
        body = {
            "distance_metric": "cosine_distance",
            "schema": {"vector": "[384]f32"},
            "upsert_rows": [
                {"id": key, "vector": vector} for key, vector in enumerate(vectors.tolist())
            ],
        }
        training_started = threading.Event()
        measurements = {}
        train = index._train
        balance = index._balance

        def timed_train(*args, **kwargs):
            start = time.perf_counter()
            training_started.set()
            result = train(*args, **kwargs)
            measurements["train_s"] = time.perf_counter() - start
            return result

        def timed_balance(*args, **kwargs):
            start = time.perf_counter()
            result = balance(*args, **kwargs)
            measurements["balance_s"] = time.perf_counter() - start
            measurements["balance_finished"] = time.perf_counter()
            return result

        def compete():
            if not training_started.wait(timeout=120):
                return
            start = time.perf_counter()
            try:
                store.submit("other", {"patch_rows": [{"id": 0, "counter": 1}]})
            except sqlite3.OperationalError as exc:
                measurements["other_result"] = str(exc)
            else:
                measurements["other_result"] = "committed"
            measurements["other_elapsed_s"] = time.perf_counter() - start

        contender = threading.Thread(target=compete, daemon=True)
        contender.start()
        with patch.object(index, "_train", timed_train), patch.object(index, "_balance", timed_balance):
            with store.transaction(write=True) as db:
                start = time.perf_counter()
                store.write(db, "bulk", body)
            committed = time.perf_counter()
        contender.join()
        with store.transaction() as db:
            generations = [
                tuple(row)
                for row in db.execute(
                    "SELECT gen, COUNT(*) FROM ivf WHERE name = 'bulk' GROUP BY gen ORDER BY gen"
                )
            ]
        return {
            "count": count,
            "lock_and_commit_s": committed - start,
            "train_s": measurements["train_s"],
            "balance_s": measurements["balance_s"],
            "commit_s": committed - measurements["balance_finished"],
            "other_writer_elapsed_s": measurements["other_elapsed_s"],
            "other_writer_result": measurements["other_result"],
            "ivf_generations": generations,
            "database_bytes": store.path.stat().st_size,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docs", type=int, default=100_000)
    parser.add_argument("--workdir", type=Path)
    args = parser.parse_args()
    print(measure(args.docs, args.workdir))


if __name__ == "__main__":
    main()
