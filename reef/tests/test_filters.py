import itertools
import random
import unittest

import pytest

from reef.config import index_settings
from reef.filters import _fuzzy_substring, _pieces, compile_filter, matches
from tests.oracle.filters import glob as oracle_glob


class FiltersTest(unittest.TestCase):
    def test_boolean_and_null_semantics(self):
        row = {"id": 8, "visible": True}
        self.assertTrue(
            matches(
                row,
                [
                    "And",
                    [
                        ["id", "In", [8, 9]],
                        ["Not", ["visible", "Eq", 1]],
                        ["unknown", "Eq", None],
                    ],
                ],
            )
        )
        self.assertTrue(matches(row, ["unknown", "Lt", 4]))
        self.assertTrue(matches(row, ["unknown", "Lte", None]))
        self.assertFalse(matches(row, ["unknown", "Gt", 0]))
        self.assertFalse(matches(row, ["unknown", "NotEq", None]))
        self.assertFalse(matches(row, ["Or", []]))

    def test_array_operators(self):
        row = {"tags": ["east", "west"], "prices": [15, 5]}
        self.assertTrue(matches(row, ["tags", "ContainsAny", ["east", "south"]]))
        self.assertTrue(matches(row, ["tags", "NotContains", "south"]))
        self.assertTrue(matches(row, ["prices", "AnyLt", 6]))
        self.assertFalse(matches(row, ["prices", "AnyGte", 16]))
        self.assertTrue(matches(row, ["missing", "NotContainsAny", [1]]))

    def test_iglob_folds_like_the_reference(self):
        # Step 8 of the pinned SDK fixture m7_regex_glob, and the same in a character class.
        for pattern in ("STRING.*", "[S]tring.*", "[a-z]tring.*", "\\string.*"):
            self.assertFalse(matches({"s": "ſtring.TXT"}, ["s", "IGlob", pattern]), pattern)
            self.assertTrue(matches({"s": "ſtring.TXT"}, ["s", "NotIGlob", pattern]), pattern)
            self.assertTrue(matches({"s": "String.TXT"}, ["s", "IGlob", pattern]), pattern)

    def test_iglob_is_glob_with_the_case_variants_of_the_pattern(self):
        chars = "aAzZkK\u212asSſσΣςßẞiIİıéÉµμΜ^-_]"
        items = [*chars[:-1], "a-z", "A-Z", "Z-a", "!-~", "Α-Ω", "K-\U0010ffff"]
        patterns = [char for char in chars[:-1]] + ["[" + item + "]" for item in items if item != "^"]
        patterns += ["[!" + item + "]" for item in items] + ["[-a]", "[a-]", "[--A]", "[^^-a]", "[]A]"]
        for pattern in patterns:
            for char in chars:
                expected = oracle_glob(pattern, char, fold=True)
                self.assertEqual(
                    matches({"s": char}, ["s", "IGlob", pattern]), expected, (pattern, char)
                )

    def test_glob_and_datetime(self):
        row = {"names": ["lib/CONFIG.JSON"], "published": "2021-10-10T12:23:00Z"}
        self.assertTrue(matches(row, ["names", "IGlob", "**/*.{json,yaml}"]))
        self.assertTrue(matches(row, ["names", "NotGlob", "**/*.json"]))
        self.assertTrue(
            matches(
                row,
                ["published", "Eq", "2021-10-10T14:23:00+02:00"],
                {"published": {"type": "datetime"}},
            )
        )

    def test_fuzzy(self):
        options = {
            "max_edit_distance": [{"min_query_chars": 6, "distance": 1}],
            "case_sensitive": False,
        }
        filt = compile_filter(["name", "Fuzzy", "turbopufer", options])
        self.assertTrue(filt({"name": "a TURBOPUFFER database"}))
        self.assertFalse(filt({"name": "PostgreSQL"}))

    def test_fuzzy_matches_dynamic_programming_reference(self):
        def distance_to_substring(query, text):
            prior = list(range(len(query) + 1))
            answer = prior[-1]
            for char in text:
                current = [0]
                for i, part in enumerate(query, 1):
                    current.append(
                        min(
                            current[-1] + 1,
                            prior[i] + 1,
                            prior[i - 1] + (part != char),
                        )
                    )
                prior = current
                answer = min(answer, prior[-1])
            return answer

        words = ["".join(w) for size in range(1, 6) for w in itertools.product("ab", repeat=size)]
        for query, text in itertools.product(words, words):
            for threshold in (1, 2):
                if len(query) <= threshold:
                    continue
                self.assertEqual(
                    _fuzzy_substring(query, text, threshold),
                    distance_to_substring(query, text) <= threshold,
                    (query, text, threshold),
                )

    def test_validation_and_conditional_writes(self):
        with self.assertRaises(ValueError):
            compile_filter(["Or", [["id", "Eq", 3], ["a", "Unknown", 9]]])
        with self.assertRaises(ValueError):
            compile_filter(["a", "Eq", 1], {"a": {"filterable": False}})
        version = compile_filter(["version", "Lt", {"$ref_new": "version"}])
        self.assertTrue(version({"version": 1}, {"version": 2}))
        self.assertFalse(version({"version": 1}, {}))
        with self.assertRaises(ValueError):
            version({"version": 1})

    def test_tokens(self):
        schema = {"text": {"type": "string", "full_text_search": True}}
        row = {"text": "Blue water and coral reefs"}
        self.assertTrue(matches(row, ["text", "ContainsAllTokens", "coral blue"], schema))
        self.assertFalse(matches(row, ["text", "ContainsTokenSequence", "coral blue"], schema))
        self.assertTrue(
            matches(
                row,
                [
                    "text",
                    "ContainsAllTokens",
                    "coral ree",
                    {"last_as_prefix": True},
                ],
                schema,
            )
        )

    def test_regex(self):
        try:
            import re2  # noqa: F401
        except ImportError:
            self.skipTest("google-re2 unavailable")
        schema = {"text": {"regex": True}}
        self.assertTrue(matches({"text": "a pufferfish"}, ["text", "Regex", r"\w+fish"], schema))
        with self.assertRaises(ValueError):
            compile_filter(["text", "Regex", r"(?<=puffer)fish"], schema)


