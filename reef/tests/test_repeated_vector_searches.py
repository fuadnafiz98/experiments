"""Vector searches whose way through the index depends on what other searches did before."""

import threading

import numpy as np
import pytest
from test_vector_path import DIMS, NAMES, SIZE, allow, ask, cached, create, lowered

from reef import ann, vector_cache
from reef.deadline import QueryTimeout, query_deadline

__all__ = ["lowered"]


@pytest.fixture
def clock(monkeypatch):
    """Give the vector cache a clock that only the test moves; its only element is the time."""
    now = [1000.0]
    monkeypatch.setattr(vector_cache, "monotonic", lambda: now[0])
    return now


def test_a_column_searched_often_replaces_one_searched_rarely(tmp_path, clock, monkeypatch):
    """Check that a small column gets the memory of one that was searched once a while ago."""
    store = create(tmp_path / "x.db")
    allow(monkeypatch, 1.5 * SIZE)
    for round_number in range(5):
        ask(store, "vector", seed=round_number)
        for seed in range(50):
            clock[0] += 2.0
            ask(store, "other", seed=seed)
        assert cached(store) == {"other"}


def test_a_small_column_that_is_searched_often_gets_into_the_memory(tmp_path, monkeypatch):
    """Check that one search each of other columns does not keep it out for IN_USE_SECONDS."""
    monkeypatch.delenv("REEF_ANN_PROBES", raising=False)
    monkeypatch.delenv("REEF_ANN_EXACT_BELOW", raising=False)
    store = create(tmp_path / "x.db", names=("once", "often"))
    allow(monkeypatch, 2.5 * SIZE)
    for column in NAMES:
        ask(store, column, name="once")
    for seed in range(20):
        ask(store, name="often", seed=seed)
    assert ("often", "vector") in vector_cache._of(store)._columns


@pytest.mark.parametrize("exact_below", [1000, 10_000])
def test_two_columns_searched_equally_often_never_replace_each_other(
    tmp_path, lowered, clock, monkeypatch, exact_below
):
    """Check it for columns that are probed and for small ones, which are scanned in any case."""
    monkeypatch.setattr(ann, "DEFAULT_EXACT_BELOW", exact_below)
    store = create(tmp_path / "x.db")
    allow(monkeypatch, 1.5 * SIZE)
    for seed in range(3 * vector_cache.OFTEN):
        for column in NAMES:
            clock[0] += 1.0
            ask(store, column, seed=seed)
            assert cached(store) == {"vector"}


def test_only_the_most_recently_searched_columns_are_counted(monkeypatch):
    monkeypatch.setattr(vector_cache, "COUNTED_PLACES", 2)
    cache = vector_cache._Cache()
    for name in "abca":
        cache.searched((name, "vector"))
    assert [name for name, _ in cache._searches] == ["c", "a"]


def test_a_trial_that_ran_out_of_time_does_not_stop_later_searches(tmp_path, lowered, monkeypatch):
    """Check that a column is probed if testing its probes takes longer than a query may."""
    store = create(tmp_path / "x.db")
    allow(monkeypatch, SIZE - 1)
    tried = []

    def slow(*args):
        tried.append(args)
        raise QueryTimeout("too slow")

    monkeypatch.setattr(ann, "_tried", slow)
    for seed in range(3):
        with query_deadline(5):
            assert ask(store, seed=seed)[1] == "vector-probe"
    assert tried


def test_an_unfinished_trial_is_repeated_only_with_twice_the_time(tmp_path, lowered, monkeypatch):
    """Check that a search with little time does not decide how a column without clusters is searched."""
    store = create(tmp_path / "x.db", clustered=False)
    allow(monkeypatch, SIZE - 1)
    tried = ann._tried
    left = []

    def slow(*args):
        left.append(ann.remaining())
        if left[-1] < 2:
            threading.Event().wait(left[-1] + 0.01)
            ann.check()
        return tried(*args)

    monkeypatch.setattr(ann, "_tried", slow)
    for _ in range(3):
        with query_deadline(1.0):
            assert ask(store)[1] == "vector-probe"
    assert len(left) == 1 and left[0] <= 0.5
    for _ in range(3):
        with query_deadline(20.0):
            assert ask(store)[1] == "vector-exact"
    assert len(left) == 2


def test_a_trial_does_not_hold_up_searches_of_other_columns(tmp_path, lowered, monkeypatch):
    store = create(tmp_path / "x.db")
    allow(monkeypatch, SIZE - 1)
    begun, go_on, tried = threading.Event(), threading.Event(), ann._tried

    def slow(source, name, *args):
        if name == "vector":
            begun.set()
            assert go_on.wait(30)
        return tried(source, name, *args)

    monkeypatch.setattr(ann, "_tried", slow)
    first = threading.Thread(target=ask, args=(store,))
    first.start()
    try:
        assert begun.wait(30)
        assert ask(store, "other")[1] == "vector-probe"
        assert vector_cache._of(store)._trials["ns", "other"].share is not None
    finally:
        go_on.set()
        first.join()


def test_a_ranking_computes_no_exact_distance_twice(monkeypatch):
    """Check that a filtered search which reads on and on does not begin again each time."""
    rng = np.random.default_rng(0)
    data = rng.normal(size=(20_000, DIMS)).astype(np.float32)
    keys = [f"{key:05}" for key in range(len(data))]
    view = vector_cache.View(vector_cache.Column(b"", 1, keys, data), {})
    computed, exact = [], view.exact
    monkeypatch.setattr(
        view, "exact", lambda places, *args: computed.append(places) or exact(places, *args)
    )
    query = rng.normal(size=DIMS)
    ranking = vector_cache.Ranking(view, query, "cosine_distance")
    found = [ranking.part(start, stop) for start, stop in ((0, 100), (100, 400), (400, 2000))]
    places = np.concatenate(computed)
    assert len(places) == len(set(places.tolist())) >= 2000
    wanted = vector_cache.Ranking(view, query, "cosine_distance").part(0, 2000)
    assert [key for part, _ in found for key in part] == wanted[0]
