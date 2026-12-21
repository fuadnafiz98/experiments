import itertools
import unittest

from reef.filters import _fuzzy_substring, compile_filter, matches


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
