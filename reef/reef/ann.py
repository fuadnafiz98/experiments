"""ANN and kNN candidate planning over the IVF index, exact for the probed clusters.

By default a column is scanned exactly if it is in memory or fits there beside the columns in use
(vector_cache.py), or if it has at most DEFAULT_EXACT_BELOW vectors. Others are probed, because reading
a whole column from the database for every search costs several times as much. If REEF_ANN_EXACT_BELOW
is set, that number of vectors decides alone. Probing costs more per vector than the scan, so a probe
set above EXACT_PROBE_FRACTION of the column is scanned too.

Probing finds little in data without clusters. So the first probes of a column are tried on some of
its own vectors, and it is scanned if they find less than PROBED_RECALL of the right answers. A search
gives such a trial at most TRIAL_SECONDS and half of the time it has left. If that is not enough, the
column is probed, and a later search tries again only if it has twice the time.

Recall falls when few of the probed vectors pass the filter for the size of the page. Unless
REEF_ANN_PROBES fixes the number of clusters, a search therefore probes on until about OVERSAMPLE
times the page passes. A filter that the index can test and that matches no more documents than the
first probes hold is answered exactly from its matches.

A query with a component above MAX_QUERY_COMPONENT scans, since its float64 distances could
overflow. Above STABLE_DIMS dimensions NumPy rounds a matrix of one row differently from one of
several, so a query for one row plans for two.
"""

import math
import os
from contextvars import ContextVar
from dataclasses import dataclass
from enum import Enum
from itertools import batched
from time import monotonic
from typing import NamedTuple

import numpy as np

from . import bodies, bulk, vector_cache
from .attributes import listed_ids, needs_corpus, select_keys
from .config import env_int
from .config import index_settings as settings
from .deadline import QueryTimeout, check, checked, query_deadline, remaining
from .filters import candidate_safe, compile_filter
from .index_meta import DENSE, columns, state_stamp
from .ivf import PLACES, SCAN, VECTORS, _matrix, stored_count
from .ranking import dense_distances, dense_query
from .schema import type_of

TIE_RELATIVE_MARGIN = 1e-9
TIE_ABSOLUTE_MARGIN = 1e-12
MAX_QUERY_COMPONENT = 1e100
STABLE_DIMS = 8192
MIN_FETCH_CHUNK = 256
FETCH_CHUNK_PER_NEEDED = 4
KEY_BATCH = 1000
SCAN_BATCH_ROWS = 1024
EXACT_BELOW_VARIABLE = "REEF_ANN_EXACT_BELOW"
DEFAULT_EXACT_BELOW = 10_000
PROBED_RECALL = 0.93
TRIAL_ROWS = 20_000
TRIAL_SHARE = 0.1
TRIAL_NEIGHBOURS = 10
TRIAL_TESTS = 160
TRIAL_SECONDS = 5.0
EXACT_PROBE_FRACTION = 0.25
SAMPLED_FRACTION = 0.28
SAMPLE_CLUSTERS = 64
SAMPLE_CLUSTER_KEYS = 8
CLUSTER = "ivf WHERE name=? AND col=? AND gen=? AND cluster=?"
OVERSAMPLE = 20
MIN_GROWTH = 1.25
JOINED = """SELECT ivf.key, vec FROM ivf JOIN vectors USING(name, col, key)
WHERE ivf.name=? AND ivf.col=? AND ivf.gen=?"""


HUGE_QUERY = "a component of the query vector is too large for the vector index"
UNSAFE_FILTER = "the filter fails for some documents, and only reading them tells which"


sampled = ContextVar("reef_ann_sampled", default=True)


class Fallback(Exception):
    """The ANN planner cannot answer exactly; the caller must scan.

    `reason` says why if the request and the schema alone do not.
    """

    def __init__(self, reason=None):
        super().__init__(reason)
        self.reason = reason


class Way(Enum):
    """How an ANN query compares the vectors of a column."""

    SCAN = "all of them"
    MEMORY = "all of them, if the column is in memory or this query loads it"
    PROBE = "those of the nearest clusters"
    MISSED = "all of them, because probing finds too few of the right ones"


