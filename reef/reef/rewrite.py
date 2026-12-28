"""Store the documents of a database in another format: python -m reef.rewrite --body-format 1|2.

Format 2 is smaller (see bodies.py), and format 1 is the only one that releases before it can read.
New documents get the format that REEF_BODY_FORMAT names; this command converts the stored ones. It
works in short steps and may run beside the server. It can be stopped at any time and started again,
as documents of both formats stay readable.
"""

import argparse
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from typing import NamedTuple

from . import bodies, builder
from .backup import exit_on_sigterm
from .config import db_path
from .layout import Codec, KeyUnavailable, read_layout
from .maintenance import reclaim
from .store import BUSY_TIMEOUT_SECONDS, Store, stored_form
from .worker import next_size

REWRITE = "rewrite"
FIRST_ROWS = 100
MIN_ROWS = 20
MAX_ROWS = 5000
STEP_BYTES = 16 * 1024 * 1024
REPORT_SECONDS = 10
CLEAN_ATTEMPTS = 5


class Outcome(NamedTuple):
    """What a run did."""

    converted: int
    kept: int
    unreadable: frozenset
    finished: bool


class _Change(NamedTuple):
    """A document to be stored in its other form."""

    pid: int
    old: bytes
    size: int | None
    body: bytes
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
    """The _Changes of a batch, read in the same transaction; adds names to `unreadable`.

    A branch has the documents of its parent under the same keys, key name and salt. Documents that
    only a deleted namespace has are left as they are, because they are being removed.
    """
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
        owner = db.execute(
            """SELECT docs.name,key FROM docs JOIN namespaces USING(name)
            WHERE pid=? ORDER BY docs.name LIMIT 1""",
            (pid,),
        ).fetchone()
        if owner is None:
            continue
        name, key = owner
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
            continue
        done += 1
        for name, key in db.execute("SELECT name,key FROM docs WHERE pid=?", (one.pid,)).fetchall():
            if one.row is not None:
                bodies.hold(db, name, key, one.row, one.binary)
            else:
                bodies.refer(db, name, {key: bodies.references(one.binary)})
    return done


def rewrite(store, wanted, stop=None, report=None):
    """Convert every document to the `wanted` format as far as possible; return the Outcome.

    A finished run notes the format in the file, also if there was nothing to convert. Format 1 is
    noted for earlier releases once no document has another, so deleted namespaces are removed first.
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
                for name in builder.dropped(store):
                    builder.finish_drop(store, name, stop)
                _unmark(store)
            else:
                with store.transaction(write=True) as db:
                    bodies.mark(db)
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
    """Note that no document has format 2, unless one has or other writers leave no moment to look.

    The records are read before the write lock is taken, so that no writer waits for that.
    """
    for _ in range(CLEAN_ATTEMPTS):
        with closing(sqlite3.connect(store.path, timeout=BUSY_TIMEOUT_SECONDS)) as db:
            if not bodies.marked(db):
                return
            before = db.execute("PRAGMA data_version").fetchone()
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
    reclaim(path)
    print(f"converted: {found.converted}")
    print(f"unchanged: {found.kept}")
    for name in sorted(found.unreadable):
        print(f"not converted, its key is missing or wrong: {name}", file=sys.stderr)
    return 1 if found.unreadable else 0


if __name__ == "__main__":
    sys.exit(main())
