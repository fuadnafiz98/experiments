import pytest
from fastapi.testclient import TestClient

from reef.api import create_app

BASE = "/v1/namespaces/sdk"


@pytest.fixture
def client(tmp_path):
    with TestClient(
        create_app(tmp_path / "test.db", "test-key"), headers={"Authorization": "Bearer test-key"}
    ) as client:
        yield client


@pytest.mark.parametrize("attributes", [{"label": ["apple"]}, None])
def test_legacy_sdk_columns(client, attributes):
    result = client.post(
        BASE,
        json={
            "ids": [1],
            "vectors": ["AACAPwAAAAA="],
            "attributes": attributes,
            "distances": None,
            "distance_metric": "cosine_distance",
        },
    )
    assert result.status_code == 200, result.text
    assert result.json()["rows_upserted"] == 1
    expected = attributes or {}
    assert client.get(BASE).json()["attributes"] == expected


def test_legacy_sdk_rows_and_deletes(client):
    result = client.post(
        BASE, json={"ids": [2], "vectors": [[0.0, 1.0]], "distance_metric": "euclidean_squared"}
    )
    assert result.status_code == 200, result.text
    result = client.post(
        BASE,
        json={
            "upserts": [{"id": 1, "vector": [1.0, 0.0], "attributes": None, "dist": None}],
            "distance_metric": None,
        },
    )
    assert result.status_code == 200, result.text
    assert result.json()["rows_upserted"] == 1
    result = client.post(BASE, json={"ids": [1], "vectors": [None], "attributes": None})
    assert result.status_code == 200, result.text
    assert result.json()["rows_deleted"] == 1
    assert client.get(BASE).json()["ids"] == [2]


def test_legacy_sdk_query_nulls(client):
    result = client.post(
        BASE,
        json={"upserts": [{"id": 1, "vector": [1.0, 0.0]}], "distance_metric": "cosine_distance"},
    )
    assert result.status_code == 200, result.text
    query = {
        "vector": [1.0, 0.0],
        "distance_metric": None,
        "top_k": 2,
        "include_vectors": None,
        "include_attributes": None,
        "filters": None,
        "rank_by": None,
        "consistency": None,
        "vector_encoding_format": None,
    }
    result = client.post(BASE + "/query", json=query)
    assert result.status_code == 200, result.text
    assert result.json() == [{"id": 1, "dist": 0.0}]
    result = client.post(BASE + "/query", json=query | {"vector": None, "top_k": None})
    assert result.status_code == 200, result.text
    assert result.json() == [{"id": 1}]


def test_legacy_query_honors_ranking_and_distance_metric(client):
    v2 = BASE.replace("/v1/", "/v2/")
    result = client.post(
        v2,
        json={
            "distance_metric": "cosine_distance",
            "schema": {"label": {"type": "string", "full_text_search": True, "filterable": True}},
            "upsert_rows": [
                {"id": 1, "vector": [1.0, 0.0], "label": "apple pie"},
                {"id": 2, "vector": [0.0, 1.0], "label": "banana split"},
                {"id": 3, "vector": [0.0, 1.0], "label": "banana banana cherry"},
            ],
        },
    )
    assert result.status_code == 200, result.text
    body = {"rank_by": ["label", "BM25", "banana"], "top_k": 2}
    expected = client.post(v2 + "/query", json=body).json()["rows"]
    result = client.post(BASE + "/query", json=body | {"vector": [1.0, 0.0]})
    assert [row["id"] for row in expected] == [3, 2]
    assert result.json() == [{"id": row["id"], "dist": row["$dist"]} for row in expected]
    result = client.post(BASE + "/query", json={"rank_by": ["id", "desc"], "top_k": 1})
    assert result.json() == [{"id": 3}]
    result = client.post(
        BASE + "/query",
        json={
            "vector": [1.0, 0.0],
            "distance_metric": "euclidean_squared",
            "filters": {"label": [["Eq", "banana split"]]},
            "include_vectors": True,
            "include_attributes": ["label"],
            "vector_encoding_format": "base64",
            "consistency": {"level": "eventual"},
        },
    )
    assert result.json() == [
        {"id": 2, "dist": 2.0, "vector": "AAAAAAAAgD8=", "attributes": {"label": "banana split"}}
    ]
    result = client.post(BASE + "/query", json={"consistency": {"level": "invalid"}})
    assert result.status_code == 400


@pytest.mark.parametrize(("version", "status"), [("v1", "ok"), ("v2", "OK")])
def test_delete_namespace_status(client, version, status):
    result = client.post(BASE, json={"upsert_rows": [{"id": 1, "label": "apple"}]})
    assert result.status_code == 200, result.text
    deleted = client.delete(BASE.replace("/v1/", f"/{version}/"))
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"status": status}
    assert client.get(BASE).status_code == 404
