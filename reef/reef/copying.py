"""Copies and branches of large namespaces in short write transactions.

One read snapshot of the source gives everything. Until the last transaction, the destination is what
a deleted namespace is whose rows are not all removed: rows without a namespace, and its name in
`dropped`. So nobody reads it, and a start after a crash removes it. The last transaction takes the
name out of `dropped`, creates the namespace and commits with synchronous=FULL, which makes the steps
before it durable too.

Every step looks for the row in `layouts` that the first one stored. A removal by another process,
as reef.rewrite does, deletes that row first. The index comes before the documents: reef.rewrite may
convert stored documents meanwhile and changes the references to their vectors in the same
transaction, for every namespace that has the document by then.
"""

import logging
import os
import sqlite3
import time
from collections import deque
from contextlib import closing, suppress
from itertools import batched

from . import bodies, builder, index, index_meta, sparse_index
from .config import index_settings
from .layout import Codec, KeyUnavailable, create_layout, shard
from .worker import next_size

logger = logging.getLogger(__name__)

COPIED_AT_ONCE = 200
INDEX_ROWS, DOCUMENTS = 200, 25
WINDOW_ROWS = 100_000
STEP_SECONDS = 0.08
FIRST_WORK_MS, MIN_WORK_MS, MAX_WORK_MS = 20, 5, 100
CACHE_KILOBYTES = 16 * 1024
DECODING_SECONDS, REST_SECONDS = 0.005, 0.001
BUILD_ATTEMPTS = 3


class Interrupted(sqlite3.OperationalError):
    """Another process removed the rows of an unfinished copy; the request may be sent again."""


def run(store, name, body, begin=None, finish=None, report=None):
    """Copy or branch a namespace; return the write response, or None if store.copy() has to do it.

    That is so for a small source, a destination that exists, and a request that is not valid.
    `begin` is called with the snapshot and may raise ValueError, `finish` with the last transaction
    and the response, and `report` with the numbers of documents and index rows stored so far.
    """
    from .store import normalize_copy

    with store.transaction() as db:
        if _planned(store, db, name, body, begin) is None:
            return None
    with store.keep_log(), closing(sqlite3.connect(store.path)) as log:
        log.execute("SELECT 1 FROM namespaces LIMIT 1").fetchone()
        try:
            with store.claimed(name), store.transaction() as db:
                if (plan := _planned(store, db, name, body, begin)) is None:
                    return None
                options = normalize_copy(body)
                response = _Copy(store, db, name, plan, report).run(options, finish)
        except BaseException:
            try:
                store.remove_rest(name)
            except sqlite3.Error:
                logger.warning("rows of an unfinished copy are left to the next start", exc_info=True)
            raise
        with suppress(sqlite3.Error):
            _remove_deleted(store, name)
        with suppress(sqlite3.Error):
            builder._copy_log(store, log)
    if response is None:
        return None
    if not response[1]:
        _build(store, name)
    return response[0]


def _remove_deleted(store, name):
    """Remove the rows of a copy that was deleted before run() gave its name free.

    The worker leaves the rows of a name that is in use by a copy.
    """
    with store.transaction() as db:
        dropped = builder.is_dropped(db, name)
    if dropped:
        store.remove_rest(name)


def _build(store, name):
    """Build the index of a copy whose source had none; queries scan until it is complete."""
    for attempt in range(1, BUILD_ATTEMPTS + 1):
        try:
            builder.run(store, name)
            return
        except sqlite3.Error:
            logger.warning(
                "building the index of copy %s failed, attempt %d", name, attempt, exc_info=True
            )


def _planned(store, db, name, body, begin):
    """The CopyPlan of a copy that takes steps, or None."""
    try:
        store._check_request(db, name, body)
        plan = store.plan_copy(db, name, body)
        if begin is not None:
            begin(db)
    except (ValueError, KeyUnavailable):
        return None
    beyond = "SELECT 1 FROM docs WHERE name=? LIMIT 1 OFFSET ?"
    large = db.execute(beyond, (plan.source, COPIED_AT_ONCE)).fetchone()
    return plan if large and store.info(db, name, optional=True) is None else None