class Stub(dict):
    """A document of which only the ID and the ranked vector are known; see IndexedSource.complete."""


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
    """Largest vector column that is scanned wherever it is (REEF_ANN_EXACT_BELOW; 0 disables)."""
    return env_int(EXACT_BELOW_VARIABLE, DEFAULT_EXACT_BELOW)


def exact_planned(db, name, col):
    """Whether an ANN query on the column scans it even if it has to be read from the database.

    REEF_ANN_PROBES, when set, always probes. Otherwise a column of at most REEF_ANN_EXACT_BELOW
    vectors is scanned, and so is a column whose probe set would load more than EXACT_PROBE_FRACTION of it
    (an untrained column loads all of it).
    """
    if probe_override() is not None:
        return False
    limit = exact_below()
    if limit and stored_count(db, name, col) <= limit:
        return True
    k = newest_clusters(db, name, col)
    return k is None or probes(k) > EXACT_PROBE_FRACTION * k


def way(source, name, dims, trial=True):
    """The Way of an ANN query on a column of an IndexedSource.

    Without `trial`, probing is taken for good enough on a column on which it was not tried yet.
    """
    if exact_planned(source.db, source.name, name):
        return Way.SCAN
    if probe_override() is not None or os.environ.get(EXACT_BELOW_VARIABLE, "").strip():
        return Way.PROBE
    if vector_cache.in_memory(source, name, dims):
        return Way.MEMORY
    return _way_without_memory(source, name, dims, trial)


def _way_without_memory(source, name, dims, trial=True):
    return Way.PROBE if _probes_find_enough(source, name, dims, trial) else Way.MISSED


def answered_exactly(source, part, schema, planned):
    """Whether a search is expected to compare every vector that can be on its page.

    No vector is read to tell. So it may be wrong where only the search finds out.
    """
    if planned.exact or way(source, planned.column, planned.dims, trial=False) is not Way.PROBE:
        return True
    if probe_override() is not None:
        return False
    selected, _ = _membership(source, part, schema)
    if _few_members(source, planned, selected) is not None:
        return True
    return OVERSAMPLE * planned.needed > _most_probed(source, planned)


def _probes_find_enough(source, name, dims, trial):
    """Whether the first probes reach PROBED_RECALL, tried once per training of a column and process.

    True as long as it is not known.
    """
    column = columns(source.info["schema"], source.info["metric"])[name]
    stamp, trained = state_stamp(source.db, source.name), _newest(source.db, source.name, name)
    key = stamp and stamp[:2], trained
    check()
    seconds = max(0, min(TRIAL_SECONDS, remaining() / 2)) if trial else 0
    with vector_cache.trial(source, name, key, seconds) as found:
        if found is None:
            return True
        if found.share is None and seconds > 2 * found.spent:
            started = monotonic()
            try:
                with query_deadline(seconds):
                    found.share = _tried(source, name, dims, column.metric)
            except QueryTimeout:
                check()
            finally:
                found.spent = monotonic() - started
        return found.share is None or found.share >= PROBED_RECALL


def _tried(source, name, dims, metric):
    """The share of the nearest neighbours of stored vectors that the first probes contain.

    The neighbours are sought in an even sample of the column. The nearest few in a tenth of the
    column are as far away on average as the nearest TRIAL_NEIGHBOURS in all of it.
    """
    db, place = source.db, (source.name, name)
    keys = bulk.keys(db, f"{VECTORS}", place)
    size = min(len(keys), max(TRIAL_ROWS, int(TRIAL_SHARE * len(keys))))
    near = max(1, round(TRIAL_NEIGHBOURS * size / len(keys)))
    places = np.linspace(0, len(keys) - 1, math.ceil(TRIAL_TESTS / near)).astype(np.int64)
    asked = [keys[at] for at in dict.fromkeys(places.tolist())]
    vectors = _stored_vectors(db, *place, dims, asked, None)
    queries = np.array([vectors[key] for key in asked], dtype=np.float64)
    among = [keys[at] for at in np.linspace(0, len(keys) - 1, size).astype(np.int64).tolist()]
    best = [([], np.zeros(0))] * len(asked)
    for group in batched(among, SCAN_BATCH_ROWS):
        check()
        found = _stored_vectors(db, *place, dims, group, None)
        matrix, group_keys = np.array([*found.values()]), [*found]
        for number, distances in enumerate(_estimated(matrix, queries, metric)):
            kept, kept_distances = best[number]
            nearer = np.argsort(distances)[: near + 1]
            merged = [*kept, *(group_keys[at] for at in nearer.tolist())]
            every = np.concatenate([kept_distances, distances[nearer]])
            order = [at for at in np.argsort(every).tolist() if merged[at] != asked[number]][:near]
            best[number] = [merged[at] for at in order], every[order]
    return _share_probed(source, name, dims, metric, queries, [found for found, _ in best])


