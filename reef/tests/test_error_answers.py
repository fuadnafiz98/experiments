"""Error answers in the form of https://turbopuffer.com/docs/errors: status, body, message and retry headers."""

import json
import sqlite3
import threading

import pytest
from conftest import API_KEY
from fastapi.testclient import TestClient
from starlette.testclient import TestClient as RawClient

from compatibility import model_endpoint
from reef.api import create_app
from reef.store import Store

NS = "/v2/namespaces/docs"
BAD_NAME = "/v2/namespaces/team/docs"


def is_documented(response, status):
    """Check that a response has this status and only the two documented fields; return the message."""
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/json"
    body = response.json()
    assert body.keys() == {"status", "error"} and body["status"] == "error"
    return body["error"]


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [
        ("GET", "/v9/x", 404),
        ("GET", "/v2/namespaces/docs/unknown", 404),
        ("PUT", "/v1/namespaces", 405),
        ("PUT", NS, 405),
        ("GET", BAD_NAME, 404),
        ("DELETE", BAD_NAME, 404),
        ("GET", BAD_NAME + "/metadata", 404),
        ("GET", "/v2/namespaces/team%2Fdocs/metadata", 404),
    ],
)
def test_a21_unknown_routes_and_methods_use_the_documented_body(client, method, path, status):
    response = client.request(method, path)
    assert is_documented(response, status)
    assert ("allow" in response.headers) == (status == 405)


def test_a21_a_name_with_a_slash_is_explained(client):
    assert "namespace name" in is_documented(client.post(BAD_NAME, json={"deletes": [1]}), 404)


@pytest.mark.parametrize("failure", [RuntimeError("private detail"), sqlite3.DatabaseError("damaged")])
def test_a75_an_unexpected_error_uses_the_documented_body(tmp_path, monkeypatch, failure):
    def fail(*args):
        raise failure

    monkeypatch.setattr(Store, "submit", fail)
    app = create_app(tmp_path / "x.db", API_KEY)
    headers = {"Authorization": f"Bearer {API_KEY}"}
    with RawClient(app, headers=headers, raise_server_exceptions=False) as client:
        message = is_documented(client.post(NS, json={"deletes": [1]}), 500)
    assert message == "Internal server error, if this persists, please contact support"


