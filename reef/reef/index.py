"""Derived index lifecycle: install, trust, update, rebuild, clone, backfill, drop and verify.

Three derived structures are kept per namespace: attribute postings (attributes.py), BM25
postings (text_index.py) and the float32 vector sidecar with its IVF index (ivf.py); ann.py
plans vector queries over them. Payload bodies stay the source of truth: everything here can
be dropped, rebuilt and verified.
"""

import sys
from collections import Counter
from itertools import batched

from . import attributes, index_meta, ivf, text_index
from .ann import Fallback, select
from .config import index_settings as settings
from .index_meta import FORMAT, IndexMeta, columns, enabled, read_meta, signature, valid
from .ivf import _apply, _blob, _count, _has_generation_zero, _migrate, _newest, maintain
from .layout import read_layout

__all__ = [
    "FORMAT",
    "Fallback",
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
    + """
CREATE TABLE IF NOT EXISTS attrs(
    name TEXT REFERENCES namespaces ON DELETE CASCADE,
    field TEXT NOT NULL, value TEXT NOT NULL, key TEXT NOT NULL,
    PRIMARY KEY(name, field, value, key)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS attrs_keys ON attrs(name, key);
"""
    + index_meta.TRIGGERS
    + text_index.DDL
)
TABLES = {
    **index_meta.TABLES,
    **ivf.TABLES,
    "attrs": "field,value,key",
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


def indexed(db, info):
    return enabled() and valid(db, info)


def drop(db, name):
    for table in TABLES:
        db.execute(f"DELETE FROM {table} WHERE name=?", (name,))


def update(store, db, name, codec, before, schema, metric, deleted, changed, removed):
    """Maintain the index for one write.

    before is the (schema, metric) prior to the write, or None when the write created the namespace;
    changed maps ids to final upserted rows, removed is how many stored documents the write deleted.
    """
    meta = read_meta(db, name)
    if not enabled() or codec.cipher is not None:
        if meta:
            drop(db, name)
        return
    current = signature(schema, metric)
    if before is None:
        drop(db, name)
        db.execute("INSERT INTO index_meta VALUES(?,?,0,?,0,randomblob(16))", (name, FORMAT, current))
        # A new namespace: its documents are all in this write, so the change count matches.
        meta = IndexMeta(FORMAT, docs=0, signature=current, changes=removed + len(changed))
    elif meta is None:
        return
    elif meta.version != FORMAT or meta.signature != signature(*before):
        # Never maintained for this schema: it must not become trusted by a later coincidence.
        drop(db, name)
        return
    elif meta.changes != removed + len(changed) or (
        meta.signature != current and columns(*before) != columns(schema, metric)
    ):
        # Vector representation changed, or documents changed without index maintenance.
        rebuild(store, db, name)
        return
    db.execute(
        "UPDATE index_meta SET docs=?,signature=?,changes=0 WHERE name=?",
        (meta.docs - removed + len(changed), current, name),
    )
    gone = [str(key) for key in deleted]
    _update_attributes(store, db, name, before, schema, gone, changed)
    text_index.update(store, db, name, before[0] if before else {}, schema, deleted, changed)
    for col, column in columns(schema, metric).items():
        _apply(db, name, col, column.dims, column.metric, gone, changed)
        newest = _newest(db, name, col)
        if newest:
            _migrate(db, name, col, column.dims, column.metric, newest)
            if _has_generation_zero(db, name, col):
                # Resume a drain that failed or was interrupted after the centroids were published.
                db.index_work.add(name)
        if newest is None or _count(db, name, col) >= settings.growth * newest.trained:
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
        for col, column in found.items():
            _apply(db, name, col, column.dims, column.metric, [], {row["id"]: row for row in rows})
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
    meta = read_meta(db, name)
    if meta.docs != docs:
        problems.append(f"{name}: index_meta.docs is {meta.docs}, namespace has {docs} documents")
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


if __name__ == "__main__":
    # `python -m reef.index check|rebuild`: the command line lives in index_cli, which imports this module.
    from .index_cli import main

    sys.exit(main())
