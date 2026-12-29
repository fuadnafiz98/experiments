"""The provider client and the vector memory, against providers and proxies inside the test process."""

import json
import logging
import math
import socket
import subprocess
import sys
import threading
import time
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from reef import deadline, metrics, models, provider
from reef.api import create_app

DIMS = 4


def vector(text):
    """Return the stand-in's vector for a text; different texts get different vectors."""
    return [float(len(text)), float(sum(text.encode())), 0.1, float(ord(text[-1]))]


class StandIn:
    """An embedding and reranking provider that answers as `script` says, then normally.

    An entry of `script` is a status, (status, headers, body), or a function of the request handler.
    """

    def __init__(self, kept=True):
        self.script = []
        self.requests = []
        self.lines = []
        self.clients = []
        self.lock = threading.Lock()
        self.before = lambda data: None
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1" if kept else "HTTP/1.0"
            disable_nagle_algorithm = True

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with stand_in.lock:
                    stand_in.requests.append(data)
                    stand_in.lines.append((self.path, dict(self.headers)))
                    stand_in.clients.append(self.client_address)
                    step = stand_in.script.pop(0) if stand_in.script else None
                stand_in.before(data)
                if callable(step):
                    step(self)
                elif step is not None:
                    self.answer(*(step if isinstance(step, tuple) else (step, {}, b"")))
                else:
                    self.answer(200, {}, json.dumps(stand_in.result(data)).encode())

            def answer(self, status, headers, body):
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, *args):
                """Ignore a client that gave up, which is part of these tests."""

        self.server = Server(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1/embeddings"

    @staticmethod
    def result(data):
        if "documents" in data:
            scores = [{"index": i, "relevance_score": len(t)} for i, t in enumerate(data["documents"])]
            return {"results": scores}
        vectors = [{"index": i, "embedding": vector(text)} for i, text in enumerate(data["input"])]
        return {"data": vectors, "usage": {"prompt_tokens": 10 * len(data["input"])}}

    def texts(self):
        """Return the texts of every request, in the order of arrival."""
        return [data["input"] for data in self.requests]


@contextmanager
def running(stand_in):
    thread = threading.Thread(target=stand_in.server.serve_forever, args=(0.01,), daemon=True)
    thread.start()
    try:
        yield stand_in
    finally:
        stand_in.server.shutdown()
        stand_in.server.server_close()


@pytest.fixture
def stand_in(monkeypatch):
    with running(StandIn()) as server:
        monkeypatch.setenv("REEF_EMBED_URL", server.url)
        monkeypatch.setenv("REEF_EMBED_MODEL", "m")
        monkeypatch.setenv("REEF_EMBED_DIMS", str(DIMS))
        monkeypatch.setenv("REEF_RERANK_URL", server.url.replace("embeddings", "rerank"))
        monkeypatch.setenv("REEF_RERANK_MODEL", "r")
        monkeypatch.setattr(models, "MEMORY", provider.VectorMemory())
        monkeypatch.setitem(models.CLIENTS, "EMBED", provider.Client("EMBED", "embedding"))
        monkeypatch.setattr(provider, "FIRST_PAUSE", 0.01)
        yield server


@pytest.fixture
def api(tmp_path, stand_in):
    app = create_app(tmp_path / "provider.db", "k")
    with TestClient(app, headers={"Authorization": "Bearer k"}) as client:
        yield client


def embed(*texts, model="m", document=False):
    stats = {}
    vectors = models.embed(list(texts), model, DIMS, stats, document=document)
    return vectors, stats["embedding_tokens"]


EMBEDDED = {"schema": {"text": {"embed": "m"}}}


def upsert(api, name, *texts):
    rows = [{"id": i, "text": text} for i, text in enumerate(texts)]
    return api.post(f"/v2/namespaces/{name}", json={**EMBEDDED, "upsert_rows": rows})


def ask(api, name, text):
    body = {"rank_by": ["text", "ANN", ["Embed", text]], "top_k": 1}
    return api.post(f"/v2/namespaces/{name}/query", json=body)


def cut_off(handler):
    """Close the connection without an answer."""
    handler.close_connection = True
    handler.connection.shutdown(socket.SHUT_RDWR)


def half_an_answer(handler):
    handler.close_connection = True
    handler.send_response(200)
    handler.send_header("Content-Length", "1000")
    handler.end_headers()
    handler.wfile.write(b'{"data": [')


def broken_chunk(handler):
    handler.close_connection = True
    handler.send_response(200)
    handler.send_header("Transfer-Encoding", "chunked")
    handler.end_headers()
    handler.wfile.write(b"zz\r\n")


@contextmanager
def client_present():
    """Mark a query as one of the server, even when it has no time limit."""
    token = deadline.client_event.set(threading.Event())
    try:
        with deadline.until_client_leaves():
            yield
    finally:
        deadline.client_event.reset(token)


@pytest.mark.parametrize(
    "failure", [500, 503, 429, (503, {"Retry-After": "0"}, b"x"), cut_off, half_an_answer, broken_chunk]
)
def test_a_passing_failure_is_repeated(stand_in, failure):
    stand_in.script = [failure, failure]
    assert embed("one", "two") == ([vector("one"), vector("two")], 20)
    assert stand_in.texts() == [["one", "two"]] * 3


def test_only_the_failed_part_of_a_write_is_repeated(api, stand_in, monkeypatch):
    monkeypatch.setenv("REEF_EMBED_MAX_INPUTS", "2")
    monkeypatch.setenv("REEF_EMBED_CONCURRENCY", "2")
    stand_in.script = [500]
    texts = [f"text {i}" for i in range(6)]
    assert upsert(api, "a", *texts).status_code == 200
    sent = sorted(stand_in.texts())
    assert len(sent) == 4 and [text for part in sorted(set(map(tuple, sent))) for text in part] == texts


def test_a_lasting_failure_stores_nothing_and_finished_parts_are_not_sent_again(
    api, stand_in, monkeypatch
):
    monkeypatch.setenv("REEF_EMBED_MAX_INPUTS", "1")
    monkeypatch.setenv("REEF_EMBED_CONCURRENCY", "1")
    stand_in.script = [None, None, 500, 500, 500]
    failed = upsert(api, "a", "one", "two", "three", "four")
    assert failed.status_code == 502
    assert api.get("/v1/namespaces/a/schema").status_code == 404
    assert stand_in.texts() == [["one"], ["two"], ["three"], ["three"], ["three"]]
    stand_in.requests.clear()
    assert upsert(api, "a", "one", "two", "three", "four").status_code == 200
    assert stand_in.texts() == [["three"], ["four"]]


def test_the_number_of_repeats_is_a_setting(stand_in, monkeypatch):
    monkeypatch.setenv("REEF_MODEL_RETRIES", "0")
    stand_in.script = [500]
    with pytest.raises(provider.ModelUnavailable, match="answered 500"):
        embed("one")
    assert len(stand_in.requests) == 1


def test_retry_after_is_honoured_within_the_time_limit(stand_in, monkeypatch):
    stand_in.script = [(429, {"Retry-After": "1"}, b"")]
    started = time.monotonic()
    embed("one")
    assert 1 <= time.monotonic() - started < 5
    monkeypatch.setenv("REEF_EMBED_TIMEOUT_SECONDS", "2")
    stand_in.script = [(429, {"Retry-After": "3"}, b"")]
    started = time.monotonic()
    with pytest.raises(provider.ModelRateLimited) as failure:
        embed("two")
    assert time.monotonic() - started < 1 and failure.value.retry_after == "3"
    assert stand_in.texts() == [["one"], ["one"], ["two"]]


def test_a_query_pauses_only_briefly(stand_in, monkeypatch):
    """Check the pause of a query, which holds a slot that others wait for less than a second."""
    pauses = []
    monkeypatch.setattr(provider, "FIRST_PAUSE", 0.2)
    monkeypatch.setattr(provider.time, "sleep", pauses.append)
    monkeypatch.setenv("REEF_MODEL_RETRIES", "9")
    for seconds in (30, 0):
        stand_in.script = [(429, {"Retry-After": "1"}, b"")]
        with pytest.raises(provider.ModelRateLimited) as failure:
            with client_present(), deadline.query_deadline(seconds):
                embed("one")
        assert failure.value.retry_after == "1" and pauses == []
    stand_in.script = [500] * 9
    with pytest.raises(provider.ModelUnavailable), deadline.query_deadline(30):
        embed("one")
    assert pauses == [0.2, 0.4]


def test_a_rate_limited_provider_does_not_block_other_queries(api, stand_in):
    assert upsert(api, "a", "one").status_code == 200
    assert api.post("/v2/namespaces/plain", json={"upsert_rows": [{"id": 1}]}).status_code == 200
    stand_in.script = [(429, {"Retry-After": "7"}, b"")] * 100
    with ThreadPoolExecutor(8) as pool:
        started = time.monotonic()
        limited = [pool.submit(ask, api, "a", f"text {i}") for i in range(8)]
        while len(stand_in.requests) < 9:
            time.sleep(0.01)
        plain = api.post("/v2/namespaces/plain/query", json={"rank_by": ["id", "asc"], "top_k": 1})
        assert plain.status_code == 200
        for answer in [future.result(30) for future in limited]:
            assert answer.status_code == 429 and answer.headers["Retry-After"] == "7"
        assert time.monotonic() - started < 5


def test_a_refusal_names_the_status_and_shows_its_text_only_when_asked(
    api, stand_in, monkeypatch, caplog
):
    monkeypatch.setenv("REEF_EMBED_TOKEN", "secret-token")
    refusal = 401, {}, b"no account\n for secret-token \x1b[31m" + b"x" * 5000
    shown = ("no account for [token] [31m" + "x" * 300)[:300]
    stand_in.script = [refusal]
    with caplog.at_level(logging.WARNING, "reef.provider"):
        response = upsert(api, "a", "one")
    message = "Model request failed: the embedding provider answered 401"
    assert response.status_code == 502 and response.json()["error"] == message
    assert response.headers["x-should-retry"] == "false"
    assert len(stand_in.requests) == 1
    assert f"embedding provider answered 401: {shown}" in caplog.messages
    assert "secret-token" not in caplog.text
    monkeypatch.setenv("REEF_MODEL_ERROR_DETAIL", "1")
    stand_in.script = [refusal]
    assert upsert(api, "a", "one").json()["error"] == f"{message}: {shown}"


def test_a_passing_failure_may_be_retried_by_the_client(api, stand_in):
    stand_in.script = [500] * 3
    response = upsert(api, "a", "one")
    assert response.status_code == 502 and "x-should-retry" not in response.headers
    assert "Model request failed" in response.json()["error"]


def test_a_body_that_never_comes_does_not_delay_the_refusal(stand_in, monkeypatch):
    def refuse_without_body(handler):
        handler.send_response(403)
        handler.send_header("Content-Length", "10")
        handler.end_headers()
        time.sleep(2)

    monkeypatch.setattr(provider, "ERROR_SECONDS", 0.1)
    stand_in.script = [refuse_without_body]
    started = time.monotonic()
    with pytest.raises(provider.ModelUnavailable, match="answered 403"):
        embed("one")
    assert time.monotonic() - started < 1


@pytest.mark.parametrize("body", [b"not json", b"[" * 100_000 + b"]" * 100_000])
def test_an_answer_that_is_not_json_is_a_provider_failure(api, stand_in, body):
    stand_in.script = [(200, {}, body)]
    assert upsert(api, "a", "one").status_code == 502
    assert len(stand_in.requests) == 1


def test_a_redirect_is_refused(stand_in):
    stand_in.script = [(307, {"Location": "/elsewhere"}, b"")]
    with pytest.raises(provider.ModelUnavailable, match="answered 307"):
        embed("one")
    assert len(stand_in.requests) == 1


def test_a_token_that_cannot_be_sent_is_not_logged(stand_in, monkeypatch, caplog):
    monkeypatch.setenv("REEF_EMBED_TOKEN", "secret\ntoken")
    with pytest.raises(provider.ModelUnavailable, match="^Model request failed$"):
        embed("one")
    assert "request not sent" in caplog.text and "secret" not in caplog.text


@pytest.fixture
def silent(stand_in):
    """Start a provider that does not answer until the test ends."""
    release = threading.Event()
    stand_in.before = lambda data: release.wait(20)
    yield stand_in
    release.set()


def test_the_time_limit_is_a_setting(silent, monkeypatch):
    monkeypatch.setenv("REEF_EMBED_TIMEOUT_SECONDS", "1")
    started = time.monotonic()
    with pytest.raises(provider.ModelTimeout, match="^Model request failed.*in time") as failure:
        embed("one")
    assert 0.9 < time.monotonic() - started < 3
    assert failure.value.status == 504 and failure.value.headers == {"Retry-After": "1"}


def test_a_slow_body_counts_against_the_same_limit(stand_in, monkeypatch):
    def drip(handler):
        handler.close_connection = True
        handler.send_response(200)
        handler.send_header("Content-Length", "1000")
        handler.end_headers()
        for _ in range(50):
            handler.wfile.write(b" ")
            time.sleep(0.1)

    monkeypatch.setenv("REEF_EMBED_TIMEOUT_SECONDS", "1")
    stand_in.script = [drip]
    started = time.monotonic()
    with pytest.raises(provider.ModelTimeout):
        embed("one")
    assert time.monotonic() - started < 3


@pytest.mark.parametrize("parts", [1, 2])
def test_a_query_waits_no_longer_than_its_deadline(silent, monkeypatch, parts):
    monkeypatch.setenv("REEF_EMBED_MAX_INPUTS", "1")
    started = time.monotonic()
    with pytest.raises(provider.ModelTimeout), deadline.query_deadline(0.3):
        embed(*["one", "two"][:parts])
    assert time.monotonic() - started < 3


@pytest.mark.parametrize("task", ["EMBED", "RERANK"])
@pytest.mark.parametrize("sooner", ["query", "provider"])
def test_a_slow_provider_is_a_504_whichever_limit_ends_first(api, silent, monkeypatch, task, sooner):
    """See https://turbopuffer.com/docs/errors: such a timeout has a Retry-After header."""
    silent.before = lambda data: None
    assert upsert(api, "a", "one").is_success
    release = threading.Event()
    silent.before = lambda data: release.wait(10)
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "1" if sooner == "query" else "9")
    monkeypatch.setenv(f"REEF_{task}_TIMEOUT_SECONDS", "9" if sooner == "query" else "1")
    if task == "EMBED":
        late = ask(api, "a", "two")
    else:
        rerank = {"model": "r", "query": "q", "attribute": "text"}
        body = {"rank_by": ["id", "asc"], "top_k": 1, "rerank_by": rerank}
        late = api.post("/v2/namespaces/a/query", json=body)
    release.set()
    assert late.status_code == 504 and late.headers["Retry-After"] == "1"
    assert "x-should-retry" not in late.headers
    assert "provider did not answer in time" in late.json()["error"]


