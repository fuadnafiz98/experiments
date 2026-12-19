"""Measure how many documents a filtered BM25 query reads and compare with a full scan."""

import tempfile
from pathlib import Path

from reef.models import search
from reef.source import IndexedSource, ListSource
from reef.store import Store


def compare(path):
    store = Store(path)
    rows = [
        {
            "id": i,
            "text": "coral " * (1 + i % 4) + ("quartz" if i % 50 == 0 else "kelp"),
            "region": i % 3,
            "tier": i % 2,
        }
        for i in range(500)
    ]
    store.submit(
        "sample", {"schema": {"text": {"type": "string", "full_text_search": True}}, "upsert_rows": rows}
    )
    with store.transaction() as db:
        info = store.info(db, "sample")

        def result(source, body):
            return search(source, body, info["schema"], info["metric"])[0]

        for term in ("quartz", "coral"):
            for condition in (["id", "Gt", 101], ["And", [["region", "Eq", 0], ["tier", "Eq", 0]]]):
                body = {"rank_by": ["text", "BM25", term], "top_k": 2, "offset": 1, "filters": condition}
                source = IndexedSource(store, db, info)
                answer = result(source, body)
                assert answer == result(ListSource(rows), body)
                assert len(answer["rows"]) == 2
                print(term, condition[0], source.examined, [row["id"] for row in answer["rows"]])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        compare(Path(directory) / "sample.db")
