"""Sorts and counts under a phrase filter test documents in the order of the page, like the scan."""

import random

import pytest

from reef import filters, source, text
from reef.config import index_settings
from reef.source import IndexedSource
from tests.test_bm25_filtered import URL, ask, scanned

WORDS = ["walrus", "is", "lazy", "the", "kelp"]
PHRASE = ["text", "ContainsTokenSequence", "walrus is lazy"]
SCHEMA = {
    "text": {"type": "string", "full_text_search": True},
    "stemmed": {"type": "string", "full_text_search": {"stemming": True, "remove_stopwords": True}},
    "parts": {"type": "[]string", "full_text_search": True},
    "kind": "string",
    "n": "int",
    "m": "float",
}
SIZE = 400


@pytest.fixture(params=["uint", "string"])
def docs(client, request):
    rng = random.Random(9)
    rows = []
    for number in range(SIZE):
        row = {
            "id": number if request.param == "uint" else str(number),
            "text": " ".join(rng.choices(WORDS, k=9)),
            "stemmed": " ".join(rng.choices(WORDS, k=9)),
            "parts": [" ".join(rng.choices(WORDS, k=3)) for _ in range(3)],
            "kind": rng.choice("ab"),
            "n": rng.randrange(5),
            "m": rng.random(),
        }
        rows.append({name: value for name, value in row.items() if name == "id" or rng.random() < 0.9})
    body = {"schema": SCHEMA | {"id": request.param}, "upsert_rows": rows}
    assert client.post(URL, json=body).is_success
    return client


@pytest.fixture
def tested(monkeypatch):
    """Return the keys whose documents were tested in the order of a sort."""
    keys = []
    matching = IndexedSource._matching_documents

    def spy(self, some, *args):
        keys.extend(some)
        return matching(self, some, *args)

    monkeypatch.setattr(IndexedSource, "_matching_documents", spy)
    return keys


FILTERS = [
    PHRASE,
    ["text", "ContainsTokenSequence", "lazy lazy lazy lazy lazy"],
    ["stemmed", "ContainsTokenSequence", "lazy walrus"],
    ["parts", "ContainsTokenSequence", "walrus is lazy"],
    ["Not", PHRASE],
    ["And", [PHRASE, ["kind", "NotEq", "a"], ["n", "Gte", 1]]],
    ["Or", [PHRASE, ["n", "Eq", 2]]],
]
SORTS = [
    ["id", "asc"],
    ["id", "desc"],
    ["n", "desc"],
    ["n", "asc"],
    [["n", "asc"], ["m", "desc"]],
]


@pytest.mark.parametrize("expr", FILTERS, ids=str)
def test_pages_equal_the_scan(docs, monkeypatch, expr):
    for share in (1, 8, 1000):
        monkeypatch.setattr(source, "TESTED_SHARE", share)
        for rank_by in SORTS:
            for page in ({"limit": 1}, {"limit": 5, "offset": 9}, {"limit": 90}):
                body = {"rank_by": rank_by, "filters": expr} | page
                assert ask(docs, body) == scanned(docs, monkeypatch, body), body
            limit = {"total": 6, "per": {"attributes": ["kind"], "limit": 3}}
            body = {"rank_by": rank_by, "filters": expr, "limit": limit}
            assert ask(docs, body) == scanned(docs, monkeypatch, body), body
    for body in ({"aggregate_by": {"n": ["Count"]}}, {"rank_by": ["text", "BM25", "kelp"], "limit": 9}):
        assert _answer(docs, body | {"filters": expr}) == _scan(docs, monkeypatch, body, expr)


def _answer(docs, body):
    return docs.post(f"{URL}/query", json=body).json() | {"performance": None}


def _scan(docs, monkeypatch, body, expr):
    with monkeypatch.context() as patch:
        patch.setenv("REEF_INDEX", "0")
        return _answer(docs, body | {"filters": expr})


