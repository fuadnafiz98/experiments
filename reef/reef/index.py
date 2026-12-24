"""Derived index lifecycle: install, trust, update, rebuild, clone, backfill, drop and verify.

Four derived structures are kept per namespace: attribute postings (attributes.py), the ordered
numeric index (ordered.py), BM25 postings (text_index.py) and the float32 vector sidecar with its
IVF index (ivf.py); ann.py plans vector queries over them. Payload bodies stay the source of truth: everything here can
be dropped, rebuilt and verified.
"""

import logging
import sqlite3
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from itertools import batched
from typing import NamedTuple

from . import attributes, builder, index_meta, ivf, metrics, ordered, text_index
from .ann import Fallback, select
from .config import index_settings as settings
from .index_meta import (
    BUILDING,
    FORMAT,
    UPGRADABLE_FORMAT,
    IndexMeta,
    columns,
    enabled,
    measured_totals,
    read_meta,
    signature,
    track_size,
    valid,
)
from .ivf import maintain
from .layout import read_layout
from .worker import RETRY_SECONDS, is_busy

logger = logging.getLogger(__name__)

__all__ = [
    "FORMAT",
    "Fallback",
    "IndexedWrite",
    "columns",
    "enabled",
    "maintain",
    "select",
    "settings",
    "signature",
    "valid",
]

DDL = (
    index_meta.DDL
    + ivf.DDL
    + attributes.DDL
    + ordered.DDL
    + index_meta.TRIGGERS
    + index_meta.SIZES_DDL
    + text_index.DDL
    + builder.DDL
)
# Documents decoded and indexed per step of a rebuild.
REBUILD_BATCH_ROWS = 1000
TABLES = {
    **index_meta.TABLES,
    **ivf.TABLES,
    **attributes.TABLES,
    **ordered.TABLES,
    **text_index.TABLES,
}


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
        index_meta.install_revision(db)
        ivf.restart_logs(db)


def indexed(db, info):
    """Whether queries on the namespace may use its derived index now.

    An index still in UPGRADABLE_FORMAT counts: it holds everything but the structures the upgrade
    adds, and `current` tells whether those may be used too. Otherwise every query would scan
    until the first start after an upgrade had gone through all namespaces.
    """
    return enabled() and (valid(db, info) or valid(db, info, UPGRADABLE_FORMAT))


def current(db, info):
    """Whether the index is usable in the current format, with every derived structure."""
    return enabled() and valid(db, info)


def drop(db, name):
    """Delete every derived index row of the namespace; documents are untouched."""
    for table in (*TABLES, *ivf.LOG_TABLES):
        db.execute(f"DELETE FROM {table} WHERE name=?", (name,))
    builder.forget(db, name)


class IndexedWrite(NamedTuple):
    """One write as index maintenance sees it, after its documents were stored."""

    encrypted: bool
    # (schema, metric) before the write, or None when the write created the namespace.
    before: tuple | None
    schema: dict
    metric: str | None
    deleted: list
    # Ids mapped to the final upserted rows.
    changed: dict
    # How many stored documents the write deleted or replaced.
    removed: int
    # The only attributes that may differ in the changed rows, if the write patched them, else None.
    patched: frozenset | None


def request_maintenance(db, name):
    """Queue post-commit maintenance (draining and training) for the namespace's vector index."""
    db.index_work.add(name)


def update(store, db, name, write):
    """Maintain every derived structure of a namespace for one write, or drop or rebuild them."""
    meta = read_meta(db, name)
    if not enabled() or write.encrypted:
        if meta:
            drop(db, name)
        return
    schema, metric, changed = write.schema, write.metric, write.changed
    # Every write's document changes are counted by the triggers; maintenance accounts for them.
    accounted = write.removed + len(changed)
    current = signature(schema, metric)
    if write.before is None:
        drop(db, name)
        db.execute("INSERT INTO index_meta VALUES(?,?,0,?,0,randomblob(16))", (name, FORMAT, current))
        # A new namespace: its documents are all in this write, so the change count matches.
        meta = IndexMeta(FORMAT, docs=0, signature=current, changes=accounted)
        track_size(db, name)
    elif meta is None:
        return
    elif meta.version == BUILDING:
        # The build has yet to reach the other documents, and queues the maintenance at its end.
        if passed := builder.follow(db, name, meta, write, accounted):
            _maintain(store, db, name, passed)
        return
    elif meta.version not in (FORMAT, UPGRADABLE_FORMAT) or meta.signature != signature(*write.before):
        # Never maintained for this schema: it must not become trusted by a later coincidence.
        drop(db, name)
        return
    elif meta.changes != accounted or (
        meta.signature != current and columns(*write.before) != columns(schema, metric)
    ):
        # Vector representation changed, or documents changed without index maintenance.
        rebuild(store, db, name)
        return
    db.execute(
        "UPDATE index_meta SET docs=?,signature=?,changes=0 WHERE name=?",
        (meta.docs - write.removed + len(changed), current, name),
    )
    if meta.version == UPGRADABLE_FORMAT:
        builder.account(db, name, accounted)
    if _maintain(store, db, name, write):
        request_maintenance(db, name)


