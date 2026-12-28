from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

from reef import readers
from reef.api import create_app
from reef.store import Store


def test_pinning_status_reports_active_matching_snapshot(tmp_path, monkeypatch):
    busy, release = Event(), Event()
    original = readers.search

    def pause(rows, body, *args):
        if body["top_k"] == 2:
            busy.set()
            assert release.wait(5)
        return original(rows, body, *args)

    monkeypatch.setattr(readers, "search", pause)
    auth = {"Authorization": "Bearer local"}
    base = "/v2/namespaces/docs"
    legacy = "/v1/namespaces/docs/metadata"
    cold = {"ready_replicas": 0, "replicas": 0, "utilization": 0.0}
    ready = {"ready_replicas": 2, "replicas": 2, "utilization": 0.0}
    with TestClient(create_app(tmp_path / "cache.db", "local"), headers=auth) as client:
        assert client.post(base, json={"upsert_rows": [{"id": 1}]}).is_success
        assert client.patch(legacy, json={"pinning": {"replicas": 2}}).is_success

        def status():
            return client.get(base + "/metadata").json()["pinning"]

        assert status() == {"replicas": 2, "status": cold}
        assert client.get(legacy).json()["approx_num_rows"] == 1
        body = {"rank_by": ["id", "asc"], "top_k": 1}
        assert client.post(base + "/query", json=body).is_success
        assert status()["status"] == ready
        with ThreadPoolExecutor(max_workers=1) as pool:
            request = pool.submit(client.post, base + "/query", json=body | {"top_k": 2})
            try:
                assert busy.wait(5)
                assert status()["status"] == ready | {"utilization": 0.5}
                assert client.post(base, json={"upsert_rows": [{"id": 2}]}).is_success
                assert status()["status"] == cold
                assert client.post(base + "/query", json=body).is_success
                assert status()["status"] == ready
            finally:
                release.set()
            assert request.result(5).is_success
        assert client.patch(legacy, json={"pinning": None}).is_success
        assert "pinning" not in client.get(base + "/metadata").json()


def test_maximum_pins_allows_updates_and_reuses_released_capacity(tmp_path):
    store = Store(tmp_path / "pins.db")
    with store.transaction(write=True) as db:
        for i in range(257):
            name = f"ns-{i}"
            store.write(db, name, {"create_namespace": True, "schema": {"id": "uint"}})
            if i < 256:
                readers.configure(db, name, True)
        with pytest.raises(ValueError, match="At most 256"):
            readers.configure(db, "ns-256", True)
        readers.configure(db, "ns-0", {"replicas": 3})
        assert db.execute("SELECT workers FROM pins WHERE name='ns-0'").fetchone()[0] == 3
        readers.configure(db, "ns-0", None)
        readers.configure(db, "ns-256", True)
        assert db.execute("SELECT count(*) FROM pins").fetchone()[0] == 256
