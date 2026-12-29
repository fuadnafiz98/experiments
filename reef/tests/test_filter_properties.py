"""Deterministic differential coverage for the filter expression evaluator."""

import base64
import json
import random
from concurrent.futures import ThreadPoolExecutor
from fnmatch import fnmatchcase

import pytest
import snowballstemmer

from reef import text
from reef.config import index_settings
from reef.filters import compile_filter
from tests import differential


def test_generated_scalar_array_and_boolean_filters():
    rng = random.Random(115721)
    values = [None, -8, 0, 1, 200]
    arrays = [None, [], [-8], [0, 200], [1, 1], [1, 200, -8]]
    ordered = {value: idx for idx, value in enumerate(values)}
    schema = {"score": "int", "tags": "[]int"}
    relations = {
        "Lt": {-1},
        "Lte": {-1, 0},
        "Gt": {1},
        "Gte": {0, 1},
    }

    def relation(left, right, op):
        delta = ordered[left] - ordered[right]
        return ((delta > 0) - (delta < 0)) in relations[op]

    def leaf(row):
        scalar = row.get("score")
        array = row.get("tags")
        field, value = rng.choice([("score", scalar), ("tags", array)])
        domain = values if field == "score" else arrays
        op = rng.choice(
            ["Eq", "NotEq", "In", "NotIn"]
            + (
                list(relations)
                if field == "score"
                else [
                    "Contains",
                    "ContainsAny",
                    "NotContains",
                    "NotContainsAny",
                    *("Any" + comparator for comparator in relations),
                ]
            )
        )
        positive = op.removeprefix("Not")
        if positive == "Eq":
            rhs = rng.choice(domain)
            result = value == rhs
        elif positive == "In":
            rhs = rng.choices(values, k=rng.randrange(5))
            result = value in rhs if field == "score" else bool(set(value or []).intersection(rhs))
        elif positive == "Contains":
            rhs = rng.choice(values)
            result = rhs in (value or [])
        elif positive == "ContainsAny":
            rhs = rng.choices(values, k=rng.randrange(5))
            result = bool(set(value or []).intersection(rhs))
        else:
            rhs = rng.choice(values)
            if positive.startswith("Any"):
                result = any(relation(element, rhs, positive[3:]) for element in value or [])
            else:
                result = relation(value, rhs, positive)
        return [field, op, rhs], result ^ op.startswith("Not")

    def expression(row, depth):
        if not depth or rng.randrange(3) == 0:
            return leaf(row)
        name = rng.choice(["Not", "And", "Or"])
        if name == "Not":
            child, result = expression(row, depth - 1)
            return [name, child], not result
        children = [expression(row, depth - 1) for _ in range(rng.randrange(5))]
        combine = all if name == "And" else any
        return [name, [expr for expr, _ in children]], combine(value for _, value in children)

    for _ in range(1600):
        row = {}
        if rng.randrange(4):
            row["score"] = rng.choice(values)
        if rng.randrange(4):
            row["tags"] = rng.choice(arrays)
        expr, expected = expression(row, 4)
        assert compile_filter(expr, schema)(row) is expected, (row, expr)


def test_generated_basic_globs_against_fnmatch():
    rng = random.Random(55871)
    parts = ["x", "y", "z", "-", ".", "*", "?", "[xy]", "[!z]", "[x-z]"]
    for _ in range(600):
        pattern = "".join(rng.choices(parts, k=rng.randrange(6)))
        values = ["".join(rng.choices("xyz-./\n", k=rng.randrange(7))) for _ in range(4)]
        test = compile_filter(["path", "Glob", pattern])
        assert test({"path": values}) == any(fnmatchcase(value, pattern) for value in values)


@pytest.mark.parametrize(
    ("pattern", "value", "expected"),
    [
        ("**/*.txt", "note.txt", True),
        ("a/**/b", "a/b", True),
        ("a/**/b", "a/x/y/b", True),
        (r"literal\*.txt", "literal*.txt", True),
        (r"literal\*.txt", "literalabc.txt", False),
        (r"{one,two}\.txt", "two.txt", True),
        (r"\{one,two\}", "{one,two}", True),
    ],
)
def test_glob_recursive_and_escaped_patterns(pattern, value, expected):
    assert compile_filter(["file", "Glob", pattern])({"file": value}) is expected


