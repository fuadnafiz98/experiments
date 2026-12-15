"""Derived float32 vector sidecar and IVF index, maintained inside each write transaction.

Payload bodies stay the source of truth: everything here can be dropped, rebuilt and verified.
"""

import argparse
import json
import math
import os
import re
import sys
from collections import Counter
from itertools import batched
from types import SimpleNamespace

import numpy as np

from .layout import read_layout
from .ranking import dense_distances, dense_query
from .schema import type_of

FORMAT = 1
settings = SimpleNamespace(
    train_min=2000,
    growth=4,
    sample_per_centroid=64,
    max_sample=50_000,
    iterations=10,
    migrate=2000,
    probe_fraction=0.08,
    min_probes=32,
    filter_budget=20_000,
)
DDL = """
CREATE TABLE IF NOT EXISTS index_meta(
    name TEXT PRIMARY KEY REFERENCES namespaces ON DELETE CASCADE,
    version INTEGER NOT NULL, docs INTEGER NOT NULL, signature TEXT NOT NULL,
    changes INTEGER NOT NULL DEFAULT 0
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
CREATE TRIGGER IF NOT EXISTS index_insert AFTER INSERT ON docs BEGIN
    UPDATE index_meta SET changes=changes+1 WHERE name=new.name;
END;
CREATE TRIGGER IF NOT EXISTS index_delete AFTER DELETE ON docs BEGIN
    UPDATE index_meta SET changes=changes+1 WHERE name=old.name;
END;
"""
TABLES = {
    "index_meta": "version,docs,signature",
    "vectors": "col,key,vec",
    "ivf": "col,gen,cluster,key",
    "centroids": "col,gen,k,trained,data",
    "ivf_state": "col,count",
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
        {name: [kind, effective] for name, (kind, _, effective) in columns(schema, metric).items()},
        sort_keys=True,
        separators=(",", ":"),
    )


def install(db):
    """Create the index tables; the triggers count document changes made by any build."""
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "index_meta" in tables and "changes" not in {
        row[1] for row in db.execute("PRAGMA table_info(index_meta)")
    }:
        db.execute("ALTER TABLE index_meta ADD COLUMN changes INTEGER NOT NULL DEFAULT 0")
    db.executescript(DDL)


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


