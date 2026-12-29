"""Derived index lifecycle: install, trust, update, rebuild, clone, backfill, drop and verify.

Six derived structures are kept per namespace: attribute postings (attributes.py), the index in value
order (ordered.py), trigrams (grams.py), BM25 postings (text_index.py), the float32 vector sidecar with
its IVF index (ivf.py), which ann.py plans vector queries over, and sparse vectors (sparse_index.py,
which tells by itself whether its sets are complete). Stored documents stay the source of truth, so
everything here can be dropped, rebuilt and verified.
"""

import json
import logging
import sqlite3
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from itertools import batched
from typing import NamedTuple
from weakref import WeakKeyDictionary

from . import (
    attributes,
    bodies,
    builder,
    grams,
    index_meta,
    ivf,
    metrics,
    ordered,
    sparse_index,
    text_index,
)
from .ann import Fallback, select
from .config import index_settings as settings
from .index_meta import (
    BUILDING,
    BUILDING_SET,
    DOUBLED_FORMAT,
    FORMAT,
    GRAMS,
    LEAVING,
    NUMERIC_FORMAT,
    TEXT,
    UPGRADABLE,
    UPGRADABLE_FORMAT,
    IndexMeta,
    columns,
    effective,
    enabled,
    field_sets,
    measured_totals,
    posted_in,
    read_meta,
    signature,
    track_size,
    valid,
)
from .ivf import maintain
from .layout import read_layout
from .schema import type_of
from .worker import RETRY_SECONDS, is_busy

logger = logging.getLogger(__name__)

__all__ = [
    "FORMAT",
    "UPGRADABLE_FORMAT",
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
    + grams.DDL
    + builder.DDL
    + index_meta.FIELD_SETS_DDL
)
REBUILD_BATCH_ROWS = 1000
MAX_RETRY_SECONDS = 60.0
SURVEYED_SCHEMAS = 1000
_left = WeakKeyDictionary()
TABLES = {
    **index_meta.TABLES,
    **ivf.TABLES,
    **attributes.TABLES,
    **ordered.TABLES,
    **text_index.TABLES,
    **grams.TABLES,
}


def install(db):
    """Create the index tables; the triggers count document changes made by any build.

    Indexes without the triggers count as changed, since the build that wrote them may have left
    them stale.
    """
    with db:
        db.executescript("BEGIN IMMEDIATE;\n" + DDL)
        fields = {row[1] for row in db.execute("PRAGMA table_info(index_meta)")}
        if "changes" not in fields:
            db.execute("ALTER TABLE index_meta ADD COLUMN changes INTEGER NOT NULL DEFAULT 0")
            db.execute("UPDATE index_meta SET changes=1")
        if "identity" not in fields:
            db.execute("ALTER TABLE index_meta ADD COLUMN identity BLOB")
            db.execute("UPDATE index_meta SET identity=randomblob(16)")
        index_meta.install_sizes(db)
        builder.request_grams(db)
        builder.revise_texts(db)
        ivf.restart_logs(db)


def indexed(db, info):
    """Whether queries on the namespace may use its derived index now.

    An index still in an UPGRADABLE format counts, so that queries need not scan until it is upgraded.
    It lacks only the structures that the upgrade adds, and `current` tells whether those may be
    used too.
    """
    return enabled() and valid(db, info, FORMAT, *UPGRADABLE)


def current(db, info):
    """Whether every derived structure is usable.

    The ordered index of NUMERIC_FORMAT lacks texts and arrays, see ordered.Reader.
    """
    return enabled() and valid(db, info, FORMAT, DOUBLED_FORMAT, NUMERIC_FORMAT)


def drop(db, name):
    """Delete every derived index row of the namespace; documents are untouched."""
    for table in (*TABLES, *ivf.LOG_TABLES):
        db.execute(f"DELETE FROM {table} WHERE name=?", (name,))
    builder.forget(db, name)
    builder.forget_sets(db, name)


class IndexedWrite(NamedTuple):
    """One write as index maintenance sees it, after its documents were stored."""

    encrypted: bool
    before: tuple | None
    schema: dict
    metric: str | None
    deleted: list
    changed: dict
    removed: int
    patched: frozenset | None
    same: dict | None = None


def repeated_vectors(db, name, schema, metric, changed, patched):
    """What ivf.repeated finds for a write to an unencrypted namespace, before it stores its documents."""
    found = columns(schema, metric)
    if not enabled() or (patched is not None and not patched & found.keys()):
        return {}
    return ivf.repeated(db, name, found, changed)


