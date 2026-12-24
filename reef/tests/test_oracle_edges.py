"""The oracle against numbers worked out by hand, and Reef against the oracle on chosen edge cases.

A strict expected failure here is a defect of Reef; its reason says what the reference documents.
"""

import math
import random

import pytest

from tests.oracle.analyzer import reef_tokens
from tests.oracle.bm25 import bm25
from tests.oracle.compare import compare
from tests.oracle.distance import late_interaction, sparse_dot, stored
from tests.oracle.filters import fuzzy, glob
from tests.oracle.query import run
from tests.oracle.tokens import analyzer, whitespace
from tests.oracle.values import datetime_ms, datetime_text

METRIC = "cosine_distance"
ANALYZED = {"stemming": True, "remove_stopwords": True}
SCHEMA = {
    "id": "uint",
    "v": {"type": "[2]f32", "ann": True},
    "s": {"type": "string", "filterable": True, "glob": True, "regex": True},
    "t": {"type": "string", "full_text_search": ANALYZED},
    "n": "int",
    "u": "uint",
    "f": "float",
    "d": "datetime",
    "tags": "[]string",
}


# --------------------------------------------------------------------------------------------------
# The oracle itself.


def test_bm25_by_hand():
    # N = 2, df = 1, so idf = ln(1 + 1.5 / 1.5) = ln 2; lengths 1 and 3, mean 2.
    scores = bm25({1: ["reef"], 2: ["tide", "tide", "tide"]}, ["reef"])
    assert scores[1][0] == pytest.approx(math.log(2) * 2.2 / (1 + 1.2 * (0.25 + 0.75 / 2)))
    assert scores[2][0] == 0
    # A term twice in the query weighs 2 * 9 / 10 with k3 = 8.
    twice = bm25({1: ["reef"], 2: ["tide", "tide", "tide"]}, ["reef", "reef"])
    assert twice[1][0] == pytest.approx(1.8 * scores[1][0])


def test_vector_scores_by_hand():
    assert sparse_dot({"a": 2.0, "b": 1.0}, {"a": 0.5, "c": 9}) == 1.0
    vectors = [[1, 0], [0, 2]]
    assert late_interaction(vectors, [[1, 1], [0, 2]], "euclidean_squared") == 1.0
    assert late_interaction(vectors, [[0, 1], [-1, 0]], METRIC) == 1.0
    assert stored([0.1], "f16") == [0.0999755859375]
    assert stored([0.1], "f32") == [0.10000000149011612]


def test_datetimes_by_hand():
    assert datetime_ms("1970-01-02T01:00:00.0019+01:00") == 86_400_001
    assert datetime_ms("1969-12-31") == -86_400_000
    assert datetime_text(-1) == "1969-12-31T23:59:59.999000000Z"


def test_fuzzy_against_all_substrings():
    def distance(a, b):
        if not a or not b:
            return len(a) + len(b)
        change = distance(a[1:], b[1:]) + (a[0] != b[0])
        return min(change, distance(a[1:], b) + 1, distance(a, b[1:]) + 1)

    rng = random.Random(3)
    for _ in range(60):
        query, text = ("".join(rng.choices("abc", k=rng.randint(low, 5))) for low in (3, 0))
        parts = {text[i:j] for i in range(len(text) + 1) for j in range(i, len(text) + 1)}
        nearest = min(distance(query, part) for part in parts)
        for allowed in range(3):
            options = {"max_edit_distance": [{"min_query_chars": 1, "distance": allowed}]}
            assert fuzzy(query, text, options) == (nearest <= allowed), (query, text, allowed)


def test_globs_by_hand():
    assert glob("**/c.md", "c.md") and glob("**/c.md", "a/b/c.md")
    assert glob("a/**/c", "a/c") and glob("a/**/c", "a/b/d/c") and not glob("a/**/c", "a/bc")
    assert glob(r"tide\{?\}", "tide{2}") and not glob(r"tide\{?\}", "tide2")
    assert glob("[{]{a,b}", "{b") and glob("[]x]", "]")
    assert glob("CAF[É]", "café", fold=True) and not glob("[!A-Z]", "a", fold=True)


