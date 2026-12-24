"""Check the SQL row-count path against the document scan and HTTP accounting."""

import base64
import json

import pytest
from fastapi.testclient import TestClient

from reef import deadline, source
from reef import query as query_module
from reef.api import create_app
from reef.query import query
from reef.source import IndexedSource
from reef.store import Store, encode


def test_count_uses_stored_bytes_without_document_decode(client, monkeypatch):
    url = "/v2/namespaces/notes"
    rows = [{"id": 1, "title": "café"}, {"id": 2, "title": "海"}]
    assert client.post(url, json={"upsert_rows": rows}).status_code == 200
    aggregate = {"aggregate_by": {"n": ["Count"], "all": ["Count"]}}
    scan = client.post(url + "/query", json={**aggregate, "filters": ["id", "Gte", 0]}).json()

    def unexpected_scan(*args):
        pytest.fail("A plain Count should not read document bodies")

    monkeypatch.setattr(Store, "scan", unexpected_scan)
    response = client.post(url + "/query", json=aggregate)
    assert response.status_code == 200
    result = response.json()
    assert result["aggregations"] == scan["aggregations"] == {"n": 2, "all": 2}
    assert result["billing"] == scan["billing"]
    assert result["billing"]["billable_logical_bytes_queried"] == sum(len(encode(r)) for r in rows)
    assert result["performance"]["exhaustive_search_count"] == 2
    assert client.post(url, json={"deletes": [1, 2]}).status_code == 200
    empty = client.post(url + "/query", json=aggregate).json()
    assert empty["aggregations"] == {"n": 0, "all": 0}
    assert empty["billing"]["billable_logical_bytes_queried"] == 0


def test_count_preserves_access_validation_and_multi_query_accounting(client):
    url = "/v2/namespaces/items"
    assert client.post(url, json={"upsert_rows": [{"id": 1, "tag": "blue"}, {"id": 2}]}).is_success
    query = url + "/query"
    count = {"aggregate_by": {"n": ["Count"]}}
    field = {"aggregate_by": {"n": ["Count", "tag"]}}
    single = client.post(query, json=count).json()
    multi = client.post(query, json={"queries": [count, field]}).json()
    assert multi["results"] == [{"aggregations": {"n": 2}}, {"aggregations": {"n": 1}}]
    assert (
        multi["billing"]["billable_logical_bytes_queried"]
        == single["billing"]["billable_logical_bytes_queried"]
    )
    for invalid in (
        {"aggregate_by": {}},
        {"aggregate_by": {"n": ["Count", 1, 2]}},
        {**count, "offset": 1},
    ):
        assert client.post(query, json=invalid).status_code == 400


def answers(client, url, body, monkeypatch):
    """(indexed, REEF_INDEX=0) answers: status, aggregations and the read accounting."""
    results = []
    for enabled in ("1", "0"):
        monkeypatch.setenv("REEF_INDEX", enabled)
        response = client.post(url + "/query", json=body)
        result = response.json()
        results.append(
            (
                response.status_code,
                result.get("aggregations"),
                result.get("billing", {}).get("billable_logical_bytes_queried"),
                result.get("performance", {}).get("exhaustive_search_count"),
            )
        )
    return results


COUNT = {"aggregate_by": {"n": ["Count"]}}


def test_count_reads_only_its_own_namespace(client, monkeypatch):
    small = [{"id": 1, "note": "a"}, {"id": 2}]
    large = [{"id": key, "note": "x" * key} for key in range(1, 6)]
    for name, rows in (("small", small), ("large", large), ("empty", [{"id": 9}])):
        assert client.post(f"/v2/namespaces/{name}", json={"upsert_rows": rows}).is_success
    assert client.post("/v2/namespaces/empty", json={"deletes": [9]}).is_success
    for name, rows in (("small", small), ("large", large), ("empty", [])):
        size = sum(len(encode(row)) for row in rows)
        indexed, exhaustive = answers(client, f"/v2/namespaces/{name}", COUNT, monkeypatch)
        assert indexed == exhaustive == (200, {"n": len(rows)}, size, len(rows)), name
        metadata = client.get(f"/v2/namespaces/{name}/metadata").json()
        assert metadata["approx_row_count"] == len(rows)
        assert metadata["approx_logical_bytes"] == size


