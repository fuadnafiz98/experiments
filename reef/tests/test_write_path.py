"""Point-lookup writes and embedding provider calls outside the SQLite write lock."""

import base64
import json
import random
import re
import sqlite3
import threading
from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import pytest
from conftest import open_store, verified, write
from fastapi.testclient import TestClient

from reef import attributes, bodies, index, ivf
from reef.api import create_app
from reef.layout import Codec, read_layout, shard
from reef.models import ModelUnavailable
from reef.store import Backpressure, Plan, Rows, Store, encode


def traced_write(store, name, body):
    statements = []
    with store.transaction(write=True) as db:
        db.set_trace_callback(statements.append)
        result = store.write(db, name, body)
    reads = [s for s in statements if "FROM docs JOIN payloads" in s]
    return result, sum(" AND key=" not in s for s in reads), reads


def state(store, name):
    with store.transaction() as db:
        info = store.info(db, name, optional=True)
        if info is None:
            return None
        rows = sorted(store.documents(db, name), key=lambda row: row["id"])
        return info["schema"], info["metric"], rows


@pytest.fixture
def populated(tmp_path):
    store = Store(tmp_path / "rows.db")
    rows = [{"id": i, "version": i % 5, "tag": f"t{i % 3}"} for i in range(300)]
    with store.transaction(write=True) as db:
        store.write(db, "ns", {"upsert_rows": rows})
    return store


@pytest.mark.parametrize(
    "body",
    [
        {"deletes": [3, 4, 999]},
        {"patch_rows": [{"id": 5, "version": 9}, {"id": 1000, "version": 1}]},
        {"patch_columns": {"id": [6, 7], "tag": ["x", "y"]}},
        {
            "upsert_rows": [{"id": 8, "version": 9}, {"id": 2000, "version": 1}],
            "upsert_condition": ["version", "Lt", {"$ref_new": "version"}],
        },
        {"patch_rows": [{"id": 9, "version": 9}], "patch_condition": ["version", "Lt", 4]},
        {"deletes": [10, 11], "delete_condition": ["version", "Eq", 0]},
        {"upsert_rows": [{"id": 12, "version": 1}], "deletes": [13, 15], "patch_rows": [{"id": 14}]},
    ],
)
def test_id_writes_use_point_lookups(populated, body):
    _, scans, reads = traced_write(populated, "ns", body)
    assert scans == 0
    assert reads and all(s.startswith("SELECT body FROM") and " AND key=" in s for s in reads)


@pytest.mark.parametrize(
    "body",
    [
        {"delete_by_filter": ["version", "Eq", 0]},
        {"patch_by_filter": {"filters": ["version", "Eq", 1], "patch": {"tag": "p"}}},
        {
            "delete_by_filter": ["version", "Eq", 0],
            "patch_by_filter": {"filters": ["version", "Eq", 1], "patch": {"tag": "p"}},
            "deletes": [2, 3],
            "patch_rows": [{"id": 4, "version": 7}],
        },
        {"schema": {"tag": {"drop": True}}},
    ],
)
def test_filter_writes_scan_once(populated, body):
    _, scans, _ = traced_write(populated, "ns", body)
    assert scans == 1


def test_plain_upserts_read_nothing(populated):
    result, _, reads = traced_write(
        populated, "ns", {"upsert_rows": [{"id": 1, "version": 2}], "upsert_columns": {"id": [2]}}
    )
    assert result["rows_upserted"] == 2 and reads == []


def test_point_lookup_billing(populated):
    result, _, _ = traced_write(
        populated, "ns", {"patch_rows": [{"id": 1, "version": 3}], "return_affected_ids": True}
    )
    query = result["billing"]["query"]
    assert query["billable_logical_bytes_queried"] == query["billable_logical_bytes_returned"] > 0
    result, _, _ = traced_write(
        populated, "ns", {"patch_by_filter": {"filters": ["id", "Eq", 2], "patch": {"version": 1}}}
    )
    assert result["billing"]["query"]["billable_logical_bytes_queried"] > 299 * 4