def test_a_query_without_time_left_does_not_blame_the_provider(stand_in):
    with pytest.raises(deadline.QueryTimeout), deadline.query_deadline(1e-9):
        embed("one")
    assert stand_in.requests == []


def test_a_cancelled_query_is_not_repeated(stand_in):
    left = threading.Event()
    stand_in.script = [500]
    stand_in.before = lambda data: left.set()
    token = deadline.client_event.set(left)
    try:
        with pytest.raises(deadline.QueryCancelled), deadline.until_client_leaves():
            embed("one")
    finally:
        deadline.client_event.reset(token)
    assert len(stand_in.requests) == 1


def test_connections_are_kept_and_one_thread_uses_each(stand_in, monkeypatch):
    monkeypatch.setenv("REEF_EMBED_CONCURRENCY", "4")
    monkeypatch.setenv("REEF_EMBED_CACHE_BYTES", "0")
    client = models.CLIENTS["EMBED"]
    busy, clashes = set(), []
    take, keep = client._take, client._keep

    def watched_take(target):
        connection, kept = take(target)
        if connection in busy:
            clashes.append(connection)
        busy.add(connection)
        return connection, kept

    def watched_keep(target, connection):
        busy.discard(connection)
        keep(target, connection)

    monkeypatch.setattr(client, "_take", watched_take)
    monkeypatch.setattr(client, "_keep", watched_keep)
    texts = [f"text {i}" for i in range(200)]
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda text: embed(text)[0], texts))
    assert answers == [[vector(text)] for text in texts]
    assert not clashes and len(set(stand_in.clients)) <= 4
    assert len(client._idle) <= 4


