"""Index format, signature and trust: whether a namespace's derived structures may be used.

Every format but FORMAT and those in UPGRADABLE is rebuilt. Formats 5 and 7 are unused. In format 4,
values longer than attributes.MAX_POSTING_BYTES have no postings; format 6 adds the ordered index of
numbers and datetimes and namespace_sizes; format 8 adds texts and arrays to the ordered index.
Format 9 keeps in `attrs` only what the ordered index lacks (see attributes.posted).

The size triggers fire for every build that writes the database, so a row is exact for as long as it
exists, and its `rev` never goes back meanwhile. TABLES omits namespace_sizes, which describes the
documents and not the index.

`docs.logical` is the logical_size of a document. It is null where an older release stored the
document, until builder.measure_documents fills it in; bodies.LOGICAL then takes the length of the
JSON text. `namespace_sizes.logical` is the sum of bodies.LOGICAL. `bytes` is that of bodies.SIZE,
for older releases.
"""

import json
import os
import re
import sqlite3
from typing import NamedTuple

from . import attributes, bodies, grams, text_index
from .layout import read_layout
from .schema import type_of
from .text import revised

FORMAT = 9
UPGRADABLE_FORMAT = 4
NUMERIC_FORMAT = 6
DOUBLED_FORMAT = 8
UPGRADABLE = (UPGRADABLE_FORMAT, NUMERIC_FORMAT, DOUBLED_FORMAT)
BUILDING = -1
SEAL_BYTES = 28
DDL = """
CREATE TABLE IF NOT EXISTS index_meta(
    name TEXT PRIMARY KEY REFERENCES namespaces ON DELETE CASCADE,
    version INTEGER NOT NULL, docs INTEGER NOT NULL, signature TEXT NOT NULL,
    changes INTEGER NOT NULL DEFAULT 0, identity BLOB NOT NULL
);
"""
FIELD_SETS_DDL = """
CREATE TABLE IF NOT EXISTS field_sets(
    name TEXT REFERENCES namespaces ON DELETE CASCADE,
    kind TEXT NOT NULL, stored TEXT NOT NULL, field TEXT NOT NULL, config TEXT,
    state TEXT NOT NULL, cursor TEXT, target BLOB NOT NULL,
    PRIMARY KEY(name, kind, stored)
) WITHOUT ROWID;
"""
TEXT_RULES = "text_rules"
TEXT, FILTERS, GRAMS = "text", "filters", "grams"
SERVING, BUILDING_SET, LEAVING = "serving", "building", "leaving"
TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS index_insert AFTER INSERT ON docs BEGIN
    UPDATE index_meta SET changes=changes+1 WHERE name=new.name;
END;
CREATE TRIGGER IF NOT EXISTS index_delete AFTER DELETE ON docs BEGIN
    UPDATE index_meta SET changes=changes+1 WHERE name=old.name;
END;
"""
_NEW, _OLD = bodies.LOGICAL.replace("docs.", "new."), bodies.LOGICAL.replace("docs.", "old.")
SIZE_TRIGGERS = f"""
CREATE TRIGGER IF NOT EXISTS size_insert AFTER INSERT ON docs BEGIN
    UPDATE namespace_sizes SET rev=rev+1,docs=docs+1,bytes=bytes+
        coalesce((SELECT {bodies.SIZE} FROM payloads WHERE pid=new.pid),0),
        logical=logical+{_NEW} WHERE name=new.name;
END;
CREATE TRIGGER IF NOT EXISTS size_delete BEFORE DELETE ON docs BEGIN
    UPDATE namespace_sizes SET rev=rev+1,docs=docs-1,bytes=bytes-
        coalesce((SELECT {bodies.SIZE} FROM payloads WHERE pid=old.pid),0),
        logical=logical-{_OLD} WHERE name=old.name;
END;
CREATE TRIGGER IF NOT EXISTS size_measured AFTER UPDATE OF logical ON docs BEGIN
    UPDATE namespace_sizes SET logical=logical+{_NEW}-{_OLD} WHERE name=new.name;
END;
CREATE TRIGGER IF NOT EXISTS size_begun AFTER INSERT ON namespace_sizes WHEN new.logical IS NULL BEGIN
    UPDATE namespace_sizes SET logical=
        (SELECT coalesce(sum({bodies.LOGICAL}),0) FROM docs WHERE name=new.name) WHERE name=new.name;
END;
"""
SIZE_TRIGGER_NAMES = re.findall(r"IF NOT EXISTS (\w+)", SIZE_TRIGGERS)
SIZES_DDL = (
    """
