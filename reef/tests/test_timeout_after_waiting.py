"""What a query says whose time ran out, by whether it worked or waited for other queries."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import API_KEY
from fastapi.testclient import TestClient

from reef import api
from reef.api import create_app

URL = "/v2/namespaces/docs"
WAIT = 5
LIMIT_SECONDS = 0.6
QUERY = {"rank_by": ["id", "asc"], "limit": 1}


@pytest.fixture
def busy(tmp_path, monkeypatch, request):
    """Yield a client of a server that runs one query at a time, and the seconds each query works."""
    monkeypatch.setenv("REEF_MAX_CONCURRENT_QUERIES", "1")
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", str(LIMIT_SECONDS))
    monkeypatch.setenv("REEF_REFERENCE_STATUS", getattr(request, "param", "0"))
    work, search = [], api.run_search

    def slow(*args):
        time.sleep(work.pop(0) if work else 0)
        return search(*args)

    monkeypatch.setattr(api, "run_search", slow)
    headers = {"Authorization": f"Bearer {API_KEY}"}
    with TestClient(create_app(tmp_path / "x.db", API_KEY), headers=headers) as client:
        assert client.post(URL, json={"upsert_rows": [{"id": 1}]}).is_success
        yield client, work


def second_of_two(client, route="/query"):
    """Return the answer to a query that arrives while another one, which starts first, works."""
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(client.post, URL + "/query", json=QUERY)
        started = time.monotonic()
        while not client.app.state.query_limit.stats()["executing"]:
            assert time.monotonic() - started < WAIT
            time.sleep(0.002)
        second = client.post(URL + route, json=QUERY)
        assert first.result(WAIT).is_success
    return second


@pytest.mark.parametrize("busy, status", [("0", 503), ("1", 408)], indirect=["busy"])
def test_a_query_that_lost_its_time_in_the_queue_may_be_repeated(busy, status):
    client, work = busy
    work[:] = [0.4, 0.4]
    late = second_of_two(client)
    assert late.status_code == status and "x-should-retry" not in late.headers
    assert client.post(URL + "/query", json=QUERY).is_success
    if status == 408:
        return
    message = late.json()["error"]
    assert "REEF_QUERY_TIMEOUT_SECONDS" in message and "waited" in message
    assert "explain_query" not in message


def test_a_query_that_worked_all_the_time_should_not_be_repeated(busy):
    client, work = busy
    work[:] = [0.7]
    late = client.post(URL + "/query", json=QUERY)
    assert late.status_code == 503 and late.headers["x-should-retry"] == "false"
    assert "explain_query" in late.json()["error"]


def test_a_wait_that_does_not_count_is_not_to_blame(busy):
    """Check that explain_query, whose time starts with its slot, blames only the work."""
    client, work = busy
    work[:] = [0.3, 0.7]
    late = second_of_two(client, "/explain_query")
    assert late.status_code == 503 and late.headers["x-should-retry"] == "false"
