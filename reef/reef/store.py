"""One SQLite transaction per snapshot or mutation. Branches share immutable payloads.

A throttled writer is told to retry after the rest of the BACKPRESSURE_WINDOW_MS, but never sooner
than the minimum. New databases use auto_vacuum=incremental, which can only be set before the first
table exists. RECLAIM_MIN_PAGES free pages stay for the next writes, however small the database is.
"""

import fcntl
import json
import logging
import os
import sqlite3
import time
import weakref
from collections import deque, namedtuple
from contextlib import closing, contextmanager, suppress
from datetime import UTC, datetime
from itertools import batched
from pathlib import Path
from threading import Condition, Event, Lock
from typing import NamedTuple

from . import attributes, bodies, builder, bulk, copying, index, index_meta, metrics, sparse_index
from .admission import QueryGate, QueryLimit, slots
from .bodies import encode
from .config import env_int, is_name
from .deadline import checked, query_deadline
from .layout import Codec, KeyUnavailable, Layout, create_layout, load_keys, read_layout, shard
from .models import Stale, auto_embed, embed_sources
from .schema import (
    _FILTERABLE_STRING_LIMIT,
    MAX_ATTRIBUTES,
    TOO_MANY_ATTRIBUTES,
    QuerySchema,
    holds_arrays,
    is_vector_type,
    merge_schema,
    type_of,
    validate_filterable_strings,
)
from .source import READ_COST, SCAN_COST, IndexedSource, unread_vectors
from .worker import MAINTAIN, RECLAIM
from .writes import (
    CONDITIONS,
    FILTER_FIELDS,
    PATCH_FIELDS,
    UPSERT_FIELDS,
    Selection,
    _documents,
    apply,
    logical_size,
)

DDL = """
CREATE TABLE IF NOT EXISTS namespaces(
    name TEXT PRIMARY KEY, schema_json TEXT NOT NULL, metric TEXT,
    created TEXT NOT NULL, updated TEXT NOT NULL, read_only INTEGER NOT NULL DEFAULT 0,
    last_write_at TEXT
);
CREATE TABLE IF NOT EXISTS namespace_lifetimes(
    name TEXT PRIMARY KEY, generation INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS namespace_created AFTER INSERT ON namespaces BEGIN
    INSERT INTO namespace_lifetimes VALUES(new.name, 1)
    ON CONFLICT(name) DO UPDATE SET generation=generation+1;
END;
CREATE TRIGGER IF NOT EXISTS namespace_deleted AFTER DELETE ON namespaces BEGIN
    INSERT INTO namespace_lifetimes VALUES(old.name, 1)
    ON CONFLICT(name) DO UPDATE SET generation=generation+1;
END;
CREATE TABLE IF NOT EXISTS dropped(name TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS namespace_dropped BEFORE INSERT ON namespaces
WHEN EXISTS (SELECT 1 FROM dropped WHERE name=new.name) BEGIN
    SELECT RAISE(ABORT, 'the rows of a deleted namespace of this name are still stored');
END;
CREATE TABLE IF NOT EXISTS payloads(
    pid INTEGER PRIMARY KEY, size INTEGER, body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS docs(
    name TEXT REFERENCES namespaces ON DELETE CASCADE,
    key TEXT NOT NULL, pid INTEGER NOT NULL REFERENCES payloads,
    logical INTEGER,
    PRIMARY KEY(name, key)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS owners ON docs(pid);
CREATE TRIGGER IF NOT EXISTS collect AFTER DELETE ON docs BEGIN
    DELETE FROM payloads WHERE pid=old.pid AND NOT EXISTS
        (SELECT 1 FROM docs WHERE pid=old.pid);
END;
CREATE TABLE IF NOT EXISTS branches(
    name TEXT PRIMARY KEY REFERENCES namespaces ON DELETE CASCADE,
    parent TEXT NOT NULL, depth INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS pins(
    name TEXT PRIMARY KEY REFERENCES namespaces ON DELETE CASCADE,
    workers INTEGER NOT NULL, generation BLOB NOT NULL DEFAULT (randomblob(16))
);
CREATE TRIGGER IF NOT EXISTS invalidate AFTER UPDATE ON namespaces BEGIN
    UPDATE pins SET generation=randomblob(16) WHERE name=new.name;
END;
CREATE TABLE IF NOT EXISTS layouts(
    name TEXT PRIMARY KEY REFERENCES namespaces ON DELETE CASCADE,
    shards INTEGER NOT NULL, key_name TEXT, salt BLOB
);
CREATE TABLE IF NOT EXISTS write_windows(
    name TEXT PRIMARY KEY REFERENCES namespaces ON DELETE CASCADE,
    started INTEGER NOT NULL, bytes INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS operations(
    token TEXT PRIMARY KEY, name TEXT NOT NULL, result BLOB NOT NULL, created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS pending(
    token TEXT PRIMARY KEY REFERENCES operations ON DELETE CASCADE, body BLOB NOT NULL,
    lifetimes BLOB
);
CREATE TABLE IF NOT EXISTS untyped_arrays(
    name TEXT REFERENCES namespaces ON DELETE CASCADE, field TEXT NOT NULL,
    PRIMARY KEY(name, field)
) WITHOUT ROWID;
"""

WRITE_FIELDS = set(
    """
upsert_rows upsert_columns patch_rows patch_columns deletes patch_by_filter
delete_by_filter upsert_condition patch_condition delete_condition
patch_by_filter_allow_partial delete_by_filter_allow_partial return_affected_ids
disable_backpressure schema create_namespace distance_metric
copy_from_namespace branch_from_namespace sharding encryption
""".split()
)


REWRITTEN_TYPES = {"float", "datetime", "uuid"}

COPY_FIELDS = {"copy_from_namespace", "branch_from_namespace"}

logger = logging.getLogger(__name__)
BUSY_TIMEOUT_SECONDS = 15
DEFAULT_WRITE_WAIT_SECONDS = 15
MIN_WRITE_RETRY_MS = 200
LONG_TURN_SECONDS = 60.0
FIRST_DROP_SECONDS = 0.025
GROUP_SECONDS = 0.025
GROUP_DOCUMENTS = 10
FILTER_WRITES_SNAPSHOT, FILTER_WRITES_LOCKED = "snapshot", "locked"
BACKPRESSURE_WINDOW_MS = 1000
MIN_RETRY_AFTER_MS = 500
EMBEDDING_WRITE_ATTEMPTS = 3
WAL_CHECKPOINT_WAIT_SECONDS = 0.1
WAL_CHECKPOINT_RETRY_SECONDS = 1.0
FINAL_CHECKPOINT_TIMEOUT_SECONDS = 2.0


NEW_DATABASE_MODE = 0o600
AUTO_VACUUM_INCREMENTAL = 2
RECLAIM_BYTES = 64 * 1024 * 1024
RECLAIM_MIN_PAGES = 256


def is_full(exc):
    """Whether a SQLite error means the database or its disk is full (SQLITE_FULL)."""
    return getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL


def worth_reclaiming(db):
    """Whether so many pages of the database are unused that they should be returned to the disk.

    Asked after a commit, so an error is logged and does not make the write look failed.
    """

    def pragma(name):
        return db.execute(f"PRAGMA {name}").fetchone()[0]

    try:
        free = pragma("freelist_count")
        if free < RECLAIM_MIN_PAGES or pragma("auto_vacuum") != AUTO_VACUUM_INCREMENTAL:
            return False
        return free * pragma("page_size") > RECLAIM_BYTES or free > pragma("page_count") / 10
    except sqlite3.Error:
        logger.warning("could not count the unused pages of the database", exc_info=True)
        return False


_claimed = {}
_claim_lock = Lock()


class DatabaseInUse(RuntimeError):
    """Another process already serves this database file."""


def claim_database(owner, path):
    """Take the advisory `<db>.lock` file so a second server process on the database fails fast.

    Several stores in one process share the claim. The lock is released, and its file closed by
    _release_database, when the last owning store is garbage collected.
    """
    resolved = Path(path).resolve()
    with _claim_lock:
        if resolved not in _claimed:
            handle = open(f"{resolved}.lock", "a+")
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                handle.close()
                raise DatabaseInUse(
                    f"Another Reef process is using {resolved}; run one server process per database"
                ) from None
            _claimed[resolved] = [handle, 0]
        _claimed[resolved][1] += 1
    weakref.finalize(owner, _release_database, resolved)


