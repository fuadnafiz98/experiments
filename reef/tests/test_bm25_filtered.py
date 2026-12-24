"""Text ranking with filters, prefixes and score formulas from the postings, against the scan."""

import random
from itertools import product

import pytest

from reef import filters, ranking, text_index
from reef.config import index_settings
from reef.source import IndexedSource

URL = "/v2/namespaces/docs"
SIZE = 260
WORDS = ["coral", "corals", "cor", "kelp", "sand", "café", "running"]
SCHEMA = {
    "text": {"type": "string", "full_text_search": True, "glob": True, "fuzzy": True},
    "stemmed": {"type": "string", "full_text_search": {"stemming": True, "ascii_folding": True}},
    "words": {"type": "[]string", "full_text_search": {"tokenizer": "pre_tokenized_array"}},
    "kind": "string",
    "n": "int",
    "day": "datetime",
}
IDS = {"uint": lambda n: 2**64 - 1 - n if n % 2 else n, "string": str}
LEAF = ["text", "BM25", "coral kelp"]
PAGES = [{"limit": 1}, {"limit": 7, "offset": 5}, {"limit": 100, "offset": 100}, {"limit": 2000}]
# Filters that match many documents and are neither an Eq nor an In.
EXACT = {
    "negated": ["Not", ["kind", "Eq", "a"]],
    "not in": ["kind", "NotIn", ["a", "none"]],
    "range": ["And", [["kind", "In", ["a", "b"]], ["day", "Gte", "2024-01-15"]]],
    "or": ["Or", [["kind", "Eq", "a"], ["n", "Lt", 2]]],
    "words": ["And", [["kind", "NotEq", "c"], ["text", "ContainsAnyToken", "sand kelp"]]],
    "everything": ["n", "Gte", 0],
    "few": ["And", [["kind", "In", ["a", "b", "c"]], ["n", "Eq", 9]]],
    "two": ["And", [["kind", "In", ["a", "b", "c"]], ["n", "Eq", 77]]],
}
RESIDUAL = {
    "glob": ["And", [["kind", "NotEq", "a"], ["text", "Glob", "*sand"]]],
    "glob that matches nothing": ["And", [["n", "Gte", 0], ["text", "Glob", "nothing*"]]],
    "phrase": ["And", [["n", "Gte", 0], ["text", "ContainsTokenSequence", "coral kelp"]]],
}
# Every route of a filtered leaf: the values of (filter_budget, MAX_TESTED_PAGE, READ_PER_TEST).
ROUTES = {
    "test in rank order": (20_000, 10_000, 4),
    "give up testing, read": (3, 10_000, 1000),
    "give up testing, test all": (3, 10_000, 0),
    "read first": (20_000, 0, 1000),
}


def rows_of(kind):
    """Few distinct texts, so many scores are equal."""
    rng = random.Random(31)
    rows = []
    for number in range(SIZE):
        words = ["coral"] * rng.choice([1, 1, 2]) + ["kelp"] * rng.choice([0, 1])
        words += rng.choices(WORDS[1:], k=rng.choice([0, 0, 1]))
        rng.shuffle(words)
        rows.append(
            {
                "id": IDS[kind](number),
                "text": " ".join(words) if number % 11 else "sand",
                "stemmed": " ".join(rng.choices(WORDS, k=2)),
                "words": rng.choices([*WORDS, "\U0010ffff", "\U0010ffffa", "\ud7ff", "\ue000"], k=2),
                "kind": rng.choice(["a", "a", "b", "c", None]),
                "n": 77 if number in (40, 80) else 9 if number % 40 == 1 else rng.randrange(4),
                "day": f"2024-01-{rng.randint(1, 31):02}",
            }
        )
    rng.shuffle(rows)
    return rows


@pytest.fixture(params=IDS)
def docs(client, request, monkeypatch):
    """Every planner that answered before gives up here."""
    body = {"schema": SCHEMA | {"id": request.param}, "upsert_rows": rows_of(request.param)}
    response = client.post(URL, json=body)
    assert response.is_success, response.text
    monkeypatch.setattr(index_settings, "attribute_cap", 1)
    monkeypatch.setattr(index_settings, "posting_budget", 40)
    return client


@pytest.fixture
def text_docs(client, monkeypatch):
    assert client.post(URL, json={"schema": SCHEMA, "upsert_rows": rows_of("uint")}).is_success
    monkeypatch.setattr(index_settings, "attribute_cap", 1)
    monkeypatch.setattr(index_settings, "posting_budget", 40)
    return client