def _estimated(matrix, queries, metric):
    """Float32 distances of the rows of a matrix from each query, or what sorts like them."""
    queries = queries.astype(np.float32)
    products = queries @ matrix.T
    if metric == "euclidean_squared":
        return np.einsum("ij,ij->i", matrix, matrix) - 2 * products
    norms = np.linalg.norm(matrix, axis=1)
    return -np.divide(products, norms, where=norms > 0, out=np.zeros_like(products))


def _share_probed(source, name, dims, metric, queries, neighbours):
    """The share of the `neighbours`, a list of keys per query, that lie in its first probes."""
    db, place = source.db, (source.name, name)
    wanted = {key for found in neighbours for key in found}
    rows = select_keys(db, "key,gen,cluster", PLACES, place, wanted)
    clusters = {key: (gen, cluster) for key, gen, cluster in rows}
    probed = [set() for _ in neighbours]
    for gen, k, data in db.execute(
        "SELECT gen,k,data FROM centroids WHERE name=? AND col=?", place
    ).fetchall():
        centroids = np.frombuffer(data, dtype="<f4").reshape(k, dims).astype(np.float64)
        for query, near in zip(queries, probed):
            check()
            order = np.argsort(dense_distances(centroids, query, metric), kind="stable")
            near.update((gen, cluster) for cluster in order[: probes(k)].tolist())
    hits = [
        clusters[key][0] == 0 or clusters[key] in near
        for found, near in zip(neighbours, probed)
        for key in found
    ]
    return sum(hits) / max(1, len(hits))


def newest_clusters(db, name, col):
    """The number of clusters in the newest generation of a column, or None before its training."""
    newest = _newest(db, name, col)
    return newest and newest[1]


def _newest(db, name, col):
    """(number, clusters) of the newest generation of a column, or None before its training."""
    return db.execute(
        "SELECT gen,k FROM centroids WHERE name=? AND col=? ORDER BY gen DESC LIMIT 1", (name, col)
    ).fetchone()


@dataclass
class _Probing:
    """Clusters of one generation in query-distance order, and how many are probed so far."""

    gen: int
    order: list
    count: int