def test_encrypted_count_is_billed_by_plaintext(tmp_path, monkeypatch):
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    rows = [{"id": key, "note": "secret" * key} for key in range(1, 4)]
    body = {"encryption": {"mode": "customer-managed", "key_name": "k"}, "upsert_rows": rows}
    with TestClient(create_app(tmp_path / "x.db", "k"), headers={"Authorization": "Bearer k"}) as client:
        assert client.post("/v2/namespaces/sealed", json=body).is_success
        size = sum(len(encode(row)) for row in rows)
        for body in (COUNT, {**COUNT, "filters": ["id", "Gte", 0]}):
            indexed, exhaustive = answers(client, "/v2/namespaces/sealed", body, monkeypatch)
            assert indexed == exhaustive == (200, {"n": 3}, size, 3), body
        metadata = client.get("/v2/namespaces/sealed/metadata").json()
        assert (metadata["approx_row_count"], metadata["approx_logical_bytes"]) == (3, size)
    # Encrypted namespaces are never indexed; if one were, Count must still bill plaintext.
    store = Store(tmp_path / "x.db")
    with store.transaction() as db:
        info = store.info(db, "sealed")
        sealed = IndexedSource(store, db, info)
        sealed.indexed = True
        assert query(sealed, COUNT, info["schema"], info["metric"]) == {"aggregations": {"n": 3}}
        assert (sealed.examined, sealed.size) == (3, size)


def pair(client, name, rows):
    """Write `rows` to a namespace, and other documents under the same ids to a second one."""
    schema = {"id": "uint", "text": {"type": "string", "full_text_search": True}}
    others = [{**row, "tag": "red", "w": 1, "text": "coral"} for row in rows] + [
        {"id": 1000, "tag": "red"}
    ]
    for target, documents in ((name, rows), (f"{name}-neighbour", others)):
        body = {"schema": schema, "upsert_rows": documents}
        assert client.post(f"/v2/namespaces/{target}", json=body).is_success


# Counts the index answers without reading a document: by postings, by the ordered index, by value.
INDEXED_COUNTS = [
    {**COUNT, "filters": ["tag", "In", ["red", "blue"]]},
    {**COUNT, "filters": ["w", "Gte", 1]},
    {**COUNT, "filters": ["And", [["w", "Lt", 2], ["tag", "Eq", "red"]]]},
    {**COUNT, "group_by": ["tag"]},
    {**COUNT, "group_by": ["w"]},
]


def results(client, url, body, monkeypatch):
    """(indexed, REEF_INDEX=0) result of a query, without its accounts."""
    found = []
    for enabled in ("1", "0"):
        monkeypatch.setenv("REEF_INDEX", enabled)
        response = client.post(url + "/query", json=body)
        assert response.status_code == 200, response.text
        result = response.json()
        found.append({name: result.get(name) for name in ("rows", "aggregations", "aggregation_groups")})
    return found


def test_indexed_counts_ignore_a_namespace_with_the_same_ids_and_values(client, monkeypatch):
    rows = [
        {"id": key, "w": key % 3, "tag": "red" if key % 4 else "blue", "text": "coral"}
        for key in range(1, 25)
    ]
    pair(client, "mine", rows)
    with monkeypatch.context() as patch:
        patch.setattr(Store, "scan", lambda *args: pytest.fail("the index answers these counts"))
        patch.setattr(IndexedSource, "fetch", lambda *args: pytest.fail("no document is needed"))
        for body in INDEXED_COUNTS:
            assert client.post("/v2/namespaces/mine/query", json=body).status_code == 200, body
    for body in INDEXED_COUNTS:
        indexed, exhaustive = results(client, "/v2/namespaces/mine", body, monkeypatch)
        assert indexed == exhaustive, body
    assert results(client, "/v2/namespaces/mine", INDEXED_COUNTS[1], monkeypatch)[0]["aggregations"] == {
        "n": 16
    }