def ask(client, body):
    """(status, rows or error, bytes queried, documents examined) of a query."""
    response = client.post(f"{URL}/query", json=body)
    answer = response.json()
    if response.status_code != 200:
        return response.status_code, answer
    accounts = answer["billing"]["billable_logical_bytes_queried"]
    return 200, answer["rows"], accounts, answer["performance"]["exhaustive_search_count"]


def scanned(client, monkeypatch, body):
    """What the scan answers."""
    with monkeypatch.context() as patch:
        patch.setenv("REEF_INDEX", "0")
        return ask(client, body)


@pytest.fixture
def scans(monkeypatch):
    """The query parts for which every document was read through the index."""
    seen = []
    scan = IndexedSource.scan

    def spy(self, part, schema):
        seen.append(part)
        return scan(self, part, schema)

    monkeypatch.setattr(IndexedSource, "scan", spy)
    return seen


@pytest.mark.parametrize("route", ROUTES)
def test_a_filtered_leaf_equals_the_scan(docs, monkeypatch, scans, route):
    budget, tested, read = ROUTES[route]
    cases = [*product((EXACT | RESIDUAL).values(), PAGES)]
    leaves = [LEAF, ["text", "BM25", "coral"], ["text", "BM25", "sand absent coral coral"]]
    bodies = [
        {"rank_by": leaves[number % 3], "filters": expr} | page
        for number, (expr, page) in enumerate(cases)
    ]
    expected = [scanned(docs, monkeypatch, body) for body in bodies]
    assert any(len(rows) == 100 for _, rows, *_ in expected)
    monkeypatch.setattr(index_settings, "filter_budget", budget)
    monkeypatch.setattr(text_index, "MAX_TESTED_PAGE", tested)
    monkeypatch.setattr(text_index, "READ_PER_TEST", read)
    for size in (3, 256):
        monkeypatch.setattr(text_index, "MIN_TESTED_KEYS", size)
        # Rows, billed bytes and examined documents.
        assert [ask(docs, body) for body in bodies] == expected
    assert not scans


def test_an_exact_predicate_leaves_nothing_for_the_engine_to_drop(text_docs, monkeypatch):
    fetched = []
    fetch = IndexedSource.fetch

    def spy(self, keys, unread=None):
        fetched.append(list(keys))
        return fetch(self, keys, unread)

    monkeypatch.setattr(IndexedSource, "fetch", spy)
    for expr in EXACT.values():
        fetched.clear()
        _, rows, *_ = ask(text_docs, {"rank_by": LEAF, "limit": 30, "filters": expr})
        assert fetched[0] == [str(row["id"]) for row in rows]


def test_only_the_best_ranked_documents_are_read_for_what_the_index_cannot_answer(
    text_docs, monkeypatch
):
    read = []
    body = IndexedSource._body

    def spy(self, key):
        read.append(key)
        return body(self, key)

    monkeypatch.setattr(IndexedSource, "_body", spy)
    monkeypatch.setattr(text_index, "MIN_TESTED_KEYS", 8)
    expr = ["And", [["n", "Gte", 0], ["text", "Glob", "*coral*"]]]
    status, rows, *_ = ask(text_docs, {"rank_by": LEAF, "limit": 5, "filters": expr})
    assert (status, len(rows)) == (200, 5) and len(read) <= 16


def test_a_rare_word_keeps_its_postings_and_its_billing(text_docs, scans):
    row = {"id": 1000, "text": "anemone", "kind": "b"}
    assert text_docs.post(URL, json={"upsert_rows": [row]}).is_success
    for expr in (EXACT["negated"], EXACT["range"], RESIDUAL["glob"]):
        body = {"rank_by": ["text", "BM25", "anemone"], "limit": 5, "filters": expr}
        assert ask(text_docs, body)[3] == 1
    assert not scans


COMBINED = [
    ["Sum", [LEAF, ["Product", 2, ["words", "BM25", ["coral", "sand"]]]]],
    ["Max", [LEAF, ["stemmed", "BM25", "running cafe"]]],
    ["Product", 0.5, LEAF],
    ["Product", 0, LEAF],
]
PREFIXED = [
    # A whole word, the start of several, of none, and a word that the text must also hold.
    ["text", "BM25", "coral", {"last_as_prefix": True}],
    ["text", "BM25", "cor", {"last_as_prefix": True}],
    ["text", "BM25", "nothing", {"last_as_prefix": True}],
    ["text", "BM25", "coral coral", {"last_as_prefix": True}],
    ["text", "BM25", "kelp cor cor", {"last_as_prefix": True}],
    ["stemmed", "BM25", "running caf", {"last_as_prefix": True}],
    ["stemmed", "BM25", "corals", {"last_as_prefix": True}],
    ["words", "BM25", ["coral", "\U0010ffff"], {"last_as_prefix": True}],
    ["words", "BM25", ["\ud7ff"], {"last_as_prefix": True}],
    ["words", "BM25", [""], {"last_as_prefix": True}],
    ["text", "BM25", "", {"last_as_prefix": True}],
    ["Sum", [LEAF, ["words", "BM25", ["co"], {"last_as_prefix": True}]]],
    ["Max", [["text", "BM25", "c", {"last_as_prefix": True}], ["text", "BM25", "kelp cor"]]],
]


