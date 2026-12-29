"""Queries call model providers before and after they hold an execution slot and a read snapshot."""

import base64
import json
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest
from conftest import API_KEY
from fastapi.testclient import TestClient

from reef import models, provider
from reef.api import create_app
from reef.store import Store

URL = "/v2/namespaces/docs"
WAIT = 5
SCHEMA = {"v": "[2]f32", "text": {"type": "string", "full_text_search": True}}
ROWS = [{"id": 1, "v": [1, 0], "text": "red coral"}, {"id": 2, "v": [0, 1], "text": "blue reef"}]
DOCUMENTS = {"schema": SCHEMA, "distance_metric": "euclidean_squared", "upsert_rows": ROWS}
BM25 = {"rank_by": ["text", "BM25", "coral"], "limit": 1}
RERANK = {"model": "judge", "query": "reef", "attribute": "text"}
RERANKED = {"rank_by": ["id", "asc"], "limit": 2, "include_attributes": ["text"], "rerank_by": RERANK}


def embedded(text="second", model="remote", **options):
    return {"rank_by": ["v", "ANN", ["Embed", text, {"model": model}]], "limit": 1} | options


class Provider:
    """Stands in for the HTTP client of the providers; `before(task, data)` runs in every call."""

    def __init__(self):
        self.calls = []
        self.before = lambda task, data: None

    def post(self, task, data):
        self.calls.append((task, data))
        self.before(task, data)
        if task == "RERANK":
            scores = [{"index": i, "relevance_score": i} for i in range(len(data["documents"]))]
            return {"results": scores}
        vector = [0.0] * (data["dimensions"] - 1) + [1.0]
        vectors = [{"index": i, "embedding": vector} for i in range(len(data["input"]))]
        return {"data": vectors, "usage": {"prompt_tokens": 3 * len(vectors)}}


@pytest.fixture
def remote(monkeypatch):
    monkeypatch.setenv("REEF_EMBED_URL", "http://127.0.0.1:9/")
    dims = {"remote": {"dims": [2, 3, 4], "dtypes": ["f32"]}, "other": {"dims": [2], "dtypes": ["f32"]}}
    monkeypatch.setenv("REEF_EMBED_MODELS", json.dumps(dims))
    monkeypatch.setenv("REEF_RERANK_URL", "http://127.0.0.1:9/")
    monkeypatch.setenv("REEF_RERANK_MODEL", "judge")
    monkeypatch.setattr(models, "MEMORY", provider.VectorMemory())
    stand_in = Provider()
    monkeypatch.setattr(models, "_post", stand_in.post)
    return stand_in


@pytest.fixture
def docs(client, remote):
    assert client.post(URL, json=DOCUMENTS).is_success
    return client


@pytest.fixture
def snapshots(monkeypatch):
    """Return the read transactions open now, as a list with one entry each."""
    open_now = []
    transaction = Store.transaction

    @contextmanager
    def counted(self, write=False, **options):
        with transaction(self, write, **options) as db:
            open_now.append(db)
            try:
                yield db
            finally:
                open_now.remove(db)

    monkeypatch.setattr(Store, "transaction", counted)
    return open_now


def ask(client, body):
    return client.post(URL + "/query", json=body)


def ids(response):
    assert response.is_success, response.text
    return [row["id"] for row in response.json()["rows"]]


def eventually(predicate):
    started = time.monotonic()
    while not predicate():
        assert time.monotonic() - started < WAIT, "condition was not reached"
        time.sleep(0.002)