def _maintain(store, db, name, write):
    """Update the entries of a write's documents; return whether the vectors need maintenance."""
    schema, changed = write.schema, write.changed
    old_schema = write.before[0] if write.before else {}
    for structure in (attributes, ordered, text_index):
        structure.update(store, db, name, old_schema, schema, write.deleted, changed, write.patched)
    vectors = columns(schema, write.metric)
    if write.patched is not None and not write.patched & vectors.keys():
        # The vectors are unchanged. The write still moves the index on, and may find training due.
        changed = {}
    return ivf.update(db, name, vectors, write.deleted, changed, migrate=store.worker is None)


def rebuild(store, db, name):
    """Drop and rebuild a namespace's index from its documents inside the caller's transaction."""
    drop(db, name)
    info = store.info(db, name)
    if not enabled() or read_layout(db, name).encrypted:
        return
    db.execute(
        "INSERT INTO index_meta VALUES(?,?,0,?,0,randomblob(16))",
        (name, FORMAT, signature(info["schema"], info["metric"])),
    )
    found = columns(info["schema"], info["metric"])
    indexed = attributes.fields(info["schema"])
    ordered_fields = ordered.fields(info["schema"])
    text_fields = text_index.fields(info["schema"])
    docs = 0
    for rows in batched(store.documents(db, name), REBUILD_BATCH_ROWS):
        docs += len(rows)
        attributes.insert(db, name, indexed, rows)
        ordered.insert(db, name, ordered_fields, rows)
        text_index.insert(db, name, text_fields, rows)
        ivf.insert(db, name, found, rows)
    db.execute("UPDATE index_meta SET docs=? WHERE name=?", (docs, name))
    track_size(db, name)
    if found:
        request_maintenance(db, name)


def upgrade(store, db, name):
    """Bring a valid UPGRADABLE_FORMAT index to FORMAT by adding only what that format lacks.

    A rebuild would also recreate the text index and retrain the vectors, all while holding the
    write lock. Runs in the caller's transaction, so a crash leaves the old format, which queries
    do not use and the next start upgrades again.
    """
    builder.forget(db, name)
    # An older build that dropped or rebuilt a newer index does not know this table.
    db.execute("DELETE FROM ordered WHERE name=?", (name,))
    indexed = ordered.fields(store.info(db, name)["schema"])
    for rows in batched(store.documents(db, name), REBUILD_BATCH_ROWS):
        ordered.insert(db, name, indexed, rows)
    track_size(db, name)
    db.execute("UPDATE index_meta SET version=? WHERE name=?", (FORMAT, name))
    request_maintenance(db, name)


def clone(store, db, source, name):
    """Leave an unencrypted copy or branch destination indexed, sharing the source's training."""
    if not enabled() or read_layout(db, name).encrypted:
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
    # A copy encodes its documents again, so their size is measured rather than assumed equal.
    track_size(db, name)
    request_maintenance(db, name)


def backfill(store, stop=None):
    """Index every unindexed, unencrypted namespace in short write transactions.

    `stop` is an optional threading.Event checked between namespaces and between the steps of a
    build, which the next start resumes. Each build is logged with its position and duration.
    """
    if not enabled():
        return
    with store.transaction() as db:
        names = [row[0] for row in db.execute("SELECT name FROM namespaces ORDER BY name")]
    started = time.monotonic()
    rebuilt = 0
    for position, name in enumerate(names, 1):
        if stop is not None and stop.is_set():
            logger.info("index backfill stopped after %d of %d namespaces", position - 1, len(names))
            return
        if _backfill_one(store, name, position, len(names), stop):
            rebuilt += 1
    if rebuilt:
        logger.info(
            "index backfill rebuilt %d of %d namespaces in %.1f s",
            rebuilt,
            len(names),
            time.monotonic() - started,
        )


