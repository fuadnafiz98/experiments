"""Index builds in short write transactions: startup backfill, format upgrade, command-line rebuild.

A build deletes what an earlier index left and then walks the documents in key order. Every step is
one write transaction that indexes documents and moves the stored cursor, so a killed build resumes
from its last commit. A build from nothing marks the index with BUILDING, which no query trusts,
until its last step; an upgrade leaves the old index in use. Writes keep the entries of the
documents up to the cursor exact and leave the others to the build. A schema change builds a
FieldSet the same way.

SET_TABLES has the totals last, because deletes subtract from them as long as there are lengths. In
the table of builds, `cursor` is the key of the last indexed document, or null while old rows are
deleted; `target` is the identity of the index being built; `docs` and `bytes` measure the documents
up to the cursor; `changes` counts the document changes that no update accounted for.
"""

import json
import logging
import math
import sqlite3
import time
from collections import deque
from contextlib import closing, nullcontext, suppress
from itertools import chain, count
from typing import NamedTuple

from . import attributes, bodies, bulk, grams, ivf, ordered, sparse_index, text_index
from .config import index_settings
from .index_meta import (
    BUILDING,
    BUILDING_SET,
    DOUBLED_FORMAT,
    FILTERS,
    FORMAT,
    GRAMS,
    LEAVING,
    SERVING,
    TEXT,
    TEXT_RULES,
    UPGRADABLE,
    UPGRADABLE_FORMAT,
    FieldSet,
    columns,
    effective,
    enabled,
    field_sets,
    posted_in,
    read_meta,
    signature,
    track_size,
    valid,
)
from .layout import Codec, KeyUnavailable, read_layout
from .text import revised
from .worker import AGAIN, next_size
from .worker import BUILD as BUILD
from .worker import DROP as DROP
from .worker import STEP_SECONDS as DROP_STEP_SECONDS

logger = logging.getLogger(__name__)

REBUILD, UPGRADE = "rebuild", "upgrade"
STEP_SECONDS = 0.04
FIRST_WORK_MS, MIN_WORK_MS, MAX_WORK_MS = 15, 5, 40
GROUP_ROWS = 20
GROUP_BYTES = 256 * 1024
CLEAR_ROWS = 500
OWN_CHECKPOINT_SHARE = 0.5
SPARSE_READING = 5
AFTER_KEYS = "\U0010ffff" * 65
DDL = f"""
CREATE TABLE IF NOT EXISTS index_builds(
    name TEXT PRIMARY KEY REFERENCES namespaces ON DELETE CASCADE,
    kind TEXT NOT NULL, cursor TEXT, target BLOB NOT NULL,
    docs INTEGER NOT NULL DEFAULT 0, bytes INTEGER NOT NULL DEFAULT 0,
    changes INTEGER NOT NULL DEFAULT 0
);
CREATE TRIGGER IF NOT EXISTS build_insert AFTER INSERT ON docs BEGIN
    UPDATE index_builds SET changes=changes+1,
        docs=docs+coalesce(new.key<=cursor,0),
        bytes=bytes+CASE WHEN new.key<=cursor THEN
            coalesce((SELECT {bodies.SIZE} FROM payloads WHERE pid=new.pid),0) ELSE 0 END
    WHERE name=new.name;
END;
CREATE TRIGGER IF NOT EXISTS build_delete BEFORE DELETE ON docs BEGIN
    UPDATE index_builds SET changes=changes+1,
        docs=docs-coalesce(old.key<=cursor,0),
        bytes=bytes-CASE WHEN old.key<=cursor THEN
            coalesce((SELECT {bodies.SIZE} FROM payloads WHERE pid=old.pid),0) ELSE 0 END
    WHERE name=old.name;
END;
"""
PRIMARY_KEYS = {
    "attrs": "field,value,key",
    "ordered": "field,value,key",
    "postings": "field,term,key",
    "text_lengths": "field,key",
    "text_totals": "field",
    "grams": "field,gram,key",
    "gram_texts": "field,key",
    "vectors": "col,key",
    "ivf": "col,gen,cluster,key",
    "centroids": "col,gen",
    "ivf_state": "col",
    "vector_changes": "col,rev,key",
    "vector_change_floor": "col",
}
DROPPED_FIRST = (
    "pins",
    "branches",
    "layouts",
    "write_windows",
    "untyped_arrays",
    "index_builds",
    "field_sets",
    "namespace_sizes",
)
DROPPED_DOCUMENTS = 25
WINDOWED = {"postings": "term", "ordered": "value", "attrs": "value"}
WINDOW_ROWS = 100_000
DROP_STEPS_FOR_COPY = 4
DROP_CACHE_KILOBYTES = 16 * 1024
MAX_COPIES, REST_PAGES = 8, 200
REST_SHARE, LONGEST_REST = 4, 0.5
OTHER_WRITERS_SECONDS = 10.0
SET_TABLES = {FILTERS: ("attrs", "ordered"), TEXT: ("postings", "text_lengths", "text_totals")}
SET_TABLES[GRAMS] = ("grams", "gram_texts")


class Build(NamedTuple):
    """The progress of an unfinished build; see DDL."""

    kind: str
    cursor: str | None
    docs: int
    bytes: int
    changes: int


