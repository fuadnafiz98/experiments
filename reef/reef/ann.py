"""ANN and kNN candidate planning over the IVF index, exact for the probed clusters."""

import math
import os
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np

from .config import index_settings as settings
from .deadline import check, checked
from .filters import candidate_safe, compile_filter
from .index_meta import DENSE, columns
from .ivf import _matrix
from .ranking import dense_distances, dense_query

# Tie margin added to a cutoff distance: relative to it, plus an absolute floor.
TIE_RELATIVE_MARGIN = 1e-9
TIE_ABSOLUTE_MARGIN = 1e-12
# Larger query components could make float64 distances overflow; such queries scan instead.
MAX_QUERY_COMPONENT = 1e100
# First payload fetch of a filtered walk: FETCH_CHUNK_PER_NEEDED rows per needed row, at least this.
MIN_FETCH_CHUNK = 256
FETCH_CHUNK_PER_NEEDED = 4
VECTOR_BATCH_ROWS = 512
JOINED = """SELECT ivf.key, vec FROM ivf JOIN vectors USING(name, col, key)
WHERE ivf.name=? AND ivf.col=? AND ivf.gen=?"""


class Fallback(Exception):
    """The ANN planner cannot answer exactly; the caller must scan."""


class VectorPlan(NamedTuple):
    """An ANN/kNN query part the vector index can answer."""

    column: str
    dims: int
    metric: str
    query: np.ndarray
    exact: bool
    needed: int


def probes(k):
    """Clusters to probe per generation of k clusters (REEF_ANN_PROBES: a count or `all`)."""
    override = os.getenv("REEF_ANN_PROBES")
    if override == "all":
        return k
    try:
        count = int(override)
    except (TypeError, ValueError):
        count = max(settings.min_probes, math.ceil(settings.probe_fraction * k))
    return max(1, min(k, count))


@dataclass
class _Probing:
    """Clusters of one generation in query-distance order, and how many are probed so far."""

    gen: int
    order: list
    count: int


class Candidates:
    """Distances from one query vector to a column's stored vectors, loaded cluster by cluster."""

    def __init__(self, db, name, col, dims, metric, query, exact):
        self.db, self.name, self.col = db, name, col
        self.dims, self.metric, self.query = dims, metric, query
        self.loaded = 0
        self.plans = []
        if exact:
            self.first = self._load("SELECT key,vec FROM vectors WHERE name=? AND col=?", (name, col))
            return
        parts = [self._load(JOINED, (name, col, 0))]
        for gen, k, data in db.execute(
            "SELECT gen,k,data FROM centroids WHERE name=? AND col=? ORDER BY gen", (name, col)
        ).fetchall():
            check()
            centroids = np.frombuffer(data, dtype="<f4").reshape(k, dims).astype(np.float64)
            order = np.argsort(dense_distances(centroids, query, metric), kind="stable").tolist()
            count = probes(k)
            self.plans.append(_Probing(gen, order, count))
            parts.append(self._clusters(gen, order[:count]))
        self.first = self._join(parts)

    def _load(self, sql, args):
        check()
        cursor = self.db.execute(sql, args)
        rows = []
        while batch := cursor.fetchmany(VECTOR_BATCH_ROWS):
            check()
            rows.extend(batch)
        self.loaded += len(rows)
        keys = [row[0] for row in rows]
        if not rows:
            return keys, np.zeros(0)
        matrix = _matrix([row[1] for row in rows], self.dims).astype(np.float64)
        check()
        distances = dense_distances(matrix, self.query, self.metric)
        check()
        if not np.isfinite(distances).all():
            raise Fallback
        return keys, distances

    def _clusters(self, gen, clusters):
        marks = ",".join("?" * len(clusters))
        return self._load(
            f"{JOINED} AND ivf.cluster IN ({marks})", (self.name, self.col, gen, *clusters)
        )

    @staticmethod
    def _join(parts):
        return [key for keys, _ in parts for key in keys], np.concatenate([d for _, d in parts])

    def expand(self):
        """Probe twice as many clusters per generation; None once every cluster was probed."""
        parts = []
        for plan in self.plans:
            if plan.count < len(plan.order):
                parts.append(self._clusters(plan.gen, plan.order[plan.count : 2 * plan.count]))
                plan.count = min(len(plan.order), 2 * plan.count)
        return self._join(parts) if parts else None


