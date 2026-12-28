"""Answers of IGlob, of the last word as a prefix, and of Dist from a date, from index and scan alike."""

import pytest

from reef.filters import compile_filter
from reef.highlight import _token_matcher
from reef.ranking import rank
from reef.text import tokenize_query

STOPPED = {"stemming": True, "remove_stopwords": True}
TEXTS = ["reef", "reefs and algae", "reefers", "the reef", "theme park", "algae", "", None]
SCHEMA = {
    "t": {"type": "string", "full_text_search": STOPPED},
    "cjk": {"type": "string", "full_text_search": {"tokenizer": "smartcn"}},
    "s": {"type": "string", "glob": True},
    "at": "datetime",
}


@pytest.fixture
def filled(client):
    rows = [{"id": number, "t": text, "s": text} for number, text in enumerate(TEXTS)]
    rows += [{"id": 20 + n, "at": f"2026-01-01T00:00:00.00{n}Z"} for n in range(5)]
    body = {"schema": SCHEMA, "upsert_rows": rows}
    assert client.post("/v2/namespaces/n", json=body).status_code == 200
    return client


def both(client, monkeypatch, body):
    """Return [(id, $dist or None)] of a query, the same from the index and from the scan."""
    found = []
    for index in "10":
        monkeypatch.setenv("REEF_INDEX", index)
        answer = client.post("/v2/namespaces/n/query", json={"limit": 50, **body})
        assert answer.status_code == 200, answer.text
        found.append([(row["id"], row.get("$dist")) for row in answer.json()["rows"]])
    assert found[0] == found[1]
    return found[0]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("reef", ([], "reef")),
        ("algae reef", (["alga"], "reef")),
        ("reef the", (["reef"], None)),
        ("reef " + "x" * 40, (["reef"], None)),
        ("reef the ", (["reef"], None)),
        ("the reef", ([], "reef")),
        ("reef ...", ([], "reef")),
        ("the", ([], None)),
        ("", ([], None)),
        (["reef", "the"], (["reef"], None)),
        (["the", "reef"], ([], "reef")),
        (["reef", ""], ([], "reef")),
        (["reef", "..."], ([], "reef")),
    ],
)
def test_the_prefix_is_the_last_word_if_analysis_keeps_it(query, expected):
    assert tokenize_query(query, STOPPED, last_as_prefix=True) == expected
    exact, prefix = expected
    assert tokenize_query(query, STOPPED) == (exact + [prefix] * (prefix is not None), None)


def test_punctuation_after_a_chinese_word_does_not_end_the_prefix():
    config = {"tokenizer": "smartcn"}
    exact, prefix = tokenize_query("珊瑚。", config, last_as_prefix=True)
    assert (exact, prefix) == tokenize_query("珊瑚", config, last_as_prefix=True)
    assert prefix is not None


def test_every_element_of_a_pre_tokenized_query_is_a_word():
    config = {"tokenizer": "pre_tokenized_array"}
    assert tokenize_query(["a", ""], config, last_as_prefix=True) == (["a"], "")


@pytest.mark.parametrize(
    ("operator", "query", "expected"),
    [
        ("ContainsAllTokens", "reef the", [0, 1, 3]),
        ("ContainsAnyToken", "reef the", [0, 1, 3]),
        ("ContainsAllTokens", "reef", [0, 1, 2, 3]),
        ("ContainsAllTokens", "algae reef", [1]),
        ("ContainsAllTokens", "the", []),
        ("ContainsAnyToken", "the", []),
    ],
)
def test_token_filters_with_a_dropped_last_word(filled, monkeypatch, operator, query, expected):
    condition = ["t", operator, query, {"last_as_prefix": True}]
    found = both(filled, monkeypatch, {"rank_by": ["id", "asc"], "filters": condition})
    assert [key for key, _ in found] == expected
    others = both(filled, monkeypatch, {"rank_by": ["id", "asc"], "filters": ["Not", condition]})
    assert sorted(expected + [key for key, _ in others]) == [*range(8), *range(20, 25)]


