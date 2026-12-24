"""Ordered index of scalar numeric and datetime attributes: ranges and order-by without a scan.

The attribute postings (attributes.py) hold JSON text, which answers equality but does not sort
like the values. This table holds the same attributes in a form SQLite compares exactly like the
query engine does. A document without a value, or with null, has no entry.
"""

from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from heapq import nsmallest
from itertools import groupby
from operator import itemgetter
from typing import NamedTuple

from . import bulk
from .aggregate_expr import _wire_datetime
from .attributes import delete_keys, fields_to_backfill, insert_rows, outdated, to_index
from .deadline import checked
from .filters import _datetime
from .schema import _scalar, type_of

# Indexed types and the Python type their stored values have.
_KINDS = {"int": int, "uint": int, "float": float, "datetime": str}
TABLES = {"ordered": "field,value,key"}
# `value` has no declared type, so SQLite stores and compares integers, floats and text as given.
DDL = """
CREATE TABLE IF NOT EXISTS ordered(
    name TEXT REFERENCES namespaces ON DELETE CASCADE,
    field TEXT NOT NULL, value NOT NULL, key TEXT NOT NULL,
    PRIMARY KEY(name, field, value, key)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ordered_keys ON ordered(name, key);
"""
_SQL_OPERATORS = {"Lt": "<", "Lte": "<=", "Gt": ">", "Gte": ">="}
# First uint that does not fit a signed 64-bit SQLite integer.
_SIGNED_LIMIT = 2**63
# Comparisons read as one interval. SQLite refuses expressions nested deeper than 1,000 terms, which
# a request can exceed; the rest is then intersected or left to the filter.
MAX_CONDITIONS = 100
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def fields(schema):
    """Filterable scalar numeric and datetime attributes, mapped to their types."""
    return {
        name: kind
        for name, spec in schema.items()
        if (kind := type_of(spec)) in _KINDS
        and (not isinstance(spec, dict) or spec.get("filterable") is not False)
    }


# Entry for a stored value that is not of the declared type. No request can store one, but a document
# written past the API may hold it, and then only the document itself can answer for the attribute.
UNSORTABLE = b""


def _well_formed(value, kind):
    """Whether a stored value has the form validation gives it, e.g. 2024-01-31T23:59:59.123000000Z."""
    if type(value) is not _KINDS[kind]:
        return False
    return kind != "datetime" or len(value) == 30 and value[10] == "T" and value.endswith("000000Z")


def sortable(value, kind):
    """A stored value as SQLite sorts it: same order and same ties as the value has in Python.

    Integers and floats are kept, and SQLite compares them exactly. A uint of 2**63 or more becomes
    20 digits of text, which sorts after every integer and among such texts by value. A stored
    datetime is a fixed-width UTC string with millisecond precision, so its milliseconds since 1970
    (what filters compare) order it as the string does.
    """
    if kind == "datetime":
        return _datetime(value)
    if kind == "uint" and value >= _SIGNED_LIMIT:
        return f"{value:020}"
    return value


def _stored_datetime(milliseconds):
    """The string a datetime is stored as, from its sortable value."""
    return _wire_datetime(_EPOCH + timedelta(milliseconds=milliseconds))


def entries(row, indexed):
    """The (field, sortable value, key) entries of one row."""
    key = str(row["id"])
    for field in row.keys() & indexed.keys():
        if (value := row[field]) is not None:
            kind = indexed[field]
            yield field, sortable(value, kind) if _well_formed(value, kind) else UNSORTABLE, key


class Span(NamedTuple):
    """The documents whose `field` satisfies every one of `conditions`."""

    field: str
    # (SQL comparison operator, sortable operand) pairs.
    conditions: tuple = ()
    # Whether documents without a value match too: the engine sorts null below every value.
    missing: bool = False

    def both(self, other):
        """The documents in this span and in another one over the same field."""
        return Span(self.field, self.conditions + other.conditions, self.missing and other.missing)


