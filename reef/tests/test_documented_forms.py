"""Queries without a ranking, recall of any vector column, and errors that name what is wrong."""

import json

import pytest
from conftest import API_KEY, settle
from fastapi.testclient import TestClient

from reef import deadline, models, recall
from reef.api import create_app

URL = "/v2/namespaces/docs"
QUERY = URL + "/query"
EXPLAIN = URL + "/explain_query"
RECALL = "/v1/namespaces/docs/_debug/recall"
BY_ID = {"rank_by": ["id", "asc"]}
ROWS = [
    {"id": n, "vector": [n, 1], "cat": "ab"[n % 2], "text": f"red coral {n}"} for n in range(30, 0, -1)
]
DOCS = {
    "distance_metric": "cosine_distance",
    "schema": {"text": {"type": "string", "full_text_search": True}},
    "upsert_rows": ROWS,
}


@pytest.fixture
def docs(client):
    assert client.post(URL, json=DOCS).is_success
    settle(client)
    return client


def timeless(answer):
    """A response body without what differs from one run of a query to the next."""
    body = answer.json()
    for part in (body, *body.get("results", ())):
        part.pop("performance", None)
    return body


@pytest.mark.parametrize(
    "rest",
    [
        {"limit": 4},
        {"top_k": 4, "include_attributes": True},
        {"limit": 5, "filters": ["cat", "Eq", "a"], "include_attributes": ["text"]},
        {"limit": {"total": 4, "per": {"attributes": ["cat"], "limit": 1}}},
        {"limit": 3, "offset": 2},
        {"limit": 4, "filters": ["cat", "Eq", "none"]},
    ],
)
def test_a_query_without_a_ranking_is_ordered_by_id(docs, rest):
    """The owner decided on 2026-12-29 to accept what the documentation refuses."""
    bare, ranked = (docs.post(QUERY, json=body) for body in (rest, rest | BY_ID))
    assert bare.status_code == 200, bare.text
    assert timeless(bare) == timeless(ranked)
    assert bare.headers["x-reef-plan"] == ranked.headers["x-reef-plan"]
    keys = [row["id"] for row in bare.json()["rows"]]
    assert keys == sorted(keys)
    explained = [docs.post(EXPLAIN, json=body) for body in (rest, rest | BY_ID)]
    assert explained[0].status_code == 200 and explained[0].json() == explained[1].json()


def test_each_subquery_without_a_ranking_is_ordered_by_id(docs):
    count = {"aggregate_by": {"n": ["Count"]}}
    newest = {"rank_by": ["id", "desc"], "limit": 1}
    bare, ranked = (
        docs.post(QUERY, json={"queries": [first, count, newest]})
        for first in ({"limit": 2}, {"limit": 2} | BY_ID)
    )
    assert bare.status_code == 200 and timeless(bare) == timeless(ranked)
    first, second, third = bare.json()["results"]
    assert [row["id"] for row in first["rows"]] == [1, 2]
    assert second["aggregations"] == {"n": 30} and [row["id"] for row in third["rows"]] == [30]


@pytest.mark.parametrize(
    ("body", "error"),
    [
        ({}, "limit"),
        ({"rank_by": None, "limit": 1}, "rank_by"),
        ({"limit": 1, "group_by": ["cat"]}, "aggregate_by"),
        ({"queries": "all"}, "queries"),
        ({"queries": [1]}, ""),
    ],
)
def test_what_else_is_wrong_is_still_refused(docs, body, error):
    answer = docs.post(QUERY, json=body)
    assert answer.status_code == 400 and error in answer.json()["error"]


def test_a_query_without_a_ranking_still_needs_read_access(tmp_path, monkeypatch):
    access = tmp_path / "access.json"
    access.write_text(json.dumps([{"key": "writer", "prefix": "", "permissions": ["write"]}]))
    monkeypatch.setenv("REEF_ACCESS_FILE", str(access))
    with TestClient(create_app(tmp_path / "keys.db", API_KEY)) as client:
        admin, writer = ({"Authorization": f"Bearer {key}"} for key in (API_KEY, "writer"))
        assert client.post(URL, json=DOCS, headers=writer).is_success
        assert client.post(QUERY, json={"limit": 1}, headers=admin).status_code == 200
        assert client.post(QUERY, json={"limit": 1}, headers=writer).status_code == 403