def test_bm25_with_a_dropped_last_word_scores_like_the_words_before_it(filled, monkeypatch):
    dropped = both(filled, monkeypatch, {"rank_by": ["t", "BM25", "reef the", {"last_as_prefix": True}]})
    assert dropped and dropped == both(filled, monkeypatch, {"rank_by": ["t", "BM25", "reef"]})
    assert both(filled, monkeypatch, {"rank_by": ["t", "BM25", "the", {"last_as_prefix": True}]}) == []


def test_highlights_follow_the_filter():
    matches = _token_matcher("ContainsAllTokens", "reef the", {"last_as_prefix": True}, STOPPED)
    assert matches("reefers here") == [] and matches("a reef") == [(2, 6)]


@pytest.mark.parametrize(
    ("pattern", "text", "matches"),
    [
        ("[A-_]*", "_x", True),
        ("[Z-a]eta", "zeta", True),
        ("?stanbul", "İstanbul", True),
        ("[a-z]*", "İstanbul", False),
        ("ΟΔΟΣ", "οδος", True),
        ("οδοσ", "ΟΔΟΣ", True),
        ("[!A-Z]*", "a", False),
        ("CAF{É,E}", "café", True),
        ("STRASSE", "straße", False),
    ],
)
def test_iglob_compares_character_by_character(pattern, text, matches):
    schema = {"s": {"type": "string"}, "tags": {"type": "[]string"}}
    assert compile_filter(["s", "IGlob", pattern], schema)({"s": text}) == matches
    assert compile_filter(["s", "NotIGlob", pattern], schema)({"s": text}) != matches
    assert compile_filter(["tags", "IGlob", pattern], schema)({"tags": [text]}) == matches


def test_dist_cuts_its_origin_like_stored_dates(filled, monkeypatch):
    score = ["Decay", ["Dist", ["Attribute", "at"], "2026-01-01T00:00:00.002999Z"], {"midpoint": 1}]
    body = {"rank_by": score, "filters": ["at", "NotEq", None]}
    found = dict(both(filled, monkeypatch, body))
    assert found[22] == 1.0 and found[21] == found[23] == 0.5


@pytest.mark.parametrize(
    ("origin", "distance"),
    [
        ("1970-01-01T00:00:01.001Z", 1001.0),
        ("1969-12-31T23:59:59.9995", 1.0),
        ("1970-01-01T01:00:00+01:00", 0.0),
        ("1970-01-02", 86_400_000.0),
    ],
)
def test_a_document_without_a_date_is_at_the_epoch(origin, distance):
    expr = ["Sum", [["Dist", ["Attribute", "at"], origin], 1]]
    assert rank([{"id": 1}], expr, {"at": "datetime"}, None) == [({"id": 1}, distance + 1)]


@pytest.mark.parametrize("origin", [5, None, "tomorrow"])
def test_dist_refuses_an_origin_that_is_not_a_date(origin):
    with pytest.raises(ValueError):
        rank([], ["Dist", ["Attribute", "at"], origin], {"at": "datetime"}, None)


@pytest.mark.parametrize("kind", ["int", "uint", "datetime"])
def test_a_long_list_of_numbers_matches_as_element_by_element(kind, monkeypatch):
    schema = {"n": kind, "many": "[]" + kind}
    filters = [["n", "In", [1, 2, None]], ["n", "In", []], ["many", "ContainsAny", [3, 2]]]
    rows = [{}, {"n": None}, *({"n": n} for n in (0, 1, 2, 3)), {"many": [1, 2]}, {"many": [None]}]

    def answers():
        return [[compile_filter(one, schema)(row) for row in rows] for one in filters]

    found = answers()
    monkeypatch.setattr("reef.config.index_settings.disabled", {"in-set"})
    assert found == answers()
