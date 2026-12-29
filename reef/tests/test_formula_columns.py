"""Formulas over attributes, distances and sparse vectors are ranked from the index like the scan."""

import random
from itertools import product

import numpy as np
import pytest

from reef import plan, text_index
from reef.config import index_settings
from reef.ranking import Inexact, Numbers, _score, formula_scores
from tests.test_bm25_filtered import URL, ask, scanned, scans

SCANS = scans
TEXT = ["text", "BM25", "kelp coral"]
SPARSE = ["sparse", "SparseKNN", {"a": 1, "b": 0.25, "missing": 3}]
SCHEMA = {
    "text": {"type": "string", "full_text_search": True, "glob": True},
    "sparse": {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}},
    "kind": "string",
    "u": "uint",
    "n": "int",
    "x": "float",
    "day": "datetime",
    "hidden": {"type": "uint", "filterable": False},
}
SIZE = 240


def saturate(value, **options):
    return ["Saturate", value, {"midpoint": 3} | options]


def near(field, origin, midpoint=2, **options):
    return ["Decay", ["Dist", ["Attribute", field], origin], {"midpoint": midpoint} | options]


FORMULAS = [
    ["Sum", [TEXT, saturate(["Attribute", "u"])]],
    ["Sum", [TEXT, ["Attribute", "u"]]],
    ["Sum", [["Attribute", "u"], TEXT, ["Attribute", "u"], ["Product", 0.1, TEXT]]],
    ["Sum", [TEXT, ["Product", 0.01, ["Attribute", "u"]], ["kind", "Eq", "b"]]],
    ["Max", [TEXT, ["Product", ["Attribute", "u"], 0.5]]],
    ["Sum", [TEXT, ["Max", [0, ["Attribute", "n"]]]]],
    ["Sum", [["Max", [0, ["Attribute", "n"], ["Attribute", "x"]]], ["Attribute", "u"], 0.1, 0.2]],
    ["Product", 2, ["Sum", [TEXT, saturate(["Attribute", "x"], exponent=0.5)]]],
    ["Sum", [TEXT, near("x", 1.5)]],
    ["Sum", [TEXT, near("n", -1), near("u", 2, exponent=3)]],
    ["Sum", [TEXT, near("day", "2024-01-20", "7d")]],
    ["Sum", [TEXT, ["Product", 0.001, ["Dist", ["Attribute", "x"], 2]]]],
    ["Sum", [TEXT, saturate(["Dist", ["Max", [0, ["Attribute", "n"]]], 1])]],
    ["Sum", [SPARSE, TEXT]],
    ["Max", [["Product", 3, SPARSE], TEXT, saturate(["Attribute", "u"])]],
    ["Product", 2, SPARSE],
    ["Sum", [SPARSE, ["Attribute", "u"]]],
    ["Sum", [SPARSE, ["Product", 0.5, ["kind", "NotEq", "a"]]]],
    ["Sum", [["sparse", "SparseKNN", {}], TEXT]],
    saturate(TEXT),
    ["Decay", TEXT, {"midpoint": 1}],
    ["Decay", SPARSE, {"midpoint": 1}],
    saturate(["Sum", [TEXT, SPARSE, 1]]),
    ["Sum", [TEXT, 1]],
    ["Attribute", "u"],
    ["Attribute", "id"],
    ["Dist", ["Attribute", "x"], 1],
    ["Dist", ["Attribute", "day"], "1999-12-31"],
]
SCANNED = [
    ["Sum", [TEXT, ["Attribute", "hidden"]]],
    ["Sum", [TEXT, ["Attribute", "u"], ["text", "Glob", "*sand"]]],
    ["Sum", [TEXT, ["Attribute", "u"], ["text", "ContainsTokenSequence", "coral kelp"]]],
]
INVALID = [
    ["Attribute", "n"],
    ["Attribute", "day"],
    ["Attribute", "nope"],
    ["Attribute", 3],
    ["Product", -1, ["Attribute", "u"]],
    ["Product", ["Attribute", "u"], ["Attribute", "u"]],
    ["Dist", ["Attribute", "x"], "2024-01-01"],
    ["Dist", ["Attribute", "day"], 3],
    ["Saturate", ["Attribute", "u"], {"midpoint": 0}],
    ["Saturate", ["Attribute", "u"], {}],
    ["Saturate", ["Attribute", "u"]],
    ["Decay", ["Attribute", "u"], 3],
    ["sparse", "SparseKNN", [1]],
    ["sparse", "SparseKNN", {"a": "1"}],
    ["text", "SparseKNN", {"a": 1}],
    ["Sum", []],
    ["Max", [None]],
]
FILTERS = [
    None,
    ["Not", ["kind", "Eq", "a"]],
    ["And", [["u", "Gte", 1], ["text", "Glob", "*kelp*"]]],
    ["u", "Eq", 2],
]
PAGES = [{"limit": 1}, {"limit": 7, "offset": 5}, {"limit": 1000}]