def read(db, name):
    """The unfinished Build of the namespace's present index, or None."""
    row = db.execute(
        """SELECT kind,cursor,index_builds.docs,bytes,index_builds.changes
        FROM index_builds JOIN index_meta USING(name) WHERE name=? AND target=identity""",
        (name,),
    ).fetchone()
    return row and Build(*row)


def forget(db, name):
    """Delete the progress of a build that is finished or void."""
    db.execute("DELETE FROM index_builds WHERE name=?", (name,))


def small(db, name):
    """Whether a namespace has so few documents that one transaction may build its index."""
    beyond = "SELECT 1 FROM docs WHERE name=? LIMIT 1 OFFSET ?"
    return db.execute(beyond, (name, GROUP_ROWS)).fetchone() is None


def _start(db, name, kind, described):
    """Begin a build, also in place of an unfinished one; `described` is the signature to reach."""
    if kind == REBUILD:
        db.execute(
            "INSERT OR REPLACE INTO index_meta VALUES(?,?,0,?,0,randomblob(16))",
            (name, BUILDING, described),
        )
        forget_sets(db, name)
    else:
        restart_filter_sets(db, name)
    db.execute(
        """INSERT OR REPLACE INTO index_builds(name,kind,target)
        SELECT name,?,identity FROM index_meta WHERE name=?""",
        (kind, name),
    )


def _indexes_anew(write):
    """Whether a write changes how an attribute of the stored documents is indexed."""
    (schema, metric), old = write.before, write.before[0]
    return any(
        before.get(name) != after.get(name)
        for before, after in (
            (columns(schema, metric), columns(write.schema, write.metric)),
            (attributes.fields(schema), attributes.fields(write.schema)),
            (ordered.fields(schema), ordered.fields(write.schema)),
            (text_index.fields(schema), text_index.fields(write.schema)),
            (grams.fields(schema), grams.fields(write.schema)),
        )
        for name in old
    )


def follow(db, name, meta, write, accounted):
    """The part of a write that a build from nothing has passed, or None if there is no such part.

    `accounted` is the number of document changes the write made. A write after which the finished
    part would not fit the documents or the schema any more starts the build again.
    """
    build = read(db, name)
    if build is None:
        return None
    described = signature(write.schema, write.metric)
    if build.changes != accounted or meta.signature != signature(*write.before) or _indexes_anew(write):
        _start(db, name, REBUILD, described)
        return None
    db.execute("UPDATE index_meta SET signature=?,changes=0 WHERE name=?", (described, name))
    db.execute("UPDATE index_builds SET changes=0 WHERE name=?", (name,))
    if build.cursor is None:
        return None
    return write._replace(
        deleted=[key for key in write.deleted if str(key) <= build.cursor],
        changed={key: row for key, row in write.changed.items() if str(key) <= build.cursor},
    )


def account(db, name, changes):
    """Account for the document changes of a write that updated the index an upgrade works on."""
    db.execute("UPDATE index_builds SET changes=changes-? WHERE name=?", (changes, name))


def _clear(db, name, tables, until, stored=None):
    """Delete rows of an earlier index until the time `until`; return whether there were any.

    With `stored`, only rows with this value of the column `field` are deleted. The key omits
    `field` where an equality fixes it, since SQLite does not seek by such a comparison.
    """
    found = False
    which, args = ("name=?", (name,)) if stored is None else ("name=? AND field=?", (name, stored))
    for table in tables:
        key = PRIMARY_KEYS[table]
        if stored is not None and key != "field":
            key = key.removeprefix("field,")
        for deleted in _delete_groups(db, table, key, which, args, CLEAR_ROWS):
            found |= deleted
            if found and time.monotonic() >= until:
                return True
    return found


def _delete_groups(db, table, key, which, args, rows):
    """Delete the rows that `which` selects in the order of `key`, at most `rows` for each item taken.

    An item is whether there were any; the last one comes with the end of the rows.
    """
    beyond = f"SELECT {key} FROM {table} WHERE {which} ORDER BY {key} LIMIT 1 OFFSET ?"
    last = ()
    while last is not None:
        last = db.execute(beyond, (*args, rows)).fetchone()
        rest = "" if last is None else f" AND ({key})<({','.join('?' for _ in last)})"
        deleted = db.execute(f"DELETE FROM {table} WHERE {which}{rest}", (*args, *(last or ())))
        yield deleted.rowcount > 0


def is_dropped(db, name):
    """Whether rows of a deleted namespace of this name may still be stored."""
    return db.execute("SELECT 1 FROM dropped WHERE name=?", (name,)).fetchone() is not None


def drop(db, name, until):
    """Record that the rows of a namespace just deleted have to go and remove some until `until`.

    It returns whether none is left. What says how to read the documents goes at once.
    """
    db.execute("INSERT INTO dropped VALUES(?)", (name,))
    for table in DROPPED_FIRST:
        db.execute(f"DELETE FROM {table} WHERE name=?", (name,))
    return _remove_dropped(db, name, until)


