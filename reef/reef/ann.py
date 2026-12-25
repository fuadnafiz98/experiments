"""ANN and kNN candidate planning over the IVF index, exact for the probed clusters."""

import math
import os
import sqlite3
from contextvars import ContextVar
from dataclasses import dataclass
from itertools import batched
from typing import NamedTuple

import numpy as np

from . import bodies, bulk, vector_cache
from .attributes import needs_corpus, select_keys
from .config import env_int
from .config import index_settings as settings
from .deadline import check, checked
from .filters import candidate_safe, compile_filter
from .index_meta import DENSE, columns
from .ivf import SCAN, VECTORS, _matrix, stored_count
from .ranking import dense_distances, dense_query
from .schema import type_of

# Tie margin added to a cutoff distance: relative to it, plus an absolute floor.
TIE_RELATIVE_MARGIN = 1e-9
TIE_ABSOLUTE_MARGIN = 1e-12
# Larger query components could make float64 distances overflow; such queries scan instead.
MAX_QUERY_COMPONENT = 1e100
# Above this many dimensions NumPy adds up the products of a cosine distance in several parts, and
# rounds a matrix of one row differently from one of several. The scan ranks all matching rows
# together, so a query for one row of a wider column plans for two.
STABLE_DIMS = 8192
# Rows a filtered walk tests first: FETCH_CHUNK_PER_NEEDED per needed row, at least this.
MIN_FETCH_CHUNK = 256
FETCH_CHUNK_PER_NEEDED = 4
# Keys that one statement of a filtered walk tests.
KEY_BATCH = 1000
# Sidecar rows read and scored at a time, so a scan holds one batch plus the kept candidates.
SCAN_BATCH_ROWS = 1024
# ANN on a column of at most this many vectors is answered by the exact scan (0 disables).
# At 100k x 384 the exact scan takes about 0.4 s from SQLite and 0.1 s from memory
# (vector_cache.py), and its recall is 1.0 on any data, while default probing reached only 0.31
# recall@10 on independent Gaussian vectors.
EXACT_BELOW_VARIABLE = "REEF_ANN_EXACT_BELOW"
DEFAULT_EXACT_BELOW = 100_000
# Probing loads vectors by key through the IVF table, about 4x the cost per vector of the
# sequential exact scan (100k x 384: exact 388 ms, probing 10.4% of the column 165 ms). A probe
# set larger than this share of the column is therefore slower than the exact scan, and ANN
# scans exactly instead. Measurements: benchmarks/results/r3-gaussian-100k-sweep.json.
EXACT_PROBE_FRACTION = 0.25
# Columns whose clusters sampler.py probes in another number than the default: `probes` of `clusters`,
# the size of the newest generation when the number was chosen. Created with the first row, and
# unknown to older builds, which probe the default.
TUNING_DDL = """CREATE TABLE IF NOT EXISTS ann_tuning(
    name TEXT REFERENCES namespaces ON DELETE CASCADE, col TEXT NOT NULL,
    probes INTEGER NOT NULL, clusters INTEGER NOT NULL, updated TEXT NOT NULL,
    PRIMARY KEY(name, col)
) WITHOUT ROWID"""
# The state of a column when sampler.py last decided whether to scan it: the identity of the index, the
# newest generation and the revision of the namespace. Created with its first row, like ann_tuning.
DECIDED_DDL = """CREATE TABLE IF NOT EXISTS ann_decided(
    name TEXT REFERENCES namespaces ON DELETE CASCADE, col TEXT NOT NULL,
    identity BLOB NOT NULL, gen INTEGER NOT NULL, rev INTEGER NOT NULL,
    PRIMARY KEY(name, col)
) WITHOUT ROWID"""
# Documents stored and deleted, as a share of the vectors of a column, after which that decision is due
# again. One that is replaced counts as both, so a quarter replaced or as many added as were there.
CHANGED_SHARE = 0.5
JOINED = """SELECT ivf.key, vec FROM ivf JOIN vectors USING(name, col, key)
WHERE ivf.name=? AND ivf.col=? AND ivf.gen=?"""


# Reasons for a scan that plan.declined cannot see in a request.
HUGE_QUERY = "a component of the query vector is too large for the vector index"
UNSAFE_FILTER = "the filter fails for some documents, and only reading them tells which"


# Whether the searches of the current context may be sampled; not so for those that measure others.
sampled = ContextVar("reef_ann_sampled", default=True)
# A Tuning that the searches of the current context follow instead of the one of their column.
trying = ContextVar("reef_ann_trying", default=None)


class Fallback(Exception):
    """The ANN planner cannot answer exactly; the caller must scan.

    `reason` says why if the request and the schema alone do not.
    """

    def __init__(self, reason=None):
        super().__init__(reason)
        self.reason = reason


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


