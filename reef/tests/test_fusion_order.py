"""Rank fusion orders documents by their exact scores, and equal ones by ascending ID."""

import math
import random
from fractions import Fraction

import pytest

from reef.query import query


def fused(legs, constant, weights):
    """Return the (ID, score) pairs of a fusion of `legs`, lists of integer IDs with the best first."""
    schema = {f"leg{number}": "uint" for number in range(len(legs))}
    rows = {key: {"id": key} for leg in legs for key in leg}
    for number, leg in enumerate(legs):
        for position, key in enumerate(leg):
            rows[key][f"leg{number}"] = len(leg) - position
    parts = [{"rank_by": ["Attribute", name], "limit": 100} for name in schema]
    options = {"rank_constant": constant, "weights": weights}
    body = {"queries": parts, "rerank_by": ["RRF", options], "limit": 100}
    (result,) = query(list(rows.values()), body, schema, None)["results"]
    return [(row["id"], row["$dist"]) for row in result["rows"]]


def terms(legs, constant, weights):
    """Return the exact contributions to the score of each document."""
    found = {}
    for leg, weight in zip(legs, weights, strict=True):
        for rank, key in enumerate(leg, 1):
            found.setdefault(key, []).append(Fraction(weight) / (constant + rank))
    return found


def test_equal_scores_from_other_ranks_are_in_the_order_of_the_ids():
    first = [15, 8, 23, 4, 5, 9, 3, 17, 22, 14, 0, 13, 19, 10, 20, 6, 18, 1]
    second = [8, 4, 23, 22, 3, 9, 20, 0, 10, 6, 17, 13]
    exact = {key: sum(parts) for key, parts in terms([first, second], 1, [1, 1]).items()}
    found = [key for key, _ in fused([first, second], 1, [1, 1])]
    assert found == sorted(exact, key=lambda key: (-exact[key], key))


def test_ranks_order_scores_that_round_to_the_same_float():
    found = fused([[3, 1, 2], [3, 1, 2]], 2**60, [1, 1])
    assert [key for key, _ in found] == [3, 1, 2]
    assert len({score for _, score in found}) == 1


@pytest.mark.parametrize("seed", range(4))
def test_random_fusions_have_the_exact_order_and_the_rounded_scores(seed):
    rng = random.Random(seed)
    for _ in range(150):
        ids = range(rng.randint(1, 25))
        legs = [rng.sample(ids, rng.randint(1, len(ids))) for _ in range(rng.randint(2, 6))]
        constant = rng.choice((1, 2, 10, 60, 2**60))
        weights = [rng.choice((0.1, 0.5, 1, 2, 3.25, 5e-324)) for _ in legs]
        parts = terms(legs, constant, weights)
        exact = {key: sum(values) for key, values in parts.items()}
        order = sorted(exact, key=lambda key: (-exact[key], key))
        expected = [(key, math.fsum(map(float, parts[key]))) for key in order]
        assert fused(legs, constant, weights) == expected