CREATE TABLE IF NOT EXISTS namespace_sizes(
    name TEXT PRIMARY KEY REFERENCES namespaces ON DELETE CASCADE,
    docs INTEGER NOT NULL, bytes INTEGER NOT NULL, rev INTEGER NOT NULL DEFAULT 0, logical INTEGER
);
"""
    + SIZE_TRIGGERS
)
TABLES = {"index_meta": "version,docs,signature,identity"}
DENSE = re.compile(r"(\[\])?\[(\d+)\](?:f16|f32|i8)")


class IndexMeta(NamedTuple):
    """One index_meta row: format version, indexed document count, signature, unaccounted changes."""

    version: int
    docs: int
    signature: str
    changes: int


class FieldSet(NamedTuple):
    """One field_sets row.

    In the table, a complete set stored under the name of its attribute has no row, and a building
    set without a `cursor` may still have rows of an earlier set to delete. A row with another
    `target` than the identity of the index is void.
    """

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

    A change of it that no index update made requires a rebuild. The limit on posted values is part
    of it, because it decides which postings exist, and so are the rules that make the words of some
    attributes. An older release does not know those, so it builds the index again.
    """
    described = {
        "vectors": columns(schema, metric),
        "attrs": attributes.fields(schema),
        "attr_max_bytes": attributes.MAX_POSTING_BYTES,
        "text": text_index.fields(schema),
    }
    if stored := text_index.stored_names(schema):
        described["stored"] = stored
    if rules := text_index.rules(schema):
        described[TEXT_RULES] = rules
    if trigrams := grams.fields(schema):
        described["grams"] = trigrams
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
        return []
    return [
        FieldSet(kind, stored, field, config and json.loads(config), state, cursor)
        for kind, stored, field, config, state, cursor in rows
    ]


def effective(schema, sets):
    """The schema that queries follow until the FieldSets are built, given the one clients asked for.

    An attribute whose full-text options changed keeps the ones its complete set was built with. The
    other attributes that wait for a set are marked, so that no planner looks for their entries.
    """
    found = dict(schema)
    serving = {one.field for one in sets if one.kind == TEXT and one.state == SERVING}
    for one in sets:
        if one.state == LEAVING or one.field not in schema:
            continue
        marks = {}
        if one.kind == TEXT and one.state == BUILDING_SET and revised(one.config):
            marks[text_index.REVISED] = True
        if one.state == SERVING:
            marks["full_text_search"] = one.config
            if one.stored != one.field:
                marks[text_index.STORED] = one.stored
        elif one.kind == FILTERS:
            marks[attributes.UNBUILT] = True
        elif one.kind == GRAMS:
            marks[grams.UNBUILT] = True
        elif one.field not in serving:
            marks[text_index.UNBUILT] = True
        spec = found[one.field]
        found[one.field] = {**(spec if isinstance(spec, dict) else {"type": spec}), **marks}
    return found


def posted_in(version):
    """The function that tells which attributes of a schema have postings in `attrs` in a format.

    Before DOUBLED_FORMAT the ordered index was not complete, so queries read all of them there.
    """
    return attributes.posted if version in (FORMAT, DOUBLED_FORMAT) else attributes.fields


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


def logical_totals(db, name):
    """(documents, their logical bytes) of a namespace, without transferring payloads into Python.

    An indexed namespace has a row that triggers keep exact; others are measured. What sealing adds
    to a document is part of bodies.LOGICAL only where docs.logical is null.
    """
    tracked = db.execute("SELECT docs,logical FROM namespace_sizes WHERE name=?", (name,)).fetchone()
    if tracked and tracked[1] is not None:
        return tuple(tracked)
    count, size, unmeasured = db.execute(
        f"""SELECT count(*),coalesce(sum({bodies.LOGICAL}),0),count(*)-count(logical) FROM docs
        WHERE name=?""",
        (name,),
    ).fetchone()
    return count, size - (SEAL_BYTES * unmeasured if read_layout(db, name).encrypted else 0)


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


def install_sizes(db):
    """Add the columns of namespace_sizes and docs.logical, and the triggers that keep them.

    A database without them has the text length of every document in `bytes`, which is what
    bodies.LOGICAL is until a document is measured.
    """
    revised = add_column(db, "namespace_sizes", "rev", "INTEGER NOT NULL DEFAULT 0")
    unmeasured = add_column(db, "docs", "logical", "INTEGER")
    if tracked := add_column(db, "namespace_sizes", "logical", "INTEGER"):
        summed = f"(SELECT coalesce(sum({bodies.LOGICAL}),0) FROM docs WHERE name=namespace_sizes.name)"
        db.execute(f"UPDATE namespace_sizes SET logical={'bytes' if unmeasured else summed}")
    if revised or unmeasured or tracked:
        for name in SIZE_TRIGGER_NAMES:
            db.execute(f"DROP TRIGGER IF EXISTS {name}")
        for statement in SIZE_TRIGGERS.split("END;")[:-1]:
            db.execute(statement + "END")
    db.execute("CREATE INDEX IF NOT EXISTS unmeasured ON docs(name,key) WHERE logical IS NULL")


def view_sizes(db):
    """Let statements name the logical sizes on a read-only connection to a database that lacks them."""
    for table in ("docs", "namespace_sizes"):
        found = [row[1] for row in db.execute(f"PRAGMA table_info({table})")]
        if found and "logical" not in found:
            db.execute(
                f"CREATE TEMP VIEW {table} AS SELECT {','.join(found)},NULL AS logical FROM main.{table}"
            )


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


def valid(db, info, *versions):
    """Whether the namespace's index is complete and current in FORMAT, or in one of `versions`."""
    meta = read_meta(db, info["name"])
    return (
        meta is not None
        and meta.version in (versions or (FORMAT,))
        and meta.signature == signature(info["schema"], info["metric"])
        and meta.changes == 0
    )