def test_ids_of_another_type_do_not_match(tmp_path):
    store = Store(tmp_path / "types.db")
    with store.transaction(write=True) as db:
        store.write(db, "ns", {"upsert_rows": [{"id": 1, "v": 1}]})
        store.insert(db, "ns", Codec((1, None, None), {}), "7", encode({"id": "7", "v": 7}))
        rows = Rows(db, "ns", Codec((1, None, None), {}))
        assert rows.get(7) is None and 7 not in rows and rows.get("7") == {"id": "7", "v": 7}
        assert set(rows) == {1, "7"} and rows.get(7) is None
    for body in (
        {"deletes": [7]},
        {"patch_rows": [{"id": 7, "v": 9}]},
        {"deletes": [7], "delete_condition": ["v", "Eq", 7]},
    ):
        with store.transaction(write=True) as db:
            assert store.write(db, "ns", body)["rows_affected"] == 0
    with store.transaction() as db:
        assert {row["id"] for row in store.documents(db, "ns")} == {1, "7"}
    with store.transaction(write=True) as db:
        result = store.write(
            db,
            "ns",
            {
                "upsert_rows": [{"id": 7, "v": 9}],
                "upsert_condition": ["v", "Eq", 100],
                "return_affected_ids": True,
            },
        )
    assert result["upserted_ids"] == [7]
    with store.transaction() as db:
        assert sorted(map(json.dumps, store.documents(db, "ns"))) == [
            '{"id": 1, "v": 1}',
            '{"id": 7, "v": 9}',
        ]


def random_request(rng):
    fresh = rng.sample(range(12), 12)

    def take(count):
        ids = fresh[:count]
        del fresh[:count]
        return ids

    def row(row_id):
        doc = {"id": row_id}
        for name in ("version", "tag"):
            if rng.random() < 0.7:
                doc[name] = rng.randrange(6) if name == "version" else rng.choice(["a", "b", None])
        return doc

    def condition():
        return rng.choice(
            [
                ["version", "Lt", {"$ref_new": "version"}],
                ["tag", "Eq", "a"],
                ["Or", [["version", "Gte", 3], ["tag", "Eq", None]]],
            ]
        )

    body = {}
    if rng.random() < 0.5:
        body["upsert_rows"] = [row(i) for i in take(rng.randrange(4))]
    if rng.random() < 0.2:
        ids = take(rng.randrange(1, 4))
        body["upsert_columns"] = {"id": ids, "version": [rng.randrange(6) for _ in ids]}
    if rng.random() < 0.4:
        body["patch_rows"] = [
            {k: v for k, v in row(i).items() if k != "version" or rng.random() < 0.5}
            for i in take(rng.randrange(1, 4))
        ]
    if rng.random() < 0.2:
        ids = take(rng.randrange(1, 4))
        body["patch_columns"] = {"id": ids, "tag": [rng.choice(["a", "c"]) for _ in ids]}
    if rng.random() < 0.4:
        body["deletes"] = take(rng.randrange(1, 4))
    if rng.random() < 0.2:
        body["delete_by_filter"] = ["version", rng.choice(["Eq", "Lt"]), rng.randrange(4)]
        if rng.random() < 0.3:
            body["delete_by_filter_allow_partial"] = True
    if rng.random() < 0.2:
        body["patch_by_filter"] = {
            "filters": ["tag", "Eq", rng.choice(["a", "b"])],
            "patch": {"version": rng.randrange(6)},
        }
        if rng.random() < 0.3:
            body["patch_by_filter_allow_partial"] = True
    for name in ("upsert_condition", "patch_condition", "delete_condition"):
        if rng.random() < 0.25:
            body[name] = condition()
    if rng.random() < 0.05:
        body["schema"] = {"tag": {"drop": True}}
    if rng.random() < 0.05:
        body.setdefault("deletes", []).append("wrong-type")
    if rng.random() < 0.5:
        body["return_affected_ids"] = True
    return body or {"deletes": [rng.randrange(12)]}


def comparable(result):
    if isinstance(result, dict):
        result = json.loads(json.dumps(result))
        result.pop("performance", None)
        result.get("billing", {}).get("query", {}).pop("billable_logical_bytes_queried", None)
    return result


def outcome(store, body):
    try:
        with store.transaction(write=True) as db:
            return comparable(store.write(db, "ns", body))
    except ValueError as exc:
        return type(exc).__name__, str(exc)


@pytest.mark.parametrize("seed", [3, 17])
def test_lazy_rows_match_full_scan(tmp_path, seed):
    rng = random.Random(seed)
    lazy, eager = Store(tmp_path / "lazy.db"), Store(tmp_path / "eager.db")
    seed_rows = {"upsert_rows": [{"id": i, "version": i % 6, "tag": "ab"[i % 2]} for i in range(12)]}
    with patch.dict("reef.writes.FILTER_LIMITS", {"delete_by_filter": 2, "patch_by_filter": 2}):
        for step in range(200):
            body = seed_rows if step % 50 == 0 else random_request(rng)
            with patch.object(Rows, "_eager", True):
                expected = outcome(eager, body)
            assert outcome(lazy, body) == expected, (step, body)
            assert state(lazy, "ns") == state(eager, "ns"), (step, body)


