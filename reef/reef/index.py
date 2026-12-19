"""Derived attribute postings, float32 vector sidecar and persistent IVF index.

Payload bodies stay the source of truth: everything here can be dropped, rebuilt and verified.
"""

import argparse
import json
import logging
import math
import os
import re
import sqlite3
import sys
import time
from collections import Counter
from itertools import batched, islice
from threading import Lock
from types import SimpleNamespace

import numpy as np

from . import attributes, text_index
from .layout import read_layout
from .ranking import dense_distances, dense_query
from .schema import type_of

# 4: attribute values longer than attributes.MAX_POSTING_BYTES have no postings.
FORMAT = 4
logger = logging.getLogger(__name__)


def env_int(name, default, minimum=0):
    """Integer setting from the environment; a malformed or too-small value fails at import."""
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be an integer, not {raw!r}") from None
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


_training_lock = Lock()
_training = set()
settings = SimpleNamespace(
    train_min=2000,
    growth=4,
    sample_per_centroid=64,
    max_sample=50_000,
    iterations=10,
    migrate=2000,
    # Longest pause after each generation-zero drain chunk, so waiting writers take the lock.
    drain_pause=env_int("REEF_INDEX_DRAIN_PAUSE_MS", 20) / 1000,
    probe_fraction=0.08,
    min_probes=32,
    filter_budget=20_000,
    attribute_cap=1024,
    posting_budget=20_000,
)
DDL = (
    """
CREATE TABLE IF NOT EXISTS index_meta(
    name TEXT PRIMARY KEY REFERENCES namespaces ON DELETE CASCADE,
    version INTEGER NOT NULL, docs INTEGER NOT NULL, signature TEXT NOT NULL,
    changes INTEGER NOT NULL DEFAULT 0, identity BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS vectors(
    name TEXT REFERENCES namespaces ON DELETE CASCADE, col TEXT NOT NULL, key TEXT NOT NULL,
    vec BLOB NOT NULL, PRIMARY KEY(name, col, key)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS ivf(
    name TEXT REFERENCES namespaces ON DELETE CASCADE, col TEXT NOT NULL, gen INTEGER NOT NULL,
    cluster INTEGER NOT NULL, key TEXT NOT NULL, PRIMARY KEY(name, col, gen, cluster, key)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ivf_keys ON ivf(name, col, key, gen, cluster);
CREATE TABLE IF NOT EXISTS centroids(
    name TEXT REFERENCES namespaces ON DELETE CASCADE, col TEXT NOT NULL, gen INTEGER NOT NULL,
    k INTEGER NOT NULL, trained INTEGER NOT NULL, data BLOB NOT NULL, PRIMARY KEY(name, col, gen)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS ivf_state(
    name TEXT REFERENCES namespaces ON DELETE CASCADE, col TEXT NOT NULL,
    count INTEGER NOT NULL, PRIMARY KEY(name, col)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS attrs(
    name TEXT REFERENCES namespaces ON DELETE CASCADE,
    field TEXT NOT NULL, value TEXT NOT NULL, key TEXT NOT NULL,
    PRIMARY KEY(name, field, value, key)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS attrs_keys ON attrs(name, key);
CREATE TRIGGER IF NOT EXISTS index_insert AFTER INSERT ON docs BEGIN
    UPDATE index_meta SET changes=changes+1 WHERE name=new.name;
END;
CREATE TRIGGER IF NOT EXISTS index_delete AFTER DELETE ON docs BEGIN
    UPDATE index_meta SET changes=changes+1 WHERE name=old.name;
END;
"""
    + text_index.DDL
)
TABLES = {
    "index_meta": "version,docs,signature,identity",
    "vectors": "col,key,vec",
    "ivf": "col,gen,cluster,key",
    "centroids": "col,gen,k,trained,data",
    "ivf_state": "col,count",
    "attrs": "field,value,key",
    **text_index.TABLES,
}
DENSE = re.compile(r"(\[\])?\[(\d+)\](?:f16|f32|i8)")
JOINED = """SELECT ivf.key, vec FROM ivf JOIN vectors USING(name, col, key)
WHERE ivf.name=? AND ivf.col=? AND ivf.gen=?"""