def _release_database(resolved):
    """Drop one store's share of the process lock and close the lock file after the last one."""
    with _claim_lock:
        claim = _claimed.get(resolved)
        if claim is None:
            return
        claim[1] -= 1
        if claim[1] == 0:
            del _claimed[resolved]
            claim[0].close()


class Backpressure(Exception):
    """The namespace exceeded its write byte rate; `wait` is the retry delay in milliseconds."""

    def __init__(self, wait):
        self.wait = wait


class WriteBusy(sqlite3.OperationalError):
    """Other writers held the write lock for the whole wait; `held` seconds so far for the current one."""

    message = "Timed out waiting for other writes to finish"

    def __init__(self, held=0.0):
        super().__init__(self.message)
        self.sqlite_errorcode = sqlite3.SQLITE_BUSY
        delay = max(MIN_WRITE_RETRY_MS, round(held * 1000))
        self.headers = {"retry-after-ms": str(delay), "x-should-retry": "true"}


class StillDropped(WriteBusy):
    """The rows of a deleted namespace of the same name are not all removed yet."""

    message = "The namespace was deleted and its documents are still being removed"


class BeingCopied(StillDropped):
    """A copy or branch into the namespace has not finished yet."""

    message = "The namespace is still being filled by a copy or branch"


class Writer(NamedTuple):
    """The namespace, or "", and the kind of a write, and the time since which it has its turn."""

    name: str
    kind: str
    since: float


class LongTurn(NamedTuple):
    """A turn that ended at `ended`, or runs at that time, and took `held` seconds until then."""

    ended: float
    held: float
    name: str
    kind: str


class Ticket(Event):
    """The place of a waiting writer; it is set when the writer has its turn.

    `name` is the namespace that it writes to, or "", and `shared` says that the writer can go on in the
    transaction of the one before it.
    """

    def __init__(self, name, shared):
        super().__init__()
        self.name, self.shared = name, shared


class Turn:
    """The turn of one writer; `interrupted` is an exception that it has to raise as soon as it can."""

    def __init__(self, queue):
        self._queue = queue
        self.over, self.interrupted = False, None

    def pass_on(self, shared=False):
        """End the turn, for the next writer; if `shared`, only if that one shares a transaction.

        Return whether the turn has ended.
        """
        self.over = self.over or self._queue.pass_on(shared)
        return self.over


class WriteGroup:
    """Writes that share the transaction of `db`; they get one commit, and one failure of it.

    `begun` is the time of its start, `stored` counts the writes that did not fail, `error` is what
    ended the transaction early, and `ended` is set when all that belongs to it is decided.
    """

    def __init__(self, db):
        self.db, self.ended = db, Event()
        self.stored, self.error = 0, None
        db.execute("BEGIN IMMEDIATE")
        self.begun = time.monotonic()

    @contextmanager
    def member(self):
        """One write of the group; if it fails, only what it did is taken back."""
        self.db.execute("SAVEPOINT member")
        try:
            yield
            self.db.execute("RELEASE member")
            self.stored += 1
        except BaseException as error:
            try:
                self.db.execute("ROLLBACK TO member")
                self.db.execute("RELEASE member")
            except sqlite3.Error:
                self.error = error
            raise

    def finish(self):
        """Commit what the writes stored, and tell all of them how it ended; never raises."""
        try:
            if self.error is None and self.stored:
                with self.db:
                    pass
            else:
                self.db.rollback()
        except BaseException as error:
            self.error = self.error or error
        finally:
            self.ended.set()

    def check(self):
        """Raise an exception like the one that ended the transaction, if one did."""
        if self.error is None:
            return
        error = sqlite3.OperationalError(str(self.error))
        if code := getattr(self.error, "sqlite_errorcode", None):
            error.sqlite_errorcode = code
        raise error from self.error


def shares_commit(body):
    """Whether a write request is so small and plain that others may wait for its commit."""
    if not isinstance(body, dict) or body.keys() & (FILTER_FIELDS | COPY_FIELDS):
        return False
    documents = 0
    for field in (*UPSERT_FIELDS, *PATCH_FIELDS, "deletes"):
        sent = body.get(field) or ()
        if isinstance(sent, dict):
            sent = sent.get("id") or ()
        documents += len(sent) if isinstance(sent, list | tuple) else 0
    return documents <= GROUP_DOCUMENTS


class WriteQueue:
    """Lets one writer of this process at a time ask SQLite for the write lock; namespaces take turns.

    The next turn goes to the namespace that waits longest since its last turn, or since it began to
    wait. Within a namespace, and among the writers that name none, the order of arrival decides. So a
    writer waits for at most one turn of each other namespace for each writer before it in its own.
    SQLite's own waiting is a poll with growing pauses, which starves writers under load.
    """

    def __init__(self, wait):
        self.wait = wait
        self._lock = Lock()
        self._line = {}
        self._since = None
        self._writer = None
        self._long = deque()
        self._used = {}

    @property
    def _waiting(self):
        """The Tickets of all waiting writers, by namespace."""
        return [ticket for own in self._line.values() for ticket in own]

    @property
    def writer(self):
        """The Writer that has its turn now, or None."""
        return self._writer

    def longest(self, seconds=LONG_TURN_SECONDS):
        """The LongTurn that took longest of the present one and those that ended in the last `seconds`.

        None if there was none. Turns that ended more than LONG_TURN_SECONDS ago are forgotten.
        """
        now = time.monotonic()
        with self._lock:
            found = [turn for turn in self._long if turn.ended >= now - seconds]
            if self._writer is not None:
                name, kind, since = self._writer
                found.append(LongTurn(now, now - since, name, kind))
        return max(found, key=lambda turn: turn.held, default=None)

    def used_lately(self, but, seconds):
        """Whether a turn of another kind than `but` ended in the last `seconds`."""
        now = time.monotonic()
        with self._lock:
            return any(ended > now - seconds for kind, ended in self._used.items() if kind != but)

    def _remember(self, writer):
        """Note a turn that ends; a later one that took as long makes those before it irrelevant."""
        now = time.monotonic()
        ended = LongTurn(now, now - writer.since, writer.name, writer.kind)
        while self._long and self._long[-1].held <= ended.held:
            self._long.pop()
        self._long.append(ended)
        self._used[writer.kind] = now
        while self._long[0].ended < now - LONG_TURN_SECONDS:
            self._long.popleft()

    @contextmanager
    def turn(self, name="", kind="write", shared=False):
        """Wait for this writer's Turn and hold it; raises WriteBusy after `wait` seconds.

        `name` is the namespace that it writes to, if it is only one. A `shared` writer has to look
        at Turn.interrupted, as the one before it may have left it an open transaction.
        """
        with self._lock:
            ticket = None
            if self._since is None:
                self._since = time.monotonic()
            else:
                ticket = Ticket(name, shared)
                self._line.setdefault(name, deque()).append(ticket)
        turn = Turn(self)
        if ticket is not None:
            turn.interrupted = self._await(ticket)
        self._writer = Writer(name, kind, time.monotonic())
        try:
            if turn.interrupted and not shared:
                raise turn.interrupted
            yield turn
        finally:
            turn.pass_on()

    def _await(self, ticket):
        """Wait for a turn; return the KeyboardInterrupt that came too late to give the turn up."""
        try:
            if ticket.wait(self.wait):
                return None
            with self._lock:
                if ticket.is_set():
                    return None
                self._remove(ticket)
                raise WriteBusy(time.monotonic() - self._since)
        except KeyboardInterrupt as interrupt:
            with self._lock:
                if not ticket.is_set():
                    self._remove(ticket)
                    raise
            return interrupt

    def _remove(self, ticket):
        """Take a writer out of the queue, and its namespace if no other waits."""
        own = self._line[ticket.name]
        own.remove(ticket)
        if not own:
            del self._line[ticket.name]

    def _next(self):
        """The Ticket that has the next turn, or None; `_line` has the namespaces in their order.

        The namespace of the present writer comes last.
        """
        present = self._writer.name
        name = next((name for name in self._line if name != present), present)
        return self._line[name][0] if name in self._line else None

    def pass_on(self, shared=False):
        """Give the turn to the next writer, if `shared` only to one that shares; return whether."""
        with self._lock:
            ticket = self._next()
            if shared and not (ticket and ticket.shared):
                return False
            present = self._writer.name
            if present in self._line:
                self._line[present] = self._line.pop(present)
            self._remember(self._writer)
            self._writer = None
            if ticket is None:
                self._since = None
            else:
                self._since = time.monotonic()
                self._remove(ticket)
                ticket.set()
            return True


