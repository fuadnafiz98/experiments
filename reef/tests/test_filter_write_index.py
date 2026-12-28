"""Filter writes that find their documents through the index give the outcome of a full scan."""

import copy
import random

import numpy as np
import pytest
from conftest import verified

from reef import writes
from reef.store import FilterRows, Store

L2 = "euclidean_squared"
SCHEMA = {
    "vector": {"type": "[4]f32", "ann": True},
    "text": {"type": "string", "full_text_search": True, "filterable": True, "glob": True},
    "n": "int",
    "tags": "[]string",
    "long": "string",
}
WORDS = "red green blue teal plum".split()
FILTERS = [
    ["n", "Eq", 3],
    ["n", "Gte", 38],
    ["n", "Eq", None],
    ["n", "NotEq", 3],
    ["id", "In", [5, 6, 7, 999]],
    ["tags", "Contains", "blue"],
    ["tags", "ContainsAny", ["red", "none"]],
    ["And", [["n", "Lt", 6], ["tags", "NotContains", "red"]]],
    ["Or", [["n", "Eq", 1], ["tags", "Contains", "plum"]]],
    ["Not", ["n", "Gt", 2]],
    ["And", [["n", "Lt", 9], ["text", "Glob", "*ree*"]]],
    ["text", "ContainsTokenSequence", "red blue"],
    ["text", "ContainsAllTokens", "red blue"],
    ["long", "Eq", "y" * 3000],
    ["vector", "Eq", None],
    ["And", []],
    ["n", "Eq", 12345],
]


def documents(count):
    rng, numbers = random.Random(5), np.random.default_rng(5)
    return [
        {
            "id": key,
            "vector": numbers.normal(size=4).astype(np.float32).tolist(),
            "text": " ".join(rng.choices(WORDS, k=4)),
            "n": rng.choice([None, *range(40)]),
            "tags": rng.sample(WORDS, rng.randrange(3)),
            "long": "y" * rng.choice([10, 3000]),
        }
        for key in range(count)
    ]


def seeded(path, count=400):
    store = Store(path)
    created = {"schema": SCHEMA, "distance_metric": L2, "upsert_rows": documents(count)}
    store.submit("ns", created)
    return store


def outcome(store, body):
    try:
        answer = store.submit("ns", copy.deepcopy(body))
    except ValueError as error:
        return str(error)
    del answer["performance"]
    return answer


@pytest.fixture
def scans(monkeypatch):
    """The number of times that a filter write read every document."""
    seen, scan = [], FilterRows._scan

    def counted(self):
        seen.append(self.name)
        return scan(self)

    monkeypatch.setattr(FilterRows, "_scan", counted)
    return seen


@pytest.mark.parametrize("limit", [5, 1000])
@pytest.mark.parametrize("operation", ["delete_by_filter", "patch_by_filter"])
def test_each_filter_changes_what_a_scan_changes(tmp_path, monkeypatch, operation, limit):
    monkeypatch.setattr(writes, "FILTER_LIMITS", dict.fromkeys(writes.FILTER_LIMITS, limit))
    for number, expr in enumerate(FILTERS):
        found = []
        body = {operation: expr, f"{operation}_allow_partial": True, "return_affected_ids": True}
        if operation == "patch_by_filter":
            body[operation] = {"filters": expr, "patch": {"n": 77, "text": "green"}}
        for enabled in ("1", "0"):
            store = seeded(tmp_path / f"{number}-{enabled}.db", 120)
            monkeypatch.setenv("REEF_INDEX", enabled)
            answer = outcome(store, body)
            monkeypatch.setenv("REEF_INDEX", "1")
            found.append((answer, store.snapshot("ns")[1]))
            if enabled == "1":
                assert verified(store, "ns") == []
        assert found[0] == found[1], expr


@pytest.mark.parametrize("expr", [one for one in FILTERS if one not in (["n", "NotEq", 3], ["And", []])])
def test_a_selective_filter_reads_only_the_documents_it_can_match(tmp_path, scans, expr):
    store = seeded(tmp_path / "x.db")
    outcome(store, {"patch_by_filter": {"filters": expr, "patch": {"n": 1}}})
    assert bool(scans) == (expr[0] == "long")


def test_a_filter_that_matches_most_documents_scans_them(tmp_path, scans):
    store = seeded(tmp_path / "x.db")
    assert outcome(store, {"delete_by_filter": ["n", "Gte", 0]})["rows_deleted"] > 300
    assert scans


def test_both_filters_of_one_request_use_the_index(tmp_path, scans):
    store = seeded(tmp_path / "x.db")
    answer = outcome(
        store,
        {
            "delete_by_filter": ["n", "Eq", 3],
            "patch_by_filter": {"filters": ["n", "Lt", 5], "patch": {"text": "blue"}},
        },
    )
    assert answer["rows_deleted"] > 0 and answer["rows_patched"] > 0
    assert not scans and verified(store, "ns") == []


@pytest.mark.parametrize(
    "change", [{"n": {"type": "int", "filterable": True}, "new": "int"}, {"text": {"glob": False}}]
)
def test_a_request_that_changes_the_schema_scans(tmp_path, scans, change):
    store = seeded(tmp_path / "x.db")
    schema = {
        name: ({"type": "string"} if name == "text" else {}) | spec if isinstance(spec, dict) else spec
        for name, spec in change.items()
    }
    answer = outcome(store, {"schema": schema, "delete_by_filter": ["n", "Eq", 3]})
    assert answer["rows_deleted"] > 0 and scans


def test_a_filter_that_fails_for_a_document_still_fails(tmp_path, monkeypatch):
    answers = []
    for enabled in ("1", "0"):
        store = Store(tmp_path / f"{enabled}.db")
        rows = [{"id": key, "n": 1, "text": "a"} for key in range(30)]
        store.submit("ns", {"upsert_rows": rows})
        monkeypatch.setenv("REEF_INDEX", enabled)
        for expr in (["text", "Gt", 5], ["none", "Eq", 1], ["n", "Contains", 1], ["n", "Eq", "x"]):
            answers.append(outcome(store, {"delete_by_filter": expr}))
        monkeypatch.setenv("REEF_INDEX", "1")
    assert answers[:4] == answers[4:]
