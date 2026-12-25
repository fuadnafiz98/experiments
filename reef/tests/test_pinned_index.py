"""A pinned namespace is read through its index: the same answers as unpinned, and what pinning promises.

REEF_DIFF_QUERIES and REEF_DIFF_SEED as in test_differential.py.
"""

import base64
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from reef import plan, readers
from reef.config import index_settings
from reef.store import Store
from tests.differential import FAMILIES, PROFILES, Harness, environment

URL = "/v2/namespaces/docs"
PIN_URL = "/v1/namespaces/docs/metadata"
WAIT = 5
SEED = int(os.getenv("REEF_DIFF_SEED", "1"))
# Requests per family and profile; each is sent three times.
QUERIES = int(os.getenv("REEF_DIFF_QUERIES", "300")) // 5
NEWEST = {"rank_by": ["n", "desc"], "limit": 2}
# No index can answer it, so it reads every document.
SCAN = {"aggregate_by": {"n": ["Count"]}, "filters": ["text", "Glob", "*m*"]}
CACHE = re.compile(rb'"cache_hit_ratio":([0-9.]+),"cache_temperature":"([a-z]+)"')
COLD, HOT = [(b"0.0", b"cold")], [(b"1.0", b"hot")]


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    path = tmp_path_factory.mktemp("pinned")
    keys = path / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
    with environment(REEF_KEYS_FILE=str(keys)):
        shared = Harness(path, SEED)
        yield shared
        shared.close()


async def compare(harness, profile, family, count):
    """Each generated request, unpinned, then on a new pin, then again; and how many had answers."""
    answered = 0
    async for number, _, namespace, body in harness.cases(profile, family, 0, count):
        usual = await harness.ask(namespace, body)
        url = f"/v1/namespaces/{namespace}/metadata"
        assert (await harness.send("PATCH", url, {"pinning": {"replicas": 1}})).status == 200
        first, second = await harness.ask(namespace, body), await harness.ask(namespace, body)
        assert (await harness.send("PATCH", url, {"pinning": None})).status == 200
        for pinned in (first, second):
            found = (
                pinned.status,
                pinned.result,
                CACHE.sub(b"", pinned.unread),
                pinned.read,
                pinned.plan,
            )
            assert found == (
                usual.status,
                usual.result,
                CACHE.sub(b"", usual.unread),
                usual.read,
                usual.plan,
            ), (profile, family, number, namespace, json.dumps(body))
        if usual.status == 200:
            answered += 1
            assert [CACHE.findall(answer.unread) for answer in (first, second)] == [COLD, HOT]
    return answered


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("profile", PROFILES)
def test_a_pinned_namespace_answers_like_an_unpinned_one(harness, profile, family):
    assert harness.run(compare(harness, profile, family, QUERIES)) >= QUERIES / 2


@pytest.fixture
def pinned(client, monkeypatch):
    """(client, the namespaces decoded whole) with one pinned namespace of 40 documents."""
    decoded = []
    scan = Store.scan

    def counted(self, db, name, partition=None):
        decoded.append(name)
        return scan(self, db, name, partition)

    monkeypatch.setattr(Store, "scan", counted)
    rows = [{"id": i, "n": i % 7, "text": f"message {i}", "vector": [i, 1]} for i in range(40)]
    body = {"upsert_rows": rows, "distance_metric": "euclidean_squared"}
    body["schema"] = {"text": {"type": "string", "glob": True, "filterable": True}}
    assert client.post(URL, json=body).is_success
    pin(client, 1)
    return client, decoded


def pin(client, workers):
    response = client.patch(PIN_URL, json={"pinning": workers and {"replicas": workers}})
    assert response.is_success, response.text


def ask(client, body=NEWEST):
    response = client.post(URL + "/query", json=body)
    assert response.is_success, response.text
    return response


def temperature(response):
    performance = response.json()["performance"]
    assert performance["cache_hit_ratio"] == (performance["cache_temperature"] == "hot")
    return performance["cache_temperature"]


def status(client):
    return client.get(URL + "/metadata").json()["pinning"]["status"]


def test_the_index_answers_and_nothing_is_kept_decoded(pinned):
    client, decoded = pinned
    first = ask(client)
    assert first.headers["x-reef-plan"] == "ordered-walk"
    assert [row["id"] for row in first.json()["rows"]] == [6, 13]
    explained = client.post(URL + "/explain_query", json=NEWEST).json()["plan_text"]
    assert explained.startswith("ordered-walk") and plan.PINNED not in explained
    ask(client, SCAN)
    assert decoded == [], "the whole namespace was loaded"


