"""Focused API coverage for compatibility behaviors."""

import gzip
import json

import pytest
from fastapi.testclient import TestClient

from reef.api import create_app
from tests.oracle.bm25 import bm25

BASE = "/v2/namespaces/docs"
LEGACY = "/v1/namespaces/docs"


@pytest.fixture
def client(tmp_path):
    with TestClient(
        create_app(tmp_path / "matrix.db", "local"), headers={"Authorization": "Bearer local"}
    ) as client:
        yield client


def write(client, rows, **options):
    response = client.post(BASE, json={"upsert_rows": rows, **options})
    assert response.status_code == 200, response.text


def query(client, **body):
    response = client.post(BASE + "/query", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_large_query_response_is_gzip_compressed_when_accepted(client):
    write(client, [{"id": key, "text": "coral " * 50} for key in range(10)])
    spec = {"rank_by": ["id", "asc"], "top_k": 10, "include_attributes": True}
    path = BASE + "/query"
    with client.stream("POST", path, json=spec, headers={"Accept-Encoding": "gzip"}) as response:
        assert response.status_code == 200 and response.headers["content-encoding"] == "gzip"
        data = json.loads(gzip.decompress(b"".join(response.iter_raw())))
    identity = client.post(path, json=spec, headers={"Accept-Encoding": "identity"})
    assert identity.status_code == 200 and "content-encoding" not in identity.headers
    assert data["rows"] == identity.json()["rows"]


def test_language_specific_stemming_and_switch(client):
    config = {
        "english": {"language": "english", "stemming": True},
        "french": {"language": "french", "stemming": True},
        "raw": {"language": "english", "stemming": False},
    }
    write(
        client,
        [{"id": 1, "english": "Running foxes", "french": "chevaux", "raw": "Running foxes"}],
        schema={
            name: {"type": "string", "full_text_search": options} for name, options in config.items()
        },
    )
    for field, term, expected in (
        ("english", "run fox", [1]),
        ("french", "cheval", [1]),
        ("raw", "run fox", []),
    ):
        rows = query(client, rank_by=[field, "BM25", term], top_k=2)["rows"]
        assert [row["id"] for row in rows] == expected


def test_stopword_configuration_changes_matching(client):
    write(
        client,
        [{"id": 1, "stop": "the reef", "keep": "the reef"}],
        schema={
            "stop": {
                "type": "string",
                "full_text_search": {"language": "english", "remove_stopwords": True},
            },
            "keep": {"type": "string", "full_text_search": True},
        },
    )
    assert query(client, rank_by=["stop", "BM25", "the"], top_k=2)["rows"] == []
    assert [row["id"] for row in query(client, rank_by=["keep", "BM25", "the"], top_k=2)["rows"]] == [1]
    assert [
        row["id"] for row in query(client, rank_by=["stop", "BM25", "the reef"], top_k=2)["rows"]
    ] == [1]


@pytest.mark.parametrize("k3", [0.25, 30.0])
def test_bm25_repeated_term_weight_uses_configured_k3(client, k3):
    tokens = {1: ["reef", "kelp"], 2: ["coral", "coral"], 3: ["reef", "reef"]}
    write(
        client,
        [{"id": key, "text": " ".join(words)} for key, words in tokens.items()],
        schema={
            "text": {"type": "string", "full_text_search": {"k3": k3}},
        },
    )
    terms = ["reef", "reef", "kelp"]
    actual = query(client, rank_by=["text", "BM25", " ".join(terms)], top_k=3)["rows"]
    scores = bm25(tokens, terms, k3=k3)
    assert [row["id"] for row in actual] == sorted((1, 3), key=lambda key: (-scores[key][0], key))
    for row in actual:
        assert row["$dist"] == pytest.approx(scores[row["id"]][0])


def test_dense_vector_patch_is_rejected_without_committing(client):
    write(client, [{"id": 1, "vector": [1, 0], "tag": "original"}], distance_metric="cosine_distance")
    response = client.post(BASE, json={"patch_rows": [{"id": 1, "vector": [0, 1], "tag": "changed"}]})
    assert response.status_code == 400
    assert "cannot patch vector" in response.json()["error"]
    assert query(client, rank_by=["id", "asc"], top_k=1, include_attributes=["tag", "vector"])[
        "rows"
    ] == [
        {"id": 1, "vector": [1, 0], "tag": "original"},
    ]


def test_branch_of_pinned_namespace_starts_unpinned(client):
    write(client, [{"id": 1, "text": "reef"}])
    assert client.patch(LEGACY + "/metadata", json={"pinning": {"replicas": 1}}).is_success
    assert client.post("/v2/namespaces/branch", json={"branch_from_namespace": "docs"}).is_success
    pinning = client.get(BASE + "/metadata").json()["pinning"]
    assert pinning["status"].pop("updated_at")
    assert pinning == {
        "replicas": 1,
        "status": {"replicas": 1, "ready_replicas": 1, "utilization": 0.0},
    }
    metadata = client.get("/v2/namespaces/branch/metadata").json()
    assert "pinning" not in metadata and metadata["approx_row_count"] == 1


def test_query_limit_offset_is_exclusive_with_positive_offset(client):
    write(client, [{"id": 1}, {"id": 2}])
    spec = {"rank_by": ["id", "asc"], "offset": 1}
    assert query(client, **spec, top_k=9998)["rows"] == [{"id": 2}]
    response = client.post(BASE + "/query", json=spec | {"top_k": 9999})
    assert response.status_code == 400
    assert query(client, rank_by=["id", "asc"], top_k=10000)["rows"] == [{"id": 1}, {"id": 2}]


def test_legacy_query_distance_metric_override(client):
    write(client, [{"id": 1, "vector": [2, 0]}], distance_metric="cosine_distance")
    spec = {"rank_by": ["vector", "ANN", [1, 0]], "top_k": 1}
    assert client.post(LEGACY + "/query", json=spec).json() == [{"id": 1, "dist": 0.0}]
    response = client.post(LEGACY + "/query", json=spec | {"distance_metric": "euclidean_squared"})
    assert response.status_code == 200 and response.json() == [{"id": 1, "dist": 1.0}]


def test_array_equality_preserves_order_multiplicity_and_empty_arrays(client):
    values = [[], ["a"], ["b", "a"], ["a", "b"], ["a", "a"], None]
    write(
        client, [{"id": key, "tags": val} for key, val in enumerate(values)], schema={"tags": "[]string"}
    )
    for key, value in enumerate(values):
        hits = query(client, rank_by=["id", "asc"], top_k=10, filters=["tags", "Eq", value])["rows"]
        assert [hit["id"] for hit in hits] == [key]


def test_aggregation_offset_requires_group_by_and_pages_groups(client):
    write(client, [{"id": 1, "tag": "b"}, {"id": 2, "tag": "c"}, {"id": 3, "tag": "a"}])
    spec = {"aggregate_by": {"n": ["Count"]}, "offset": 1, "top_k": 1}
    response = client.post(BASE + "/query", json=spec)
    assert response.status_code == 400 and "requires group_by" in response.json()["error"]
    assert query(client, **spec, group_by=["tag"])["aggregation_groups"] == [{"tag": "b", "n": 1}]


def test_computed_bm25_scoring_uses_global_corpus(client):
    tokens = {1: ["reef"], 2: ["coral", "coral"], 3: ["reef", "coral", "kelp"]}
    write(
        client,
        [{"id": key, "text": " ".join(words)} for key, words in tokens.items()],
        schema={
            "text": {"type": "string", "full_text_search": True},
        },
    )
    actual = query(
        client, rank_by=["id", "asc"], top_k=2, compute_attributes={"score": ["text", "BM25", "coral"]}
    )
    scores = bm25(tokens, ["coral"])
    assert actual["rows"] == [{"id": key, "score": pytest.approx(scores[key][0])} for key in (1, 2)]


def test_recall_rank_by_uses_named_vector_and_explicit_sample(client):
    write(
        client,
        [{"id": 1, "alternate": [0, 1]}, {"id": 2, "alternate": [1, 0]}],
        schema={"alternate": "[2]f32"},
        distance_metric="cosine_distance",
    )
    rank = ["alternate", "ANN", [1, 0]]
    response = client.post(
        LEGACY + "/_debug/recall",
        json={"rank_by": rank, "num": 1, "top_k": 1, "include_ground_truth": True},
    )
    assert response.status_code == 200
    answer = response.json()
    assert answer["avg_recall"] == 1.0
    assert answer["ground_truth"][0]["nearest_neighbors"][0]["id"] == 2
    assert client.post(LEGACY + "/_debug/recall", json={"rank_by": rank, "num": 2}).status_code == 400


def test_namespace_supports_eight_vector_columns(client):
    schema = {"id": "uint", **{f"vec{key}": "[2]f32" for key in range(9)}}
    spec = {"distance_metric": "cosine_distance", "create_namespace": True}
    assert client.post(
        BASE, json=spec | {"schema": {k: v for k, v in schema.items() if k != "vec8"}}
    ).is_success
    response = client.post("/v2/namespaces/too-many", json=spec | {"schema": schema})
    assert response.status_code == 400 and "at most 8 vector attributes" in response.json()["error"]


def test_namespace_supports_four_embedding_sources(client):
    schema = {
        "id": "uint",
        **{
            f"text{key}": {"type": "string", "embed": {"model": "local/hash-v1", "dims": 8}}
            for key in range(5)
        },
    }
    spec = {"distance_metric": "cosine_distance", "create_namespace": True}
    assert client.post(
        BASE, json=spec | {"schema": {k: v for k, v in schema.items() if k != "text4"}}
    ).is_success
    response = client.post("/v2/namespaces/too-many", json=spec | {"schema": schema})
    assert response.status_code == 400 and "at most 4 embedded attributes" in response.json()["error"]


def test_namespace_and_row_support_1024_attribute_names(client):
    row = {"id": 1, **{f"a{key}": None for key in range(1023)}}
    write(client, [row], schema={key: "uint" for key in row})
    invalid_row = client.post(BASE, json={"upsert_rows": [row | {"extra": 1}]})
    assert (
        invalid_row.status_code == 400
        and "document can have at most 1024" in invalid_row.json()["error"]
    )
    invalid_schema = client.post(
        "/v2/namespaces/too-many",
        json={
            "create_namespace": True,
            "schema": {key: "uint" for key in row | {"extra": None}},
        },
    )
    assert (
        invalid_schema.status_code == 400
        and "namespace can have at most 1024" in invalid_schema.json()["error"]
    )


def test_legacy_delete_returns_lowercase_status_and_removes_namespace(client):
    write(client, [{"id": 1}])
    response = client.delete(LEGACY)
    assert response.status_code == 200 and response.json() == {"status": "ok"}
    assert client.get(BASE + "/metadata").status_code == 404
