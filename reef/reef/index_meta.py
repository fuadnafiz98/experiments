"""Index format, signature and trust: whether a namespace's derived structures may be used."""

import json
import os
import re
import sqlite3
from typing import NamedTuple

from . import attributes, bodies, text_index
from .schema import type_of

# 4: attribute values longer than attributes.MAX_POSTING_BYTES have no postings.
# 6: the ordered attribute index and namespace_sizes exist. 5 was skipped: every format but the
# current one and UPGRADABLE_FORMAT is rebuilt, and that has to include the one just below.
FORMAT = 6
# Differs from FORMAT only by structures that index.upgrade can add.
UPGRADABLE_FORMAT = 4
# In place of the format while builder.py builds an index from nothing: no build of Reef trusts it.
BUILDING = -1
DDL = """
CREATE TABLE IF NOT EXISTS index_meta(
    name TEXT PRIMARY KEY REFERENCES namespaces ON DELETE CASCADE,
    version INTEGER NOT NULL, docs INTEGER NOT NULL, signature TEXT NOT NULL,
    changes INTEGER NOT NULL DEFAULT 0, identity BLOB NOT NULL
);
"""
# Sets of entries of single attributes that a schema change set in motion: the full-text entries of an
# attribute (postings, text_lengths, text_totals) or the entries for its filters (attrs, ordered). A
# set that is complete and stored under the name of its attribute has no row.
#
# `stored` is the value of the column `field` in those tables. `config` is the full-text configuration
# of the set. A building set has the documents up to `cursor`, the key of the last one; without a
# cursor, rows of an earlier set may still have to be deleted. `target` is the identity of the index:
# with another one the row is void, left behind by a release that does not know this table.
FIELD_SETS_DDL = """
CREATE TABLE IF NOT EXISTS field_sets(
    name TEXT REFERENCES namespaces ON DELETE CASCADE,
    kind TEXT NOT NULL, stored TEXT NOT NULL, field TEXT NOT NULL, config TEXT,
    state TEXT NOT NULL, cursor TEXT, target BLOB NOT NULL,
    PRIMARY KEY(name, kind, stored)
) WITHOUT ROWID;
"""
# Kinds of sets.
TEXT, FILTERS = "text", "filters"
# States of a set: queries use it, documents are being added to it, its rows are being deleted.
SERVING, BUILDING_SET, LEAVING = "serving", "building", "leaving"
# Count document changes made by any build, so writes that skipped index maintenance are detected.
TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS index_insert AFTER INSERT ON docs BEGIN
    UPDATE index_meta SET changes=changes+1 WHERE name=new.name;
END;
CREATE TRIGGER IF NOT EXISTS index_delete AFTER DELETE ON docs BEGIN
    UPDATE index_meta SET changes=changes+1 WHERE name=old.name;
END;
"""
# Documents and their bytes (bodies.SIZE) per namespace, which every query billed as a scan reports. The
# triggers fire for every build that writes the database, so a row is exact for as long as it exists.
# The delete trigger runs before the row goes, while its payload still exists. `rev` grows with every
# stored or deleted document and never goes back while the row exists; see state_stamp.
SIZE_TRIGGERS = f"""
CREATE TRIGGER IF NOT EXISTS size_insert AFTER INSERT ON docs BEGIN
    UPDATE namespace_sizes SET rev=rev+1,docs=docs+1,bytes=bytes+
        coalesce((SELECT {bodies.SIZE} FROM payloads WHERE pid=new.pid),0) WHERE name=new.name;
END;
CREATE TRIGGER IF NOT EXISTS size_delete BEFORE DELETE ON docs BEGIN
    UPDATE namespace_sizes SET rev=rev+1,docs=docs-1,bytes=bytes-
        coalesce((SELECT {bodies.SIZE} FROM payloads WHERE pid=old.pid),0) WHERE name=old.name;
END;
"""
SIZES_DDL = (
    """