def _backfill_one(store, name, position, total, stop=None):
    """Rebuild or upgrade one namespace's index if it is not valid, else queue its maintenance.

    Returns whether the index was not valid and is now.
    """
    started = time.monotonic()
    with store.transaction(write=True) as db:
        info = store.info(db, name, optional=True)
        if not info or read_layout(db, name).encrypted:
            return False
        if valid(db, info):
            builder.forget(db, name)  # Left by an older release that replaced the index.
            request_maintenance(db, name)
            return False
        upgradable = valid(db, info, UPGRADABLE_FORMAT)
        action = "upgrading" if upgradable else "rebuilding"
        logger.info("index backfill %d of %d: %s namespace %s", position, total, action, name)
        complete = builder.small(db, name)
        if complete:
            (upgrade if upgradable else rebuild)(store, db, name)
    if not complete and not _build(store, name, stop):
        logger.info("index backfill %d of %d: namespace %s is not complete", position, total, name)
        return False
    metrics.inc("reef_index_rebuilds_total")
    logger.info(
        "index backfill %d of %d: namespace %s done in %.1f s",
        position,
        total,
        name,
        time.monotonic() - started,
    )
    return True


def _build(store, name, stop):
    """Run a build to its end; return whether it got there.

    When other writers keep the write lock for too long, it goes on after a pause.
    """
    while True:
        try:
            return builder.run(store, name, stop)
        except sqlite3.OperationalError as error:
            if stop is None or not is_busy(error):
                raise
            logger.info("index build of namespace %s found the database busy; will retry", name)
            stop.wait(RETRY_SECONDS)


@dataclass
class _Expected:
    """What the derived structures should hold, collected in one pass over the documents."""

    found: dict
    attribute_fields: dict
    ordered_fields: dict
    text_fields: dict
    docs: int = 0
    vectors: dict = field(default_factory=dict)
    attrs: set = field(default_factory=set)
    ordered: set = field(default_factory=set)
    postings: set = field(default_factory=set)
    lengths: set = field(default_factory=set)
    totals: Counter = field(default_factory=Counter)

    def add(self, row):
        """Account for one stored document."""
        self.docs += 1
        self.attrs.update(attributes.entries(row, self.attribute_fields))
        self.ordered.update(ordered.entries(row, self.ordered_fields))
        for name, key, words, length in text_index.entries(row, self.text_fields):
            self.postings.update((name, term, key, tf, length) for term, tf in words.items())
            self.lengths.add((name, key, length))
            self.totals[name] += length
        for col in self.found:
            if row.get(col) is not None:
                self.vectors[col, str(row["id"])] = ivf.vector_blob(row[col])


def _differences(name, label, items):
    """One problem line for a non-empty collection of mismatches, else nothing."""
    return [f"{name}: {len(items)} {label}, e.g. {sorted(items)[:3]}"] if items else []


def _stored_vectors(db, name):
    """Stored sidecar vectors keyed by (column, document key)."""
    rows = db.execute("SELECT col,key,vec FROM vectors WHERE name=?", (name,))
    return {(col, key): bytes(vec) for col, key, vec in rows}


def verify_vectors(db, name, expected):
    """Problems with the vector sidecar's contents compared with the documents."""
    actual = _stored_vectors(db, name)
    wanted = expected.vectors
    differ = [key for key in wanted.keys() & actual.keys() if wanted[key] != actual[key]]
    return [
        *_differences(name, "vectors missing", wanted.keys() - actual.keys()),
        *_differences(name, "unexpected vectors", actual.keys() - wanted.keys()),
        *_differences(name, "vectors differ", differ),
    ]


def verify_attributes(db, name, expected):
    """Problems with the attribute postings compared with the documents."""
    rows = db.execute("SELECT field,value,key FROM attrs WHERE name=?", (name,))
    actual = {tuple(row) for row in rows}
    return [
        *_differences(name, "attribute postings missing", expected.attrs - actual),
        *_differences(name, "unexpected attribute postings", actual - expected.attrs),
    ]


def verify_ordered(db, name, expected):
    """Problems with the ordered attribute index compared with the documents."""
    rows = db.execute("SELECT field,value,key FROM ordered WHERE name=?", (name,))
    actual = {tuple(row) for row in rows}
    return [
        *_differences(name, "ordered entries missing", expected.ordered - actual),
        *_differences(name, "unexpected ordered entries", actual - expected.ordered),
    ]