def _remove_dropped(db, name, until):
    """Remove rows of a deleted namespace until the time `until`; return whether none is left.

    The rows of the sparse sets go before the sets, whose trigger would delete all that is left. The
    documents go last; the triggers that count them find no record then.
    """
    if not is_dropped(db, name):
        return True
    for (number,) in db.execute("SELECT id FROM sparse_sets WHERE name=?", (name,)).fetchall():
        while sparse_index.clear(db, number):
            if time.monotonic() >= until:
                return False
    for table in ("sparse_sets", "index_meta"):
        db.execute(f"DELETE FROM {table} WHERE name=?", (name,))
    while _clear(db, name, PRIMARY_KEYS, until):
        if time.monotonic() >= until:
            return False
    for _ in _delete_groups(db, "docs", "key", "name=?", (name,), DROPPED_DOCUMENTS):
        if time.monotonic() >= until:
            break
    if db.execute("SELECT 1 FROM docs WHERE name=? LIMIT 1", (name,)).fetchone():
        return False
    db.execute("DELETE FROM dropped WHERE name=?", (name,))
    return True


class _Entries(NamedTuple):
    """Entries of one table and attribute that have one of `values` and a key up to `bound`."""

    table: str
    field: str
    values: list
    rows: int
    bound: str


class _Windows:
    """An order for the removal of a deleted namespace's entries that writes few pages.

    The tables in WINDOWED have a second tree, sorted by key. If all rows of a word go before those
    of the next one, each row lies in another page of that tree, and a step writes a page for every
    row. So a window has the rows of the first documents by key, WINDOW_ROWS of them, whose part of
    the second tree is small, and they go in the order of the primary key. A table with fewer rows
    is left to _remove_dropped, and so are values that do not pass through JSON.
    """

    def __init__(self, store, name):
        self._store, self._name = store, name
        self._tables = deque(WINDOWED)
        self._waiting = deque()
        self._removed = True

    def read(self):
        """Read the next window if the last one is removed, in a transaction that blocks no writer."""
        while not self._waiting and self._tables:
            if not self._removed:
                self._tables.popleft()
                self._removed = True
                continue
            table, self._removed = self._tables[0], False
            with self._store.transaction() as db:
                self._waiting.extend(self._window(db, table))

    def _window(self, db, table):
        """The _Entries of the first documents of a table, at most CLEAR_ROWS rows in each if possible."""
        source, column = f"{table} INDEXED BY {table}_keys WHERE name=?", WINDOWED[table]
        beyond = f"SELECT key FROM {source} ORDER BY key LIMIT 1 OFFSET ?"
        if (last := db.execute(beyond, (self._name, WINDOW_ROWS)).fetchone()) is None:
            return
        sql = f"""SELECT field,{column} AS value,count(*) AS rows FROM {source} AND key<=?
            AND typeof({column}) IN ('text','integer') GROUP BY field,{column} ORDER BY field,{column}"""
        found = bulk.columns(db, sql, (self._name, last[0]), ("field", "value", "rows"))
        entries = None
        for field, value, rows in zip(*found, strict=True):
            if entries and entries.field == field and entries.rows + rows <= CLEAR_ROWS:
                entries.values.append(value)
                entries = entries._replace(rows=entries.rows + rows)
                continue
            if entries:
                yield entries
            entries = _Entries(table, field, [value], rows, last[0])
        if entries:
            yield entries

    def remove(self, db, until):
        """Delete rows of the window until the time `until`; return whether it had any left."""
        if not self._waiting:
            return False
        while self._waiting:
            entries = self._waiting[0]
            for deleted in self._delete(db, entries):
                self._removed |= deleted
                if deleted and entries.rows > CLEAR_ROWS and time.monotonic() >= until:
                    return True
            self._waiting.popleft()
            if time.monotonic() >= until:
                break
        return True

    def _delete(self, db, entries):
        """Delete the rows of `entries`, at most CLEAR_ROWS for each item taken; see _delete_groups."""
        table = f"{entries.table} {bulk.by_value(entries.table)}"
        marks = ",".join("?" for _ in entries.values)
        which = f"name=? AND field=? AND {WINDOWED[entries.table]} IN ({marks}) AND key<=?"
        args = (self._name, entries.field, *entries.values, entries.bound)
        if entries.rows > CLEAR_ROWS:
            yield from _delete_groups(db, table, "key", which, args, CLEAR_ROWS)
        else:
            yield db.execute(f"DELETE FROM {table} WHERE {which}", args).rowcount > 0


def finish_drop(store, name, stop=None, make_way=None, urgent=False):
    """Remove the rows that are left of a deleted namespace; return whether none is left.

    AGAIN means that `make_way` returned true; see _run_steps. If it is `urgent`, as somebody waits for
    the name, other writers get no rest from it. The rows of a copy that this process is storing stay,
    and one of another process finds its row in `layouts` gone; see copying.py.
    """
    windows = _Windows(store, name)

    def step(db, until, first):
        if name in store.copies:
            return True
        db.execute("DELETE FROM layouts WHERE name=? AND name IN (SELECT name FROM dropped)", (name,))
        if is_dropped(db, name) and windows.remove(db, until):
            return None
        return _remove_dropped(db, name, until) or None

    return _run_steps(store, stop, step, make_way, name, DROP, windows.read, urgent)


def dropped(store):
    """The names of the deleted namespaces that have rows left."""
    with store.transaction() as db:
        return [name for (name,) in db.execute("SELECT name FROM dropped ORDER BY name")]


