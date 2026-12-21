"""Run against each version of the index and diff stdout. See INDEPENDENT-REVIEW-3.md."""

import copy
import json
import os
import random
import tempfile
from pathlib import Path

from reef import index
from reef.models import search
from reef.source import IndexedSource, ListSource
from reef.store import Store


def compare(store, metric, rng):
    def vector():
        return [rng.random() for _ in range(8)]

    for start, stop in [(0, 48), (48, 240), (240, 265)]:
        rows = [{"id": i, "vector": vector(), "grp": i % 7} for i in range(start, stop)]
        store.submit(metric, {"distance_metric": metric, "upsert_rows": rows})
    store.submit(metric, {"deletes": [2, 4, 8]})
    with store.transaction() as db:
        assert index.verify(store, db, metric) == []
        info = store.info(db, metric)
        rows = [row for row, _ in store.scan(db, metric)]
        for i in range(225):
            body = {
                "rank_by": ["vector", ["ANN", "kNN"][i % 2], vector()],
                "top_k": 1 + i % 21,
                "filters": ["grp", "Gte", i % 7],
            }

            def run(source):
                return search(source, copy.deepcopy(body), info["schema"], info["metric"])[0]

            got = run(IndexedSource(store, db, info))
            assert got == run(ListSource(rows))
            print(json.dumps(got, sort_keys=True))


if __name__ == "__main__":
    index.settings.train_min = 32
    index.settings.migrate = 16
    os.environ["REEF_ANN_PROBES"] = "all"
    generator = random.Random(301)
    with tempfile.TemporaryDirectory() as directory:
        database = Store(Path(directory) / "a.db")
        for distance in ["cosine_distance", "euclidean_squared"]:
            compare(database, distance, generator)
