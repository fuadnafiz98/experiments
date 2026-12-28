"""Counts and facets that used to read every document, or to test every document for each condition."""

import random

import pytest
from conftest import write

from reef import counts, ordered, source
from reef.config import index_settings
from reef.models import search
from reef.source import IndexedSource
from reef.store import Store
from tests.test_r9_ordered import COUNT, compare

SIZE = 400
LONG = "é" * 200
SCHEMA = {
    "id": "uint",
    "label": "string",
    "titles": "string",
    "kind": "string",
    "n": "int",
    "public": "bool",
    "groups": "[]string",
    "text": "string",
}


@pytest.fixture
def store(tmp_path, monkeypatch):
    """Write documents of which most have no label and two have one without a whole entry."""
    monkeypatch.setattr(index_settings, "attribute_cap", 3)
    monkeypatch.setattr(index_settings, "filter_budget", 40)
    store, rng = Store(tmp_path / "x.db"), random.Random(6)
    rows = []
    for number in range(SIZE):
        row = {"id": number, "n": rng.randrange(SIZE), "kind": rng.choice("abc"), "text": "t" * 50}
        row |= {"public": rng.random() < 0.3, "groups": rng.sample("pqrstuvw", 2)}
        row["label"] = LONG if number in (7, 8) else rng.choice(["x", "y", "", *[None] * 9])
        row["titles"] = f"{number}{LONG}"
        rows.append(row)
    write(store, "ns", {"schema": SCHEMA, "upsert_rows": rows})
    return store


def taken(store, body):
    """Return the paths of a query, the documents it read and the statements it ran."""
    read, ran = [], []
    with store.transaction() as db:
        info = store.info(db, "ns")
        one = IndexedSource(store, db, info)
        body_of = one._body
        one._body = lambda key: read.append(key) or body_of(key)
        db.set_trace_callback(ran.append)
        try:
            search(one, body, info["schema"], info["metric"])
        finally:
            db.set_trace_callback(None)
    return [record.path for record in one.plans], read, ran


ALLOWED = ["Or", [["public", "Eq", True], ["groups", "ContainsAny", ["p", "q"]], ["n", "Lt", 9]]]
FILTERS = [None, ["kind", "NotEq", "a"], ["kind", "Eq", "b"], ["n", "Lt", 30], ALLOWED]


@pytest.mark.parametrize("expr", FILTERS, ids=str)
def test_missing_values_are_counted_from_the_difference(store, expr):
    filtered = {"filters": expr} if expr else {}
    bodies = [
        COUNT | {"group_by": ["label"]} | filtered,
        {"aggregate_by": {"a": ["Count"], "b": ["Count"]}, "group_by": [{"l": "label"}]} | filtered,
        COUNT | {"group_by": ["label"], "limit": 2, "offset": 1} | filtered,
    ]
    compare(store, bodies)
    for body in bodies:
        paths, read, _ = taken(store, body)
        assert paths == ["group-index"] and set(read) <= {"7", "8"}, body


def test_an_aggregate_reads_only_the_values_without_a_whole_entry(store, monkeypatch):
    monkeypatch.setattr(source, "READ_COST", 100)
    monkeypatch.setattr(source, "SCAN_COST", 100)
    body = {"aggregate_by": {"s": ["Sum", "n"]}, "group_by": ["label"]}
    compare(store, [body])
    paths, read, _ = taken(store, body)
    assert paths == ["group-index"] and sorted(read) == ["7", "8"]


def test_too_many_values_without_a_whole_entry_are_left_to_the_scan(store):
    for expr in FILTERS[:3]:
        body = COUNT | {"group_by": ["titles"]} | ({"filters": expr} if expr else {})
        compare(store, [body])
        assert taken(store, body)[0] == ["scan"]


def test_an_or_is_evaluated_once_for_a_facet(store):
    bodies = [
        COUNT | {"group_by": ["kind"], "filters": ALLOWED},
        COUNT | {"group_by": ["kind", "label"], "filters": ["And", [["n", "Gt", 3], ALLOWED]]},
        {"aggregate_by": {"d": ["CountDistinct", "kind"]}, "filters": ALLOWED},
    ]
    compare(store, bodies)
    for body in (bodies[0], bodies[2]):
        paths, read, ran = taken(store, body)
        assert paths in (["group-index"], ["count-index"]) and not read
        assert not [sql for sql in ran if "EXISTS(" in sql and "ordered AS v0" in sql]


