"""Float32 vector sidecar and persistent IVF index: writing, training, migration and draining."""

import logging
import math
import time
from itertools import batched, islice
from threading import Lock
from typing import NamedTuple

import numpy as np

from .attributes import delete_keys, insert_rows, select_keys, write_batch
from .config import index_settings as settings
from .index_meta import Column, columns, enabled, valid
from .worker import MAINTAIN, next_size

logger = logging.getLogger(__name__)
# Rows x centroids scored per block when assigning clusters, so memory stays bounded.
NEAREST_BLOCK_ELEMENTS = 4_000_000
# Cluster count of a training run: CLUSTERS_PER_ROOT * sqrt(rows), within these bounds.
MIN_CLUSTERS = 16
MAX_CLUSTERS = 4096
CLUSTERS_PER_ROOT = 2
# Rows moved by the first step of a drain; later steps are sized by the time it took.
DRAIN_ROWS = 200
# Later steps move at least this many, so that a drain advances even where every commit is slow.
MIN_DRAIN_ROWS = 50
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
# One column's vectors and cluster entries, as sources for attributes.delete_keys.
VECTORS = "vectors WHERE name=? AND col=?"
PLACES = "ivf INDEXED BY ivf_keys WHERE name=? AND col=?"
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
    delta = -delete_keys(db, VECTORS, (name, col), removed)
    delete_keys(db, PLACES, (name, col), removed)
    fresh = []
    replaced = []
    # In groups, so that the stored vectors of only one group are in memory.
    for group in batched(pending, write_batch()):
        stored = dict(select_keys(db, "key,vec", VECTORS, (name, col), [key for key, _ in group]))
        for key, blob in group:
            if key not in stored:
                fresh.append((key, blob))
            elif stored[key] != blob:
                replaced.append((key, blob))
    if fresh or replaced:
        moved = fresh + replaced
        insert_rows(
            db, "vectors", ((name, col, key, blob) for key, blob in moved), verb="INSERT OR REPLACE"
        )
        delete_keys(db, PLACES, (name, col), [key for key, _ in replaced])
        newest = _newest(db, name, col)
        if newest is None:
            gen, labels = 0, [0] * len(moved)
        else:
            matrix = _matrix([blob for _, blob in moved], dims)
            gen, labels = newest.gen, _nearest(matrix, _centroids(newest, dims), metric).tolist()
        insert_rows(
            db,
            "ivf",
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


def update(db, name, found, deleted, changed, migrate=True):
    """Apply one write to every indexed column; True when post-commit maintenance is due.

    With `migrate`, the write also moves a chunk of rows out of older generations. Without, a
    worker moves all of them.
    """
    gone = [str(key) for key in deleted]
    due = False
    for col, column in found.items():
        _apply(db, name, col, column.dims, column.metric, gone, changed)
        gen, trained = _newest_training(db, name, col)
        if gen:
            if migrate:
                newest = _newest(db, name, col)
                moving = _older(db, name, col, gen, settings.migrate)
                _migrate(db, name, col, gen, _assign(moving, newest, column.dims, column.metric))
            _drop_drained(db, name, col, gen)
            # Resume a drain that failed or was interrupted after the centroids were published.
            due |= _has_rows_before(db, name, col, 1 if migrate else gen)
        due |= _training_due(stored_count(db, name, col), trained)
    return due


def _newest_training(db, name, col):
    """(generation, row count at training) of the column's newest centroids, (0, 0) without any."""
    newest = db.execute(
        "SELECT gen,trained FROM centroids WHERE name=? AND col=? ORDER BY gen DESC LIMIT 1",
        (name, col),
    ).fetchone()
    return tuple(newest) if newest else (0, 0)


def _identity(db, name):
    """The random identity of the namespace's index, new after every rebuild."""
    return db.execute("SELECT identity FROM index_meta WHERE name=?", (name,)).fetchone()[0]


def _training_state(store, db, name, col):
    """The TrainingState of a column due for training, or None when it is not due."""
    info = store.info(db, name, optional=True)
    if not info or not valid(db, info):
        return None
    column = columns(info["schema"], info["metric"]).get(col)
    if column is None:
        return None
    gen, trained = _newest_training(db, name, col)
    count = stored_count(db, name, col)
    if not _training_due(count, trained):
        return None
    if _has_rows_before(db, name, col, gen):
        return None
    return TrainingState(_identity(db, name), info["schema"], info["metric"], column, gen, count)


def _publication_key(state):
    """Parts of a training state that must be unchanged for its centroids to be published."""
    return state.identity, state.metric, state.column, state.gen


def _train(store, name, col, stop):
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
    if not k or _stopped(stop):
        return
    centers = _kmeans(_matrix(blobs, dims), k, metric).astype("<f4").tobytes()
    with store.transaction(write=True) as db:
        current = _training_state(store, db, name, col)
        if current is not None and _publication_key(current) == _publication_key(state):
            db.execute(
                "INSERT INTO centroids VALUES(?,?,?,?,?,?)",
                (name, col, gen + 1, k, count, centers),
            )


def _older(db, name, col, gen, limit):
    """(key, vector blob) of up to `limit` rows of the generations before `gen`, oldest first."""
    return db.execute(
        """SELECT ivf.key, vec FROM ivf JOIN vectors USING(name, col, key)
        WHERE ivf.name=? AND ivf.col=? AND ivf.gen<? ORDER BY ivf.gen LIMIT ?""",
        (name, col, gen, limit),
    ).fetchall()


def _assign(moving, newest, dims, metric):
    """Map the key of every row from _older to its cluster among the newest centroids."""
    if not moving:
        return {}
    vectors = _matrix([vec for _, vec in moving], dims)
    labels = _nearest(vectors, _centroids(newest, dims), metric).tolist()
    return {key: label for (key, _), label in zip(moving, labels, strict=True)}


def _migrate(db, name, col, gen, labels):
    """Move the rows in `labels` to the newest generation `gen`.

    A row that has left the older generations since its label was computed keeps its new place. A
    row still there has the vector it had, because a write places every vector it changes anew.
    """
    older, args = f"{PLACES} AND gen<?", (name, col, gen)
    # Usually all are still there. Counting them is one row per statement, and between two rows
    # other threads can take the interpreter while this one holds the write lock.
    if sum(count for (count,) in select_keys(db, "count(*)", older, args, labels)) < len(labels):
        labels = {key: labels[key] for (key,) in select_keys(db, "key", older, args, labels)}
    delete_keys(db, older, args, labels)
    insert_rows(db, "ivf", ((name, col, gen, label, key) for key, label in labels.items()))


def _drop_drained(db, name, col, gen):
    """Delete the centroids of generations before `gen` that hold no rows any more."""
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


def _oldest(db, name, col):
    """The oldest generation that holds a vector of the column, or None."""
    return db.execute("SELECT min(gen) FROM ivf WHERE name=? AND col=?", (name, col)).fetchone()[0]


def _has_rows_before(db, name, col, gen):
    """Whether any vector of the column is still placed in a generation before `gen`."""
    oldest = _oldest(db, name, col)
    return oldest is not None and oldest < gen


def _stopped(stop):
    return stop is not None and stop.is_set()


def _drain_target(store, db, name, col):
    """(column, index identity) of a column whose rows a drain may move, or None."""
    info = store.info(db, name, optional=True)
    if not info or not valid(db, info):
        return None
    column = columns(info["schema"], info["metric"]).get(col)
    return column and (column, _identity(db, name))


def _drain(store, name, col, stop):
    """Move the rows of older generations to the newest in short write transactions.

    Each step reads the rows and finds their clusters before it takes the write lock, so the lock
    is held only for the move itself. Other writers get the lock between two steps. Without a
    worker only generation zero is drained, and the writes themselves move the rows of later
    generations. An interrupted drain is resumed by the next write to the namespace or by startup
    backfill.
    """
    rows = min(DRAIN_ROWS, settings.migrate)
    loaded = newest = None
    while not _stopped(stop):
        with store.transaction() as db:
            target = _drain_target(store, db, name, col)
            if target is None:
                return
            gen, _ = _newest_training(db, name, col)
            if not _has_rows_before(db, name, col, gen if store.worker else min(gen, 1)):
                return
            if (target, gen) != loaded:
                loaded, newest = (target, gen), _newest(db, name, col)
            moving = _older(db, name, col, gen, rows)
        column, _ = target
        labels = _assign(moving, newest, column.dims, column.metric)
        with store.transaction(write=True) as db:
            # After a rebuild the next step starts from the new centroids. Another training needs
            # no check: it begins only once no row is left to move. The centroids are not looked at,
            # because SQLite reads all of a generation (up to 25 MB) to find its row.
            if _drain_target(store, db, name, col) == target:
                oldest = _oldest(db, name, col)
                _migrate(db, name, col, gen, labels)
                if _oldest(db, name, col) != oldest:
                    _drop_drained(db, name, col, gen)
        rows = next_size(MAINTAIN, rows, db.lock_held, least=MIN_DRAIN_ROWS, most=settings.migrate)
        _pause_between_chunks(db.lock_held)


def run_maintenance(store, name, stop=None):
    """Drain and train the vector columns of a namespace, unless another thread is doing it.

    `stop` is an optional threading.Event checked between steps. A training run that has begun
    clustering is not interrupted.
    """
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
            for step in (_drain, _train, _drain):
                if _stopped(stop):
                    return
                step(store, name, col, stop)
    finally:
        with _training_lock:
            _training.remove(key)


def maintain(store, name):
    """Run best-effort maintenance once per namespace after the writer releases SQLite."""
    try:
        run_maintenance(store, name)
    except Exception:
        logger.exception("Vector index maintenance failed for namespace %s", name)
