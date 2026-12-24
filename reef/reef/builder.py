"""Index builds in short write transactions: startup backfill, format upgrade, command-line rebuild.

A build deletes what an earlier index left and then walks the documents in key order. Every step is
one write transaction that indexes the next documents and moves the stored cursor, so another writer
waits for one step at most and a stopped or killed build goes on where its last commit left it.

A build from nothing marks the index with BUILDING, which no query trusts, until its last step. An
upgrade only adds what UPGRADABLE_FORMAT lacks, and the old index keeps answering meanwhile. Writes
keep the entries of the documents up to the cursor exact and leave the others to the build.
"""

import json
import logging
import time
from contextlib import closing
from typing import NamedTuple

from . import attributes, ivf, metrics, ordered, text_index
from .config import index_settings
from .index_meta import (
    BUILDING,
    FORMAT,
    UPGRADABLE_FORMAT,
    columns,
    enabled,
    signature,
    track_size,
    valid,
)
from .layout import read_layout

logger = logging.getLogger(__name__)

# Kinds of builds: everything from nothing, or only what UPGRADABLE_FORMAT lacks.
REBUILD, UPGRADE = "rebuild", "upgrade"
# A step begins another group of documents, or of rows to delete, until it has worked this long.
STEP_SECONDS = 0.025
# Most documents of a group, and the stored bytes after which a group is complete.
GROUP_ROWS = 20
GROUP_BYTES = 256 * 1024
# Rows of the old index deleted by one statement.
CLEAR_ROWS = 500
# `cursor` is the key of the last indexed document, null while rows of an earlier index are deleted.
# `target` is the identity of the index being built. `docs` and `bytes` measure the documents up to
# the cursor. `changes` counts, like index_meta.changes, the changes that no update accounted for.
DDL = """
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
            coalesce((SELECT length(body) FROM payloads WHERE pid=new.pid),0) ELSE 0 END
    WHERE name=new.name;
END;
CREATE TRIGGER IF NOT EXISTS build_delete BEFORE DELETE ON docs BEGIN
    UPDATE index_builds SET changes=changes+1,
        docs=docs-coalesce(old.key<=cursor,0),
        bytes=bytes-CASE WHEN old.key<=cursor THEN
            coalesce((SELECT length(body) FROM payloads WHERE pid=old.pid),0) ELSE 0 END
    WHERE name=old.name;
END;
"""
# The rest of the primary key, after the namespace, of every table that a build from nothing empties.
PRIMARY_KEYS = {
    "attrs": "field,value,key",
    "ordered": "field,value,key",
    "postings": "field,term,key",
    "text_lengths": "field,key",
    "text_totals": "field",
    "vectors": "col,key",
    "ivf": "col,gen,cluster,key",
    "centroids": "col,gen",
    "ivf_state": "col",
    "vector_changes": "col,rev,key",
    "vector_change_floor": "col",
}


class Build(NamedTuple):
    """The progress of an unfinished build; see DDL."""

    kind: str
    cursor: str | None
    docs: int
    bytes: int
    changes: int


def read(db, name):
    """The unfinished Build of the namespace's present index, or None."""
    # An older release that replaced the index left the row of the build behind.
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
            (text_index.fields(schema), text_index.fields(write.schema)),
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
    if (
        build.changes != accounted
        or meta.signature != signature(*write.before)
        or meta.signature != described
        and _indexes_anew(write)
    ):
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


def _clear(db, name, kind, until):
    """Delete rows of an earlier index until the time `until`; return whether there were any."""
    found = False
    for table in PRIMARY_KEYS if kind == REBUILD else ("ordered",):
        key = PRIMARY_KEYS[table]
        beyond = f"SELECT {key} FROM {table} WHERE name=? ORDER BY {key} LIMIT 1 OFFSET ?"
        last = ()
        while last is not None:
            last = db.execute(beyond, (name, CLEAR_ROWS)).fetchone()
            rest = "" if last is None else f" AND ({key})<({','.join('?' for _ in last)})"
            deleted = db.execute(f"DELETE FROM {table} WHERE name=?{rest}", (name, *(last or ())))
            found |= deleted.rowcount > 0
            if found and time.monotonic() >= until:
                return True
    return found