def test_a_page_reads_the_first_documents_only(docs, tested):
    for rank_by in SORTS:
        tested.clear()
        body = {"rank_by": rank_by, "filters": ["Not", PHRASE], "limit": 5}
        response = docs.post(f"{URL}/query", json=body)
        assert response.headers["x-reef-plan"] == "ordered-walk"
        assert 5 <= len(tested) <= source.MIN_TESTED


def test_a_phrase_that_few_documents_have_is_not_tested_on_most(docs, monkeypatch, tested):
    nothing = ["Not", ["Or", [["n", "NotEq", None], ["Not", PHRASE], ["n", "Eq", None]]]]
    body = {"rank_by": ["id", "asc"], "filters": nothing, "limit": 5}
    assert ask(docs, body) == scanned(docs, monkeypatch, body)
    assert len(tested) <= SIZE // source.TESTED_SHARE * source.PER_GROWTH


def test_tested_documents_do_not_count_towards_the_memory_of_the_query(docs, monkeypatch, tested):
    body = {"rank_by": ["id", "asc"], "filters": FILTERS[1], "limit": 5}
    monkeypatch.setattr(source, "SIZE_BATCH", 4)
    monkeypatch.setattr(source, "TESTED_MOST", 1)
    expected = ask(docs, body)
    tested.clear()
    monkeypatch.setenv(source.MEMORY_VARIABLE, "5000")
    assert ask(docs, body) == expected and expected[0] == 200
    assert len(tested) > 100
    monkeypatch.setenv(source.MEMORY_VARIABLE, "500")
    assert ask(docs, body)[0] == 503


ANALYZERS = [
    {},
    {"tokenizer": "word_v3", "case_sensitive": True},
    {"tokenizer": "word_v0"},
    {"tokenizer": "word_v2", "ascii_folding": True},
    {"tokenizer": "whitespace"},
    {"tokenizer": "whitespace", "max_token_length": 5},
    {"max_token_length": 4},
    {"ascii_folding": True, "max_token_length": 6},
    {"remove_stopwords": True},
    {"stemming": True},
]
PIECES = [
    *(
        "a",
        "A",
        "is",
        "the",
        "lazy",
        "LAZY",
        "Lazy",
        "lazier",
        "walrus",
        "x1",
        "1",
        "9.5",
        "don't",
        "a_b",
    ),
    *(
        "é",
        "É",
        "café",
        "İ",
        "\u212a",
        "Σ",
        "ΟΔΟΣ",
        "ß",
        "ſ",
        "珊",
        "🐠",
        "\u0600",
        "\u0301",
        "\u200d",
        "\u00ad",
    ),
    *(
        " ",
        " ",
        " ",
        "  ",
        "\n",
        "\t",
        "\u00a0",
        "\x1c",
        "\x85",
        ".",
        ",",
        "-",
        "--------",
        "'",
        '"',
        ":",
        "_",
    ),
    *("abcdefgh", "a.b.c.d.e.f", "\ue000"),
]


@pytest.mark.parametrize("config", ANALYZERS, ids=str)
def test_the_quick_test_rules_out_no_text_with_the_phrase(config):
    rng = random.Random(str(config))
    matched = refused = 0
    for _ in range(12_000):
        value = "".join(rng.choices(PIECES, k=rng.randint(1, 12)))
        tokens = text.tokenize(value, config)
        if not tokens:
            continue
        start = rng.randrange(len(tokens))
        words = tokens[start : start + rng.randint(1, 3)]
        assert filters._phrase_possible(words, config)(value), (value, words)
        matched += 1
        others = [*rng.choices(tokens, k=2)]
        refused += not filters._phrase_possible(others, config)(value)
    assert matched > 5000
    assert refused or config.get("stemming") or config.get("remove_stopwords")


def test_the_quick_test_can_be_switched_off(monkeypatch):
    assert not filters._phrase_possible(["kelp"], {})("coral")
    monkeypatch.setattr(index_settings, "disabled", {"phrase-prefilter"})
    assert filters._phrase_possible(["kelp"], {})("coral")
