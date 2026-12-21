import pytest
from fastapi.testclient import TestClient

from reef.api import create_app
from reef.query import query
from reef.ranking import rank
from reef.store import Store


def test_query_sort_rejects_arrays_and_ninth_key():
    rows = [{"id": 2, "tags": ["b"]}, {"id": 1, "tags": ["a"]}]
    schema = {"id": "uint", "tags": "[]string", **{f"n{i}": "int" for i in range(9)}}
    keys = [[f"n{i}", "asc"] for i in range(9)]
    assert [row["id"] for row, _ in rank(rows, keys[:8], schema, None)] == [1, 2]
    with pytest.raises(ValueError, match="at most 8"):
        rank(rows, keys, schema, None)
    with pytest.raises(ValueError, match="array"):
        rank(rows, ["tags", "asc"], schema, None)


def test_bm25_length_validation_precedes_tokenization_for_strings_and_arrays():
    schema = {
        "text": {"type": "string", "full_text_search": True},
        "terms": {"type": "[]string", "full_text_search": {"tokenizer": "pre_tokenized_array"}},
    }
    rows = [{"id": 0, "text": "coral", "terms": ["reef"]}]
    assert rank(rows, ["text", "BM25", "coral" + " " * 8187], schema, None)
    for expr in (["text", "BM25", "é" * 8193], ["terms", "BM25", ["x" * 4096, "y" * 4097]]):
        with pytest.raises(ValueError, match="8192"):
            rank(rows, expr, schema, None)


def test_eventual_staleness_requires_one_to_3600_seconds():
    rows = [{"id": 0}]
    for value in (1, 3600, 0, 3601, True):
        spec = {
            "consistency": {"level": "eventual", "max_staleness_seconds": value},
            "rank_by": ["id", "asc"],
            "top_k": 1,
        }
        if type(value) is int and 1 <= value <= 3600:
            assert query(rows, spec, {"id": "uint"}, None)["rows"] == [{"id": 0}]
        else:
            with pytest.raises(ValueError, match="max_staleness_seconds"):
                query(rows, spec, {"id": "uint"}, None)


@pytest.mark.parametrize("kind", ["int", "float"])
def test_signed_attribute_ranking_requires_protection(kind):
    rows = [{"id": 0, "score": -2}, {"id": 1, "score": 3}]
    schema = {"score": kind}
    value = ["Attribute", "score"]
    for expr in (value, ["Sum", [3, value]], ["Max", [-1, value]], ["Product", 2, value]):
        with pytest.raises(ValueError, match="protected signed"):
            rank(rows, expr, schema, None)
    assert rank(rows, ["Max", [0, value]], schema, None) == [(rows[1], 3)]
    assert [row["id"] for row, _ in rank(rows, ["Saturate", value, {"midpoint": 3}], schema, None)] == [
        1
    ]
    assert rank(rows, ["Decay", value, {"midpoint": 3}], schema, None) == [(rows[0], 1), (rows[1], 0.5)]
    assert rank(rows, ["Dist", value, 0], schema, None) == [(rows[1], 3), (rows[0], 2)]


def test_datetime_dist_maps_missing_values_to_epoch_without_query_error():
    rows = [{"id": 0}, {"id": 1, "at": None}, {"id": 2, "at": "1970-01-02T00:00:00Z"}]
    schema = {"at": "datetime"}
    expr = ["Dist", ["Attribute", "at"], "1970-01-03T00:00:00Z"]
    assert rank(rows, expr, schema, None) == [
        (rows[0], 172800000),
        (rows[1], 172800000),
        (rows[2], 86400000),
    ]
    decay = ["Decay", expr, {"midpoint": "1d"}]
    assert [row["id"] for row, _ in rank(rows, decay, schema, None)] == [2, 0, 1]


def test_partitioned_dense_query_enforces_same_offset_boundary(tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_INDEX", "0")
    base = "/v2/namespaces/shards"
    with TestClient(
        create_app(tmp_path / "shards.db", "local"), headers={"Authorization": "Bearer local"}
    ) as client:
        assert client.post(
            base,
            json={
                "sharding": {"num_shards": 2},
                "distance_metric": "cosine_distance",
                "upsert_rows": [{"id": 1, "vector": [1, 0]}, {"id": 2, "vector": [0, 1]}],
            },
        ).is_success
        spec = {"rank_by": ["vector", "ANN", [1, 0]]}
        path = base + "/query"
        assert client.post(path, json=spec | {"top_k": 10000}).is_success
        allowed = client.post(path, json=spec | {"top_k": 9998, "offset": 1})
        assert allowed.status_code == 200 and [row["id"] for row in allowed.json()["rows"]] == [2]
        assert client.post(path, json=spec | {"top_k": 9999, "offset": 1}).status_code == 400


@pytest.mark.parametrize("required", [False, True])
def test_require_knn_filters_is_opt_in_for_public_queries(tmp_path, monkeypatch, required):
    monkeypatch.setenv("REEF_REQUIRE_KNN_FILTERS", "1" if required else "0")
    base = "/v2/namespaces/docs"
    legacy = "/v1/namespaces/docs"
    spec = {"rank_by": ["vector", "kNN", [1, 0]], "top_k": 1}
    filtered = spec | {"filters": ["id", "Eq", 1]}
    with TestClient(
        create_app(tmp_path / "vectors.db", "local"), headers={"Authorization": "Bearer local"}
    ) as client:
        assert client.post(
            base,
            json={
                "upsert_rows": [{"id": 1, "vector": [1, 0]}],
                "distance_metric": "cosine_distance",
            },
        ).is_success
        for route, body in (
            (base + "/query", spec),
            (base + "/query", spec | {"filters": None}),
            (base + "/query", {"queries": [filtered, spec]}),
            (legacy + "/query", spec),
        ):
            response = client.post(route, json=body)
            assert response.status_code == (400 if required else 200)
            if required:
                assert response.json()["error"] == "kNN requires filters"
        assert client.post(base + "/query", json={"queries": [filtered, filtered]}).is_success
        assert client.post(legacy + "/query", json=spec | {"filters": {"id": [["Eq", 1]]}}).is_success
        assert client.post(legacy + "/_debug/recall", json=spec).is_success


def test_invalid_limit_is_rejected_before_documents_are_read(client, monkeypatch):
    url = "/v2/namespaces/docs"
    rows = [{"id": i, "t": "coral", "v": [1.0, i, 0.0]} for i in range(50)]
    schema = {"t": {"type": "string", "full_text_search": True}, "v": {"type": "[3]f32", "ann": True}}
    body = {"schema": schema, "distance_metric": "cosine_distance", "upsert_rows": rows}
    assert client.post(url, json=body).is_success
    scans = []
    scan = Store.scan

    def counted(*args):
        scans.append(args[2])
        return scan(*args)

    monkeypatch.setattr(Store, "scan", counted)
    message = "limit must be an integer from 1 to 10000"
    for rank_by in (["id", "asc"], ["t", "BM25", "coral"], ["v", "ANN", [1, 0, 0]]):
        response = client.post(url + "/query", json={"rank_by": rank_by, "top_k": -1})
        assert (response.status_code, response.json()["error"]) == (400, message)
    response = client.post(url + "/query", json={"aggregate_by": {"n": ["Count"]}, "limit": 0})
    assert (response.status_code, response.json()["error"]) == (400, message)
    assert scans == []
    # A filter is still validated first, so its error wins over the limit's.
    response = client.post(url + "/query", json={"rank_by": ["id", "asc"], "top_k": -1, "filters": "x"})
    assert (response.status_code, response.json()["error"]) == (400, "Invalid filter expression")