def request_sets(db, name):
    """Queue the building of FieldSets after the commit, if any is unfinished."""
    if builder.unfinished_sets(db, name):
        db.build_work.add(name)


def request_maintenance(db, name):
    """Queue post-commit maintenance (draining and training) for the namespace's vector index."""
    db.index_work.add(name)


def update(store, db, name, write):
    """Maintain every derived structure of a namespace for one write, or drop or rebuild them.

    An index never maintained for this schema is dropped, so that a later coincidence cannot make it
    trusted.
    """
    meta = read_meta(db, name)
    if not enabled() or write.encrypted:
        if meta:
            drop(db, name)
        return
    schema, metric, changed = write.schema, write.metric, write.changed
    accounted = write.removed + len(changed)
    sets, before = [], None
    if write.before is not None:
        sets = field_sets(db, name)
        before = effective(write.before[0], sets), write.before[1]
    if write.before is None:
        drop(db, name)
        current = signature(schema, metric)
        db.execute("INSERT INTO index_meta VALUES(?,?,0,?,0,randomblob(16))", (name, FORMAT, current))
        meta = IndexMeta(FORMAT, docs=0, signature=current, changes=accounted)
        track_size(db, name)
    elif meta is None:
        return
    elif meta.version == BUILDING:
        if passed := builder.follow(db, name, meta, write, accounted):
            _maintain(store, db, name, passed, sets, attributes.posted)
        return
    elif meta.version not in (FORMAT, *UPGRADABLE) or meta.signature != signature(*before):
        drop(db, name)
        return
    elif meta.changes != accounted or (
        write.before != (schema, metric) and columns(*write.before) != columns(schema, metric)
    ):
        rebuild(store, db, name)
        return
    if retyped := _retyped(write):
        builder.forget_fields(db, name, retyped)
        sets = field_sets(db, name)
        kept = {field: spec for field, spec in write.before[0].items() if field not in retyped}
        write = write._replace(before=(kept, write.before[1]))
    db.execute(
        "UPDATE index_meta SET docs=?,changes=0 WHERE name=?",
        (meta.docs - write.removed + len(changed), name),
    )
    if meta.version in UPGRADABLE:
        builder.account(db, name, accounted)
    if _maintain(store, db, name, write, sets, posted_in(meta.version)):
        request_maintenance(db, name)
    if write.before is not None and write.before != (schema, metric):
        later = meta.version == FORMAT and store.builds_later() and not builder.small(db, name)
        builder.change_sets(store, db, name, write.before[0], schema, later)
        sets = field_sets(db, name)
        described = signature(effective(schema, sets), metric)
        db.execute("UPDATE index_meta SET signature=? WHERE name=?", (described, name))
    if sets:
        request_sets(db, name)


def _retyped(write):
    """The attributes that a write dropped and gave back with another type.

    To the index these attributes left and new ones came, since the old type says nothing about the
    new values.
    """
    if write.before is None:
        return set()
    old, new = write.before[0], write.schema
    return {field for field in old.keys() & new.keys() if type_of(old[field]) != type_of(new[field])}


def _maintain(store, db, name, write, sets, posted):
    """Update the entries of a write's documents; return whether the vectors need maintenance.

    `posted` is what posted_in returns for the index. An attribute that leaves the schema may have
    postings of an older format besides.
    The FieldSets are those before the write. What it changes about the indexing of an attribute that
    documents already had is left to builder.change_sets.
    """
    changed = write.changed
    before = effective(write.before[0], sets) if write.before else {}
    after = {field: before.get(field, spec) for field, spec in write.schema.items()}
    rows = write.deleted, changed, write.patched
    dropped = {field: spec for field, spec in before.items() if field not in write.schema}
    held = posted(before) | attributes.fields(dropped)
    attributes.update(db, name, held, posted(after), *rows)
    ordered.update(db, name, ordered.fields(before), ordered.fields(after), *rows)
    stored = text_index.stored_names(before)
    text_index.update(db, name, text_index.fields(before), text_index.fields(after), *rows, stored)
    grams.update(db, name, grams.fields(before), grams.fields(after), *rows)
    builder.follow_sets(db, name, sets, write)
    vectors = columns(write.schema, write.metric)
    if write.patched is not None and not write.patched & vectors.keys():
        changed = {}
    migrate = store.worker is None
    return ivf.update(db, name, vectors, write.deleted, changed, migrate=migrate, same=write.same)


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
    indexed = attributes.posted(info["schema"])
    ordered_fields = ordered.fields(info["schema"])
    text_fields = text_index.fields(info["schema"])
    gram_fields = grams.fields(info["schema"])
    docs = 0
    for rows in batched(store.documents(db, name), REBUILD_BATCH_ROWS):
        docs += len(rows)
        attributes.insert(db, name, indexed, rows)
        ordered.insert(db, name, ordered_fields, rows)
        text_index.insert(db, name, text_fields, rows)
        grams.insert(db, name, gram_fields, rows)
        ivf.insert(db, name, found, rows)
    db.execute("UPDATE index_meta SET docs=? WHERE name=?", (docs, name))
    track_size(db, name)
    if found:
        request_maintenance(db, name)