UUIDS = [f"deadbeef-0000-4000-8000-00000000000{digit}" for digit in "0123456789abcdef"]


@pytest.mark.parametrize(
    "kind, values",
    [("string", ["", "a", "A", "1", "None", "é", "\0"]), ("uuid", UUIDS[:6])],
)
def test_membership_equals_the_comparison_with_every_operand(monkeypatch, kind, values):
    rng = random.Random(12)
    stored = [None, *values]
    if kind == "string":
        # Never written through the API, but a filter must not fail on them.
        stored += [1, True, 1.0, ["a"], {"a": 1}, ["a", None]]
    schema = {"one": kind, "many": f"[]{kind}"}
    rows = [{}] + [{"one": value, "many": [value, rng.choice(values)]} for value in stored]
    found = set()
    for size in (0, 1, 2, 5, 40):
        for _ in range(20):
            operands = rng.choices([None, *values, *map(str.upper, values)], k=size)
            for name, op in itertools.product(["one", "many"], ["In", "NotIn"]):
                fast = compile_filter([name, op, operands], schema)
                with monkeypatch.context() as patch:
                    patch.setattr(index_settings, "disabled", {"in-set"})
                    slow = compile_filter([name, op, operands], schema)
                answers = [fast(row) for row in rows]
                assert answers == [slow(row) for row in rows], (name, op, operands)
                found.update(answers)
    assert found == {True, False}


def _edited(rng, text, edits):
    """`text` after a number of random insertions, deletions and replacements."""
    for _ in range(edits):
        place = rng.randrange(len(text) + 1)
        text = text[:place] + rng.choice(["", "x", "é", "ß"]) + text[place + rng.randint(0, 1) :]
    return text


@pytest.mark.parametrize("distance", [0, 1, 2])
@pytest.mark.parametrize("sensitive", [True, False])
def test_fuzzy_pieces_reject_no_text_that_matches(monkeypatch, distance, sensitive):
    rng = random.Random(f"{distance}{sensitive}")
    # Case folding makes ß, İ and the ligature longer.
    words = [
        "barometer",
        "Straße am Fluß",
        "İstanbul İİ",
        "ﬁnal ﬁﬁ oﬀer",
        "ababababab",
        "珊瑚礁珊瑚礁珊瑚礁",
        "aaaaaaaaaa",
    ]
    options = {
        "max_edit_distance": [{"min_query_chars": 9, "distance": distance}],
        "case_sensitive": sensitive,
    }
    accepted = rejected = 0
    for _ in range(1500):
        query = rng.choice(words)
        text = _edited(rng, query, rng.randint(0, 4))
        text = rng.choice(["", "lead ", "b"]) + rng.choice([text, text.upper(), text.casefold()]) + "s"
        fast = compile_filter(["name", "Fuzzy", query, options])
        with monkeypatch.context() as patch:
            patch.setattr(index_settings, "disabled", {"fuzzy-prefilter"})
            slow = compile_filter(["name", "Fuzzy", query, options])
        for row in ({"name": text}, {"name": ["other", text]}, {"name": None}):
            assert fast(row) == slow(row), (query, text)
        if slow({"name": text}):
            accepted += 1
        else:
            rejected += 1
    assert accepted > 100 and rejected > 100


def test_fuzzy_pieces_cover_the_query():
    for size, count in itertools.product(range(3, 20), (1, 2, 3)):
        query = "abcdefghijklmnopqrst"[:size]
        pieces = _pieces(query, count)
        assert "".join(pieces) == query and len(pieces) == count and all(pieces)