class Tuning(NamedTuple):
    """Clusters to probe of a column whose newest generation has `clusters` of them."""

    probes: int
    clusters: int

    def of(self, k):
        """The same share of k clusters.

        A share so large that the column is scanned instead holds for as long as the number of
        clusters stays the same, or until a trial (see trial). With another number of clusters, the
        largest share that is still probed is used.
        """
        if k == self.clusters:
            return self.probes
        return min(math.ceil(self.probes * k / self.clusters), int(EXACT_PROBE_FRACTION * k))


def tuning(db, name, col):
    """The Tuning of a column, or None if it is probed by default."""
    if (tried := trying.get()) is not None:
        return tried
    if "recall-loop" in settings.disabled:
        return None
    row = _optional_row(db, "SELECT probes,clusters FROM ann_tuning WHERE name=? AND col=?", name, col)
    return row and Tuning(*row)


def _optional_row(db, sql, *args):
    """The first row of a statement, or None, also if its table does not exist."""
    try:
        return db.execute(sql, args).fetchone()
    except sqlite3.OperationalError as error:
        if "no such table" not in str(error):
            raise
        return None


def _state(db, name, col):
    """(index identity, newest generation, revision of the namespace) of a trained column, or None."""
    return db.execute(
        """SELECT identity,(SELECT max(gen) FROM centroids WHERE name=index_meta.name AND col=?),rev
        FROM index_meta JOIN namespace_sizes USING(name) WHERE name=?""",
        (col, name),
    ).fetchone()


def decided(db, name, col):
    """Remember that how many clusters to probe was decided for the present state of a column."""
    state = _state(db, name, col)
    if state is not None and None not in state:
        db.execute(DECIDED_DDL)
        db.execute("INSERT OR REPLACE INTO ann_decided VALUES(?,?,?,?,?)", (name, col, *state))


def trial(db, name, col):
    """The Tuning to try for a column that is scanned because probing found too little, or None.

    It is the most clusters that are probed at all. A trial is due after another training, after a
    rebuild, and once as many documents were stored and deleted as CHANGED_SHARE of the vectors.
    """
    if "recall-loop" in settings.disabled or probe_override() is not None:
        return None
    tuned, k = tuning(db, name, col), newest_clusters(db, name, col)
    if tuned is None or k is None or probes(k, tuned) <= EXACT_PROBE_FRACTION * k:
        return None
    count, tried = stored_count(db, name, col), Tuning(int(EXACT_PROBE_FRACTION * k), k)
    if count <= exact_below() or probes(k, tried) > EXACT_PROBE_FRACTION * k:
        return None  # It would be scanned with any Tuning.
    state = _state(db, name, col)
    if state is None or None in state:
        return None
    last = _optional_row(
        db, "SELECT identity,gen,rev FROM ann_decided WHERE name=? AND col=?", name, col
    )
    if last is not None and tuple(last)[:2] == tuple(state)[:2]:
        if state[2] - last[2] < CHANGED_SHARE * count:
            return None
    return tried


def probes(k, tuned=None):
    """Clusters to probe per generation of k clusters (REEF_ANN_PROBES: a count or `all`)."""
    override = probe_override()
    if override == "all":
        return k
    count = override
    if count is None:
        share = math.ceil(settings.probe_fraction * k) if tuned is None else tuned.of(k)
        count = max(settings.min_probes, share)
    return max(1, min(k, count))


def exact_below():
    """Largest vector column whose ANN queries scan exactly (REEF_ANN_EXACT_BELOW; 0 disables)."""
    return env_int(EXACT_BELOW_VARIABLE, DEFAULT_EXACT_BELOW)


def exact_planned(db, name, col):
    """Whether an ANN query on the column uses the exact scan instead of probing IVF clusters.

    REEF_ANN_PROBES, when set, always probes. Otherwise a column of at most REEF_ANN_EXACT_BELOW
    vectors is scanned, and so is a column whose probe set, by default or by its Tuning, would load
    more than EXACT_PROBE_FRACTION of it (an untrained column loads all of it).
    """
    if probe_override() is not None:
        return False
    limit = exact_below()
    if limit and stored_count(db, name, col) <= limit:
        return True
    k = newest_clusters(db, name, col)
    return k is None or probes(k, tuning(db, name, col)) > EXACT_PROBE_FRACTION * k


def tuned_columns(db, name=None):
    """((namespace, column), clusters to probe, whether that makes queries scan the column instead).

    For every column with a Tuning, of one namespace or of all, the latest first.
    """
    if "recall-loop" in settings.disabled or probe_override() is not None:
        return []
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='ann_tuning'").fetchone():
        return []
    rows = db.execute(
        """SELECT name,col,probes,clusters FROM ann_tuning WHERE name=coalesce(?,name)
        ORDER BY updated DESC""",
        (name,),
    ).fetchall()
    found = []
    for one, col, count, clusters in rows:
        if (k := newest_clusters(db, one, col)) is not None:
            count = probes(k, Tuning(count, clusters))
            found.append(((one, col), count, count > EXACT_PROBE_FRACTION * k))
    return found