def upgrade(store, db, name):
    """Bring a valid index of an UPGRADABLE format to FORMAT by adding only what that format lacks.

    This avoids recreating the text index and retraining the vectors under the write lock. It runs
    in the caller's transaction, so a crash leaves the old format, which the next start upgrades.
    The rows of `ordered` are deleted first, as an older build may have left stale ones.
    """
    builder.forget(db, name)
    info = store.info(db, name)
    if read_meta(db, name).version != DOUBLED_FORMAT:
        db.execute("DELETE FROM ordered WHERE name=?", (name,))
        for rows in batched(store.documents(db, name), REBUILD_BATCH_ROWS):
            ordered.insert(db, name, ordered.fields(info["schema"]), rows)
        track_size(db, name)
    builder.clear_doubled(db, name, info["wanted_schema"])
    db.execute("UPDATE index_meta SET version=? WHERE name=?", (FORMAT, name))
    builder.restart_filter_sets(db, name)
    request_sets(db, name)
    request_maintenance(db, name)


def status(db, info, rows, size):
    """The index status that metadata shows, for a namespace of `rows` documents of `size` bytes.

    'updating' while a namespace that should have an index has none, or its queries wait for the
    entries that a schema change asked for. What is unindexed then is estimated from the share of
    the documents that the build has yet to reach.
    """
    if not enabled() or read_layout(db, info["name"]).encrypted:
        return {"status": "up-to-date"}
    left = rows
    if (build := builder.read(db, info["name"])) is not None:
        left = max(0, rows - build.docs)
    elif valid(db, info):
        cursors = [one.cursor for one in field_sets(db, info["name"]) if one.state == BUILDING_SET]
        cursors += sparse_index.cursors(db, info["name"])
        if not cursors:
            return {"status": "up-to-date"}
        if None not in cursors:
            after = "SELECT count(*) FROM docs WHERE name=? AND key>?"
            left = db.execute(after, (info["name"], min(cursors))).fetchone()[0]
    return {
        "status": "updating",
        "unindexed_bytes": size * left // max(rows, 1),
        "unindexed_rows": left,
    }


def clone(store, db, source, name):
    """Leave an unencrypted copy or branch destination indexed, sharing the source's training.

    The size of a copy is measured, because its documents are encoded again.
    """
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
    fields = "kind,stored,field,config,state,cursor"
    db.execute(
        f"""INSERT INTO field_sets(name,{fields},target)
        SELECT ?,{fields},(SELECT identity FROM index_meta WHERE name=?) FROM field_sets
        JOIN index_meta USING(name) WHERE name=? AND target=identity""",
        (name, name, source),
    )
    request_sets(db, name)
    track_size(db, name)
    request_maintenance(db, name)


def adopt(db, snapshot, source, name, totals):
    """Make stored index rows the index of a new copy, as clone() does; `totals` are those of track_size.

    What else belongs to the index of the source is read from `snapshot`, a transaction of its own.
    """
    fields = index_meta.TABLES["index_meta"].removesuffix(",identity")
    described = snapshot.execute(f"SELECT {fields} FROM index_meta WHERE name=?", (source,)).fetchone()
    db.execute(
        f"INSERT INTO index_meta(name,{fields},identity) VALUES(?,?,?,?,randomblob(16))",
        (name, *described),
    )
    fields = "kind,stored,field,config,state,cursor"
    found = snapshot.execute(
        f"SELECT {fields} FROM field_sets JOIN index_meta USING(name) WHERE name=? AND target=identity",
        (source,),
    )
    db.executemany(
        f"""INSERT INTO field_sets(name,{fields},target)
        SELECT name,?,?,?,?,?,?,identity FROM index_meta WHERE name=?""",
        [(*one, name) for one in found],
    )
    request_sets(db, name)
    track_size(db, name, totals)
    request_maintenance(db, name)