def _groups(stored):
    """(documents, key of the last one, stored bytes) for groups of (key, stored body) rows."""
    group, size = [], 0
    for key, body in stored:
        group.append(json.loads(body))
        size += len(body)
        if len(group) >= GROUP_ROWS or size >= GROUP_BYTES:
            yield group, key, size
            group, size = [], 0
    if group:
        yield group, key, size


def _insert(db, info, kind, rows):
    """Add the index entries of documents that the build has not indexed yet."""
    name, schema = info["name"], info["schema"]
    if kind == UPGRADE:
        # Writes since the old release's last one maintain the entries of every document.
        source = "ordered INDEXED BY ordered_keys WHERE name=?"
        attributes.delete_keys(db, source, (name,), [str(row["id"]) for row in rows])
        ordered.insert(db, name, ordered.fields(schema), rows)
        return
    attributes.insert(db, name, attributes.fields(schema), rows)
    ordered.insert(db, name, ordered.fields(schema), rows)
    text_index.insert(db, name, text_index.fields(schema), rows)
    ivf.insert(db, name, columns(schema, info["metric"]), rows)


def _advance(db, info, build, until):
    """Index further documents until the time `until`; return whether none is left."""
    name = info["name"]
    after, args = ("", ()) if build.cursor is None else (" AND key>?", (build.cursor,))
    sql = f"SELECT key,body FROM docs JOIN payloads USING(pid) WHERE name=?{after} ORDER BY key"
    cursor, docs, size, finished = build.cursor, 0, 0, True
    with closing(db.execute(sql, (name, *args))) as stored:
        for rows, cursor, stored_bytes in _groups(stored):
            _insert(db, info, build.kind, rows)
            docs, size = docs + len(rows), size + stored_bytes
            if time.monotonic() >= until:
                finished = False
                break
    db.execute(
        "UPDATE index_builds SET cursor=?,docs=docs+?,bytes=bytes+? WHERE name=?",
        (cursor, docs, size, name),
    )
    return finished


def _finish(db, info, kind):
    """Make a complete index the one that queries use; return whether it has every document."""
    name = info["name"]
    build = read(db, name)
    stored = db.execute("SELECT count(*) FROM docs WHERE name=?", (name,)).fetchone()[0]
    if build.docs != stored:
        logger.error("index build of %s has %d of %d documents", name, build.docs, stored)
        _start(db, name, kind, signature(info["schema"], info["metric"]))
        return False
    db.execute("UPDATE index_meta SET version=?,docs=?,changes=0 WHERE name=?", (FORMAT, stored, name))
    track_size(db, name, (build.docs, build.bytes))
    forget(db, name)
    db.index_work.add(name)
    return True


def _step(store, db, name, first, anew):
    """One step of run() in the transaction of `db`; return None while the build has to go on."""
    info = store.info(db, name, optional=True)
    if not info or not enabled() or read_layout(db, name).encrypted:
        return False
    until = time.monotonic() + STEP_SECONDS
    if valid(db, info) and not anew:
        return True
    upgradable = valid(db, info, UPGRADABLE_FORMAT) and not anew
    kind = UPGRADE if upgradable else REBUILD
    build = read(db, name)
    if build is None and not first:
        return False  # The index was dropped on purpose.
    usable = build and build.kind == kind and not build.changes
    if anew or not usable or not (upgradable or valid(db, info, BUILDING)):
        _start(db, name, kind, signature(info["schema"], info["metric"]))
        build = read(db, name)
    if build.cursor is None and _clear(db, name, kind, until):
        return None
    if not _advance(db, info, build, until):
        return None
    return _finish(db, info, kind)


def run(store, name, stop=None, anew=False):
    """Build the index of a namespace unless it is valid; return whether it is complete.

    An unfinished build is resumed; with `anew`, everything is built from nothing. It ends early
    when `stop`, an optional threading.Event, is set, or when the namespace or its index is dropped.
    """
    first = True
    while stop is None or not stop.is_set():
        with store.transaction(write=True) as db:
            complete = _step(store, db, name, first, anew and first)
        metrics.REGISTRY.observe("reef_worker_step_seconds", db.lock_held, kind="build")
        if complete is not None:
            return complete
        first = False
        # Writers of other processes get the lock, and queries the interpreter.
        time.sleep(min(index_settings.drain_pause, db.lock_held))
    return False