def newest_clusters(db, name, col):
    """The number of clusters in the newest generation of a column, or None before its training."""
    newest = db.execute(
        "SELECT k FROM centroids WHERE name=? AND col=? ORDER BY gen DESC LIMIT 1", (name, col)
    ).fetchone()
    return newest and newest[0]


@dataclass
class _Probing:
    """Clusters of one generation in query-distance order, and how many are probed so far."""

    gen: int
    order: list
    count: int


class Candidates:
    """Distances from one query vector to a column's stored vectors, loaded cluster by cluster."""

    def __init__(self, source, planned, exact, keep=None, cached=True):
        """Score the exact scan or the first probes; with `keep`, hold only that many nearest.

        Unless `cached`, a scan does not leave the column in memory for later queries.
        """
        self.db, self.name, self.col = source.db, source.name, planned.column
        self.dims, self.metric, self.query = planned.dims, planned.metric, planned.query
        self.keep = keep
        self.loaded = 0
        self.plans = []
        # The column in memory, if this query scans it and it is there.
        self.view = None
        self.tuned = None
        if exact:
            self.first = self._scan(source, cached)
            return
        self.tuned = tuning(self.db, self.name, self.col)
        parts = [self._load(JOINED, (self.name, self.col, 0))]
        for gen, k, data in self.db.execute(
            "SELECT gen,k,data FROM centroids WHERE name=? AND col=? ORDER BY gen",
            (self.name, self.col),
        ).fetchall():
            check()
            centroids = np.frombuffer(data, dtype="<f4").reshape(k, self.dims).astype(np.float64)
            distances = dense_distances(centroids, self.query, self.metric)
            order = np.argsort(distances, kind="stable").tolist()
            count = probes(k, self.tuned)
            self.plans.append(_Probing(gen, order, count))
            parts.append(self._clusters(gen, order[:count]))
        self.first = self._join(parts)

    def _scan(self, source, cached):
        """Keys and distances of the whole column in key order, from memory if it is there."""
        # A wider column would not be scored alike in batches of other sizes.
        if self.dims > STABLE_DIMS:
            return self._load(SCAN, (self.name, self.col))
        self.view = vector_cache.view(source, self.col)
        if self.view is None and not cached:
            return self._load(SCAN, (self.name, self.col))
        if self.view is None:
            with vector_cache.loading(source, self.col, self.dims) as collected:
                return self._load(SCAN, (self.name, self.col), collected)
        self.loaded += len(self.view.keys)
        distances = self.view.distances(self.query, self.metric)
        if not np.isfinite(distances).all():
            raise Fallback
        if self.keep is None:
            return self.view.keys, distances
        return nearest(self.view.keys, distances, self.keep)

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
    # Keeps every float64 distance finite, as the exhaustive engine requires of all rows.
    if np.abs(query.astype(np.float64)).max() > MAX_QUERY_COMPONENT:
        raise Fallback(HUGE_QUERY)
    needed = limit + offset
    if found.metric == "cosine_distance" and found.dims > STABLE_DIMS:
        needed = max(needed, 1 if "wide-vector" in settings.disabled else 2)
    return VectorPlan(rank[0], found.dims, found.metric, query, rank[1] == "kNN", needed)


def prepare(part, schema, metric):
    """(VectorPlan, compiled filter or None) of a query part, or raise Fallback.

    No document can make the filter fail.
    """
    try:
        planned = plan(part, schema, metric)
    except ValueError as exc:
        # The regular query engine validates filters before limits and query vectors.
        raise Fallback from exc
    if planned is None:
        raise Fallback
    if (expr := part.get("filters")) is None:
        return planned, None
    test = compile_filter(expr, schema, allow_ref_new=False)
    if not candidate_safe(expr, schema):
        raise Fallback(UNSAFE_FILTER)
    return planned, test


