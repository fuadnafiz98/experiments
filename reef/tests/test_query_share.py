"""Queries of different namespaces share the places of the server fairly while they compete."""

import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Event

import pytest
from fastapi.testclient import TestClient

from reef import admission, api
from reef.admission import (
    ADMISSION_TIMEOUT_SECONDS,
    RECENT_SECONDS,
    QueryBusy,
    QueryGate,
    QueryLimit,
    _ticket,
)
from reef.store import Store

WAIT = 10


def until(condition):
    """Wait until a condition holds that another thread brings about."""
    end = time.monotonic() + WAIT
    while not condition():
        assert time.monotonic() < end, "the expected state did not come about"
        time.sleep(0.002)


class Crowd:
    """Queries in threads of their own, each of which runs until it is told to end."""

    def __init__(self, limit):
        self.limit, self.gate = limit, QueryGate(timeout=WAIT)
        self.pool = ThreadPoolExecutor(64)
        self.ends = {}
        self.tickets = {}
        self.started = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for end in self.ends.values():
            end.set()
        self.pool.shutdown()

    def send(self, name, number, wait=WAIT, weight=1):
        """Start one query and return its future once it runs, waits or has ended."""
        end = self.ends[name, number] = Event()
        arrived = Event()

        def run():
            try:
                with self.limit.ticket(name):
                    self.tickets[name, number] = _ticket.get()
                    arrived.set()
                    with self.gate.admit(name, weight=weight):
                        with self.limit.execute(time.monotonic() + wait):
                            self.started.append((name, number))
                            end.wait(WAIT)
            finally:
                arrived.set()

        future = self.pool.submit(run)
        assert arrived.wait(WAIT)
        until(lambda: future.done() or (name, number) in self.started or self.waits(name, number))
        return future

    def waits(self, name, number):
        """Whether a query waits at the gate or for an executing slot."""
        ticket = self.tickets[name, number]
        owner = self.limit._owners.get(ticket.owner)
        return ticket.gate is not None or (owner is not None and ticket in owner.line)

    def end(self, name, number):
        self.ends[name, number].set()


def test_the_next_free_place_goes_to_the_namespace_that_runs_the_fewest():
    limit = QueryLimit(executing=2, waiting=16)
    with Crowd(limit) as crowd:
        for number in range(6):
            crowd.send("loud", number)
        assert crowd.started == [("loud", 0), ("loud", 1)]
        crowd.send("quiet", 0)
        crowd.end("loud", 0)
        until(lambda: len(crowd.started) == 3)
        assert crowd.started[-1] == ("quiet", 0)


def test_a_namespace_holds_a_quarter_of_the_running_places_beside_another():
    limit = QueryLimit(executing=8, waiting=16)
    with Crowd(limit) as crowd:
        crowd.send("quiet", 0)
        for number in range(8):
            crowd.send("loud", number)
        assert crowd.started == [("quiet", 0), ("loud", 0), ("loud", 1)]
        assert limit.stats() == {"tickets": 9, "executing": 3}


def test_a_namespace_gets_every_place_once_the_others_have_been_gone_for_a_while(monkeypatch):
    monkeypatch.setattr(admission, "RECENT_SECONDS", 0.3)
    limit = QueryLimit(executing=8, waiting=16)
    with Crowd(limit) as crowd:
        for name in ("one", "quiet"):
            crowd.send(name, 0)
        for number in range(12):
            crowd.send("loud", number)
        ended = time.monotonic()
        for name in ("one", "quiet"):
            crowd.end(name, 0)
        crowd.end("loud", 0)
        until(lambda: ("loud", 2) in crowd.started)
        executing = limit.stats()["executing"]
        if time.monotonic() - ended < 0.2:
            assert executing == 2
        time.sleep(0.4)
        crowd.end("loud", 1)
        until(lambda: limit.stats()["executing"] == 8)


def test_a_namespace_alone_uses_every_place():
    limit = QueryLimit(executing=4, waiting=2)
    with Crowd(limit) as crowd:
        for number in range(6):
            crowd.send("loud", number)
        assert limit.stats() == {"tickets": 6, "executing": 4}
        with pytest.raises(QueryBusy, match="Server"):
            crowd.send("loud", 6).result(WAIT)


def test_queries_of_one_namespace_start_in_the_order_of_arrival():
    limit = QueryLimit(executing=1, waiting=8)
    with Crowd(limit) as crowd:
        for number in range(6):
            crowd.send("ns", number)
        for number in range(6):
            until(lambda expected=number + 1: len(crowd.started) == expected)
            crowd.end("ns", number)
        assert [number for _, number in crowd.started] == list(range(6))


@pytest.mark.parametrize("weight", (1, 16))
def test_the_newest_waiting_query_of_the_loudest_gives_its_place_to_another_namespace(weight):
    limit = QueryLimit(executing=2, waiting=4)
    with Crowd(limit) as crowd:
        loud = [crowd.send("loud", number, weight=weight) for number in range(6)]
        quiet = [crowd.send("quiet", number) for number in range(3)]
        for number in (5, 4, 3):
            with pytest.raises(QueryBusy, match="Server"):
                loud[number].result(WAIT)
        assert limit.stats()["tickets"] == 6
        with pytest.raises(QueryBusy, match="Server"):
            crowd.send("quiet", 3).result(WAIT)
        with pytest.raises(QueryBusy, match="Server"):
            crowd.send("loud", 6).result(WAIT)
        assert not any(one.done() for one in (*loud[:3], *quiet))
    assert limit.stats() == {"tickets": 0, "executing": 0}


def test_running_queries_keep_their_places():
    limit = QueryLimit(executing=2, waiting=0)
    with Crowd(limit) as crowd:
        loud = [crowd.send("loud", number) for number in range(2)]
        with pytest.raises(QueryBusy, match="Server"):
            crowd.send("quiet", 0).result(WAIT)
        assert not any(one.done() for one in loud)