def _margin(distance):
    # Superset of the ties: the engine recomputes distances and orders the candidates exactly.
    return distance + abs(distance) * TIE_RELATIVE_MARGIN + TIE_ABSOLUTE_MARGIN


def plan(part, schema, metric):
    """The VectorPlan for a query part, or None when it needs the full scan."""
    from .query import _parse_limit

    if not isinstance(part, dict) or part.keys() & {
        "aggregate_by",
        "group_by",
        "compute_attributes",
        "distance_metric",
    }:
        return None
    rank = part.get("rank_by")
    if not isinstance(rank, list) or len(rank) != 3 or rank[1] not in ("ANN", "kNN"):
        return None
    found = columns(schema, metric).get(rank[0]) if isinstance(rank[0], str) else None
    if found is None:
        return None
    if any(key in part and type(part[key]) is not int for key in ("limit", "top_k", "offset")):
        return None
    limit, offset, per = _parse_limit(part, schema, required=True)
    if per is not None or not isinstance(rank[2], (list, str)):
        return None
    query = dense_query(rank[2], found.kind, DENSE.fullmatch(found.kind))
    # Keeps every float64 distance finite, as the exhaustive engine requires of all rows.
    if np.abs(query.astype(np.float64)).max() > MAX_QUERY_COMPONENT:
        return None
    return VectorPlan(rank[0], found.dims, found.metric, query, rank[1] == "kNN", limit + offset)


def select(source, part, schema, metric):
    """Candidate rows that contain the exact answer for the probed vectors, or raise Fallback."""
    try:
        planned = plan(part, schema, metric)
    except ValueError as exc:
        # The regular query engine validates filters before limits and query vectors.
        raise Fallback from exc
    if planned is None:
        raise Fallback
    test = None
    if (expr := part.get("filters")) is not None:
        test = compile_filter(expr, schema, allow_ref_new=False)
        if not candidate_safe(expr, schema):
            raise Fallback
    needed = planned.needed
    candidates = Candidates(
        source.db,
        source.name,
        planned.column,
        planned.dims,
        planned.metric,
        planned.query,
        planned.exact,
    )
    keys, distances = candidates.first
    try:
        if test is None:
            while len(keys) < needed and (more := candidates.expand()):
                keys, distances = keys + more[0], np.concatenate([distances, more[1]])
            if len(keys) > needed:
                cutoff = np.partition(distances, needed - 1)[needed - 1]
                keys = [key for key, keep in checked(zip(keys, distances <= _margin(cutoff))) if keep]
            return list(source.fetch(keys).values())
        return _walk(source, candidates, keys, distances, needed, test)
    finally:
        source.vectors += candidates.loaded


def _walk(source, candidates, keys, distances, needed, test):
    """Fetch payloads in distance order until the closest passing rows are settled."""
    passing = []
    chunk = max(FETCH_CHUNK_PER_NEEDED * needed, MIN_FETCH_CHUNK)
    fetched = 0
    while True:
        check()
        order = np.argsort(distances, kind="stable")
        position = 0
        while position < len(order):
            check()
            if len(passing) >= needed:
                bound = sorted(distance for distance, _ in passing)[needed - 1]
                if distances[order[position]] > _margin(bound):
                    return [row for _, row in passing]
            batch = order[position : position + chunk]
            position += len(batch)
            fetched += len(batch)
            if fetched > settings.filter_budget:
                raise Fallback
            chunk *= 2
            rows = source.fetch([keys[i] for i in batch])
            try:
                passing.extend(
                    (distances[i], rows[keys[i]])
                    for i in batch
                    if keys[i] in rows and test(rows[keys[i]])
                )
            except ValueError as exc:
                # Check the same rows as the exhaustive engine in its normal scan order.
                raise Fallback from exc
        if len(passing) >= needed or (more := candidates.expand()) is None:
            return [row for _, row in passing]
        keys, distances = more