class Candidates:
    """Distances from one query vector to a column's stored vectors, loaded cluster by cluster."""

    def __init__(self, source, planned, exact, keep=None, cached=True, load=False):
        """Score the exact scan or the first probes; with `keep`, hold only that many nearest.

        Unless `cached`, a scan does not leave the column in memory for later queries. With `load` it
        raises _ProbeInstead if it cannot do that.
        """
        self.db, self.name, self.col = source.db, source.name, planned.column
        self.dims, self.metric, self.query = planned.dims, planned.metric, planned.query
        self.keep = keep
        self.loaded = 0
        self.plans = []
        self.view = None
        if exact:
            self.first = self._scan(source, cached, load)
            return
        parts = [self._load(JOINED, (self.name, self.col, 0))]
        for gen, k, data in self.db.execute(
            "SELECT gen,k,data FROM centroids WHERE name=? AND col=? ORDER BY gen",
            (self.name, self.col),
        ).fetchall():
            check()
            centroids = np.frombuffer(data, dtype="<f4").reshape(k, self.dims).astype(np.float64)
            distances = dense_distances(centroids, self.query, self.metric)
            order = np.argsort(distances, kind="stable").tolist()
            count = probes(k)
            self.plans.append(_Probing(gen, order, count))
            parts.append(self._clusters(gen, order[:count]))
        self.first = self._join(parts)

    def _scan(self, source, cached, load):
        """Keys and distances of the whole column in key order, from memory if it is there.

        From memory and without `keep` they are a vector_cache.Ranking.
        """
        if self.dims > STABLE_DIMS:
            if load:
                raise _ProbeInstead
            return self._load(SCAN, (self.name, self.col))
        self.view = vector_cache.view(source, self.col)
        if self.view is None and not cached:
            return self._load(SCAN, (self.name, self.col))
        if self.view is None:
            with vector_cache.loading(source, self.col, self.dims) as collected:
                if collected is None and load:
                    raise _ProbeInstead
                return self._load(SCAN, (self.name, self.col), collected)
        self.loaded += len(self.view.keys)
        ranking = vector_cache.Ranking(self.view, self.query, self.metric)
        if self.keep is None:
            return ranking
        places, distances = ranking.nearest(self.keep, _margin)
        if not np.isfinite(distances).all():
            raise Fallback
        return nearest([self.view.keys[place] for place in places.tolist()], distances, self.keep)

    def vectors(self, keys):
        """{key: float32 vector} of those `keys` that have one."""
        return _stored_vectors(self.db, self.name, self.col, self.dims, keys, self.view)

    def _scored(self, cursor, collected):
        """(keys, float64 distances) for each batch of SCAN_BATCH_ROWS rows of a (key, vec) cursor.

        The vectors are added to `collected`, a vector_cache._Loading, if that is not None.
        """
        while rows := cursor.fetchmany(SCAN_BATCH_ROWS):
            check()
            self.loaded += len(rows)
            keys = [row[0] for row in rows]
            matrix = _matrix([row[1] for row in rows], self.dims)
            if collected is not None:
                collected.add(keys, matrix)
            matrix = matrix.astype(np.float64)
            check()
            distances = dense_distances(matrix, self.query, self.metric)
            check()
            if not np.isfinite(distances).all():
                raise Fallback
            yield keys, distances

    def _load(self, sql, args, collected=None):
        """Keys and distances of the rows `sql` selects, in its order, pruned to `keep` per batch."""
        check()
        sql = bodies.resolved(self.db, sql)
        keys, parts = [], []
        for batch_keys, batch_distances in self._scored(self.db.execute(sql, args), collected):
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

    def expand(self, growth=2):
        """Probe `growth` times as many clusters per generation; None once every cluster was probed."""
        parts = []
        for plan in self.plans:
            if plan.count < len(plan.order):
                count = min(len(plan.order), max(plan.count + 1, math.ceil(growth * plan.count)))
                parts.append(self._clusters(plan.gen, plan.order[plan.count : count]))
                plan.count = count
        return self._join(parts) if parts else None


def _margin(distance):
    """The largest distance that may tie with a cutoff distance.

    The result is a superset of the ties: the engine recomputes the distances and orders the
    candidates exactly.
    """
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
    """The VectorPlan for a query part, or None (or a Fallback) when it needs the full scan."""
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
    if np.abs(query.astype(np.float64)).max() > MAX_QUERY_COMPONENT:
        raise Fallback(HUGE_QUERY)
    needed = limit + offset
    if found.metric == "cosine_distance" and found.dims > STABLE_DIMS:
        needed = max(needed, 1 if "wide-vector" in settings.disabled else 2)
    return VectorPlan(rank[0], found.dims, found.metric, query, rank[1] == "kNN", needed)


def prepare(part, schema, metric):
    """(VectorPlan, compiled filter or None) of a query part, or raise Fallback.

    No document can make the returned filter fail. An invalid filter falls back, because the engine
    reports it before a wrong limit or query vector.
    """
    planned = _planned(part, schema, metric)
    return planned, _tested(part, schema)


def _planned(part, schema, metric):
    """What plan() returns, or a Fallback in place of None and of an error."""
    try:
        planned = plan(part, schema, metric)
    except ValueError as exc:
        raise Fallback from exc
    if planned is None:
        raise Fallback
    return planned


