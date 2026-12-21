"""Model sharding and encryption at the storage boundary, including failed recovery."""

import base64
import json
import random

import pytest

from reef.layout import KeyUnavailable, read_layout, shard
from reef.query import query
from reef.readers import partitioned
from reef.store import Store


def test_shards_match_full_scan_and_copy(tmp_path):
    store = Store(tmp_path / "shards.db")
    rng = random.Random(741)
    rows = [{"id": i, "vector": [rng.randint(-2, 2) for _ in range(5)], "n": i % 3} for i in range(90)]
    with store.transaction(write=True) as db:
        store.write(
            db,
            "x",
            {"upsert_rows": rows, "distance_metric": "euclidean_squared", "sharding": {"num_shards": 7}},
        )
        store.write(db, "y", {"copy_from_namespace": "x", "sharding": {"num_shards": 3}})
        store.write(db, "z", {"branch_from_namespace": "x"})
    with store.transaction() as db:
        for name, count in [("x", 7), ("y", 3), ("z", 7)]:
            assert read_layout(db, name)[0] == count
            assert all(
                shard(key, count) == part
                for key, part in db.execute("SELECT key,shard FROM docs WHERE name=?", (name,))
            )
            info = store.info(db, name)
            for _ in range(40):
                body = {
                    "rank_by": ["vector", "ANN", [rng.randint(-2, 2) for _ in range(5)]],
                    "filters": ["n", "Gte", rng.randrange(3)],
                    "top_k": rng.randrange(1, 20),
                    "offset": rng.randrange(8),
                    "include_attributes": ["n"],
                }
                actual, _, total = partitioned(store, db, info, body)
                assert actual == query(rows, body, info["schema"], info["metric"])
                assert total == len(rows)
    with pytest.raises(ValueError), store.transaction(write=True) as db:
        store.write(db, "x", {"sharding": {"num_shards": 1}})


def test_ciphertext_integrity_branch_rekey_and_wrong_key(tmp_path, monkeypatch):
    path = tmp_path / "secret.db"
    keyfile = tmp_path / "keys"
    keys = {name: base64.b64encode(bytes([i]) * 32).decode() for i, name in enumerate(("a", "b"), 1)}
    keyfile.write_text(json.dumps(keys))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keyfile))
    store = Store(path)
    row = {"id": 1, "text": "only in the plaintext response"}

    def key(name):
        return {"mode": "customer-managed", "key_name": name}

    with store.transaction(write=True) as db:
        store.write(db, "source", {"encryption": key("a"), "upsert_rows": [row]})
        store.write(db, "branch", {"branch_from_namespace": "source"})
        store.write(db, "copy", {"copy_from_namespace": "source", "encryption": key("b")})
        payloads = [r[0] for r in db.execute("SELECT body FROM payloads")]
        assert len(set(payloads)) == 2 and all(row["text"].encode() not in p for p in payloads)
    for name in ("source", "branch", "copy"):
        assert store.snapshot(name)[1] == [row]
    keyfile.write_text(json.dumps({"a": keys["b"], "b": keys["b"]}))
    wrong = Store(path)
    with pytest.raises(KeyUnavailable), wrong.transaction(write=True) as db:
        wrong.write(db, "source", {"upsert_rows": [row]})
    with pytest.raises(KeyUnavailable):
        wrong.snapshot("branch")
    assert wrong.snapshot("copy")[1] == [row]
    with store.transaction(write=True) as db:
        db.execute("UPDATE payloads SET body=zeroblob(length(body))")
    with pytest.raises(KeyUnavailable):
        store.snapshot("source")