def span(expr, kind_of):
    """The Span matching exactly what a validated comparison matches, or None if it is not one.

    Only comparisons of a field whose type `kind_of` returns, with a non-null operand, qualify. The operand is converted
    as compile_filter does, then clamped into 64 bits: a datetime may be compared with any integer,
    but stored milliseconds are far inside that range, so the clamped operand compares the same.
    """
    if len(expr) != 3 or expr[1] not in _SQL_OPERATORS or expr[2] is None:
        return None
    field, op, operand = expr
    if (kind := kind_of(field)) is None:
        return None
    if kind == "datetime":
        value = max(-_SIGNED_LIMIT, min(_datetime(operand), _SIGNED_LIMIT - 1))
    else:
        value = sortable(_scalar(operand, kind, False), kind)
    return Span(field, ((_SQL_OPERATORS[op], value),), missing=op in ("Lt", "Lte"))


def _sql(conditions):
    """(SQL text, operands) that add the conditions of a Span to a WHERE clause."""
    text = "".join(f" AND value{operator}?" for operator, _ in conditions)
    return text, [operand for _, operand in conditions]


class Order(NamedTuple):
    """An attribute sort the index can follow; ties are in ascending ID order, as in rank()."""

    field: str
    descending: bool
    # Turns a stored key into the ID it stands for, or into something that sorts like it.
    identity: Callable


