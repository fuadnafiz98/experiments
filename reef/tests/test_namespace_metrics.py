"""Figures per namespace, memory and the longest write in /metrics, and the cost of a scrape."""

import re
import threading
import time

import pytest
from fastapi.testclient import TestClient

from reef import api, metrics

ADMIN = {"Authorization": "Bearer test-key"}
QUERY = {"rank_by": ["id", "asc"], "top_k": 1}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(metrics, "NAMESPACES", metrics.Busiest())
    monkeypatch.setenv("REEF_METRICS_NAMESPACES", "1")
    with TestClient(api.create_app(tmp_path / "x.db", "test-key"), headers=ADMIN) as test_client:
        yield test_client


def samples(client, name):
    """The samples of a metric as a dictionary from their labels, sorted and joined, to their value."""
    text = client.get("/metrics").text
    found = re.findall(rf"^{name}(?:\{{(.*)\}})? (\S+)$", text, re.M)
    return {labels: float(value) for labels, value in found}


def write(client, name):
    assert client.post(f"/v2/namespaces/{name}", json={"upsert_rows": [{"id": 1}]}).is_success


def test_the_memory_of_the_process_is_reported(client):
    [resident] = samples(client, "reef_process_resident_bytes").values()
    assert 10e6 < resident < 100e9


def test_the_requests_of_each_namespace_are_reported_with_time_and_refusals(client, monkeypatch):
    for _ in range(3):
        write(client, "loud")
    write(client, "quiet")
    limit = client.app.state.query_limit
    monkeypatch.setattr(limit, "executing", 0)
    monkeypatch.setattr(limit, "waiting", 0)
    assert client.post("/v2/namespaces/loud/query", json=QUERY).status_code == 429
    requests = samples(client, "reef_namespace_requests")
    assert requests == {'namespace="loud"': 4, 'namespace="quiet"': 1, 'namespace="<other>"': 0}
    refused = samples(client, "reef_namespace_requests_refused")
    assert refused == {'namespace="loud"': 1, 'namespace="quiet"': 0, 'namespace="<other>"': 0}
    seconds = samples(client, "reef_namespace_request_seconds")
    assert seconds.keys() == requests.keys() and seconds['namespace="loud"'] > 0


def test_namespaces_are_not_named_without_the_setting(client, monkeypatch):
    write(client, "secret-tenant")
    assert "secret-tenant" in client.get("/metrics").text
    monkeypatch.delenv("REEF_METRICS_NAMESPACES")
    text = client.get("/metrics").text
    assert "secret-tenant" not in text and "reef_namespace_requests" not in text
    assert [*samples(client, "reef_write_lock_longest_seconds")] == ['kind="write"']


def test_the_write_that_held_the_lock_longest_is_named(client):
    store = client.app.state.startup.store
    write(client, "small")
    with store.transaction(write=True, name="large", kind="copy"):
        time.sleep(0.2)
    write(client, "small")
    [(labels, held)] = samples(client, "reef_write_lock_longest_seconds").items()
    assert labels == 'kind="copy",namespace="large"' and 0.2 <= held < 5


def test_only_the_busiest_are_named_and_the_rest_is_summed():
    now = [0.0]
    busiest = metrics.Busiest(clock=lambda: now[0])
    for number in range(metrics.NAMED + 5):
        for _ in range(number + 1):
            busiest.record(f"n{number:02}", 0.5, 200)
    rows = busiest.rows()
    assert len(rows) == metrics.NAMED + 1
    assert rows[0] == (f"n{metrics.NAMED + 4}", metrics.NAMED + 5, 0.5 * (metrics.NAMED + 5), 0)
    assert rows[-1] == (metrics.OTHER, 1 + 2 + 3 + 4 + 5, 7.5, 0)
    now[0] = metrics.WINDOW_MINUTES * 60 - 1
    busiest.record("late", 1.0, 429)
    assert len(busiest.rows()) == metrics.NAMED + 1
    now[0] += 60
    assert busiest.rows() == [("late", 1, 1.0, 1), (metrics.OTHER, 0, 0.0, 0)]


def test_the_table_of_namespaces_is_bounded(monkeypatch):
    monkeypatch.setattr(metrics, "MAX_REMEMBERED", 10)
    busiest = metrics.Busiest(clock=lambda: 0.0)
    for number in range(100):
        busiest.record(f"n{number}", 1.0, 200)
    busiest.record("n3", 5.0, 200)
    assert sum(len(names) for _, names in busiest._minutes) == 10 + 1
    assert busiest.rows()[0] == ("n3", 2, 6.0, 0)
    assert sum(row[1] for row in busiest.rows()) == 101


def test_a_scrape_reads_only_the_namespaces_that_have_samples(client):
    """A scrape of a server without samples runs no statement on the table of all indexes."""
    write(client, "ns")
    store, statements = client.app.state.startup.store, []
    original = store._connect

    def connect(*args):
        db = original(*args)
        db.set_trace_callback(statements.append)
        return db

    store._connect = connect
    assert client.get("/metrics").is_success
    assert not [text for text in statements if "index_meta" in text and "WHERE" not in text]


def test_a_scrape_works_while_namespaces_come_and_go(client):
    stop, failures = threading.Event(), []

    def churn(number):
        while not stop.is_set():
            name = f"n{number}"
            write(client, name)
            if not client.delete(f"/v2/namespaces/{name}").is_success:
                failures.append(name)

    threads = [threading.Thread(target=churn, args=(number,)) for number in range(3)]
    for thread in threads:
        thread.start()
    for _ in range(30):
        answer = client.get("/metrics")
        assert answer.is_success and "reef_namespace_requests{" in answer.text
    stop.set()
    for thread in threads:
        thread.join()
    assert not failures


def names_kept():
    return {name for _, names in metrics.NAMESPACES._minutes for name in names}


def test_a_name_that_no_namespace_can_have_is_not_kept(client):
    """It can be as long as a request line, so many of them would fill the memory."""
    name = "x" * 50_000
    assert client.get(f"/v1/namespaces/{name}/metadata").status_code in (400, 404)
    assert names_kept() == {metrics.OTHER}
    assert name not in client.get("/metrics").text


def test_nothing_is_kept_without_the_setting(client, monkeypatch):
    monkeypatch.setenv("REEF_METRICS_NAMESPACES", "0")
    write(client, "ns")
    assert names_kept() == set()