class Fallback(Exception):
    pass


def enabled():
    return os.getenv("REEF_INDEX", "1") != "0"


def columns(schema, metric):
    """Indexed columns: dense single-vector attributes ranked by cosine or euclidean distance."""
    found = {}
    for name, field in schema.items():
        kind = type_of(field)
        dense = isinstance(kind, str) and DENSE.fullmatch(kind)
        if not dense or dense.group(1):
            continue
        ann = field.get("ann") if isinstance(field, dict) else None
        effective = metric or "cosine_distance"
        if isinstance(ann, dict):
            effective = ann.get("distance_metric", effective)
        if effective in ("cosine_distance", "euclidean_squared"):
            found[name] = (kind, int(dense.group(2)), effective)
    return found


def signature(schema, metric):
    return json.dumps(
        {
            "vectors": columns(schema, metric),
            "attrs": attributes.fields(schema),
            # Changing the limit changes which postings exist, so the index must be rebuilt.
            "attr_max_bytes": attributes.MAX_POSTING_BYTES,
            "text": text_index.fields(schema),
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def install(db):
    """Create the index tables; the triggers count document changes made by any build."""
    with db:
        db.executescript("BEGIN IMMEDIATE;\n" + DDL)
        fields = {row[1] for row in db.execute("PRAGMA table_info(index_meta)")}
        if "changes" not in fields:
            db.execute("ALTER TABLE index_meta ADD COLUMN changes INTEGER NOT NULL DEFAULT 0")
            # Before the triggers existed, writes from older builds could leave the sidecar stale.
            db.execute("UPDATE index_meta SET changes=1")
        if "identity" not in fields:
            db.execute("ALTER TABLE index_meta ADD COLUMN identity BLOB")
            db.execute("UPDATE index_meta SET identity=randomblob(16)")


def _meta(db, name):
    return db.execute(
        "SELECT version,docs,signature,changes FROM index_meta WHERE name=?", (name,)
    ).fetchone()


def valid(db, info):
    meta = _meta(db, info["name"])
    return (
        meta is not None
        and meta[0] == FORMAT
        and meta[2] == signature(info["schema"], info["metric"])
        # Document changes that no index update accounted for, e.g. a write by an older build.
        and meta[3] == 0
    )


def indexed(db, info):
    return enabled() and valid(db, info)


def drop(db, name):
    for table in TABLES:
        db.execute(f"DELETE FROM {table} WHERE name=?", (name,))


def _blob(value):
    return np.asarray(value, dtype="<f4").tobytes()


def _matrix(blobs, dims):
    return np.frombuffer(b"".join(blobs), dtype="<f4").reshape(-1, dims)


def _nearest(data, centroids, metric):
    """Index of the nearest centroid for every row, in blocks so memory stays bounded."""
    if metric == "cosine_distance":
        norms = np.linalg.norm(centroids, axis=1, keepdims=True)
        targets = np.divide(centroids, norms, out=np.zeros_like(centroids), where=norms > 0)
        offsets = 0
    else:
        targets = centroids
        offsets = np.einsum("ij,ij->i", centroids, centroids) / 2
    step = max(1, 4_000_000 // len(centroids))
    labels = [
        np.argmin(offsets - data[start : start + step] @ targets.T, axis=1)
        for start in range(0, len(data), step)
    ]
    return np.concatenate(labels) if labels else np.zeros(0, dtype=np.int64)


def _kmeans(data, k, metric):
    if metric == "cosine_distance":
        norms = np.linalg.norm(data, axis=1, keepdims=True)
        data = np.divide(data, norms, out=np.zeros_like(data), where=norms > 0)
    centroids = data[np.linspace(0, len(data) - 1, k).astype(np.int64)].copy()
    for _ in range(settings.iterations):
        labels = _nearest(data, centroids, metric)
        counts = np.bincount(labels, minlength=k)
        present = np.flatnonzero(counts)
        starts = np.concatenate(([0], np.cumsum(counts[present])[:-1]))
        sums = np.add.reduceat(data[np.argsort(labels, kind="stable")], starts, axis=0, dtype=np.float64)
        # An empty cluster keeps its previous centroid.
        centroids[present] = (sums / counts[present, None]).astype(np.float32)
    return centroids


def _newest(db, name, col):
    return db.execute(
        "SELECT gen,k,trained,data FROM centroids WHERE name=? AND col=? ORDER BY gen DESC LIMIT 1",
        (name, col),
    ).fetchone()


def _centroids(newest, dims):
    return np.frombuffer(newest[3], dtype="<f4").reshape(newest[1], dims)


def _count(db, name, col):
    found = db.execute("SELECT count FROM ivf_state WHERE name=? AND col=?", (name, col)).fetchone()
    return found[0] if found else 0


def _apply(db, name, col, dims, metric, gone, changed):
    """Write the column's vectors for upserted rows and remove those of deleted or nulled rows."""
    removed = list(gone)
    pending = []
    for key, row in changed.items():
        if row.get(col) is None:
            removed.append(str(key))
        else:
            pending.append((str(key), _blob(row[col])))
    delta = -db.executemany(
        "DELETE FROM vectors WHERE name=? AND col=? AND key=?", ((name, col, key) for key in removed)
    ).rowcount
    db.executemany(
        "DELETE FROM ivf WHERE name=? AND col=? AND key=?", ((name, col, key) for key in removed)
    )
    fresh = []
    replaced = []
    for key, blob in pending:
        old = db.execute(
            "SELECT vec FROM vectors WHERE name=? AND col=? AND key=?", (name, col, key)
        ).fetchone()
        if old is None:
            fresh.append((key, blob))
        elif old[0] != blob:
            replaced.append((key, blob))
    if fresh or replaced:
        db.executemany(
            "INSERT OR REPLACE INTO vectors VALUES(?,?,?,?)",
            ((name, col, key, blob) for key, blob in fresh + replaced),
        )
        db.executemany(
            "DELETE FROM ivf WHERE name=? AND col=? AND key=?", ((name, col, key) for key, _ in replaced)
        )
        moved = fresh + replaced
        newest = _newest(db, name, col)
        if newest is None:
            gen, labels = 0, [0] * len(moved)
        else:
            matrix = _matrix([blob for _, blob in moved], dims)
            gen, labels = newest[0], _nearest(matrix, _centroids(newest, dims), metric).tolist()
        db.executemany(
            "INSERT INTO ivf VALUES(?,?,?,?,?)",
            ((name, col, gen, label, key) for (key, _), label in zip(moved, labels, strict=True)),
        )
        delta += len(fresh)
    if delta:
        db.execute(
            """INSERT INTO ivf_state VALUES(?,?,?)
            ON CONFLICT(name, col) DO UPDATE SET count=count+excluded.count""",
            (name, col, delta),
        )


def _training_state(store, db, name, col):
    info = store.info(db, name, optional=True)
    if not info or not valid(db, info):
        return None
    column = columns(info["schema"], info["metric"]).get(col)
    if column is None:
        return None
    newest = db.execute(
        "SELECT gen,trained FROM centroids WHERE name=? AND col=? ORDER BY gen DESC LIMIT 1",
        (name, col),
    ).fetchone()
    gen, trained = newest if newest else (0, 0)
    count = _count(db, name, col)
    if count < settings.train_min or count < settings.growth * trained:
        return None
    if db.execute(
        "SELECT 1 FROM ivf WHERE name=? AND col=? AND gen<? LIMIT 1", (name, col, gen)
    ).fetchone():
        return None
    identity = db.execute("SELECT identity FROM index_meta WHERE name=?", (name,)).fetchone()[0]
    return identity, info["schema"], info["metric"], column, gen, count


def _publication_key(state):
    """Parts of a training state that must be unchanged for its centroids to be published."""
    identity, _, metric, column, gen, _ = state
    return identity, metric, column, gen


def _train(store, name, col):
    """Sample, run k-means outside any transaction, and publish the next generation.

    Rows written by other writers during k-means do not void the run: they stay in the current
    newest generation and migrate to the new centroids like any other older-generation row.
    """
    with store.transaction() as db:
        state = _training_state(store, db, name, col)
        if state is None:
            return
        _, _, _, (_, dims, metric), gen, count = state
        k = min(4096, max(16, round(2 * math.sqrt(count))))
        size = min(count, settings.max_sample, settings.sample_per_centroid * k)
        step = max(1, count // size)
        keys = db.execute(
            "SELECT key FROM ivf INDEXED BY ivf_keys WHERE name=? AND col=? ORDER BY key",
            (name, col),
        )
        blobs = [
            db.execute(
                "SELECT vec FROM vectors WHERE name=? AND col=? AND key=?", (name, col, key)
            ).fetchone()[0]
            for (key,) in islice(keys, 0, size * step, step)
        ]
    k = min(k, len(blobs))
    if not k:
        return
    centers = _kmeans(_matrix(blobs, dims), k, metric).astype("<f4").tobytes()
    with store.transaction(write=True) as db:
        current = _training_state(store, db, name, col)
        if current is not None and _publication_key(current) == _publication_key(state):
            db.execute(
                "INSERT INTO centroids VALUES(?,?,?,?,?,?)",
                (name, col, gen + 1, k, count, centers),
            )


def _migrate(db, name, col, dims, metric, newest):
    """Move one chunk to the newest generation, dropping drained centroids."""
    gen = newest[0]
    moving = db.execute(
        """SELECT ivf.gen, ivf.cluster, ivf.key, vec FROM ivf JOIN vectors USING(name, col, key)
        WHERE ivf.name=? AND ivf.col=? AND ivf.gen<? LIMIT ?""",
        (name, col, gen, settings.migrate),
    ).fetchall()
    if moving:
        labels = _nearest(_matrix([row[3] for row in moving], dims), _centroids(newest, dims), metric)
        db.executemany(
            "DELETE FROM ivf WHERE name=? AND col=? AND gen=? AND cluster=? AND key=?",
            ((name, col, old, cluster, key) for old, cluster, key, _ in moving),
        )
        db.executemany(
            "INSERT INTO ivf VALUES(?,?,?,?,?)",
            ((name, col, gen, label, row[2]) for row, label in zip(moving, labels.tolist())),
        )
    db.execute(
        """DELETE FROM centroids WHERE name=? AND col=? AND gen<? AND NOT EXISTS
        (SELECT 1 FROM ivf WHERE ivf.name=centroids.name AND ivf.col=centroids.col
        AND ivf.gen=centroids.gen)""",
        (name, col, gen),
    )


def _pause_between_chunks(held):
    """Sleep with no transaction open so other writers get the lock; at most as long as it was held."""
    pause = min(settings.drain_pause, held)
    if pause > 0:
        time.sleep(pause)


def _has_generation_zero(db, name, col):
    """Whether any vector of the column still waits in the untrained generation zero."""
    query = "SELECT 1 FROM ivf WHERE name=? AND col=? AND gen=0 LIMIT 1"
    return db.execute(query, (name, col)).fetchone() is not None


def _drain_initial(store, name, col):
    """Finish generation zero in bounded write transactions, yielding the lock between them.

    An interrupted drain is resumed by the next write to the namespace or by startup backfill.
    """
    while True:
        with store.transaction() as db:
            pending = _has_generation_zero(db, name, col)
            trained = db.execute(
                "SELECT 1 FROM centroids WHERE name=? AND col=? LIMIT 1", (name, col)
            ).fetchone()
            if not pending or not trained:
                return
        started = time.monotonic()
        with store.transaction(write=True) as db:
            info = store.info(db, name, optional=True)
            if not info or not valid(db, info):
                return
            column = columns(info["schema"], info["metric"]).get(col)
            newest = _newest(db, name, col)
            if not column or not newest or not _has_generation_zero(db, name, col):
                return
            _, dims, metric = column
            _migrate(db, name, col, dims, metric, newest)
        _pause_between_chunks(time.monotonic() - started)


def maintain(store, name):
    """Run best-effort maintenance once per namespace after the writer releases SQLite."""
    try:
        if not enabled():
            return
        key = store.path.resolve(), name
        with _training_lock:
            if key in _training:
                return
            _training.add(key)
        try:
            with store.transaction() as db:
                info = store.info(db, name, optional=True)
                if not info or not valid(db, info):
                    return
            for col in columns(info["schema"], info["metric"]):
                _drain_initial(store, name, col)
                _train(store, name, col)
                _drain_initial(store, name, col)
        finally:
            with _training_lock:
                _training.remove(key)
    except Exception:
        logger.exception("Vector index maintenance failed for namespace %s", name)


def update(store, db, name, codec, before, schema, metric, deleted, changed, removed):
    """Maintain the index for one write.

    before is the (schema, metric) prior to the write, or None when the write created the namespace;
    changed maps ids to final upserted rows, removed is how many stored documents the write deleted.
    """
    meta = _meta(db, name)
    if not enabled() or codec.cipher is not None:
        if meta:
            drop(db, name)
        return
    current = signature(schema, metric)
    if before is None:
        drop(db, name)
        db.execute("INSERT INTO index_meta VALUES(?,?,0,?,0,randomblob(16))", (name, FORMAT, current))
        meta = (FORMAT, 0, current, removed + len(changed))
    elif meta is None:
        return
    elif meta[0] != FORMAT or meta[2] != signature(*before):
        # Never maintained for this schema: it must not become trusted by a later coincidence.
        drop(db, name)
        return
    elif meta[3] != removed + len(changed) or (
        meta[2] != current and columns(*before) != columns(schema, metric)
    ):
        # Vector representation changed, or documents changed without index maintenance.
        rebuild(store, db, name)
        return
    db.execute(
        "UPDATE index_meta SET docs=?,signature=?,changes=0 WHERE name=?",
        (meta[1] - removed + len(changed), current, name),
    )
    gone = [str(key) for key in deleted]
    _update_attributes(store, db, name, before, schema, gone, changed)
    text_index.update(store, db, name, before[0] if before else {}, schema, deleted, changed)
    for col, (_, dims, effective) in columns(schema, metric).items():
        _apply(db, name, col, dims, effective, gone, changed)
        newest = _newest(db, name, col)
        if newest:
            _migrate(db, name, col, dims, effective, newest)
            if _has_generation_zero(db, name, col):
                # Resume a drain that failed or was interrupted after the centroids were published.
                db.index_work.add(name)
        if newest is None or _count(db, name, col) >= settings.growth * newest[2]:
            if _count(db, name, col) >= settings.train_min:
                db.index_work.add(name)


def _update_attributes(store, db, name, before, schema, gone, changed):
    indexed = attributes.fields(schema)
    if before is not None:
        old_schema = before[0]
        old = attributes.fields(old_schema)
        db.executemany(
            "DELETE FROM attrs WHERE name=? AND field=?",
            ((name, field) for field, kind in old.items() if indexed.get(field) != kind),
        )
        # Newly declared fields have no non-null values in prior documents. A change to
        # filterability on an existing field requires a backfill for untouched documents.
        populate = {
            field: kind
            for field, kind in indexed.items()
            if field in old_schema and old.get(field) != kind
        }
        if populate:
            attributes.insert(
                db,
                name,
                populate,
                (row for row in store.documents(db, name) if row["id"] not in changed),
            )
    db.executemany(
        "DELETE FROM attrs WHERE name=? AND key=?",
        ((name, key) for key in (*gone, *(str(key) for key in changed))),
    )
    attributes.insert(db, name, indexed, changed.values())


def rebuild(store, db, name):
    """Drop and rebuild a namespace's index from its documents inside the caller's transaction."""
    drop(db, name)
    info = store.info(db, name)
    if not enabled() or read_layout(db, name)[1] is not None:
        return
    db.execute(
        "INSERT INTO index_meta VALUES(?,?,0,?,0,randomblob(16))",
        (name, FORMAT, signature(info["schema"], info["metric"])),
    )
    found = columns(info["schema"], info["metric"])
    indexed = attributes.fields(info["schema"])
    text_fields = text_index.fields(info["schema"])
    docs = 0
    for rows in batched(store.documents(db, name), 1000):
        docs += len(rows)
        attributes.insert(db, name, indexed, rows)
        text_index.insert(db, name, text_fields, rows)
        for col, (_, dims, effective) in found.items():
            _apply(db, name, col, dims, effective, [], {row["id"]: row for row in rows})
    db.execute("UPDATE index_meta SET docs=? WHERE name=?", (docs, name))
    if found:
        db.index_work.add(name)


def clone(store, db, source, name):
    """Leave an unencrypted copy or branch destination indexed, sharing the source's training."""
    if not enabled() or read_layout(db, name)[1] is not None:
        return
    if not valid(db, store.info(db, source)):
        rebuild(store, db, name)
        return
    for table, fields in TABLES.items():
        db.execute(
            f"INSERT INTO {table}(name,{fields}) SELECT ?,{fields} FROM {table} WHERE name=?",
            (name, source),
        )
    db.execute("UPDATE index_meta SET identity=randomblob(16) WHERE name=?", (name,))
    db.index_work.add(name)


def backfill(store):
    """Index every unindexed, unencrypted namespace, one write transaction each."""
    if not enabled():
        return
    with store.transaction() as db:
        names = [row[0] for row in db.execute("SELECT name FROM namespaces ORDER BY name")]
    for name in names:
        with store.transaction(write=True) as db:
            info = store.info(db, name, optional=True)
            if info and read_layout(db, name)[1] is None and not valid(db, info):
                rebuild(store, db, name)
            elif info and read_layout(db, name)[1] is None:
                db.index_work.add(name)


def probes(k):
    override = os.getenv("REEF_ANN_PROBES")
    if override == "all":
        return k
    try:
        count = int(override)
    except (TypeError, ValueError):
        count = max(settings.min_probes, math.ceil(settings.probe_fraction * k))
    return max(1, min(k, count))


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
            centroids = np.frombuffer(data, dtype="<f4").reshape(k, dims).astype(np.float64)
            order = np.argsort(dense_distances(centroids, query, metric), kind="stable").tolist()
            count = probes(k)
            self.plans.append([gen, order, count])
            parts.append(self._clusters(gen, order[:count]))
        self.first = self._join(parts)

    def _load(self, sql, args):
        rows = self.db.execute(sql, args).fetchall()
        self.loaded += len(rows)
        keys = [row[0] for row in rows]
        if not rows:
            return keys, np.zeros(0)
        matrix = _matrix([row[1] for row in rows], self.dims).astype(np.float64)
        distances = dense_distances(matrix, self.query, self.metric)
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
            gen, order, count = plan
            if count < len(order):
                parts.append(self._clusters(gen, order[count : 2 * count]))
                plan[2] = min(len(order), 2 * count)
        return self._join(parts) if parts else None


def _margin(distance):
    # Superset of the ties: the engine recomputes distances and orders the candidates exactly.
    return distance + abs(distance) * 1e-9 + 1e-12


def plan(part, schema, metric):
    """Return (column, dims, metric, query vector, exact, rows needed) or None for the full scan."""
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
    kind, dims, effective = found
    query = dense_query(rank[2], kind, DENSE.fullmatch(kind))
    # Keeps every float64 distance finite, as the exhaustive engine requires of all rows.
    if np.abs(query.astype(np.float64)).max() > 1e100:
        return None
    return rank[0], dims, effective, query, rank[1] == "kNN", limit + offset


def select(source, part, schema, metric):
    """Candidate rows that contain the exact answer for the probed vectors, or raise Fallback."""
    from .filters import candidate_safe, compile_filter

    try:
        planned = plan(part, schema, metric)
    except ValueError as exc:
        # The regular query engine validates filters before limits and query vectors.
        raise Fallback from exc
    if planned is None:
        raise Fallback
    col, dims, effective, query, exact, needed = planned
    test = None
    if (expr := part.get("filters")) is not None:
        test = compile_filter(expr, schema, allow_ref_new=False)
        if not candidate_safe(expr, schema):
            raise Fallback
    candidates = Candidates(source.db, source.name, col, dims, effective, query, exact)
    keys, distances = candidates.first
    try:
        if test is None:
            while len(keys) < needed and (more := candidates.expand()):
                keys, distances = keys + more[0], np.concatenate([distances, more[1]])
            if len(keys) > needed:
                cutoff = np.partition(distances, needed - 1)[needed - 1]
                keys = [key for key, keep in zip(keys, distances <= _margin(cutoff)) if keep]
            return list(source.fetch(keys).values())
        return _walk(source, candidates, keys, distances, needed, test)
    finally:
        source.vectors += candidates.loaded


def _walk(source, candidates, keys, distances, needed, test):
    """Fetch payloads in distance order until the closest passing rows are settled."""
    passing = []
    chunk = max(4 * needed, 256)
    fetched = 0
    while True:
        order = np.argsort(distances, kind="stable")
        position = 0
        while position < len(order):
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


def verify(store, db, name):
    """Human-readable inconsistencies between a namespace's documents and its index."""
    info = store.info(db, name)
    counts = {
        table: db.execute(f"SELECT count(*) FROM {table} WHERE name=?", (name,)).fetchone()[0]
        for table in TABLES
    }
    if read_layout(db, name)[1] is not None or not valid(db, info):
        return [
            f"{name}: {table} has {count} rows but the namespace is not indexed"
            for table, count in counts.items()
            if count
        ]
    problems = []
    found = columns(info["schema"], info["metric"])
    expected = {}
    expected_attrs = set()
    indexed = attributes.fields(info["schema"])
    text_fields = text_index.fields(info["schema"])
    expected_postings = set()
    expected_lengths = set()
    expected_totals = Counter()
    docs = 0
    for row in store.documents(db, name):
        docs += 1
        expected_attrs.update(attributes.entries(row, indexed))
        for field, key, words, length in text_index.entries(row, text_fields):
            expected_postings.update((field, term, key, tf, length) for term, tf in words.items())
            expected_lengths.add((field, key, length))
            expected_totals[field] += length
        for col in found:
            if row.get(col) is not None:
                expected[col, str(row["id"])] = _blob(row[col])
    meta = _meta(db, name)
    if meta[1] != docs:
        problems.append(f"{name}: index_meta.docs is {meta[1]}, namespace has {docs} documents")
    actual = {
        (col, key): bytes(vec)
        for col, key, vec in db.execute("SELECT col,key,vec FROM vectors WHERE name=?", (name,))
    }

    def report(label, items):
        if items:
            problems.append(f"{name}: {len(items)} {label}, e.g. {sorted(items)[:3]}")

    report("vectors missing", expected.keys() - actual.keys())
    report("unexpected vectors", actual.keys() - expected.keys())
    report("vectors differ", [k for k in expected.keys() & actual.keys() if expected[k] != actual[k]])
    actual_attrs = {
        tuple(row) for row in db.execute("SELECT field,value,key FROM attrs WHERE name=?", (name,))
    }
    report("attribute postings missing", expected_attrs - actual_attrs)
    report("unexpected attribute postings", actual_attrs - expected_attrs)
    for table, expected_rows in (
        ("postings", expected_postings),
        ("text_lengths", expected_lengths),
        ("text_totals", set(expected_totals.items())),
    ):
        actual_rows = {
            tuple(row)
            for row in db.execute(f"SELECT {TABLES[table]} FROM {table} WHERE name=?", (name,))
        }
        report(f"{table} entries missing", expected_rows - actual_rows)
        report(f"unexpected {table} entries", actual_rows - expected_rows)
    stray = set()
    for table in ("vectors", "ivf", "centroids", "ivf_state"):
        stray.update(row[0] for row in db.execute(f"SELECT col FROM {table} WHERE name=?", (name,)))
    report("columns indexed without being indexable", stray - found.keys())
    shapes = {
        (col, gen): k
        for col, gen, k in db.execute("SELECT col,gen,k FROM centroids WHERE name=?", (name,))
    }
    entries = db.execute("SELECT col,gen,cluster,key FROM ivf WHERE name=?", (name,)).fetchall()
    placed = Counter((col, key) for col, _, _, key in entries)
    report("vectors not in exactly one cluster", [k for k in actual if placed[k] != 1])
    report("cluster entries without a vector", placed.keys() - actual.keys())

    def misplaced(col, gen, cluster):
        if gen == 0:
            return cluster != 0 or (col, 0) in shapes
        return not 0 <= cluster < shapes.get((col, gen), 0)

    report(
        "cluster entries outside their generation",
        [(col, gen, cluster, key) for col, gen, cluster, key in entries if misplaced(col, gen, cluster)],
    )
    newest = {}
    for col, gen in shapes:
        newest[col] = max(gen, newest.get(col, gen))
    used = {(col, gen) for col, gen, _, _ in entries}
    report(
        "drained generations still stored",
        [(col, gen) for col, gen in shapes if gen < newest[col] and (col, gen) not in used],
    )
    stored = Counter(col for col, _ in actual)
    for col in found.keys() | stored.keys():
        if _count(db, name, col) != stored[col]:
            problems.append(
                f"{name}: ivf_state count for {col} is {_count(db, name, col)}, not {stored[col]}"
            )
    return problems


def main(argv=None):
    from pathlib import Path

    from .store import Store

    parser = argparse.ArgumentParser(prog="python -m reef.index", description=__doc__)
    parser.add_argument("command", choices=["check", "rebuild"])
    parser.add_argument("--db", type=Path, default=os.environ.get("REEF_DB", "data/reef.sqlite3"))
    parser.add_argument("--namespace")
    args = parser.parse_args(argv)
    if not args.db.is_file():
        parser.error(f"database file does not exist: {args.db}")
    if args.command == "check":
        try:
            return _check(Store(args.db, read_only=True), args.namespace)
        except sqlite3.DatabaseError as error:
            print(f"{args.db}: cannot be checked: {error}")
            return 1
    store = Store(args.db)
    names = _selected_namespaces(store, args.namespace)
    if names is None:
        return 1
    for name in names:
        # One write transaction per namespace: other writers wait until it finishes.
        with store.transaction(write=True) as db:
            rebuild(store, db, name)
            state = "rebuilt" if _meta(db, name) else "not indexed (encrypted or disabled)"
        print(f"{name}: {state}")
    return 0


def _selected_namespaces(store, namespace):
    """All namespace names, or just `namespace`; None (after printing why) if it does not exist."""
    with store.transaction() as db:
        names = [row[0] for row in db.execute("SELECT name FROM namespaces ORDER BY name")]
    if namespace is None:
        return names
    if namespace not in names:
        print(f"{namespace}: no such namespace")
        return None
    return [namespace]


def _outdated_tables(db):
    """Index tables or columns missing from a database written by an older Reef version."""
    missing = []
    # `changes` is maintained by triggers, so it is not among the copied TABLES fields.
    for table, fields in {**TABLES, "index_meta": TABLES["index_meta"] + ",changes"}.items():
        found = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
        missing.extend(f"{table}.{field}" for field in fields.split(",") if field not in found)
    return missing


def _check(store, namespace):
    """Verify the index of a read-only store; return the process exit code."""
    with store.transaction() as db:
        missing = _outdated_tables(db)
    if missing:
        print(
            f"index tables predate this version (missing {', '.join(missing[:3])}); "
            "start the server once or run rebuild to upgrade"
        )
        return 1
    names = _selected_namespaces(store, namespace)
    if names is None:
        return 1
    problems = []
    for name in names:
        with store.transaction() as db:
            problems.extend(verify(store, db, name))
    for problem in problems:
        print(problem)
    print(f"{len(names)} namespaces checked, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