@pytest.mark.parametrize("rank_by", COMBINED + PREFIXED, ids=str)
def test_combinations_and_prefixes_equal_the_scan(docs, monkeypatch, scans, rank_by):
    filtered = [None, EXACT["negated"], EXACT["few"], RESIDUAL["glob"]]
    for expr, page, read in product(filtered, PAGES[1:], (0, 1000)):
        monkeypatch.setattr(text_index, "READ_PER_TEST", read)
        body = {"rank_by": rank_by} | page | ({"filters": expr} if expr else {})
        expected = scanned(docs, monkeypatch, body)
        answer = ask(docs, body)
        # Text whose words are all dropped, or too few to matter, was always answered by postings.
        assert answer == expected if answer[3] == SIZE else answer[1] == expected[1]
    assert not scans


def test_a_prefix_is_billed_as_a_scan(text_docs):
    body = {"rank_by": ["text", "BM25", "cor", {"last_as_prefix": True}], "limit": 2}
    assert ask(text_docs, body)[3] == SIZE


DECAY = ["Decay", ["Dist", ["Attribute", "day"], "2024-01-20"], {"midpoint": "7d"}]
PHRASE = ["text", "ContainsTokenSequence", "coral kelp"]
FUZZY = ["text", "Fuzzy", "korals", {"max_edit_distance": [{"min_query_chars": 4, "distance": 1}]}]
FORMULAS = [
    ["Sum", [LEAF, ["Product", 2, DECAY]]],
    ["Sum", [LEAF, ["Product", ["kind", "Eq", "b"], 3]]],
    ["Sum", [["text", "BM25", "kelp cor", {"last_as_prefix": True}], ["Product", 3, PHRASE]]],
    ["Max", [["Product", 0.1, LEAF], ["Not", ["text", "ContainsAllTokens", "kelp coral"]]]],
    ["Sum", [LEAF, ["And", [["text", "ContainsAnyToken", "sand"], ["kind", "NotEq", "a"]]], FUZZY]],
    ["Sum", [["Saturate", LEAF, {"midpoint": 1}], ["Dist", ["words", "BM25", ["sand"]], 1]]],
    ["Sum", [LEAF, ["Or", [["text", "Glob", "*sand"], ["text", "ContainsAllTokens", "kelp"]]]]],
]


@pytest.fixture
def corpora(monkeypatch):
    """The types of what BM25 takes its statistics from: a list is of documents it has to analyse."""
    seen = set()
    bm25 = ranking._bm25

    def spy(rows, corpus, *args, **options):
        seen.add(type(corpus))
        return bm25(rows, corpus, *args, **options)

    monkeypatch.setattr(ranking, "_bm25", spy)
    return seen


@pytest.mark.parametrize("rank_by", FORMULAS, ids=str)
def test_formulas_take_their_statistics_from_the_postings(docs, monkeypatch, scans, corpora, rank_by):
    bodies = [
        {"rank_by": rank_by} | page | ({"filters": expr} if expr else {})
        for expr, page in product([None, EXACT["range"], RESIDUAL["glob"]], PAGES[1:])
    ]
    expected = [scanned(docs, monkeypatch, body) for body in bodies]
    corpora.clear()
    assert [ask(docs, body) for body in bodies] == expected
    assert (len(scans), corpora) == (len(bodies), {ranking.BM25Corpus})


def test_other_rankings_that_read_every_document_do_too(text_docs, monkeypatch, scans, corpora):
    bodies = [
        {"rank_by": LEAF, "limit": 9, "filters": ["text", "Glob", "*sand"]},
        {"rank_by": LEAF, "limit": 9, "filters": ["Or", [["n", "Gt", 1], ["text", "Glob", "*sand"]]]},
        {"rank_by": LEAF, "limit": {"total": 9, "per": {"attributes": ["kind"], "limit": 2}}},
    ]
    expected = [scanned(text_docs, monkeypatch, body) for body in bodies]
    corpora.clear()
    # Too few rows to look for the page of the last one in the index.
    monkeypatch.setattr(index_settings, "filter_budget", 8)
    assert [ask(text_docs, body) for body in bodies] == expected
    assert (len(scans), corpora) == (3, {ranking.BM25Corpus})


