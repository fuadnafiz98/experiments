import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from reef.api import create_app
from reef.readers import Readers
from reef.store import Store

HEADERS = {"Authorization": "Bearer local-test"}
BODY = {"rank_by": ["id", "asc"], "top_k": 10}


@pytest.fixture
def setup(tmp_path):
    path = tmp_path / "readers.db"
    with TestClient(create_app(path, "local-test"), headers=HEADERS) as client:
        for name, pinned in ("a", True), ("b", False), ("c", True):
            base = f"/v2/namespaces/{name}"
            assert client.post(base, json={"upsert_rows": [{"id": 1, "x": name}]}).is_success
            if pinned:
                meta = f"/v1/namespaces/{name}/metadata"
                assert client.patch(meta, json={"pinning": True}).is_success
        yield client, Store(path)


def run(store, cache, name):
    with store.transaction() as db:
        info = store.info(db, name)
        rows, size, hit, future = cache.submit(db, info, BODY)
        return hit, future and future.result()[0]["rows"]


def test_cold_pinned_load_does_not_block_other_namespaces(setup, monkeypatch):
    _, store = setup
    cache = Readers(store)
    assert run(store, cache, "c")[0] is False
    entered, unblock = threading.Event(), threading.Event()
    original = store.scan

    def scan(db, name, partition=None):
        if name == "a":
            entered.set()
            assert unblock.wait(5)
        return original(db, name, partition)

    monkeypatch.setattr(store, "scan", scan)
    with ThreadPoolExecutor(1) as pool:
        slow = pool.submit(run, store, cache, "a")
        assert entered.wait(2)
        try:
            with ThreadPoolExecutor(2) as others:
                b = others.submit(run, store, cache, "b")
                c = others.submit(run, store, cache, "c")
                assert b.result(timeout=1) == (False, None)
                assert c.result(timeout=1) == (True, [{"id": 1}])
            assert not slow.done()
        finally:
            unblock.set()
        assert slow.result(timeout=2) == (False, [{"id": 1}])
    assert run(store, cache, "a")[0] is True
    for _, pool, _, _ in cache.pools.values():
        pool.shutdown()


def test_concurrent_misses_share_one_load(setup, monkeypatch):
    _, store = setup
    cache = Readers(store)
    calls, entered, unblock = [], threading.Event(), threading.Event()
    original = store.scan

    def scan(db, name, partition=None):
        calls.append(name)
        entered.set()
        assert unblock.wait(5)
        return original(db, name, partition)

    monkeypatch.setattr(store, "scan", scan)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(run, store, cache, "a")
        assert entered.wait(2)
        second = pool.submit(run, store, cache, "a")
        time.sleep(0.1)
        unblock.set()
        assert first.result(timeout=2) == (False, [{"id": 1}])
        assert second.result(timeout=2) == (False, [{"id": 1}])
    assert calls == ["a"]
    assert not cache.loads
    cache.pools["a"][1].shutdown()


def test_stale_snapshot_after_release_is_not_cached(setup):
    client, store = setup
    cache = Readers(store)
    with store.transaction() as stale:
        info = store.info(stale, "a")
        assert client.delete("/v2/namespaces/a").is_success
        cache.release("a")
        rows, size, hit, future = cache.submit(stale, info, BODY)
    assert future.result()[0]["rows"] == [{"id": 1}]
    assert hit is False and cache.pools == {} and cache.loads == {}


def test_release_during_load_prevents_install(setup, monkeypatch):
    _, store = setup
    cache = Readers(store)
    original = store.scan

    def scan(db, name, partition=None):
        cache.release(name)
        return original(db, name, partition)

    monkeypatch.setattr(store, "scan", scan)
    assert run(store, cache, "a") == (False, [{"id": 1}])
    assert cache.pools == {}