def test_the_two_analyzers_agree_on_plain_words():
    config = {"stemming": False, "remove_stopwords": False}
    rng = random.Random(4)
    for _ in range(200):
        text = " ".join(
            rng.choices(["reef", "Tide", "of", "café", "10", "running"], k=rng.randint(0, 9))
        )
        assert reef_tokens(text, config) == whitespace(text, config)


# --------------------------------------------------------------------------------------------------
# Reef.

STRINGS = [
    *("İstanbul", "ΟΔΟΣ", "οδοσ", "K", "k", "Zeta", "_x", "a^b", "Straße", "STRASSE"),
    *("café", "cafe", "ab\ncd", "a/b", "", "a/x/b", "]"),
]
ROWS = [{"id": number, "v": [1, number], "s": text} for number, text in enumerate(STRINGS, 1)] + [
    {"id": 101, "v": [1, 0], "t": "reefs and algae"},
    {"id": 102, "v": [1, 0], "t": "reef algae"},
    {"id": 103, "v": [1, 0], "t": "reefers"},
    {"id": 104, "v": [1, 0], "t": ""},
    {"id": 111, "v": [1, 0], "f": 0.49999999999999994, "n": -7, "u": 0, "tags": []},
    {"id": 112, "v": [0, 0], "f": 2.5, "n": 7, "u": 2**64 - 1, "tags": ["a", "a"]},
    {"id": 113, "v": [1e-20, 1e-20], "f": -2.5, "n": 2**53 + 1, "u": 2**63, "tags": ["a"]},
    {"id": 114, "v": [1e18, -1e18], "f": 9.3e18, "d": "2024-01-31T23:59:59.123999Z"},
]


def check(client, monkeypatch, body, rows=ROWS):
    """Fail unless the scan and the index both answer a request as the oracle does."""
    with analyzer(reef_tokens):
        expected = run(rows, SCHEMA, METRIC, body)
    write = {"schema": SCHEMA, "distance_metric": METRIC, "upsert_rows": rows}
    assert client.post("/v2/namespaces/edges", json=write).status_code == 200
    for index in "01":
        monkeypatch.setenv("REEF_INDEX", index)
        answer = client.post("/v2/namespaces/edges/query", json=body)
        assert answer.status_code == 200, answer.text
        assert not compare(expected, answer.json()), f"REEF_INDEX={index}"
    return expected


def listed(*condition):
    return {"rank_by": ["id", "asc"], "filters": list(condition), "limit": 100}


PATTERNS = ["İ*", "k", "K", "[à-ü]*", "*É", "ab?cd", "A/B", "a/**/b", "**b", "[]]", "[j-y]*", "", "?"]
# Those on which test_iglob_ignores_case_by_character fails.
CASED = ["[A-_]*", "[Z-a]eta", "[a-z]*", "?stanbul", "ΟΔΟΣ", "οδοσ"]


@pytest.mark.parametrize(
    ("operator", "pattern"),
    [(operator, pattern) for operator in ("Glob", "NotGlob") for pattern in PATTERNS + CASED]
    + [(operator, pattern) for operator in ("IGlob", "NotIGlob") for pattern in PATTERNS],
)
def test_glob_edges(client, monkeypatch, operator, pattern):
    check(client, monkeypatch, listed("s", operator, pattern))


@pytest.mark.parametrize("pattern", ["ab.cd", "(?s)ab.cd", "(?i)k", "^.stanbul", r"^\w+/", ""])
def test_regex_edges(client, monkeypatch, pattern):
    check(client, monkeypatch, listed("s", "Regex", pattern))


@pytest.mark.parametrize(
    "condition",
    [
        *(["And", []], ["Or", []], ["Not", ["Or", []]]),
        *(["n", operator, None] for operator in ("Eq", "NotEq", "Lt", "Lte", "Gt", "Gte")),
        *(["tags", operator, value] for operator in ("Eq", "NotEq") for value in ([], ["a"], None)),
        *(["tags", operator, ["a", "z"]] for operator in ("In", "NotIn")),
        *(["u", operator, 2**63] for operator in ("Lt", "Lte", "Gt", "Gte", "Eq")),
        *(["n", operator, 2**53] for operator in ("Lt", "Lte", "Gt", "Gte", "Eq")),
        *(["d", operator, "2024-01-31T23:59:59.123Z"] for operator in ("Eq", "Lt", "Gt")),
        *(["Not", ["tags", "Any" + operator, "a"]] for operator in ("Lt", "Lte", "Gt", "Gte")),
    ],
)
def test_filter_edges(client, monkeypatch, condition):
    check(client, monkeypatch, listed(*condition))