def backfill(store, stop=None):
    """Index every namespace that lacks an index, then measure documents of older releases."""
    _backfill_indexes(store, stop)
    _until_free(stop, "measuring documents", lambda: builder.measure_documents(store, stop))


def _backfill_indexes(store, stop):
    """Index every unindexed, unencrypted namespace in short write transactions.

    One read finds the namespaces that need any of it, so the others cost no transaction of their own.
    `stop` is an optional threading.Event checked between namespaces and between the steps of a
    build, which the next start resumes. With `stop`, a namespace that fails is tried again, after
    pauses that grow, until it succeeds, as another writer may have held the write lock for too
    long. Without it, the error is raised.
    """
    left = _left[store] = {}
    if not enabled():
        return
    with store.transaction() as db:
        names = [row[0] for row in db.execute("SELECT name FROM namespaces ORDER BY name")]
    left.update(dict.fromkeys(names))
    started = time.monotonic()
    due = _survey(store, stop)
    for name in names:
        if name not in due:
            del left[name]
    rebuilt, pause = 0, RETRY_SECONDS
    while left:
        for position, name in enumerate(names, 1):
            if name not in left:
                continue
            if stop is not None and stop.is_set():
                logger.info("index backfill stopped after %d of %d namespaces", position - 1, len(names))
                return
            try:
                complete = _backfill_one(store, name, position, len(names), stop)
            except Exception as error:
                if stop is None:
                    raise
                if is_busy(error):
                    logger.info(
                        "index backfill of namespace %s found the database busy; will retry", name
                    )
                    break
                logger.exception("index backfill of namespace %s failed; will retry", name)
                continue
            rebuilt += complete
            if complete or stop is None or not stop.is_set():
                del left[name]
                pause = RETRY_SECONDS
        if left:
            stop.wait(pause)
            pause = min(2 * pause, MAX_RETRY_SECONDS)
    if rebuilt:
        logger.info(
            "index backfill rebuilt %d of %d namespaces in %.1f s",
            rebuilt,
            len(names),
            time.monotonic() - started,
        )


def backfill_left(store):
    """How many namespaces the latest backfill of a store has yet to look at or to finish."""
    return len(_left.get(store, ()))


def _maybe_maintained(db):
    """The names of all namespaces that ivf.run_maintenance may have work for, and some more.

    A column that was never trained, has too few vectors for it and a short log needs none.
    """
    found = """SELECT DISTINCT name FROM centroids UNION SELECT name FROM ivf_state WHERE count>=?
        UNION SELECT name FROM vector_changes GROUP BY name,col HAVING count(*)>?"""
    return {name for (name,) in db.execute(found, (settings.train_min, ivf.LOG_ROWS))}


def _survey(store, stop):
    """The names of namespaces that _backfill_one has to look at, found in one read transaction.

    For those whose index is valid and has nothing to clean up, it queues the unfinished FieldSets and
    the maintenance of the vector index, if there may be any. All that `stop` leaves unread is returned.
    """
    due, signatures = set(), {}
    with store.transaction() as db:
        special = {
            name
            for table in ("layouts", "untyped_arrays", "field_sets")
            for (name,) in db.execute(f"SELECT DISTINCT name FROM {table}")
        }
        unclean = {name for (name,) in db.execute("SELECT name FROM index_builds")}
        unclean.update(builder.void_sets(db))
        maintained = _maybe_maintained(db)
        rows = db.execute(
            """SELECT name,schema_json,metric,version,signature,changes
            FROM namespaces LEFT JOIN index_meta USING(name)"""
        )
        for name, schema, metric, version, stored, changes in rows:
            if name in unclean or stop is not None and stop.is_set():
                due.add(name)
                continue
            try:
                if name in special:
                    info = store.info(db, name)
                    if read_layout(db, name).encrypted:
                        continue
                    ready = valid(db, info)
                else:
                    if (schema, metric) not in signatures:
                        if len(signatures) == SURVEYED_SCHEMAS:
                            signatures.clear()
                        signatures[schema, metric] = signature(json.loads(schema), metric)
                    ready = (version, stored, changes) == (FORMAT, signatures[schema, metric], 0)
                if not ready:
                    due.add(name)
                    continue
                if name in special or '"sparse_knn"' in schema:
                    request_sets(db, name)
            except Exception:
                logger.exception("could not tell whether the index of namespace %s is complete", name)
                due.add(name)
                continue
            if name in maintained:
                request_maintenance(db, name)
    return due