def clear_doubled(db, name, schema, until=math.inf):
    """Delete the postings of attributes that the ordered index has; return whether none is left.

    `schema` is the one clients asked for, as sets that are being built have such postings too.
    """
    for field in sorted(attributes.fields(schema).keys() - attributes.posted(schema).keys()):
        if _clear(db, name, ("attrs",), until, field) and time.monotonic() >= until:
            return False
    return True


def _finish_doubled(db, info, until):
    """Bring an index of DOUBLED_FORMAT to FORMAT; return None while there are postings to delete."""
    name = info["name"]
    if not clear_doubled(db, name, info["wanted_schema"], until):
        return None
    db.execute("UPDATE index_meta SET version=? WHERE name=?", (FORMAT, name))
    forget(db, name)
    db.index_work.add(name)
    if unfinished_sets(db, name):
        db.build_work.add(name)
    return True


def _groups(stored, openings=()):
    """(documents, key of the last one, their bytes) for groups of (key, stored body) rows; see _walk."""
    group, size = [], 0
    for key, body in stored:
        row, length = bodies.read(body, openings)
        group.append(row)
        size += length
        if len(group) >= GROUP_ROWS or size >= GROUP_BYTES:
            yield group, key, size
            group, size = [], 0
    if group:
        yield group, key, size


def _insert(db, info, kind, rows):
    """Add the index entries of documents that the build has not indexed yet."""
    name, schema = info["name"], info["schema"]
    if kind == UPGRADE:
        source = "ordered INDEXED BY ordered_keys WHERE name=?"
        attributes.delete_keys(db, source, (name,), [str(row["id"]) for row in rows])
        ordered.insert(db, name, ordered.fields(schema), rows)
        return
    attributes.insert(db, name, attributes.posted(schema), rows)
    ordered.insert(db, name, ordered.fields(schema), rows)
    text_index.insert(db, name, text_index.fields(schema), rows)
    grams.insert(db, name, grams.fields(schema), rows)
    ivf.insert(db, name, columns(schema, info["metric"]), rows)


class _Walked(NamedTuple):
    """How far a walk over the documents got: key of the last one, their number and bytes."""

    cursor: str | None
    docs: int
    size: int
    finished: bool


def _walk(db, name, cursor, until, insert, openings=()):
    """Pass the documents after the key `cursor` to `insert`, in groups, until the time `until`.

    They lack the vectors that start with one of `openings`; see bodies.read.
    """
    after, args = ("", ()) if cursor is None else (" AND key>?", (cursor,))
    sql = f"SELECT key,body FROM docs JOIN payloads USING(pid) WHERE name=?{after} ORDER BY key"
    docs, size = 0, 0
    with closing(db.execute(sql, (name, *args))) as stored:
        for rows, cursor, read in _groups(stored, openings):
            insert(rows)
            docs, size = docs + len(rows), size + read
            if time.monotonic() >= until:
                return _Walked(cursor, docs, size, False)
    return _Walked(cursor, docs, size, True)


def _advance(db, info, build, until):
    """Index further documents until the time `until`; return whether none is left."""
    name = info["name"]

    def insert(rows):
        _insert(db, info, build.kind, rows)

    cursor, docs, size, finished = _walk(db, name, build.cursor, until, insert)
    db.execute(
        "UPDATE index_builds SET cursor=?,docs=docs+?,bytes=bytes+? WHERE name=?",
        (cursor, docs, size, name),
    )
    return finished


def _finish(db, info, kind):
    """Make a complete index the one that queries use; return whether it has every document.

    An upgraded one has DOUBLED_FORMAT, whose further upgrade only deletes postings.
    """
    name = info["name"]
    build = read(db, name)
    stored = db.execute("SELECT count(*) FROM docs WHERE name=?", (name,)).fetchone()[0]
    if build.docs != stored:
        logger.error("index build of %s has %d of %d documents", name, build.docs, stored)
        _start(db, name, kind, signature(info["schema"], info["metric"]))
        return False
    version = DOUBLED_FORMAT if kind == UPGRADE else FORMAT
    db.execute("UPDATE index_meta SET version=?,docs=?,changes=0 WHERE name=?", (version, stored, name))
    track_size(db, name, (build.docs, build.bytes))
    forget(db, name)
    db.index_work.add(name)
    if unfinished_sets(db, name):
        db.build_work.add(name)
    return True


def _step(store, db, name, until, first, anew):
    """One step of run() in the transaction of `db`; return None while the build has to go on."""
    info = store.info(db, name, optional=True)
    if not info or not enabled() or read_layout(db, name).encrypted:
        return False
    if valid(db, info) and not anew:
        return True
    upgradable = valid(db, info, *UPGRADABLE) and not anew
    if upgradable and read_meta(db, name).version == DOUBLED_FORMAT:
        return _finish_doubled(db, info, until)
    kind = UPGRADE if upgradable else REBUILD
    build = read(db, name)
    if build is None and not first:
        return False
    usable = build and build.kind == kind and not build.changes
    if anew or not usable or not (upgradable or valid(db, info, BUILDING)):
        if kind == REBUILD:
            forget_sets(db, name)
            info = store.info(db, name)
        _start(db, name, kind, signature(info["schema"], info["metric"]))
        build = read(db, name)
    tables = PRIMARY_KEYS if kind == REBUILD else ()
    if upgradable and read_meta(db, name).version == UPGRADABLE_FORMAT:
        tables = ("ordered",)
    if build.cursor is None and _clear(db, name, tables, until):
        return None
    if not _advance(db, info, build, until):
        return None
    return _finish(db, info, kind) and (True if kind == REBUILD else None)