def test_counts_on_an_encrypted_copy_beside_its_indexed_source(tmp_path, monkeypatch):
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    rows = [{"id": key, "w": key % 3, "tag": "red" if key % 4 else "blue"} for key in range(1, 25)]
    size = sum(len(encode(row)) for row in rows)
    with TestClient(create_app(tmp_path / "x.db", "k"), headers={"Authorization": "Bearer k"}) as client:
        assert client.post("/v2/namespaces/plain", json={"upsert_rows": rows}).is_success
        encryption = {"mode": "customer-managed", "key_name": "k"}
        copy = {"source_namespace": "plain", "dest_encryption": encryption}
        assert client.post("/v2/namespaces/sealed", json={"copy_from_namespace": copy}).is_success
        assert client.post("/v2/namespaces/plain", json={"deletes": [1, 2, 3]}).is_success
        for body in (COUNT, *INDEXED_COUNTS):
            indexed, exhaustive = answers(client, "/v2/namespaces/sealed", body, monkeypatch)
            assert indexed == exhaustive and indexed[2:] == (size, 24), body
            indexed, exhaustive = results(client, "/v2/namespaces/sealed", body, monkeypatch)
            assert indexed == exhaustive, body
        assert answers(client, "/v2/namespaces/sealed", COUNT, monkeypatch)[0][1] == {"n": 24}


def test_bm25_ties_across_a_page_boundary_ignore_a_second_namespace(client, monkeypatch):
    # 2 and 10 tie, and their stored keys sort the other way round.
    rows = [{"id": key, "text": "coral reef" if key == 7 else "coral"} for key in range(1, 13)]
    pair(client, "ties", [*rows, {"id": 13, "text": "kelp"}])
    ranked = [1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 7]
    for offset in range(12):
        body = {"rank_by": ["text", "BM25", "coral"], "limit": 2, "offset": offset}
        indexed, exhaustive = results(client, "/v2/namespaces/ties", body, monkeypatch)
        assert indexed == exhaustive
        assert [row["id"] for row in indexed["rows"]] == ranked[offset : offset + 2]


def test_count_on_pinned_and_unindexed_namespaces(client, monkeypatch):
    url = "/v2/namespaces/pinned"
    rows = [{"id": key, "tag": "t" * key} for key in range(1, 8)]
    assert client.post(url, json={"upsert_rows": rows}).is_success
    size = sum(len(encode(row)) for row in rows)
    expected = (200, {"n": 7}, size, 7)
    assert answers(client, url, COUNT, monkeypatch) == [expected, expected]
    meta = "/v1/namespaces/pinned/metadata"
    assert client.patch(meta, json={"pinning": {"replicas": 1}}).is_success

    def unexpected_count(source):
        pytest.fail("a pinned namespace is not read through the indexed source")

    monkeypatch.setattr(IndexedSource, "count_all", unexpected_count)
    assert answers(client, url, COUNT, monkeypatch) == [expected, expected]


def test_mixed_and_filtered_counts_match_the_exhaustive_path(client, monkeypatch):
    url = "/v2/namespaces/mixed"
    rows = [{"id": key, "w": key % 3, "tag": None if key % 4 else "x"} for key in range(1, 21)]
    assert client.post(url, json={"upsert_rows": rows}).is_success
    queries = [
        {"aggregate_by": {"n": ["Count"], "total": ["Sum", "w"]}},
        {"aggregate_by": {"n": ["Count"], "tags": ["Count", "tag"]}},
        {**COUNT, "filters": ["w", "Eq", 1]},
        {**COUNT, "filters": ["id", "Gt", 100]},
        {"queries": [COUNT, {**COUNT, "filters": ["w", "Eq", 2]}]},
    ]
    for body in queries:
        indexed, exhaustive = answers(client, url, body, monkeypatch)
        assert indexed == exhaustive and indexed[0] == 200, body
    assert answers(client, url, queries[0], monkeypatch)[0][1] == {"n": 20, "total": 21}


@pytest.mark.parametrize("late", ["before", "during"])
def test_count_statement_honours_the_query_deadline(client, monkeypatch, late):
    url = "/v2/namespaces/slow"
    assert client.post(url, json={"upsert_rows": [{"id": 1}, {"id": 2}]}).is_success
    now = [0.0]
    monkeypatch.setattr(deadline, "monotonic", lambda: now[0])
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "5")
    statements = []
    totals, spec = source.payload_totals, query_module._aggregate_spec

    def expire_then(function):
        def expired(*args):
            now[0] += 10
            return function(*args)

        return expired

    def counted(*args):
        statements.append(args)
        return totals(*args)

    monkeypatch.setattr(source, "payload_totals", expire_then(counted) if late == "during" else counted)
    if late == "before":
        monkeypatch.setattr(query_module, "_aggregate_spec", expire_then(spec))
    response = client.post(url + "/query", json=COUNT)
    assert response.status_code == 503
    assert "REEF_QUERY_TIMEOUT_SECONDS" in response.json()["error"]
    assert len(statements) == (late == "during")
