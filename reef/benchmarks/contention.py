"""Measure unrelated SQLite writer latency during vector maintenance."""

import argparse
import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
from threading import Event, get_ident
from time import perf_counter
from unittest.mock import patch

import numpy as np

from reef import index
from reef.store import Store, _Connection

_PHASES = ("initial_training", "retraining", "startup_backfill")
_TARGET = "indexed"
_WRITER = "unrelated"
_TIMEOUT = 15


def _wait(event, label):
    if not event.wait(_TIMEOUT):
        raise RuntimeError(f"Timed out waiting for {label}")


def _measure(store, counter, executor, operation=None, hook=None):
    stage_ready, begin_ready = Event(), Event()
    timings = {}
    writer_thread = get_ident()
    execute = _Connection.execute

    def observe_execute(db, sql, *args):
        if get_ident() != writer_thread or sql != "BEGIN IMMEDIATE":
            return execute(db, sql, *args)
        timings["begin_start"] = perf_counter()
        begin_ready.set()
        try:
            return execute(db, sql, *args)
        finally:
            timings["begin_end"] = perf_counter()

    def observe_work(*args):
        stage_ready.set()
        _wait(begin_ready, "the unrelated writer")
        timings["stage_start"] = perf_counter()
        try:
            return work(*args)
        finally:
            timings["stage_end"] = perf_counter()

    def write():
        timings["response_start"] = perf_counter()
        result = store.submit(_WRITER, {"patch_rows": [{"id": 0, "counter": counter}]})
        timings["response_end"] = perf_counter()
        if result.get("rows_affected") != 1:
            raise RuntimeError(f"Unrelated write failed: {result}")

    with patch.object(_Connection, "execute", observe_execute):
        if operation is None:
            write()
        else:
            work = getattr(index, hook)
            with patch.object(index, hook, observe_work):
                worker = executor.submit(operation)
                try:
                    _wait(stage_ready, hook)
                    write()
                finally:
                    begin_ready.set()
                    worker.result(timeout=_TIMEOUT)
    stats = {
        "begin_immediate_ms": (timings["begin_end"] - timings["begin_start"]) * 1000,
        "response_ms": (timings["response_end"] - timings["response_start"]) * 1000,
    }
    if operation is not None:
        overlap = min(timings["stage_end"], timings["response_end"]) - max(
            timings["stage_start"], timings["begin_start"]
        )
        if overlap <= 0:
            raise RuntimeError(
                f"No measured writer overlap with {hook}. Increase --train-rows or --dims."
            )
        stats.update(
            stage_ms=(timings["stage_end"] - timings["stage_start"]) * 1000, overlap_ms=overlap * 1000
        )
    return stats


def _run_sample(path, phase, rows, train_rows, executor):
    store = Store(path)
    store.submit(_WRITER, {"upsert_rows": [{"id": 0, "counter": 0}]})
    expected_gen = 2 if phase == "retraining" else 1
    expected_docs = train_rows * index.settings.growth if expected_gen == 2 else train_rows

    def ingest(start, stop):
        return store.submit(
            _TARGET,
            {"upsert_rows": rows[start:stop], "distance_metric": "euclidean_squared"},
        )

    if phase == "startup_backfill":
        with patch.object(index, "enabled", return_value=False):
            ingest(0, expected_docs)
        # Execute the same backfill used at startup against reopened storage.
        store = Store(path)
        operation, hook = lambda: index.backfill(store), "rebuild"
    else:
        if phase == "retraining":
            ingest(0, train_rows)
        ingest(train_rows if phase == "retraining" else 0, expected_docs - 1)
        operation, hook = lambda: ingest(expected_docs - 1, expected_docs), "_kmeans"
    baseline = _measure(store, 1, executor)
    contended = _measure(store, 2, executor, operation, hook)
    with store.transaction() as db:
        trained = db.execute(
            "SELECT gen,trained FROM centroids WHERE name=? ORDER BY gen DESC LIMIT 1", (_TARGET,)
        ).fetchone()
        unrelated = next(store.documents(db, _WRITER))
        if (
            trained is None
            or tuple(trained) != (expected_gen, expected_docs)
            or unrelated["counter"] != 2
            or index.verify(store, db, _TARGET)
        ):
            raise RuntimeError(f"{phase} did not leave the expected documents and trained index")
    return {"idle": baseline, "during_maintenance": contended}


def _summary(samples):
    results = {}
    for metric in samples[0]:
        values = [sample[metric] for sample in samples]
        results[metric] = {"median": round(median(values), 3), "max": round(max(values), 3)}
    return results


def run(train_rows, dims, repetitions, seed, workdir=None):
    if not index.enabled():
        raise ValueError("The contention benchmark requires indexing enabled")
    rng = np.random.default_rng(seed)
    values = rng.standard_normal((train_rows * index.settings.growth, dims), dtype=np.float32)
    rows = [{"id": key, "vector": vector.tolist()} for key, vector in enumerate(values)]
    results = {}
    with (
        tempfile.TemporaryDirectory(prefix="reef-contention-", dir=workdir) as directory,
        ThreadPoolExecutor(max_workers=1) as executor,
        patch.object(index.settings, "train_min", train_rows),
    ):
        for phase in _PHASES:
            samples = [
                _run_sample(Path(directory) / f"{phase}-{i}.sqlite3", phase, rows, train_rows, executor)
                for i in range(repetitions)
            ]
            results[phase] = {
                state: _summary([sample[state] for sample in samples])
                for state in ("idle", "during_maintenance")
            }
    return {
        "config": {"train_rows": train_rows, "dims": dims, "repetitions": repetitions, "seed": seed},
        "results": results,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train-rows", type=int, default=2000)
    parser.add_argument("--dims", type=int, default=48)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--workdir", type=Path, help="existing directory for temporary databases")
    args = parser.parse_args(argv)
    if args.train_rows < 32 or args.dims < 1 or args.repetitions < 1:
        parser.error("train-rows must be at least 32, dims and repetitions must be positive")
    print(json.dumps(run(**vars(args)), indent=2))


if __name__ == "__main__":
    main()
