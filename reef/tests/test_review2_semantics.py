"""Query semantics and access rules that a client can observe."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from reef import ann, deadline, models, readers
from reef.api import create_app
from reef.deadline import QueryTimeout
from reef.query import query
from reef.ranking import rank
from reef.source import IndexedSource
from reef.store import Store

KEY = "review2-key"


@pytest.fixture
def client(tmp_path):
    """Yield an admin client on a fresh database."""
    app = create_app(tmp_path / "review2.db", KEY)
    with TestClient(app, headers={"Authorization": f"Bearer {KEY}"}) as test_client:
        yield test_client


INT_ROWS = [{"id": 0, "i": 10, "u": 10}, {"id": 1, "i": 7, "u": 7}]
INT_SCHEMA = {"i": "int", "u": "uint"}


def _aggregate(rows, schema, expr):
    """Run one aggregate expression and return its value."""
    return query(rows, {"aggregate_by": {"s": expr}}, schema, None)["aggregations"]["s"]


@pytest.mark.parametrize(
    "expr",
    [
        ["Mul", "i", 0.5],
        ["Mul", 0.5, "i"],
        ["Div", "i", 0.4],
        ["Add", "i", 1.5],
        ["Mul", "u", 2.5],
        ["Mul", "i", float("inf")],
    ],
)
def test_fractional_literal_with_integer_operand_is_rejected(expr):
    with pytest.raises(ValueError, match="fractional literal"):
        _aggregate(INT_ROWS, INT_SCHEMA, ["Distinct", expr])


def test_integral_float_literal_and_cast_still_work():
    assert _aggregate(INT_ROWS, INT_SCHEMA, ["Distinct", ["Mul", "i", 2.0]]) == [14, 20]
    halved = ["Distinct", ["Mul", ["Cast", "float", "i"], 0.5]]
    assert _aggregate(INT_ROWS, INT_SCHEMA, halved) == [3.5, 5.0]


@pytest.mark.parametrize(("kind", "value"), [("int", 2**63 - 1), ("int", -(2**63)), ("uint", 2**64 - 1)])
def test_integer_sum_is_range_checked(kind, value):
    schema = {"n": kind}
    assert _aggregate([{"id": 0, "n": value}], schema, ["Sum", "n"]) == value
    rows = [{"id": key, "n": value} for key in range(3)]
    with pytest.raises(ValueError, match=f"64-bit {kind}"):
        _aggregate(rows, schema, ["Sum", "n"])
    grouped = {"aggregate_by": {"s": ["Sum", "n"]}, "group_by": ["n"]}
    with pytest.raises(ValueError, match=f"64-bit {kind}"):
        query(rows, grouped, schema, None)


SIGNED_ROWS = [
    {"id": 0, "n": -2, "txt": "coral"},
    {"id": 1, "n": 3, "txt": "kelp"},
    {"id": 2, "n": 1, "txt": "coral coral"},
]
SIGNED_SCHEMA = {"n": "int", "txt": {"type": "string", "full_text_search": True}}


def test_max_requires_nonnegative_literal_to_protect_signed_attribute():
    attribute = ["Attribute", "n"]
    bm25 = ["txt", "BM25", "coral"]
    for expression in (
        ["Max", [attribute]],
        ["Max", [-1, attribute]],
        ["Max", [bm25, attribute]],
        ["Sum", [bm25, ["Max", [attribute]]]],
        ["Sum", [attribute]],
    ):
        with pytest.raises(ValueError, match="protected signed"):
            rank(SIGNED_ROWS, expression, SIGNED_SCHEMA, None)

    assert [
        (row["id"], score)
        for row, score in rank(SIGNED_ROWS, ["Max", [0, attribute]], SIGNED_SCHEMA, None)
    ] == [(1, 3), (2, 1)]
    ranked = rank(SIGNED_ROWS, ["Max", [0, attribute, bm25]], SIGNED_SCHEMA, None)
    assert {row["id"] for row, _ in ranked} == {0, 1, 2}
    assert all(score > 0 for _, score in ranked)


@pytest.mark.parametrize(
    ("knn", "ann", "expected"),
    [(8, 0, 200), (9, 0, 400), (7, 2, 200), (7, 3, 400), (0, 16, 200), (0, 17, 400)],
)
def test_multi_query_enforces_combined_slot_limit(client, knn, ann, expected):
    ns = "/v2/namespaces/knn"
    assert client.post(ns, json={"upsert_rows": [{"id": 1, "v": [1.0, 0.0]}]}).status_code == 200
    spec = {"filters": ["id", "Gte", 0], "top_k": 1}
    request = {
        "queries": [spec | {"rank_by": ["v", "kNN", [1.0, 0.0]]}] * knn
        + [spec | {"rank_by": ["v", "ANN", [1.0, 0.0]]}] * ann
    }
    response = client.post(ns + "/query", json=request)
    assert response.status_code == expected, response.text
    if expected == 200:
        assert len(response.json()["results"]) == knn + ann
    else:
        assert "more than 16 slots" in response.json()["error"]


SLOW_FILTER = ["missing", "In", list(range(20_000))]


def _slow_rows(count):
    """Return rows whose scan against SLOW_FILTER takes seconds without a deadline."""
    return [{"id": key, "n": key} for key in range(count)]


def test_query_deadline_stops_a_slow_filter_scan(monkeypatch):
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "0.05")
    body = {"rank_by": ["id", "asc"], "top_k": 10, "filters": SLOW_FILTER}
    started = time.monotonic()
    with pytest.raises(QueryTimeout):
        query(_slow_rows(5_000), body, {"n": "int"}, None)
    assert time.monotonic() - started < 2


def test_query_deadline_covers_aggregates_and_slow_patterns(monkeypatch):
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "0.02")
    rows = [{"id": key, "s": "a" * 2_000} for key in range(2_000)]
    schema = {"s": {"type": "string", "glob": True}}
    slow_glob = ["Or", [["s", "Glob", "*a" + "?" * 200 + "zz"]] * 50]
    with pytest.raises(QueryTimeout):
        query(rows, {"aggregate_by": {"c": ["Count"]}, "filters": slow_glob}, schema, None)
    with pytest.raises(QueryTimeout):
        query(_slow_rows(5_000), {"aggregate_by": {"c": ["Count"]}, "filters": SLOW_FILTER}, {}, None)


def test_disabled_deadline_and_outside_queries_do_not_raise(monkeypatch):
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "0")
    body = {"rank_by": ["id", "asc"], "top_k": 1, "filters": ["n", "Gte", 0]}
    assert query(_slow_rows(3), body, {"n": "int"}, None)["rows"] == [{"id": 0}]
    assert not deadline.active()
    now = [0]
    monkeypatch.setattr(deadline, "monotonic", lambda: now[0])
    with pytest.raises(QueryTimeout), deadline.query_deadline(1):
        now[0] = 2
        with deadline.query_deadline(60):
            deadline.check()
    assert not deadline.active()


@pytest.mark.parametrize("value", ["soon", "-1", "nan", "inf"])
def test_malformed_query_timeout_fails_at_startup(tmp_path, monkeypatch, value):
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", value)
    with pytest.raises(ValueError, match="REEF_QUERY_TIMEOUT_SECONDS"):
        create_app(tmp_path / "timeout.db", KEY)


def test_query_timeout_returns_503(client, monkeypatch):
    monkeypatch.setenv("REEF_INDEX", "0")
    ns = "/v2/namespaces/slow"
    rows = [{"id": key, "n": key} for key in range(5_000)]
    assert client.post(ns, json={"upsert_rows": rows}).status_code == 200
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "0.05")
    body = {"rank_by": ["id", "asc"], "top_k": 10, "filters": SLOW_FILTER}
    response = client.post(ns + "/query", json=body)
    assert response.status_code == 503
    assert "REEF_QUERY_TIMEOUT_SECONDS" in response.json()["error"]
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "30")
    fast = {"rank_by": ["id", "asc"], "top_k": 1, "filters": ["n", "Eq", 3]}
    assert client.post(ns + "/query", json=fast).json()["rows"] == [{"id": 3}]


@pytest.fixture
def query_clock(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(deadline, "monotonic", lambda: now[0])
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "1")
    return now


def write_vectors(client, **options):
    namespace = "/v2/namespaces/vectors"
    rows = [{"id": key, "vector": [key + 1, 0]} for key in range(8)]
    response = client.post(
        namespace, json={"upsert_rows": rows, "distance_metric": "euclidean_squared", **options}
    )
    assert response.status_code == 200, response.text
    return namespace + "/query"


@pytest.mark.parametrize("kind", ["ANN", "kNN"])
def test_indexed_vector_deadline_stops_before_payload_fetch(client, monkeypatch, query_clock, kind):
    url = write_vectors(client)
    original = ann.dense_distances
    calls = []

    def advance_clock(*args):
        calls.append("distances")
        result = original(*args)
        query_clock[0] = 2
        return result

    def unexpected_fetch(*args):
        pytest.fail("Indexed query fetched payloads after its vector deadline")

    monkeypatch.setattr(ann, "dense_distances", advance_clock)
    monkeypatch.setattr(IndexedSource, "fetch", unexpected_fetch)
    response = client.post(url, json={"rank_by": ["vector", kind, [1, 0]], "top_k": 1})
    assert response.status_code == 503
    assert calls == ["distances"]
    assert client.app.state.query_limit.stats() == {"tickets": 0, "executing": 0}


def test_shards_share_one_deadline(client, monkeypatch, query_clock):
    monkeypatch.setenv("REEF_INDEX", "0")
    url = write_vectors(client, sharding={"num_shards": 4})
    original = readers.query
    calls = []

    def advance_after_search(*args):
        result = original(*args)
        calls.append("shard")
        query_clock[0] += 0.6
        return result

    monkeypatch.setattr(readers, "query", advance_after_search)
    response = client.post(url, json={"rank_by": ["vector", "kNN", [1, 0]], "top_k": 1})
    assert response.status_code == 503
    assert calls == ["shard", "shard"]
    assert client.app.state.query_limit.stats() == {"tickets": 0, "executing": 0}


def test_unindexed_snapshot_decode_counts_towards_deadline(client, monkeypatch, query_clock):
    monkeypatch.setenv("REEF_INDEX", "0")
    url = write_vectors(client)
    original = Store.scan

    def expire_during_scan(*args):
        with pytest.raises(QueryTimeout):
            query_clock[0] = 2
            deadline.check()
        return original(*args)

    monkeypatch.setattr(Store, "scan", expire_during_scan)
    response = client.post(url, json={"rank_by": ["id", "asc"], "top_k": 1})
    assert response.status_code == 503


def test_pinned_workers_inherit_the_query_deadline(client, monkeypatch, query_clock):
    url = write_vectors(client)
    pin = client.patch("/v1/namespaces/vectors/metadata", json={"pinning": {"replicas": 1}})
    assert pin.status_code == 200
    original = readers.search

    def expire_on_reader(*args):
        query_clock[0] = 2
        with pytest.raises(QueryTimeout):
            deadline.check()
        return original(*args)

    monkeypatch.setattr(readers, "search", expire_on_reader)
    body = {"rank_by": ["vector", "kNN", [1, 0]], "top_k": 1}
    assert client.post(url, json=body).status_code == 503
    assert client.app.state.query_limit.stats() == {"tickets": 0, "executing": 0}


@pytest.fixture
def provider_calls(monkeypatch):
    """Configure a fake external embedding provider and record each request it receives."""
    monkeypatch.setenv("REEF_EMBED_URL", "http://127.0.0.1:9/embeddings")
    monkeypatch.setenv("REEF_EMBED_MODEL", "remote")
    monkeypatch.setenv("REEF_EMBED_DIMS", "2")
    calls = []

    def fake_post(task, data):
        calls.append(data["input"])
        vectors = [{"index": i, "embedding": [1.0, float(i)]} for i in range(len(data["input"]))]
        return {"data": vectors}

    monkeypatch.setattr(models, "_post", fake_post)
    return calls


VECTOR_ROWS = [{"id": 0, "v": [1.0, 0.0]}, {"id": 1, "v": [0.0, 1.0]}]
VECTOR_SCHEMA = {"v": {"type": "[2]f32"}}


def _embed_query(text):
    """Return a remote-model ANN subquery for ``text``."""
    return {"rank_by": ["v", "ANN", ["Embed", text, {"model": "remote"}]], "top_k": 1}


def test_invalid_query_makes_no_provider_call(provider_calls):
    invalid = [
        _embed_query("coral") | {"unknown": 1},
        _embed_query("coral") | {"filters": ["v", "Eq", 1]},
        {"queries": [_embed_query("a"), _embed_query("b") | {"top_k": -1}]},
        {
            "rank_by": ["v", "ANN", [1.0, 0.0]],
            "top_k": 1,
            "compute_attributes": {f"d{i}": ["v", "VectorDist", ["Embed", str(i)]] for i in range(3)}
            | {"bad": ["Highlight"]},
        },
        _embed_query("coral") | {"rerank_by": {"model": "nope", "query": "q", "attribute": "v"}},
    ]
    for body in invalid:
        with pytest.raises(ValueError):
            models.search(VECTOR_ROWS, body, VECTOR_SCHEMA, None)
    assert provider_calls == []


def test_provider_embeddings_are_capped_and_batched(provider_calls):
    cap = models.MAX_PROVIDER_EMBEDDINGS_PER_QUERY
    body = {"queries": [_embed_query(f"text {i}") for i in range(cap)]}
    result, stats = models.search(VECTOR_ROWS, body, VECTOR_SCHEMA, None)
    assert len(result["results"]) == cap
    assert len(provider_calls) == 1 and len(provider_calls[0]) == cap
    assert stats["embedding_tokens"] > 0
    computed = {
        f"d{i}": ["v", "VectorDist", ["Embed", f"extra {i}", {"model": "remote"}]] for i in range(cap)
    }
    too_many = _embed_query("query") | {"compute_attributes": computed}
    with pytest.raises(ValueError, match=f"at most {cap} distinct texts"):
        models.search(VECTOR_ROWS, too_many, VECTOR_SCHEMA, None)
    assert len(provider_calls) == 1
    repeated = {"queries": [_embed_query("same")] * 16}
    models.search(VECTOR_ROWS, repeated, VECTOR_SCHEMA, None)
    assert provider_calls[-1] == ["same"]


INSPECTING_WRITES = [
    {"patch_rows": [{"id": 1, "n": 0}], "patch_condition": ["secret", "Glob", "alpha*"]},
    {"upsert_rows": [{"id": 1}], "upsert_condition": ["secret", "Eq", "alpha"]},
    {"deletes": [1], "delete_condition": ["secret", "Eq", "alpha"]},
    {"patch_by_filter": {"filters": ["n", "Gt", 0], "patch": {}}},
    {"delete_by_filter": ["secret", "Eq", "nothing"]},
    {"upsert_rows": [{"id": 3}], "return_affected_ids": True},
]


@pytest.fixture
def scoped_client(tmp_path, monkeypatch):
    """Yield an admin client plus a write-only and a read-write grant on the ``team-`` prefix."""
    grants = [
        {"key": "writer-only-key", "prefix": "team-", "permissions": ["write"]},
        {"key": "read-write-key", "prefix": "team-", "permissions": ["read", "write"]},
    ]
    path = tmp_path / "access.json"
    path.write_text(json.dumps(grants))
    monkeypatch.setenv("REEF_ACCESS_FILE", str(path))
    app = create_app(tmp_path / "scoped.db", KEY)
    with TestClient(app, headers={"Authorization": f"Bearer {KEY}"}) as test_client:
        yield test_client


@pytest.mark.parametrize("route", ["/v2/namespaces/team-a", "/v1/namespaces/team-a"])
def test_write_only_grant_cannot_inspect_documents_through_writes(scoped_client, route):
    rows = [{"id": 1, "secret": "alpha-9731", "n": 1}, {"id": 2, "secret": "beta", "n": 2}]
    assert scoped_client.post("/v2/namespaces/team-a", json={"upsert_rows": rows}).is_success
    writer = {"Authorization": "Bearer writer-only-key"}
    both = {"Authorization": "Bearer read-write-key"}
    bodies = INSPECTING_WRITES if route.startswith("/v2") else INSPECTING_WRITES[-2:-1]
    for body in bodies:
        response = scoped_client.post(route, json=body, headers=writer)
        assert response.status_code == 403, body
        assert "read permission required" in response.json()["error"]
        assert scoped_client.post(route, json=body, headers=both).status_code == 200, body
    plain = {"upsert_rows": [{"id": 4}], "return_affected_ids": False}
    assert scoped_client.post("/v2/namespaces/team-a", json=plain, headers=writer).is_success


def test_write_only_grant_does_not_learn_the_schema_from_changing_it(scoped_client):
    row = {"id": 1, "secret": "alpha"}
    assert scoped_client.post("/v2/namespaces/team-a", json={"upsert_rows": [row]}).is_success
    writer = {"Authorization": "Bearer writer-only-key"}
    both = {"Authorization": "Bearer read-write-key"}
    url = "/v1/namespaces/team-a/schema"
    assert scoped_client.get(url, headers=writer).status_code == 403
    for change in ({}, {"added": "string"}, {"secret": {"filterable": False}}):
        response = scoped_client.post(url, json=change, headers=writer)
        assert (response.status_code, response.json()) == (200, change)
    shown = scoped_client.post(url, json={}, headers=both).json()
    assert shown == scoped_client.get(url).json()
    assert shown["added"]["type"] == "string" and shown["secret"]["filterable"] is False


def test_short_admin_key_from_environment_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_API_KEY", "a")
    with pytest.raises(RuntimeError, match="at least 16 characters"):
        create_app(tmp_path / "weak.db")
    monkeypatch.setenv("REEF_ALLOW_WEAK_KEY", "1")
    assert create_app(tmp_path / "weak.db") is not None
    monkeypatch.delenv("REEF_ALLOW_WEAK_KEY")
    monkeypatch.setenv("REEF_API_KEY", "x" * 16)
    assert create_app(tmp_path / "strong.db") is not None
    assert create_app(tmp_path / "explicit.db", "short") is not None


def test_local_reranking_tokens_count_the_query_per_candidate():
    passages = ["coral reef one", "coral reef two", "kelp forest three"]
    assert models._scores(models.LEXICAL, "coral reef 3", passages)[1] == 3 * 3 + 9
    assert models._scores(models.LEXICAL, "coral reef 3", []) == ([], 0)
    rows = [{"id": 1, "text": "coral"}]
    schema = {"text": {"type": "string", "full_text_search": True}}
    body = {
        "rank_by": ["text", "BM25", "zzz"],
        "top_k": 3,
        "rerank_by": {"model": models.LEXICAL, "query": "coral reef", "attribute": "text"},
    }
    result, stats = models.search(rows, body, schema, None)
    assert result["rows"] == [] and stats["reranking_tokens"] == 0


@pytest.mark.parametrize(
    "rank_by",
    [
        ["nope", "asc"],
        [["id", "asc"], ["nope", "desc"]],
        ["nope", "ANN", [1.0, 0.0]],
        ["nope", "kNN", [1.0, 0.0]],
    ],
)
def test_ranking_by_an_unknown_attribute_is_rejected(rank_by):
    body = {"rank_by": rank_by, "top_k": 5, "filters": ["id", "Gte", 0]}
    with pytest.raises(ValueError, match="Unknown attribute 'nope'"):
        query(VECTOR_ROWS, body, VECTOR_SCHEMA, None)
    computed = {"rank_by": ["id", "asc"], "top_k": 5}
    computed["compute_attributes"] = {"d": ["nope", "VectorDist", [1.0, 0.0]]}
    with pytest.raises(ValueError, match="Unknown attribute 'nope'"):
        query(VECTOR_ROWS, computed, VECTOR_SCHEMA, None)
    assert query(VECTOR_ROWS, {"rank_by": ["id", "desc"], "top_k": 5}, VECTOR_SCHEMA, None)["rows"]
