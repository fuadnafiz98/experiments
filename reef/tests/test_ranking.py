import base64
import struct
import unittest

from reef.ranking import rank, tokenize


class RankingTest(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {"id": 3, "vector": [-1, 0], "title": "Quick brown fox", "clicks": 10},
            {"id": 2, "vector": [1, 0], "title": "Fox fox", "clicks": 1},
            {"id": 1, "vector": None, "title": "Whale", "clicks": 0},
        ]
        self.schema = {
            "vector": "[2]f32",
            "title": {"type": "string", "full_text_search": True},
            "clicks": "uint",
        }

    def test_exact_metrics_and_zero_distance(self):
        query = ["vector", "ANN", [1, 0]]
        for metric, expected in (("cosine_distance", 2), ("euclidean_squared", 4)):
            with self.subTest(metric=metric):
                pairs = rank(self.rows, query, self.schema, metric)
                self.assertEqual([(row["id"], dist) for row, dist in pairs], [(2, 0), (3, expected)])

    def test_base64_and_shape(self):
        payload = base64.b64encode(struct.pack("<ff", 1, 0)).decode()
        self.assertEqual(rank(self.rows, ["vector", "kNN", payload], self.schema, None)[0][1], 0)
        with self.assertRaises(ValueError):
            rank([], ["vector", "ANN", [1]], self.schema, None)

    def test_bm25_prefix_and_corpus(self):
        query = ["title", "BM25", "fox"]
        pairs = rank(self.rows, query, self.schema, None)
        self.assertEqual([row["id"] for row, _ in pairs], [2, 3])
        self.assertEqual(rank(self.rows[:1], query, self.schema, None, corpus=self.rows), pairs[1:])
        self.assertEqual(
            rank(self.rows, ["title", "BM25", "wha", {"last_as_prefix": True}], self.schema, None),
            [(self.rows[2], 1)],
        )

    def test_composite_boost(self):
        query = [
            "Sum",
            [
                ["title", "BM25", "fox"],
                ["Product", 10, ["Saturate", ["Attribute", "clicks"], {"midpoint": 5}]],
            ],
        ]
        self.assertEqual([row["id"] for row, _ in rank(self.rows, query, self.schema, None)], [3, 2])

    def test_filter_boost_and_ordering(self):
        self.assertEqual(rank(self.rows, ["clicks", "Gt", 5], self.schema, None), [(self.rows[0], 1)])
        self.assertEqual(
            rank(self.rows, ["clicks", "desc"], self.schema, None), [(row, None) for row in self.rows]
        )

    def test_pre_tokenized_and_ascii_folding(self):
        self.assertEqual(tokenize(["FOX-test"], {"tokenizer": "pre_tokenized_array"}), ["FOX-test"])
        self.assertEqual(tokenize("CAFÉ", {"ascii_folding": True}), ["cafe"])

    def test_sparse_dot(self):
        rows = [{"id": 1, "s": {"a": 2}}, {"id": 2, "s": {"a": 1, "b": 3}}]
        schema = {"s": {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}}}
        self.assertEqual(
            rank(rows, ["s", "SparseKNN", {"a": 0.5, "b": 2}], schema, None),
            [(rows[1], 6.5), (rows[0], 1)],
        )


if __name__ == "__main__":
    unittest.main()