@pytest.mark.parametrize(
    "expr",
    [
        False,
        {},
        [],
        ["Not", None],
        ["Or", "bad"],
        ["And", [None]],
        [1, "Eq", 1],
        ["score", {}, 1],
        ["score", "Unrecognized", 1],
        ["score", "In", 1],
        ["score", "In", ["1"]],
        ["score", "AnyGt", 1],
        ["score", "Eq", {"bad": 1}],
        ["score", "Eq", [{"bad": 1}]],
        ["score", "Eq", float("nan")],
        ["score", "Eq", {"$ref_new": False}],
        ["score", "Eq", 1, {}],
        ["dates", "Eq", "2024-01-01"],
        ["dates", "In", [["2024-01-01"]]],
        ["name", "Glob", "bad["],
        ["name", "Glob", "bad{"],
        ["name", "Glob", "bad}"],
        ["name", "Glob", "bad\\"],
        ["name", "Glob", "[z-a]"],
        ["name", "Regex", "("],
        ["name", "Fuzzy", "hello", {"max_edit_distance": [{"min_query_chars": 2, "distance": 1}]}],
        [
            "name",
            "Fuzzy",
            "hello",
            {
                "max_edit_distance": [{"min_query_chars": 6, "distance": 1}],
                "typo": 1,
            },
        ],
        ["name", "ContainsAnyToken", "hello", {"last_as_prefix": 1}],
        ["name", "ContainsTokenSequence", "hello", {"last_as_prefix": True}],
    ],
)
def test_malformed_filters_fail_during_compilation(expr):
    schema = {
        "score": "int",
        "dates": "[]datetime",
        "name": {"regex": True, "fuzzy": True, "full_text_search": True},
    }
    with pytest.raises(ValueError):
        compile_filter(expr, schema)


def test_excessively_nested_filters_raise_value_error():
    expr = ["item", "Eq", 1]
    for _ in range(100):
        expr = ["Not", expr]
    with pytest.raises(ValueError):
        compile_filter(expr)


def test_datetime_array_membership_normalizes_elements():
    schema = {"dates": "[]datetime"}
    operand = ["2024-06-01T04:30:00+02:00"]
    actual = {"dates": ["2024-06-01T02:30:00Z", "2024-06-02"]}
    assert compile_filter(["dates", "In", operand], schema)(actual)
    assert not compile_filter(["dates", "NotIn", operand], schema)(actual)
    assert compile_filter(["dates", "NotIn", operand], schema)({})
    assert not compile_filter(["dates", "Eq", operand], schema)(actual)


def test_phrase_filter_keeps_string_array_boundaries():
    schema = {"text": {"type": "[]string", "full_text_search": True}}
    phrase = compile_filter(["text", "ContainsTokenSequence", "lazy walrus"], schema)
    all_tokens = compile_filter(["text", "ContainsAllTokens", "lazy walrus"], schema)
    row = {"text": ["the lazy", "walrus swims"]}
    assert not phrase(row)
    assert all_tokens(row)
    assert phrase({"text": ["a lazy walrus", "swims"]})


def test_phrase_filter_supports_consecutive_custom_tokens():
    schema = {
        "text": {"type": "[]string", "full_text_search": {"tokenizer": "pre_tokenized_array"}},
    }
    phrase = compile_filter(["text", "ContainsTokenSequence", ["self-evident", "Truth"]], schema)
    assert phrase({"text": ["a", "self-evident", "Truth"]})
    assert not phrase({"text": ["a", "self-evident", "truth"]})


def test_query_filter_cannot_reference_new_write_values():
    with pytest.raises(ValueError, match=r"\$ref_new is only valid in a write condition"):
        compile_filter(["Not", ["id", "Eq", {"$ref_new": "id"}]], allow_ref_new=False)


@pytest.mark.parametrize("profile", differential.PROFILES)
def test_wrapping_a_filter_in_single_conditions_changes_no_answer(tmp_path, monkeypatch, profile):
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    harness = differential.Harness(tmp_path, 12)

    async def compare(family):
        async for _, rng, namespace, body in harness.cases(profile, family, 0, 150):
            if body.get("filters") is None:
                continue
            wrapped = body["filters"]
            for _ in range(rng.randint(1, 4)):
                wrapped = [rng.choice(["And", "Or"]), [wrapped]]
            plain = await harness.ask(namespace, body)
            answer = await harness.ask(namespace, body | {"filters": wrapped})
            assert (answer.status, answer.result) == (plain.status, plain.result), (body, wrapped)

    try:
        for family in ("ordered", "count", "group", "bm25_filter", "vector_filter", "highlight"):
            harness.run(compare(family))
    finally:
        harness.close()


WORD_LIST = """running runs runner happily happiness connection connected nationalities fisken fiskene
laufen gelaufen Häuser chevaux continuellement niños corriendo nazionalità lopende katten jenter
flickorna бегущий красивая házakban juoksevat correndo skibene opportunities generously"""


@pytest.mark.parametrize("language", sorted(text._STOPWORD_LANGUAGES))
def test_remembered_stems_equal_those_of_the_stemmer(monkeypatch, language):
    config = {"stemming": True, "language": language}
    words = WORD_LIST.lower().split()
    stem = snowballstemmer.stemmer(language).stemWord
    fresh = [stem(stem(word)) if language == "dutch" else stem(word) for word in words]
    text._stem.cache_clear()
    with ThreadPoolExecutor(8) as pool:
        for tokens in pool.map(lambda _: text.tokenize(WORD_LIST, config), range(16)):
            assert tokens == fresh
    assert text._stem.cache_info().currsize == len(words)
    monkeypatch.setattr(index_settings, "disabled", {"stem-cache"})
    monkeypatch.setattr(text, "_stem", None)
    assert text.tokenize(WORD_LIST, config) == fresh


def test_an_unknown_stemming_language_fails_without_words():
    with pytest.raises(ValueError, match="unsupported stemming language"):
        text.tokenize("", {"stemming": True, "language": "klingon"})