class PinMemory:
    """Pin flags by namespace, remembered until the next committed write of this process.

    A flag read from a snapshot that a commit has overtaken is not remembered.
    """

    def __init__(self):
        self._lock = Lock()
        self._flags = {}
        self._commits = 0

    def get(self, name, read):
        """The flag of a namespace, from `read()` unless it is remembered."""
        with self._lock:
            if name in self._flags:
                return self._flags[name]
            commits = self._commits
        flag = read()
        with self._lock:
            if commits == self._commits:
                self._flags[name] = flag
        return flag

    def forget(self):
        """Drop every flag, after a commit."""
        with self._lock:
            self._commits += 1
            self._flags.clear()


class Missing(ValueError):
    """The namespace does not exist (HTTP 404)."""


class MergedSchema(NamedTuple):
    """A write's schema change: stored schema and metric before it, and the merged result."""

    old: dict
    previous: str | None
    metric: str | None
    schema: dict


class _Connection(sqlite3.Connection):
    """Connection of one transaction.

    `index_work` holds the namespaces whose index needs post-commit maintenance, `build_work` those
    with attributes whose index entries have to be built or deleted after the commit, `lock_wait` the
    seconds a write transaction waited for the write lock, `lock_held` those until its commit ended.
    """


def now():
    """Current UTC time as an ISO 8601 string ending in Z."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def stored_form(codec, key, raw):
    """(size, body) columns of the payload that stores an encoded document.

    The size is None in format 1, where it is the length of the body.
    """
    body = codec.seal(key, raw)
    return (len(body) - len(raw) + bodies.size(raw) if bodies.is_binary(raw) else None), body


def check_name(name):
    """Raise ValueError unless `name` is a valid namespace name."""
    if not is_name(name):
        raise ValueError("Invalid namespace name")


def normalize_copy(body):
    """The body with a structured copy_from_namespace flattened to a name plus `encryption`."""
    source = body.get("copy_from_namespace")
    if not isinstance(source, dict):
        return body
    if "source_namespace" not in source or source.keys() - {"source_namespace", "dest_encryption"}:
        raise ValueError("Only local namespaces can be copied")
    normalized = {**body, "copy_from_namespace": source["source_namespace"]}
    if "dest_encryption" in source:
        if "encryption" in body:
            raise ValueError("Specify destination encryption only once")
        normalized["encryption"] = source["dest_encryption"]
    return normalized


def vector_columns(schema):
    """Names of the schema's vector attributes."""
    return {name for name, field in schema.items() if is_vector_type(type_of(field))}


def patched_attributes(body, schema):
    """Names of the attributes that may change in the rows a valid write patches.

    None if the write also changes rows in another way. Validation gives the whole patched row the
    form values have today, so attributes of the types that it may rewrite are always included.
    """
    if body.keys() & UPSERT_FIELDS or not body.keys() & (PATCH_FIELDS | FILTER_FIELDS):
        return None
    names = set(body.get("patch_columns", ())).union(*body.get("patch_rows", ()))
    if "patch_by_filter" in body:
        names.update(body["patch_by_filter"]["patch"])
    for name, field in schema.items():
        kind = type_of(field)
        if kind.removeprefix("[]") in REWRITTEN_TYPES or kind.endswith("f16"):
            names.add(name)
    return frozenset(names - {"id"})


def embed_signature(schema):
    """Canonical description of the schema's embedding sources."""
    return json.dumps(sorted(embed_sources(schema)), sort_keys=True)


Prepared = namedtuple("Prepared", "signature stats size")


class CopyPlan(NamedTuple):
    """What a copy or branch needs to know of its source, all from one transaction.

    `defaults` is the Layout of the destination unless the request sets one, `untyped` names the
    attributes of untyped_arrays, `depth` counts the branches from the first namespace on, and
    `filled` tells whether the source has documents.
    """

    source: str
    branching: bool
    info: dict
    origin: Layout
    defaults: Layout
    untyped: list
    depth: int
    filled: bool


class Plan(NamedTuple):
    """Everything one write stores and answers, computed before the first row is changed.

    `untyped` names the attributes without a type of which documents may hold empty arrays. None
    leaves the stored names as they are.
    """

    before: tuple | None
    schema: dict
    metric: str | None
    changed: dict
    deletes: list
    response: dict
    data_changed: bool
    patched: frozenset | None = None
    untyped: frozenset | None = None


class Snapshot(NamedTuple):
    """The first phase of a filter write: a namespace state, and what the write does to it."""

    stamp: tuple
    plan: Plan
    selection: Selection


class Rows:
    """Stored rows by id: point lookups by key, and a full scan only when iterated."""

    _eager = False

    def __init__(self, db, name, codec):
        self.db, self.name, self.codec = db, name, codec
        self.fetched = {}
        self.scanned = None
        if self._eager:
            self.scan()

    def get(self, row_id, default=None):
        """The stored row with this id, or `default`."""
        if self.scanned is not None:
            return self.scanned.get(row_id, default)
        if row_id not in self.fetched:
            self.fetched[row_id] = self._fetch(row_id)
        row = self.fetched[row_id]
        return default if row is None else row

    def _fetch(self, row_id):
        """The stored row with this id, read by its key, or None.

        Keys are str(id), but the ID 1 never matches a stored "1".
        """
        key = str(row_id)
        found = self.db.execute(
            "SELECT body FROM docs JOIN payloads USING(pid) WHERE name=? AND key=?",
            (self.name, key),
        ).fetchone()
        row = found and bodies.decode(self.codec.open(key, found[0]))
        return row if row and row["id"] == row_id else None

    def some(self, ids):
        """(id, row) of those ids that are stored."""
        return ((row_id, row) for row_id in ids if (row := self.get(row_id)) is not None)

    def __contains__(self, row_id):
        return self.get(row_id) is not None

    def scan(self):
        """Every stored row by id, decoded once."""
        if self.scanned is None:
            self.scanned = {}
            sql = "SELECT key,body FROM docs JOIN payloads USING(pid) WHERE name=?"
            for key, body in self.db.execute(sql, (self.name,)):
                row = bodies.decode(self.codec.open(key, body))
                self.scanned[row["id"]] = self.fetched.get(row["id"]) or row
        return self.scanned

    def __iter__(self):
        return iter(self.scan())

    def values(self):
        """Every stored row."""
        return self.scan().values()

    def items(self):
        """Every stored (id, row) pair."""
        return self.scan().items()

    def candidates(self, expr):
        """(id, row) of every stored row that a valid filter may match: here, of all."""
        return self.items()

    def loaded(self):
        """Rows read so far, without triggering a scan."""
        if self.scanned is not None:
            return self.scanned.values()
        return [row for row in self.fetched.values() if row is not None]

    def queried(self, schema):
        """Logical bytes of the rows read so far: every row after a scan, else the point lookups."""
        return sum(logical_size(row, schema) for row in self.loaded())


class FilterRows(Rows):
    """Stored rows for the filters of a write, decoded one at a time and not kept.

    `candidates` and `some` leave out the vectors that no filter names: such a vector is an empty
    tuple, which logical_size counts with its declared width like any other. `get` returns whole rows.
    With an IndexedSource of the same snapshot, `candidates` reads only documents that its index
    cannot rule out.
    """

    def __init__(self, db, name, codec, body, schema, source=None):
        super().__init__(db, name, codec)
        filters = {key: body[key] for key in (*FILTER_FIELDS, *CONDITIONS) if key in body}
        self.unread = unread_vectors(filters, schema)
        self.source = source
        self._reads = []

    def get(self, row_id, default=None):
        """The whole stored row with this id, or `default`."""
        row = self._fetch(row_id)
        return default if row is None else row

    def candidates(self, expr):
        """(id, row) of every stored row that a valid filter may match, in the order of a scan."""
        keys = self._possible_keys(expr)
        rows = self._scan() if keys is None else self._read(keys)
        self._reads.append(rows)
        return ((row["id"], row) for row in rows)

    def some(self, ids):
        """(id, row) of those ids that are stored."""
        for row_id in ids:
            for row in self._read([str(row_id)]):
                if row["id"] == row_id:
                    yield row_id, row

    def queried(self, schema):
        """Logical bytes of the namespace, as if every document was read."""
        return index_meta.logical_totals(self.db, self.name)[1]

    def close(self):
        """End the reads, in the thread that began them."""
        for rows in self._reads:
            rows.close()

    def _possible_keys(self, expr):
        """The keys of the documents that a filter may match, or None if a scan is less work."""
        if self.source is None or not self.source.covered:
            return None
        if (found := self.source._predicate(expr, self.source.info["schema"])) is None:
            return None
        rows, params = found.members()
        keys = set(bulk.keys(self.db, f"({rows}) AS matching WHERE 1", params))
        return sorted(keys) if len(keys) * READ_COST <= self.source.count * SCAN_COST else None

    def _read(self, keys):
        sql = "SELECT body FROM docs JOIN payloads USING(pid) WHERE name=? AND key=?"
        for key in keys:
            if found := self.db.execute(sql, (self.name, key)).fetchone():
                yield bodies.lean(self.codec.open(key, found[0]), self.unread)

    def _scan(self):
        sql = "SELECT key,body FROM docs JOIN payloads USING(pid) WHERE name=?"
        for key, body in self.db.execute(sql, (self.name,)):
            yield bodies.lean(self.codec.open(key, body), self.unread)