def run(store, name, stop=None, anew=False):
    """Build the index of a namespace unless it is valid; return whether it is complete.

    An unfinished build is resumed; with `anew`, everything is built from nothing. It ends early
    when `stop`, an optional threading.Event, is set, or when the namespace or its index is dropped.
    """

    def step(db, until, first):
        return _step(store, db, name, until, first, anew and first)

    return _run_steps(store, stop, step, name=name)


def _run_steps(store, stop, step, make_way=None, name="", kind=BUILD, prepare=None, urgent=False):
    """Call step(db, until, first), each time in a write transaction, until it returns a result.

    It returns that result, False once `stop` is set, or AGAIN once `make_way` returns true after a
    step. `until` is the time at which a step should end, and `prepare` is called before each step,
    outside its transaction. A second connection keeps the database open, so that no step ends with
    the checkpoint that the last connection to close makes, and it copies the log between steps, so
    that no commit does that before other writers go on. A build cuts a log at OWN_CHECKPOINT_SHARE
    of its limit, so that no client has to do it; for a removal see _rest. `name` and `kind`
    are those of store.transaction.

    The steps of a removal may be lost in a power failure, as the next start repeats them. So their
    commits do not wait for the disk while they hold the write lock; that is left to the copying.
    For `urgent` see finish_drop.
    """
    first, work, removal = True, FIRST_WORK_MS, kind == DROP
    target = DROP_STEP_SECONDS if removal else STEP_SECONDS
    keeping = store.keep_log() if removal else nullcontext()
    with closing(sqlite3.connect(store.path)) as log, keeping:
        log.execute("SELECT 1 FROM namespaces LIMIT 1").fetchone()
        try:
            for number in count(1):
                if stop is not None and stop.is_set():
                    return False
                if prepare is not None:
                    prepare()
                with store.transaction(write=True, name=name, kind=kind, durable=not removal) as db:
                    db.execute("PRAGMA wal_autocheckpoint=0").fetchall()
                    if removal:
                        db.execute(f"PRAGMA cache_size=-{DROP_CACHE_KILOBYTES}")
                    complete = step(db, time.monotonic() + work / 1000, first)
                if complete is not None:
                    return complete
                first = False
                held = db.lock_held
                work = next_size(kind, work, held, MAX_WORK_MS, MIN_WORK_MS, target=target)
                if removal:
                    _rest(store, log, held, number % DROP_STEPS_FOR_COPY == 0, urgent)
                else:
                    log.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchall()
                    store.checkpoint_wal(OWN_CHECKPOINT_SHARE)
                    time.sleep(min(index_settings.drain_pause, held))
                if make_way is not None and make_way():
                    return AGAIN
        finally:
            if removal:
                with suppress(sqlite3.Error):
                    _copy_log(store, log)


def _rest(store, log, held, copying, urgent):
    """Pause after a step of a removal that held the write lock for `held` seconds.

    With `copying`, the write-ahead log is copied into the database first. The copy writes pages all
    over the file. More of them than a disk takes in a second make every sync slow, also that of the
    log, for which each commit waits. The pages grow with the time of the steps, so if there are other
    writers and it is not `urgent`, the pause is REST_SHARE times as long as the step. What they write
    meanwhile is copied after it, as the next write begins the log anew if all is copied and no reader
    needs it.
    """
    if copying:
        _copy_log(store, log)
    others = not urgent and store.write_queue.used_lately(DROP, OTHER_WRITERS_SECONDS)
    time.sleep(min(LONGEST_REST, REST_SHARE * held) if others else min(index_settings.drain_pause, held))
    if copying:
        log.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchall()


def _copy_log(store, log):
    """Copy the write-ahead log into the database, without holding up writers.

    A copy waits for the disk only if nobody wrote meanwhile, which it does not tell. So copies are
    repeated, up to MAX_COPIES times, until two in a row had at most REST_PAGES to copy and copied
    all. If the log reached OWN_CHECKPOINT_SHARE of its limit all the same, it is cut, which waits
    for readers.
    """
    before, whole = 0, 0
    for _ in range(MAX_COPIES):
        _, pages, copied = log.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
        whole = whole + 1 if copied == pages and pages - before <= REST_PAGES else 0
        before = copied
        if whole == 2:
            break
    if pages * log.execute("PRAGMA page_size").fetchone()[0] > store.wal_limit * OWN_CHECKPOINT_SHARE:
        store.checkpoint_wal(OWN_CHECKPOINT_SHARE)


def measure_documents(store, stop=None):
    """Fill in docs.logical where a release before it stored the document; return whether none is left.

    Documents whose key is missing keep the length of their text. Branches share a document, so one
    reading serves all of them.
    """
    after = ("", "")
    unmeasured = "FROM docs INDEXED BY unmeasured JOIN payloads USING(pid) WHERE logical IS NULL"
    with store.transaction() as db:
        if db.execute(f"SELECT 1 {unmeasured} LIMIT 1").fetchone() is None:
            return True

    def step(db, until, first):
        nonlocal after
        openers = {}
        while True:
            sizes, last = _measured(store, db, unmeasured, after, openers)
            if last is None:
                return True
            db.executemany("UPDATE docs SET logical=? WHERE pid=? AND logical IS NULL", sizes)
            after = last
            if time.monotonic() >= until:
                return None

    return _run_steps(store, stop, step)