@pytest.mark.parametrize("task", ["EMBED", "RERANK"])
@pytest.mark.parametrize("pinned", [False, True])
def test_waiting_for_a_provider_occupies_no_slot_and_no_snapshot(docs, remote, snapshots, task, pinned):
    if pinned:
        change = {"pinning": {"replicas": 1}}
        assert docs.patch("/v1/namespaces/docs/metadata", json=change).is_success
        assert docs.app.state.warmer.wait_idle(WAIT)
    release = threading.Event()
    remote.before = lambda *call: release.wait(WAIT)
    bodies = [embedded(f"text {i}") if task == "EMBED" else RERANKED for i in range(8)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        waiting = [pool.submit(ask, docs, body) for body in bodies]
        try:
            eventually(lambda: len(remote.calls) == 8)
            assert docs.app.state.query_limit.stats() == {"tickets": 0, "executing": 0}
            assert snapshots == []
            started = time.monotonic()
            assert ids(ask(docs, BM25)) == [1]
            assert time.monotonic() - started < 0.5
        finally:
            release.set()
        assert {tuple(ids(request.result(WAIT))) for request in waiting} == {
            (2,) if task == "EMBED" else (2, 1)
        }


def test_queries_that_use_a_provider_are_bounded_too(tmp_path, monkeypatch, remote):
    monkeypatch.setenv("REEF_MAX_CONCURRENT_QUERIES", "1")
    monkeypatch.setenv("REEF_MAX_QUEUED_QUERIES", "1")
    headers = {"Authorization": f"Bearer {API_KEY}"}
    release = threading.Event()
    with TestClient(create_app(tmp_path / "x.db", API_KEY), headers=headers) as client:
        assert client.post(URL, json=DOCUMENTS).is_success
        remote.before = lambda *call: release.wait(WAIT)
        with ThreadPoolExecutor(max_workers=2) as pool:
            waiting = [pool.submit(ask, client, embedded(f"text {i}")) for i in range(2)]
            try:
                eventually(lambda: len(remote.calls) == 2)
                refused = ask(client, embedded("text 3"))
                assert refused.status_code == 429 and refused.headers["x-should-retry"] == "true"
                assert ids(ask(client, BM25)) == [1]
            finally:
                release.set()
            assert [ids(request.result(WAIT)) for request in waiting] == [[2], [2]]
        assert ids(ask(client, embedded("text 3"))) == [2]


@pytest.mark.parametrize("task", ["EMBED", "RERANK"])
def test_the_deadline_runs_from_the_arrival_of_the_query(client, monkeypatch, task):
    assert client.post(URL, json=DOCUMENTS).is_success
    with socket.create_server(("127.0.0.1", 0)) as silent:
        monkeypatch.setenv(f"REEF_{task}_URL", f"http://127.0.0.1:{silent.getsockname()[1]}/")
        monkeypatch.setenv("REEF_EMBED_MODELS", json.dumps({"remote": {"dims": [2], "dtypes": ["f32"]}}))
        monkeypatch.setenv("REEF_RERANK_MODEL", "judge")
        monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "0.3")
        started = time.monotonic()
        late = ask(client, embedded("nobody answers") if task == "EMBED" else RERANKED)
        assert 0.3 <= time.monotonic() - started < 2
    assert late.status_code == 504 and "provider did not answer in time" in late.json()["error"]
    assert late.headers["retry-after"] == "1"


def test_the_time_at_the_provider_counts_for_the_search(docs, remote, monkeypatch):
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "0.3")
    remote.before = lambda *call: time.sleep(0.4)
    started = time.monotonic()
    assert ask(docs, embedded()).status_code == 503
    assert time.monotonic() - started < 2


def replace(client, dims=2):
    """Delete the namespace and create it again with vectors of another size, in another order."""
    assert client.delete(URL).is_success
    vectors = [[0.0] * (dims - 1) + [1.0], [1.0] + [0.0] * (dims - 1)]
    rows = [row | {"v": vector} for row, vector in zip(ROWS, vectors, strict=True)]
    schema = SCHEMA | {"v": f"[{dims}]f32"}
    assert client.post(URL, json=DOCUMENTS | {"schema": schema, "upsert_rows": rows}).is_success


def test_a_namespace_replaced_while_the_provider_answers(docs, remote):
    """Check that a vector of the same shape is used as it is, and another is asked for again."""
    remote.before = lambda *call: len(remote.calls) == 1 and replace(docs)
    assert ids(ask(docs, embedded("one"))) == [1] and len(remote.calls) == 1
    remote.calls.clear()
    remote.before = lambda *call: len(remote.calls) == 1 and replace(docs, 3)
    answer = ask(docs, embedded("two"))
    assert ids(answer) == [1]
    assert [data["dimensions"] for _, data in remote.calls] == [2, 3]
    assert answer.json()["performance"]["embedding_tokens"] == 6
    remote.calls.clear()
    remote.before = lambda *call: docs.delete(URL)
    assert ask(docs, embedded("three")).status_code == 404