def rows_of(rng, ids):
    """Return documents that lack attributes, texts and vectors here and there, with few values."""
    rows = []
    for number in ids:
        row = {
            "id": number,
            "text": " ".join(rng.choices(["kelp", "coral", "sand"], k=rng.randint(1, 4))),
            "sparse": {name: rng.choice([1, 0.5, -1]) for name in rng.sample("abc", rng.randint(0, 3))},
            "kind": rng.choice("abc"),
            "u": rng.choice([0, 1, 2, 3, 10]),
            "n": rng.choice([-3, -1, 0, 1, 4]),
            "x": rng.choice([-0.0, 0.1, 0.3, 1 / 3, 2.5, 1e-9]),
            "day": f"2024-01-{rng.randint(1, 31):02}",
            "hidden": rng.randrange(3),
        }
        rows.append({name: value for name, value in row.items() if name == "id" or rng.random() < 0.8})
    return rows


@pytest.fixture
def docs(client, monkeypatch):
    rng = random.Random(5)
    body = {"schema": SCHEMA | {"id": "uint"}, "upsert_rows": rows_of(rng, range(SIZE))}
    assert client.post(URL, json=body).is_success
    assert client.post(URL, json={"deletes": [*range(0, SIZE, 7)]}).is_success
    assert client.post(URL, json={"upsert_rows": rows_of(rng, range(0, SIZE, 21))}).is_success
    monkeypatch.setattr(index_settings, "attribute_cap", 1)
    return client


@pytest.mark.parametrize("rank_by", FORMULAS, ids=str)
def test_formulas_equal_the_scan_without_reading_every_document(docs, monkeypatch, scans, rank_by):
    for expr, page in product(FILTERS, PAGES):
        body = {"rank_by": rank_by, "include_attributes": ["u", "kind"]} | page
        body |= {"filters": expr} if expr else {}
        assert ask(docs, body) == scanned(docs, monkeypatch, body), body
    limit = {"total": 5, "per": {"attributes": ["kind"], "limit": 1}}
    grouped = {"rank_by": rank_by, "limit": limit}
    assert ask(docs, grouped) == scanned(docs, monkeypatch, grouped)
    assert not scans


@pytest.mark.parametrize("rank_by", SCANNED, ids=str)
def test_what_the_index_does_not_hold_is_scanned(docs, monkeypatch, scans, rank_by):
    body = {"rank_by": rank_by, "limit": 9}
    assert ask(docs, body) == scanned(docs, monkeypatch, body) and len(scans) == 1


@pytest.mark.parametrize("clause", INVALID, ids=str)
def test_invalid_formulas_fail_as_the_scan_does(docs, monkeypatch, clause):
    for rank_by in (["Sum", [TEXT, clause]], ["Sum", [["Attribute", "u"], clause]], clause):
        body = {"rank_by": rank_by, "limit": 9}
        expected = scanned(docs, monkeypatch, body)
        assert expected[0] == 400 and ask(docs, body) == expected


def test_only_the_page_is_read(docs, monkeypatch):
    read = []
    body_of = text_index.bodies.read
    monkeypatch.setattr(text_index.bodies, "read", lambda *args: read.append(1) or body_of(*args))
    for rank_by, path in ((FORMULAS[0], "bm25-combined"), (FORMULAS[15], "formula-index")):
        read.clear()
        response = docs.post(f"{URL}/query", json={"rank_by": rank_by, "limit": 4})
        assert response.headers["x-reef-plan"] == path in plan.PATHS
        assert len(read) <= 4