class _Copy:
    """One copy of the namespace that `plan` describes, read from the transaction `source`."""

    def __init__(self, store, source, name, plan, report):
        self.store, self.source, self.name, self.plan = store, source, name, plan
        self.report = report
        self.layout = None
        self.sets = {}
        self.documents = self.index_rows = self.bytes = self.written = 0

    def run(self, body, finish):
        """Return (response, whether the index is complete), or None if the name is taken by now."""
        with self._transaction() as db:
            if _taken(db, self.name):
                return None
            self.layout = create_layout(db, self.name, body, self.store.keys, self.plan.defaults)
            db.execute("INSERT OR IGNORE INTO layouts VALUES(?,?,?,?)", (self.name, *self.layout))
            db.execute("INSERT INTO dropped VALUES(?)", (self.name,))
            indexed = self._indexed()
            if indexed:
                self.sets = sparse_index.stage(db, self.source, self.plan.source, self.name)
        with closing(self._groups(indexed)) as groups:
            self._store_all(groups)
        response = self.store.copy_response(self.plan, self.documents, self.written)
        with self._transaction(durable=True) as db:
            self._check(db)
            self._publish(db, indexed)
            if finish is not None:
                finish(db, response)
        return response, indexed or self.layout.encrypted or not index.enabled()

    def _transaction(self, durable=False):
        return self.store.transaction(
            write=True, name=self.name, kind="copy", cascade=False, durable=durable
        )

    def _check(self, db):
        if db.execute("SELECT 1 FROM layouts WHERE name=?", (self.name,)).fetchone() is None:
            raise Interrupted("The unfinished copy was removed, please retry")

    def _indexed(self):
        """Whether the destination takes over the index of the source."""
        info = self.store.info(self.source, self.plan.source)
        return index.enabled() and not self.layout.encrypted and index.valid(self.source, info)

    def _store_all(self, groups):
        """Store the index rows and the documents in steps, each read before it takes the write lock."""
        ready = deque()
        work, wanted = FIRST_WORK_MS, 1
        while True:
            while len(ready) < wanted and (group := next(groups, None)) is not None:
                ready.append(group)
            if not ready:
                return
            stored = 0
            with self._transaction() as db:
                db.execute(f"PRAGMA cache_size=-{CACHE_KILOBYTES}")
                self._check(db)
                until = time.monotonic() + work / 1000
                while ready and (not stored or time.monotonic() < until):
                    insert, rows = ready.popleft()
                    insert(db, rows)
                    stored += 1
            wanted = 2 * stored
            work = next_size("copy", work, db.lock_held, MAX_WORK_MS, MIN_WORK_MS, target=STEP_SECONDS)
            if self.report is not None:
                self.report(self.documents, self.index_rows)
            self._flush()
            time.sleep(min(index_settings.drain_pause, db.lock_held))

    def _flush(self):
        """Bring the write-ahead log to the disk, so that no commit has to wait for what the steps wrote."""
        with suppress(FileNotFoundError), open(f"{self.store.path}-wal", "rb") as log:
            os.fsync(log)

    def _groups(self, indexed):
        """(function that stores rows, rows) for everything that the steps store, in this order."""
        self.source.row_factory = None
        if indexed:
            for table, columns in index.TABLES.items():
                if table not in index_meta.TABLES:
                    yield from self._index_groups(table, "name," + columns, self._read(table, columns))
            for table, columns, rows in sparse_index.rows(self.source, self.sets):
                yield from self._index_groups(table, "set_id," + columns, rows)
        rows = self._shared() if self.plan.branching else self._encoded()
        insert = self._share if self.plan.branching else self._insert
        for group in batched(rows, DOCUMENTS):
            yield insert, group

    def _index_groups(self, table, columns, rows):
        marks = ",".join("?" for _ in columns.split(","))
        sql = f"INSERT INTO {table}({columns}) VALUES({marks})"

        def insert(db, group):
            db.executemany(sql, group)
            self.index_rows += len(group)

        for group in batched(rows, INDEX_ROWS):
            yield insert, group

    def _read(self, table, columns):
        """The rows of an index table with the name of the copy, in an order in which storing them writes few pages.

        A table with a second tree, by key, is read in windows of the documents; see builder._Windows.
        """
        order, name = builder.PRIMARY_KEYS[table], self.plan.source
        if table not in builder.WINDOWED:
            sql = f"SELECT ?,{columns} FROM {table} WHERE name=? ORDER BY {order}"
            yield from self.source.execute(sql, (self.name, name))
            return
        window = f"{table} INDEXED BY {table}_keys WHERE name=? AND key>"
        after, last = "", ("",)
        while last is not None:
            equal = "=" if after == "" else ""
            beyond = f"SELECT key FROM {window}{equal}? ORDER BY key LIMIT 1 OFFSET ?"
            last = self.source.execute(beyond, (name, after, WINDOW_ROWS)).fetchone()
            until, args = ("", ()) if last is None else (" AND key<=?", (last[0],))
            sql = f"SELECT ?,{columns} FROM {window}{equal}?{until} ORDER BY {order}"
            yield from self.source.execute(sql, (self.name, name, after, *args))
            after = last and last[0]

    def _encoded(self):
        """The documents of the source, as a copy stores them.

        This rests every few milliseconds, as decoding would keep other threads from the interpreter.
        """
        begun = time.monotonic()
        for row in self.store.encoded(self.source, self.plan):
            yield row
            if time.monotonic() - begun >= DECODING_SECONDS:
                time.sleep(REST_SECONDS)
                begun = time.monotonic()

    def _shared(self):
        """The documents of the source, as a branch stores them."""
        sql = """SELECT key,pid,shard,logical,size,body FROM docs JOIN payloads USING(pid)
            WHERE name=? ORDER BY key"""
        moved = self.plan.origin.shards != self.layout.shards
        for key, pid, place, logical, size, body in self.source.execute(sql, (self.plan.source,)):
            yield key, pid, shard(key, self.layout.shards) if moved else place, logical, size, body

    def _share(self, db, group):
        """Store documents of a branch, with payloads of their own where the source has others by now."""
        for key, pid, place, logical, size, body in group:
            same = "SELECT 1 FROM payloads WHERE pid=? AND body=?"
            if db.execute(same, (pid, body)).fetchone() is None:
                insert = "INSERT INTO payloads(size,body) VALUES(?,?)"
                pid = db.execute(insert, (size, body)).lastrowid
                if size is not None:
                    bodies.mark(db)
            db.execute(
                "INSERT INTO docs(name,key,pid,shard,logical) VALUES(?,?,?,?,?)",
                (self.name, key, pid, place, logical),
            )
            self.documents += 1
            self.bytes += len(body) if size is None else size

    def _insert(self, db, group):
        """Store documents of a copy."""
        codec, found = Codec(self.layout, self.store.keys), {}
        for key, raw, logical, written in group:
            self.bytes += self.store.insert(db, self.name, codec, key, raw, logical)
            self.documents += 1
            self.written += written
            found[str(key)] = bodies.references(raw)
        if codec.cipher is None:
            bodies.refer(db, self.name, found)

    def _publish(self, db, indexed):
        """Turn the rows into a namespace."""
        name, source = self.name, self.plan.source
        db.execute("DELETE FROM dropped WHERE name=?", (name,))
        if self.layout == (1, None, None):
            db.execute("DELETE FROM layouts WHERE name=?", (name,))
        self.store.create_copy(db, name, self.plan)
        if indexed:
            index.adopt(db, self.source, source, name, (self.documents, self.bytes))
            sparse_index.publish(db, self.source, name, self.sets)
            builder.finish_sparse(self.store, db, name)


def _taken(db, name):
    """Whether a namespace of this name exists or rows of one are left."""
    exists = db.execute("SELECT 1 FROM namespaces WHERE name=?", (name,)).fetchone()
    return exists is not None or builder.is_dropped(db, name)
