"""Persistent attribute postings and conservative filter candidate selection."""

import json

from .config import env_int
from .deadline import checked
from .filters import candidate_safe, compile_filter
from .schema import _scalar, type_of

_KINDS = {"string", "int", "uint", "bool", "uuid"}
TABLES = {"attrs": "field,value,key"}
DDL = """
CREATE TABLE IF NOT EXISTS attrs(
    name TEXT REFERENCES namespaces ON DELETE CASCADE,
    field TEXT NOT NULL, value TEXT NOT NULL, key TEXT NOT NULL,
    PRIMARY KEY(name, field, value, key)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS attrs_keys ON attrs(name, key);
"""


# Longer values (chunk text, long URLs) are not posted: a filter on one falls back to the scan.
MAX_POSTING_BYTES = env_int("REEF_ATTRIBUTE_POSTING_MAX_BYTES", 256, minimum=1)
# Candidate sets larger than 1/CANDIDATE_FRACTION of the namespace are cheaper to scan.
CANDIDATE_FRACTION = 4


def candidate_cap(attribute_cap, count):
    """Most candidate keys a planner may use for a namespace of `count` documents (at least 1)."""
    return min(attribute_cap, max(1, count // CANDIDATE_FRACTION))


def fields(schema):
    """Filterable scalar and array fields that get attribute postings, mapped to their types."""
    return {
        name: kind
        for name, spec in schema.items()
        if (kind := type_of(spec))
        and kind.removeprefix("[]") in _KINDS
        and (not isinstance(spec, dict) or spec.get("filterable") is not False)
    }


def _value(value):
    # Text preserves all 64 bits of uint and keeps booleans distinct from integers.
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def postable(encoded):
    """Whether an encoded value is short enough to have postings (same rule on write and lookup)."""
    return len(encoded.encode()) <= MAX_POSTING_BYTES


def entries(row, indexed):
    """The (field, encoded value, key) postings of one row."""
    key = str(row["id"])
    for field in row.keys() & indexed.keys():
        value = row[field]
        if value is not None:
            values = value if indexed[field].startswith("[]") else (value,)
            for encoded in {_value(item) for item in values}:
                if postable(encoded):
                    yield field, encoded, key


def insert(db, name, indexed, rows):
    """Add the postings of `rows` for the `indexed` fields."""
    if indexed:
        db.executemany(
            "INSERT INTO attrs(name,field,value,key) VALUES(?,?,?,?)",
            ((name, *entry) for row in rows for entry in entries(row, indexed)),
        )


def fields_to_backfill(old_fields, new_fields, old_schema):
    """Indexed fields whose postings must be rebuilt for documents the write did not touch.

    Newly declared fields have no non-null values in prior documents; a changed indexing
    configuration of an existing field does.
    """
    return {
        field: config
        for field, config in new_fields.items()
        if field in old_schema and old_fields.get(field) != config
    }


def update(store, db, name, old_schema, schema, deleted, changed):
    """Maintain attribute postings for one write; `old_schema` is {} when the write created the namespace."""
    old, indexed = fields(old_schema), fields(schema)
    db.executemany(
        "DELETE FROM attrs WHERE name=? AND field=?",
        ((name, field) for field, kind in old.items() if indexed.get(field) != kind),
    )
    if populate := fields_to_backfill(old, indexed, old_schema):
        insert(
            db, name, populate, (row for row in store.documents(db, name) if row["id"] not in changed)
        )
    db.executemany(
        "DELETE FROM attrs WHERE name=? AND key=?",
        ((name, str(key)) for key in (*deleted, *changed)),
    )
    insert(db, name, indexed, changed.values())


def _uses_corpus(expr):
    """Find BM25 leaves within rank expressions, including nested scoring functions."""
    pending = [expr]
    while pending:
        node = pending.pop()
        if isinstance(node, (list, tuple)):
            if len(node) in (3, 4) and node[1] == "BM25":
                return True
            pending.extend(item for item in node if isinstance(item, (list, tuple)))
    return False


class _Planner:
    def __init__(self, source, indexed, cap):
        self.db = source.db
        self.name = source.name
        self.indexed = indexed
        self.cap = cap

    def combine(self, groups, union):
        result = set() if union else None
        for keys in checked(groups):
            if keys is None:
                if union:
                    return None
            elif union:
                result.update(keys)
                if len(result) > self.cap:
                    return None
            else:
                result = keys if result is None else result & keys
                if not result:
                    break
        return result

    def lookup(self, field, value):
        rows = self.db.execute(
            "SELECT key FROM attrs WHERE name=? AND field=? AND value=? LIMIT ?",
            (self.name, field, value, self.cap + 1),
        )
        keys = {row[0] for row in checked(rows)}
        return keys if len(keys) <= self.cap else None

    def keys(self, expr):
        if len(expr) == 2:
            op, children = expr
            if op in ("And", "Or"):
                return self.combine((self.keys(child) for child in children), union=op == "Or")
            return None
        field, op, expected = expr[:3]
        kind = self.indexed.get(field)
        if kind is None or op not in ("Eq", "In", "Contains", "ContainsAny"):
            return None
        array = kind.startswith("[]")
        kind = kind.removeprefix("[]")
        if op == "Eq" and array:
            if not expected:
                return None
            values = expected
        else:
            values = expected if op in ("In", "ContainsAny") else (expected,)
        if not array and None in values:
            return None
        encoded = {
            _value(_scalar(value, kind, False) if value is not None else None)
            for value in checked(values)
        }
        # Count distinct operands: repeated values resolve to the same postings.
        if len(encoded) > self.cap or not all(postable(value) for value in encoded):
            return None
        return self.combine(
            (self.lookup(field, value) for value in encoded), union=op != "Eq" or not array
        )


def candidates(source, part, schema, cap):
    """Return bounded candidate keys, or None when a query needs the regular row source."""
    expr = part.get("filters")
    if expr is None or "compute_attributes" in part or _uses_corpus(part.get("rank_by")):
        return None
    return filter_keys(source, expr, schema, cap)


def filter_keys(source, expr, schema, cap):
    """Exact candidate keys for a filter, or None when it cannot be answered from postings within `cap`."""
    compile_filter(expr, schema, allow_ref_new=False)
    if not candidate_safe(expr, schema):
        return None
    return _Planner(source, fields(schema), cap).keys(expr)


def scalar_equality_keys(source, expr, schema):
    """Stream exact matches for a validated non-null scalar equality filter."""
    if len(expr) != 3:
        return None
    field, op, value = expr
    kind = fields(schema).get(field)
    if op != "Eq" or kind is None or kind.startswith("[]") or value is None:
        return None
    encoded = _value(_scalar(value, kind, False))
    if not postable(encoded):
        # Callers treat the stream as the exact match set, and long values have no postings.
        return None
    rows = source.db.execute(
        "SELECT key FROM attrs WHERE name=? AND field=? AND value=? ORDER BY key",
        (source.name, field, encoded),
    )
    return (row[0] for row in checked(rows))
