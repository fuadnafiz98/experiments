"""One SQLite transaction per snapshot or mutation. Branches share immutable payloads."""

import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .schema import merge_schema
from .writes import apply

DDL = """
CREATE TABLE IF NOT EXISTS namespaces(
    name TEXT PRIMARY KEY, schema_json TEXT NOT NULL, metric TEXT,
    created TEXT NOT NULL, updated TEXT NOT NULL, read_only INTEGER NOT NULL DEFAULT 0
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
CREATE TABLE IF NOT EXISTS operations(
    token TEXT PRIMARY KEY, name TEXT NOT NULL, result BLOB NOT NULL, created INTEGER NOT NULL
);
"""

WRITE_FIELDS = set(
    """
upsert_rows upsert_columns patch_rows patch_columns deletes patch_by_filter
delete_by_filter upsert_condition patch_condition delete_condition
patch_by_filter_allow_partial delete_by_filter_allow_partial return_affected_ids
disable_backpressure schema create_namespace distance_metric
copy_from_namespace branch_from_namespace
""".split()
)


class Missing(ValueError):
    pass


def now():
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def encode(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def check_name(name):
    if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", name):
        raise ValueError("Invalid namespace name")


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(DDL)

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

    @staticmethod
    def documents(db, name):
        for (body,) in db.execute(
            "SELECT body FROM docs JOIN payloads USING(pid) WHERE name=?", (name,)
        ):
            yield json.loads(body)

    def snapshot(self, name):
        with self.transaction() as db:
            info = self.info(db, name)
            return info, list(self.documents(db, name))

    def copy(self, db, name, body):
        keys = set(body) & {"copy_from_namespace", "branch_from_namespace"}
        if len(keys) != 1 or body.keys() - keys - {"disable_backpressure", "create_namespace"}:
            raise ValueError("Copy or branch must be a standalone operation")
        source = body[keys.pop()]
        if isinstance(source, dict):
            if source.keys() != {"source_namespace"}:
                raise ValueError("Only local namespaces can be copied")
            source = source["source_namespace"]
        info = self.info(db, source)
        if source == name or db.execute("SELECT 1 FROM docs WHERE name=?", (name,)).fetchone():
            raise ValueError("Destination namespace must be empty")
        db.execute("DELETE FROM namespaces WHERE name=?", (name,))
        stamp = now()
        db.execute(
            "INSERT INTO namespaces VALUES(?,?,?,?,?,?)",
            (name, json.dumps(info["schema"]), info["metric"], stamp, stamp, info["read_only"]),
        )
        count = db.execute(
            "INSERT INTO docs SELECT ?,key,pid FROM docs WHERE name=?", (name, source)
        ).rowcount
        if "branch_from_namespace" in body:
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
        return {
            "status": "OK",
            "message": "namespace cloned successfully",
            "rows_affected": count,
            "billing": {"billable_logical_bytes_written": 0},
        }

    def write(self, db, name, body):
        if not body or body.keys() - WRITE_FIELDS:
            raise ValueError(
                f"Empty request or unsupported write fields: {sorted(body.keys() - WRITE_FIELDS)}"
            )
        create = body.get("create_namespace")
        if "create_namespace" in body and type(create) is not bool:
            raise ValueError("create_namespace must be boolean")
        info = self.info(db, name, optional=create is not False)
        if info and info["read_only"]:
            raise ValueError("💔 Writes not permitted. This namespace is read-only.")
        if "copy_from_namespace" in body or "branch_from_namespace" in body:
            return self.copy(db, name, body)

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
        if not info and not upserts:
            if create and "id" not in schema:
                raise ValueError("Empty namespace requires an id type")
            if not create:
                raise Missing(f"Namespace {name} not found")
        if not metric and any(
            s.get("ann") and not (isinstance(s["ann"], dict) and s["ann"].get("distance_metric"))
            for s in schema.values()
        ):
            raise ValueError("Vector writes require distance_metric")

        stamp = now()
        db.execute(
            """INSERT INTO namespaces(name,schema_json,metric,created,updated)
                      VALUES(?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET
                      schema_json=excluded.schema_json,metric=excluded.metric,updated=excluded.updated""",
            (name, json.dumps(schema), metric, stamp, stamp),
        )
        changed.update((r["id"], r) for r in upserts)
        for key in deletes:
            changed.pop(key, None)
        db.executemany(
            "DELETE FROM docs WHERE name=? AND key=?", ((name, str(key)) for key in [*changed, *deletes])
        )
        size = 0
        for key, row in changed.items():
            payload = encode(row)
            size += len(payload)
            pid = db.execute("INSERT INTO payloads(body) VALUES(?)", (payload,)).lastrowid
            db.execute("INSERT INTO docs VALUES(?,?,?)", (name, str(key), pid))
        result["billing"] = {"billable_logical_bytes_written": size}
        return result
