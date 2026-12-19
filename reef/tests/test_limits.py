import gzip
import json
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from reef import api
from reef.api import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "test.db", "k")
    with TestClient(app, headers={"Authorization": "Bearer k"}) as c:
        yield c


def group_query(client, aliases, extra=()):
    group_by = [{f"a{i}": ["ForEachUnique", "tags"]} for i in range(aliases)] + list(extra)
    body = {"aggregate_by": {"c": ["Count"]}, "group_by": group_by, "limit": 1}
    return client.post("/v2/namespaces/g/query", json=body)


def test_group_by_cross_product_rejected_before_expansion(client):
    rows = [{"id": i, "tags": [f"t{j}" for j in range(10)], "k": i % 2} for i in range(1, 4)]
    assert client.post("/v2/namespaces/g", json={"upsert_rows": rows}).status_code == 200
    response = group_query(client, 4, ["k"])
    assert response.status_code == 200
    assert response.json()["aggregation_groups"] == [
        {"a0": "t0", "a1": "t0", "a2": "t0", "a3": "t0", "k": 0, "c": 1}
    ]
    start = time.monotonic()
    response = group_query(client, 6)
    assert response.status_code == 400 and "too many groups" in response.json()["error"]
    assert time.monotonic() - start < 1


def test_group_by_total_memberships_bounded(client, monkeypatch):
    rows = [{"id": i, "tags": ["a", "b", "c"]} for i in range(1, 6)]
    assert client.post("/v2/namespaces/g", json={"upsert_rows": rows}).status_code == 200
    monkeypatch.setattr("reef.query.MAX_GROUP_MEMBERSHIPS", 10)
    assert group_query(client, 1).status_code == 200
    assert group_query(client, 2).status_code == 400


def test_body_parsed_off_event_loop(client, monkeypatch):
    entered, release = threading.Event(), threading.Event()

    def loads(data):
        entered.set()
        release.wait(1.5)
        return json.loads(data)

    monkeypatch.setattr(api, "json", SimpleNamespace(loads=loads))
    # This test needs a slow parse; lift the container pre-check (tested in test_request_limits).
    monkeypatch.setenv("REEF_MAX_QUERY_JSON_CONTAINERS", "2000000")
    raw = b'{"filters":[' + b"[]," * 1_000_000 + b"[]]}"
    result = {}

    def post():
        result["response"] = client.post(
            "/v2/namespaces/g/query", content=gzip.compress(raw), headers={"Content-Encoding": "gzip"}
        )

    worker = threading.Thread(target=post)
    worker.start()
    try:
        assert entered.wait(5)
        start = time.monotonic()
        assert client.get("/healthz").status_code == 200
        elapsed = time.monotonic() - start
    finally:
        release.set()
        worker.join()
    assert elapsed < 1
    assert result["response"].status_code in (400, 404)