@pytest.fixture
def keyed(tmp_path, monkeypatch):
    keyfile = tmp_path / "keys"
    keyfile.write_text(json.dumps({"k": base64.b64encode(bytes(range(32))).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keyfile))


@pytest.mark.parametrize(
    "layout",
    [
        {"encryption": {"mode": "customer-managed", "key_name": "k"}},
        {"sharding": {"num_shards": 5}},
        {"encryption": {"mode": "customer-managed", "key_name": "k"}, "sharding": {"num_shards": 3}},
    ],
)
def test_point_writes_on_encrypted_and_sharded_namespaces(tmp_path, keyed, layout):
    store = Store(tmp_path / "layout.db")
    rows = [{"id": i, "secret": f"plaintext-{i}", "n": i} for i in range(40)]
    with store.transaction(write=True) as db:
        store.write(db, "ns", {"upsert_rows": rows, **layout})
    for body in (
        {"deletes": [1, 2, 99]},
        {"patch_rows": [{"id": 3, "secret": "patched-3"}, {"id": 98, "n": 0}]},
        {"deletes": [4, 5], "delete_condition": ["n", "Eq", 4]},
        {"patch_rows": [{"id": 6, "n": 60}], "patch_condition": ["n", "Lt", 6]},
        {"upsert_rows": [{"id": 7, "n": 70}], "upsert_condition": ["n", "Gt", 7]},
    ):
        _, scans, _ = traced_write(store, "ns", body)
        assert scans == 0
    expected = {row["id"]: row for row in rows if row["id"] not in (1, 2, 4)}
    expected[3] = {**expected[3], "secret": "patched-3"}
    assert state(store, "ns")[2] == [expected[i] for i in sorted(expected)]
    with store.transaction() as db:
        count = read_layout(db, "ns")[0]
        assert count == layout.get("sharding", {"num_shards": 1})["num_shards"]
        for key, part in db.execute("SELECT key,shard FROM docs WHERE name='ns'"):
            assert part == shard(key, count)
        if "encryption" in layout:
            for (body,) in db.execute("SELECT body FROM payloads"):
                assert b"plaintext" not in body and b"patched" not in body


class Provider:
    """A local embedding server whose first calls can be held on an event."""

    def __init__(self, path):
        self.path = path
        self.requests = []
        self.release = threading.Event()
        self.release.set()
        self.waiting = threading.Event()
        self.status = 200
        self.lock_free = []
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                provider.requests.append(data)
                provider.lock_free.append(provider.writable())
                provider.waiting.set()
                provider.release.wait(30)
                if provider.status != 200:
                    self.send_response(provider.status)
                    self.send_header("Retry-After", "7")
                    self.end_headers()
                    return
                dims = data["dimensions"]
                vectors = [
                    {"index": i, "embedding": [(len(text) + j) % 5 + 1.0 for j in range(dims)]}
                    for i, text in enumerate(data["input"])
                ]
                raw = json.dumps({"data": vectors, "usage": {"prompt_tokens": 3}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)

    def writable(self):
        try:
            with sqlite3.connect(self.path, timeout=0) as db:
                db.execute("BEGIN IMMEDIATE")
                db.rollback()
            return True
        except sqlite3.OperationalError:
            return False

    def hold(self):
        self.release.clear()
        self.waiting.clear()


@pytest.fixture
def provider(tmp_path, monkeypatch):
    server = Provider(tmp_path / "embed.db")
    thread = threading.Thread(target=server.server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("REEF_EMBED_URL", f"http://127.0.0.1:{server.server.server_port}/v1/embeddings")
    models = {
        name: {"default_dims": dims, "default_dtype": "f32"} for name, dims in (("m4", 4), ("m3", 3))
    }
    monkeypatch.setenv("REEF_EMBED_MODELS", json.dumps(models))
    monkeypatch.setenv("REEF_MODEL_RETRIES", "0")
    yield server
    server.release.set()
    server.server.shutdown()
    server.server.server_close()


@contextmanager
def background(fn, *args):
    outcome = {}

    def run():
        try:
            outcome["result"] = fn(*args)
        except Exception as exc:
            outcome["error"] = exc

    thread = threading.Thread(target=run)
    thread.start()
    yield thread, outcome
    thread.join(30)
    assert not thread.is_alive()


EMBEDDED = {"schema": {"text": {"embed": "m4"}}}


def test_stalled_provider_blocks_no_writers(provider):
    store = Store(provider.path)
    store.submit("a", {**EMBEDDED, "upsert_rows": [{"id": 1, "text": "first"}]})
    provider.hold()
    with background(store.submit, "a", {"upsert_rows": [{"id": 2, "text": "second"}]}) as (
        thread,
        outcome,
    ):
        assert provider.waiting.wait(10)
        store.submit("b", {"upsert_rows": [{"id": 1, "n": 1}]})
        store.submit("a", {"upsert_rows": [{"id": 3, "embed_text": [1, 2, 3, 4], "text": "own"}]})
        with store.transaction(write=True) as db:
            store.write(db, "b", {"deletes": [1]})
        assert thread.is_alive() and not provider.release.is_set()
        provider.release.set()
    assert outcome["result"]["performance"]["embedding_tokens"] == 3
    assert provider.lock_free == [True, True]
    assert [len(r["input"]) for r in provider.requests] == [1, 1]
    rows = {row["id"]: row for row in state(store, "a")[2]}
    assert rows.keys() == {1, 2, 3} and rows[3]["embed_text"] == [1, 2, 3, 4]
    assert len(rows[2]["embed_text"]) == 4


def test_concurrent_embedding_change_reprepares(provider):
    store = Store(provider.path)
    store.submit("a", {**EMBEDDED, "upsert_rows": [{"id": 1, "text": "first"}]})
    provider.hold()
    with background(store.submit, "a", {"upsert_rows": [{"id": 2, "text": "second"}]}) as (_, outcome):
        assert provider.waiting.wait(10)
        with store.transaction(write=True) as db:
            db.execute("DELETE FROM namespaces WHERE name='a'")
        store.submit(
            "a",
            {
                "schema": {"text": {"embed": "m3"}},
                "upsert_rows": [{"id": 9, "text": "x", "embed_text": [1, 0, 0]}],
            },
        )
        provider.release.set()
    assert "error" not in outcome, outcome
    assert [(r["model"], r["dimensions"]) for r in provider.requests] == [
        ("m4", 4),
        ("m4", 4),
        ("m3", 3),
    ]
    schema, _, rows = state(store, "a")
    assert schema["embed_text"]["type"] == "[3]f32"
    assert [row["id"] for row in rows] == [2, 9]
    assert all(len(row["embed_text"]) == 3 for row in rows)


def test_read_only_while_embedding(provider):
    store = Store(provider.path)
    store.submit("a", {**EMBEDDED, "upsert_rows": [{"id": 1, "text": "first"}]})
    before = state(store, "a")
    provider.hold()
    with background(store.submit, "a", {"upsert_rows": [{"id": 2, "text": "second"}]}) as (_, outcome):
        assert provider.waiting.wait(10)
        with store.transaction(write=True) as db:
            db.execute("UPDATE namespaces SET read_only=1 WHERE name='a'")
        provider.release.set()
    assert "read-only" in str(outcome["error"])
    assert state(store, "a") == before


@pytest.mark.parametrize("status", [500, 429])
def test_provider_failure_commits_nothing(provider, status):
    store = Store(provider.path)
    store.submit("a", {**EMBEDDED, "upsert_rows": [{"id": 1, "text": "first"}]})
    before = state(store, "a")
    provider.status = status
    for name, body in (
        ("a", {"schema": {"other": "string"}, "upsert_rows": [{"id": 2, "text": "second"}]}),
        ("new", {**EMBEDDED, "upsert_rows": [{"id": 1, "text": "x"}]}),
    ):
        with pytest.raises(ModelUnavailable):
            store.submit(name, body)
    assert state(store, "a") == before and state(store, "new") is None
    assert provider.lock_free == [True, True, True]


def test_one_provider_call_and_supplied_vectors_stay_local(provider):
    store = Store(provider.path)
    result = store.submit(
        "a",
        {
            **EMBEDDED,
            "upsert_columns": {
                "id": [1, 2, 3],
                "text": ["one", "two", "three"],
                "embed_text": [None, [4, 3, 2, 1], None],
            },
            "upsert_rows": [{"id": 4, "text": "four", "$embed_text": [1, 1, 1, 1]}],
        },
    )
    assert result["rows_upserted"] == 4 and result["performance"]["embedding_tokens"] == 3
    assert [r["input"] for r in provider.requests] == [["one", "three"]]
    rows = {row["id"]: row["embed_text"] for row in state(store, "a")[2]}
    assert rows[2] == [4, 3, 2, 1] and rows[4] == [1, 1, 1, 1] and len(rows[1]) == 4


def test_backpressure_rejects_before_embedding(provider, monkeypatch):
    monkeypatch.setenv("REEF_WRITE_BYTES_PER_SECOND", "1")
    store = Store(provider.path, clock=lambda: 100)
    store.submit("a", {**EMBEDDED, "upsert_rows": [{"id": 1, "embed_text": [1, 2, 3, 4], "text": "x"}]})
    with pytest.raises(Backpressure):
        store.submit("a", {"upsert_rows": [{"id": 2, "text": "second"}]})
    assert provider.requests == []


def test_retries_are_bounded(provider, monkeypatch):
    monkeypatch.setenv("REEF_EMBED_CACHE_BYTES", "0")
    store = Store(provider.path)
    signatures = iter(range(100))
    monkeypatch.setattr("reef.store.embed_signature", lambda schema: str(next(signatures)))
    with pytest.raises(sqlite3.OperationalError):
        store.submit("a", {**EMBEDDED, "upsert_rows": [{"id": 1, "text": "x"}]})
    assert len(provider.requests) == 3 and state(store, "a") is None


def test_http_embedding_errors(provider, tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_EMBED_MAX_BATCH_SIZE", "2")
    app = create_app(tmp_path / "http.db", "k")
    with TestClient(app, headers={"Authorization": "Bearer k"}) as client:

        def post(body, path="/v2/namespaces/h"):
            return client.post(path, json=body)

        ok = post({**EMBEDDED, "upsert_rows": [{"id": 1, "text": "one"}]})
        assert ok.status_code == 200 and ok.json()["performance"]["embedding_tokens"] == 3
        assert "embedding_ms" in ok.json()["performance"]
        legacy = post({"upserts": [{"id": 5, "attributes": {"text": "five"}}]}, "/v1/namespaces/h")
        assert legacy.status_code == 200 and legacy.json()["performance"]["embedding_tokens"] == 3
        for body, message in (
            ({"upsert_rows": [{"id": 2, "text": " "}]}, "Provide nonempty text"),
            (
                {"upsert_rows": [{"id": 2, "text": "t", "embed_text": [1] * 4, "$embed_text": [1] * 4}]},
                "Specify only one",
            ),
            ({"upsert_rows": [{"id": i, "text": "t"} for i in range(3)]}, "At most 2"),
            (
                {"schema": {"other": {"embed": "nope"}}, "upsert_rows": [{"id": 2, "other": "t"}]},
                "Unknown",
            ),
        ):
            response = post(body)
            assert response.status_code == 400 and message in response.json()["error"], response.text
        provider.status = 500
        assert post({"upsert_rows": [{"id": 3, "text": "x"}]}).status_code == 502
        provider.status = 429
        busy = post({"upsert_rows": [{"id": 3, "text": "x"}]})
        assert busy.status_code == 429 and busy.headers["Retry-After"] == "7"
        rows = client.post(
            "/v2/namespaces/h/query", json={"rank_by": ["id", "asc"], "top_k": 10}
        ).json()["rows"]
        assert [row["id"] for row in rows] == [1, 5]


TEXT = {"type": "string", "full_text_search": True, "filterable": True}
MAIL = {
    "distance_metric": "cosine_distance",
    "schema": {
        "id": "string",
        "vector": "[2]f32",
        "title": TEXT,
        "body": {"type": "string", "full_text_search": {"stemming": True}},
        "channel": "string",
        "tags": "[]string",
        "rank": "int",
        "size": "uint",
        "score": "float",
        "at": "datetime",
    },
}
IDS = [
    "it's",
    'say "x"',
    "100%",
    "a_b",
    "back\\slash",
    "new\nline",
    "é",
    "e\u0301",
    "10",
    "9",
    "nul\x00end",
]
IDS += [f"m{n}" for n in range(60)]


def mail_value(rng, name):
    """Return a random value of one attribute of MAIL; often null, and from few values, so it repeats."""
    if rng.random() < 0.15:
        return None
    if name in ("title", "body"):
        return " ".join(rng.choices(["boat", "Boats", "mast", "café", "it's", ""], k=rng.randrange(7)))
    return rng.choice(
        {
            "channel": ["c1", "c2", "c3", "x" * 300],
            "tags": [[], ["a"], ["a", "b"], ["b", "b"]],
            "rank": [-1, 0, 7],
            "size": [0, 5, 2**64 - 1],
            "score": [0.30000000000000004, -0.0, 2.5],
            "at": ["2026-01-01T00:00:00Z", "2026-01-01T02:00:00.123456+01:00"],
        }[name]
    )


def mail_values(rng):
    names = ["title", "body", "channel", "tags", "rank", "size", "score", "at"]
    return {name: mail_value(rng, name) for name in rng.sample(names, rng.randrange(5))}


def mail_write(rng):
    """Return a random write to a namespace created with MAIL; some are refused."""
    ids = rng.sample(IDS, len(IDS))

    def take(most):
        return [ids.pop() for _ in range(rng.randrange(1, most))]

    def row(row_id):
        vector = [float(rng.randrange(3)), float(rng.randrange(1, 4))]
        return {"id": row_id, "vector": vector, **mail_values(rng)}

    body = {}
    kinds = ["upsert_rows", "upsert_columns", "patch_rows", "patch_columns", "patch_by_filter"]
    for kind in rng.choices([*kinds, "deletes", "delete_by_filter"], k=rng.choice([1, 1, 2, 3])):
        if kind == "upsert_rows":
            body[kind] = [row(row_id) for row_id in take(20)]
        elif kind == "upsert_columns":
            rows = [row(row_id) for row_id in take(5)]
            body[kind] = {name: [one.get(name) for one in rows] for name in ("id", "vector", "rank")}
        elif kind == "patch_rows":
            body[kind] = [{"id": row_id, **mail_values(rng)} for row_id in take(20)]
        elif kind == "patch_columns":
            found, name = take(9), rng.choice(["channel", "title", "rank"])
            body[kind] = {"id": found, name: [mail_value(rng, name) for _ in found]}
        elif kind == "patch_by_filter":
            filters = ["channel", "Eq", rng.choice(["c1", "c2"])]
            body[kind] = {"filters": filters, "patch": mail_values(rng)}
        elif kind == "deletes":
            body[kind] = take(6)
        else:
            body[kind] = ["And", [["rank", "Eq", 7], ["channel", "Eq", rng.choice(["c1", "c3"])]]]
    if rng.random() < 0.1:
        body["patch_condition"] = ["rank", "Gte", 0]
    if rng.random() < 0.1:
        body["schema"] = rng.choice(
            [
                {"channel": {"type": "string", "filterable": rng.random() < 0.5}},
                {"rank": {"type": "int", "filterable": rng.random() < 0.5}},
                {"title": {**TEXT, "full_text_search": rng.random() < 0.5}},
                {"title": {**TEXT, "full_text_search": {"case_sensitive": rng.random() < 0.5}}},
                {"score": {"drop": True}},
                {"extra": "string"},
            ]
        )
    if rng.random() < 0.05:
        body.setdefault("deletes", []).append(7)
    return body


def tables(store, but=()):
    """Return the rows of every table, without what differs between any two runs of the same writes."""
    clocks = {"created", "updated", "last_write_at"}
    found = {}
    with store.transaction() as db:
        names = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        for (table,) in names:
            rows = db.execute(f"SELECT * FROM {table}").fetchall()
            random_ids = {"index_meta": {"identity"}, "field_sets": {"target"}}
            hidden = clocks | random_ids.get(table, set()) | set(but)
            found[table] = sorted(
                repr([(name, row[name]) for name in row.keys() if name not in hidden]) for row in rows
            )
    return found


def stored_vectors(store):
    """Return the vector of each document of the namespace, by key."""
    with store.transaction() as db:
        return {str(row["id"]): row.get("vector") for row in store.documents(db, "ns")}


def logged_vectors(store):
    """Return the keys that the log of changed vectors names for the last write."""
    sql = "SELECT key FROM vector_changes JOIN namespace_sizes USING(name,rev) WHERE name='ns'"
    with store.transaction() as db:
        return {key for (key,) in db.execute(sql)}


@contextmanager
def row_by_row():
    """Write one row per statement, and index a patched row like a new one."""
    with (
        patch.object(attributes, "WRITE_BATCH", 1),
        patch("reef.store.patched_attributes", lambda body, schema: None),
    ):
        yield


@pytest.mark.parametrize("body_format", bodies.FORMATS)
@pytest.mark.parametrize("size", [3, 500])
@pytest.mark.parametrize("seed", [5, 23])
def test_batched_writes_store_what_row_by_row_writes_store(
    tmp_path, monkeypatch, small, seed, size, body_format
):
    monkeypatch.setattr(attributes, "WRITE_BATCH", size)
    rng = random.Random(seed)
    batched = open_store(tmp_path / "batched.db", body_format)
    single = open_store(tmp_path / "single.db", body_format)
    answered = 0
    for step in range(120):
        if step % 40 == 0:
            for store in (batched, single):
                with store.transaction(write=True) as db:
                    db.execute("DELETE FROM namespaces WHERE name='ns'")
            rows = [{"id": row_id, "vector": [1.0, 2.0], **mail_values(rng)} for row_id in IDS]
            body = {**MAIL, "upsert_rows": rows}
        else:
            body = mail_write(rng)
        with row_by_row():
            expected = outcome(single, body)
        before = stored_vectors(batched)
        assert outcome(batched, body) == expected, (step, body)
        after = stored_vectors(batched)
        changed = {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}
        if changed:
            assert logged_vectors(batched) == changed, (step, body)
        answered += isinstance(expected, dict)
        assert tables(batched) == tables(single), (step, body)
        assert verified(batched, "ns") == [], (step, body)
    assert answered > 80


def test_patches_leave_the_index_of_a_rebuilt_copy(tmp_path):
    rng = random.Random(41)
    store = Store(tmp_path / "patched.db")
    rows = [{"id": row_id, "vector": [1.0, 2.0], **mail_values(rng)} for row_id in IDS]
    write(store, "ns", {**MAIL, "upsert_rows": rows})
    for _ in range(40):
        write(store, "ns", {"patch_rows": [{"id": i, **mail_values(rng)} for i in rng.sample(IDS, 9)]})
    counters = ("rev", "changes")
    before = tables(store, but=counters)
    logged = {table: before.pop(table) for table in ivf.LOG_TABLES}
    assert logged["vector_changes"]
    with store.transaction(write=True) as db:
        index.rebuild(store, db, "ns")
    after = tables(store, but=counters)
    assert {table: after.pop(table) for table in ivf.LOG_TABLES} == dict.fromkeys(ivf.LOG_TABLES, [])
    assert after == before


def index_statements(store, body):
    """Return the SQL of a write that touches the derived index, without its values."""
    statements = []
    with store.transaction(write=True) as db:
        db.set_trace_callback(statements.append)
        store.write(db, "ns", body)
    targets = [re.match(r"(?:INSERT|DELETE).*? (?:INTO|FROM) (\w+)", sql) for sql in statements]
    written = Counter(found[1] for found in targets if found)
    return {
        table: written[table] for table in ("payloads", "attrs", "ordered", "postings", "vectors", "ivf")
    }


def test_a_batch_takes_one_statement_per_table(tmp_path):
    store = Store(tmp_path / "batch.db")

    def rows(first):
        return [
            {"id": f"r{first + n}", "vector": [1.0, float(first + n)], "title": "mast", "rank": n}
            for n in range(200)
        ]

    write(store, "ns", {**MAIL, "upsert_rows": rows(0)})
    counts = index_statements(store, {"upsert_rows": rows(1000)})
    assert counts["payloads"] == counts["vectors"] == counts["ivf"] == 1
    assert counts["postings"] == counts["ordered"] == counts["attrs"] == 2


@pytest.mark.parametrize("body_format", bodies.FORMATS)
def test_a_patch_touches_only_the_index_of_its_attributes(tmp_path, body_format):
    store = open_store(tmp_path / "patch.db", body_format)
    rows = [{"id": f"r{n}", "vector": [1.0, float(n)], "title": "mast", "rank": n} for n in range(20)]
    plain = {name: kind for name, kind in MAIL["schema"].items() if name not in ("score", "at")}
    write(store, "ns", {**MAIL, "schema": plain, "upsert_rows": rows})
    everything = {"filters": ["rank", "Gte", 0], "patch": {"channel": "c1"}}
    counts = index_statements(store, {"patch_by_filter": everything})
    assert counts == {"payloads": 1, "attrs": 0, "ordered": 2, "postings": 0, "vectors": 0, "ivf": 0}
    counts = index_statements(store, {"patch_rows": [{"id": "r1", "flag": True}]})
    assert counts["attrs"] and counts["ordered"] == 0
    counts = index_statements(store, {"patch_rows": [{"id": "r1", "flag": False}]})
    assert counts["attrs"] == 2 and counts["ordered"] == 0
    counts = index_statements(store, {"patch_rows": [{"id": "r1", "rank": 5}]})
    assert counts["ordered"] == 2 and counts["attrs"] == counts["postings"] == 0
    assert index_statements(store, {"patch_rows": [{"id": "r1"}]})["attrs"] == 0
    counts = index_statements(store, {"upsert_rows": rows[2:5]})
    assert counts["postings"] == 2 and counts["vectors"] == counts["ivf"] == 0
    counts = index_statements(
        store, {"upsert_rows": [{**rows[2], "title": "sail"}], "patch_rows": [{"id": "r1", "rank": 6}]}
    )
    assert counts["postings"] == 2
    assert verified(store, "ns") == []


def test_a_patch_indexes_what_validation_rewrites_in_the_rest_of_the_row(tmp_path):
    """Check a patch of documents written past the API, whose values validation puts in another form."""
    store = Store(tmp_path / "forms.db")
    kinds = {"id": "uint", "f": "float", "d": "datetime", "g": "uuid", "gs": "[]uuid", "v": "[2]f16"}
    uuid = "ABCDEF00-0000-0000-0000-000000000000"
    odd = {"id": 1, "tag": "a", "f": 3, "d": "2026-01-01", "g": uuid, "gs": [uuid], "v": [0.1, 1.0]}
    with store.transaction(write=True) as db:
        first = {"id": 1, "v": [1.0, 1.0], "tag": "a"}
        store.write(
            db, "ns", {"distance_metric": "cosine_distance", "schema": kinds, "upsert_rows": [first]}
        )
        info = store.info(db, "ns")
        layout = info["schema"], info["metric"]
        store._persist(db, "ns", {}, Plan(layout, *layout, {1: odd}, [], {}, True))
    assert verified(store, "ns") == []
    write(store, "ns", {"patch_rows": [{"id": 1, "tag": "b"}]})
    assert state(store, "ns")[2][0]["g"] == uuid.lower()
    assert verified(store, "ns") == []


@pytest.mark.parametrize("rows", [499, 500, 501, 1000, 1203])
def test_batches_around_the_statement_size(tmp_path, rows):
    store = Store(tmp_path / "large.db")
    docs = [{"id": n, "vector": [1.0, float(n)], "tag": f"t{n % 3}"} for n in range(rows)]
    write(store, "ns", {"distance_metric": "cosine_distance", "upsert_rows": docs})
    write(store, "ns", {"patch_columns": {"id": list(range(rows)), "tag": ["new"] * rows}})
    assert verified(store, "ns") == []
    with store.transaction() as db:
        assert db.execute("SELECT count(*),count(DISTINCT pid) FROM docs").fetchone()[:] == (rows, rows)
        assert [
            row[0] for row in db.execute("SELECT DISTINCT value FROM ordered WHERE field='tag'")
        ] == ["new"]
    assert write(store, "ns", {"deletes": list(range(rows + 5))})["rows_deleted"] == rows
    with store.transaction() as db:
        for table in ("docs", "payloads", "attrs", "ordered", "vectors", "ivf"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


@pytest.mark.parametrize("table", ["payloads", "docs", "attrs", "ordered", "postings", "ivf"])
def test_a_batch_that_fails_in_its_last_row_stores_nothing(tmp_path, table):
    store = Store(tmp_path / "failing.db")
    row = {"vector": [1.0, 2.0], "title": "mast", "channel": "c1"}
    write(store, "ns", {**MAIL, "upsert_rows": [{"id": "kept", **row}]})
    column, value = {"payloads": ("body", "last")}.get(table, ("key", "last"))
    condition = f"instr(new.{column},'{value}')" if table == "payloads" else f"new.{column}='{value}'"
    with store.transaction(write=True) as db:
        db.execute(
            f"CREATE TRIGGER fail BEFORE INSERT ON {table} WHEN {condition} "
            "BEGIN SELECT RAISE(ABORT,'refused'); END"
        )
    before = tables(store)
    docs = [{"id": f"d{n}", **row} for n in range(700)] + [{"id": "last", **row}]
    with pytest.raises(sqlite3.IntegrityError, match="refused"):
        write(store, "ns", {"upsert_rows": docs})
    assert tables(store) == before
    assert verified(store, "ns") == []


def test_duplicate_ids_are_rejected_before_any_statement(tmp_path):
    store = Store(tmp_path / "duplicates.db")
    write(store, "ns", {"upsert_rows": [{"id": 1, "v": 1}]})
    with store.transaction(write=True) as db:
        statements = []
        db.set_trace_callback(statements.append)
        with pytest.raises(ValueError, match="duplicate document ID"):
            store.write(db, "ns", {"upsert_rows": [{"id": 2, "v": 1}, {"id": 2, "v": 2}]})
    assert not [sql for sql in statements if sql.startswith(("INSERT", "DELETE", "UPDATE"))]