def _measured(store, db, unmeasured, after, openers):
    """([(logical size, pid)], position of the last document) of the next group, or a position of None.

    A namespace without its key is passed over at once. `openers` keeps what _opener returned.
    """
    from .writes import logical_size

    sizes, last, read = [], None, 0
    sql = f"SELECT name,key,pid,body {unmeasured} AND (name,key)>(?,?) ORDER BY name,key LIMIT ?"
    with closing(db.execute(sql, (*after, GROUP_ROWS))) as stored:
        for name, key, pid, body in stored:
            if name not in openers:
                openers[name] = _opener(store, db, name)
            opened, schema, unread = openers[name]
            if opened is None:
                return sizes, (name, AFTER_KEYS)
            last = name, key
            with suppress(KeyUnavailable):
                sizes.append((logical_size(bodies.lean(opened(key, body), unread), schema), pid))
            read += len(body)
            if read >= GROUP_BYTES:
                break
    return sizes, last


def _opener(store, db, name):
    """(function that opens the documents of a namespace or None without its key, schema, vectors).

    A deleted namespace of which documents are left has no key.
    """
    from .source import unread_vectors

    if (info := store.info(db, name, optional=True)) is None:
        return None, {}, {}
    schema = info["wanted_schema"]
    try:
        opened = Codec(read_layout(db, name), store.keys).open
    except KeyUnavailable:
        opened = None
    return opened, schema, unread_vectors({}, schema)


def forget_sets(db, name):
    """Delete the records of the FieldSets, whose rows the caller deletes."""
    db.execute("DELETE FROM field_sets WHERE name=?", (name,))


def request_grams(db):
    """Record the trigrams that indexes of older formats lack as sets to build after their upgrade."""
    marks = ",".join("?" for _ in UPGRADABLE)
    older = (
        f"SELECT name,schema_json FROM index_meta JOIN namespaces USING(name) WHERE version IN ({marks})"
    )
    for name, schema in db.execute(older, UPGRADABLE).fetchall():
        recorded = {one.field for one in field_sets(db, name) if one.kind == GRAMS}
        for field in grams.fields(json.loads(schema)).keys() - recorded:
            _record(db, name, GRAMS, field, field, BUILDING_SET)


def revise_texts(db):
    """Let the full-text entries that a release with other rules made be built again.

    Until then their attributes have no entries, so queries read the documents. The rest of the index
    stays in use.
    """
    versions = (FORMAT, *UPGRADABLE)
    marks = ",".join("?" for _ in versions)
    rows = db.execute(
        f"""SELECT name,schema_json,metric,signature FROM index_meta JOIN namespaces USING(name)
        WHERE version IN ({marks}) AND instr(schema_json,'"full_text_search"')
        AND NOT instr(signature,'"{TEXT_RULES}"')""",
        versions,
    ).fetchall()
    for name, schema_json, metric, stored in rows:
        schema = json.loads(schema_json)
        sets = field_sets(db, name)
        described = json.loads(signature(effective(schema, sets), metric))
        if described.pop(TEXT_RULES, None) is None or described != json.loads(stored):
            continue
        texts = [one for one in sets if one.kind == TEXT and one.state != LEAVING]
        for one in texts:
            if revised(one.config):
                state = LEAVING if one.state == SERVING else BUILDING_SET
                _record(db, name, TEXT, one.stored, one.field, state, one.config)
        waiting = {one.field for one in texts if one.state == BUILDING_SET}
        for field, config in text_index.fields(schema).items():
            if revised(config) and field not in waiting:
                _record(db, name, TEXT, field, field, BUILDING_SET, config)
        described = signature(effective(schema, field_sets(db, name)), metric)
        db.execute("UPDATE index_meta SET signature=? WHERE name=?", (described, name))


def restart_filter_sets(db, name):
    """Let unfinished FieldSets of filters begin again, as an older release did not add all entries."""
    forget_void_sets(db, name)
    db.execute(
        "UPDATE field_sets SET cursor=NULL WHERE name=? AND kind=? AND state=?",
        (name, FILTERS, BUILDING_SET),
    )


def void_sets(db):
    """The names of the namespaces for which forget_void_sets has something to delete."""
    void = """SELECT DISTINCT field_sets.name FROM field_sets LEFT JOIN index_meta USING(name)
        WHERE target IS NOT identity"""
    return [name for (name,) in db.execute(void)]


def forget_void_sets(db, name):
    """Delete the records left behind by an older release that replaced the index."""
    db.execute(
        """DELETE FROM field_sets WHERE name=?
        AND target IS NOT (SELECT identity FROM index_meta WHERE name=field_sets.name)""",
        (name,),
    )


def _record(db, name, kind, stored, field, state, config=None):
    db.execute(
        """INSERT OR REPLACE INTO field_sets(name,kind,stored,field,config,state,target)
        SELECT name,?,?,?,?,?,identity FROM index_meta WHERE name=?""",
        (kind, stored, field, None if config is None else json.dumps(config), state, name),
    )


def _delete_record(db, name, kind, stored):
    db.execute("DELETE FROM field_sets WHERE name=? AND kind=? AND stored=?", (name, kind, stored))