CREATE TABLE IF NOT EXISTS namespace_sizes(
    name TEXT PRIMARY KEY REFERENCES namespaces ON DELETE CASCADE,
    docs INTEGER NOT NULL, bytes INTEGER NOT NULL, rev INTEGER NOT NULL DEFAULT 0
);
"""
    + SIZE_TRIGGERS
)
# namespace_sizes is not among them: it describes the documents, not the index, and dropping its row
# with an index would start the revision again.
TABLES = {"index_meta": "version,docs,signature,identity"}
DENSE = re.compile(r"(\[\])?\[(\d+)\](?:f16|f32|i8)")


class IndexMeta(NamedTuple):
    """One index_meta row: format version, indexed document count, signature, unaccounted changes."""

    version: int
    docs: int
    signature: str
    changes: int


class FieldSet(NamedTuple):
    """One field_sets row."""

    kind: str
    stored: str
    field: str
    config: dict | bool | None
    state: str
    cursor: str | None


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
    """Canonical description of everything the index covers, given the effective schema.

    Any change that no index update made requires a rebuild.
    """
    described = {
        "vectors": columns(schema, metric),
        "attrs": attributes.fields(schema),
        # Changing the limit changes which postings exist, so the index must be rebuilt.
        "attr_max_bytes": attributes.MAX_POSTING_BYTES,
        "text": text_index.fields(schema),
    }
    # Unknown to the releases before field_sets, which therefore do not trust such an index.
    if stored := text_index.stored_names(schema):
        described["stored"] = stored
    if unbuilt := sorted(name for name, spec in schema.items() if _unbuilt(spec)):
        described["unbuilt"] = unbuilt
    return json.dumps(described, sort_keys=True, separators=(",", ":"))


def _unbuilt(spec):
    return isinstance(spec, dict) and (attributes.UNBUILT in spec or text_index.UNBUILT in spec)


def field_sets(db, name):
    """The FieldSets of the namespace's present index."""
    try:
        rows = db.execute(
            """SELECT kind,stored,field,config,state,cursor FROM field_sets JOIN index_meta USING(name)
            WHERE name=? AND target=identity""",
            (name,),
        ).fetchall()
    except sqlite3.OperationalError as error:
        if "no such table" not in str(error):
            raise
        return []  # Written by an older release and opened read-only.
    return [
        FieldSet(kind, stored, field, config and json.loads(config), state, cursor)
        for kind, stored, field, config, state, cursor in rows
    ]


def effective(schema, sets):
    """The schema that queries follow until the FieldSets are built, given the one clients asked for.

    An attribute whose full-text options changed keeps the ones its complete set was built with. The
    other attributes that wait for a set are marked, so that no planner looks for their entries:
    attributes.fields, ordered.fields and text_index.fields leave them out.
    """
    found = dict(schema)
    serving = {one.field for one in sets if one.kind == TEXT and one.state == SERVING}
    for one in sets:
        if one.state == LEAVING or one.field not in schema:
            continue
        marks = {}
        if one.state == SERVING:
            marks["full_text_search"] = one.config
            if one.stored != one.field:
                marks[text_index.STORED] = one.stored
        elif one.kind == FILTERS:
            marks[attributes.UNBUILT] = True
        elif one.field not in serving:
            marks[text_index.UNBUILT] = True
        spec = found[one.field]
        found[one.field] = {**(spec if isinstance(spec, dict) else {"type": spec}), **marks}
    return found


def read_meta(db, name):
    """The namespace's IndexMeta, or None when it has no index."""
    row = db.execute(
        "SELECT version,docs,signature,changes FROM index_meta WHERE name=?", (name,)
    ).fetchone()
    return IndexMeta(*row) if row else None


def measured_totals(db, name):
    """(documents, their bytes as bodies.SIZE counts them) of a namespace."""
    return db.execute(
        f"""SELECT count(*),coalesce(sum({bodies.SIZE}),0) FROM docs JOIN payloads USING(pid)
        WHERE name=?""",
        (name,),
    ).fetchone()


def track_size(db, name, totals=None):
    """Measure the namespace once, unless its `totals` are known; the triggers then keep its row exact."""
    db.execute(
        """INSERT INTO namespace_sizes(name,docs,bytes) VALUES(?,?,?) ON CONFLICT(name)
        DO UPDATE SET docs=excluded.docs,bytes=excluded.bytes,rev=rev+1""",
        (name, *(totals or measured_totals(db, name))),
    )


def add_column(db, table, column, declaration):
    """Add a column to a table of an older database; return whether it was missing."""
    if column in {row[1] for row in db.execute(f"PRAGMA table_info({table})")}:
        return False
    db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
    return True


def install_revision(db):
    """Give a database written before namespace_sizes.rev the column and the triggers that count it."""
    if add_column(db, "namespace_sizes", "rev", "INTEGER NOT NULL DEFAULT 0"):
        db.execute("DROP TRIGGER size_insert")
        db.execute("DROP TRIGGER size_delete")
        for statement in SIZE_TRIGGERS.split("END;")[:-1]:
            db.execute(statement + "END")


def state_stamp(db, name):
    """What changes whenever the documents or the schema of a namespace do, or None if unknown.

    The revision counts document changes. The lifetime tells a namespace from one deleted under the
    same name, and the index identity covers builds that start the revision again when they rebuild.
    Encrypted namespaces, and those never indexed, have no revision.
    """
    row = db.execute(
        """SELECT generation,identity,rev,schema_json,metric FROM namespaces
        JOIN namespace_sizes USING(name) JOIN namespace_lifetimes USING(name)
        LEFT JOIN index_meta USING(name) WHERE name=?""",
        (name,),
    ).fetchone()
    return row and tuple(row)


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
