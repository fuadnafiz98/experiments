"""Requests that delete by one filter and patch by another, while another write comes in between."""

import pytest
from conftest import verified

from reef import writes
from reef.store import Store

BOTH = {
    "delete_by_filter": ["n", "Eq", 1],
    "patch_by_filter": {"filters": ["n", "Gte", 0], "patch": {"m": 1}},
    "return_affected_ids": True,
}


def submit_after(monkeypatch, store, body, other):
    """Submit `body`, with the write `other` between its first phase and its write lock."""
    evaluate = Store._evaluate_filters

    def evaluated(self, *args):
        snapshot = evaluate(self, *args)
        with monkeypatch.context() as patched:
            patched.setattr(Store, "_evaluate_filters", evaluate)
            self.submit("ns", other)
        return snapshot

    with monkeypatch.context() as patched:
        patched.setattr(Store, "_evaluate_filters", evaluated)
        return store.submit("ns", body)


def documents(store):
    with store.transaction() as db:
        return {row["id"]: (row["n"], row["m"]) for row in store.documents(db, "ns")}


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "x.db")


def test_a_document_that_is_no_longer_deleted_is_patched(store, monkeypatch):
    store.submit("ns", {"upsert_rows": [{"id": 1, "n": 1, "m": 0}, {"id": 2, "n": 1, "m": 0}]})
    answer = submit_after(monkeypatch, store, BOTH, {"patch_rows": [{"id": 1, "n": 0}]})
    assert answer["patched_ids"] == [1] and answer["deleted_ids"] == [2]
    assert answer["rows_affected"] == 2
    assert documents(store) == {1: (0, 1)}
    assert verified(store, "ns") == []


def test_a_document_that_matches_neither_filter_any_more_is_left_alone(store, monkeypatch):
    store.submit("ns", {"upsert_rows": [{"id": 1, "n": 1, "m": 0}]})
    answer = submit_after(monkeypatch, store, BOTH, {"patch_rows": [{"id": 1, "n": -1}]})
    assert answer["rows_affected"] == 0
    assert documents(store) == {1: (-1, 0)}


def test_a_document_that_only_begins_to_match_the_patch_is_left_alone(store, monkeypatch):
    store.submit("ns", {"upsert_rows": [{"id": 1, "n": 1, "m": 0}]})
    body = BOTH | {"patch_by_filter": {"filters": ["n", "Eq", 0], "patch": {"m": 1}}}
    answer = submit_after(monkeypatch, store, body, {"patch_rows": [{"id": 1, "n": 0}]})
    assert answer["rows_affected"] == 0
    assert documents(store) == {1: (0, 0)}


@pytest.mark.parametrize("partial", [False, True])
def test_documents_that_are_no_longer_deleted_count_for_the_limit(store, monkeypatch, partial):
    monkeypatch.setattr(writes, "FILTER_LIMITS", dict.fromkeys(writes.FILTER_LIMITS, 3))
    rows = [{"id": key, "n": int(key > 2), "m": 0} for key in range(5)]
    store.submit("ns", {"upsert_rows": rows})
    body = BOTH | ({"patch_by_filter_allow_partial": True} if partial else {})
    other = {"patch_rows": [{"id": 3, "n": 0}, {"id": 4, "n": 0}]}
    if partial:
        answer = submit_after(monkeypatch, store, body, other)
        assert answer["rows_patched"] == 3 and answer["rows_remaining"] is True
    else:
        with pytest.raises(ValueError, match="patch_by_filter can modify at most 3 documents"):
            submit_after(monkeypatch, store, body, other)
    assert sum(m for _, m in documents(store).values()) == (3 if partial else 0)


@pytest.mark.parametrize("mode", ["snapshot", "locked"])
def test_a_deleted_document_that_the_patch_filter_cannot_test_is_no_error(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("REEF_FILTER_WRITES", mode)
    store = Store(tmp_path / "x.db")
    rows = [{"id": 1, "n": 1, "nums": [1, 2]}, {"id": 2, "n": 0, "nums": [0]}]
    store.submit("ns", {"upsert_rows": rows, "schema": {"nums": "[]int"}})
    filters = ["nums", "Lt", [1, None]]
    with pytest.raises(ValueError, match="Incompatible values"):
        store.submit("ns", {"patch_by_filter": {"filters": filters, "patch": {"m": 1}}})
    body = BOTH | {"patch_by_filter": {"filters": filters, "patch": {"m": 1}}}
    answer = store.submit("ns", body)
    assert answer["deleted_ids"] == [1] and answer["patched_ids"] == [2]