def _backfill_one(store, name, position, total, stop=None):
    """Rebuild or upgrade one namespace's index if it is not valid, else queue its maintenance.

    It returns whether the index was not valid and is now.
    """
    started = time.monotonic()
    with store.transaction(write=True) as db:
        info = store.info(db, name, optional=True)
        if not info or read_layout(db, name).encrypted:
            return False
        if valid(db, info):
            builder.forget(db, name)
            builder.forget_void_sets(db, name)
            request_sets(db, name)
            request_maintenance(db, name)
            return False
        upgradable = valid(db, info, *UPGRADABLE)
        action = "upgrading" if upgradable else "rebuilding"
        logger.info("index backfill %d of %d: %s namespace %s", position, total, action, name)
        complete = builder.small(db, name)
        if complete:
            (upgrade if upgradable else rebuild)(store, db, name)
            request_sets(db, name)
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
    """Run a build to its end; return whether it got there."""
    what = f"index build of namespace {name}"
    return _until_free(stop, what, lambda: builder.run(store, name, stop))


def _until_free(stop, what, work):
    """work(), called again after a pause when other writers keep the write lock for too long.

    `what` names it in the log. Without `stop`, a threading.Event, the error is raised.
    """
    while True:
        try:
            return work()
        except sqlite3.OperationalError as error:
            if stop is None or not is_busy(error):
                raise
            logger.info("%s found the database busy; will retry", what)
            stop.wait(RETRY_SECONDS)


@dataclass
class _Expected:
    """What the derived structures should hold, collected in one pass over the documents."""

    schema: dict
    found: dict
    attribute_fields: dict
    ordered_fields: dict
    text_fields: dict
    stored: dict
    gram_fields: dict
    building: list
    docs: int = 0
    vectors: dict = field(default_factory=dict)
    attrs: set = field(default_factory=set)
    ordered: set = field(default_factory=set)
    postings: set = field(default_factory=set)
    lengths: set = field(default_factory=set)
    gram_texts: set = field(default_factory=set)
    totals: Counter = field(default_factory=Counter)

    def add(self, row):
        """Account for one stored document."""
        self.docs += 1
        self._add_filters(row, self.attribute_fields, self.ordered_fields)
        self._add_texts(row, self.text_fields, self.stored)
        self.gram_texts.update(grams.entries(row, self.gram_fields))
        for one in self.building:
            if one.cursor is None or str(row["id"]) > one.cursor:
                continue
            if one.kind == TEXT:
                self._add_texts(row, {one.field: one.config}, {one.field: one.stored})
            elif one.kind == GRAMS:
                self.gram_texts.update(grams.entries(row, {one.field: None}))
            else:
                only = {one.field: self.schema[one.field]}
                self._add_filters(row, attributes.posted(only), ordered.fields(only))
        for col in self.found:
            if row.get(col) is not None:
                self.vectors[col, str(row["id"])] = ivf.vector_blob(row[col])

    def _add_filters(self, row, posted, numeric):
        self.attrs.update(attributes.entries(row, posted))
        self.ordered.update(ordered.entries(row, numeric))

    def _add_texts(self, row, indexed, stored):
        for name, key, words, length in text_index.entries(row, indexed):
            name = stored.get(name, name)
            self.postings.update((name, term, key, tf, length) for term, tf in words.items())
            self.lengths.add((name, key, length))
            self.totals[name] += length


def _differences(name, label, items):
    """One problem line for a non-empty collection of mismatches, else nothing."""
    return [f"{name}: {len(items)} {label}, e.g. {sorted(items)[:3]}"] if items else []


def _entries(db, name, table):
    """The index rows of a table with entries of attributes, without those of sets being deleted."""
    kind = next(kind for kind, tables in builder.SET_TABLES.items() if table in tables)
    ignored = {
        one.stored
        for one in field_sets(db, name)
        if one.kind == kind
        and (one.state == LEAVING or one.state == BUILDING_SET and one.cursor is None)
    }
    rows = db.execute(f"SELECT {TABLES[table]} FROM {table} WHERE name=?", (name,))
    return {tuple(row) for row in rows if row[0] not in ignored}


