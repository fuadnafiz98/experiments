"""Write tests/data/release-08db7a8.{db,json}.gz with the code of release 08db7a8.

PYTHONPATH=<release tree>/reef python scripts/make_release_database.py <directory>. The first file is a
database, the second the queries that the release was asked and its answers, without costs and times.
tests/test_release_database.py reads them.
"""

import base64
import gzip
import json
import os
import random
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

# What a later release may do better, or a scan otherwise.
VOLATILE = "billing", "performance"
ROWS = 90
SCHEMA = {
    "id": "uint",
    "text": {"type": "string", "full_text_search": {"stemming": True, "remove_stopwords": True}},
    "cat": "string",
    "n": "int",
    "f": "float",
    "tags": "[]string",
    "at": "datetime",
    "hidden": {"type": "string", "filterable": False},
    "vec": {"type": "[4]f32", "ann": True},
    "half": {"type": "[3]f16", "ann": True},
    "small": {"type": "[2]i8", "ann": True},
    "multi": {"type": "[][2]f32", "ann": {"late_interaction": True}},
    "sparse": {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}},
}
QUERIES = [
    {"rank_by": ["id", "asc"], "limit": 200, "include_attributes": True},
    {"rank_by": ["n", "desc"], "limit": 9, "filters": ["cat", "In", ["a", "c"]]},
    {"rank_by": ["f", "asc"], "limit": 12, "filters": ["tags", "Contains", "x"]},
    {"rank_by": ["id", "desc"], "limit": 8, "filters": ["at", "Gte", "2024-02-01T00:00:00Z"]},
    {"rank_by": ["text", "BM25", "running reefs"], "limit": 9, "include_attributes": ["text"]},
    {"rank_by": ["text", "BM25", "coral"], "limit": 9, "filters": ["cat", "NotEq", "a"]},
    {"rank_by": ["id", "asc"], "limit": 9, "filters": ["text", "ContainsAllTokens", "coral kelp"]},
    {"rank_by": ["vec", "ANN", [1, 0.5, -1, 0]], "limit": 7, "include_attributes": ["vec"]},
    {"rank_by": ["vec", "kNN", [0, 0, 1, 1]], "limit": 5, "filters": ["cat", "Eq", "b"]},
    {"rank_by": ["half", "ANN", [1, 0, 0]], "limit": 6, "include_attributes": ["half"]},
    {"rank_by": ["small", "ANN", [1, -2]], "limit": 6, "include_attributes": ["small"]},
    {"aggregate_by": {"c": ["Count"], "s": ["Sum", "n"]}, "group_by": ["cat"]},
    {"aggregate_by": {"c": ["Count"]}, "filters": ["n", "Gt", 2]},
    {
        "queries": [
            {"rank_by": ["vec", "ANN", [1, 1, 1, 1]], "limit": 20},
            {"rank_by": ["text", "BM25", "tide"], "limit": 20},
        ],
        "rerank_by": ["RRF"],
    },
]
KEYS = {"k": base64.b64encode(b"k" * 32).decode()}


def document(rng, number):
    words = "coral reef reefs kelp tide the running runs crab".split()
    row = {
        "id": number,
        "text": " ".join(rng.choices(words, k=rng.randrange(1, 9))),
        "cat": rng.choice("abc"),
        "n": rng.choice([None, 1, 2, 3, -4]),
        "f": rng.choice([0.1, -0.0, 1e300, 0.30000000000000004]),
        "tags": rng.choices("xyz", k=rng.randrange(3)),
        "at": f"2024-0{rng.randrange(1, 4)}-01T12:00:00.123Z",
        "hidden": "h\0é𝄞",
        "vec": [rng.gauss(0, 1) for _ in range(4)],
        "half": [rng.gauss(0, 1) for _ in range(3)],
        "small": [rng.randrange(-128, 128) for _ in range(2)],
        "multi": [[1, 0.1]] * rng.randrange(1, 3),
        "sparse": {"p": 0.1, "q": 2},
    }
    for name in rng.sample(["text", "cat", "n", "f", "tags"], rng.randrange(3)):
        del row[name]
    return row


def writes():
    rng = random.Random(8)
    create = {"schema": SCHEMA, "distance_metric": "cosine_distance"}
    rows = [document(rng, number) for number in range(ROWS)]
    yield "main", create | {"upsert_rows": rows}
    yield "main", {"upsert_rows": [document(rng, number) for number in range(5, 15)]}
    yield "main", {"patch_rows": [{"id": number, "cat": "c", "n": 7} for number in range(20, 26)]}
    yield "main", {"deletes": [1, 2, 30]}
    yield "branch", {"branch_from_namespace": "main"}
    yield "branch", {"upsert_rows": [document(rng, 500)], "deletes": [3]}
    yield "main", {"patch_rows": [{"id": 4, "text": "only main"}]}
    sealed = {"mode": "customer-managed", "key_name": "k"}
    yield "sealed", {"copy_from_namespace": {"source_namespace": "main", "dest_encryption": sealed}}


def settled(answer):
    """An answer without its costs and times."""
    if isinstance(answer, dict):
        return {name: settled(value) for name, value in answer.items() if name not in VOLATILE}
    return [settled(value) for value in answer] if isinstance(answer, list) else answer


def main():
    from fastapi.testclient import TestClient

    from reef import index
    from reef.api import create_app

    target = Path(sys.argv[1])
    # Few rows, yet trained centroids.
    index.settings.train_min, index.settings.migrate = 32, 16
    with tempfile.TemporaryDirectory() as directory:
        keys, path = Path(directory, "keys.json"), Path(directory, "x.db")
        keys.write_text(json.dumps(KEYS))
        os.environ["REEF_KEYS_FILE"] = str(keys)
        answers = []
        with TestClient(create_app(path, "k"), headers={"Authorization": "Bearer k"}) as client:
            for name, body in writes():
                response = client.post(f"/v2/namespaces/{name}", json=body)
                assert response.status_code == 200, response.text
            for name in ("main", "branch", "sealed"):
                for body in QUERIES:
                    response = client.post(f"/v2/namespaces/{name}/query", json=body)
                    assert response.status_code == 200, (body, response.text)
                    answers.append([name, body, settled(response.json())])
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            assert "size" not in [column for _, column, *_ in db.execute("PRAGMA table_info(payloads)")]
            generations = db.execute("SELECT DISTINCT gen FROM ivf").fetchall()
            print(len(answers), "answers, cluster generations", sorted(generations))
        for suffix, data in (("db", path.read_bytes()), ("json", json.dumps(answers).encode())):
            packed = gzip.compress(data, mtime=0)
            (target / f"release-08db7a8.{suffix}.gz").write_bytes(packed)
            print(suffix, len(data), "bytes, packed", len(packed))


if __name__ == "__main__":
    main()