def test_a_count_under_many_wide_ranges_reads_no_keys(store, monkeypatch):
    wide = ["Or", [["n", "Gte", number] for number in range(60)]]
    keys = []
    original = ordered.Reader.keys

    def spy(self, *args):
        keys.append(args)
        return original(self, *args)

    monkeypatch.setattr(ordered.Reader, "keys", spy)
    for part in (COUNT, COUNT | {"group_by": ["kind"]}, COUNT | {"filters": ["And", [wide]]}):
        body = {"filters": wide} | part
        compare(store, [body])
    assert len(keys) <= 3
    narrow = ["Or", [["n", "Gte", SIZE - 1 - number] for number in range(100)]]
    compare(store, [COUNT | {"filters": narrow}])
    keys.clear()
    assert taken(store, COUNT | {"filters": narrow})[0] == ["count-index"]
    assert len(keys) >= 100


def test_rows_under_a_narrow_condition_are_still_looked_up(store):
    wide = ["Or", [["n", "Gte", number] for number in range(60)]]
    body = {"rank_by": ["n", "asc"], "limit": 5, "filters": ["And", [["n", "Eq", 7], wide]]}
    compare(store, [body], scans=False)
    assert taken(store, body)[0] == ["candidates"]


def test_ranges_are_only_counted_as_far_as_needed(store):
    wide = ["Or", [["n", "Gte", number % 5] for number in range(300)]]
    _, _, ran = taken(store, COUNT | {"filters": wide})
    assert len([sql for sql in ran if "ordered" in sql]) < 40


def declined(store, expr):
    """Whether a count and a count by groups leave a filter to a scan because its conditions overlap."""
    with store.transaction() as db:
        info = store.info(db, "ns")
        one = IndexedSource(store, db, info)
        counted = one._count_filtered(expr, info["schema"])
        grouped = one.count_groups(COUNT | {"group_by": ["kind"], "filters": expr}, info["schema"])
    return counted is None, grouped is None


def windows(count, step=1):
    """Return an Or of ranges of three values each."""
    starts = range(0, count * step, step)
    return ["Or", [["And", [["n", "Gte", start], ["n", "Lt", start + 3]]] for start in starts]]


@pytest.mark.parametrize("count", [5, 20, 60])
def test_a_count_under_narrow_windows_is_not_left_to_a_scan(store, count):
    """Both ends of a window are wide ranges, but the index reads only what is between them."""
    expr = windows(count, 6)
    compare(store, [COUNT | {"filters": expr}, COUNT | {"group_by": ["kind"], "filters": expr}])
    assert declined(store, expr) == (False, False)


def test_an_or_beside_a_condition_without_entries_is_not_left_to_a_scan(store):
    """The keys of its ranges are never read then, as each document is tested in the index."""
    wide = ["Or", [["n", "Gte", number] for number in range(60)]]
    expr = ["And", [["kind", "NotEq", "a"], wide]]
    compare(store, [COUNT | {"filters": expr}, COUNT | {"group_by": ["kind"], "filters": expr}])
    assert declined(store, expr) == (False, False)
    assert declined(store, wide) == (True, True)


def test_conditions_that_cannot_overlap_are_not_counted_first(store, monkeypatch):
    counted = []
    monkeypatch.setattr(counts, "_entries_of", lambda *args: counted.append(args) or 0)
    apart = ["Or", [["label", "Eq", f"v{number}"] for number in range(40)]]
    again = ["Or", [["label", "Eq", "x"]] * 40]
    for expr, expected in ((apart, 0), (again, 40)):
        with store.transaction() as db:
            info = store.info(db, "ns")
            one = IndexedSource(store, db, info)
            assert not counts.scan_is_less_work(one, expr, info["schema"], source.WALKED_PER_READ)
        assert len(counted) == expected