def test_no_more_connections_are_kept_than_the_concurrency(stand_in, monkeypatch):
    monkeypatch.setenv("REEF_EMBED_CONCURRENCY", "2")
    client = models.CLIENTS["EMBED"]
    together = threading.Barrier(5)
    stand_in.before = lambda data: together.wait(10)
    with ThreadPoolExecutor(5) as pool:
        list(pool.map(embed, "abcde"))
    assert len(set(stand_in.clients)) == 5 and len(client._idle) == 2


def test_a_connection_closed_while_idle_costs_no_repeat(stand_in, monkeypatch):
    monkeypatch.setenv("REEF_MODEL_RETRIES", "0")
    client = models.CLIENTS["EMBED"]
    embed("one")
    assert len(client._idle) == 1
    client._idle[0][1].sock.shutdown(socket.SHUT_RDWR)
    assert embed("two")[0] == [vector("two")]
    client._idle.clear()
    stand_in.script = [cut_off]
    with pytest.raises(provider.ModelUnavailable, match="connection to the embedding provider failed"):
        embed("three")


def test_a_connection_is_not_used_after_a_long_pause_or_a_refusal(stand_in, monkeypatch):
    client = models.CLIENTS["EMBED"]
    embed("one")
    embed("two")
    assert len(set(stand_in.clients)) == 1
    monkeypatch.setattr(provider, "IDLE_SECONDS", -1)
    embed("three")
    assert len(set(stand_in.clients)) == 2 and len(client._idle) == 1
    monkeypatch.setattr(provider, "IDLE_SECONDS", 30)
    stand_in.script = [400]
    with pytest.raises(provider.ModelUnavailable):
        embed("four")
    assert client._idle == []


