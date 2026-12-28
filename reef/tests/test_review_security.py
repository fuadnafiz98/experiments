"""Security of the routes: errors, permissions and the cost of long lists."""

import json

import pytest
from fastapi.testclient import TestClient

from reef import attributes
from reef.api import create_app

ADMIN = "k" * 20


@pytest.fixture
def scoped(tmp_path, monkeypatch):
    """Yield a function that sends a request with a key named after its permissions."""
    grants = [
        {"key": "+".join(some), "prefix": prefix, "permissions": some}
        for prefix, some in (("team-", ["write"]), ("team-", ["read", "write"]), ("", ["metrics"]))
    ]
    path = tmp_path / "access.json"
    path.write_text(json.dumps(grants))
    monkeypatch.setenv("REEF_ACCESS_FILE", str(path))
    with TestClient(create_app(tmp_path / "t.db", ADMIN)) as client:

        def send(key, method, url, **options):
            return client.request(method, url, headers={"Authorization": f"Bearer {key}"}, **options)

        body = {"upsert_rows": [{"id": 1, "secret_attribute": "x"}]}
        assert send(ADMIN, "POST", "/v2/namespaces/team-a", json=body).is_success
        yield send


@pytest.mark.parametrize("part", [["rank_by", "Embed"], "rank_by Embed", 5, None, ["Embed"]])
def test_explain_refuses_or_explains_malformed_parts_without_an_internal_error(client, part):
    write = {"upsert_rows": [{"id": 1}]}
    assert client.post("/v2/namespaces/n", json=write).is_success
    body = {"queries": [part, "Embed"]}
    assert client.post("/v2/namespaces/n/query", json=body).status_code == 400
    assert client.post("/v2/namespaces/n/explain_query", json=body).status_code in (200, 400)
    body = {"queries": [part], "x": "Embed"}
    assert client.post("/v2/namespaces/n/explain_query", json=body).status_code in (200, 400)


def test_a_metadata_change_without_read_permission_shows_no_metadata(scoped):
    url = "/v1/namespaces/team-a/metadata"
    assert scoped("write", "GET", url).status_code == 403
    for change in ({"read_only": True}, {"read_only": False, "pinning": None}):
        answer = scoped("write", "PATCH", url, json=change)
        assert (answer.status_code, answer.json()) == (200, change)
    full = scoped("read+write", "PATCH", url, json={"read_only": True}).json()
    assert full["read_only"] is True and "secret_attribute" in full["schema"]
    assert "secret_attribute" in scoped(ADMIN, "PATCH", url, json={"read_only": True}).json()["schema"]


def test_the_write_role_ends_read_only_mode_and_deletes(scoped):
    """Check the documented role table; see Key roles in COMPATIBILITY.md."""
    metadata, documents = "/v1/namespaces/team-a/metadata", "/v2/namespaces/team-a"
    assert scoped("write", "PATCH", metadata, json={"read_only": True}).is_success
    assert scoped("write", "POST", documents, json={"upsert_rows": [{"id": 2}]}).status_code == 400
    assert scoped("write", "DELETE", documents).status_code == 200
    assert scoped("write", "DELETE", "/v2/namespaces/other").status_code == 403


def test_a_metrics_key_reads_no_names(scoped):
    text = scoped("metrics", "GET", "/metrics").text
    assert "reef_http_requests_total" in text and "team-a" not in text


@pytest.fixture
def lookups(monkeypatch):
    """Count how many operands the planner looked up."""
    counted = []
    lookup = attributes._Planner.lookup

    def counting(self, *args):
        counted.append(1)
        return lookup(self, *args)

    several = attributes._Planner.lookups

    def counting_several(self, *args):
        counted.append(args)
        return several(self, *args)

    monkeypatch.setattr(attributes._Planner, "lookup", counting)
    monkeypatch.setattr(attributes._Planner, "lookups", counting_several)
    return counted


@pytest.mark.parametrize("operator", ["In", "NotIn"])
@pytest.mark.parametrize("shape", ["sort", "count", "group"])
@pytest.mark.parametrize("size", [1500, 31_000, 200_000])
def test_a_list_longer_than_the_namespace_is_not_looked_up(
    client, monkeypatch, lookups, operator, shape, size
):
    rows = [{"id": n, "n": n % 700, "cat": f"c{n % 3}"} for n in range(900)]
    assert client.post("/v2/namespaces/n", json={"upsert_rows": rows}).is_success
    body = {
        "sort": {"rank_by": ["id", "desc"], "limit": 1000},
        "count": {"aggregate_by": {"c": ["Count"]}},
        "group": {"aggregate_by": {"c": ["Count"]}, "group_by": ["cat"]},
    }[shape] | {"filters": ["n", operator, list(range(500, 500 + size))]}
    found = client.post("/v2/namespaces/n/query", json=body)
    assert client.post("/v2/namespaces/n/explain_query", json=body).is_success
    assert lookups == []
    monkeypatch.setenv("REEF_INDEX", "0")
    scanned = client.post("/v2/namespaces/n/query", json=body)
    keys = "rows", "aggregations", "aggregation_groups"
    assert [found.json().get(k) for k in keys] == [scanned.json().get(k) for k in keys]


def test_repeated_operands_count_once(client, lookups):
    rows = [{"id": n, "n": n} for n in range(100)]
    assert client.post("/v2/namespaces/n", json={"upsert_rows": rows}).is_success
    body = {"rank_by": ["id", "asc"], "limit": 5, "filters": ["n", "In", [3, 4] * 5000]}
    answer = client.post("/v2/namespaces/n/query", json=body)
    assert [row["id"] for row in answer.json()["rows"]] == [3, 4]
    assert answer.headers["x-reef-plan"] == "candidates" and lookups