def test_expression_edges(client, monkeypatch):
    whole = {
        "rounded": ["Distinct", ["Cast", "int", ["Least", "f", 100]]],
        "halves": ["Distinct", ["Div", "n", 2]],
        "inverse": ["Distinct", ["Div", 100, "n"]],
        "floats": ["Distinct", ["Cast", "float", "u"]],
        "largest": ["Max", "u"],
        "mean": ["Avg", "n"],
        "nothing": ["Sum", ["Mul", "f", 0]],
    }
    expected = check(client, monkeypatch, {"aggregate_by": whole})["aggregations"]
    # Halfway cases go away from zero, and the float just below one half goes to 0.
    assert expected["rounded"] == [-3, 0, 3, 100]
    assert expected["halves"] == [-3, 3, 2**52]


@pytest.mark.parametrize("metric", ["cosine_distance", "euclidean_squared"])
def test_vectors_of_very_different_sizes(client, monkeypatch, metric):
    body = {"rank_by": ["v", "ANN", [1, 0.5]], "distance_metric": metric, "limit": 100}
    check(client, monkeypatch, body)


def test_bm25_when_most_documents_have_no_text(client, monkeypatch):
    check(client, monkeypatch, {"rank_by": ["t", "BM25", "reef algae algae the"], "limit": 100})
    empty = [row for row in ROWS if not row.get("t")]
    check(client, monkeypatch, {"rank_by": ["t", "BM25", "zebra"], "limit": 100}, rows=empty)


# --------------------------------------------------------------------------------------------------
# Defects of Reef.


@pytest.mark.xfail(
    strict=True,
    reason="Reef lowercases the pattern before reading it and the text as a whole. The reference: "
    '"Case-insensitive version of Glob". So a valid range can become an invalid one (400), and a letter '
    "whose lower case has two characters or depends on its place in the word is compared wrongly.",
)
@pytest.mark.parametrize("pattern", CASED)
def test_iglob_ignores_case_by_character(client, monkeypatch, pattern):
    check(client, monkeypatch, listed("s", "IGlob", pattern))


@pytest.mark.xfail(
    strict=True,
    reason="Reef keeps the origin's digits below a millisecond, which stored values, filters and Sub "
    "cut, so a document with the very same date is 0.999 ms away.",
)
def test_dist_cuts_its_origin_to_milliseconds(client, monkeypatch):
    same = "2024-01-31T23:59:59.123999Z"
    nearest = ["Decay", ["Dist", ["Attribute", "d"], same], {"midpoint": 1}]
    expected = check(client, monkeypatch, {"rank_by": nearest, "filters": ["d", "Eq", same], "limit": 5})
    assert [entry[:2] for entry in expected["page"]] == [(114, 1.0)]


@pytest.mark.xfail(
    strict=True,
    reason="When analysis drops the last word (a stopword, or a word longer than max_token_length), "
    'Reef takes the word before it as the prefix. The reference: "the last word of your query string '
    'as a prefix ... Earlier words in the query match full tokens as usual".',
)
@pytest.mark.parametrize("last", ["the", "x" * 50])
@pytest.mark.parametrize("operator", ["ContainsAllTokens", "ContainsAnyToken", "BM25"])
def test_a_dropped_last_word_does_not_make_the_word_before_it_a_prefix(client, operator, last):
    write = {"schema": SCHEMA, "distance_metric": METRIC, "upsert_rows": ROWS}
    assert client.post("/v2/namespaces/edges", json=write).status_code == 200
    condition = ["t", operator, f"reef {last}", {"last_as_prefix": True}]
    body = {"rank_by": condition, "limit": 100} if operator == "BM25" else listed(*condition)
    answer = client.post("/v2/namespaces/edges/query", json=body)
    # 103 holds "reefers" and no "reef".
    assert 103 not in [row["id"] for row in answer.json()["rows"]]
