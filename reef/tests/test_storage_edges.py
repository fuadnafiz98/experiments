import base64
import json

import pytest

from reef.layout import KeyUnavailable, read_layout, shard
from reef.operations import complete, enqueue
from reef.store import Missing, Store

ENCRYPTED = {"mode": "customer-managed", "key_name": "primary"}


def key_file(tmp_path, monkeypatch, raw=b"a" * 32):
    path = tmp_path / "keys.json"
    path.write_text(json.dumps({"primary": base64.b64encode(raw).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(path))
    return path


@pytest.mark.parametrize("configured", [False, True])
def test_shared_ciphertext_requires_correct_source_key(tmp_path, monkeypatch, configured):
    key_file(tmp_path, monkeypatch)
    original = Store(tmp_path / "reef.db")
    row = {"id": 1, "content": "protected"}
    with original.transaction(write=True) as db:
        original.write(db, "source", {"upsert_rows": [row], "encryption": ENCRYPTED})
    if configured:
        key_file(tmp_path, monkeypatch, b"b" * 32)
    else:
        monkeypatch.delenv("REEF_KEYS_FILE")
    store = Store(original.path)

    with pytest.raises(KeyUnavailable), store.transaction(write=True) as db:
        store.write(db, "branch", {"branch_from_namespace": "source"})
    with pytest.raises(Missing):
        store.snapshot("branch")

    token = enqueue(store, "copy", {"copy_from_namespace": "source"})
    complete(store, token)
    with store.transaction() as db:
        state = json.loads(
            db.execute("SELECT result FROM operations WHERE token=?", (token,)).fetchone()[0]
        )
        assert state["status"] == "finished"
        assert state["result"]["error"]["status_code"] == 503
        assert db.execute("SELECT count(*) FROM pending").fetchone()[0] == 0
    with pytest.raises(Missing):
        store.snapshot("copy")
    assert original.snapshot("source")[1] == [row]


def test_copy_preserves_empty_destination_layout_unless_overridden(tmp_path, monkeypatch):
    key_file(tmp_path, monkeypatch)
    store = Store(tmp_path / "reef.db")
    row = {"id": 1, "content": "keep encrypted in destination"}
    with store.transaction(write=True) as db:
        store.write(db, "source", {"upsert_rows": [row]})
        for name in ("copy", "branch", "override"):
            store.write(
                db,
                name,
                {
                    "create_namespace": True,
                    "schema": {"id": "uint"},
                    "encryption": ENCRYPTED,
                    "sharding": {"num_shards": 4},
                },
            )
        destination_layout = read_layout(db, "copy")
        store.write(db, "copy", {"copy_from_namespace": "source"})
        store.write(db, "override", {"copy_from_namespace": "source", "encryption": {"mode": "default"}})
        store.write(
            db,
            "sharded",
            {"create_namespace": True, "schema": {"id": "uint"}, "sharding": {"num_shards": 2}},
        )
        store.write(db, "sharded", {"copy_from_namespace": "copy"})
        assert read_layout(db, "copy") == destination_layout
        assert read_layout(db, "override") == (4, None, None)
        assert read_layout(db, "sharded") == (2, *destination_layout[1:])
        ciphertext = db.execute(
            "SELECT body FROM docs JOIN payloads USING(pid) WHERE name='copy'"
        ).fetchone()[0]
        assert row["content"].encode() not in ciphertext

    with (
        pytest.raises(ValueError, match="Branch destination encryption"),
        store.transaction(write=True) as db,
    ):
        store.write(db, "branch", {"branch_from_namespace": "source"})
    assert store.snapshot("branch")[1] == []
    assert store.snapshot("copy")[1] == store.snapshot("override")[1] == [row]
    assert store.snapshot("sharded")[1] == [row]


def test_sdk_copy_configuration_accepts_nested_destination_encryption(tmp_path, monkeypatch):
    key_file(tmp_path, monkeypatch)
    store = Store(tmp_path / "reef.db")
    row = {"id": 1}
    body = {"copy_from_namespace": {"source_namespace": "source", "dest_encryption": ENCRYPTED}}
    with store.transaction(write=True) as db:
        store.write(db, "source", {"upsert_rows": [row]})
        store.write(db, "synchronous", body)
    complete(store, enqueue(store, "asynchronous", body))

    with store.transaction() as db:
        assert read_layout(db, "synchronous")[1] == read_layout(db, "asynchronous")[1] == "primary"
    assert store.snapshot("synchronous")[1] == store.snapshot("asynchronous")[1] == [row]

    with pytest.raises(ValueError, match="only once"):
        enqueue(store, "duplicate", {**body, "encryption": ENCRYPTED})
    with pytest.raises(ValueError, match="Only local namespaces"):
        enqueue(
            store,
            "remote",
            {"copy_from_namespace": {**body["copy_from_namespace"], "source_region": "x"}},
        )


def test_async_failed_rekey_rolls_back_partially_inserted_copy(tmp_path, monkeypatch):
    key_file(tmp_path, monkeypatch)
    store = Store(tmp_path / "reef.db")
    with store.transaction(write=True) as db:
        store.write(db, "source", {"upsert_rows": [{"id": 1}, {"id": 2}], "encryption": ENCRYPTED})
        store.write(
            db, "destination", {"create_namespace": True, "schema": {"id": "uint", "keep": "string"}}
        )
        db.execute("INSERT INTO pins(name,workers) VALUES('destination',2)")
        corrupt_key = str(list(store.documents(db, "source"))[-1]["id"])
        db.execute(
            "UPDATE payloads SET body=zeroblob(length(body)) WHERE pid IN "
            "(SELECT pid FROM docs WHERE name='source' AND key=?)",
            (corrupt_key,),
        )
    before = store.snapshot("destination")
    inserted = []
    insert = store.insert

    def track_insert(db, name, codec, key, raw, logical):
        insert(db, name, codec, key, raw, logical)
        inserted.append((name, key))

    monkeypatch.setattr(store, "insert", track_insert)
    token = enqueue(
        store,
        "destination",
        {
            "copy_from_namespace": "source",
            "encryption": {"mode": "default"},
            "sharding": {"num_shards": 3},
        },
    )
    complete(store, token)
    assert len(inserted) == 1
    assert store.snapshot("destination") == before
    with store.transaction() as db:
        result = json.loads(
            db.execute("SELECT result FROM operations WHERE token=?", (token,)).fetchone()[0]
        )
        assert result["result"]["error"]["status_code"] == 503
        assert read_layout(db, "destination") == (1, None, None)
        assert db.execute("SELECT workers FROM pins WHERE name='destination'").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM payloads").fetchone()[0] == 2
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("operation", ["copy_from_namespace", "branch_from_namespace"])
def test_copy_into_an_empty_namespace_preserves_destination_pin(tmp_path, operation):
    store = Store(tmp_path / "reef.db")
    row = {"id": 1, "content": "data"}
    with store.transaction(write=True) as db:
        store.write(db, "source", {"upsert_rows": [row]})
        store.write(
            db,
            "destination",
            {"create_namespace": True, "schema": {"id": "uint"}, "sharding": {"num_shards": 4}},
        )
        db.execute("INSERT INTO pins(name,workers) VALUES('destination',3)")
        before = db.execute("SELECT generation FROM pins WHERE name='destination'").fetchone()[0]
        store.write(db, "destination", {operation: "source"})
        pin = db.execute("SELECT workers,generation FROM pins WHERE name='destination'").fetchone()
        assert pin["workers"] == 3 and pin["generation"] != before
        assert read_layout(db, "destination") == (4, None, None)
    assert store.snapshot("destination")[1] == [row]


def test_pre_shard_database_migrates_existing_payload_references(tmp_path):
    original = Store(tmp_path / "reef.db")
    rows = [{"id": 1}, {"id": 2}]
    with original.transaction(write=True) as db:
        original.write(db, "source", {"upsert_rows": rows})
        original.write(db, "branch", {"branch_from_namespace": "source"})
        db.execute("DROP INDEX partitions")
        db.execute("ALTER TABLE docs DROP COLUMN shard")

    store = Store(original.path)
    with store.transaction(write=True) as db:
        store.write(db, "copy", {"copy_from_namespace": "source", "sharding": {"num_shards": 3}})
        db.execute("DELETE FROM namespaces WHERE name='source'")
        assert db.execute("SELECT count(*) FROM payloads").fetchone()[0] == 4
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert all(
            part == shard(key, 3)
            for key, part in db.execute("SELECT key,shard FROM docs WHERE name='copy'")
        )
    assert store.snapshot("branch")[1] == store.snapshot("copy")[1] == rows
