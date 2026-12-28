"""Schema changes while an index that an earlier release wrote waits for its upgrade."""

import json

import pytest
from conftest import verified, write
from test_r3b_postings import as_format

from reef import index
from reef.index_meta import DOUBLED_FORMAT, NUMERIC_FORMAT, UPGRADABLE, UPGRADABLE_FORMAT
from reef.models import search
from reef.source import IndexedSource, ListSource
from reef.store import Store

ROWS = [{"id": i, "s": f"v{i % 5}"} for i in range(40)]
READS = [
    {"filters": ["s", "Eq", None], "aggregate_by": {"n": ["Count"]}},
    {"aggregate_by": {"n": ["Count"]}, "group_by": ["s"], "limit": 100},
    {"aggregate_by": {"n": ["CountDistinct", "s"]}},
]


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "x.db")


def answers(store, body):
    with store.transaction() as db:
        info = store.info(db, "ns")
        rows = [row for row, _ in store.scan(db, "ns")]
        return [
            json.dumps(search(source, body, info["schema"], info["metric"])[0])
            for source in (IndexedSource(store, db, info), ListSource(rows))
        ]


@pytest.mark.parametrize("version", UPGRADABLE)
def test_an_attribute_made_filterable_is_found(store, version):
    schema = {"s": {"type": "string", "filterable": False}}
    write(store, "ns", {"schema": schema, "upsert_rows": ROWS})
    as_format(store, version)
    write(store, "ns", {"schema": {"s": {"type": "string", "filterable": True}}})
    body = {"filters": ["s", "Eq", "v1"], "rank_by": ["id", "asc"], "limit": 10}
    for _ in range(2):
        found, expected = answers(store, body)
        assert found == expected
        assert version == UPGRADABLE_FORMAT or verified(store, "ns") == []
        index.backfill(store)
    assert verified(store, "ns") == []


@pytest.mark.parametrize("version", UPGRADABLE)
def test_a_dropped_attribute_leaves_no_postings(store, version):
    write(store, "ns", {"upsert_rows": ROWS})
    as_format(store, version)
    write(store, "ns", {"schema": {"s": {"drop": True}}})
    index.backfill(store)
    assert verified(store, "ns") == []


@pytest.mark.parametrize("upgraded", [True, False])
@pytest.mark.parametrize("version", UPGRADABLE)
@pytest.mark.parametrize("body", READS)
def test_a_dropped_attribute_can_come_back_as_a_boolean(store, body, version, upgraded):
    write(store, "ns", {"upsert_rows": ROWS})
    as_format(store, version)
    write(store, "ns", {"schema": {"s": {"drop": True}}})
    if upgraded:
        index.backfill(store)
    write(store, "ns", {"patch_rows": [{"id": 0, "s": True}]})
    found, expected = answers(store, body)
    assert found == expected


@pytest.mark.parametrize("version", [NUMERIC_FORMAT, DOUBLED_FORMAT])
@pytest.mark.parametrize("upgraded", [True, False])
def test_a_dropped_array_of_booleans_can_come_back_as_a_boolean(store, version, upgraded):
    write(store, "ns", {"upsert_rows": [{"id": i, "b": [True]} for i in range(40)]})
    as_format(store, version)
    write(store, "ns", {"schema": {"b": {"drop": True}}})
    if upgraded:
        index.backfill(store)
    assert write(store, "ns", {"patch_rows": [{"id": 0, "b": True}]})["rows_patched"] == 1
    index.backfill(store)
    assert verified(store, "ns") == []
