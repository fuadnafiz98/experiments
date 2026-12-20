"""Check the SQL row-count path against the document scan and HTTP accounting."""

import pytest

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