class Store:
    """One SQLite database: namespaces, documents, derived index and operations."""

    def __init__(self, path, *, clock=time.time, read_only=False, exclusive=False):
        """Open the database; a read_only store never creates, migrates or writes it.

        An exclusive store (the server) first takes the per-database process lock. Generation rows
        stay for deleted names too, so that a queued operation can tell continuous absence from a
        create and delete.
        """
        self.read_only = read_only
        self.keys = load_keys()
        self.query_gate = QueryGate()
        self.query_limit = QueryLimit.from_env()
        self.clock = clock
        self.byte_limit = env_int("REEF_WRITE_BYTES_PER_SECOND", 0)
        self.wal_limit = env_int("REEF_WAL_CHECKPOINT_BYTES", 64 * 1024 * 1024)
        self._group = None
        self.write_queue = WriteQueue(env_int("REEF_WRITE_WAIT_SECONDS", DEFAULT_WRITE_WAIT_SECONDS))
        self.filter_writes = os.environ.get("REEF_FILTER_WRITES") or FILTER_WRITES_SNAPSHOT
        if self.filter_writes not in (FILTER_WRITES_SNAPSHOT, FILTER_WRITES_LOCKED):
            raise ValueError("REEF_FILTER_WRITES must be snapshot or locked")
        self._pins = PinMemory() if exclusive else None
        self.worker = None
        self._checkpoint_lock, self._keeping_lock = Lock(), Lock()
        self._next_checkpoint = 0.0
        self.copying_log = 0
        self.copies, self._copied = set(), Condition()
        self.full = False
        self.path = Path(path)
        if read_only:
            if not self.path.is_file():
                raise FileNotFoundError(f"Database file does not exist: {self.path}")
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if exclusive:
            claim_database(self, self.path)
        with suppress(FileExistsError):
            os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, NEW_DATABASE_MODE))
        with closing(sqlite3.connect(self.path, timeout=BUSY_TIMEOUT_SECONDS)) as db:
            new = db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] == 0
            if new:
                db.execute(f"PRAGMA auto_vacuum={AUTO_VACUUM_INCREMENTAL}")
            bodies.check_format(db)
            db.execute("PRAGMA journal_mode=WAL")
            self.body_format = bodies.settled_format(db, new)
            db.executescript(DDL)
            index.install(db)
            with db:
                db.execute("BEGIN IMMEDIATE")
                bodies.install(db)
                index_meta.add_column(db, "docs", "shard", "INTEGER NOT NULL DEFAULT 0")
                db.execute("CREATE INDEX IF NOT EXISTS partitions ON docs(name,shard,key)")
                if index_meta.add_column(db, "namespaces", "last_write_at", "TEXT"):
                    db.execute(
                        """UPDATE namespaces SET last_write_at=updated
                        WHERE EXISTS (SELECT 1 FROM docs WHERE name=namespaces.name)"""
                    )
                index_meta.add_column(db, "pending", "lifetimes", "BLOB")
                index_meta.install_sizes(db)
                sparse_index.install(db)
                db.execute("INSERT OR IGNORE INTO namespace_lifetimes SELECT name,1 FROM namespaces")

    @contextmanager
    def transaction(self, write=False, name="", kind="write", cascade=True, shared=False, durable=True):
        """A connection in one read or write transaction.

        `name` is the namespace that a write changes, if it is only one, and `kind` says what it does;
        both are for the queue of writers. Without `cascade`, deleting a namespace leaves its rows.
        A `shared` write may get one commit with others that wait, see _shared_write.
        Queued index maintenance runs after the commit: here, or on the worker if there was one at
        the start of the transaction, as a stop may have taken it away since. synchronous=FULL makes
        an acknowledged write durable, as some SQLite builds default to less. A write that is not
        `durable` may be lost in a power failure, but only with all writes after it.
        """
        worker, wasteful = self.worker, False
        connection = None if shared and self.write_queue.writer else self._connect(write)
        if connection is not None:
            self._prepare(connection, write, cascade, durable)
        if shared:
            with self._shared_write(connection, name, kind) as db:
                db.index_work, db.build_work = index_work, build_work = set(), set()
                yield db
        else:
            with closing(connection) as db:
                db.index_work, db.build_work = index_work, build_work = set(), set()
                if write:
                    db.writer = name, kind
                    with self._write_lock(db):
                        yield db
                    wasteful = worker is not None and worth_reclaiming(db)
                else:
                    with db:
                        db.execute("BEGIN")
                        yield db
        if write:
            self.full = False
            if self._pins is not None:
                self._pins.forget()
            self.checkpoint_wal()
        if wasteful:
            worker.submit(RECLAIM)
        for name in build_work:
            if worker is not None and builder.BUILD in worker._jobs:
                worker.submit(builder.BUILD, name)
            else:
                builder.finish_sets(self, name)
        for name in index_work:
            if worker is not None:
                worker.submit(MAINTAIN, name)
            else:
                metrics.inc("reef_index_maintenance_runs_total")
                index.maintain(self, name)

    def _prepare(self, db, write, cascade=True, durable=True):
        """Set up a new connection for one transaction."""
        db.row_factory = sqlite3.Row
        db.execute(f"PRAGMA foreign_keys={'ON' if cascade else 'OFF'}")
        if write:
            db.execute(f"PRAGMA synchronous={'FULL' if durable else 'NORMAL'}")
            if self.copying_log:
                db.execute("PRAGMA wal_autocheckpoint=0").fetchall()
            if self.wal_limit:
                db.execute(f"PRAGMA journal_size_limit={self.wal_limit}")

    @contextmanager
    def _shared_write(self, connection, name, kind):
        """One write in the transaction of a WriteGroup, from the queue to the end of the commit.

        The first writer begins the transaction, on `connection` if that is not None. Each writer
        leaves it to the next one if that shares it too and the group is younger than GROUP_SECONDS;
        otherwise it commits. So a write waits at most that long, and for the last write, before it
        is answered. Everybody waits for the commit, also a write that failed, as what it saw of the
        others counts only then.
        """
        asked, group, last, own = time.monotonic(), None, True, None
        try:
            with self.write_queue.turn(name, kind, shared=True) as turn:
                begun = time.monotonic()
                group, self._group = self._group, None
                if group is None:
                    if connection is None:
                        connection = self._connect(True)
                        self._prepare(connection, True)
                    group, connection = WriteGroup(connection), None
                    begun = group.begun
                try:
                    metrics.REGISTRY.observe("reef_write_lock_wait_seconds", begun - asked)
                    group.db.lock_wait = begun - asked
                    with group.member():
                        if turn.interrupted:
                            raise turn.interrupted
                        yield group.db
                finally:
                    if group.error is None and time.monotonic() - group.begun < GROUP_SECONDS:
                        self._group = group
                        last = not turn.pass_on(shared=True)
                    if last:
                        self._group = None
                        group.finish()
                    metrics.REGISTRY.observe("reef_write_lock_held_seconds", time.monotonic() - begun)
        except BaseException as error:
            own = error
            raise
        finally:
            if connection is not None:
                connection.close()
            if group is not None:
                self._leave(group, last)
                if group.error is not own:
                    group.check()

    def _leave(self, group, last):
        """Wait for the end of a group; its last writer cleans up."""
        group.ended.wait()
        if not last:
            return
        with closing(group.db) as db:
            wasteful = self.worker is not None and group.error is None and worth_reclaiming(db)
        if wasteful:
            self.worker.submit(RECLAIM)

    def builds_later(self):
        """Whether index entries that a schema change asks for are built after its commit.

        That is so without a worker, and with one that has a job for it.
        """
        worker = self.worker
        return worker is None or builder.BUILD in worker._jobs

    @contextmanager
    def _write_lock(self, db):
        """One write transaction of `db`, from this process's queue to the end of the commit."""
        asked = time.monotonic()
        with self.write_queue.turn(*db.writer):
            begun = None
            try:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    begun = time.monotonic()
                    db.lock_wait = begun - asked
                    yield
            finally:
                if begun is not None:
                    metrics.REGISTRY.observe("reef_write_lock_wait_seconds", begun - asked)
                    db.lock_held = time.monotonic() - begun
                    metrics.REGISTRY.observe("reef_write_lock_held_seconds", db.lock_held)

    def _connect(self, write):
        """New connection for one transaction; read-only stores open the file with mode=ro."""
        if not self.read_only:
            return sqlite3.connect(
                self.path, timeout=BUSY_TIMEOUT_SECONDS, factory=_Connection, check_same_thread=False
            )
        if write:
            raise sqlite3.OperationalError("This store was opened read-only")
        uri = self.path.resolve().as_uri() + "?mode=ro"
        db = sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT_SECONDS, factory=_Connection)
        try:
            bodies.check_format(db)
            if not bodies.has_sizes(db):
                bodies.add_sizes(db)
            index_meta.view_sizes(db)
        except BaseException:
            db.close()
            raise
        return db

    @contextmanager
    def keep_log(self):
        """While this is open, its caller copies the write-ahead log, and no commit of others does.

        `copying_log` is the number of such callers.
        """
        with self._keeping_lock:
            self.copying_log += 1
        try:
            yield
        finally:
            with self._keeping_lock:
                self.copying_log -= 1

    def checkpoint_wal(self, share=1):
        """Checkpoint and truncate the WAL once it exceeds a `share` of the limit; never raises.

        Readers holding older snapshots keep the WAL from restarting, so it could grow without
        bound. TRUNCATE holds off new writers for at most WAL_CHECKPOINT_WAIT_SECONDS while it waits
        for those readers. During a copy in steps it would wait in vain.
        """
        if not self.wal_limit or self.copies or time.monotonic() < self._next_checkpoint:
            return
        try:
            size = os.path.getsize(f"{self.path}-wal")
        except OSError:
            return
        if size <= self.wal_limit * share or not self._checkpoint_lock.acquire(blocking=False):
            return
        try:
            with closing(sqlite3.connect(self.path, timeout=WAL_CHECKPOINT_WAIT_SECONDS)) as db:
                busy = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
            if busy:
                logger.info("WAL checkpoint of %s waited for readers; will retry", self.path)
                self._next_checkpoint = time.monotonic() + WAL_CHECKPOINT_RETRY_SECONDS
        except sqlite3.Error:
            logger.warning("WAL checkpoint of %s failed", self.path, exc_info=True)
            self._next_checkpoint = time.monotonic() + WAL_CHECKPOINT_RETRY_SECONDS
        finally:
            self._checkpoint_lock.release()

    def final_checkpoint(self):
        """Copy the WAL into the database and truncate it at shutdown; log instead of raising."""
        if self.read_only:
            return
        try:
            with closing(sqlite3.connect(self.path, timeout=FINAL_CHECKPOINT_TIMEOUT_SECONDS)) as db:
                busy, frames, copied = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        except sqlite3.Error:
            logger.warning("final WAL checkpoint of %s failed", self.path, exc_info=True)
            return
        if busy:
            logger.warning("final WAL checkpoint of %s was blocked by an open connection", self.path)
        else:
            logger.info("final WAL checkpoint of %s copied %d frames", self.path, copied)

    @staticmethod
    def info(db, name, optional=False):
        """The namespace record with its parsed schema; None (if optional) or Missing when absent.

        `schema` is what queries follow. It differs from `wanted_schema`, the one clients asked for,
        while index entries for a change are being built; see index_meta.effective. It is a QuerySchema
        if there are attributes without a type.
        """
        check_name(name)
        record = db.execute("SELECT * FROM namespaces WHERE name=?", (name,)).fetchone()
        if record is None:
            if optional:
                return None
            raise Missing(f"namespace '{name}' was not found")
        info = dict(record)
        info["schema"] = info["wanted_schema"] = json.loads(info.pop("schema_json"))
        if index_meta.enabled() and (sets := index_meta.field_sets(db, name)):
            info["schema"] = index_meta.effective(info["wanted_schema"], sets)
        if untyped := Store._untyped_arrays(db, name):
            info["schema"] = QuerySchema(info["schema"], untyped)
        return info

    def scan(self, db, name, partition=None, spend=None):
        """(row, logical bytes) for every document, or for one shard partition.

        `spend` is called with the length of the JSON text of each.
        """
        codec = Codec(read_layout(db, name), self.keys)
        sql = "SELECT key,body,logical FROM docs JOIN payloads USING(pid) WHERE name=?"
        args = (name,)
        if partition is not None:
            sql += " AND shard=?"
            args += (partition,)
        for key, body, logical in checked(db.execute(sql, args)):
            row, length = bodies.read(codec.open(key, body))
            if spend is not None:
                spend(length)
            yield row, length if logical is None else logical

    def documents(self, db, name):
        """Every decoded document of the namespace."""
        return (row for row, _ in self.scan(db, name))

    @staticmethod
    def insert(db, name, codec, key, raw, logical=None):
        """Store one sealed payload and its document entry; `raw` is what bodies.py encoded.

        `logical` is the logical_size of the document; without it, the document is measured later.
        Return the size of the payload as bodies.SIZE counts it.
        """
        size, body = stored_form(codec, key, raw)
        pid = db.execute("INSERT INTO payloads(size,body) VALUES(?,?)", (size, body)).lastrowid
        if size is not None:
            bodies.mark(db)
        db.execute(
            "INSERT INTO docs(name,key,pid,shard,logical) VALUES(?,?,?,?,?)",
            (name, str(key), pid, shard(key, codec.count), logical),
        )
        return len(body) if size is None else size

    @staticmethod
    def insert_all(db, name, codec, rows):
        """Store (id, encoded document, logical size) rows like insert, many in one statement."""
        pid = db.execute("SELECT coalesce(max(pid),0)+1 FROM payloads").fetchone()[0]
        binary = False
        for group in batched(rows, attributes.WRITE_BATCH):
            stored = [(pid + position, *row) for position, row in enumerate(group)]
            binary = binary or any(bodies.is_binary(raw) for _, raw, _ in group)
            attributes.insert_rows(
                db,
                "payloads(pid,size,body)",
                ((pid, *stored_form(codec, key, raw)) for pid, key, raw, _ in stored),
            )
            attributes.insert_rows(
                db,
                "docs(name,key,pid,shard,logical)",
                (
                    (name, str(key), pid, shard(key, codec.count), logical)
                    for pid, key, _, logical in stored
                ),
            )
            pid += len(group)
        if binary:
            bodies.mark(db)

    def _encoder(self, schema, binary=False):
        """A function that encodes a document for storing it in the configured format, or in binary."""
        if self.body_format == bodies.JSON_FORMAT and not binary:
            return encode
        vectors = bodies.dense(schema)
        return lambda row: bodies.encode_binary(row, vectors)

    def snapshot(self, name):
        """(info, documents) read in one transaction."""
        with self.transaction() as db:
            info = self.info(db, name)
            return info, list(self.documents(db, name))

    @contextmanager
    def admit_query(self, name, body, db=None, weight=None):
        """Admit one query: process-wide ticket, per-namespace slots, then an executing slot."""
        with self.query_limit.ticket(name), self.query_slot(name, body, db, weight=weight):
            yield

    @contextmanager
    def query_slot(self, name, body, db=None, weight=None):
        """Reserve namespace and execution slots for a query already holding a ticket."""
        deadline = time.monotonic() + self.query_gate.timeout
        if db is not None:
            pinned = self._pinned(db, name)
        elif self._pins is not None:
            pinned = self._pins.get(name, lambda: self._read_pin(name))
        else:
            pinned = self._read_pin(name)
        weight = slots(body) if weight is None else weight
        with self.query_gate.admit(name, pinned=pinned, weight=weight):
            with self.query_limit.execute(deadline), query_deadline():
                metrics.inc("reef_queries_admitted_total")
                yield

    def _read_pin(self, name):
        with self.transaction() as db:
            return self._pinned(db, name)

    @staticmethod
    def _pinned(db, name):
        """Return whether the namespace is served by pinned reader workers."""
        return db.execute("SELECT 1 FROM pins WHERE name=?", (name,)).fetchone() is not None

    def plan_copy(self, db, name, body):
        """The CopyPlan of a copy or branch request; raises ValueError if it is not possible."""
        keys = set(body) & {"copy_from_namespace", "branch_from_namespace"}
        allowed = {"disable_backpressure", "create_namespace"}
        if "copy_from_namespace" in body:
            allowed.update({"sharding", "encryption"})
        if len(keys) != 1 or body.keys() - keys - allowed:
            raise ValueError("Copy or branch must be a standalone operation")
        if body.get("disable_backpressure", False) is not False:
            raise ValueError("disable_backpressure requires unconditional upserts or deletes by ID")
        body = normalize_copy(body)
        operation = keys.pop()
        branching = operation == "branch_from_namespace"
        source = body[operation]
        if branching and isinstance(source, dict):
            if source.keys() != {"source_namespace"}:
                raise ValueError("Only local namespaces can be copied")
            source = source["source_namespace"]
        info = self.info(db, source)
        if builder.is_dropped(db, name):
            raise StillDropped
        if source == name or db.execute("SELECT 1 FROM docs WHERE name=?", (name,)).fetchone():
            raise ValueError("Destination namespace must be empty")
        origin = read_layout(db, source)
        Codec(origin, self.keys)
        defaults = read_layout(db, name, origin)
        if branching and defaults.encrypted and defaults.key_name != origin.key_name:
            raise ValueError("Branch destination encryption must match its source")
        if branching or not defaults.encrypted:
            defaults = defaults._replace(key_name=origin.key_name, salt=origin.salt)
        untyped = db.execute("SELECT field FROM untyped_arrays WHERE name=?", (source,)).fetchall()
        depth = db.execute("SELECT depth FROM branches WHERE name=?", (source,)).fetchone()
        filled = db.execute("SELECT 1 FROM docs WHERE name=? LIMIT 1", (source,)).fetchone()
        return CopyPlan(
            source,
            branching,
            info,
            origin,
            defaults,
            [field for (field,) in untyped],
            1 + (depth[0] if depth else 0),
            filled is not None,
        )

    @staticmethod
    def create_copy(db, name, plan):
        """Create the namespace of a CopyPlan, without documents, layout and index."""
        stamp = now()
        db.execute(
            """INSERT INTO namespaces(name,schema_json,metric,created,updated,read_only,last_write_at)
            VALUES(?,?,?,?,?,?,?)""",
            (
                name,
                json.dumps(plan.info["wanted_schema"]),
                plan.info["metric"],
                stamp,
                stamp,
                plan.info["read_only"],
                stamp if plan.filled else None,
            ),
        )
        db.executemany(
            "INSERT INTO untyped_arrays(name,field) VALUES(?,?)",
            [(name, field) for field in plan.untyped],
        )
        if plan.branching:
            db.execute("INSERT INTO branches VALUES(?,?,?)", (name, plan.source, plan.depth))

    def encoded(self, db, plan):
        """(id, encoded document, logical size, billed bytes) of what a copy stores."""
        schema = plan.info["wanted_schema"]
        encoders = [self._encoder(schema, binary) for binary in (False, True)]
        opened = Codec(plan.origin, self.keys).open
        sql = "SELECT key,body FROM docs JOIN payloads USING(pid) WHERE name=?"
        for key, body in checked(db.execute(sql, (plan.source,))):
            data = opened(key, body)
            row = bodies.decode(data)
            raw = encoders[bodies.is_binary(data)](row)
            yield row["id"], raw, logical_size(row, schema), logical_size(row, schema, discounted=True)

    @staticmethod
    def copy_response(plan, documents, written):
        """The write response of a copy of so many documents and billed bytes, or of a branch."""
        if plan.branching:
            documents = written = 0
        return {
            "status": "OK",
            "message": f"namespace {'branch successful' if plan.branching else 'cloned successfully'}",
            "rows_affected": documents,
            "billing": {"billable_logical_bytes_written": written},
        }

    def copy(self, db, name, body):
        """Copy or branch a namespace into an empty destination; return the write response.

        copying.run() does the same for a large one, in more than one transaction.
        """
        body, plan = normalize_copy(body), self.plan_copy(db, name, body)
        source, origin = plan.source, plan.origin
        pin = db.execute("SELECT workers FROM pins WHERE name=?", (name,)).fetchone()
        db.execute("DELETE FROM namespaces WHERE name=?", (name,))
        self.create_copy(db, name, plan)
        destination = create_layout(db, name, body, self.keys, plan.defaults)
        if pin is not None:
            db.execute("INSERT INTO pins(name,workers) VALUES(?,?)", (name, pin[0]))
        if plan.branching:
            if origin.shards == destination.shards:
                db.execute(
                    """INSERT INTO docs(name,key,pid,shard,logical)
                    SELECT ?,key,pid,shard,logical FROM docs WHERE name=?""",
                    (name, source),
                )
            else:
                db.create_function("reef_shard", 2, shard, deterministic=True)
                db.execute(
                    """INSERT INTO docs(name,key,pid,shard,logical)
                    SELECT ?,key,pid,reef_shard(key,?),logical FROM docs WHERE name=?""",
                    (name, destination.shards, source),
                )
            index.clone(self, db, source, name)
            builder.follow_sparse(self, db, name, source=source)
            return self.copy_response(plan, 0, 0)
        codec = Codec(destination, self.keys)
        keys, size = [], 0
        for key, raw, logical, written in self.encoded(db, plan):
            self.insert(db, name, codec, key, raw, logical)
            keys.append(str(key))
            size += written
        index.clone(self, db, source, name)
        builder.follow_sparse(self, db, name, source=source)
        if codec.cipher is None:
            bodies.refer(db, name, bodies.stored_references(db, name, keys))
        return self.copy_response(plan, len(keys), size)

    def window(self, db, name, body):
        """(window start ms, bytes written in it), (None, 0) without a byte limit; raises Backpressure."""
        if not self.byte_limit:
            return None, 0
        started = int(self.clock() * 1000)
        window = db.execute("SELECT started,bytes FROM write_windows WHERE name=?", (name,)).fetchone()
        if window and 0 <= started - window[0] < BACKPRESSURE_WINDOW_MS:
            if window[1] >= self.byte_limit and not body.get("disable_backpressure"):
                raise Backpressure(
                    max(MIN_RETRY_AFTER_MS, BACKPRESSURE_WINDOW_MS - (started - window[0]))
                )
            return tuple(window)
        return started, 0

    @staticmethod
    def merged_schema(info, body):
        """The MergedSchema a write would produce; raises ValueError for metric or vector changes."""
        old = info["wanted_schema"] if info else {}
        previous = info["metric"] if info else None
        metric = body.get("distance_metric", previous)
        if (
            metric not in (None, "cosine_distance", "euclidean_squared")
            or previous
            and metric != previous
        ):
            raise ValueError("Invalid or changed distance_metric")
        schema = merge_schema(old, body.get("schema", {}), metric)
        if info and vector_columns(schema) != vector_columns(old):
            raise ValueError("Vector attributes must be configured at namespace creation")
        if not metric and any(field.get("embed") for field in schema.values()):
            metric = "cosine_distance"
        return MergedSchema(old, previous, metric, schema)

    def prepare(self, db, name, body):
        """Return upsert documents and the embedding signature when the write will embed."""
        if (
            not isinstance(body, dict)
            or body.keys() - WRITE_FIELDS
            or not body.keys() & UPSERT_FIELDS
            or body.keys() & {"copy_from_namespace", "branch_from_namespace"}
            or type(body.get("create_namespace", False)) is not bool
            or type(body.get("disable_backpressure", False)) is not bool
        ):
            return None
        info = self.info(db, name, optional=True)
        if (
            info is None
            and body.get("create_namespace") is False
            or info
            and (info["read_only"] or self._changed_layout(db, name, body))
        ):
            return None
        self.window(db, name, body)
        schema = self.merged_schema(info, body).schema
        if not embed_sources(schema):
            return None
        try:
            docs = list(_documents(body, "upsert", schema))
        except ValueError:
            return None
        return docs, schema, embed_signature(schema)

    def drop(self, name):
        """Delete a namespace and its operations; return whether it existed.

        Reads and lists miss it from the first commit on. Its rows are removed in short steps: some
        in that transaction, which is all of a small namespace, and the rest on the worker, or here
        without one.
        """
        from .operations import forget

        check_name(name)
        with self.transaction(write=True, name=name, kind=builder.DROP, cascade=False) as db:
            if not db.execute("DELETE FROM namespaces WHERE name=?", (name,)).rowcount:
                return False
            forget(db, name)
            finished = builder.drop(db, name, time.monotonic() + FIRST_DROP_SECONDS)
        if not finished:
            self.remove_rest(name)
        return True

    def remove_rest(self, name):
        """Remove what is left of a deleted namespace or an unfinished copy, on the worker if there is one."""
        worker = self.worker
        if worker is not None and builder.DROP in worker._jobs:
            worker.submit(builder.DROP, name)
        else:
            builder.finish_drop(self, name, urgent=True)

    @contextmanager
    def claimed(self, name):
        """While this is open, its caller stores a copy into the name; raises BeingCopied if another does."""
        with self._copied:
            if name in self.copies:
                raise BeingCopied
            self.copies.add(name)
        try:
            yield
        finally:
            with self._copied:
                self.copies.remove(name)
                self._copied.notify_all()

    def finish_drop(self, name, due=None):
        """Remove what is left of a deleted namespace, so that its name can be used again.

        It waits for a copy into the name to end. Raises StillDropped if all that takes until `due`,
        by default as long as a write may wait.
        """
        due = time.monotonic() + self.write_queue.wait if due is None else due
        with self._copied:
            if not self._copied.wait_for(lambda: name not in self.copies, due - time.monotonic()):
                raise BeingCopied
        ended = builder.finish_drop(self, name, make_way=lambda: time.monotonic() >= due, urgent=True)
        if ended is not True:
            raise StillDropped

    def update_schema(self, name, body):
        """Change the settings of attributes; return the (schema, distance metric) asked for since then."""
        request = {"schema": body, "create_namespace": False}
        with self.transaction() as db:
            fitting = self._stored_strings_fit(db, name, request)
        with self.transaction(write=True, name=name, kind="schema") as db:
            self.write(db, name, request, fitting=fitting)
            info = self.info(db, name)
            return info["wanted_schema"], info["metric"]

    def submit(self, name, body):
        """Write one request, calling embedding providers before taking the write lock.

        If it creates a namespace of which deleted rows are left, it removes those first.
        Contention is reported like a busy database, so that the client gets a 503 and retries.
        """
        for _ in range(EMBEDDING_WRITE_ATTEMPTS):
            with self.transaction() as db:
                plan = self.prepare(db, name, body)
                fitting = self._stored_strings_fit(db, name, body)
            request, prepared = body, Prepared(None, {}, None)
            if plan:
                docs, schema, signature = plan
                stats = {}
                docs = auto_embed(docs, schema, stats)
                request = {k: v for k, v in body.items() if k not in UPSERT_FIELDS}
                request["upsert_rows"] = docs
                prepared = Prepared(signature, stats, len(encode(body)) if self.byte_limit else None)
            try:
                snapshot = self._evaluate_filters(name, request, prepared)
                result, due = None, time.monotonic() + self.write_queue.wait
                copies = isinstance(request, dict) and request.keys() & COPY_FIELDS
                while result is None:
                    try:
                        if copies and (result := copying.run(self, name, request)) is not None:
                            waited = 0.0
                            break
                        with self.transaction(
                            write=True, name=name, shared=shares_commit(request)
                        ) as db:
                            waited = db.lock_wait
                            result = self.write(
                                db, name, request, prepared=prepared, snapshot=snapshot, fitting=fitting
                            )
                    except StillDropped:
                        self.finish_drop(name, due)
            except Stale:
                continue
            result.setdefault("performance", {})["lock_wait_ms"] = round(1000 * waited)
            return result
        raise sqlite3.OperationalError("Namespace embedding schema kept changing during the write")

    def _evaluate_filters(self, name, body, prepared):
        """The Snapshot of a write with filter operations, or None to evaluate them under the lock."""
        if (
            self.filter_writes == FILTER_WRITES_LOCKED
            or not isinstance(body, dict)
            or not body.keys() & FILTER_FIELDS
            or body.keys() & COPY_FIELDS
        ):
            return None
        with self.transaction() as db:
            stamp = index_meta.state_stamp(db, name)
            if stamp is None:
                return None
            info = self._check_request(db, name, body)
            self.window(db, name, body)
            merged = self.merged_schema(info, body)
            if self._discarded(db, name, merged, body):
                return None
            codec = Codec(read_layout(db, name), self.keys)
            unchanged = info and merged.schema == info["wanted_schema"]
            source = IndexedSource(self, db, info) if unchanged else None
            with closing(FilterRows(db, name, codec, body, merged.schema, source)) as rows:
                plan, selected = self._plan(db, name, info, merged, rows, body, prepared)
        queried = plan.response["billing"]["query"]["billable_logical_bytes_queried"]
        selection = Selection(selected, plan.response.get("rows_remaining", False), queried)
        return Snapshot(stamp, plan, selection)

    @staticmethod
    def _untyped_arrays(db, name):
        """The attributes without a type of which stored documents may hold empty arrays.

        An older file that is open only for reading may lack the table, and then the names too.
        """
        try:
            rows = db.execute("SELECT field FROM untyped_arrays WHERE name=?", (name,)).fetchall()
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc):
                raise
            return set()
        return {field for (field,) in rows}

    def _discarded(self, db, name, merged, body):
        """The attributes whose stored values the schema of a request takes away.

        They are those that it drops, and those with nothing but empty arrays that it gives a type
        other than an array.
        """
        dropped = merged.old.keys() - merged.schema.keys()
        if not isinstance(settings := body.get("schema"), dict) or not settings:
            return dropped
        named = self._untyped_arrays(db, name) & settings.keys()
        return dropped | {
            field
            for field in named
            if field not in merged.schema or not holds_arrays(merged.schema[field])
        }

    @staticmethod
    def _holders(rows, fields):
        """The ids of the stored rows with a value of at least one of these attributes."""
        return {key for key, row in rows.items() if any(row.get(field) is not None for field in fields)}

    @staticmethod
    def _without_dropped(rows, dropped):
        """Strip discarded attributes from stored rows; return {id: row} of the rows changed."""
        changed = {}
        for key, row in rows.items():
            if row.keys() & dropped:
                for field in dropped:
                    row.pop(field, None)
                changed[key] = row
        return changed

    @staticmethod
    def _tightened(old, schema):
        """The string attributes that a schema change makes filterable again."""
        return [
            field
            for field in old.keys() & schema.keys()
            if type_of(schema[field]) in {"string", "[]string"}
            and schema[field].get("filterable") is True
            and isinstance(old[field], dict)
            and old[field].get("filterable") is False
        ]

    def _stored_strings_fit(self, db, name, body):
        """The state of the namespace if its strings are short enough for the filters a write enables.

        It reads every document before the write lock is taken, and the write need not check
        documents of the same state again. None if there is nothing to check, or if the write has to
        find out itself what is wrong.
        """
        settings = body.get("schema") if isinstance(body, dict) else None
        if not isinstance(settings, dict) or not any(
            isinstance(spec, dict) and spec.get("filterable") is True for spec in settings.values()
        ):
            return None
        try:
            info = self.info(db, name, optional=True)
            merged = self.merged_schema(info, body)
            stamp = index_meta.state_stamp(db, name)
            if stamp and (tightened := self._tightened(merged.old, merged.schema)):
                self._check_strings(db, name, tightened)
                return stamp
        except (ValueError, KeyUnavailable):
            pass
        return None

    def _check_strings(self, db, name, fields, replaced=()):
        """Raise ValueError if a string of `fields` is too long in a document not among the `replaced`."""
        info = self.info(db, name)
        vectors = tuple(unread_vectors({}, info["wanted_schema"]).values())
        codec = Codec(read_layout(db, name), self.keys)
        sql = "SELECT key,body FROM docs JOIN payloads USING(pid) WHERE name=?"
        for key, body in checked(db.execute(sql, (name,))):
            data = bodies.short_text(codec.open(key, body), vectors)
            if len(data) > _FILTERABLE_STRING_LIMIT:
                row = json.loads(data)
                if row["id"] not in replaced:
                    validate_filterable_strings(row, fields)

    @staticmethod
    def _save_namespace(db, name, schema, metric, data_changed):
        """Create or update the namespace row; last_write_at moves only when documents changed."""
        stamp = now()
        db.execute(
            """INSERT INTO namespaces(name,schema_json,metric,created,updated,last_write_at)
            VALUES(?,?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET
                schema_json=excluded.schema_json,metric=excluded.metric,updated=excluded.updated,
                last_write_at=coalesce(excluded.last_write_at,namespaces.last_write_at)""",
            (name, json.dumps(schema), metric, stamp, stamp, stamp if data_changed else None),
        )

    def _check_request(self, db, name, body):
        """The namespace record (None when absent) of a request that may write to it."""
        if not isinstance(body, dict):
            raise ValueError("Expected a JSON object")
        if not body or body.keys() - WRITE_FIELDS:
            raise ValueError(
                f"Empty request or unsupported write fields: {sorted(body.keys() - WRITE_FIELDS)}"
            )
        create = body.get("create_namespace")
        if "create_namespace" in body and type(create) is not bool:
            raise ValueError("create_namespace must be boolean")
        if "disable_backpressure" in body and type(body["disable_backpressure"]) is not bool:
            raise ValueError("disable_backpressure must be a boolean")
        info = self.info(db, name, optional=create is not False)
        if info and info["read_only"]:
            raise ValueError("💔 Writes not permitted. This namespace is read-only.")
        if info and not body.keys() & COPY_FIELDS:
            if changed := self._changed_layout(db, name, body):
                raise ValueError(
                    f"Cannot change the {changed} of an existing namespace: "
                    "set it on creation or copy into a new namespace"
                )
        return info

    def _changed_layout(self, db, name, body):
        """Which of `sharding` and `encryption` a write sets to another value than an existing namespace has.

        For the customer-managed key that it has, the key at hand is checked against the namespace;
        raises KeyUnavailable if it is missing or wrong.
        """
        if not body.keys() & {"sharding", "encryption"}:
            return None
        layout = read_layout(db, name)
        if "sharding" in body:
            options = body["sharding"]
            if (
                not isinstance(options, dict)
                or options != {"num_shards": layout.shards}
                or type(options["num_shards"]) is not int
            ):
                return "sharding"
        if "encryption" in body:
            if body["encryption"] != layout.encryption:
                return "encryption"
            Codec(layout, self.keys)
        return None

    def write(self, db, name, body, *, prepared=None, snapshot=None, fitting=None):
        """Apply one write request inside the caller's write transaction; return the write response.

        With the Snapshot of an earlier read, its plan is stored as it is if the namespace has not
        changed since; otherwise the request is applied to the rows that the filters found then.
        `fitting` is what _stored_strings_fit returned.
        """
        info = self._check_request(db, name, body)
        if body.keys() & COPY_FIELDS:
            return self.copy(db, name, body)
        window = self.window(db, name, body)
        stamp = index_meta.state_stamp(db, name) if snapshot or fitting else None
        if snapshot and snapshot.stamp == stamp:
            plan = snapshot.plan
        else:
            merged = self.merged_schema(info, body)
            rows = self._rows(db, name, info, merged, body, snapshot)
            selection = snapshot.selection if snapshot and info else None
            fits = fitting is not None and fitting == stamp
            plan, _ = self._plan(db, name, info, merged, rows, body, prepared, fits, selection)
        self._persist(db, name, body, plan)
        if self.byte_limit:
            started, used = window
            db.execute(
                "INSERT OR REPLACE INTO write_windows VALUES(?,?,?)",
                (name, started, used + (prepared and prepared.size or len(encode(body)))),
            )
        return plan.response

    def _rows(self, db, name, info, merged, body, snapshot):
        """The stored rows as a write under the lock reads them; {} when it needs none."""
        dropped = info and self._discarded(db, name, merged, body)
        needs_rows = dropped or any(
            k.startswith(("patch_", "delete")) or k == "upsert_condition" for k in body
        )
        if not info or not needs_rows:
            return {}
        codec = Codec(read_layout(db, name), self.keys)
        if snapshot and not dropped:
            return FilterRows(db, name, codec, body, merged.schema)
        return Rows(db, name, codec)

    def _plan(self, db, name, info, merged, rows, body, prepared, fits=False, selection=None):
        """(Plan, ids selected by each filter operation) of a request; nothing is stored.

        `fits` says that the stored strings fit the filters that the request enables.
        """
        old, previous, metric, schema = merged
        if prepared and prepared.signature not in (None, embed_signature(schema)):
            raise Stale
        dropped = self._discarded(db, name, merged, body)
        lost = self._holders(rows, old.keys() - schema.keys()) if dropped and info else set()
        changed = self._without_dropped(rows, dropped) if dropped and info else {}
        embedded = prepared.stats if prepared else None
        upserts, deletes, response, schema, selected = apply(
            rows, body, schema, metric, embedded=embedded, selection=selection
        )
        if info and vector_columns(schema) != vector_columns(old):
            raise ValueError("Vector attributes must be configured at namespace creation")
        if not info and not response.get("rows_upserted"):
            if body.get("create_namespace"):
                if "id" not in schema:
                    raise ValueError("Empty namespace requires an id type")
            else:
                raise Missing(f"namespace '{name}' was not found")
        if not metric and any(
            s.get("ann") and not (isinstance(s["ann"], dict) and s["ann"].get("distance_metric"))
            for s in schema.values()
        ):
            raise ValueError("Vector writes require distance_metric")
        if not fits and (tightened := self._tightened(old, schema)):
            self._check_strings(db, name, tightened, {row["id"] for row in upserts} | set(deletes))
        held = self._untyped_arrays(db, name) if info else set()
        untyped = held - dropped
        retyped = {field for field in untyped if field in schema and not holds_arrays(schema[field])}
        if retyped:
            stored = Rows(db, name, Codec(read_layout(db, name), self.keys))
            changed.update(self._without_dropped(stored, dropped | retyped))
        changed.update((row["id"], row) for row in upserts)
        untyped = untyped.union(*(row.keys() - schema.keys() for row in upserts)) - schema.keys()
        added = (schema.keys() | untyped) - old.keys() - held
        if added and len(schema) + len(untyped) > MAX_ATTRIBUTES:
            raise ValueError(TOO_MANY_ATTRIBUTES)
        for key in deletes:
            changed.pop(key, None)
        response["rows_affected"] += len(lost.difference(deletes, (row["id"] for row in upserts)))
        before = (old, previous) if info else None
        data_changed = bool(upserts or deletes)
        patched = None if dropped or retyped else patched_attributes(body, schema)
        plan = Plan(
            before,
            schema,
            metric,
            changed,
            deletes,
            response,
            data_changed,
            patched,
            frozenset(untyped),
        )
        return plan, selected

    def _persist(self, db, name, body, plan):
        """Store a plan: the namespace record, the documents and their index."""
        if plan.before is None and builder.is_dropped(db, name):
            raise StillDropped
        if plan.data_changed or plan.before != (plan.schema, plan.metric):
            self._save_namespace(db, name, plan.schema, plan.metric, plan.data_changed)
        if plan.untyped is not None:
            self._save_untyped_arrays(db, name, plan.untyped)
        layout = read_layout(db, name) if plan.before else create_layout(db, name, body, self.keys)
        codec = Codec(layout, self.keys)
        keys = [str(key) for key in (*plan.changed, *plan.deletes)]
        kept = self._kept_binary(db, name, plan)
        encrypted = codec.cipher is not None
        same = None
        if plan.before and not encrypted:
            told = plan.schema, plan.metric, plan.changed, plan.patched
            same = index.repeated_vectors(db, name, *told)
        removed = attributes.delete_keys(db, "docs WHERE name=?", (name,), keys)
        encoders = [self._encoder(plan.schema, binary) for binary in (False, True)]
        rows = (
            (key, encoders[str(key) in kept](row), logical_size(row, plan.schema))
            for key, row in plan.changed.items()
        )
        self.insert_all(db, name, codec, rows)
        write = index.IndexedWrite(
            encrypted,
            plan.before,
            plan.schema,
            plan.metric,
            plan.deletes,
            plan.changed,
            removed,
            plan.patched,
            same,
        )
        index.update(self, db, name, write)
        builder.follow_sparse(self, db, name, write)
        referable = self.body_format == bodies.BINARY_FORMAT and not encrypted
        if plan.patched is not None and referable and bodies.dense(plan.schema):
            keys = [str(key) for key in plan.changed]
            bodies.refer(db, name, bodies.stored_references(db, name, keys))

    def _save_untyped_arrays(self, db, name, fields):
        """Store which attributes without a type may have empty arrays."""
        stored = self._untyped_arrays(db, name)
        for sql, changes in (
            ("DELETE FROM untyped_arrays WHERE name=? AND field=?", stored - fields),
            ("INSERT INTO untyped_arrays VALUES(?,?)", fields - stored),
        ):
            db.executemany(sql, [(name, field) for field in changes])

    def _kept_binary(self, db, name, plan):
        """The keys of patched documents that have to stay in format 2 whatever the setting says.

        The index is not told about their vectors, which did not change, and may refer to them.
        """
        if plan.patched is None or self.body_format == bodies.BINARY_FORMAT or not bodies.marked(db):
            return frozenset()
        return bodies.binary_keys(db, name, map(str, plan.changed))