VECTORS = {
    "other name": {"embedding": {"type": "[2]f32", "ann": True}},
    "half precision": {"embedding": {"type": "[2]f16", "ann": True}},
    "several per document": {
        "embedding": {
            "type": "[][2]f32",
            "ann": {"late_interaction": True, "distance_metric": "cosine_distance"},
        }
    },
}


@pytest.mark.parametrize("indexed", ["1", "0"])
@pytest.mark.parametrize("schema", VECTORS.values(), ids=VECTORS)
def test_recall_samples_a_column_of_any_name(client, monkeypatch, schema, indexed):
    monkeypatch.setenv("REEF_INDEX", indexed)
    several = schema["embedding"]["type"].startswith("[]")
    rows = [{"id": n, "embedding": [[n, 1], [1, n]] if several else [n, 1]} for n in range(1, 21)]
    body = {"distance_metric": "cosine_distance", "schema": schema, "upsert_rows": rows}
    assert client.post(URL, json=body).is_success
    settle(client)
    answer = client.post(RECALL, json={"num": 3, "top_k": 4, "include_ground_truth": True})
    assert answer.status_code == 200, answer.text
    result = answer.json()
    assert (result["avg_recall"], result["avg_exhaustive_count"]) == (1.0, 4.0)
    assert len(result["ground_truth"]) == 3


def test_recall_prefers_the_column_named_vector(client):
    schema = {name: {"type": "[2]f32", "ann": True} for name in ("early", "vector")}
    rows = [{"id": 1, "early": [1, 0], "vector": [0, 1]}]
    body = {"distance_metric": "cosine_distance", "schema": schema, "upsert_rows": rows}
    assert client.post(URL, json=body).is_success
    result = client.post(RECALL, json={"num": 1, "include_ground_truth": True}).json()
    assert result["ground_truth"][0]["query_vector"] == [0, 1]


EMBEDDED = {
    "distance_metric": "cosine_distance",
    "schema": {"text": {"type": "string", "embed": models.HASH}},
    "upsert_rows": [{"id": n, "text": f"whale {n}"} for n in range(20)],
}


def finished(client, response):
    """The result of an operation that was started with `Prefer: respond-async`."""
    assert response.status_code == 202, response.text
    operation = client.get(response.headers["location"]).json()
    assert operation["status"] == "finished", operation
    return operation["result"]["success"]


def test_recall_of_embedded_text_samples_or_embeds(client):
    assert client.post(URL, json=EMBEDDED).is_success
    settle(client)
    sampled = client.post(RECALL, json={"num": 2, "top_k": 3})
    assert sampled.status_code == 200 and sampled.json()["avg_recall"] == 1.0
    body = {"rank_by": ["text", "ANN", ["Embed", "whale 7"]], "top_k": 3, "include_ground_truth": True}
    asked = client.post(RECALL, json=body)
    assert asked.status_code == 200, asked.text
    nearest = asked.json()["ground_truth"][0]["nearest_neighbors"]
    query = {"rank_by": body["rank_by"], "limit": 3}
    assert [row["id"] for row in nearest] == [
        row["id"] for row in client.post(QUERY, json=query).json()["rows"]
    ]
    assert finished(client, client.post(RECALL, json=body, headers={"Prefer": "respond-async"})) == (
        asked.json()
    )


def test_an_invalid_recall_calls_no_model(client, monkeypatch):
    assert client.post(URL, json=EMBEDDED).is_success

    def call(*args, **options):
        raise AssertionError("a model was called")

    monkeypatch.setattr(models, "embed", call)
    rank = {"rank_by": ["text", "ANN", ["Embed", "whale"]]}
    for body in (rank | {"filters": ["text", "Near", 1]}, rank | {"num": 2}, rank | {"top_k": 0}):
        assert client.post(RECALL, json=body).status_code in (400, 422)
    assert client.post(RECALL.replace("docs", "none"), json=rank).status_code == 404


