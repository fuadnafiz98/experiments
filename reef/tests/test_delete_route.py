"""Deleting a namespace over HTTP: it is gone at once, while the worker still removes its rows."""

import time

import pytest
from fastapi.testclient import TestClient

from reef import api, builder, index
from reef.store import StillDropped
from reef.worker import RECLAIM

ADMIN = {"Authorization": "Bearer test-key"}
QUERY = {"rank_by": ["id", "asc"], "top_k": 100}


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A server whose removals take many steps and wait until `client.go_on()` is called."""
    monkeypatch.setattr("reef.store.FIRST_DROP_SECONDS", 0)
    monkeypatch.setattr(builder, "CLEAR_ROWS", 10)
    monkeypatch.setattr(builder, "DROPPED_DOCUMENTS", 5)
    monkeypatch.setattr(index.settings, "drain_pause", 0)
    held = []
    with TestClient(api.create_app(tmp_path / "x.db", "test-key"), headers=ADMIN) as test_client:
        store = test_client.app.state.startup.store
        submit = store.worker.submit

        def collect(kind, *names):
            if kind == builder.DROP:
                held.append((kind, *names))
            else:
                submit(kind, *names)

        def go_on():
            while held:
                submit(*held.pop())

        monkeypatch.setattr(store.worker, "submit", collect)
        test_client.go_on = go_on
        yield test_client


def fill(client, name, count=40, mark="old"):
    rows = [{"id": f"{mark}-{i}", "vector": [1.0, float(i)], "text": mark} for i in range(count)]
    schema = {"text": {"type": "string", "full_text_search": True}}
    body = {"upsert_rows": rows, "schema": schema, "distance_metric": "euclidean_squared"}
    assert client.post(f"/v2/namespaces/{name}", json=body).is_success


def rows_left(client, name):
    with client.app.state.startup.store.transaction() as db:
        return db.execute("SELECT count(*) FROM docs WHERE name=?", (name,)).fetchone()[0]


@pytest.mark.parametrize("pinned", [False, True])
def test_a_deleted_namespace_is_missing_everywhere_while_its_rows_are_removed(client, pinned):
    fill(client, "large")
    fill(client, "other")
    if pinned:
        assert client.patch("/v1/namespaces/large/metadata", json={"pinning": True}).is_success
    assert client.post("/v2/namespaces/large/query", json=QUERY).is_success
    assert client.delete("/v2/namespaces/large").json() == {"status": "OK"}
    assert rows_left(client, "large")
    assert [one["id"] for one in client.get("/v1/namespaces").json()["namespaces"]] == ["other"]
    for answer in (
        client.post("/v2/namespaces/large/query", json=QUERY),
        client.get("/v1/namespaces/large/metadata"),
        client.get("/v1/namespaces/large/schema"),
        client.get("/v1/namespaces/large/hint_cache_warm"),
        client.patch("/v1/namespaces/large/metadata", json={"read_only": True}),
        client.delete("/v1/namespaces/large/index"),
        client.delete("/v2/namespaces/large"),
    ):
        assert answer.status_code == 404, answer.request.url
    client.go_on()
    due = time.monotonic() + 20
    while rows_left(client, "large"):
        assert time.monotonic() < due
        time.sleep(0.02)
    assert len(client.post("/v2/namespaces/other/query", json=QUERY).json()["rows"]) == 40


def test_the_name_can_be_used_again_at_once(client):
    fill(client, "large")
    assert client.delete("/v1/namespaces/large").json() == {"status": "ok"}
    assert rows_left(client, "large")
    fill(client, "large", 3, "new")
    rows = client.post("/v2/namespaces/large/query", json=QUERY).json()["rows"]
    assert [row["id"] for row in rows] == ["new-0", "new-1", "new-2"]


def test_changes_of_settings_and_index_name_their_write(client):
    """The figure of the longest write says who held the lock, also for these routes."""
    fill(client, "ns")
    store, seen = client.app.state.startup.store, []
    original = store.write_queue.turn
    store.write_queue.turn = lambda *writer: seen.append(writer) or original(*writer)
    assert client.patch("/v1/namespaces/ns/metadata", json={"read_only": False}).is_success
    assert client.delete("/v1/namespaces/ns/index").is_success
    assert seen[0] == ("ns", "metadata") and ("ns", "delete index") in seen


def test_a_write_to_a_name_still_being_removed_says_so(client, monkeypatch):
    store = client.app.state.startup.store
    fill(client, "ns")
    monkeypatch.setattr(builder, "_remove_dropped", lambda *args: False)
    monkeypatch.setattr(store.write_queue, "wait", 0.2)
    assert client.delete("/v2/namespaces/ns").is_success
    answer = client.post("/v2/namespaces/ns", json={"upsert_rows": [{"id": 1}]})
    assert answer.status_code == 503
    assert StillDropped.message in answer.json()["error"]
    assert answer.headers["x-should-retry"] == "true" and "retry-after" in answer.headers


def test_the_space_of_a_deleted_namespace_is_returned_by_the_worker(client):
    """The work queue does it in the order of the writers, not each request beside them."""
    store, queued = client.app.state.startup.store, []
    fill(client, "ns", count=3)
    submit = store.worker.submit
    store.worker.submit = lambda kind, *names: queued.append(kind) or submit(kind, *names)
    assert client.delete("/v2/namespaces/ns").is_success
    assert queued == [builder.DROP, RECLAIM]
