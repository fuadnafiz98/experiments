"""Access log and request metrics for requests that end in an unhandled exception."""

import asyncio
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reef import api, metrics
from reef.metrics import AccessMiddleware

HEADERS = {"Authorization": "Bearer test-key"}


def access_lines(caplog):
    """Access-log messages captured so far."""
    return [r.getMessage() for r in caplog.records if r.name == "reef.access"]


def server_errors(route):
    """Count of 5xx requests recorded for `route`."""
    text = metrics.REGISTRY.render([])
    prefix = f'reef_http_requests_total{{method="POST",route="{route}",status="5xx"}} '
    return sum(int(float(line[len(prefix) :])) for line in text.splitlines() if line.startswith(prefix))


def test_every_counter_is_described_and_reported_before_its_first_increment():
    text = metrics.Registry().render()
    sources = "".join(path.read_text() for path in Path(metrics.__file__).parent.glob("*.py"))
    names = set(re.findall(r'"(reef_\w+_total)"', sources))
    assert "reef_queries_unknown_attribute_total" in names
    for name in names:
        assert name in metrics.HELP
        # One with a label is reported for each of the values that its label is known to have.
        label, values = metrics.LABELS.get(name, (None, ()))
        assert (f"\n{name} 0\n" in text) == (label is None)
        assert all(f'\n{name}{{{label}="{value}"}} 0\n' in text for value in values)


def test_unhandled_exception_is_logged_and_counted_as_500(tmp_path, monkeypatch, caplog):
    route = "/v2/namespaces/{name}/query"

    def boom(*args):
        raise RuntimeError("unexpected engine failure")

    app = api.create_app(tmp_path / "test.db", "test-key")
    with TestClient(app, headers=HEADERS, raise_server_exceptions=False) as client:
        assert client.post(
            "/v2/namespaces/m",
            json={"upsert_rows": [{"id": 1, "v": [1.0, 0.0]}], "distance_metric": "cosine_distance"},
        ).is_success
        monkeypatch.setattr(api, "run_search", boom)
        before = server_errors(route)
        with caplog.at_level("INFO", logger="reef.access"):
            response = client.post("/v2/namespaces/m/query", json={"rank_by": ["id", "asc"], "top_k": 1})
        assert response.status_code == 500
        [line] = [line for line in access_lines(caplog) if "/query" in line]
        assert line.split()[2] == "500"
        assert server_errors(route) == before + 1
        assert app.state.query_limit.stats() == {"tickets": 0, "executing": 0}


def test_exception_after_the_response_started_keeps_the_sent_status(caplog):
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError("failed while streaming")

    async def receive():
        await asyncio.Event().wait()

    async def send(message):
        pass

    scope = {"type": "http", "method": "GET", "path": "/x", "headers": []}
    with caplog.at_level("INFO", logger="reef.access"), pytest.raises(RuntimeError):
        asyncio.run(AccessMiddleware(app)(scope, receive, send))
    [line] = access_lines(caplog)
    assert line.split()[2] == "200" and line.endswith(" -")