def test_a_namespace_replaced_again_and_again_is_still_answered(docs, remote):
    """Check that writes cannot stop a query, which keeps its snapshot after one repeat."""
    remote.before = lambda *call: len(remote.calls) < 3 and replace(docs, 2 + len(remote.calls))
    assert ids(ask(docs, embedded("moving"))) == [1]
    assert [data["dimensions"] for _, data in remote.calls] == [2, 3, 4]


def test_a_query_that_fails_anyway_calls_no_provider(docs, remote):
    many = {f"d{i}": ["v", "VectorDist", ["Embed", f"{i}", {"model": "remote"}]] for i in range(17)}
    exact = {"rank_by": ["v", "kNN", ["Embed", "second", {"model": "remote"}]], "limit": 1}
    for body, status, message in (
        (embedded(limit=-1), 400, "limit must be"),
        (embedded(filters=["id", "Bogus", 1]), 422, "Unknown operator"),
        (embedded(model="nobody"), 400, "Unknown embedding model"),
        (embedded(" "), 400, "nonempty text"),
        (embedded(compute_attributes=many), 400, "at most 16 distinct texts"),
        ({"queries": [embedded()] * 17}, 400, "more than 16 slots"),
        ({"queries": [exact] * 9}, 400, "more than 16 slots"),
        (RERANKED | {"rerank_by": RERANK | {"model": "nobody"}}, 400, "Unknown reranking model"),
        (RERANKED | {"limit": -1}, 400, "limit must be"),
    ):
        response = ask(docs, body)
        assert response.status_code == status and message in response.json()["error"], response.text
    missing = docs.post("/v2/namespaces/nowhere/query", json=embedded())
    assert missing.status_code == 404
    assert remote.calls == []


@pytest.mark.parametrize("enabled", ["0", "1"])
def test_parts_that_are_no_list_are_refused(docs, remote, monkeypatch, enabled):
    monkeypatch.setenv("REEF_INDEX", enabled)
    for model in ("remote", models.HASH):
        response = ask(docs, embedded(model=model, queries=5))
        assert response.status_code == 400 and "one to sixteen queries" in response.json()["error"]
    assert remote.calls == []


def test_a_missing_key_is_reported_before_the_provider_is_called(tmp_path, monkeypatch, remote):
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"local": base64.b64encode(bytes(32)).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    headers = {"Authorization": f"Bearer {API_KEY}"}
    sealed = {"encryption": {"mode": "customer-managed", "key_name": "local"}}
    with TestClient(create_app(tmp_path / "x.db", API_KEY), headers=headers) as client:
        assert client.post(URL, json=DOCUMENTS | sealed).is_success
        assert ids(ask(client, embedded())) == [2]
        remote.calls.clear()
        monkeypatch.setattr(client.app.state.startup.store, "keys", {})
        assert ask(client, embedded("again")).status_code == 503
        assert remote.calls == []


def test_the_models_of_one_query_are_called_side_by_side(docs, remote):
    together = threading.Barrier(2, timeout=WAIT)
    remote.before = lambda *call: together.wait()
    answer = ask(docs, {"queries": [embedded("a"), embedded("b", "other"), embedded("c")]})
    assert answer.is_success, answer.text
    assert [page["rows"][0]["id"] for page in answer.json()["results"]] == [2, 2, 2]
    assert sorted(len(data["input"]) for _, data in remote.calls) == [1, 2]
    assert answer.json()["performance"]["embedding_tokens"] == 9


def test_a_reranked_answer_is_the_same_in_stages(docs, monkeypatch):
    """Check that the stages of the server give what one library call gives, accounts included."""
    limit = {"total": 2, "per": {"attributes": ["text"], "limit": 1}}
    parts = [embedded(include_attributes=["text"], limit=2), BM25 | {"include_attributes": ["text"]}]
    body = {"queries": parts, "rerank_by": RERANK, "limit": limit}
    answer = ask(docs, body).json()
    schema = docs.get("/v1/namespaces/docs/schema").json()
    monkeypatch.setattr(models, "MEMORY", provider.VectorMemory())
    result, stats = models.search(ROWS, body, schema, "euclidean_squared")
    assert answer["results"] == result["results"]
    assert result["results"][0]["rows"][0]["$dist"] == 1
    assert {name: answer["performance"][name] for name in stats if name.endswith("tokens")} == {
        name: count for name, count in stats.items() if name.endswith("tokens")
    }
    assert answer["performance"].keys() >= stats.keys()
    assert answer["performance"]["exhaustive_search_count"] == 2
