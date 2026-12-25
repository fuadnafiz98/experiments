"""Compare RankingMerge.lean with the selection and fusion code of the query engine.

REEF_RANKING_SEED selects the random cases, REEF_RANKING_CASES their number per family, and
REEF_RANKING_STRICT=1 also fails on fusions in which rounding decides between equal scores.
"""

import math
import os
import random
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path
from unittest import mock

from reef import query, ranking, text_index

MODEL = Path(__file__).resolve().parent.parent / "proofs" / "RankingMerge.lean"
WEIGHTS = (0.5, 1, 2, 3.25)
LEGS = 6
SCHEMA = {
    "sparse": {"type": "{}f32", "sparse_knn": True},
    "vector": {"type": "[1]f32", "ann": True},
    "text": {"type": "string", "full_text_search": True},
    **{f"leg{number}": "uint" for number in range(LEGS)},
}
BM25 = ["text", "BM25", "x"]


def some_ids(rng, count):
    """Return distinct IDs of one type, ascending; the model names each by its position."""
    if rng.random() < 0.5:
        top = rng.choice((20, 1000, 2**64 - 1))
        return sorted({rng.randint(0, top) for _ in range(count)})
    return sorted(
        {"".join(rng.choices("019aZ-\u00e9\U0001f41f", k=rng.randint(1, 3))) for _ in range(count)}
    )


def some_scores(rng, count, lowest):
    """Return binary fractions, with many ties and zeros in most cases."""
    spread = rng.choice((1, 2, 4, 40, 4000))
    scale = rng.choice((1, 2, 8, 64))
    return [rng.randint(lowest * spread, spread) / scale for _ in range(count)]


def fraction(value):
    return "{}/{}".format(*value.as_integer_ratio())


def entries(scores, order):
    return " ".join(f"{fraction(scores[number])}:{number}" for number in order)


def parse(line, ids):
    """Return [(ID, exact score)] of one line of the model."""
    pairs = (word.split(":") for word in line.split())
    return [(ids[int(number)], Fraction(score)) for score, number in pairs]


def exactly(rows, ids, expected):
    """Whether (ID, score) pairs are those of the model, IDs with their types."""
    wanted = parse(expected, ids)
    return [(type(key), key, Fraction(score)) for key, score in rows] == [
        (type(key), key, score) for key, score in wanted
    ]


def answer(rows, body):
    result = query.query(rows, body, SCHEMA, "euclidean_squared")
    if "results" in result:
        (result,) = result["results"]
    return [(row["id"], row["$dist"]) for row in result["rows"]]


def some_rows(rng, lowest):
    ids = some_ids(rng, rng.randint(0, 30))
    order = list(range(len(ids)))
    rng.shuffle(order)
    return ids, order, some_scores(rng, len(ids), lowest)


def formula_case(rng):
    """Compare a page of a formula through `query`, `rank` and `_page`."""
    ids, order, scores = some_rows(rng, -1)
    limit, offset = rng.randint(1, 12), rng.choice((0, 0, 1, 5))
    rows = [{"id": ids[number], "sparse": {"0": scores[number]}} for number in order]
    body = {"rank_by": ["sparse", "SparseKNN", {"0": 1.0}], "limit": offset + limit}

    def check(expected):
        whole = answer(rows, body)
        return exactly(whole, ids, expected) and (
            answer(rows, body | {"limit": limit, "offset": offset}) == whole[offset:]
        )

    return f"rank|{offset + limit}|{entries(scores, order)}", check


def vector_case(rng):
    """Compare a page of a vector search through `query` and `_dense`."""
    ids, order, points = some_rows(rng, -1)
    limit, origin = rng.randint(1, 12), rng.randint(-3, 3) / 4
    distances = [(point - origin) ** 2 for point in points]
    rows = [{"id": ids[number], "vector": [points[number]]} for number in order]
    body = {"rank_by": ["vector", "kNN", [origin]], "limit": limit}
    return (
        f"near|{limit}|{entries(distances, order)}",
        lambda expected: exactly(answer(rows, body), ids, expected),
    )