def _tested(part, schema):
    """The compiled filter of a query part, which no document can make fail, or None without one."""
    if (expr := part.get("filters")) is None:
        return None
    test = compile_filter(expr, schema, allow_ref_new=False)
    if not candidate_safe(expr, schema):
        raise Fallback(UNSAFE_FILTER)
    return test


def _membership(source, part, schema):
    """(exact Predicate or None, compiled filter or None) of the filter of a query part.

    In place of a Predicate, a list of IDs gives a _Listed. A filter that has either is valid and
    safe, so it is not compiled again. Both are None if the part has no filter.
    """
    selected, expr = None, part.get("filters")
    if expr is not None and "vector-membership" not in settings.disabled:
        ids = listed_ids(expr, schema)
        selected = source._exact_predicate(expr, schema) if ids is None else _Listed(ids)
    return selected, _tested(part, schema) if selected is None else None


def select(source, part, schema, metric, cached=True):
    """Candidate rows that contain the exact answer for the probed vectors, or raise Fallback.

    They may lack attributes; IndexedSource.complete adds those that are returned. Unless `cached`,
    an exact scan does not leave the column in memory for later queries.
    """
    planned = _planned(part, schema, metric)
    if cached:
        vector_cache.searched(source, planned.column)
    selected, test = _membership(source, part, schema)
    source.exact_search = True
    chosen = Way.SCAN if planned.exact else way(source, planned.column, planned.dims)
    if chosen is Way.MEMORY:
        try:
            return _search(source, part, schema, planned, test, selected, True, None, cached, load=True)
        except _ProbeInstead:
            chosen = _way_without_memory(source, planned.column, planned.dims)
    exact, wanted = chosen is not Way.PROBE, None
    if chosen is not Way.SCAN and probe_override() is None:
        if (keys := _few_members(source, planned, selected)) is not None:
            return _nearest_members(source, schema, planned, keys)
        wanted = None if exact else OVERSAMPLE * planned.needed
        if wanted and wanted > _most_probed(source, planned):
            exact, wanted = True, None
    source.exact_search = exact
    try:
        return _search(source, part, schema, planned, test, selected, exact, wanted, cached)
    except _ScanInstead:
        source.exact_search = True
        return _search(source, part, schema, planned, test, selected, True, None, cached)


class _ProbeInstead(Exception):
    """The column is not in memory and this query may not load it."""


class _ScanInstead(Exception):
    """The exact scan is less work than probing as many clusters as the search needs."""


def _most_probed(source, planned):
    """The number of vectors above which the exact scan of a column is less work than probing."""
    return EXACT_PROBE_FRACTION * stored_count(source.db, source.name, planned.column)


def _few_members(source, planned, selected):
    """The sorted keys that a Predicate selects, or None if probing is less work than ranking them.

    The most selective condition of a filter tells little about how many documents pass all of them,
    so the keys are read until they are more than EXACT_PROBE_FRACTION of the column. That takes long
    for some filters, so a sample tells first whether many more pass.
    """
    if selected is None:
        return None
    limit = int(_most_probed(source, planned))
    if not isinstance(selected, _Listed) and selected.estimate > min(limit, settings.filter_budget):
        sample = _some_keys(source, planned)
        if len(_Members(source, selected).passing(sample)) > SAMPLED_FRACTION * len(sample):
            return None
    found = _keys_of(source, selected, limit + 1)
    return None if len(found) > limit else sorted(found)


def _keys_of(source, selected, limit):
    """The set of keys that a Predicate or a _Listed selects, or `limit` of them if they are more."""
    if isinstance(selected, _Listed):
        return selected.keys
    rows, params = selected.members()
    check()
    sql = f"SELECT key FROM ({rows}) LIMIT ?"
    return set(bulk.columns(source.db, sql, (*params, limit), ["key"])[0])


def _some_keys(source, planned):
    """The first keys of clusters all over the newest generation of a trained column."""
    place = (source.name, planned.column)
    gen, k = _newest(source.db, *place)
    clusters = np.unique(np.linspace(0, k - 1, SAMPLE_CLUSTERS).astype(np.int64)).tolist()
    sql = f"SELECT key FROM {CLUSTER} LIMIT {SAMPLE_CLUSTER_KEYS}"
    return [key for cluster in clusters for (key,) in source.db.execute(sql, (*place, gen, cluster))]


