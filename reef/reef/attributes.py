"""Persistent attribute postings and conservative filter candidate selection."""

import json
import os

from .filters import candidate_safe, compile_filter
from .schema import _scalar, type_of

_KINDS = {"string", "int", "uint", "bool", "uuid"}


def _posting_limit():
    """Longest JSON-encoded value, in UTF-8 bytes, that gets an attribute posting."""
    raw = os.getenv("REEF_ATTRIBUTE_POSTING_MAX_BYTES", "256")
    try:
        limit = int(raw)
    except ValueError:
        raise ValueError(f"REEF_ATTRIBUTE_POSTING_MAX_BYTES must be an integer, not {raw!r}") from None
    if limit < 1:
        raise ValueError("REEF_ATTRIBUTE_POSTING_MAX_BYTES must be at least 1")
    return limit


# Longer values (chunk text, long URLs) are not posted: a filter on one falls back to the scan.
MAX_POSTING_BYTES = _posting_limit()


def fields(schema):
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
    key = str(row["id"])
    for field in row.keys() & indexed.keys():
        value = row[field]
        if value is not None:
            values = value if indexed[field].startswith("[]") else (value,)
            for encoded in {_value(item) for item in values}:
                if postable(encoded):
                    yield field, encoded, key


def insert(db, name, indexed, rows):
    if indexed:
        db.executemany(
            "INSERT INTO attrs(name,field,value,key) VALUES(?,?,?,?)",
            ((name, *entry) for row in rows for entry in entries(row, indexed)),
        )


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
        for keys in groups:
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
        keys = {row[0] for row in rows}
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
            _value(_scalar(value, kind, False) if value is not None else None) for value in values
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
    return (row[0] for row in rows)
