import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
from fastapi.testclient import TestClient

from reef import api, store
from reef.admission import QueryBusy, QueryGate, QueryLimit, slots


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


def test_a_request_for_every_slot_is_admitted_while_small_ones_overlap():
    gate = QueryGate(timeout=2)
    stop = Event()

    def small():
        while not stop.is_set():
            with gate.admit("ns"):
                time.sleep(0.01)

    with ThreadPoolExecutor(max_workers=8) as pool:
        clients = [pool.submit(small) for _ in range(8)]
        try:
            for _ in range(20):
                with gate.admit("ns", weight=16):
                    assert gate._active == {"ns": 16}
        finally:
            stop.set()
        for client in clients:
            client.result(5)
    assert gate._active == {} and gate._waiting == {}


def test_waiting_requests_are_admitted_in_order_and_leave_the_queue_on_timeout():
    gate = QueryGate(timeout=5)
    order = []

    def run(weight):
        with gate.admit("ns", weight=weight):
            order.append(weight)

    def queued(count):
        for _ in range(1000):
            if len(gate._waiting.get("ns", ())) == count:
                return
            time.sleep(0.005)
        pytest.fail("the request did not queue")

    with ThreadPoolExecutor(max_workers=3) as pool:
        with gate.admit("ns"):
            futures = []
            for position, weight in enumerate((16, 2, 1), start=1):
                futures.append(pool.submit(run, weight))
                queued(position)
            # Another namespace has a queue of its own.
            with gate.admit("other", weight=16):
                pass
            gate.timeout = 0.01
            with pytest.raises(QueryBusy), gate.admit("ns"):
                pytest.fail("a later request passed the queue")
            gate.timeout = 0
            with pytest.raises(QueryBusy), gate.admit("ns"):
                pytest.fail("a request without a wait limit passed the queue")
            assert order == []
        for future in futures:
            future.result(5)
    assert order[0] == 16 and sorted(order) == [1, 2, 16]
    assert gate._active == {} and gate._waiting == {}


def test_a_request_that_gives_up_lets_the_next_in_line_in():
    gate = QueryGate()

    def run(weight):
        with gate.admit("ns", weight=weight):
            return time.monotonic()

    with ThreadPoolExecutor(max_workers=2) as pool, gate.admit("ns"):
        gate.timeout = 0.2
        large = pool.submit(run, 16)
        time.sleep(0.1)
        gate.timeout = 30
        started = time.monotonic()
        small = pool.submit(run, 1)
        with pytest.raises(QueryBusy):
            large.result(5)
        assert small.result(5) - started < 5


def test_the_wait_at_the_gate_is_not_taken_from_the_wait_for_an_executing_slot():
    """A small request behind a large one that gives up still gets its time for an executing slot."""
    gate = QueryGate(timeout=0.3)
    limit = QueryLimit(executing=1, waiting=8)

    def query(weight):
        deadline = time.monotonic() + gate.timeout
        with gate.admit("ns", weight=weight), limit.execute(deadline):
            return "answered"

    with ThreadPoolExecutor(max_workers=2) as pool:
        with gate.admit("ns"), limit.execute(time.monotonic()):
            large = pool.submit(query, 16)
            time.sleep(0.1)
            small = pool.submit(query, 1)
            with pytest.raises(QueryBusy, match="Namespace"):
                large.result(5)
            time.sleep(0.15)  # The small request has now waited longer than one time limit.
            assert not small.done()
        assert small.result(5) == "answered"


def test_a_refused_query_tells_the_client_when_to_come_back(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "QueryGate", lambda: QueryGate(timeout=0))
    headers = {"Authorization": "Bearer test-key"}
    with TestClient(api.create_app(tmp_path / "test.db", "test-key"), headers=headers) as client:
        assert client.post("/v2/namespaces/ns", json={"upsert_rows": [{"id": 0}]}).is_success
        limit = client.app.state.query_limit
        gate = client.app.state.startup.store.query_gate

        def refused():
            response = client.post(
                "/v2/namespaces/ns/query", json={"rank_by": ["id", "asc"], "top_k": 1}
            )
            assert response.status_code == 429
            assert response.headers["retry-after"] == "1"
            assert 800 <= int(response.headers["retry-after-ms"]) <= 1200
            assert response.headers["x-should-retry"] == "true"
            return response.json()["error"]

        with gate.admit("ns", weight=16):
            assert refused() == "Namespace query concurrency limit reached"
        monkeypatch.setattr(limit, "executing", 0)
        monkeypatch.setattr(limit, "waiting", 0)
        assert refused() == "Server query concurrency limit reached"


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