def heap_case(rng):
    """Compare `bm25_page` and `rank` for the same BM25 scores."""
    ids, order, scores = some_rows(rng, 0)
    needed = rng.choice((0, 1, 1, 2, 3, 5, 8, 13, 40))
    by_id = dict(zip(ids, scores))

    def given(rows, *_, ids_only=False):
        return [by_id[row if ids_only else row["id"]] for row in rows]

    def check(expected):
        arriving = [ids[number] for number in order]
        with mock.patch.object(ranking, "_bm25", given):
            page = ranking.bm25_page(arriving, None, BM25, SCHEMA, needed)
            ranked = ranking.rank([{"id": key} for key in arriving], BM25, SCHEMA, None)
        whole = [(row["id"], score) for row, score in ranked[:needed]]
        return exactly(whole, ids, expected) and page == [str(key) for key, _ in whole]

    return f"heap|{needed}|{entries(scores, order)}", check


def batches_case(rng):
    """Compare the best of several batches of postings through `_single_term_winners`."""
    ids, order, scores = some_rows(rng, 0)
    needed = rng.choice((1, 1, 2, 3, 5, 8, 13, 40))
    cuts = sorted(rng.randint(0, len(order)) for _ in range(rng.randint(0, 6)))
    batches = [order[a:b] for a, b in zip([0, *cuts], [*cuts, len(order)], strict=True)]
    numeric = bool(ids) and type(ids[0]) is int

    def postings(*_):
        for batch in batches:
            yield [str(ids[number]) for number in batch], batch, [1] * len(batch)

    def given(frequencies, *_):
        return ranking.np.array([scores[int(number)] for number in frequencies], dtype=float)

    def check(expected):
        with (
            mock.patch.object(text_index, "_term_batches", postings),
            mock.patch.object(text_index, "bm25_term_scores", given),
        ):
            best = text_index._single_term_winners(None, BM25, "x", None, SCHEMA, numeric, needed)
        return exactly([(key, score) for key, score, _, _ in best], ids, expected) and all(
            ids[number] == key for key, _, number, _ in best
        )

    parts = ";".join(entries(scores, batch) for batch in batches)
    return f"merge|{needed}|{parts}", check


def some_legs(rng, ids, longest):
    """Return the rows of each subquery, best first, as positions in `ids`."""
    everything = range(len(ids))
    return [
        rng.sample(everything, rng.randint(0, min(longest, len(ids))))
        for _ in range(rng.randint(2, LEGS))
    ]


def fusion_request(ids, legs, order, constant, weights):
    """Return documents and a request whose subqueries return `legs`, in the sequence `order`."""
    rows = [{"id": key} for key in ids]
    for number, leg in enumerate(legs):
        for position, document in enumerate(leg):
            rows[document][f"leg{number}"] = len(leg) - position
    parts = [{"rank_by": ["Attribute", f"leg{number}"], "limit": 100} for number in order]
    options = {"rank_constant": constant, "weights": [weights[number] for number in order]}
    return rows, {"queries": parts, "rerank_by": ["RRF", options]}


def fusion_line(legs, constant, weights, offset, limit):
    parts = (
        f"{fraction(weight)}:{' '.join(map(str, leg))}"
        for weight, leg in zip(weights, legs, strict=True)
    )
    return f"fuse|{constant}|{offset}|{limit}|{';'.join(parts)}"