def _train(db, name, col, dims, metric, count, gen):
    k = min(4096, max(16, round(2 * math.sqrt(count))))
    size = min(count, settings.max_sample, settings.sample_per_centroid * k)
    keys = [
        row[0]
        for row in db.execute(
            "SELECT key FROM ivf INDEXED BY ivf_keys WHERE name=? AND col=? ORDER BY key", (name, col)
        )
    ]
    sample = keys[:: max(1, len(keys) // max(1, size))][:size]
    if not sample:
        return gen
    blobs = [
        db.execute(
            "SELECT vec FROM vectors WHERE name=? AND col=? AND key=?", (name, col, key)
        ).fetchone()[0]
        for key in sample
    ]
    k = min(k, len(blobs))
    centroids = _kmeans(_matrix(blobs, dims), k, metric)
    db.execute(
        "INSERT INTO centroids VALUES(?,?,?,?,?,?)",
        (name, col, gen + 1, k, count, centroids.astype("<f4").tobytes()),
    )
    return gen + 1


def _balance(db, name, col, dims, metric, drain=False):
    """Train a new generation when the column has grown, then migrate a bounded chunk into it."""
    newest = _newest(db, name, col)
    gen = newest[0] if newest else 0
    migrating = db.execute(
        "SELECT 1 FROM ivf WHERE name=? AND col=? AND gen<? LIMIT 1", (name, col, gen)
    ).fetchone()
    count = _count(db, name, col)
    if (
        not migrating
        and count >= settings.train_min
        and (newest is None or count >= settings.growth * newest[2])
    ):
        # The first generation drains at once: generation 0 is unclustered and read whole by ANN.
        drain = drain or newest is None
        gen = _train(db, name, col, dims, metric, count, gen)
        newest = _newest(db, name, col)
    if not gen:
        return
    moving = db.execute(
        """SELECT ivf.gen, ivf.cluster, ivf.key, vec FROM ivf JOIN vectors USING(name, col, key)
        WHERE ivf.name=? AND ivf.col=? AND ivf.gen<? LIMIT ?""",
        (name, col, gen, -1 if drain else settings.migrate),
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
        db.execute("INSERT INTO index_meta VALUES(?,?,0,?,0)", (name, FORMAT, current))
        meta = (FORMAT, 0, current, removed + len(changed))
    elif meta is None:
        return
    elif meta[0] != FORMAT or meta[2] != signature(*before):
        # Never maintained for this schema: it must not become trusted by a later coincidence.
        drop(db, name)
        return
    elif meta[2] != current or meta[3] != removed + len(changed):
        # The schema changed, or documents changed without the index being maintained.
        rebuild(store, db, name)
        return
    db.execute(
        "UPDATE index_meta SET docs=?,changes=0 WHERE name=?",
        (meta[1] - removed + len(changed), name),
    )
    gone = [str(key) for key in deleted]
    for col, (_, dims, effective) in columns(schema, metric).items():
        _apply(db, name, col, dims, effective, gone, changed)
        _balance(db, name, col, dims, effective)


def rebuild(store, db, name):
    """Drop and rebuild a namespace's index from its documents inside the caller's transaction."""
    drop(db, name)
    info = store.info(db, name)
    if not enabled() or read_layout(db, name)[1] is not None:
        return
    db.execute(
        "INSERT INTO index_meta VALUES(?,?,0,?,0)",
        (name, FORMAT, signature(info["schema"], info["metric"])),
    )
    found = columns(info["schema"], info["metric"])
    docs = 0
    for rows in batched(store.documents(db, name), 1000):
        docs += len(rows)
        for col, (_, dims, effective) in found.items():
            _apply(db, name, col, dims, effective, [], {row["id"]: row for row in rows})
    db.execute("UPDATE index_meta SET docs=? WHERE name=?", (docs, name))
    for col, (_, dims, effective) in found.items():
        _balance(db, name, col, dims, effective, drain=True)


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
    db.execute("UPDATE index_meta SET changes=0 WHERE name=?", (name,))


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
    from .filters import compile_filter

    planned = plan(part, schema, metric)
    if planned is None:
        raise Fallback
    col, dims, effective, query, exact, needed = planned
    test = compile_filter(part["filters"], schema) if part.get("filters") is not None else None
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
            passing.extend(
                (distances[i], rows[keys[i]]) for i in batch if keys[i] in rows and test(rows[keys[i]])
            )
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
    docs = 0
    for row in store.documents(db, name):
        docs += 1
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
    from .store import Store

    parser = argparse.ArgumentParser(prog="python -m reef.index", description=__doc__)
    parser.add_argument("command", choices=["check", "rebuild"])
    parser.add_argument("--db", default=os.environ.get("REEF_DB", "data/reef.sqlite3"))
    parser.add_argument("--namespace")
    args = parser.parse_args(argv)
    store = Store(args.db)
    with store.transaction() as db:
        names = [row[0] for row in db.execute("SELECT name FROM namespaces ORDER BY name")]
    if args.namespace:
        if args.namespace not in names:
            print(f"{args.namespace}: no such namespace")
            return 1
        names = [args.namespace]
    problems = []
    for name in names:
        if args.command == "rebuild":
            with store.transaction(write=True) as db:
                rebuild(store, db, name)
                state = "rebuilt" if _meta(db, name) else "not indexed (encrypted or disabled)"
            print(f"{name}: {state}")
        else:
            with store.transaction() as db:
                problems.extend(verify(store, db, name))
    for problem in problems:
        print(problem)
    if args.command == "check":
        print(f"{len(names)} namespaces checked, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
