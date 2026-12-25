"""Store the documents of a database in another format: python -m reef.rewrite --body-format 1|2.

Format 2 is smaller (see bodies.py), and format 1 is the only one that releases before it read. New
documents get the format that REEF_BODY_FORMAT names; this command converts those that are there. It
works in short steps and may run beside the server. A document that is not converted yet stays
readable, so it can be stopped at any time and started again: what is done is told by the documents.
"""

import argparse
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from typing import NamedTuple

from . import bodies
from .backup import exit_on_sigterm
from .config import db_path
from .layout import Codec, KeyUnavailable, read_layout
from .maintenance import reclaim
from .store import BUSY_TIMEOUT_SECONDS, Store, stored_form
from .worker import next_size

REWRITE = "rewrite"
# Documents converted by the first step; later steps are sized by the time it took.
FIRST_ROWS = 100
MIN_ROWS = 20
MAX_ROWS = 5000
# A step also ends at so many bytes of stored documents.
STEP_BYTES = 16 * 1024 * 1024
REPORT_SECONDS = 10
# Attempts to find a moment without other writers, to note that no document has format 2 any more.
CLEAN_ATTEMPTS = 5


class Outcome(NamedTuple):
    """What a run did."""

    converted: int
    # Documents looked at that stay as they are: in format 1 without a vector to pack, or unreadable.
    kept: int
    # Names of namespaces with documents that could not be read, for lack of their key.
    unreadable: frozenset
    # Whether every document was looked at.
    finished: bool


class _Change(NamedTuple):
    """A document to be stored in its other form."""

    pid: int
    old: bytes
    size: int | None
    body: bytes
    # The encoded document in format 2, and what it decodes to if that is the form to be replaced.
    binary: bytes
    row: dict | None


def _batch(db, wanted, cursor, rows):
    """[(pid, body)] of the next documents that do not have the `wanted` format."""
    other = "size IS NULL" if wanted == bodies.BINARY_FORMAT else "size IS NOT NULL"
    sql = f"SELECT pid,body FROM payloads WHERE pid>? AND {other} ORDER BY pid LIMIT ?"
    found, size = [], 0
    with closing(db.execute(sql, (cursor, rows))) as stored:
        for pid, body in stored:
            found.append((pid, body))
            size += len(body)
            if size >= STEP_BYTES:
                break
    return found


def _changes(store, db, wanted, batch, unreadable):
    """The _Changes of a batch, read in the same transaction; adds names to `unreadable`."""
    namespaces, changes = {}, []

    def namespace(name):
        if name not in namespaces:
            try:
                codec = Codec(read_layout(db, name), store.keys)
            except KeyUnavailable:
                codec = None
            namespaces[name] = codec, bodies.dense(store.info(db, name)["wanted_schema"])
        return namespaces[name]

    for pid, body in batch:
        # A branch has the documents of its parent under the same keys, key name and salt.
        owner = db.execute("SELECT name,key FROM docs WHERE pid=? ORDER BY name LIMIT 1", (pid,))
        name, key = owner.fetchone()
        codec, vectors = namespace(name)
        if codec is None:
            unreadable.add(name)
            continue
        try:
            data = codec.open(key, body)
        except KeyUnavailable:
            unreadable.add(name)
            continue
        new = bodies.converted(data, vectors, wanted)
        if new == data:
            continue
        back = wanted == bodies.JSON_FORMAT
        changes.append(
            _Change(
                pid,
                body,
                *stored_form(codec, key, new),
                data if back else new,
                bodies.decode(data) if back else None,
            )
        )
    return changes


def _store(db, changes):
    """Store the _Changes of documents that are still as they were read; return how many."""
    done = 0
    for one in changes:
        updated = db.execute(
            "UPDATE payloads SET size=?,body=? WHERE pid=? AND body=?",
            (one.size, one.body, one.pid, one.old),
        )
        if not updated.rowcount:
            continue  # Deleted or replaced meanwhile. A document stored since has a later turn.
        done += 1
        for name, key in db.execute("SELECT name,key FROM docs WHERE pid=?", (one.pid,)).fetchall():
            if one.row is not None:
                bodies.hold(db, name, key, one.row, one.binary)
            else:
                bodies.refer(db, name, {key: bodies.references(one.binary)})
    return done


def rewrite(store, wanted, stop=None, report=None):
    """Convert every document to the `wanted` format as far as possible; return the Outcome.

    `stop` is an optional threading.Event checked between two steps. `report` is called with the
    number of documents converted so far.
    """
    converted = kept = cursor = 0
    unreadable, rows = set(), FIRST_ROWS
    while stop is None or not stop.is_set():
        with store.transaction() as db:
            batch = _batch(db, wanted, cursor, rows)
            changes = _changes(store, db, wanted, batch, unreadable)
        if not batch:
            if wanted == bodies.JSON_FORMAT:
                _unmark(store)
            return Outcome(converted, kept, frozenset(unreadable), True)
        kept += len(batch) - len(changes)
        cursor = batch[-1][0]
        if changes:
            with store.transaction(write=True) as db:
                if wanted == bodies.BINARY_FORMAT:
                    bodies.mark(db)
                converted += _store(db, changes)
            rows = next_size(REWRITE, rows, db.lock_held, least=MIN_ROWS, most=MAX_ROWS)
        if report is not None:
            report(converted)
    return Outcome(converted, kept, frozenset(unreadable), False)


def _unmark(store):
    """Note that no document has format 2, unless one has or other writers leave no moment to look."""
    for _ in range(CLEAN_ATTEMPTS):
        with closing(sqlite3.connect(store.path, timeout=BUSY_TIMEOUT_SECONDS)) as db:
            if not bodies.marked(db):
                return
            before = db.execute("PRAGMA data_version").fetchone()
            # Reads the record of every document, so not while others wait for the write lock.
            if db.execute("SELECT 1 FROM payloads WHERE size IS NOT NULL LIMIT 1").fetchone():
                return
            with store.write_queue.turn(), db:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("PRAGMA data_version").fetchone() == before:
                    bodies.unmark(db)
                    return


def main(argv=None):
    """Convert a database file; return the process exit code."""
    parser = argparse.ArgumentParser(
        prog="python -m reef.rewrite", description=__doc__.partition(": ")[0] + "."
    )
    parser.add_argument(
        "--body-format", type=int, choices=bodies.FORMATS, required=True, help="2 is smaller, 1 is JSON"
    )
    parser.add_argument("--db", type=Path, default=None, help="database path (default: REEF_DB)")
    args = parser.parse_args(argv)
    path = args.db or Path(db_path())
    if not path.is_file():
        parser.error(f"database file does not exist: {path}")
    exit_on_sigterm()
    due = time.monotonic() + REPORT_SECONDS

    def report(converted):
        nonlocal due
        if time.monotonic() >= due:
            due = time.monotonic() + REPORT_SECONDS
            print(f"{converted} documents converted", file=sys.stderr, flush=True)

    try:
        found = rewrite(Store(path), args.body_format, report=report)
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"rewrite failed: {error}; what is converted stays so, run it again", file=sys.stderr)
        return 1
    # Shorter documents leave pages unused.
    reclaim(path)
    print(f"converted: {found.converted}")
    print(f"unchanged: {found.kept}")
    for name in sorted(found.unreadable):
        print(f"not converted, its key is missing or wrong: {name}", file=sys.stderr)
    return 1 if found.unreadable else 0


if __name__ == "__main__":
    sys.exit(main())