def test_large_integers_are_added_as_the_scan_adds_them(client, monkeypatch, scans):
    values = [2**53 + 1, 2**53, 2**63 - 1, 2**64 - 1, 2**63 + 1025, 7, 1]
    rows = [{"id": number, "u": value, "text": "kelp"} for number, value in enumerate(values)]
    assert client.post(URL, json={"schema": SCHEMA | {"id": "uint"}, "upsert_rows": rows}).is_success
    exact = [saturate(["Attribute", "u"], midpoint=1e19), ["Product", 0.3, ["Attribute", "u"]]]
    for rank_by in (["Attribute", "u"], *exact, near("u", 2**53, 1e18)):
        body = {"rank_by": rank_by, "limit": 9}
        assert ask(client, body) == scanned(client, monkeypatch, body) and not scans
    for op in ("Sum", "Max"):
        body = {"rank_by": [op, [["Attribute", "u"], ["Attribute", "u"], TEXT]], "limit": 9}
        assert ask(client, body) == scanned(client, monkeypatch, body)
    assert len(scans) == 2


def test_an_unusable_sparse_index_leaves_the_formula_to_the_scan(docs, monkeypatch, scans):
    body = {"rank_by": ["Sum", [SPARSE, TEXT]], "limit": 9}
    expected = scanned(docs, monkeypatch, body)
    for switch in ("sparse-index", "formula-columns", "bm25-filter-composite"):
        monkeypatch.setattr(index_settings, "disabled", {switch})
        scans.clear()
        assert ask(docs, body) == expected and len(scans) == 1


FIELDS = {"u": "uint", "n": "int", "x": "float"}


def some_expression(rng, depth=0):
    kind = rng.choice(["Attribute", "number", "Sum", "Sum", "Max", "Product", "Dist", "curve"])
    if depth == 3 and kind != "number":
        kind = "Attribute"
    if kind == "Attribute":
        return ["Attribute", rng.choice([*FIELDS])]
    if kind == "number":
        return rng.choice([0, 0.1, 3, 1e16, 0.7])
    if kind == "curve":
        options = {"midpoint": rng.choice([0.1, 7]), "exponent": rng.choice([0.3, 1, 200])}
        return [rng.choice(["Saturate", "Decay"]), some_expression(rng, depth + 1), options]
    if kind == "Product":
        pair = [rng.choice([0, 2, 0.1, 1e-3]), some_expression(rng, depth + 1)]
        return ["Product", *rng.sample(pair, 2)]
    if kind == "Dist":
        return ["Dist", ["Max", [0, some_expression(rng, depth + 1)]], rng.choice([1, 0.3])]
    return [kind, [some_expression(rng, depth + 1) for _ in range(rng.randint(1, 5))]]


def test_array_scores_equal_those_of_score_bit_for_bit():
    rng = random.Random(11)
    values = {
        "u": [None, 0, 1, 3, 10**15, 2**49 + 1, 2**64 - 1],
        "n": [None, 0, 1, -1, -(10**15) - 1, 7],
        "x": [None, 0.0, -0.0, 0.1, -0.3, 1e16, 1e-16, 1 / 3],
    }
    compared = refused = 0
    for _ in range(3000):
        rows = [{name: rng.choice(found) for name, found in values.items()} for _ in range(12)]
        expr = ["Max", [0, some_expression(rng)]]

        def column(leaf, rows=rows):
            name = leaf[-1] if leaf[0] == "Attribute" else leaf[1][1]
            numbers = [row[name] if row[name] is not None else 0 for row in rows]
            found = np.array(numbers, dtype=np.float64)
            if leaf[0] == "Dist":
                return Numbers(np.abs(found - leaf[2]))
            return Numbers(found, np.array([type(number) is int for number in numbers]))

        try:
            found = formula_scores(expr, len(rows), column).tolist()
        except Inexact:
            refused += 1
            continue
        assert found == [float(score) for score in _score(rows, expr, FIELDS, rows)], (expr, rows)
        compared += 1
    assert compared > 1000 < 3000 - refused + 1