def _nearest_members(source, schema, planned, members):
    """Rows for the page of a search of which `members` are the only keys that pass the filter."""
    view = vector_cache.view(source, planned.column) if planned.dims <= STABLE_DIMS else None
    keys, distances, compared = _ranked(source, planned, members, view)
    source.vectors += compared
    source.bill_stored(members)
    if not keys:
        return []
    page = _page_keys(planned, keys, distances, identity_type(schema))
    if "vector-stubs" in settings.disabled:
        return list(source.fetch(page).values())
    vectors = _stored_vectors(source.db, source.name, planned.column, planned.dims, page, view)
    return _with_vectors(source, schema, planned, page, vectors)


def rank_in_one_scan(source, parts, schema, metric):
    """What select() returns for each of several kNN parts on one column without filters, or a Fallback.

    The column is read once and not kept in memory.
    """
    planned = [_planned(part, schema, metric) for part in parts]
    column, dims = planned[0].column, planned[0].dims
    found = [([], np.zeros(0)) for _ in planned]
    rows = source.db.execute(bodies.resolved(source.db, SCAN), (source.name, column))
    while batch := rows.fetchmany(SCAN_BATCH_ROWS):
        source.vectors += len(batch)
        keys, matrix = [row[0] for row in batch], _matrix([row[1] for row in batch], dims)
        for place, one in enumerate(planned):
            check()
            distances = dense_distances(matrix, one.query, one.metric)
            if not np.isfinite(distances).all():
                raise Fallback
            kept_keys, kept = found[place]
            found[place] = nearest([*kept_keys, *keys], np.concatenate([kept, distances]), one.needed)
    return [
        _nearest_members(source, schema, one, sorted(keys))
        for one, (keys, _) in zip(planned, found, strict=True)
    ]


def _ranked(source, planned, members, view):
    """(keys, distances, vectors compared) of the nearest under `members`, from a View if not None."""
    if view is not None:
        places = view.places(members)
        distances = view.exact(places, planned.query, planned.metric)
        if not np.isfinite(distances).all():
            raise Fallback
        keys = [view.keys[place] for place in places.tolist()]
        return *nearest(keys, distances, planned.needed), len(places)
    keys, kept, compared = [], np.zeros(0), 0
    for group in batched(members, SCAN_BATCH_ROWS):
        check()
        found = _stored_vectors(source.db, source.name, planned.column, planned.dims, group, None)
        if not found:
            continue
        compared += len(found)
        matrix = np.array([*found.values()], dtype=np.float64)
        distances = dense_distances(matrix, planned.query, planned.metric)
        if not np.isfinite(distances).all():
            raise Fallback
        keys, kept = nearest([*keys, *found], np.concatenate([kept, distances]), planned.needed)
    return keys, kept, compared


def _search(source, part, schema, planned, test, selected, exact, wanted, cached, load=False):
    """What select() returns, from the exact scan or from probed clusters.

    With `wanted`, it probes until about that many vectors pass the filter, or raises _ScanInstead.
    With `load`, it compares the whole column only in memory, or raises _ProbeInstead.
    """
    needed = planned.needed
    filtered = part.get("filters") is not None
    keep = None if filtered else needed
    candidates = Candidates(source, planned, exact, keep, cached, load)
    try:
        if not filtered:
            keys, distances = candidates.first
            while (len(keys) < needed or candidates.loaded < (wanted or 0)) and (
                more := candidates.expand(_growth(wanted, candidates.loaded))
            ):
                keys, distances = keys + more[0], np.concatenate([distances, more[1]])
            keys, distances = nearest(keys, distances, needed)
            if "vector-stubs" in settings.disabled:
                return list(source.fetch(keys).values())
            source.bill_stored(keys)
            identity = identity_type(schema)
            page = _page_keys(planned, keys, distances, identity)
            _offer_sample(source, part, planned, page, exact)
            vectors = candidates.vectors(page)
            return [Stub({"id": identity(key), planned.column: vectors[key].tolist()}) for key in page]
        if "vector-membership" in settings.disabled:
            tester = _Documents(source, test)
        elif selected is not None:
            tester = _Members(source, selected)
        else:
            tester = _Documents(source, test, _every_vector(schema))
        most = _most_probed(source, planned)
        keys, distances = _walk(candidates, needed, tester, wanted, most)
        if "vector-stubs" in settings.disabled:
            return list(source.fetch(keys).values())
        page = _page_keys(planned, keys, np.array(distances), identity_type(schema))
        _offer_sample(source, part, planned, page, exact)
        return _with_vectors(source, schema, planned, page, candidates.vectors(page))
    finally:
        source.vectors += candidates.loaded


