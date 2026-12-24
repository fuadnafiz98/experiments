"""Vector storage precision and distances, computed in exact rational arithmetic."""

import math
from fractions import Fraction

# (significand bits including the implicit one, binary exponent of the smallest normal number)
_FORMATS = {"f32": (24, -126), "f16": (11, -14)}


def round_to(value, dtype):
    """Round half to even into an IEEE binary format, computed without struct or numpy."""
    if dtype == "i8":
        if value != int(value) or not -128 <= value <= 127:
            raise ValueError("i8 coordinates are integers in [-128, 127]")
        return int(value)
    bits, emin = _FORMATS[dtype]
    if value == 0:
        return float(value)
    _, exponent = math.frexp(value)
    quantum = Fraction(2) ** (max(exponent, emin + 1) - bits)
    return float(round(Fraction(value) / quantum) * quantum)


def stored(vector, dtype):
    return [round_to(x, dtype) for x in vector]


def euclidean_squared(a, b):
    return float(sum((Fraction(x) - Fraction(y)) ** 2 for x, y in zip(a, b, strict=True)))


def cosine_distance(a, b):
    """1 - cos(a, b); a zero vector on either side has similarity 0, i.e. distance 1."""
    dot = sum(Fraction(x) * Fraction(y) for x, y in zip(a, b, strict=True))
    norms = sum(Fraction(x) ** 2 for x in a) * sum(Fraction(y) ** 2 for y in b)
    if norms == 0:
        return 1.0
    similarity = float(dot) / math.sqrt(norms)
    return 1 - min(1.0, max(-1.0, similarity))


METRICS = {"cosine_distance": cosine_distance, "euclidean_squared": euclidean_squared}


def sparse_dot(weights, query):
    """Sum of the products over the dimensions that both sparse vectors have."""
    return float(
        sum(
            (Fraction(weights[d]) * Fraction(query[d]) for d in weights.keys() & query.keys()),
            Fraction(),
        )
    )


def late_interaction(vectors, queries, metric):
    """Sum over the query vectors of the distance to the closest vector of the document."""
    return math.fsum(min(METRICS[metric](vector, query) for vector in vectors) for query in queries)
