"""One SQLite transaction per snapshot or mutation. Branches share immutable payloads."""

import fcntl
import json
import logging
import os
import re
import sqlite3
import time
import weakref
from collections import namedtuple
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import NamedTuple

from . import index, metrics
from .admission import QueryGate, QueryLimit, slots
from .config import env_int
from .deadline import checked, query_deadline
from .layout import Codec, create_layout, load_keys, read_layout, shard
from .models import Stale, auto_embed, embed_sources
from .schema import is_vector_type, merge_schema, type_of, validate_filterable_strings
from .writes import UPSERT_FIELDS, _documents, apply, logical_size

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
CREATE TABLE IF NOT EXISTS payloads(
    pid INTEGER PRIMARY KEY, body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS docs(
    name TEXT REFERENCES namespaces ON DELETE CASCADE,
    key TEXT NOT NULL, pid INTEGER NOT NULL REFERENCES payloads,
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


logger = logging.getLogger(__name__)
# How long any connection waits for the SQLite write lock before reporting the database busy.
BUSY_TIMEOUT_SECONDS = 15
# Write backpressure: bytes are counted per window of this length; a throttled writer is told
# to retry after the rest of the window, but never sooner than the minimum.
BACKPRESSURE_WINDOW_MS = 1000
MIN_RETRY_AFTER_MS = 500
# Attempts at a write whose embedding schema changed while providers were called.
EMBEDDING_WRITE_ATTEMPTS = 3
# Longest time a WAL checkpoint holds off new writers while waiting for readers to finish.
WAL_CHECKPOINT_WAIT_SECONDS = 0.1
# Pause before retrying a WAL checkpoint that readers kept from completing.
WAL_CHECKPOINT_RETRY_SECONDS = 1.0
# How long the shutdown checkpoint waits for other connections to finish.
FINAL_CHECKPOINT_TIMEOUT_SECONDS = 2.0


# PRAGMA auto_vacuum value of new databases: deleted pages can be returned with incremental_vacuum.
AUTO_VACUUM_INCREMENTAL = 2


def is_full(exc):
    """Whether a SQLite error means the database or its disk is full (SQLITE_FULL)."""
    return getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL


# Lock files this process holds, by resolved database path: [open file, number of stores].
_claimed = {}
_claim_lock = Lock()


class DatabaseInUse(RuntimeError):
    """Another process already serves this database file."""


def claim_database(owner, path):
    """Take the advisory `<db>.lock` file so a second server process on the database fails fast.

    Several stores in one process (tests, app factories) share the claim; the lock is released
    when the last owning store is garbage collected.
    """
    resolved = Path(path).resolve()
    with _claim_lock:
        if resolved not in _claimed:
            handle = open(f"{resolved}.lock", "a+")  # noqa: SIM115 - closed by _release_database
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


class Missing(ValueError):
    """The namespace does not exist (HTTP 404)."""


class MergedSchema(NamedTuple):
    """A write's schema change: stored schema and metric before it, and the merged result."""

    old: dict
    previous: str | None
    metric: str | None
    schema: dict


class _Connection(sqlite3.Connection):
    """Connection carrying `index_work`: namespaces whose index needs post-commit maintenance."""


def now():
    """Current UTC time as an ISO 8601 string ending in Z."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def encode(value):
    """Compact UTF-8 JSON bytes; NaN and infinity are rejected."""
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def check_name(name):
    """Raise ValueError unless `name` is a valid namespace name."""
    if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", name):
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


def embed_signature(schema):
    """Canonical description of the schema's embedding sources."""
    return json.dumps(sorted(embed_sources(schema)), sort_keys=True)


# Embedding sources the vectors were computed for, their stats, and the original request size.
Prepared = namedtuple("Prepared", "signature stats size")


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
            key = str(row_id)
            found = self.db.execute(
                "SELECT body FROM docs JOIN payloads USING(pid) WHERE name=? AND key=?",
                (self.name, key),
            ).fetchone()
            row = found and json.loads(self.codec.open(key, found[0]))
            # Keys are str(id), but a dict keyed by id never matched 1 to a stored "1".
            self.fetched[row_id] = row if row and row["id"] == row_id else None
        row = self.fetched[row_id]
        return default if row is None else row

    def __contains__(self, row_id):
        return self.get(row_id) is not None

    def scan(self):
        """Every stored row by id, decoded once."""
        if self.scanned is None:
            self.scanned = {}
            sql = "SELECT key,body FROM docs JOIN payloads USING(pid) WHERE name=?"
            for key, body in self.db.execute(sql, (self.name,)):
                row = json.loads(self.codec.open(key, body))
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

    def loaded(self):
        """Rows read so far, without triggering a scan."""
        if self.scanned is not None:
            return self.scanned.values()
        return [row for row in self.fetched.values() if row is not None]


class Store:
    """One SQLite database: namespaces, documents, derived index and operations."""

    def __init__(self, path, *, clock=time.time, read_only=False, exclusive=False):
        """Open the database; a read_only store never creates, migrates or writes it.

        An exclusive store (the server) first takes the per-database process lock.
        """
        self.read_only = read_only
        self.keys = load_keys()
        self.query_gate = QueryGate()
        self.query_limit = QueryLimit.from_env()
        self.clock = clock
        self.byte_limit = env_int("REEF_WRITE_BYTES_PER_SECOND", 0)
        self.wal_limit = env_int("REEF_WAL_CHECKPOINT_BYTES", 64 * 1024 * 1024)
        self._checkpoint_lock = Lock()
        self._next_checkpoint = 0.0
        # Set when a write failed with SQLITE_FULL; cleared by the next committed write.
        self.full = False
        self.path = Path(path)
        if read_only:
            if not self.path.is_file():
                raise FileNotFoundError(f"Database file does not exist: {self.path}")
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if exclusive:
            claim_database(self, self.path)
        with closing(sqlite3.connect(self.path, timeout=BUSY_TIMEOUT_SECONDS)) as db:
            if db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] == 0:
                # Only possible before the first table exists; older databases keep their mode.
                db.execute(f"PRAGMA auto_vacuum={AUTO_VACUUM_INCREMENTAL}")
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(DDL)
            index.install(db)
            with db:
                db.execute("BEGIN IMMEDIATE")
                if "shard" not in {row[1] for row in db.execute("PRAGMA table_info(docs)")}:
                    db.execute("ALTER TABLE docs ADD COLUMN shard INTEGER NOT NULL DEFAULT 0")
                db.execute("CREATE INDEX IF NOT EXISTS partitions ON docs(name,shard,key)")
                if "last_write_at" not in {
                    row[1] for row in db.execute("PRAGMA table_info(namespaces)")
                }:
                    db.execute("ALTER TABLE namespaces ADD COLUMN last_write_at TEXT")
                    db.execute(
                        """UPDATE namespaces SET last_write_at=updated
                        WHERE EXISTS (SELECT 1 FROM docs WHERE name=namespaces.name)"""
                    )
                if "lifetimes" not in {row[1] for row in db.execute("PRAGMA table_info(pending)")}:
                    db.execute("ALTER TABLE pending ADD COLUMN lifetimes BLOB")
                # Retain generation rows for deleted names too. This lets a queued
                # operation distinguish continuous absence from a create/delete cycle.
                db.execute("INSERT OR IGNORE INTO namespace_lifetimes SELECT name,1 FROM namespaces")

    @contextmanager
    def transaction(self, write=False):
        """A connection in one read or write transaction; queued index maintenance runs after commit."""
        connection = self._connect(write)
        with closing(connection) as db:
            db.row_factory = sqlite3.Row
            db.index_work = set()
            db.execute("PRAGMA foreign_keys=ON")
            if write and self.wal_limit:
                # A writer that restarts the WAL also truncates the file to this size.
                db.execute(f"PRAGMA journal_size_limit={self.wal_limit}")
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        # A rollback skips this point. Maintenance uses its own connections and cannot
        # change the result of a write whose transaction has already committed.
        if write:
            self.full = False
            self.checkpoint_wal()
        for name in db.index_work:
            metrics.inc("reef_index_maintenance_runs_total")
            index.maintain(self, name)

    def _connect(self, write):
        """New connection for one transaction; read-only stores open the file with mode=ro."""
        if not self.read_only:
            return sqlite3.connect(self.path, timeout=BUSY_TIMEOUT_SECONDS, factory=_Connection)
        if write:
            raise sqlite3.OperationalError("This store was opened read-only")
        uri = self.path.resolve().as_uri() + "?mode=ro"
        return sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT_SECONDS, factory=_Connection)

    def checkpoint_wal(self):
        """Checkpoint and truncate the WAL once it exceeds the limit; never raises.

        Readers holding older snapshots keep the WAL from restarting, so under overlapping
        traffic it would grow without bound. TRUNCATE holds off new writers for at most
        WAL_CHECKPOINT_WAIT_SECONDS while it waits for those readers to finish.
        """
        if not self.wal_limit or time.monotonic() < self._next_checkpoint:
            return
        try:
            size = os.path.getsize(f"{self.path}-wal")
        except OSError:
            return
        if size <= self.wal_limit or not self._checkpoint_lock.acquire(blocking=False):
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
        """The namespace record with its parsed schema; None (if optional) or Missing when absent."""
        check_name(name)
        record = db.execute("SELECT * FROM namespaces WHERE name=?", (name,)).fetchone()
        if record is None:
            if optional:
                return None
            raise Missing(f"Namespace {name} not found")
        info = dict(record)
        info["schema"] = json.loads(info.pop("schema_json"))
        return info

    def scan(self, db, name, partition=None):
        """(row, payload length) for every document, or for one shard partition."""
        codec = Codec(read_layout(db, name), self.keys)
        sql = "SELECT key,body FROM docs JOIN payloads USING(pid) WHERE name=?"
        args = (name,)
        if partition is not None:
            sql += " AND shard=?"
            args += (partition,)
        for key, body in checked(db.execute(sql, args)):
            data = codec.open(key, body)
            yield json.loads(data), len(data)

    def documents(self, db, name):
        """Every decoded document of the namespace."""
        return (row for row, _ in self.scan(db, name))

    @staticmethod
    def insert(db, name, codec, key, raw):
        """Store one sealed payload and its document entry."""
        pid = db.execute("INSERT INTO payloads(body) VALUES(?)", (codec.seal(key, raw),)).lastrowid
        db.execute(
            "INSERT INTO docs(name,key,pid,shard) VALUES(?,?,?,?)",
            (name, str(key), pid, shard(key, codec.count)),
        )

    def snapshot(self, name):
        """(info, documents) read in one transaction."""
        with self.transaction() as db:
            info = self.info(db, name)
            return info, list(self.documents(db, name))

    @contextmanager
    def admit_query(self, name, body, db=None, weight=None):
        """Admit one query: process-wide ticket, per-namespace slots, then an executing slot."""
        with self.query_limit.ticket(), self.query_slot(name, body, db, weight=weight):
            yield

    @contextmanager
    def query_slot(self, name, body, db=None, weight=None):
        """Reserve namespace and execution slots for a query already holding a ticket."""
        deadline = time.monotonic() + self.query_gate.timeout
        if db is None:
            with self.transaction() as snapshot:
                pinned = self._pinned(snapshot, name)
        else:
            pinned = self._pinned(db, name)
        weight = slots(body) if weight is None else weight
        with self.query_gate.admit(name, pinned=pinned, weight=weight):
            with self.query_limit.execute(deadline), query_deadline():
                metrics.inc("reef_queries_admitted_total")
                yield

    @staticmethod
    def _pinned(db, name):
        """Return whether the namespace is served by pinned reader workers."""
        return db.execute("SELECT 1 FROM pins WHERE name=?", (name,)).fetchone() is not None

    def copy(self, db, name, body):
        """Copy or branch a namespace into an empty destination; return the write response."""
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
        if source == name or db.execute("SELECT 1 FROM docs WHERE name=?", (name,)).fetchone():
            raise ValueError("Destination namespace must be empty")
        origin = read_layout(db, source)
        Codec(origin, self.keys)
        defaults = read_layout(db, name, origin)
        if branching and defaults.encrypted and defaults.key_name != origin.key_name:
            raise ValueError("Branch destination encryption must match its source")
        if branching or not defaults.encrypted:
            # Keep the destination's shard count; encryption comes from the source.
            defaults = defaults._replace(key_name=origin.key_name, salt=origin.salt)

        pin = db.execute("SELECT workers FROM pins WHERE name=?", (name,)).fetchone()
        db.execute("DELETE FROM namespaces WHERE name=?", (name,))
        stamp = now()
        has_documents = db.execute("SELECT 1 FROM docs WHERE name=? LIMIT 1", (source,)).fetchone()
        db.execute(
            """INSERT INTO namespaces(name,schema_json,metric,created,updated,read_only,last_write_at)
            VALUES(?,?,?,?,?,?,?)""",
            (
                name,
                json.dumps(info["schema"]),
                info["metric"],
                stamp,
                stamp,
                info["read_only"],
                stamp if has_documents else None,
            ),
        )
        destination = create_layout(db, name, body, self.keys, defaults)
        if pin is not None:
            db.execute("INSERT INTO pins(name,workers) VALUES(?,?)", (name, pin[0]))
        if branching:
            if origin.shards == destination.shards:
                db.execute(
                    "INSERT INTO docs(name,key,pid,shard) SELECT ?,key,pid,shard FROM docs WHERE name=?",
                    (name, source),
                )
            else:
                db.create_function("reef_shard", 2, shard, deterministic=True)
                db.execute(
                    """INSERT INTO docs(name,key,pid,shard)
                    SELECT ?,key,pid,reef_shard(key,?) FROM docs WHERE name=?""",
                    (name, destination.shards, source),
                )
            db.execute(
                """INSERT INTO branches VALUES(?,?,1+coalesce(
                (SELECT depth FROM branches WHERE name=?),0))""",
                (name, source, source),
            )
            index.clone(self, db, source, name)
            return {
                "status": "OK",
                "message": "namespace branch successful",
                "rows_affected": 0,
                "billing": {"billable_logical_bytes_written": 0},
            }
        codec = Codec(destination, self.keys)
        count = size = 0
        for row in self.documents(db, source):
            self.insert(db, name, codec, row["id"], encode(row))
            count += 1
            size += logical_size(row, info["schema"], discounted=True)
        index.clone(self, db, source, name)
        return {
            "status": "OK",
            "message": "namespace cloned successfully",
            "rows_affected": count,
            "billing": {"billable_logical_bytes_written": size},
        }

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
        old = info["schema"] if info else {}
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
            and (info["read_only"] or body.keys() & {"sharding", "encryption"})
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

    def submit(self, name, body):
        """Write one request, calling embedding providers before taking the write lock."""
        for _ in range(EMBEDDING_WRITE_ATTEMPTS):
            with self.transaction() as db:
                plan = self.prepare(db, name, body)
            request, prepared = body, Prepared(None, {}, None)
            if plan:
                docs, schema, signature = plan
                stats = {}
                docs = auto_embed(docs, schema, stats)
                request = {k: v for k, v in body.items() if k not in UPSERT_FIELDS}
                request["upsert_rows"] = docs
                prepared = Prepared(signature, stats, len(encode(body)) if self.byte_limit else None)
            try:
                with self.transaction(write=True) as db:
                    return self.write(db, name, request, prepared=prepared)
            except Stale:
                continue
        # Storage-level contention, like a busy database: 503 tells clients to retry.
        raise sqlite3.OperationalError("Namespace embedding schema kept changing during the write")

    @staticmethod
    def _without_dropped(rows, dropped):
        """Strip attributes removed from the schema from stored rows; return {id: row} of the rows changed."""
        changed = {}
        for key, row in rows.items():
            if row.keys() & dropped:
                for field in dropped:
                    row.pop(field, None)
                changed[key] = row
        return changed

    def _check_tightened_strings(self, db, name, old, schema, upserts, deletes):
        """Validate kept documents against string attributes that this write makes filterable again."""
        tightened = [
            field
            for field in old.keys() & schema.keys()
            if type_of(schema[field]) in {"string", "[]string"}
            and schema[field].get("filterable") is True
            and isinstance(old[field], dict)
            and old[field].get("filterable") is False
        ]
        if tightened:
            replaced = {row["id"] for row in upserts} | set(deletes)
            for row in self.documents(db, name):
                if row["id"] not in replaced:
                    validate_filterable_strings(row, tightened)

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

    def write(self, db, name, body, *, prepared=None):
        """Apply one write request inside the caller's write transaction; return the write response."""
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
        if "copy_from_namespace" in body or "branch_from_namespace" in body:
            return self.copy(db, name, body)

        if info and body.keys() & {"sharding", "encryption"}:
            raise ValueError("Set layout on creation or copy into a new namespace")
        started, used = self.window(db, name, body)
        old, previous, metric, schema = self.merged_schema(info, body)
        if prepared and prepared.signature not in (None, embed_signature(schema)):
            raise Stale
        existing_vectors = vector_columns(old)
        dropped = old.keys() - schema.keys()
        needs_rows = dropped or any(
            k.startswith(("patch_", "delete")) or k == "upsert_condition" for k in body
        )
        rows = Rows(db, name, Codec(read_layout(db, name), self.keys)) if info and needs_rows else {}
        changed = self._without_dropped(rows, dropped) if dropped else {}
        upserts, deletes, result = apply(
            rows, body, schema, metric, embedded=prepared.stats if prepared else None
        )
        if info and vector_columns(schema) != existing_vectors:
            raise ValueError("Vector attributes must be configured at namespace creation")
        if not info and not result.get("rows_upserted"):
            if create and "id" not in schema:
                raise ValueError("Empty namespace requires an id type")
            if not create:
                raise Missing(f"Namespace {name} not found")
        if not metric and any(
            s.get("ann") and not (isinstance(s["ann"], dict) and s["ann"].get("distance_metric"))
            for s in schema.values()
        ):
            raise ValueError("Vector writes require distance_metric")

        self._check_tightened_strings(db, name, old, schema, upserts, deletes)
        data_changed = bool(upserts or deletes)
        if not info or data_changed or schema != old or metric != previous:
            self._save_namespace(db, name, schema, metric, data_changed)
        layout = read_layout(db, name) if info else create_layout(db, name, body, self.keys)
        codec = Codec(layout, self.keys)
        changed.update((r["id"], r) for r in upserts)
        for key in deletes:
            changed.pop(key, None)
        removed = db.executemany(
            "DELETE FROM docs WHERE name=? AND key=?", ((name, str(key)) for key in [*changed, *deletes])
        ).rowcount
        for key, row in changed.items():
            self.insert(db, name, codec, key, encode(row))
        before = (old, previous) if info else None
        encrypted = codec.cipher is not None
        write = index.IndexedWrite(encrypted, before, schema, metric, deletes, changed, removed)
        index.update(self, db, name, write)
        if self.byte_limit:
            db.execute(
                "INSERT OR REPLACE INTO write_windows VALUES(?,?,?)",
                (name, started, used + (prepared and prepared.size or len(encode(body)))),
            )
        return result
