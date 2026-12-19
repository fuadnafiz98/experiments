from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
from fastapi.testclient import TestClient

from reef import api, store
from reef.admission import QueryBusy, QueryGate, slots


def test_query_gate_wakes_waiter_and_releases_after_exception(monkeypatch):
    gate = QueryGate(timeout=5)
    waiting = Event()
    original_wait = gate._changed.wait

    def wait(*args):
        waiting.set()
        return original_wait(*args)

    monkeypatch.setattr(gate._changed, "wait", wait)

    def run():
        with gate.admit("ns", weight=16):
            return gate._active["ns"]

    with ThreadPoolExecutor(max_workers=1) as pool:
        with pytest.raises(RuntimeError, match="abort"):
            with gate.admit("ns", weight=16):
                future = pool.submit(run)
                assert waiting.wait(5)
                assert not future.done()
                raise RuntimeError("abort")
        assert future.result(5) == 16
    assert gate._active == {}


def test_query_slot_weights_and_pinned_isolation():
    gate = QueryGate(timeout=0)
    vector = {"rank_by": ["vector", "kNN", [1, 0]]}
    ann = {"rank_by": ["vector", "ANN", [1, 0]]}
    assert slots({"queries": [vector, ann, vector]}) == 5
    with gate.admit("busy", weight=15):
        with pytest.raises(QueryBusy), gate.admit("busy", weight=2):
            pytest.fail("over-capacity request was admitted")
        with gate.admit("busy", weight=16, pinned=True), gate.admit("other", weight=16):
            assert gate._active == {"busy": 15, "other": 16}
        with pytest.raises(ValueError), gate.admit("busy", weight=17, pinned=True):
            pytest.fail("request weight above the limit was admitted")
    assert gate._active == {}


def test_v2_legacy_and_async_recall_share_query_admission(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "QueryGate", lambda: QueryGate(timeout=0))
    # This test isolates the per-namespace gate; the process-wide cap is tested in test_request_limits.
    monkeypatch.setenv("REEF_MAX_CONCURRENT_QUERIES", "32")
    filled = Barrier(9)
    release = Event()
    original = api.run_search

    def pause(source, body, schema, metric):
        if body.get("top_k") == 2 and getattr(source, "name", None) == "busy":
            filled.wait(5)
            assert release.wait(5)
            raise ValueError("aborted query")
        return original(source, body, schema, metric)

    monkeypatch.setattr(api, "run_search", pause)
    headers = {"Authorization": "Bearer test-key"}
    with TestClient(api.create_app(tmp_path / "test.db", "test-key"), headers=headers) as client:
        for namespace in ("busy", "other"):
            assert client.post(
                f"/v2/namespaces/{namespace}",
                json={
                    "upsert_rows": [{"id": 0, "vector": [1, 0]}],
                    "distance_metric": "cosine_distance",
                },
            ).is_success
        spec = {"rank_by": ["vector", "kNN", [1, 0]], "top_k": 1}
        legacy = "/v1/namespaces/busy/query"
        recall = "/v1/namespaces/busy/_debug/recall"
        query = "/v2/namespaces/busy/query"
        assert client.post(query, json={"queries": [spec] * 9}).status_code == 400
        with ThreadPoolExecutor(max_workers=8) as pool:
            requests = [pool.submit(client.post, query, json=spec | {"top_k": 2}) for _ in range(8)]
            try:
                filled.wait(5)
                assert client.post(query, json=spec).status_code == 429
                assert client.post(legacy, json=spec).status_code == 429
                assert client.post(recall, json=spec).status_code == 429
                pending = client.post(recall, json=spec, headers={"Prefer": "respond-async"})
                assert pending.status_code == 202
                result = client.get(pending.headers["location"]).json()["result"]
                assert result["error"]["status_code"] == 429
                assert client.post("/v2/namespaces/other/query", json=spec).is_success
                assert client.patch(
                    "/v1/namespaces/busy/metadata", json={"pinning": {"replicas": 1}}
                ).is_success
                assert client.post(query, json=spec).is_success
                assert client.patch("/v1/namespaces/busy/metadata", json={"pinning": None}).is_success
            finally:
                release.set()
            assert all(request.result(5).status_code == 400 for request in requests)
        assert client.post(query, json={"queries": [spec] * 8}).is_success