def test_a78_a_write_that_waited_too_long_names_the_queue(tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_WRITE_WAIT_SECONDS", "0")
    app = create_app(tmp_path / "x.db", API_KEY)
    with TestClient(app, headers={"Authorization": f"Bearer {API_KEY}"}) as client:
        assert client.post(NS, json={"upsert_rows": [{"id": 1}]}).is_success
        assert client.app.state.startup.worker.wait_idle(30)
        held, release = threading.Event(), threading.Event()

        def hold():
            with app.state.startup.store.transaction(write=True):
                held.set()
                release.wait(30)

        holder = threading.Thread(target=hold)
        holder.start()
        try:
            assert held.wait(30)
            refused = client.post(NS, json={"upsert_rows": [{"id": 2}]})
        finally:
            release.set()
            holder.join()
        assert "write queue" in is_documented(refused, 503)
        assert int(refused.headers["retry-after"]) * 1000 >= int(refused.headers["retry-after-ms"]) > 0
        assert refused.headers["x-should-retry"] == "true"


def test_a63_a_query_body_over_the_default_limit_is_too_large(client):
    limit = 4 * 1024**2
    body = json.dumps({"rank_by": ["id", "asc"], "limit": 1})
    headers = {"Content-Type": "application/json"}
    assert client.post(NS + "/query", content=body.ljust(limit), headers=headers).status_code == 404
    refused = client.post(NS + "/query", content=body.ljust(limit + 1), headers=headers)
    assert f"{limit} bytes" in is_documented(refused, 413)


@pytest.fixture
def limited(tmp_path, monkeypatch):
    """A client without a key on a server with one key for each of `read` and `write`."""
    grants = [{"key": key, "prefix": "docs", "permissions": [key]} for key in ("read", "write")]
    (tmp_path / "access.json").write_text(json.dumps(grants))
    monkeypatch.setenv("REEF_ACCESS_FILE", str(tmp_path / "access.json"))
    with TestClient(create_app(tmp_path / "x.db", API_KEY)) as client:
        yield client


def test_a51_an_unknown_key(limited):
    refused = limited.get("/v1/namespaces", headers={"Authorization": "Bearer unknown"})
    expected = "You are not authorized to perform this action; is your API key correct and active?"
    assert is_documented(refused, 401) == expected


@pytest.mark.parametrize(
    ("key", "path", "body", "reason"),
    [
        ("read", NS, {"deletes": [1]}, "write permission"),
        ("write", NS + "/query", {}, "read permission"),
        ("write", NS, {"delete_by_filter": ["a", "Eq", 1]}, "read permission"),
        ("write", "/v2/namespaces/other", {"deletes": [1]}, "Namespace"),
    ],
)
def test_a54_a_key_without_the_role(limited, key, path, body, reason):
    refused = limited.post(path, json=body, headers={"Authorization": f"Bearer {key}"})
    message = is_documented(refused, 403)
    assert message.startswith("Your API key does not have permission to perform this action.")
    assert reason in message


def test_a55_a_read_key_that_lists_namespaces(limited):
    refused = limited.get("/v1/namespaces", headers={"Authorization": "Bearer read"})
    expected = "Your API key does not have permission to list namespaces."
    assert is_documented(refused, 403).startswith(expected)


@pytest.mark.parametrize("answer", [500, 401])
def test_a42_a76_a_failing_model_provider(client, monkeypatch, answer):
    monkeypatch.setenv("REEF_MODEL_RETRIES", "0")
    monkeypatch.setenv("REEF_EMBED_MODELS", json.dumps({"voyage/voyage-4": {}}))
    schema = {"text": {"type": "string", "embed": "voyage/voyage-4"}}
    body = {"distance_metric": "cosine_distance", "schema": schema}
    with model_endpoint.running(status=answer) as (address, _):
        monkeypatch.setenv("REEF_EMBED_URL", address)
        failed = client.post(NS, json=body | {"upsert_rows": [{"id": 1, "text": "x"}]})
    message = is_documented(failed, 502)
    assert f"Model request failed: the embedding provider answered {answer}" in message
    sentence = "Internal network error, please retry. If this keeps happening, please contact support."
    assert message.startswith(sentence) == (answer == 500)
    assert int(failed.headers["retry-after"]) >= 1


def test_a42_a_storage_failure_that_may_pass(client, monkeypatch):
    def fail(*args):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(Store, "submit", fail)
    assert client.post(NS, json={"deletes": [1]}).headers["retry-after"] == "1"


@pytest.mark.parametrize(("setting", "status", "retry"), [("0", 503, "false"), ("1", 408, None)])
def test_a43_a_query_over_its_time_limit(tmp_path, monkeypatch, setting, status, retry):
    monkeypatch.setenv("REEF_REFERENCE_STATUS", setting)
    app = create_app(tmp_path / "x.db", API_KEY)
    with TestClient(app, headers={"Authorization": f"Bearer {API_KEY}"}) as client:
        assert client.post(NS, json={"upsert_rows": [{"id": 1}]}).is_success
        monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "0.000001")
        late = client.post(NS + "/query", json={"rank_by": ["id", "asc"], "limit": 1})
    assert is_documented(late, status)
    assert late.headers.get("x-should-retry") == retry


@pytest.mark.parametrize("vector", [[1, 0, 0], [1]])
def test_a45_a_query_vector_of_the_wrong_size(client, vector):
    row = {"id": 1, "vector": [1, 0]}
    body = {"distance_metric": "cosine_distance", "upsert_rows": [row]}
    assert client.post(NS, json=body).is_success
    query = {"rank_by": ["vector", "ANN", vector], "limit": 1}
    size = len(vector)
    expected = f"Invalid query dimensions! Query has dimensions={size}, but index has dimensions=2"
    assert is_documented(client.post(NS + "/query", json=query), 400) == expected


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/v2/namespaces/absent/query", {"rank_by": ["id", "asc"], "limit": 1}),
        ("DELETE", "/v2/namespaces/absent", None),
        ("GET", "/v2/namespaces/absent/metadata", None),
        ("GET", "/v1/namespaces/absent/metadata", None),
        ("PATCH", "/v1/namespaces/absent/metadata", {"read_only": True}),
        ("GET", "/v1/namespaces/absent/schema", None),
    ],
)
def test_a56_a58_a_missing_namespace(client, method, path, body):
    refused = client.request(method, path, json=body)
    assert is_documented(refused, 404) == "namespace 'absent' was not found"
