"""Measure the live search path against an exhaustive scan of the same snapshot."""

import random
from contextlib import closing
from operator import itemgetter

from . import ann, bodies, ivf, readers
from .config import env_int
from .deadline import check, checked
from .index_meta import columns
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
# Column sampled for query vectors when the request has no rank_by.
SAMPLE_COLUMN = "vector"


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
    token = ann.sampled.set(False)
    try:
        return _evaluate(store, db, name, body)
    finally:
        ann.sampled.reset(token)


def _evaluate(store, db, name, body):
    info = store.info(db, name)
    num, top_k = validate(body)
    rank = body.get("rank_by")
    if rank is not None and not (
        isinstance(rank, list)
        and len(rank) == 3
        and isinstance(rank[0], str)
        and rank[1] in ("ANN", "kNN", "VectorDist")
    ):
        raise ValueError("Expected a vector ranking")
    indexed = readers.through_index(db, info, readers.pin_of(db, name))
    column = rank[0] if rank is not None else SAMPLE_COLUMN
    # Indexed columns sample and score from the float32 sidecar; others decode every document.
    sidecar = columns(info["schema"], info["metric"]).get(column) if indexed else None
    rows = None if sidecar else list(store.documents(db, name))
    if rank is not None:
        searches = [[column, "ANN", _vector_values(rank[2])]]
    else:
        vectors = _sidecar_sample(db, name, num, sidecar.dims) if sidecar else _row_sample(rows, num)
        if not vectors:
            raise ValueError("No vectors to sample")
        searches = [[column, "ANN", vector] for vector in vectors]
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
        knn = {**spec, "rank_by": [expr[0], "kNN", expr[2]]}
        exact = _sidecar_truth(store, db, info, knn) if sidecar else None
        if exact is None:
            if rows is None:
                rows = list(store.documents(db, name))
            exact = query(rows, knn, info["schema"], info["metric"])["rows"]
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


def _row_sample(rows, num):
    """`num` SAMPLE_COLUMN values drawn with replacement from decoded rows; empty when none exist."""
    vectors = [row[SAMPLE_COLUMN] for row in checked(rows) if row.get(SAMPLE_COLUMN)]
    return random.choices(vectors, k=num) if vectors else []


def _sidecar_sample(db, name, num, dims=None):
    """`num` stored SAMPLE_COLUMN vectors drawn with replacement from the index; empty when none exist.

    Their number of dimensions may be left out if the index holds the vectors itself.
    """
    check()
    params = (name, SAMPLE_COLUMN)
    count = ivf.stored_count(db, *params)
    if not count:
        return []
    # Draw in the same index order as the original key list, then resolve ordinals in one pass.
    ordinals = random.choices(range(count), k=num)
    keys = [None] * num
    with closing(
        db.execute("SELECT key FROM ivf INDEXED BY ivf_keys WHERE name=? AND col=? ORDER BY key", params)
    ) as cursor:
        rows = enumerate(checked(cursor))
        current = -1
        for sample, ordinal in sorted(enumerate(ordinals), key=itemgetter(1)):
            while current < ordinal:
                row = next(rows, None)
                if row is None:
                    raise ValueError("Recall sample exceeds the indexed vector count")
                current, (key,) = row
            keys[sample] = key
    read = bodies.resolved(db, f"SELECT vec FROM {ivf.VECTORS} AND key=?")
    return [
        bodies.vector(db.execute(read, (name, SAMPLE_COLUMN, key)).fetchone()[0], dims).tolist()
        for key in checked(keys, interval=1)
    ]


def exact_ids(store, db, info, part):
    """The IDs of the exact answer to a vector search, or None when only its documents can tell.

    For part = {rank_by, limit} and possibly filters. Leaves no column in memory: the columns that
    queries do not scan are the large ones, and would push out those they do.
    """
    found = _sidecar_truth(store, db, info, part, whole=False)
    return None if found is None else [row["id"] for row in found]


def _sidecar_truth(store, db, info, knn, whole=True):
    """Exact kNN rows from the bounded sidecar scan, or None when that scan cannot answer.

    Unless `whole`, for a query that returns no attribute, and the column is not cached.

    The scan never reads the IVF clusters, so the ground truth stays independent of the ANN
    answer being measured; only documents the filter or the result needs are fetched.
    """
    schema, metric = info["schema"], info["metric"]
    source = IndexedSource(store, db, info)
    try:
        candidates = ann.select(source, knn, schema, metric, cached=whole)
    except ann.Fallback:
        return None
    # Below, the engine runs on plain rows, which have to hold the vectors it returns.
    if whole:
        candidates = source.complete(candidates, lambda name: True)
    return query(candidates, knn, schema, metric)["rows"]