def _growth(wanted, passing):
    """How many times as many clusters to probe, so that `wanted` vectors pass instead of `passing`."""
    return max(MIN_GROWTH, wanted / passing) if wanted and passing else 2


def _offer_sample(source, part, planned, page, exact):
    """Hand the answer of a search that probed clusters to a running server's sampler."""
    sampler = getattr(source.store.worker, "sampler", None)
    if sampler is not None and not exact and sampled.get():
        sampler.searched(source, part, planned, page)


def rank_few(source, part, schema, metric, keys):
    """Rows for the page of a filtered vector search that matches only documents under `keys`.

    None if only the whole documents can tell. The documents are billed either way.
    """
    if "vector-stubs" in settings.disabled:
        return None
    try:
        planned = _planned(part, schema, metric)
        selected, test = _membership(source, part, schema)
        if selected is None:
            rows = source.fetch(keys, _every_vector(schema))
            matching = [key for key, row in rows.items() if test(row)]
        else:
            source.bill_stored(keys)
            matching = sorted(_keys_of(source, selected, len(keys)).intersection(keys))
        view = vector_cache.view(source, planned.column) if planned.dims <= STABLE_DIMS else None
        matching, distances, _ = _ranked(source, planned, matching, view)
    except (Fallback, ValueError):
        return None
    if not matching:
        return []
    page = _page_keys(planned, matching, distances, identity_type(schema))
    vectors = _stored_vectors(source.db, source.name, planned.column, planned.dims, page, view)
    return _with_vectors(source, schema, planned, page, vectors)


def identity_type(schema):
    """The type of the document IDs, which turns a key into the ID."""
    return int if type_of(schema.get("id")) == "uint" else str


def _every_vector(schema):
    """What unread_vectors returns for a part that reads no vector. A filter cannot name one."""
    from .source import unread_vectors

    return unread_vectors({}, schema)


def _stored_vectors(db, name, col, dims, keys, view):
    """{key: float32 vector} of those `keys` that have one, from a vector_cache.View if not None."""
    if view is not None:
        return view.vectors(keys)
    found = select_keys(db, bodies.resolved(db, "key,vec"), VECTORS, (name, col), keys)
    return {key: bodies.vector(vec, dims) for key, vec in checked(found)}


def _page_keys(planned, keys, distances, identity):
    """The keys of the first `planned.needed` rows in the engine's order: by distance, then ID.

    Up to STABLE_DIMS dimensions the distance of a row does not depend on the rows it is computed
    with, so these are the distances that the engine will compute. Above that, all keys are kept.
    """
    if len(keys) <= planned.needed or planned.dims > STABLE_DIMS:
        return keys
    keys, distances = nearest(keys, distances, planned.needed)
    order = sorted(zip(distances.tolist(), map(identity, keys), keys))
    return [key for _, _, key in order[: planned.needed]]


def _with_vectors(source, schema, planned, keys, vectors):
    """The documents under `keys` without vectors but the ranked one."""
    rows = source.fetch(keys, _every_vector(schema))
    return [{**rows[key], planned.column: vectors[key].tolist()} for key in keys]


