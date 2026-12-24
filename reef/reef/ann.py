"""ANN and kNN candidate planning over the IVF index, exact for the probed clusters."""

import math
import os
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np

from .attributes import needs_corpus
from .config import env_int
from .config import index_settings as settings
from .deadline import check, checked
from .filters import candidate_safe, compile_filter
from .index_meta import DENSE, columns
from .ivf import _matrix, stored_count
from .ranking import dense_distances, dense_query

# Tie margin added to a cutoff distance: relative to it, plus an absolute floor.
TIE_RELATIVE_MARGIN = 1e-9
TIE_ABSOLUTE_MARGIN = 1e-12
# Larger query components could make float64 distances overflow; such queries scan instead.
MAX_QUERY_COMPONENT = 1e100
# Above this many dimensions NumPy adds up the products of a cosine distance in several parts, and
# rounds a matrix of one row differently from one of several. The scan ranks all matching rows
# together, so a query for one row of a wider column plans for two.
STABLE_DIMS = 8192
# First payload fetch of a filtered walk: FETCH_CHUNK_PER_NEEDED rows per needed row, at least this.
MIN_FETCH_CHUNK = 256
FETCH_CHUNK_PER_NEEDED = 4
# Sidecar rows read and scored at a time, so a scan holds one batch plus the kept candidates.
SCAN_BATCH_ROWS = 8192
# ANN on a column of at most this many vectors is answered by the exact scan (0 disables).
# At 100k x 384 the exact scan takes about 0.4 s and 75 MB, and its recall is 1.0 on any data,
# while default probing reached only 0.31 recall@10 on independent Gaussian vectors.
EXACT_BELOW_VARIABLE = "REEF_ANN_EXACT_BELOW"
DEFAULT_EXACT_BELOW = 100_000
# Probing loads vectors by key through the IVF table, about 4x the cost per vector of the
# sequential exact scan (100k x 384: exact 388 ms, probing 10.4% of the column 165 ms). A probe
# set larger than this share of the column is therefore slower than the exact scan, and ANN
# scans exactly instead. Measurements: benchmarks/results/r3-gaussian-100k-sweep.json.
EXACT_PROBE_FRACTION = 0.25
EXACT = "SELECT key,vec FROM vectors WHERE name=? AND col=?"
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


def probe_override():
    """REEF_ANN_PROBES as a cluster count or `all`; None when unset or not a count."""
    override = os.getenv("REEF_ANN_PROBES")
    if override == "all":
        return override
    try:
        return int(override)
    except (TypeError, ValueError):
        return None


def probes(k):
    """Clusters to probe per generation of k clusters (REEF_ANN_PROBES: a count or `all`)."""
    override = probe_override()
    if override == "all":
        return k
    count = override
    if count is None:
        count = max(settings.min_probes, math.ceil(settings.probe_fraction * k))
    return max(1, min(k, count))


def exact_below():
    """Largest vector column whose ANN queries scan exactly (REEF_ANN_EXACT_BELOW; 0 disables)."""
    return env_int(EXACT_BELOW_VARIABLE, DEFAULT_EXACT_BELOW)


def exact_planned(db, name, col):
    """Whether an ANN query on the column uses the exact scan instead of probing IVF clusters.

    REEF_ANN_PROBES, when set, always probes. Otherwise a column of at most REEF_ANN_EXACT_BELOW
    vectors is scanned, and so is a column whose default probe set would load more than
    EXACT_PROBE_FRACTION of it (an untrained column loads all of it).
    """
    if probe_override() is not None:
        return False
    limit = exact_below()
    if limit and stored_count(db, name, col) <= limit:
        return True
    newest = db.execute(
        "SELECT k FROM centroids WHERE name=? AND col=? ORDER BY gen DESC LIMIT 1", (name, col)
    ).fetchone()
    return newest is None or probes(newest[0]) > EXACT_PROBE_FRACTION * newest[0]


@dataclass
class _Probing:
    """Clusters of one generation in query-distance order, and how many are probed so far."""

    gen: int
    order: list
    count: int


class Candidates:
    """Distances from one query vector to a column's stored vectors, loaded cluster by cluster."""

    def __init__(self, db, name, col, dims, metric, query, exact, keep=None):
        """Score the exact scan or the first probes; with `keep`, hold only that many nearest."""
        self.db, self.name, self.col = db, name, col
        self.dims, self.metric, self.query = dims, metric, query
        self.keep = keep
        self.loaded = 0
        self.plans = []
        if exact:
            self.first = self._load(EXACT, (name, col))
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

    def _scored(self, cursor):
        """(keys, float64 distances) for each batch of SCAN_BATCH_ROWS rows of a (key, vec) cursor."""
        while rows := cursor.fetchmany(SCAN_BATCH_ROWS):
            check()
            self.loaded += len(rows)
            matrix = _matrix([row[1] for row in rows], self.dims).astype(np.float64)
            check()
            distances = dense_distances(matrix, self.query, self.metric)
            check()
            if not np.isfinite(distances).all():
                raise Fallback
            yield [row[0] for row in rows], distances

    def _load(self, sql, args):
        """Keys and distances of the rows `sql` selects, in its order, pruned to `keep` per batch."""
        check()
        keys, parts = [], []
        for batch_keys, batch_distances in self._scored(self.db.execute(sql, args)):
            keys += batch_keys
            parts.append(batch_distances)
            if self.keep is not None and len(keys) > self.keep:
                keys, kept = nearest(keys, np.concatenate(parts), self.keep)
                parts = [kept]
        return keys, np.concatenate(parts) if parts else np.zeros(0)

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


def nearest(keys, distances, count):
    """The `count` nearest keys and every key within the tie margin of them, in input order.

    Pruning batch by batch keeps the same set as pruning once at the end: the running cutoff only
    falls, and every key dropped is beyond the margin of a cutoff at least as large as the final one.
    """
    if len(keys) <= count:
        return keys, distances
    cutoff = np.partition(distances, count - 1)[count - 1]
    kept = distances <= _margin(cutoff)
    return [key for key, keep in checked(zip(keys, kept)) if keep], distances[kept]


def plan(part, schema, metric):
    """The VectorPlan for a query part, or None when it needs the full scan."""
    from .query import _parse_limit

    if not isinstance(part, dict) or part.keys() & {
        "aggregate_by",
        "group_by",
        "distance_metric",
    }:
        return None
    if needs_corpus(part):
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
    needed = limit + offset
    if found.metric == "cosine_distance" and found.dims > STABLE_DIMS:
        needed = max(needed, 1 if "wide-vector" in settings.disabled else 2)
    return VectorPlan(rank[0], found.dims, found.metric, query, rank[1] == "kNN", needed)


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
    exact = planned.exact or exact_planned(source.db, source.name, planned.column)
    candidates = Candidates(
        source.db,
        source.name,
        planned.column,
        planned.dims,
        planned.metric,
        planned.query,
        exact,
        # A filtered walk needs every distance; otherwise only the nearest `needed` can be returned.
        keep=needed if test is None else None,
    )
    try:
        keys, distances = candidates.first
        if test is None:
            while len(keys) < needed and (more := candidates.expand()):
                keys, distances = keys + more[0], np.concatenate([distances, more[1]])
            keys, _ = nearest(keys, distances, needed)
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
            check()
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
