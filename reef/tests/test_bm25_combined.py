"""Formulas of several BM25 parts, scored as arrays, against rank() and the exhaustive scan."""

import random
from itertools import product

import numpy as np
import pytest

from reef import ranking, text_index
from reef.config import index_settings
from reef.source import IndexedSource
from reef.store import Store

URL = "/v2/namespaces/docs"
SIZE = 400
WORDS = "coral corals cor kelp sand tide reef reefs".split()
SCHEMA = {
    "title": {"type": "string", "full_text_search": True},
    "text": {"type": "string", "full_text_search": {"k1": 0.7, "b": 0.3}},
    "words": {"type": "[]string", "full_text_search": {"tokenizer": "pre_tokenized_array"}},
    "kind": "string",
    "n": "int",
}
TITLE, TEXT = ["title", "BM25", "kelp coral tide"], ["text", "BM25", "coral reef reef absent"]
LISTED = ["words", "BM25", ["sand", "cor"]]
PREFIX = ["text", "BM25", "kelp co", {"last_as_prefix": True}]
FORMULAS = [
    ["Sum", [["Product", 2, TITLE], TEXT]],
    ["Sum", [TEXT, ["Product", 0.1, TITLE], ["Product", 3, LISTED]]],
    ["Sum", [["Product", 0.1, TITLE], ["Product", 0.1, TITLE], ["Product", 0.1, TITLE]]],
    ["Max", [TITLE, ["Product", TEXT, 1.7]]],
    ["Max", [["Sum", [TITLE, TEXT]], ["Product", 2, ["Max", [LISTED, TEXT]]], TITLE]],
    ["Product", 0.3, ["Sum", [TITLE, ["Product", 7, LISTED], TEXT]]],
    ["Product", 0, TITLE],
    ["Sum", [["title", "BM25", ""], TEXT]],
    ["Sum", [["title", "BM25", "absent"], ["Product", 2, ["text", "BM25", "nowhere"]]]],
    ["Sum", [PREFIX, ["Product", 2, ["title", "BM25", "kelp"]]]],
    ["Max", [PREFIX, ["title", "BM25", "ree", {"last_as_prefix": True}]]],
]
FILTERS = [
    None,
    ["kind", "Eq", "a"],
    ["kind", "NotEq", "a"],
    ["And", [["n", "Gt", 0], ["kind", "In", ["b", "c"]]]],
]
PAGES = [{"limit": 1}, {"limit": 9, "offset": 4}, {"limit": 1000}]


def rows_of():
    """Return documents with so few distinct texts that many scores are equal."""
    rng = random.Random(8)
    ids = rng.sample(range(5000), SIZE)
    return [
        {
            "id": key,
            "title": " ".join(rng.choices(WORDS, k=rng.randrange(3))),
            "text": " ".join(rng.choices(WORDS, k=rng.randrange(1, 5))),
            "words": rng.choices(WORDS, k=rng.randrange(3)),
            "kind": rng.choice("aabc"),
            "n": rng.randrange(5),
        }
        for key in ids
    ]


@pytest.fixture(params=["uint", "string"])
def docs(client, request, monkeypatch):
    """Write the documents under limits so low that the postings are read as arrays."""
    identity = int if request.param == "uint" else str
    rows = [row | {"id": identity(row["id"])} for row in rows_of()]
    body = {"schema": SCHEMA | {"id": request.param}, "upsert_rows": rows}
    assert client.post(URL, json=body).is_success
    monkeypatch.setattr(index_settings, "attribute_cap", 1)
    monkeypatch.setattr(index_settings, "posting_budget", 40)
    return client


def ask(client, body):
    """Return (status, result, plan) of a query."""
    response = client.post(f"{URL}/query", json=body)
    result = response.json()
    return response.status_code, result.get("rows", result), response.headers.get("x-reef-plan")


def scanned(client, monkeypatch, body):
    """Return (status, result) of the exhaustive scan."""
    with monkeypatch.context() as patch:
        patch.setenv("REEF_INDEX", "0")
        return ask(client, body)[:2]


@pytest.mark.parametrize("rank_by", FORMULAS, ids=str)
def test_a_formula_equals_the_scan(docs, monkeypatch, rank_by):
    for expr, page, tested in product(FILTERS, PAGES, (0, 1000)):
        monkeypatch.setattr(text_index, "MAX_TESTED_PAGE", tested)
        body = {"rank_by": rank_by} | page | ({"filters": expr} if expr else {})
        status, rows, plan = ask(docs, body)
        assert (status, rows) == scanned(docs, monkeypatch, body), body
        assert plan == "bm25-combined"


