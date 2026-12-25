"""Seeded differential tests using small independent reference implementations."""

import itertools
import math
import random

import pytest

from reef.query import query
from reef.ranking import rank


def test_random_filtered_dense_search_matches_scalar_calculation():
    rng = random.Random(50281)
    for _ in range(75):
        dimension = rng.randrange(2, 8)
        target = [rng.uniform(-1, 1) for _ in range(dimension)]
        rows = [
            {"id": key, "vector": [rng.uniform(-1, 1) for _ in target], "group": key % 3}
            for key in range(rng.randrange(1, 30))
        ]
        for metric in ("cosine_distance", "euclidean_squared"):
            actual = query(
                rows,
                {"rank_by": ["vector", "ANN", target], "limit": 7, "filters": ["group", "Eq", 1]},
                {"vector": {"type": f"[{dimension}]f32"}, "group": "uint"},
                metric,
            )["rows"]
            expected = []
            for row in rows:
                if row["group"] != 1:
                    continue
                vector = row["vector"]
                if metric == "cosine_distance":
                    dot = sum(a * b for a, b in zip(vector, target))
                    distance = 1 - dot / (math.hypot(*vector) * math.hypot(*target))
                else:
                    distance = sum((a - b) ** 2 for a, b in zip(vector, target))
                expected.append((distance, row["id"]))
            expected = sorted(expected)[:7]
            assert [row["id"] for row in actual] == [key for _, key in expected]
            assert [row["$dist"] for row in actual] == pytest.approx([d for d, _ in expected])


def test_random_late_interaction_matches_minimum_per_query_token():
    rng = random.Random(6703)
    for _ in range(50):
        target = [[rng.random(), rng.random()] for _ in range(rng.randrange(1, 6))]
        rows = [
            {"id": key, "tokens": [[rng.random(), rng.random()] for _ in range(key)]}
            for key in range(1, rng.randrange(2, 12))
        ]
        actual = rank(rows, ["tokens", "kNN", target], {"tokens": "[][2]f32"}, "euclidean_squared")
        expected = sorted(
            (
                sum(min((x - a) ** 2 + (y - b) ** 2 for a, b in row["tokens"]) for x, y in target),
                row["id"],
            )
            for row in rows
        )
        assert [row["id"] for row, _ in actual] == [key for _, key in expected]
        assert [score for _, score in actual] == pytest.approx([score for score, _ in expected])


def test_random_group_aggregation_matches_independent_group_scan():
    rng = random.Random(2029)
    for _ in range(75):
        rows = [
            {
                "id": key,
                "tags": rng.choices("abc", k=rng.randrange(6)),
                "score": rng.choice([None, 0, 1, 7]),
            }
            for key in range(rng.randrange(30))
        ]
        offset = rng.randrange(3)
        limit = rng.randrange(1, 4)
        actual = query(
            rows,
            {
                "aggregate_by": {
                    "count": ["Count"],
                    "total": ["Sum", "score"],
                    "average": ["Avg", "score"],
                },
                "group_by": [{"tag": ["ForEachUnique", "tags"]}],
                "offset": offset,
                "limit": limit,
            },
            {"tags": "[]string", "score": "uint"},
            None,
        )["aggregation_groups"]
        expected = []
        for tag in "abc":
            matching = [row for row in rows if tag in row["tags"]]
            if not matching:
                continue
            values = [row["score"] for row in matching if row["score"] is not None]
            group = {"tag": tag, "count": len(matching), "total": sum(values)}
            if values:
                group["average"] = sum(values) / len(values)
            expected.append(group)
        assert actual == expected[offset : offset + limit]


def test_random_fusion_diversifies_by_unprojected_fields():
    rng = random.Random(29210)
    for _ in range(65):
        ids = list(range(1, rng.randrange(7, 23)))
        rows = [{"id": key, "group": rng.randrange(4)} for key in ids]
        first_limit = rng.randint(1, len(ids))
        second_limit = rng.randint(1, len(ids))
        constant = rng.randrange(1, 100)
        offset = rng.randrange(3)
        ascending = ids[:first_limit]
        descending = ids[::-1][:second_limit]
        actual = query(
            rows,
            {
                "queries": [
                    {"rank_by": ["id", "asc"], "top_k": first_limit},
                    {"rank_by": ["id", "desc"], "top_k": second_limit},
                ],
                "rerank_by": ["RRF", {"rank_constant": constant, "weights": [2, 1]}],
                "offset": offset,
                "limit": {"total": 3, "per": {"attributes": ["group"], "limit": 1}},
            },
            {"group": "uint"},
            None,
        )["results"][0]["rows"]
        scores = {
            key: sum(
                weight / (constant + sequence.index(key) + 1)
                for weight, sequence in ((2, ascending), (1, descending))
                if key in sequence
            )
            for key in set(ascending) | set(descending)
        }
        groups = {}
        for key in sorted(scores, key=lambda key: (-scores[key], key)):
            groups.setdefault(rows[key - 1]["group"], key)
        expected = [
            {"id": key, "$dist": scores[key]} for key in list(groups.values())[offset : offset + 3]
        ]
        assert actual == expected


