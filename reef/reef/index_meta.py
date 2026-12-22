"""Index format, signature and trust: whether a namespace's derived structures may be used."""

import json
import os
import re
from typing import NamedTuple

from . import attributes, text_index
from .schema import type_of

# 4: attribute values longer than attributes.MAX_POSTING_BYTES have no postings.
# 6: the ordered attribute index and namespace_sizes exist. 5 was skipped: every format but the
# current one and UPGRADABLE_FORMAT is rebuilt, and that has to include the one just below.
FORMAT = 6
# Differs from FORMAT only by structures that index.upgrade can add.
UPGRADABLE_FORMAT = 4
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
# Documents and stored body bytes per namespace, which every query billed as a scan reports. The
# triggers fire for every build that writes the database, so a row is exact for as long as it exists.
# The delete trigger runs before the row goes, while its payload still exists.
SIZES_DDL = """
CREATE TABLE IF NOT EXISTS namespace_sizes(
    name TEXT PRIMARY KEY REFERENCES namespaces ON DELETE CASCADE,
    docs INTEGER NOT NULL, bytes INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS size_insert AFTER INSERT ON docs BEGIN
    UPDATE namespace_sizes SET docs=docs+1,bytes=bytes+
        coalesce((SELECT length(body) FROM payloads WHERE pid=new.pid),0) WHERE name=new.name;
END;
CREATE TRIGGER IF NOT EXISTS size_delete BEFORE DELETE ON docs BEGIN
    UPDATE namespace_sizes SET docs=docs-1,bytes=bytes-
        coalesce((SELECT length(body) FROM payloads WHERE pid=old.pid),0) WHERE name=old.name;
END;
"""
TABLES = {"index_meta": "version,docs,signature,identity", "namespace_sizes": "docs,bytes"}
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


def measured_totals(db, name):
    """(documents, stored body bytes) of a namespace, read from every document's record header."""
    return db.execute(
        "SELECT count(*),coalesce(sum(length(body)),0) FROM docs JOIN payloads USING(pid) WHERE name=?",
        (name,),
    ).fetchone()


def track_size(db, name):
    """Measure the namespace once; from then on the triggers keep its row up to date."""
    db.execute(
        "INSERT OR REPLACE INTO namespace_sizes(name,docs,bytes) VALUES(?,?,?)",
        (name, *measured_totals(db, name)),
    )


def valid(db, info, version=FORMAT):
    """Whether the namespace's index is complete and current in format `version`.

    Queries may only trust the current format.
    """
    meta = read_meta(db, info["name"])
    return (
        meta is not None
        and meta.version == version
        and meta.signature == signature(info["schema"], info["metric"])
        # Document changes that no index update accounted for, e.g. a write by an older build.
        and meta.changes == 0
    )