@pytest.mark.parametrize("rows", [[], [{"id": 1, "vector": [1, 0]}]], ids=["new", "emptied"])
def test_recall_of_an_empty_namespace_is_perfect(client, rows):
    schema = {"id": "uint", "vector": {"type": "[2]f32", "ann": True}}
    body = {"distance_metric": "cosine_distance", "create_namespace": True, "schema": schema}
    assert client.post(URL, json=body).is_success
    if rows:
        assert client.post(URL, json={"upsert_rows": rows}).is_success
        assert client.post(URL, json={"deletes": [1]}).is_success
    empty = {"avg_ann_count": 0.0, "avg_exhaustive_count": 0.0, "avg_recall": 1.0}
    assert client.post(RECALL, json={}).json() == empty
    ranked = client.post(RECALL, json={"rank_by": ["vector", "ANN", [1, 0]]}).json()
    assert ranked == empty
    detailed = client.post(RECALL, json={"include_ground_truth": True})
    assert detailed.json() == empty | {"ground_truth": []}


def test_recall_errors_name_the_limit_or_the_missing_column(client):
    assert client.post(URL, json={"upsert_rows": [{"id": 1, "a": 2}]}).is_success
    for body, error in (
        ({}, "no vector attribute"),
        ({"num": 101}, "from 1 to 100"),
        ({"num": 0}, "from 1 to 100"),
        ({"num": 2, "rank_by": ["vector", "ANN", [1, 0]]}, "with rank_by"),
    ):
        answer = client.post(RECALL, json=body)
        assert answer.status_code == 400 and error in answer.json()["error"], answer.text


@pytest.mark.parametrize(
    ("body", "error"),
    [
        ({"rank_by": ["vector", "ANN"], "limit": 1}, "Invalid ranking that begins with 'vector'"),
        ({"rank_by": ["id", "asc"], "filters": ["cat", "Eq"], "limit": 1}, "begins with 'cat'"),
    ],
)
def test_a_part_left_out_is_named(docs, body, error):
    answer = docs.post(QUERY, json=body)
    assert answer.status_code == 400 and error in answer.json()["error"]


@pytest.mark.parametrize("cursor", ["garbage", "/w==", "_w=="])
def test_an_invalid_cursor_is_named(docs, cursor):
    answer = docs.get("/v1/namespaces", params={"cursor": cursor})
    assert answer.status_code == 400 and "Invalid cursor" in answer.json()["error"]


@pytest.mark.parametrize("dtype", ["f32", "f16", "i8"])
def test_a_write_is_billed_four_bytes_per_dimension(client, dtype):
    def billed(url, body):
        answer = client.post(url, json=body)
        assert answer.is_success, answer.text
        return answer.json()["billing"]["billable_logical_bytes_written"]

    key = billed("/v2/namespaces/keys", {"upsert_rows": [{"id": 1}]})
    body = {
        "distance_metric": "cosine_distance",
        "schema": {"vector": {"type": f"[64]{dtype}", "ann": True}},
        "upsert_rows": [{"id": 1, "vector": [1] * 64}],
    }
    assert billed(URL, body) == key + 256
    stored = client.get(URL + "/metadata").json()["approx_logical_bytes"]
    assert stored == key + 64 * {"f32": 4, "f16": 2, "i8": 1}[dtype]


@pytest.mark.parametrize(
    ("accepted", "encoding"),
    [("gzip", "gzip"), ("gzip;q=0.5, *;q=0", "gzip"), ("gzip;q=0", None), ("br, gzip; q=0.0", None)],
)
def test_gzip_is_used_unless_refused(client, accepted, encoding):
    text = "whale " * 1000
    body = {"schema": {"text": {"type": "string", "filterable": False}}, "upsert_rows": [{"id": 1}]}
    body["upsert_rows"][0]["text"] = text
    assert client.post(URL, json=body).is_success
    ask = {"limit": 1, "include_attributes": ["text"]}
    answer = client.post(QUERY, json=ask, headers={"Accept-Encoding": accepted})
    assert answer.headers.get("content-encoding") == encoding
    assert answer.headers["vary"] == "Accept-Encoding"
    assert answer.json()["rows"][0]["text"] == text


def test_the_model_and_the_search_of_a_recall_share_one_time_limit(client, monkeypatch):
    assert client.post(URL, json=EMBEDDED).is_success
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "1")
    limits = []

    def evaluate(*args):
        limits.append(deadline._deadline.get())
        return {}

    original = recall.embedded

    def embedded(*args):
        limits.append(deadline._deadline.get())
        return original(*args)

    monkeypatch.setattr(recall, "embedded", embedded)
    monkeypatch.setattr(recall, "evaluate", evaluate)
    assert client.post(RECALL, json={"rank_by": ["text", "ANN", ["Embed", "whale"]]}).is_success
    assert limits[0] is not None and limits[0] == limits[1]