def test_a_phrase_in_a_ranking_is_tested_only_where_its_words_occur(text_docs, monkeypatch):
    compiled = filters._compile_filter
    tested = []

    def spy(expr, *args, **options):
        test = compiled(expr, *args, **options)
        return lambda row, *rest: tested.append(row["id"]) or test(row, *rest)

    body = {"rank_by": ["Sum", [LEAF, PHRASE]], "limit": 9, "include_attributes": ["text"]}
    expected = scanned(text_docs, monkeypatch, body)
    monkeypatch.setattr(filters, "_compile_filter", spy)
    assert ask(text_docs, body) == expected
    having = {row["id"] for row in rows_of("uint") if {"coral", "kelp"} <= set(row["text"].split())}
    assert sorted(tested) == sorted(having)
    tested.clear()
    monkeypatch.setattr(index_settings, "disabled", {"rank-clause-candidates"})
    assert ask(text_docs, body) == expected
    assert len(tested) == SIZE


SWITCHED = {
    "bm25-filter": {"rank_by": LEAF, "filters": EXACT["negated"]},
    "bm25-filter-composite": {"rank_by": COMBINED[0]},
    "bm25-prefix": {"rank_by": PREFIXED[1]},
}


@pytest.mark.parametrize("name", SWITCHED)
def test_a_switched_off_path_is_not_taken(text_docs, monkeypatch, scans, corpora, name):
    body = SWITCHED[name] | {"limit": 6}
    expected = scanned(text_docs, monkeypatch, body)
    assert ask(text_docs, body) == expected and not scans
    monkeypatch.setattr(index_settings, "disabled", {name})
    assert ask(text_docs, body) == expected and len(scans) == 1
    # Without the statistics from the postings, the texts are analysed again.
    monkeypatch.setattr(index_settings, "disabled", {name, "bm25-formula-stats"})
    corpora.clear()
    assert ask(text_docs, body) == expected and corpora == {list}


def test_too_many_postings_are_left_to_the_scan(text_docs, monkeypatch, scans):
    bodies = [body | {"limit": 6} for body in SWITCHED.values()]
    expected = [scanned(text_docs, monkeypatch, body) for body in bodies]
    monkeypatch.setattr(text_index, "MAX_UNION_POSTINGS", 100)
    assert [ask(text_docs, body) for body in bodies] == expected
    assert len(scans) == 3


def test_an_in_is_answered_without_reading_its_keys_and_billed_as_before(text_docs, monkeypatch):
    body = {"rank_by": LEAF, "limit": 6, "offset": 2, "filters": ["kind", "In", ["a", "b"]]}
    expected = scanned(text_docs, monkeypatch, body)
    streams = []
    keys = text_index.scalar_equality_keys
    monkeypatch.setattr(
        text_index, "scalar_equality_keys", lambda *args: streams.append(args) or keys(*args)
    )
    answer = ask(text_docs, body)
    assert not streams and (answer[1], answer[3]) == (expected[1], 8)
    monkeypatch.setattr(index_settings, "disabled", {"bm25-filter"})
    assert ask(text_docs, body) == answer and streams


INVALID = [
    {"rank_by": LEAF, "limit": 0.5, "filters": EXACT["negated"]},
    {"rank_by": LEAF, "filters": EXACT["negated"]},
    {"rank_by": ["text", "BM25", "x", {"other": 1}], "limit": 1, "filters": EXACT["negated"]},
    {"rank_by": ["kind", "BM25", "x"], "limit": 1, "filters": EXACT["negated"]},
    {"rank_by": ["Product", -1, LEAF], "limit": 1, "filters": EXACT["negated"]},
    {"rank_by": ["Sum", [LEAF, ["text", "ContainsAnyToken", 5]]], "limit": 1},
    {"rank_by": ["Sum", [LEAF, ["Attribute", "n"]]], "limit": 1},
    {"rank_by": ["Sum", [LEAF, ["x", "BM25", "y"]]], "limit": 1},
    {"rank_by": LEAF, "limit": 1, "filters": ["n", "Near", 1]},
]


@pytest.mark.parametrize("body", INVALID, ids=str)
def test_invalid_requests_fail_as_the_scan_does(text_docs, monkeypatch, body):
    expected = scanned(text_docs, monkeypatch, body)
    assert expected[0] in (400, 422) and ask(text_docs, body) == expected