def verify_sizes(db, name, expected):
    """Problems with the tracked document count and bytes compared with the stored documents."""
    row = db.execute("SELECT docs,bytes FROM namespace_sizes WHERE name=?", (name,)).fetchone()
    tracked, measured = row and tuple(row), tuple(measured_totals(db, name))
    if tracked == measured:
        return []
    return [f"{name}: namespace_sizes is {tracked}, documents and bytes are {measured}"]


def verify_text(db, name, expected):
    """Problems with the BM25 postings, lengths and totals compared with the documents."""
    problems = []
    for table, wanted in (
        ("postings", expected.postings),
        ("text_lengths", expected.lengths),
        ("text_totals", set(expected.totals.items())),
    ):
        rows = db.execute(f"SELECT {TABLES[table]} FROM {table} WHERE name=?", (name,))
        actual = {tuple(row) for row in rows}
        problems += _differences(name, f"{table} entries missing", wanted - actual)
        problems += _differences(name, f"unexpected {table} entries", actual - wanted)
    return problems


def verify_clusters(db, name, expected):
    """Problems with IVF placement, generations and per-column counts."""
    found = expected.found
    actual = _stored_vectors(db, name)
    stray = set()
    for table in ivf.TABLES:
        stray.update(row[0] for row in db.execute(f"SELECT col FROM {table} WHERE name=?", (name,)))
    problems = _differences(name, "columns indexed without being indexable", stray - found.keys())
    shapes = {
        (col, gen): k
        for col, gen, k in db.execute("SELECT col,gen,k FROM centroids WHERE name=?", (name,))
    }
    entries = db.execute("SELECT col,gen,cluster,key FROM ivf WHERE name=?", (name,)).fetchall()
    placed = Counter((col, key) for col, _, _, key in entries)
    problems += _differences(
        name, "vectors not in exactly one cluster", [k for k in actual if placed[k] != 1]
    )
    problems += _differences(name, "cluster entries without a vector", placed.keys() - actual.keys())

    def misplaced(col, gen, cluster):
        if gen == 0:
            return cluster != 0 or (col, 0) in shapes
        return not 0 <= cluster < shapes.get((col, gen), 0)

    problems += _differences(
        name,
        "cluster entries outside their generation",
        [(col, gen, cluster, key) for col, gen, cluster, key in entries if misplaced(col, gen, cluster)],
    )
    newest = {}
    for col, gen in shapes:
        newest[col] = max(gen, newest.get(col, gen))
    used = {(col, gen) for col, gen, _, _ in entries}
    problems += _differences(
        name,
        "drained generations still stored",
        [(col, gen) for col, gen in shapes if gen < newest[col] and (col, gen) not in used],
    )
    stored = Counter(col for col, _ in actual)
    for col in found.keys() | stored.keys():
        if (count := ivf.stored_count(db, name, col)) != stored[col]:
            problems.append(f"{name}: ivf_state count for {col} is {count}, not {stored[col]}")
    return problems


def verify(store, db, name):
    """Human-readable inconsistencies between a namespace's documents and its index."""
    info = store.info(db, name)
    meta = read_meta(db, name)
    if meta and meta.version == BUILDING:
        return []  # Its rows are neither complete nor in use.
    if read_layout(db, name).encrypted or not valid(db, info):
        counts = {
            table: db.execute(f"SELECT count(*) FROM {table} WHERE name=?", (name,)).fetchone()[0]
            for table in TABLES
        }
        return [
            f"{name}: {table} has {count} rows but the namespace is not indexed"
            for table, count in counts.items()
            if count
        ]
    schema, metric = info["schema"], info["metric"]
    expected = _Expected(
        columns(schema, metric),
        attributes.fields(schema),
        ordered.fields(schema),
        text_index.fields(schema),
    )
    for row in store.documents(db, name):
        expected.add(row)
    problems = []
    if meta.docs != expected.docs:
        problems.append(
            f"{name}: index_meta.docs is {meta.docs}, namespace has {expected.docs} documents"
        )
    for check in (
        verify_vectors,
        verify_attributes,
        verify_ordered,
        verify_sizes,
        verify_text,
        verify_clusters,
    ):
        problems += check(db, name, expected)
    return problems


if __name__ == "__main__":
    # `python -m reef.index check|rebuild`: the command line lives in index_cli, which imports this module.
    from .index_cli import main

    sys.exit(main())
