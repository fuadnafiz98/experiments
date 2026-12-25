"""A filter that lists more values than there are documents is left to the scan."""

import json

import pytest
from conftest import write

from reef import attributes, plan
from reef.models import search
from reef.source import IndexedSource, ListSource
from reef.store import Store

BODIES = [
    {"rank_by": ["n", "desc"], "limit": 5},
    {"rank_by": ["body", "BM25", "reef"], "limit": 5},
    {"rank_by": ["v", "ANN", [1.0, 0.5]], "limit": 5},
    {"rank_by": ["id", "asc"], "limit": {"total": 6, "per": {"attributes": ["n"], "limit": 1}}},
    {"aggregate_by": {"n": ["Count"]}},
    {"aggregate_by": {"count": ["Count"]}, "group_by": ["n"], "limit": 5},
]


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "x.db")
    schema = {"body": {"type": "string", "full_text_search": True}, "v": {"type": "[2]f32", "ann": True}}
    rows = [{"id": i, "n": i % 7, "s": f"s{i}", "body": "reef", "v": [i, 1.0]} for i in range(60)]
    write(store, "ns", {"schema": schema, "distance_metric": "cosine_distance", "upsert_rows": rows})
    return store


@pytest.mark.parametrize("body", BODIES)
@pytest.mark.parametrize("hit", [True, False])
def test_long_lists_are_scanned_with_the_same_answer(store, body, hit):
    values = [f"s{i if hit else -i - 1}" for i in range(attributes.SCANNED_OPERANDS + 1)]
    with store.transaction() as db:
        info, rows = store.info(db, "ns"), list(store.documents(db, "ns"))
        for count in (len(values), len(values) - 1):
            part = body | {"filters": ["And", [["n", "Lt", 6], ["s", "In", values[:count]]]]}
            source = IndexedSource(store, db, info)
            results = [
                search(one, json.loads(json.dumps(part)), info["schema"], info["metric"])[0]
                for one in (source, ListSource(rows))
            ]
            assert results[0] == results[1]
            if count > attributes.SCANNED_OPERANDS and "rank_by" in body:
                assert source.plans == [(plan.SCAN, plan.MANY_OPERANDS)]
            elif "rank_by" in body:
                assert source.plans[0].reason != plan.MANY_OPERANDS


def test_the_limit_grows_with_the_namespace():
    few = ["Or", [["Not", ["s", "In", ["a"] * 600]], ["t", "NotIn", ["b"] * 600], ["n", "Eq", 1]]]
    assert attributes.many_operands(few, 0) and attributes.many_operands(few, 1199)
    assert not attributes.many_operands(few, 1200)
    assert not attributes.many_operands(["s", "In", ["a"] * 1000], 0)