def test_only_the_page_is_ranked_document_by_document(docs, monkeypatch):
    ranked = []
    original = ranking._bm25

    def spy(rows, *args, **options):
        ranked.append(len(rows))
        return original(rows, *args, **options)

    monkeypatch.setattr(ranking, "_bm25", spy)
    for expr in FILTERS:
        ranked.clear()
        body = {"rank_by": FORMULAS[0], "limit": 5} | ({"filters": expr} if expr else {})
        status, rows, _ = ask(docs, body)
        assert (status, len(rows)) == (200, 5) and max(ranked) <= 5, expr


def test_the_plan_names_the_formula_whatever_the_number_of_postings(docs, monkeypatch):
    body = {"rank_by": FORMULAS[0], "limit": 5}
    few = {"rank_by": ["Sum", [TITLE, TEXT]], "limit": 5, "filters": ["n", "Eq", 99]}
    monkeypatch.setattr(index_settings, "posting_budget", 20_000)
    assert [ask(docs, one)[2] for one in (body, few)] == ["bm25-combined"] * 2
    grouped = {
        "rank_by": FORMULAS[0],
        "limit": {"total": 4, "per": {"attributes": ["kind"], "limit": 1}},
    }
    assert ask(docs, grouped)[2] == "bm25-combined"
    assert ask(docs, {"rank_by": TITLE, "limit": 5})[2] == "bm25-stream"
    monkeypatch.setattr(index_settings, "posting_budget", 40)
    monkeypatch.setattr(index_settings, "disabled", {"bm25-filter-composite"})
    status, rows, plan = ask(docs, body)
    assert plan == "scan" and (status, rows) == scanned(docs, monkeypatch, body)


@pytest.mark.parametrize(
    "rank_by",
    [
        ["Sum", [["Product", -1, TITLE], TEXT]],
        ["Sum", [["Product", 1.7e308, TITLE], ["Product", 1.7e308, TEXT]]],
        ["Sum", [["Product", 10**400, TITLE], TEXT]],
        ["Max", [TITLE, ["Product", 0, ["Product", 1.7e308, ["Product", 1e10, TEXT]]]]],
    ],
    ids=str,
)
def test_errors_are_those_of_the_scan(docs, monkeypatch, rank_by):
    for expr in FILTERS:
        body = {"rank_by": rank_by, "limit": 5} | ({"filters": expr} if expr else {})
        assert ask(docs, body)[:2] == scanned(docs, monkeypatch, body)


def test_a_namespace_without_documents_has_an_empty_page(docs, monkeypatch):
    assert docs.post(URL, json={"delete_by_filter": ["id", "NotEq", None]}).is_success
    for rank_by in FORMULAS:
        body = {"rank_by": rank_by, "limit": 5}
        assert ask(docs, body)[:2] == scanned(docs, monkeypatch, body) == (200, [])


def random_formula(rng, leaves, depth=0):
    """Return a formula of up to three levels over the leaves."""
    kind = (
        rng.choice(["leaf", "Sum", "Max", "Product"]) if depth else rng.choice(["Sum", "Max", "Product"])
    )
    if kind == "leaf" or depth == 3:
        return rng.choice(leaves)
    if kind == "Product":
        pair = [
            rng.choice([0, 1, 3, 0.1, 1e-300, 1.1, 12345.678]),
            random_formula(rng, leaves, depth + 1),
        ]
        return ["Product", *(pair if rng.random() < 0.5 else pair[::-1])]
    return [kind, [random_formula(rng, leaves, depth + 1) for _ in range(rng.randint(1, 4))]]


def test_array_scores_equal_those_of_rank_bit_for_bit(tmp_path, monkeypatch):
    store = Store(tmp_path / "x.db")
    with store.transaction(write=True) as db:
        store.write(db, "docs", {"schema": SCHEMA | {"id": "uint"}, "upsert_rows": rows_of()})
    rng = random.Random(3)
    compared = 0
    monkeypatch.setattr(text_index.bulk, "PAGE", 60)
    with store.transaction() as db:
        info = store.info(db, "docs")
        source, schema = IndexedSource(store, db, info), info["schema"]
        for _ in range(150):
            expr = random_formula(rng, [TITLE, TEXT, LISTED, PREFIX, ["title", "BM25", "reef"]])
            words = text_index._words(text_index._leaves(expr), schema)
            scored, _ = text_index._score_formula(source, expr, words, schema)
            corpus = text_index._corpus_of(source, words, schema)
            ids = sorted({key for stats in corpus.fields.values() for key in stats.documents})
            expected = ranking._score([{"id": key} for key in ids], expr, schema, corpus)
            found = dict.fromkeys(ids, 0.0)
            for slot in np.flatnonzero(scored.scores).tolist():
                assert found[int(scored.keys[slot])] == 0
                found[int(scored.keys[slot])] = float(scored.scores[slot])
            assert [found[key] for key in ids] == expected
            compared += sum(map(bool, expected))
    assert compared > 10_000