def test_i8_query_can_reuse_base64_result_vector():
    rows = [{"id": 1, "v": [-128, 127]}, {"id": 2, "v": [127, -128]}]
    schema = {"v": {"type": "[2]i8"}}
    payload = query(
        rows,
        {"rank_by": ["id", "asc"], "include_attributes": ["v"], "vector_encoding": "base64", "limit": 1},
        schema,
        "euclidean_squared",
    )["rows"][0]["v"]
    assert rank(rows, ["v", "ANN", payload], schema, "euclidean_squared") == [
        (rows[0], 0),
        (rows[1], 130050),
    ]


def test_nested_score_expression_has_a_validation_error():
    expression = ["Attribute", "score"]
    for _ in range(70):
        expression = ["Product", 2, expression]
    with pytest.raises(ValueError, match="nested"):
        rank([{"id": 1, "score": 1}], expression, {"score": "uint"}, None)


def test_random_bm25_matches_reference_with_statistics_before_filtering():
    rng = random.Random(69401)
    schema = {"text": {"type": "string", "full_text_search": True}, "selected": "bool"}
    for _ in range(60):
        documents = [
            rng.choices(("cat", "dog", "bird"), k=rng.randrange(1, 15))
            for _ in range(rng.randrange(1, 20))
        ]
        rows = [
            {"id": key, "text": " ".join(tokens), "selected": key % 2 == 0}
            for key, tokens in enumerate(documents)
        ]
        actual = query(
            rows,
            {"rank_by": ["text", "BM25", "cat dog"], "filters": ["selected", "Eq", True], "limit": 20},
            schema,
            None,
        )["rows"]
        mean = sum(len(doc) for doc in documents) / len(documents)
        weights = {
            term: math.log((len(documents) + 1) / (0.5 + sum(term in doc for doc in documents)))
            for term in ("cat", "dog")
        }
        expected = []
        for key in range(0, len(documents), 2):
            tokens = documents[key]
            norm = 1.2 * (0.25 + 0.75 * len(tokens) / mean)
            score = sum(
                weights[term] * 2.2 * tokens.count(term) / (tokens.count(term) + norm)
                for term in weights
            )
            if score:
                expected.append((score, key))
        expected.sort(key=lambda result: (-result[0], result[1]))
        assert [row["id"] for row in actual] == [key for _, key in expected]
        assert [row["$dist"] for row in actual] == pytest.approx([score for score, _ in expected])


@pytest.mark.parametrize("value", [[], {}, 0, False, None])
def test_query_rejects_nonstring_consistency_levels(value):
    with pytest.raises(ValueError, match="consistency"):
        query([], {"consistency": {"level": value}, "rank_by": ["id", "asc"], "limit": 1}, {}, None)


def test_the_order_of_the_subqueries_does_not_decide_a_tie_of_a_fusion():
    """Check two documents with the ranks 1, 2 and 7, whose terms add up differently in another order."""
    ranks = {"a": (1, 2), "b": (2, 7), "c": (7, 1)}
    rows = [{"id": number} for number in range(1, 10)]
    for name, first in ranks.items():
        places = [*first, *(place for place in range(1, 10) if place not in first)]
        for row, place in zip(rows, places, strict=True):
            row[name] = place
    schema = {"id": "uint", "a": "int", "b": "int", "c": "int"}
    scores = set()
    for order in itertools.permutations(ranks):
        queries = [{"rank_by": [name, "asc"], "limit": 9} for name in order]
        body = {"queries": queries, "rerank_by": ["RRF"], "limit": 9}
        found = query(rows, body, schema, None)["results"][0]["rows"]
        tied = [(row["id"], row["$dist"]) for row in found if row["id"] < 3]
        assert [key for key, _ in tied] == [1, 2]
        scores.update(score for _, score in tied)
    assert len(scores) == 1
