"""Index format, signature and trust: whether a namespace's derived structures may be used."""

import json
import os
import re
from typing import NamedTuple

from . import attributes, text_index
from .schema import type_of

# 4: attribute values longer than attributes.MAX_POSTING_BYTES have no postings.
FORMAT = 4
DDL = """
CREATE TABLE IF NOT EXISTS index_meta(
    name TEXT PRIMARY KEY REFERENCES namespaces ON DELETE CASCADE,
    version INTEGER NOT NULL, docs INTEGER NOT NULL, signature TEXT NOT NULL,
    changes INTEGER NOT NULL DEFAULT 0, identity BLOB NOT NULL
);
"""
# Count document changes made by any build, so writes that skipped index maintenance are detected.
TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS index_insert AFTER INSERT ON docs BEGIN
    UPDATE index_meta SET changes=changes+1 WHERE name=new.name;
END;
CREATE TRIGGER IF NOT EXISTS index_delete AFTER DELETE ON docs BEGIN
    UPDATE index_meta SET changes=changes+1 WHERE name=old.name;
END;
"""
TABLES = {"index_meta": "version,docs,signature,identity"}
DENSE = re.compile(r"(\[\])?\[(\d+)\](?:f16|f32|i8)")


class IndexMeta(NamedTuple):
    """One index_meta row: format version, indexed document count, signature, unaccounted changes."""

    version: int
    docs: int
    signature: str
    changes: int


class Column(NamedTuple):
    """An indexed vector column: its declared type, dimensions and effective distance metric."""

    kind: str
    dims: int
    metric: str


def enabled():
    """Whether the derived index is in use (REEF_INDEX is not 0)."""
    return os.getenv("REEF_INDEX", "1") != "0"


def columns(schema, metric):
    """Indexed columns: dense single-vector attributes ranked by cosine or euclidean distance."""
    found = {}
    for name, field in schema.items():
        kind = type_of(field)
        dense = isinstance(kind, str) and DENSE.fullmatch(kind)
        if not dense or dense.group(1):
            continue
        ann = field.get("ann") if isinstance(field, dict) else None
        effective = metric or "cosine_distance"
        if isinstance(ann, dict):
            effective = ann.get("distance_metric", effective)
        if effective in ("cosine_distance", "euclidean_squared"):
            found[name] = Column(kind, int(dense.group(2)), effective)
    return found


def signature(schema, metric):
    """Canonical description of everything the index covers; any change requires a rebuild."""
    return json.dumps(
        {
            "vectors": columns(schema, metric),
            "attrs": attributes.fields(schema),
            # Changing the limit changes which postings exist, so the index must be rebuilt.
            "attr_max_bytes": attributes.MAX_POSTING_BYTES,
            "text": text_index.fields(schema),
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def read_meta(db, name):
    """The namespace's IndexMeta, or None when it has no index."""
    row = db.execute(
        "SELECT version,docs,signature,changes FROM index_meta WHERE name=?", (name,)
    ).fetchone()
    return IndexMeta(*row) if row else None


def valid(db, info):
    """Whether the namespace's index is complete, current and trusted for queries."""
    meta = read_meta(db, info["name"])
    return (
        meta is not None
        and meta.version == FORMAT
        and meta.signature == signature(info["schema"], info["metric"])
        # Document changes that no index update accounted for, e.g. a write by an older build.
        and meta.changes == 0
    )
