"""Measure the live search path against an exhaustive scan of the same snapshot."""

import random

from . import index, readers
from .query import query
from .schema import _vector_values
from .source import IndexedSource


def evaluate(store, db, name, body):
    info = store.info(db, name)
    rank = body.get("rank_by")
    num = body.get("num")
    if num is None:
        num = 1 if rank is not None else 25
    if type(num) is not int or not 1 <= num <= 100 or (rank is not None and num != 1):
        raise ValueError("Invalid recall sample size")
    if type(body.get("include_ground_truth", False)) is not bool:
        raise ValueError("include_ground_truth must be boolean")
    rows = list(store.documents(db, name))
    if rank is None:
        vectors = [row["vector"] for row in rows if row.get("vector")]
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
    ann_count = exact_count = 0
    recall = 0.0
    truth = []
    for expr in searches:
        spec = {
            "rank_by": expr,
            "filters": body.get("filters"),
            "top_k": body.get("top_k", 10),
            "include_attributes": [expr[0]],
        }
        exact = query(
            rows, {**spec, "rank_by": [expr[0], "kNN", expr[2]]}, info["schema"], info["metric"]
        )["rows"]
        pinned = db.execute("SELECT 1 FROM pins WHERE name=?", (name,)).fetchone()
        if not pinned and index.indexed(db, info):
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
    return result
