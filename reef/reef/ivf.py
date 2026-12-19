"""Float32 vector sidecar and persistent IVF index: writing, training, migration and draining."""

import logging
import math
import time
from itertools import islice
from threading import Lock
from typing import NamedTuple

import numpy as np

from .config import index_settings as settings
from .index_meta import Column, columns, enabled, valid

logger = logging.getLogger(__name__)
# Rows x centroids scored per block when assigning clusters, so memory stays bounded.
NEAREST_BLOCK_ELEMENTS = 4_000_000
# Cluster count of a training run: CLUSTERS_PER_ROOT * sqrt(rows), within these bounds.
MIN_CLUSTERS = 16
MAX_CLUSTERS = 4096
CLUSTERS_PER_ROOT = 2
DDL = """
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
"""
TABLES = {
    "vectors": "col,key,vec",
    "ivf": "col,gen,cluster,key",
    "centroids": "col,gen,k,trained,data",
    "ivf_state": "col,count",
}
# Namespaces (per database file) whose maintenance is running, so it never runs twice at once.
_training_lock = Lock()
_training = set()


class Centroids(NamedTuple):
    """One trained generation: its number, cluster count, row count at training and float32 data."""

    gen: int
    k: int
    trained: int
    data: bytes


class TrainingState(NamedTuple):
    """What a training run read; the run publishes only if the publication key is unchanged."""

    identity: bytes
    schema: dict
    metric: str
    column: Column
    gen: int
    count: int


def vector_blob(value):
    """A vector as stored in the sidecar: little-endian float32 bytes."""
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
    step = max(1, NEAREST_BLOCK_ELEMENTS // len(centroids))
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
    """The column's newest Centroids generation, or None before the first training."""
    row = db.execute(
        "SELECT gen,k,trained,data FROM centroids WHERE name=? AND col=? ORDER BY gen DESC LIMIT 1",
        (name, col),
    ).fetchone()
    return Centroids(*row) if row else None


def _centroids(newest, dims):
    return np.frombuffer(newest.data, dtype="<f4").reshape(newest.k, dims)


def stored_count(db, name, col):
    """Number of vectors the column's sidecar holds, as tracked in ivf_state."""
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
            pending.append((str(key), vector_blob(row[col])))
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
            gen, labels = newest.gen, _nearest(matrix, _centroids(newest, dims), metric).tolist()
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


def _training_due(count, trained):
    """Whether a column holding `count` vectors, last trained at `trained` rows, should be (re)trained."""
    return count >= settings.train_min and count >= settings.growth * trained


def insert(db, name, found, rows):
    """Add the vectors of freshly indexed rows to every indexed column in `found`."""
    for col, column in found.items():
        _apply(db, name, col, column.dims, column.metric, [], {row["id"]: row for row in rows})


def update(db, name, found, deleted, changed):
    """Apply one write to every indexed column; True when post-commit maintenance is due."""
    gone = [str(key) for key in deleted]
    due = False
    for col, column in found.items():
        _apply(db, name, col, column.dims, column.metric, gone, changed)
        newest = _newest(db, name, col)
        if newest:
            _migrate(db, name, col, column.dims, column.metric, newest)
            # Resume a drain that failed or was interrupted after the centroids were published.
            due |= _has_generation_zero(db, name, col)
        due |= _training_due(stored_count(db, name, col), newest.trained if newest else 0)
    return due


def _training_state(store, db, name, col):
    """The TrainingState of a column due for training, or None when it is not due."""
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
    count = stored_count(db, name, col)
    if not _training_due(count, trained):
        return None
    if db.execute(
        "SELECT 1 FROM ivf WHERE name=? AND col=? AND gen<? LIMIT 1", (name, col, gen)
    ).fetchone():
        return None
    identity = db.execute("SELECT identity FROM index_meta WHERE name=?", (name,)).fetchone()[0]
    return TrainingState(identity, info["schema"], info["metric"], column, gen, count)


def _publication_key(state):
    """Parts of a training state that must be unchanged for its centroids to be published."""
    return state.identity, state.metric, state.column, state.gen


def _train(store, name, col):
    """Sample, run k-means outside any transaction, and publish the next generation.

    Rows written by other writers during k-means do not void the run: they stay in the current
    newest generation and migrate to the new centroids like any other older-generation row.
    """
    with store.transaction() as db:
        state = _training_state(store, db, name, col)
        if state is None:
            return
        dims, metric, gen, count = state.column.dims, state.column.metric, state.gen, state.count
        k = min(MAX_CLUSTERS, max(MIN_CLUSTERS, round(CLUSTERS_PER_ROOT * math.sqrt(count))))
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
    gen = newest.gen
    moving = db.execute(
        """SELECT ivf.gen, ivf.cluster, ivf.key, vec FROM ivf JOIN vectors USING(name, col, key)
        WHERE ivf.name=? AND ivf.col=? AND ivf.gen<? LIMIT ?""",
        (name, col, gen, settings.migrate),
    ).fetchall()
    if moving:
        vectors = _matrix([vec for _, _, _, vec in moving], dims)
        labels = _nearest(vectors, _centroids(newest, dims), metric)
        db.executemany(
            "DELETE FROM ivf WHERE name=? AND col=? AND gen=? AND cluster=? AND key=?",
            ((name, col, old, cluster, key) for old, cluster, key, _ in moving),
        )
        db.executemany(
            "INSERT INTO ivf VALUES(?,?,?,?,?)",
            ((name, col, gen, label, key) for (_, _, key, _), label in zip(moving, labels.tolist())),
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
            _migrate(db, name, col, column.dims, column.metric, newest)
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