def test_the_share_can_be_turned_off(monkeypatch):
    monkeypatch.setenv("REEF_QUERY_SHARE", "off")
    monkeypatch.setenv("REEF_MAX_CONCURRENT_QUERIES", "2")
    monkeypatch.setenv("REEF_MAX_QUEUED_QUERIES", "2")
    limit = QueryLimit.from_env()
    with Crowd(limit) as crowd:
        for number in range(4):
            crowd.send("loud", number)
        with pytest.raises(QueryBusy):
            crowd.send("quiet", 0).result(WAIT)
        assert limit.stats() == {"tickets": 4, "executing": 2}


def test_an_unknown_share_fails_at_startup(tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_QUERY_SHARE", "tenant")
    with pytest.raises(ValueError, match="REEF_QUERY_SHARE"):
        api.create_app(tmp_path / "x.db", "test-key")


@pytest.mark.parametrize("share, refused", (("namespace", False), ("key", True), ("off", True)))
def test_the_server_shares_its_places_by_namespace(tmp_path, monkeypatch, share, refused):
    monkeypatch.setenv("REEF_QUERY_SHARE", share)
    monkeypatch.setenv("REEF_MAX_CONCURRENT_QUERIES", "2")
    monkeypatch.setenv("REEF_MAX_QUEUED_QUERIES", "2")
    assert quiet_answer(tmp_path, monkeypatch, "test-key").status_code == (429 if refused else 200)


def test_the_server_shares_its_places_by_key(tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_READ_KEY", "reader-key")
    monkeypatch.setenv("REEF_QUERY_SHARE", "key")
    monkeypatch.setenv("REEF_MAX_CONCURRENT_QUERIES", "2")
    monkeypatch.setenv("REEF_MAX_QUEUED_QUERIES", "2")
    assert quiet_answer(tmp_path, monkeypatch, "reader-key").status_code == 200


def quiet_answer(tmp_path, monkeypatch, key):
    """The answer to a query of one namespace while four queries of another hold every place."""
    release, original = Event(), api.run_search

    def search(source, body, *args):
        if source.name == "loud":
            assert release.wait(WAIT)
        return original(source, body, *args)

    monkeypatch.setattr(api, "run_search", search)
    headers = {"Authorization": "Bearer test-key"}
    query = {"rank_by": ["id", "asc"], "top_k": 1}
    with ExitStack() as stack:
        client = stack.enter_context(TestClient(api.create_app(tmp_path / "x.db", "test-key")))
        pool = stack.enter_context(ThreadPoolExecutor(5))
        for name in ("loud", "quiet"):
            body = {"upsert_rows": [{"id": 1}]}
            assert client.post(f"/v2/namespaces/{name}", json=body, headers=headers).is_success
        loud = [
            pool.submit(client.post, "/v2/namespaces/loud/query", json=query, headers=headers)
            for _ in range(4)
        ]
        limit = client.app.state.query_limit
        until(lambda: limit.stats() == {"tickets": 4, "executing": 2})
        try:
            quiet = pool.submit(
                client.post,
                "/v2/namespaces/quiet/query",
                json=query,
                headers={"Authorization": f"Bearer {key}"},
            )
            until(lambda: quiet.done() or any(one.done() for one in loud))
        finally:
            release.set()
        assert sorted(one.result(WAIT).status_code for one in loud)[:3] == [200] * 3
        return quiet.result(WAIT)


def third_query(seconds_after_the_other, wait):
    """How long the third query of a namespace waits, whose first two run on, or None if refused.

    Another namespace had one query that ended the given time before the third query arrives.
    """
    limit, release, running = QueryLimit(executing=8, waiting=16), Event(), []

    def long():
        with limit.ticket("main"), limit.execute(time.monotonic() + WAIT):
            running.append(True)
            release.wait(WAIT)

    with ThreadPoolExecutor(2) as pool:
        try:
            with limit.ticket("probe"), limit.execute(time.monotonic() + WAIT):
                for _ in range(2):
                    pool.submit(long)
                until(lambda: len(running) == 2)
            time.sleep(seconds_after_the_other)
            asked = time.monotonic()
            with limit.ticket("main"):
                try:
                    with limit.execute(asked + wait):
                        return time.monotonic() - asked
                except QueryBusy:
                    return None
        finally:
            release.set()


def test_no_query_is_refused_while_most_places_are_free():
    assert third_query(0, ADMISSION_TIMEOUT_SECONDS) >= ADMISSION_TIMEOUT_SECONDS


def test_a_waiting_query_starts_when_the_other_namespace_counts_as_gone():
    waited = third_query(RECENT_SECONDS / 2, 3 * RECENT_SECONDS)
    assert waited is not None and RECENT_SECONDS / 4 < waited < RECENT_SECONDS


def test_queries_whose_time_is_over_take_only_places_that_are_free():
    limit = QueryLimit(executing=4, waiting=16)
    with Crowd(limit) as crowd:
        crowd.send("quiet", 0)
        late = [crowd.send("loud", number, wait=0.1) for number in range(5)]
        until(lambda: sum(one.done() for one in late) == 2)
        assert limit.stats() == {"tickets": 4, "executing": 4}
        for one in late:
            if one.done():
                with pytest.raises(QueryBusy, match="Server"):
                    one.result()


def test_a_background_recall_counts_for_its_namespace(tmp_path):
    """Otherwise it would hold its own namespace to a share, as if another one had a query."""
    store = Store(tmp_path / "x.db")
    store.submit("ns", {"upsert_rows": [{"id": 1}]})
    with store.admit_query("ns", {}):
        assert [*store.query_limit._owners] == ["ns"]
