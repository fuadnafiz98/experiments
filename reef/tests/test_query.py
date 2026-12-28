import unittest

from reef.query import query

SCHEMA = {
    "n": "uint",
    "tags": "[]string",
    "text": {"type": "string", "full_text_search": True},
    "v": {"type": "[2]i8"},
}
ROWS = [
    {"id": 1, "n": 2, "tags": ["blue", "blue", "red"], "v": [1, 2]},
    {"id": 2, "n": 2, "tags": ["red"]},
    {"id": 3, "n": 3, "text": "🐡 Red fox.\nThe fox runs."},
]


class QueryTests(unittest.TestCase):
    def run_query(self, body):
        return query(ROWS, body, SCHEMA, "cosine_distance")

    def test_projection_and_diversification(self):
        result = self.run_query(
            {
                "rank_by": ["id", "asc"],
                "include_attributes": ["v"],
                "vector_encoding": "base64",
                "limit": {"total": 3, "per": {"attributes": ["n"], "limit": 1}},
            }
        )
        self.assertEqual(result, {"rows": [{"id": 1, "v": "AACAPwAAAEA="}, {"id": 3}]})

    def test_grouped_vector_encoding(self):
        result = self.run_query(
            {"group_by": ["v"], "aggregate_by": {"c": ["Count"]}, "vector_encoding": "base64"}
        )
        self.assertEqual(
            result["aggregation_groups"], [{"v": None, "c": 2}, {"v": "AACAPwAAAEA=", "c": 1}]
        )

    def test_group_array_deduplicates(self):
        result = self.run_query(
            {
                "aggregate_by": {"c": ["Count"], "avg": ["Avg", "n"]},
                "group_by": [{"tag": ["ForEachUnique", "tags"]}],
            }
        )
        self.assertEqual(
            result["aggregation_groups"],
            [
                {"tag": None, "c": 1, "avg": 3.0},
                {"tag": "blue", "c": 1, "avg": 2.0},
                {"tag": "red", "c": 2, "avg": 2.0},
            ],
        )

    def test_aggregate_ignores_null_and_handles_empty(self):
        result = self.run_query(
            {
                "aggregate_by": {"c": ["Count"], "sum": ["Sum", "n"], "min": ["Min", "n"]},
                "filters": ["id", "Eq", 10],
            }
        )
        self.assertEqual(result, {"aggregations": {"c": 0, "sum": 0}})

    def test_multi_query_and_fusion_shapes(self):
        parts = [
            {"rank_by": ["id", "asc"], "top_k": 2},
            {"rank_by": ["id", "desc"], "top_k": 2},
        ]
        self.assertEqual(
            self.run_query({"queries": parts}),
            {
                "results": [{"rows": [{"id": 1}, {"id": 2}]}, {"rows": [{"id": 3}, {"id": 2}]}],
            },
        )
        fused = self.run_query({"queries": parts, "rerank_by": ["RRF"], "limit": 2})
        self.assertEqual(
            fused,
            {
                "results": [
                    {
                        "rows": [
                            {"id": 2, "$dist": 2 / 62},
                            {"id": 1, "$dist": 1 / 61},
                        ]
                    }
                ]
            },
        )

    def test_highlight_utf16(self):
        result = self.run_query(
            {
                "rank_by": ["text", "BM25", "fox"],
                "compute_attributes": {
                    "hit": ["Highlight", "text", {"include_offsets": "utf-16", "fragment_by": "none"}],
                },
                "limit": 1,
            }
        )
        self.assertEqual(
            result["rows"][0]["hit"],
            [
                {
                    "text": ROWS[2]["text"],
                    "fragment_range": [0, 25],
                    "match_ranges": [[7, 10], [16, 19]],
                }
            ],
        )

    def test_highlight_ranks_fragments_by_composite_score(self):
        result = query(
            [{"id": 1, "text": "Blue green. Red."}],
            {
                "rank_by": [
                    "Max",
                    [
                        ["text", "ContainsAnyToken", "blue"],
                        ["text", "ContainsAnyToken", "green"],
                        ["Product", 1.5, ["text", "ContainsAnyToken", "red"]],
                    ],
                ],
                "compute_attributes": {"hit": ["Highlight", "text", {"fragment_limit": 1}]},
                "limit": 1,
            },
            SCHEMA,
            None,
        )
        self.assertEqual(result["rows"][0]["hit"], [{"text": "Red."}])

    def test_highlight_accepts_weight_after_expression(self):
        rank_by = ["Max", [["text", "ContainsAnyToken", "blue"]]]
        for product in (
            ["Product", 1.5, ["text", "ContainsAnyToken", "red"]],
            ["Product", ["text", "ContainsAnyToken", "red"], 1.5],
        ):
            body = {
                "rank_by": ["Max", [*rank_by[1], product]],
                "compute_attributes": {"hit": ["Highlight", "text", {"fragment_limit": 1}]},
                "limit": 1,
            }
            result = query([{"id": 1, "text": "Blue green. Red."}], body, SCHEMA, None)
            self.assertEqual(result["rows"][0]["hit"], [{"text": "Red."}])

    def test_highlight_fuzzy_match_ranges_are_substrings(self):
        result = query(
            [{"id": 1, "text": "  🐡 predolphinsuffix  "}],
            {
                "rank_by": ["id", "asc"],
                "compute_attributes": {
                    "hit": [
                        "Highlight",
                        "text",
                        {
                            "fragment_by": "none",
                            "include_offsets": "utf-8",
                            "rank_fragments_by": [
                                "$fragment",
                                "Fuzzy",
                                "dolpin",
                                {"max_edit_distance": [{"min_query_chars": 6, "distance": 1}]},
                            ],
                        },
                    ]
                },
                "limit": 1,
            },
            {"text": {"type": "string", "fuzzy": True}},
            None,
        )
        self.assertEqual(
            result["rows"][0]["hit"],
            [{"text": "  🐡 predolphinsuffix  ", "fragment_range": [0, 25], "match_ranges": [[10, 17]]}],
        )

    def test_invalid_queries(self):
        for body in [
            {"rank_by": ["id", "asc"], "limit": 10_000, "offset": 1},
            {"rank_by": ["id", "asc"], "limit": 1, "include_attributes": ["unknown"]},
            {"aggregate_by": {"c": ["Count"]}, "offset": 1},
            {"aggregate_by": {"c": ["Count"]}, "offset": 0},
            {
                "aggregate_by": {"c": ["Count"]},
                "group_by": [{"value": ["ForEachUnique", "n"]}],
                "filters": ["id", "Eq", 100],
            },
            {"rank_by": ["id", "asc"], "top_k": {"total": 1}},
            {"rank_by": ["id", "asc"], "limit": {"total": 1, "per": None}},
            {
                "rank_by": ["id", "asc"],
                "limit": 1,
                "consistency": {"level": "strong", "max_staleness_seconds": 1},
            },
            {
                "rank_by": ["id", "asc"],
                "limit": 1,
                "consistency": {"level": "eventual", "max_staleness_seconds": 3601},
            },
            {"rank_by": ["id", "asc"], "queries": []},
        ]:
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.run_query(body)
