"""A schema drop reports in rows_affected how many documents lost a value."""

import pytest
from conftest import verified

from reef.store import Store

ROWS = [
    {"id": 1, "a": "x", "b": 1},
    {"id": 2, "a": None, "b": 2},
    {"id": 3, "b": 3},
    {"id": 4, "a": "y", "b": 4},
]
DROP = {"a": {"drop": True}}


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "x.db")
    store.submit("ns", {"upsert_rows": ROWS})
    return store


@pytest.mark.parametrize(
    "others, affected",
    [
        ({}, 2),
        ({"upsert_rows": [{"id": 1, "b": 5}]}, 2),
        ({"upsert_rows": [{"id": 3, "b": 5}]}, 3),
        ({"patch_rows": [{"id": 4, "b": 5}, {"id": 2, "b": 6}]}, 3),
        ({"deletes": [1, 4]}, 2),
        ({"delete_by_filter": ["b", "Gte", 3]}, 3),
        ({"upsert_rows": [{"id": 1, "b": 5}], "upsert_condition": ["b", "Eq", 9]}, 2),
    ],
)
def test_each_document_that_changes_counts_once(store, others, affected):
    answer = store.submit("ns", {"schema": DROP, **others})
    assert answer["rows_affected"] == affected
    with store.transaction() as db:
        assert not any("a" in row for row in store.documents(db, "ns"))
        assert "a" not in store.info(db, "ns")["wanted_schema"]
    assert verified(store, "ns") == []


def test_a_drop_without_stored_values_affects_nothing(store):
    store.submit("ns", {"schema": {"c": "int"}})
    assert store.submit("ns", {"schema": {"c": {"drop": True}}})["rows_affected"] == 0


def test_a_second_drop_affects_nothing(store):
    store.submit("ns", {"schema": DROP})
    assert store.submit("ns", {"schema": DROP})["rows_affected"] == 0