def select(source, part, schema, metric, cached=True):
    """Candidate rows that contain the exact answer for the probed vectors, or raise Fallback.

    They may lack attributes; IndexedSource.complete adds those that are returned. Unless `cached`,
    an exact scan does not leave the column in memory for later queries.
    """
    planned, test = prepare(part, schema, metric)
    needed = planned.needed
    exact = planned.exact or exact_planned(source.db, source.name, planned.column)
    # A filtered walk needs every distance; otherwise only the nearest `needed` can be returned.
    keep = needed if test is None else None
    candidates = Candidates(source, planned, exact, keep, cached)
    try:
        keys, distances = candidates.first
        if test is None:
            while len(keys) < needed and (more := candidates.expand()):
                keys, distances = keys + more[0], np.concatenate([distances, more[1]])
            keys, distances = nearest(keys, distances, needed)
            if "vector-stubs" in settings.disabled:
                return list(source.fetch(keys).values())
            source.bill_stored(keys)
            identity = identity_type(schema)
            page = _page_keys(planned, keys, distances, identity)
            _offer_sample(source, part, planned, page, candidates.tuned, exact)
            vectors = candidates.vectors(page)
            return [Stub({"id": identity(key), planned.column: vectors[key].tolist()}) for key in page]
        if "vector-membership" in settings.disabled:
            tester = _Documents(source, test)
        elif (selected := source._exact_predicate(part["filters"], schema)) is not None:
            tester = _Members(source, selected)
        else:
            tester = _Documents(source, test, _every_vector(schema))
        keys, distances = _walk(candidates, keys, distances, needed, tester)
        if "vector-stubs" in settings.disabled:
            return list(source.fetch(keys).values())
        page = _page_keys(planned, keys, np.array(distances), identity_type(schema))
        _offer_sample(source, part, planned, page, candidates.tuned, exact)
        return _with_vectors(source, schema, planned, page, candidates.vectors(page))
    finally:
        source.vectors += candidates.loaded


def _offer_sample(source, part, planned, page, tuned, exact):
    """Hand the answer of an approximate search, also if it was `exact`, to a running server's sampler."""
    sampler = getattr(source.store.worker, "sampler", None)
    if sampler is not None and not planned.exact and sampled.get():
        sampler.searched(source, part, planned, page, tuned, exact)


def rank_few(source, part, schema, metric, keys):
    """Rows for the page of a filtered vector search that matches only documents under `keys`.

    None if only the whole documents can tell. The documents are billed either way.
    """
    if "vector-stubs" in settings.disabled:
        return None
    try:
        planned, test = prepare(part, schema, metric)
        rows = source.fetch(keys, _every_vector(schema))
        matching = [key for key, row in rows.items() if test(row)]
    except (Fallback, ValueError):
        return None
    view = vector_cache.view(source, planned.column) if planned.dims <= STABLE_DIMS else None
    vectors = _stored_vectors(source.db, source.name, planned.column, planned.dims, matching, view)
    if not vectors:
        return []
    matrix = np.array([*vectors.values()], dtype=np.float64)
    check()
    distances = dense_distances(matrix, planned.query, planned.metric)
    if not np.isfinite(distances).all():
        return None
    page = _page_keys(planned, [*vectors], distances, identity_type(schema))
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

    The distance of a row does not depend on the rows it is computed with, so these are the
    distances the engine will compute. Only above STABLE_DIMS that does not hold, and all are kept.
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
        # Without the vectors, which are most of a document, unless those have to be there.
        rows = self.source.fetch(keys, self.unread) if self.unread else self.source.fetch(keys)
        try:
            return {key for key, row in rows.items() if self.test(row)}
        except ValueError as exc:
            # Check the same rows as the exhaustive engine in its normal scan order.
            raise Fallback from exc

    def finish(self):
        """Nothing: fetch() has billed the documents."""


class _Members:
    """Tests keys with a Predicate, without their documents, but bills those as if they were read.

    Above filter_budget _Documents leaves the answer to an exact scan. This one goes on, so that a
    search that probes clusters stays approximate there.
    """

    def __init__(self, source, selected):
        self.source, self.selected = source, selected
        self.tested = []
        # Every key that the predicate selects, once reading them all is less work.
        self.members = None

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


def _walk(candidates, keys, distances, needed, tester):
    """(keys, distances) of rows that pass the filter, tested in distance order until the closest
    `needed` of them are settled."""
    passing, passing_distances = [], []
    chunk = max(FETCH_CHUNK_PER_NEEDED * needed, MIN_FETCH_CHUNK)
    while True:
        check()
        order = np.argsort(distances, kind="stable")
        position = 0
        while position < len(order):
            check()
            if len(passing) >= needed:
                bound = np.partition(passing_distances, needed - 1)[needed - 1]
                if distances[order[position]] > _margin(bound):
                    tester.finish()
                    return passing, passing_distances
            batch = [(keys[i], distances[i]) for i in order[position : position + chunk]]
            position += len(batch)
            chunk *= 2
            found = tester.passing([key for key, _ in batch])
            for key, distance in batch:
                if key in found:
                    passing.append(key)
                    passing_distances.append(distance)
        if len(passing) >= needed or (more := candidates.expand()) is None:
            tester.finish()
            return passing, passing_distances
        keys, distances = more