class Reader:
    """Queries over the ordered index of one namespace of `docs` documents."""

    def __init__(self, db, name, schema, docs):
        self.db, self.name, self.docs = db, name, docs
        self._fields = fields(schema)
        self._id_kind = type_of(schema.get("id"))
        self._kinds = {}

    def kind(self, field):
        """The type of `field` if the index holds the order of all its values, else None."""
        if field not in self._kinds:
            kind = self._fields.get(field)
            unsortable = kind and self._select("1", Span(field, (("=", UNSORTABLE),)), " LIMIT 1")
            self._kinds[field] = None if unsortable and unsortable.fetchone() else kind
        return self._kinds[field]

    def order(self, rank_by):
        """The Order that `rank_by` describes, or None if it is another kind of ranking or not indexed.

        A second sort by ascending ID only repeats how ties are broken.
        """
        if not isinstance(rank_by, list) or not rank_by:
            return None
        pairs = rank_by if isinstance(rank_by[0], list) else [rank_by]
        if len(pairs[0]) != 2 or pairs[1:] not in ([], [["id", "asc"]]):
            return None
        field, direction = pairs[0]
        if not isinstance(field, str) or direction not in ("asc", "desc"):
            return None
        if not self.kind(field) and not self._is_key(field):
            return None
        return Order(field, direction == "desc", int if self._id_kind == "uint" else str)

    def _is_key(self, field):
        """Whether the stored key is the value of `field`: a string or UUID ID, which is never null."""
        return field == "id" and self._id_kind in ("string", "uuid")

    def spans(self, children):
        """(Spans, other children) of an And: comparisons of the same field become one Span."""
        found, others = {}, []
        for child in children:
            one = span(child, self.kind)
            earlier = found.get(one.field) if one else None
            if one is None or earlier and len(earlier.conditions) >= MAX_CONDITIONS:
                others.append(child)
            else:
                found[one.field] = one.both(earlier) if earlier else one
        return list(found.values()), others

    def single(self, expr):
        """The one Span that an entire filter amounts to, or None."""
        if len(expr) != 2:
            return span(expr, self.kind)
        spans, others = self.spans(expr[1]) if expr[0] == "And" else ((), ())
        return spans[0] if len(spans) == 1 and not others else None

    def _select(self, columns, found, suffix=""):
        where, operands = _sql(found.conditions)
        return self.db.execute(
            f"SELECT {columns} FROM ordered WHERE name=? AND field=?{where}{suffix}",
            (self.name, found.field, *operands),
        )

    def absent(self, field):
        """How many documents have no value for `field`: a document has one entry or none."""
        if self._is_key(field):
            return 0
        return self.docs - self._select("count(*)", Span(field)).fetchone()[0]

    def absent_keys(self, field):
        """Keys of the documents without a value for the indexed `field`."""
        absent = """docs WHERE name=? AND NOT EXISTS (SELECT 1 FROM ordered
            WHERE ordered.name=docs.name AND ordered.key=docs.key AND field=?)"""
        return set(bulk.keys(self.db, absent, (self.name, field)))

    def count(self, found):
        """How many documents the Span matches."""
        matching = self._select("count(*)", found).fetchone()[0]
        return matching + (self.absent(found.field) if found.missing else 0)

    def keys(self, found, cap):
        """The keys the Span matches, or None if there are more than `cap`."""
        where, operands = _sql(found.conditions)
        keys = set(
            bulk.keys(
                self.db,
                "ordered WHERE name=? AND field=?",
                (self.name, found.field),
                order=("value", "key"),
                rest=where,
                rest_params=operands,
                limit=cap + 1,
            )
        )
        if found.missing and (absent := self.absent(found.field)):
            if len(keys) + absent > cap:
                return None
            keys |= self.absent_keys(found.field)
        return keys if len(keys) <= cap else None

    def values(self, field):
        """(key, stored value) of every document that has a value for the field.

        Read row by row: bulk.py cannot carry floats.
        """
        decode = {"datetime": _stored_datetime, "uint": int}.get(self.kind(field))
        rows = self._select("key,value", Span(field))
        return ((key, decode(value)) for key, value in rows) if decode else rows

    def _walk(self, found, descending):
        """(sortable value, key) of the documents in the Span that have a value, in value order."""
        direction = "DESC" if descending else "ASC"
        if self._is_key(found.field):
            # The documents are stored in this order.
            return self.db.execute(
                f"SELECT key,key FROM docs WHERE name=? ORDER BY key {direction}", (self.name,)
            )
        return self._select("value,key", found, f" ORDER BY value {direction}")

    def first_keys(self, order, needed, found, allowed=None):
        """Keys of the first `needed` documents of a Span in the given Order.

        `allowed` restricts them to a set of keys. Documents without a value come first ascending
        and last descending. The sortable values tie exactly when the values do, so every group
        of equal ones is one tie of rank(), which orders it by ID.
        """

        def first(keys, count):
            if allowed is not None:
                keys = (key for key in keys if key in allowed)
            return nsmallest(count, keys, key=order.identity)

        def absent(count):
            if not count or not found.missing or not self.absent(order.field):
                return []
            return first(self.absent_keys(order.field), count)

        page = [] if order.descending else absent(needed)
        if len(page) < needed:
            entries = checked(self._walk(found, order.descending))
            for _, group in groupby(entries, key=itemgetter(0)):
                page += first((key for _, key in group), needed - len(page))
                if len(page) == needed:
                    break
        return page + absent(needed - len(page)) if order.descending else page


def insert(db, name, indexed, rows):
    """Add the entries of `rows` for the `indexed` fields."""
    if indexed:
        insert_rows(
            db,
            "ordered(name,field,value,key)",
            ((name, *entry) for row in rows for entry in entries(row, indexed)),
        )


def update(store, db, name, old_schema, schema, deleted, changed, patched=None):
    """Maintain the index for one write; `old_schema` and `patched` are those of attributes.update."""
    old, indexed = fields(old_schema), fields(schema)
    db.executemany(
        "DELETE FROM ordered WHERE name=? AND field=?",
        ((name, field) for field, kind in old.items() if indexed.get(field) != kind),
    )
    if populate := fields_to_backfill(old, indexed, old_schema):
        # Closed here, also when a statement fails: SQLite refuses it on any other thread.
        with closing(store.documents(db, name)) as rows:
            insert(db, name, populate, (row for row in rows if row["id"] not in changed))
    for entries_of in outdated("ordered", name, old, deleted, changed, patched):
        delete_keys(db, *entries_of)
    insert(db, name, to_index(indexed, populate, patched), changed.values())