class _Documents:
    """Tests keys by applying the filter to their documents, up to filter_budget of them."""

    def __init__(self, source, test, unread=None):
        self.source, self.test, self.unread = source, test, unread
        self.tested = 0

    def passing(self, keys):
        """The set of those `keys` whose document passes the filter."""
        self.tested += len(keys)
        if self.tested > settings.filter_budget:
            raise Fallback
        rows = self.source.fetch(keys, self.unread) if self.unread else self.source.fetch(keys)
        try:
            return {key for key, row in rows.items() if self.test(row)}
        except ValueError as exc:
            raise Fallback from exc

    def finish(self):
        """Do nothing, because fetch() has billed the documents."""


class _Listed(NamedTuple):
    """The keys of a filter that is a list of IDs. There may be no document with some of them."""

    keys: frozenset


class _Members:
    """Tests keys with a Predicate, without their documents, but bills those as if they were read.

    Unlike _Documents, it goes on above filter_budget, so that a search that probes clusters stays
    approximate there.
    """

    def __init__(self, source, selected):
        self.source, self.selected = source, selected
        self.tested = []
        self.members = selected.keys if isinstance(selected, _Listed) else None

    def passing(self, keys):
        """The set of those `keys` whose document passes the filter."""
        first = not self.tested
        self.tested += keys
        budget = settings.filter_budget
        if self.members is None and (
            len(self.tested) > budget or not first and self.selected.estimate <= budget
        ):
            rows, params = self.selected.members()
            self.members = set(bulk.keys(self.source.db, f"({rows}) AS matching WHERE 1", params))
        if self.members is not None:
            return self.members.intersection(keys)
        condition, params = self.selected.probe("docs.key")
        found = set()
        for batch in batched(keys, KEY_BATCH):
            marks = ",".join("?" * len(batch))
            sql = f"""SELECT docs.key AS key FROM docs
                WHERE docs.name=? AND docs.key IN ({marks}) AND {condition}"""
            found.update(
                *bulk.columns(self.source.db, sql, (self.source.name, *batch, *params), ["key"])
            )
        return found

    def finish(self):
        """Bill every tested document, or all of them above filter_budget, where a scan took over."""
        if len(self.tested) > settings.filter_budget:
            self.source.account_scan()
        else:
            self.source.bill_stored(self.tested)


class _Sorted:
    """Keys in the order of their distances, those at the same distance as they came."""

    def __init__(self, keys, distances):
        self.keys, self.distances = keys, distances
        self.order = np.argsort(distances, kind="stable")

    def __len__(self):
        return len(self.order)

    def part(self, start, stop):
        """(keys, distances) at the positions from `start` to before `stop`."""
        among = self.order[start:stop]
        return [self.keys[place] for place in among.tolist()], self.distances[among]


def _walk(candidates, needed, tester, wanted=None, most=0):
    """(keys, distances) of rows that pass the filter, tested in distance order until the closest
    `needed` of them are settled.

    With `wanted`, clusters are probed until about that many of their rows pass, judged by the share
    of the tested rows that do. If that takes more than `most` rows, _ScanInstead is raised.
    """
    passing, passing_distances = [], []
    chunk = max(FETCH_CHUNK_PER_NEEDED * needed, MIN_FETCH_CHUNK)
    tested = 0
    first = candidates.first
    ranking = _Sorted(*first) if isinstance(first, tuple) else first
    while True:
        check()
        position = 0
        while position < len(ranking):
            check()
            if len(passing) >= needed:
                bound = np.partition(passing_distances, needed - 1)[needed - 1]
                if ranking.part(position, position + 1)[1][0] > _margin(bound):
                    break
            keys, distances = ranking.part(position, position + chunk)
            if not np.isfinite(distances).all():
                raise Fallback
            position += len(keys)
            tested += len(keys)
            chunk *= 2
            found = tester.passing(keys)
            for key, distance in zip(keys, distances.tolist()):
                if key in found:
                    passing.append(key)
                    passing_distances.append(distance)
        estimate = candidates.loaded * len(passing) / max(1, tested)
        if len(passing) >= needed and estimate >= (wanted or 0):
            break
        growth = _growth(wanted, estimate)
        if wanted and growth * candidates.loaded > most:
            raise _ScanInstead
        if (more := candidates.expand(growth)) is None:
            break
        ranking = _Sorted(*more)
    tester.finish()
    return passing, passing_distances