def _indexing(schema):
    """{kind of FieldSet: {field: what decides its entries}} of a schema that clients asked for."""
    posted, sorted_kinds = attributes.fields(schema), ordered.fields(schema)
    return {
        TEXT: text_index.fields(schema),
        FILTERS: {
            field: (posted.get(field), sorted_kinds.get(field)) for field in posted | sorted_kinds
        },
        GRAMS: grams.fields(schema),
    }


def forget_fields(db, name, fields):
    """Delete all entries of some attributes with their FieldSets, whatever name they are stored under."""
    stored = {(kind, field) for kind in SET_TABLES for field in fields}
    stored |= {(one.kind, one.stored) for one in field_sets(db, name) if one.field in fields}
    for kind, own in stored:
        _clear(db, name, SET_TABLES[kind], math.inf, own)
        _delete_record(db, name, kind, own)


def change_sets(store, db, name, before, after, later):
    """Start the sets that a change of the schema clients asked for needs.

    The documents and entries are those after the write that makes the change. With `later`, the
    work is left to run_sets, else it is done here. The entries of an attribute that left the schema
    go at once, as no stored document has it any more.
    """
    sets = field_sets(db, name)
    for one in sets:
        if one.field not in after:
            _clear(db, name, SET_TABLES[one.kind], math.inf, one.stored)
            _delete_record(db, name, one.kind, one.stored)
    old, new = _indexing(before), _indexing(after)
    for kind in SET_TABLES:
        for field in sorted(before.keys() & after.keys()):
            config = new[kind].get(field)
            if old[kind].get(field) == config:
                continue
            own = [one for one in sets if one.kind == kind and one.field == field]
            if not later:
                for stored in {field, *(one.stored for one in own)}:
                    _clear(db, name, SET_TABLES[kind], math.inf, stored)
                    _delete_record(db, name, kind, stored)
            if later and kind == TEXT:
                _change_text(db, name, field, own, old[kind].get(field), config)
            elif config is not None:
                _record(db, name, kind, field, field, BUILDING_SET, config if kind == TEXT else None)
            elif later:
                _record(db, name, kind, field, field, LEAVING)
    if not later:
        while not _step_sets(store, db, name, math.inf):
            pass


def _change_text(db, name, field, sets, before, config):
    """Start the set for new full-text options, or None for no search; one that serves stays until then.

    `before` are the options asked for until now, `sets` the FieldSets of the field.
    """
    serving = next((one for one in sets if one.state == SERVING), None)
    building = next((one for one in sets if one.state == BUILDING_SET), None)
    if serving is None and building is None and before is not None:
        serving = FieldSet(TEXT, field, field, before, SERVING, None)
    if building is not None:
        _record(db, name, TEXT, building.stored, field, LEAVING)
    if config is None:
        if serving is not None:
            _record(db, name, TEXT, serving.stored, field, LEAVING)
        return
    if serving is not None and serving.config == config:
        if serving.stored == field:
            _delete_record(db, name, TEXT, field)
        return
    if serving is not None:
        _record(db, name, TEXT, serving.stored, field, SERVING, serving.config)
    used = {one.stored for one in sets} | ({serving.stored} if serving else set())
    names = chain([field], (f"${number}:{field}" for number in count(1)))
    _record(db, name, TEXT, next(one for one in names if one not in used), field, BUILDING_SET, config)


def unfinished_sets(db, name):
    """Whether run_sets has work to do."""
    if sparse_index.unfinished(db, name):
        return True
    return any(one.state != SERVING for one in field_sets(db, name))


def follow_sets(db, name, sets, write):
    """Bring those of the `sets` that are being built up to date with a write.

    They have the documents up to their cursor; the others are left to the build.
    """
    for one in sets:
        if one.state != BUILDING_SET or one.cursor is None:
            continue
        if write.patched is not None and one.field not in write.patched:
            changed = {}
        else:
            changed = {key: row for key, row in write.changed.items() if str(key) <= one.cursor}
        keys = [str(key) for key in (*write.deleted, *changed)]
        if one.kind == TEXT:
            text_index.remove(db, name, one.stored, keys)
        elif one.kind == GRAMS:
            grams.remove(db, name, one.stored, keys)
        else:
            for table in SET_TABLES[FILTERS]:
                source = f"{table} INDEXED BY {table}_keys WHERE name=? AND field=?"
                attributes.delete_keys(db, source, (name, one.stored), keys)
        _insert_sets(db, name, write.schema, [one], changed.values())


def _insert_sets(db, name, schema, sets, rows):
    """Add the entries of documents to FieldSets that lack them; `schema` is the one clients asked for."""
    texts = [one for one in sets if one.kind == TEXT]
    stored = {one.field: one.stored for one in texts}
    text_index.insert(db, name, {one.field: one.config for one in texts}, rows, stored)
    filtered = {one.field for one in sets if one.kind == FILTERS}
    posted = posted_in(read_meta(db, name).version)
    for structure, own in ((attributes, posted), (ordered, ordered.fields)):
        found = {field: kind for field, kind in own(schema).items() if field in filtered}
        structure.insert(db, name, found, rows)
    trigrams = {one.field for one in sets if one.kind == GRAMS}
    found = {field: kind for field, kind in grams.fields(schema).items() if field in trigrams}
    grams.insert(db, name, found, rows)


