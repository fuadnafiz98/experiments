"""Compare RankingMerge.lean with the selection and fusion code of the query engine.

REEF_RANKING_SEED selects the random cases and REEF_RANKING_CASES their number per family.
"""

import math
import os
import random
import subprocess
import sys
import tempfile
from collections import Counter
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from reef import query, ranking, text_index

MODEL = Path(__file__).resolve().parent.parent / "proofs" / "RankingMerge.lean"
WEIGHTS = (0.5, 1, 2, 3.25)
LEGS = 6
PARTS = 3
SCHEMA = {
    "sparse": {"type": "{}f32", "sparse_knn": True},
    "vector": {"type": "[1]f32", "ann": True},
    "text": {"type": "string", "full_text_search": True},
    **{f"leg{number}": "uint" for number in range(LEGS)},
    **{f"part{number}": {"type": "string", "full_text_search": True} for number in range(PARTS)},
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


def some_formula(rng, depth=0):
    """Return a formula of two or three parts and the same in the notation of the model."""
    if depth == 2 or depth and rng.random() < 0.4:
        number = rng.randrange(PARTS)
        return [f"part{number}", "BM25", "x"], str(number)
    if rng.random() < 0.3:
        weight = rng.choice((0, *WEIGHTS))
        clause, text = some_formula(rng, depth + 1)
        pair = [weight, clause] if rng.random() < 0.5 else [clause, weight]
        return ["Product", *pair], f"* {fraction(weight)} {text}"
    (first, one), (second, other) = some_formula(rng, depth + 1), some_formula(rng, depth + 1)
    op, sign = rng.choice((("Sum", "+"), ("Max", "^")))
    return [op, [first, second]], f"{sign} {one} {other}"


class GivenUnion:
    """A BM25Union whose scores are the lengths of the postings, divided by a scale."""

    def __init__(self, corpus, expr, schema, slots, exact_part=False):
        self.terms = ["x"]
        self.sums = ranking.CompensatedSums(slots)

    def add(self, term, slots, frequencies, lengths):
        """Add the given scores."""
        self.sums.add(slots, lengths / SCALE)

    def scores(self, used):
        """Return the scores of the first slots."""
        return self.sums.totals(used)


SCALE = 8


def combined_case(rng):
    """Compare the page of a formula of BM25 parts, with and without a filter, with `_combined_page`."""
    ids = some_ids(rng, rng.randint(0, 25))
    numeric = not ids or type(ids[0]) is int
    top = rng.choice((1, 2, 5, 400))
    parts = [[rng.randint(0, top) for _ in ids] for _ in range(PARTS)]
    formula, text = some_formula(rng)
    needed = rng.choice((1, 1, 2, 3, 5, 8, 13, 40))
    accepted = [n for n in range(len(ids)) if rng.random() < rng.choice((0.2, 0.8))]
    selected = None if rng.random() < 0.3 else SimpleNamespace(estimate=rng.choice((1, 10**6)))
    if selected is None:
        accepted = list(range(len(ids)))
    names = {str(ids[number]) for number in accepted}
    postings = []
    for part, scores in enumerate(parts):
        order = [number for number in range(len(ids)) if scores[number]]
        rng.shuffle(order)
        cut = rng.randint(0, len(order))
        for page in filter(None, (order[:cut], order[cut:])):
            keys = [str(ids[number]) for number in page]
            columns = keys, [1] * len(page), [scores[number] for number in page]
            postings.append((f"part{part}", None, ("x",) * len(page), *columns))
    words = {f"part{part}": text_index._Words({"x"}, set()) for part in range(PARTS)}
    source = SimpleNamespace(count=len(ids))
    schema = SCHEMA | {"id": "uint" if numeric else "string"}

    def check(expected):
        with (
            mock.patch.object(text_index, "_postings_of", lambda *_: postings),
            mock.patch.object(text_index, "_total", lambda *_: 1),
            mock.patch.object(text_index, "BM25Union", GivenUnion),
            mock.patch.object(text_index, "_tested", lambda _, __, keys: names & set(keys)),
            mock.patch.object(text_index, "_accepted", lambda *_: names),
            mock.patch.object(text_index, "MIN_TESTED_KEYS", rng.choice((1, 3, 256))),
            mock.patch.object(text_index, "MAX_TESTED_PAGE", rng.choice((0, 1000))),
        ):
            query = text_index._Query(formula, words, needed, None)
            page, _ = text_index._combined_page(source, query, schema, selected)
            scored, _ = text_index._score_formula(source, formula, words, schema)
        score_of = Counter()
        for key, score in zip(scored.keys, scored.scores.tolist(), strict=True):
            score_of[key] += score
        typed = [(int(key) if numeric else key, score_of[key]) for key in page]
        return exactly(typed, ids, expected)

    rows = " ".join(
        f"{','.join(fraction(scores[number] / SCALE) for scores in parts)}:{number}"
        for number in range(len(ids))
    )
    return f"formula|{needed}|{text}|{' '.join(map(str, accepted))}|{rows}", check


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


def rounded_case(rng):
    """Compare a whole fusion with ordinary weights, whose rows are in the exact order."""
    ids = some_ids(rng, rng.randint(1, 30))
    legs = some_legs(rng, ids, 20)
    constant = rng.choice((1, 10, 60, 60, 2**60))
    weights = [rng.choice(WEIGHTS) for _ in legs] if rng.random() < 0.5 else [1] * len(legs)
    orders = [range(len(legs)), range(len(legs) - 1, -1, -1)]

    def check(expected):
        requests = [fusion_request(ids, legs, order, constant, weights) for order in orders]
        found, other = [answer(rows, body) for rows, body in requests]
        if found != other:
            return False
        exact = parse(expected, ids)
        scores = dict(exact)
        if [key for key, _ in found] != [key for key, _ in exact]:
            return False
        return all(abs(Fraction(score) - scores[key]) <= scores[key] / 2**50 for key, score in found)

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
    families = {
        "formula pages": formula_case,
        "vector pages": vector_case,
        "heap pages": heap_case,
        "batched pages": batches_case,
        "combined pages": combined_case,
        "exact fusions": fusion_case,
        "rounded fusions": rounded_case,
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
