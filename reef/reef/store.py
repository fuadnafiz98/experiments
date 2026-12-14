"""One SQLite transaction per snapshot or mutation. Branches share immutable payloads."""

import json
import os
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .layout import Codec, create_layout, load_keys, read_layout, shard
from .schema import is_vector_type, merge_schema, type_of
from .writes import apply, logical_size

DDL = """
CREATE TABLE IF NOT EXISTS namespaces(
    name TEXT PRIMARY KEY, schema_json TEXT NOT NULL, metric TEXT,
    created TEXT NOT NULL, updated TEXT NOT NULL, read_only INTEGER NOT NULL DEFAULT 0,
    last_write_at TEXT
);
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
    token TEXT PRIMARY KEY REFERENCES operations ON DELETE CASCADE, body BLOB NOT NULL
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


class Backpressure(Exception):
    def __init__(self, wait):
        self.wait = wait


class Missing(ValueError):
    pass


def now():
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def encode(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def check_name(name):
    if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", name):
        raise ValueError("Invalid namespace name")


def normalize_copy(body):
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
    return {name for name, field in schema.items() if is_vector_type(type_of(field))}


class Store:
    def __init__(self, path, *, clock=time.time):
        self.keys = load_keys()
        self.clock = clock
        self.byte_limit = int(os.getenv("REEF_WRITE_BYTES_PER_SECOND", "0"))
        if self.byte_limit < 0:
            raise ValueError("Invalid write byte limit")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(DDL)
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

    @contextmanager
    def transaction(self, write=False):
        with closing(sqlite3.connect(self.path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db

    @staticmethod
    def info(db, name, optional=False):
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
        codec = Codec(read_layout(db, name), self.keys)
        sql = "SELECT key,body FROM docs JOIN payloads USING(pid) WHERE name=?"
        args = (name,)
        if partition is not None:
            sql += " AND shard=?"
            args += (partition,)
        for key, body in db.execute(sql, args):
            data = codec.open(key, body)
            yield json.loads(data), len(data)

    def documents(self, db, name):
        return (row for row, _ in self.scan(db, name))

    @staticmethod
    def insert(db, name, codec, key, raw):
        pid = db.execute("INSERT INTO payloads(body) VALUES(?)", (codec.seal(key, raw),)).lastrowid
        db.execute(
            "INSERT INTO docs(name,key,pid,shard) VALUES(?,?,?,?)",
            (name, str(key), pid, shard(key, codec.count)),
        )

    def snapshot(self, name):
        with self.transaction() as db:
            info = self.info(db, name)
            return info, list(self.documents(db, name))

    def copy(self, db, name, body):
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
        if branching and defaults[1] is not None and defaults[1] != origin[1]:
            raise ValueError("Branch destination encryption must match its source")
        if branching or defaults[1] is None:
            defaults = (defaults[0], *origin[1:])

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
        if branching:
            if origin[0] == destination[0]:
                db.execute(
                    "INSERT INTO docs(name,key,pid,shard) SELECT ?,key,pid,shard FROM docs WHERE name=?",
                    (name, source),
                )
            else:
                db.create_function("reef_shard", 2, shard, deterministic=True)
                db.execute(
                    """INSERT INTO docs(name,key,pid,shard)
                    SELECT ?,key,pid,reef_shard(key,?) FROM docs WHERE name=?""",
                    (name, destination[0], source),
                )
            db.execute(
                """INSERT INTO branches VALUES(?,?,1+coalesce(
                (SELECT depth FROM branches WHERE name=?),0))""",
                (name, source, source),
            )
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
        return {
            "status": "OK",
            "message": "namespace cloned successfully",
            "rows_affected": count,
            "billing": {"billable_logical_bytes_written": size},
        }

    def write(self, db, name, body):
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
        used = 0
        if self.byte_limit:
            started = int(self.clock() * 1000)
            window = db.execute(
                "SELECT started,bytes FROM write_windows WHERE name=?", (name,)
            ).fetchone()
            if window and 0 <= started - window[0] < 1000:
                if window[1] >= self.byte_limit and not body.get("disable_backpressure"):
                    raise Backpressure(max(500, 1000 - (started - window[0])))
                started, used = window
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
        existing_vectors = vector_columns(old)
        if info and vector_columns(schema) != existing_vectors:
            raise ValueError("Vector attributes must be configured at namespace creation")
        if not metric and any(field.get("embed") for field in schema.values()):
            metric = "cosine_distance"
        dropped = old.keys() - schema.keys()
        needs_rows = dropped or any(
            k.startswith(("patch_", "delete")) or k == "upsert_condition" for k in body
        )
        rows = {r["id"]: r for r in self.documents(db, name)} if needs_rows else {}
        changed = {}
        if dropped:
            for key, row in rows.items():
                if row.keys() & dropped:
                    for field in dropped:
                        row.pop(field, None)
                    changed[key] = row
        upserts, deletes, result = apply(rows, body, schema, metric)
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

        data_changed = bool(upserts or deletes)
        if not info or data_changed or schema != old or metric != previous:
            stamp = now()
            db.execute(
                """INSERT INTO namespaces(name,schema_json,metric,created,updated,last_write_at)
                VALUES(?,?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET
                    schema_json=excluded.schema_json,metric=excluded.metric,updated=excluded.updated,
                    last_write_at=coalesce(excluded.last_write_at,namespaces.last_write_at)""",
                (name, json.dumps(schema), metric, stamp, stamp, stamp if data_changed else None),
            )
        layout = read_layout(db, name) if info else create_layout(db, name, body, self.keys)
        codec = Codec(layout, self.keys)
        changed.update((r["id"], r) for r in upserts)
        for key in deletes:
            changed.pop(key, None)
        db.executemany(
            "DELETE FROM docs WHERE name=? AND key=?", ((name, str(key)) for key in [*changed, *deletes])
        )
        for key, row in changed.items():
            self.insert(db, name, codec, key, encode(row))
        if self.byte_limit:
            db.execute(
                "INSERT OR REPLACE INTO write_windows VALUES(?,?,?)",
                (name, started, used + len(encode(body))),
            )
        return result