def test_a_provider_that_closes_every_connection_still_works(stand_in, monkeypatch):
    with running(StandIn(kept=False)) as other:
        monkeypatch.setenv("REEF_EMBED_URL", other.url)
        assert embed("one")[0] == [vector("one")]
        assert embed("two")[0] == [vector("two")]


class Proxy:
    """An HTTP proxy that answers requests itself and records tunnels without opening them."""

    def __init__(self):
        self.seen = []
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                proxy.seen.append((self.path, self.headers["Host"], self.headers["Proxy-Authorization"]))
                body = json.dumps(StandIn.result(data)).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_CONNECT(self):
                proxy.seen.append((self.path, None, self.headers["Proxy-Authorization"]))
                self.send_error(403)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"127.0.0.1:{self.server.server_port}"


@pytest.fixture
def proxy(monkeypatch):
    for name in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)
    with running(Proxy()) as server:
        yield server


def test_the_environment_proxy_is_used_only_when_asked(stand_in, proxy, monkeypatch):
    monkeypatch.setenv("http_proxy", f"http://user:p%40ss@{proxy.address}")
    embed("direct")
    assert proxy.seen == [] and len(stand_in.requests) == 1
    monkeypatch.setenv("REEF_MODEL_PROXY", "env")
    embed("through the proxy")
    login = "Basic " + b64encode(b"user:p@ss").decode()
    assert proxy.seen == [(stand_in.url, stand_in.url.split("/")[2], login)]
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    embed("excepted host")
    assert len(proxy.seen) == 1 and stand_in.texts() == [["direct"], ["excepted host"]]