def _clear_leaving(db, name, sets, until):
    """Delete entries of the first LEAVING set, if there is one, and its record after the last one."""
    leaving = next((one for one in sets if one.state == LEAVING), None)
    if leaving and not _clear(db, name, SET_TABLES[leaving.kind], until, leaving.stored):
        _delete_record(db, name, leaving.kind, leaving.stored)
    return leaving is not None


def _step_sets(store, db, name, until):
    """One step of run_sets() in the transaction of `db`; return whether nothing is left to do.

    Half of the step goes to sets that no query uses any more while another set is being built.
    Otherwise unused sets would pile up while the options change faster than a build ends.
    """
    sets = field_sets(db, name)
    building = [one for one in sets if one.state == BUILDING_SET]
    if building:
        now = time.monotonic()
        _clear_leaving(db, name, sets, until if until == math.inf else now + (until - now) / 2)
        cursor = min((one.cursor for one in building), key=lambda key: (key is not None, key))
        group = [one for one in building if one.cursor == cursor]
        if cursor is None:
            for one in group:
                if _clear(db, name, SET_TABLES[one.kind], until, one.stored):
                    return False
        _advance_sets(store, db, name, group, until)
        return False
    return not _clear_leaving(db, name, sets, until)


def _advance_sets(store, db, name, sets, until):
    """Add further documents to sets with the same cursor; let queries use them if none is left."""
    from .source import unread_vectors

    schema = store.info(db, name)["wanted_schema"]
    vectors = tuple(unread_vectors({}, schema).values())

    def insert(rows):
        _insert_sets(db, name, schema, sets, rows)

    cursor = sets[0].cursor
    walked = _walk(db, name, cursor, until, insert, vectors)
    if walked.finished:
        for one in sets:
            _serve(db, name, one)
        return
    db.executemany(
        "UPDATE field_sets SET cursor=? WHERE name=? AND kind=? AND stored=?",
        [(walked.cursor, name, one.kind, one.stored) for one in sets],
    )


def _serve(db, name, built):
    """Make a complete set the one that queries use.

    Pins get a new generation, because their readers keep the schema with their documents.
    """
    db.execute(
        "UPDATE field_sets SET state=? WHERE name=? AND kind=? AND field=? AND state=?",
        (LEAVING, name, built.kind, built.field, SERVING),
    )
    if built.stored == built.field:
        _delete_record(db, name, built.kind, built.stored)
    else:
        _record(db, name, built.kind, built.stored, built.field, SERVING, built.config)
    schema_json, metric = db.execute(
        "SELECT schema_json,metric FROM namespaces WHERE name=?", (name,)
    ).fetchone()
    described = signature(effective(json.loads(schema_json), field_sets(db, name)), metric)
    db.execute("UPDATE index_meta SET signature=? WHERE name=?", (described, name))
    db.execute("UPDATE pins SET generation=randomblob(16) WHERE name=?", (name,))


def finish_sets(store, name):
    """Run run_sets once after a write, for a store without a worker."""
    try:
        run_sets(store, name)
    except Exception:
        logger.exception("building the attribute index of namespace %s failed", name)


def run_sets(store, name, stop=None, make_way=None):
    """Build and delete the FieldSets that schema changes left; return whether none is left.

    AGAIN means that some are left because `make_way` returned true; see _run_steps.
    """

    def step(db, until, first):
        info = store.info(db, name, optional=True)
        if not info or not enabled() or not valid(db, info):
            return False
        if step_sparse(store, db, name, until):
            return None
        return _step_sets(store, db, name, until) or None

    return _run_steps(store, stop, step, make_way, name)


def step_sparse(store, db, name, until):
    """One step of the build of the sparse vector index; return whether there was work to do.

    The entries of all its documents are added at once, as they are spread over the same pages.
    """
    from .source import unread_vectors

    if not sparse_index.unfinished(db, name):
        return False
    building = sparse_index.begin(db, name)
    cursor = min((one.cursor for one in building), key=lambda key: (key is not None, key or ""))
    group = [one for one in building if one.cursor == cursor]
    if cursor is None:
        for one in group:
            while sparse_index.clear(db, one.id):
                if time.monotonic() >= until:
                    return True

    rows, now = [], time.monotonic()
    vectors = tuple(unread_vectors({}, store.info(db, name)["schema"]).values())
    reading = until if until == math.inf else now + (until - now) / SPARSE_READING
    walked = _walk(db, name, cursor, reading, rows.extend, vectors)
    for one in group:
        sparse_index.replace(db, one.id, one.field, [str(row["id"]) for row in rows], rows)
    sparse_index.advance(db, group, walked.cursor, walked.finished)
    return True


def follow_sparse(store, db, name, write=None, source=None):
    """Bring the sparse vector index up to date after a write, or after a copy of `source`."""
    if write is None:
        sparse_index.clone(db, source, name)
    else:
        sparse_index.update(db, name, write)
    finish_sparse(store, db, name)


def finish_sparse(store, db, name):
    """Build what the sparse vector index lacks here if the namespace is small, else after the commit."""
    if not enabled() or not sparse_index.unfinished(db, name):
        return
    if not valid(db, store.info(db, name)):
        return
    if small(db, name):
        while step_sparse(store, db, name, math.inf):
            pass
    else:
        db.build_work.add(name)