def _stored_vectors(db, name, found):
    """The vectors of the sidecar, of the columns `found`, keyed by (column, document key)."""
    rows = db.execute(bodies.resolved(db, "SELECT col,key,vec FROM vectors WHERE name=?"), (name,))
    return {
        (col, key): bodies.vector(vec, found[col].dims).tobytes() if col in found else bytes(vec)
        for col, key, vec in rows
    }


def verify_vectors(db, name, expected):
    """Problems with the vector sidecar's contents compared with the documents."""
    actual = _stored_vectors(db, name, expected.found)
    wanted = expected.vectors
    differ = [key for key in wanted.keys() & actual.keys() if wanted[key] != actual[key]]
    return [
        *_differences(name, "vectors missing", wanted.keys() - actual.keys()),
        *_differences(name, "unexpected vectors", actual.keys() - wanted.keys()),
        *_differences(name, "vectors differ", differ),
    ]


def verify_attributes(db, name, expected):
    """Problems with the attribute postings compared with the documents.

    That of DOUBLED_FORMAT may have some of the postings that the upgrade deletes, or none.
    """
    actual = _entries(db, name, "attrs")
    if read_meta(db, name).version == DOUBLED_FORMAT:
        own = attributes.posted(expected.schema)
        actual = {entry for entry in actual if entry[0] in own}
    return [
        *_differences(name, "attribute postings missing", expected.attrs - actual),
        *_differences(name, "unexpected attribute postings", actual - expected.attrs),
    ]


def verify_ordered(db, name, expected):
    """Problems with the ordered attribute index compared with the documents.

    That of NUMERIC_FORMAT may have some of the entries that the upgrade adds, or none.
    """
    actual, wanted = _entries(db, name, "ordered"), expected.ordered
    if read_meta(db, name).version == NUMERIC_FORMAT:
        numbers = ordered.sorted_fields(expected.schema)
        actual, wanted = (
            {entry for entry in found if entry[0] in numbers} for found in (actual, wanted)
        )
    return [
        *_differences(name, "ordered entries missing", wanted - actual),
        *_differences(name, "unexpected ordered entries", actual - wanted),
    ]


def verify_sizes(db, name, expected):
    """Problems with the tracked document count and bytes compared with the stored documents."""
    row = db.execute("SELECT docs,bytes,logical FROM namespace_sizes WHERE name=?", (name,)).fetchone()
    logical = db.execute(
        f"SELECT coalesce(sum({bodies.LOGICAL}),0) FROM docs WHERE name=?", (name,)
    ).fetchone()
    tracked, measured = row and tuple(row), (*measured_totals(db, name), *logical)
    if tracked == measured or tracked == (*measured[:2], None):
        return []
    return [f"{name}: namespace_sizes is {tracked}, documents, bytes and logical bytes are {measured}"]


def verify_text(db, name, expected):
    """Problems with the BM25 postings, lengths and totals compared with the documents."""
    problems = []
    for table, wanted in (
        ("postings", expected.postings),
        ("text_lengths", expected.lengths),
        ("text_totals", set(expected.totals.items())),
    ):
        actual = _entries(db, name, table)
        problems += _differences(name, f"{table} entries missing", wanted - actual)
        problems += _differences(name, f"unexpected {table} entries", actual - wanted)
    return problems


def verify_grams(db, name, expected):
    """Problems with the trigrams and the folded texts compared with the documents."""
    problems, texts = [], expected.gram_texts
    trigrams = {(field, gram, key) for field, key, text in texts for gram in grams.grams(text)}
    for table, wanted in ("grams", trigrams), ("gram_texts", texts):
        actual = _entries(db, name, table)
        problems += _differences(name, f"{table} entries missing", wanted - actual)
        problems += _differences(name, f"unexpected {table} entries", actual - wanted)
    return problems


def verify_clusters(db, name, expected):
    """Problems with IVF placement, generations and per-column counts."""
    found = expected.found
    actual = _stored_vectors(db, name, found)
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
        return []
    if read_layout(db, name).encrypted or not valid(db, info, FORMAT, DOUBLED_FORMAT, NUMERIC_FORMAT):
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
        info["wanted_schema"],
        columns(schema, metric),
        posted_in(meta.version)(schema),
        ordered.fields(schema),
        text_index.fields(schema),
        text_index.stored_names(schema),
        grams.fields(schema),
        [one for one in field_sets(db, name) if one.state == BUILDING_SET],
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
        verify_grams,
        verify_clusters,
    ):
        problems += check(db, name, expected)
    return problems + sparse_index.verify(store, db, name)


if __name__ == "__main__":
    from .index_cli import main

    sys.exit(main())
