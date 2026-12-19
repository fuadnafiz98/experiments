"""Measure the live search path against an exhaustive scan of the same snapshot."""

import random

from . import index, readers
from .config import env_int
from .deadline import checked
from .query import query
from .schema import _vector_values
from .source import IndexedSource
from .store import encode

RECALL_FIELDS = frozenset({"num", "top_k", "filters", "rank_by", "include_ground_truth"})
MAX_NUM = 100
MAX_TOP_K = 10_000
# Sample size and result depth when the request leaves them out (num is 1 for a given rank_by).
DEFAULT_NUM = 25
DEFAULT_TOP_K = 10
DEFAULT_MAX_ROWS = 10_000
DEFAULT_MAX_RESULT_BYTES = 4 * 1024**2


def max_rows():
    """Largest num * top_k a recall may request (REEF_RECALL_MAX_ROWS)."""
    return env_int("REEF_RECALL_MAX_ROWS", DEFAULT_MAX_ROWS, minimum=1)


def max_result_bytes():
    """Largest encoded recall result kept or returned (REEF_RECALL_MAX_RESULT_BYTES)."""
    return env_int("REEF_RECALL_MAX_RESULT_BYTES", DEFAULT_MAX_RESULT_BYTES, minimum=1)


def validate(body):
    """Check a recall request before any work or storage; return (num, top_k)."""
    unknown = body.keys() - RECALL_FIELDS
    if unknown:
        raise ValueError(f"Unknown recall field {sorted(unknown)[0]!r}")
    rank = body.get("rank_by")
    num = body.get("num")
    if num is None:
        num = 1 if rank is not None else DEFAULT_NUM
    if type(num) is not int or not 1 <= num <= MAX_NUM or (rank is not None and num != 1):
        raise ValueError("Invalid recall sample size")
    top_k = body.get("top_k")
    if top_k is None:
        top_k = DEFAULT_TOP_K
    if type(top_k) is not int or not 1 <= top_k <= MAX_TOP_K:
        raise ValueError(f"Recall top_k must be an integer from 1 to {MAX_TOP_K}")
    if num * top_k > max_rows():
        raise ValueError(f"Recall num * top_k must not exceed {max_rows()}")
    if type(body.get("include_ground_truth", False)) is not bool:
        raise ValueError("include_ground_truth must be boolean")
    return num, top_k


def evaluate(store, db, name, body):
    """Average recall of the namespace's ANN answers against exhaustive kNN, as the recall endpoint returns it."""
    info = store.info(db, name)
    num, top_k = validate(body)
    rank = body.get("rank_by")
    # Ground truth is an exhaustive scan of decoded rows, independent of the index under test.
    rows = list(store.documents(db, name))
    if rank is None:
        vectors = [row["vector"] for row in checked(rows) if row.get("vector")]
        if not vectors:
            raise ValueError("No vectors to sample")
        searches = [["vector", "ANN", vec] for vec in random.choices(vectors, k=num)]
    elif (
        isinstance(rank, list)
        and len(rank) == 3
        and isinstance(rank[0], str)
        and rank[1] in ("ANN", "kNN", "VectorDist")
    ):
        searches = [[rank[0], "ANN", _vector_values(rank[2])]]
    else:
        raise ValueError("Expected a vector ranking")
    pinned = db.execute("SELECT 1 FROM pins WHERE name=?", (name,)).fetchone()
    indexed = not pinned and index.indexed(db, info)
    ann_count = exact_count = 0
    recall = 0.0
    truth = []
    for expr in checked(searches, interval=1):
        spec = {
            "rank_by": expr,
            "filters": body.get("filters"),
            "top_k": top_k,
            "include_attributes": [expr[0]],
        }
        exact = query(
            rows, {**spec, "rank_by": [expr[0], "kNN", expr[2]]}, info["schema"], info["metric"]
        )["rows"]
        if indexed:
            actual = query(IndexedSource(store, db, info), spec, info["schema"], info["metric"])
        else:
            split = readers.partitioned(store, db, info, spec)
            actual = split[0] if split else query(rows, spec, info["schema"], info["metric"])
        actual = actual["rows"]
        ids = {row["id"] for row in exact}
        recall += (
            len(ids.intersection(row["id"] for row in actual)) / len(ids) if ids else float(not actual)
        )
        ann_count += len(actual)
        exact_count += len(exact)
        if body.get("include_ground_truth"):
            truth.append({"query_vector": expr[2], "nearest_neighbors": exact})
    result = {
        "avg_ann_count": ann_count / num,
        "avg_exhaustive_count": exact_count / num,
        "avg_recall": recall / num,
    }
    if truth:
        result["ground_truth"] = truth
    if len(encode(result)) > max_result_bytes():
        raise ValueError(
            f"Recall result exceeds {max_result_bytes()} bytes; lower num or top_k or omit include_ground_truth"
        )
    return result