def test_an_https_provider_is_reached_through_a_tunnel(stand_in, proxy, monkeypatch):
    monkeypatch.setenv("REEF_EMBED_URL", "https://provider.invalid/v1/embeddings")
    monkeypatch.setenv("REEF_MODEL_PROXY", f"http://user:pass@{proxy.address}")
    monkeypatch.setenv("REEF_MODEL_RETRIES", "0")
    with pytest.raises(provider.ModelUnavailable, match="connection to the embedding provider"):
        embed("one")
    login = "Basic " + b64encode(b"user:pass").decode()
    assert proxy.seen == [("provider.invalid:443", None, login)]


@pytest.mark.parametrize(
    "name, value",
    [
        ("REEF_MODEL_PROXY", "socks5://user:hidden@localhost:1"),
        ("REEF_MODEL_PROXY", "http://localhost:port"),
        ("REEF_MODEL_RETRIES", "-1"),
        ("REEF_MODEL_ERROR_DETAIL", "yes"),
        ("REEF_EMBED_TIMEOUT_SECONDS", "0"),
        ("REEF_RERANK_TIMEOUT_SECONDS", "soon"),
        ("REEF_EMBED_CACHE_BYTES", "64MB"),
    ],
)
def test_a_malformed_setting_stops_the_start(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    started = subprocess.run([sys.executable, "-c", "import reef.api"], capture_output=True, text=True)
    assert started.returncode != 0 and name in started.stderr and "hidden" not in started.stderr


def test_equal_texts_are_sent_once_and_placed_at_every_position(api, stand_in):
    response = upsert(api, "a", "one", "two", "one", "three", "two")
    assert response.json()["performance"]["embedding_tokens"] == 30
    assert stand_in.texts() == [["one", "two", "three"]]
    rows = api.post(
        "/v2/namespaces/a/query",
        json={"rank_by": ["id", "asc"], "top_k": 9, "include_attributes": ["embed_text"]},
    ).json()["rows"]
    expected = [vector(text) for text in ("one", "two", "one", "three", "two")]
    assert [row["embed_text"] for row in rows] == [pytest.approx(v) for v in expected]


def test_templates_and_shapes_are_part_of_the_key(stand_in, monkeypatch):
    shape = {"dims": [DIMS, DIMS + 1], "default_dims": DIMS, "dtypes": ["f16", "f32"]}
    prefixes = {"query_template": {"prefix": "q: "}, "document_template": {"prefix": "d: "}}
    configs = {"m": shape | prefixes, "n": shape, "same": shape | {"alias": "n"}}
    monkeypatch.setenv("REEF_EMBED_MODELS", json.dumps(configs))
    for _ in range(2):
        assert embed("x", "y", "x")[0] == [vector("q: x"), vector("q: y"), vector("q: x")]
        assert embed("y", "x", document=True)[0] == [vector("d: y"), vector("d: x")]
        assert embed("x", model="n")[0] == embed("x", model="same")[0] == [vector("x")]
    assert stand_in.texts() == [["q: x", "q: y"], ["d: y", "d: x"], ["x"]]
    models.embed(["x"], "n", DIMS, {}, dtype="f16")
    monkeypatch.setenv("REEF_EMBED_TOKEN", "changed")
    embed("x", model="n")
    assert len(stand_in.requests) == 5
    with pytest.raises(provider.ModelUnavailable, match="Invalid vector"):
        models.embed(["x"], "n", DIMS + 1, {})
    assert stand_in.requests[-1]["dimensions"] == DIMS + 1


def test_a_query_text_is_embedded_once_for_three_namespaces(api, stand_in):
    for name in "abc":
        upsert(api, name, "some text")
    assert len(stand_in.requests) == 1
    before = metrics.REGISTRY.counter("reef_embedding_tokens_sent_total")
    answers = [ask(api, name, "query").json() for name in "abc"]
    assert stand_in.texts() == [["some text"], ["query"]]
    assert answers[0]["rows"] == answers[1]["rows"] == answers[2]["rows"]
    assert [a["performance"]["embedding_tokens"] for a in answers] == [10, 0, 0]
    assert metrics.REGISTRY.counter("reef_embedding_tokens_sent_total") == before + 10


def test_requests_side_by_side_share_one_provider_call(stand_in):
    release = threading.Event()
    arrived = threading.Event()

    def hold(data):
        arrived.set()
        release.wait(10)

    stand_in.before = hold
    with ThreadPoolExecutor(3) as pool:
        first = pool.submit(embed, "shared", "first")
        assert arrived.wait(10)
        others = [pool.submit(embed, "shared", own) for own in ("second", "third")]
        while len(stand_in.requests) < 3:
            time.sleep(0.01)
        release.set()
        assert first.result(10) == ([vector("shared"), vector("first")], 20)
        for future, own in zip(others, ("second", "third"), strict=True):
            assert future.result(10) == ([vector("shared"), vector(own)], 10)
    assert sorted(stand_in.texts()) == [["second"], ["shared", "first"], ["third"]]


def test_a_waiting_request_asks_itself_when_the_other_fails(stand_in):
    release = threading.Event()
    arrived = threading.Event()

    def hold(data):
        arrived.set()
        release.wait(10)

    stand_in.before = hold
    stand_in.script = [400]
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(embed, "shared")
        assert arrived.wait(10)
        second = pool.submit(embed, "shared")
        time.sleep(0.1)
        assert len(stand_in.requests) == 1
        release.set()
        with pytest.raises(provider.ModelUnavailable, match="answered 400"):
            first.result(10)
        assert second.result(10) == ([vector("shared")], 10)
    assert models.MEMORY._claimed == {}


def test_a_waiting_query_keeps_its_own_deadline(stand_in):
    release = threading.Event()
    stand_in.before = lambda data: release.wait(10)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(embed, "shared")
        while not stand_in.requests:
            time.sleep(0.01)
        with pytest.raises(provider.ModelTimeout), deadline.query_deadline(0.2):
            embed("shared")
        assert not first.done()
        release.set()
        assert first.result(10) == ([vector("shared")], 10)
    assert len(stand_in.requests) == 1


def test_the_memory_is_bounded_and_can_be_switched_off(stand_in, monkeypatch):
    entry = 8 * DIMS + provider.ENTRY_BYTES
    monkeypatch.setenv("REEF_EMBED_CACHE_BYTES", str(3 * entry))
    for text in "abcad":
        embed(text)
    memory = models.MEMORY
    assert len(memory._vectors) == 3 and memory._bytes == 3 * entry
    stand_in.requests.clear()
    embed("a", "c", "d")
    assert stand_in.requests == []
    embed("b")
    assert stand_in.texts() == [["b"]]
    monkeypatch.setenv("REEF_EMBED_CACHE_BYTES", "0")
    stand_in.requests.clear()
    assert embed("b", "b") == embed("b", "b") == ([vector("b")] * 2, 10)
    assert stand_in.texts() == [["b"], ["b"]]


def test_a_vector_larger_than_the_memory_still_reaches_its_request(stand_in, monkeypatch):
    monkeypatch.setenv("REEF_EMBED_CACHE_BYTES", "1")
    assert embed("a", "b")[0] == [vector("a"), vector("b")]
    assert models.MEMORY._bytes == 0 and models.MEMORY._claimed == {}


def test_the_caller_owns_the_vectors_it_gets(stand_in):
    first, second = embed("a", "a")[0]
    first[0] = math.nan
    assert second == vector("a") == embed("a")[0][0]


def test_reranking_uses_the_same_client(api, stand_in):
    api.post("/v2/namespaces/a", json={"upsert_rows": [{"id": 1, "t": "ab"}, {"id": 2, "t": "abc"}]})
    body = {
        "rank_by": ["id", "asc"],
        "top_k": 2,
        "rerank_by": {"model": "r", "query": "q", "attribute": "t"},
    }
    stand_in.script = [500]
    ranked = api.post("/v2/namespaces/a/query", json=body)
    assert [row["id"] for row in ranked.json()["rows"]] == [2, 1]
    assert [path for path, _ in stand_in.lines] == ["/v1/rerank"] * 2


def test_a_hosted_name_has_its_documented_shape_once_an_operator_maps_it(stand_in, monkeypatch):
    name = "voyage/voyage-4"
    with pytest.raises(ValueError, match="Unknown embedding model"):
        models.model_dims(name)
    monkeypatch.setenv("REEF_EMBED_MODELS", json.dumps({name: {"alias": "upstream"}}))
    assert (models.model_dims(name), models.model_dtype(name)) == (1024, "f16")
    models.validate_model_shape(name, 2048, "f32")
    with pytest.raises(ValueError, match="does not support 300 dimensions"):
        models.validate_model_shape(name, 300, "f16")
    monkeypatch.setenv("REEF_EMBED_MODELS", json.dumps({name: {"default_dims": 300}}))
    models.validate_model_shape(name, 300, "f16")
    with pytest.raises(ValueError, match="does not support 1024 dimensions"):
        models.validate_model_shape(name, 1024, "f16")