def test_each_version_is_cold_once(pinned):
    client, _ = pinned
    assert status(client)["ready_replicas"] == 0
    assert [temperature(ask(client)) for _ in range(3)] == ["cold", "hot", "hot"]
    assert status(client) == {"ready_replicas": 1, "replicas": 1, "utilization": 0.0}
    for change in (
        lambda: client.post(URL, json={"upsert_rows": [{"id": 99, "n": 9, "vector": [1, 1]}]}),
        lambda: client.patch(PIN_URL, json={"pinning": {"replicas": 1}}),
        lambda: client.post(URL, json={"patch_rows": [{"id": 99, "n": 10}]}),
    ):
        response = change()
        assert response.is_success, response.text
        assert status(client)["ready_replicas"] == 0
        refused = client.post(URL + "/query", json=NEWEST | {"limit": -1})
        assert refused.status_code == 400 and status(client)["ready_replicas"] == 0
        assert [temperature(ask(client)) for _ in range(2)] == ["cold", "hot"]
    pin(client, None)
    assert [temperature(ask(client)) for _ in range(2)] == ["cold", "cold"]


def hold_searches(monkeypatch):
    """Make searches with `limit` 2 wait; returns (their number so far, the event that ends the wait)."""
    entered, release = threading.Semaphore(0), threading.Event()
    original = readers.search

    def held(source, body, *args):
        if body.get("limit") == 2:
            entered.release()
            assert release.wait(WAIT)
        return original(source, body, *args)

    monkeypatch.setattr(readers, "search", held)
    return entered, release


def test_as_many_requests_read_as_there_are_workers(pinned, monkeypatch):
    client, _ = pinned
    pin(client, 2)
    ask(client, NEWEST | {"limit": 1})
    entered, release = hold_searches(monkeypatch)
    with ThreadPoolExecutor(max_workers=4) as pool:
        requests = [pool.submit(ask, client) for _ in range(4)]
        try:
            assert entered.acquire(timeout=WAIT) and entered.acquire(timeout=WAIT)
            assert not entered.acquire(timeout=0.2), "a third request got a worker"
            assert status(client) == {"ready_replicas": 2, "replicas": 2, "utilization": 1.0}
            # A write starts another version, whose workers are free.
            assert client.post(URL, json={"deletes": [6]}).is_success
            assert status(client)["ready_replicas"] == 0
            assert temperature(ask(client, NEWEST | {"limit": 1})) == "cold"
        finally:
            release.set()
        assert {tuple(row["id"] for row in r.result(WAIT).json()["rows"]) for r in requests} == {(6, 13)}
    # The requests on the old version have not replaced what is known about the new one.
    assert temperature(ask(client)) == "hot"
    assert status(client)["utilization"] == 0


def test_waiting_for_a_worker_counts_towards_the_deadline(pinned, monkeypatch):
    client, _ = pinned
    entered, release = hold_searches(monkeypatch)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(ask, client)
        try:
            assert entered.acquire(timeout=WAIT)
            monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "0.2")
            started = time.monotonic()
            late = client.post(URL + "/query", json=NEWEST | {"limit": 1})
            assert late.status_code == 503 and "REEF_QUERY_TIMEOUT_SECONDS" in late.json()["error"]
            assert time.monotonic() - started < 2
            assert "x-should-retry" not in late.headers and "explain_query" not in late.json()["error"]
        finally:
            release.set()
        assert first.result(WAIT).is_success
    monkeypatch.delenv("REEF_QUERY_TIMEOUT_SECONDS")
    assert ask(client).is_success
    assert client.app.state.query_limit.stats() == {"tickets": 0, "executing": 0}


def test_without_the_path_or_an_index_the_snapshot_answers(pinned, monkeypatch):
    client, decoded = pinned
    monkeypatch.setattr(index_settings, "disabled", {"pinned-index"})
    old = [ask(client) for _ in range(2)]
    assert decoded == ["docs"] and [temperature(answer) for answer in old] == ["cold", "hot"]
    assert old[0].headers["x-reef-plan"] == "scan"
    monkeypatch.setattr(index_settings, "disabled", set())
    new = ask(client)
    assert new.headers["x-reef-plan"] == "ordered-walk" and temperature(new) == "hot"
    assert new.json()["rows"] == old[0].json()["rows"]
    # The snapshot was dropped: without an index it has to be loaded again.
    monkeypatch.setenv("REEF_INDEX", "0")
    assert ask(client).json()["rows"] == new.json()["rows"]
    assert decoded == ["docs", "docs"]
