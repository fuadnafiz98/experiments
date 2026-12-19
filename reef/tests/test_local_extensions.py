import base64
import json
import struct

import pytest
from fastapi.testclient import TestClient

from reef import index, models
from reef.api import create_app
from reef.store import Store


def _b64(*values):
    return base64.b64encode(struct.pack(f"<{len(values)}f", *values)).decode()


def test_concatenated_base64_upsert_columns_is_validated_atomically(tmp_path):
    store = Store(tmp_path / "vectors.db")
    store.submit(
        "docs",
        {
            "distance_metric": "cosine_distance",
            "upsert_columns": {"id": [1, 2], "vector": _b64(1.0, 0.5, 0.25, 2.0), "tag": ["a", "b"]},
        },
    )
    expected = [
        {"id": 1, "vector": [1.0, 0.5], "tag": "a"},
        {"id": 2, "vector": [0.25, 2.0], "tag": "b"},
    ]
    assert store.snapshot("docs")[1] == expected
    for ids, vector in [
        ([1, 2], _b64(1, 2, 3)),
        ([1, 2], _b64(1, 2, 3, 4, 5, 6)),
        ([1], _b64(1, float("nan"))),
        ([1], ""),
        ([], ""),
        ([1], "not-base64"),
        ([1], base64.b64encode(b"123").decode()),
    ]:
        with pytest.raises(ValueError):
            store.submit(
                "docs", {"upsert_rows": [{"id": 3}], "upsert_columns": {"id": ids, "vector": vector}}
            )
        assert store.snapshot("docs")[1] == expected


@pytest.mark.parametrize(
    ("model", "usage", "tokens"),
    [
        (models.LEXICAL, None, 6),
        ("remote", {"total_tokens": 15}, 15),
        ("remote", None, 7),
    ],
)
def test_rerank_performance_reports_local_provider_or_estimated_tokens(
    tmp_path, monkeypatch, model, usage, tokens
):
    monkeypatch.setenv("REEF_RERANK_URL", "http://unused")
    monkeypatch.setenv("REEF_RERANK_MODEL", "remote")

    def provide(task, request):
        assert task == "RERANK" and request["documents"] == ["red reef", "coral kelp"]
        return {
            "results": [{"index": 0, "relevance_score": 1}, {"index": 1, "relevance_score": 0}],
            "usage": usage,
        }

    monkeypatch.setattr(models, "_post", provide)
    with TestClient(
        create_app(tmp_path / "rank.db", "local"), headers={"Authorization": "Bearer local"}
    ) as client:
        path = "/v2/namespaces/docs"
        assert client.post(
            path,
            json={
                "upsert_rows": [
                    {"id": 1, "text": "red reef"},
                    {"id": 2, "text": "coral kelp"},
                    {"id": 3},
                ]
            },
        ).is_success
        response = client.post(
            path + "/query",
            json={
                "rank_by": ["id", "asc"],
                "top_k": 3,
                "rerank_by": {"model": model, "query": "red", "attribute": "text"},
            },
        )
        assert response.status_code == 200, response.text
        performance = response.json()["performance"]
        assert performance["reranking_tokens"] == tokens
        assert type(performance["reranking_ms"]) is int and performance["reranking_ms"] >= 0


def test_delete_index_requires_scoped_admin_and_rebuilds_on_backfill(tmp_path, monkeypatch):
    grants = tmp_path / "keys.json"
    grants.write_text(
        json.dumps(
            [
                {"key": "scoped", "prefix": "own", "permissions": ["admin"]},
                {"key": "writer", "prefix": "own", "permissions": ["read", "write"]},
            ]
        )
    )
    monkeypatch.setenv("REEF_ACCESS_FILE", str(grants))
    path = tmp_path / "index.db"

    def auth(key):
        return {"Authorization": f"Bearer {key}"}

    with TestClient(create_app(path, "local"), headers=auth("local")) as client:
        namespace = "/v2/namespaces/owned"
        legacy = "/v1/namespaces/owned"
        endpoint = legacy + "/index"
        assert client.post(
            namespace,
            json={
                "upsert_rows": [{"id": 1, "vector": [1, 0]}],
                "distance_metric": "cosine_distance",
            },
        ).is_success
        assert client.delete(endpoint, headers=auth("writer")).status_code == 403
        assert client.delete("/v1/namespaces/other/index", headers=auth("scoped")).status_code == 403
        assert client.delete("/v1/namespaces/missing/index").status_code == 404
        assert client.patch(legacy + "/metadata", json={"read_only": True}).is_success
        assert client.delete(endpoint, headers=auth("scoped")).status_code == 400
        assert client.patch(legacy + "/metadata", json={"read_only": False}).is_success
        assert client.delete(endpoint, headers=auth("scoped")).json() == {"status": "ok"}
        spec = {"rank_by": ["vector", "ANN", [1, 0]], "top_k": 5}
        assert [row["id"] for row in client.post(namespace + "/query", json=spec).json()["rows"]] == [1]
        assert client.post(namespace, json={"upsert_rows": [{"id": 2, "vector": [0, 1]}]}).is_success
        assert [row["id"] for row in client.post(namespace + "/query", json=spec).json()["rows"]] == [
            1,
            2,
        ]
    store = Store(path)
    with store.transaction() as db:
        assert all(
            db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0 for table in index.TABLES
        )
    index.backfill(store)
    with store.transaction() as db:
        assert index.indexed(db, store.info(db, "owned"))
        assert index.verify(store, db, "owned") == []