def fusion_case(rng):
    """Compare a page of a fusion with whole contributions, in two orders of the subqueries."""
    ids = some_ids(rng, rng.randint(1, 14))
    legs = some_legs(rng, ids, 8)
    constant = rng.choice((1, 2, 5, 10, 60))
    whole = math.lcm(*range(constant + 1, constant + 9))
    weights = [whole * rng.choice((1, 1, 2, 3)) for _ in legs]
    if whole * 3 * LEGS >= 2**53:
        raise AssertionError("Scores are not exact")
    limit, offset = rng.randint(1, 14), rng.choice((0, 0, 1, 4))
    order = list(range(len(legs)))
    orders = [order, rng.sample(order, len(order))]

    def check(expected):
        for order in orders:
            rows, body = fusion_request(ids, legs, order, constant, weights)
            rng.shuffle(rows)
            if not exactly(answer(rows, body | {"limit": limit, "offset": offset}), ids, expected):
                return False
        return True

    return fusion_line(legs, constant, weights, offset, limit), check


def rounded_case(rng, broken):
    """Compare a whole fusion with ordinary weights.

    Equal scores that rounding separates go to `broken`.
    """
    ids = some_ids(rng, rng.randint(1, 30))
    legs = some_legs(rng, ids, 20)
    constant = rng.choice((1, 10, 60, 60))
    weights = [rng.choice(WEIGHTS) for _ in legs] if rng.random() < 0.5 else [1] * len(legs)
    orders = [range(len(legs)), range(len(legs) - 1, -1, -1)]

    def check(expected):
        requests = [fusion_request(ids, legs, order, constant, weights) for order in orders]
        found, other = [answer(rows, body) for rows, body in requests]
        if found != other:
            return False
        exact = parse(expected, ids)
        scores = dict(exact)
        if len(found) != len(exact) or {key for key, _ in found} != scores.keys():
            return False
        if any(abs(Fraction(score) - scores[key]) > scores[key] / 2**50 for key, score in found):
            return False
        if [scores[key] for key, _ in found] != [score for _, score in exact]:
            return False
        if [key for key, _ in found] != [key for key, _ in exact]:
            broken.append((legs, constant, weights))
        return True

    return fusion_line(legs, constant, weights, 0, 100), check


def evaluate(lines):
    """Return the model's answer to each line."""
    with tempfile.TemporaryDirectory() as work:
        cases = Path(work) / "cases.txt"
        cases.write_text("".join(f"{line}\n" for line in lines))
        result = subprocess.run(
            [os.environ.get("LEAN", "lean"), "-DwarningAsError=true", "--run", str(MODEL), str(cases)],
            text=True,
            stdout=subprocess.PIPE,
            check=True,
        )
    answers = result.stdout.split("\n")[:-1]
    if len(answers) != len(lines):
        raise AssertionError(f"{len(answers)} answers to {len(lines)} cases")
    return answers


def main():
    seed = int(os.environ.get("REEF_RANKING_SEED", "5701"))
    count = int(os.environ.get("REEF_RANKING_CASES", "1500"))
    rng = random.Random(seed)
    broken = []
    families = {
        "formula pages": formula_case,
        "vector pages": vector_case,
        "heap pages": heap_case,
        "batched pages": batches_case,
        "exact fusions": fusion_case,
        "rounded fusions": lambda rng: rounded_case(rng, broken),
    }
    cases = [(name, *make(rng)) for name, make in families.items() for _ in range(count)]
    wrong = 0
    for (name, line, check), expected in zip(cases, evaluate([case[1] for case in cases]), strict=True):
        if not check(expected):
            wrong += 1
            if wrong <= 5:
                print(f"Different answer, {name}, {seed=}: {line}\n  Lean: {expected}", file=sys.stderr)
    if wrong:
        print(f"Lean and Python differ on {wrong} of {len(cases)} cases", file=sys.stderr)
        return 1
    print(
        f"Lean and the ranking code agree on {len(cases)} cases: {count} each of {', '.join(families)}"
    )
    print(
        f"Rounding, not the ID, decided between equal scores in {len(broken)} of {count} rounded fusions"
    )
    if broken and os.environ.get("REEF_RANKING_STRICT") == "1":
        legs, constant, weights = min(broken, key=lambda case: sum(map(len, case[0])))
        print(f"Smallest: {legs=} {constant=} {weights=}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
