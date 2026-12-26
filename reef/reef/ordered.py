"""Ordered index of attribute values: equality, ranges, glob prefixes and order-by without a scan.

This table holds the attributes in a form that SQLite compares exactly like the query engine does. A
document without a value, or with null, has no entry, and one with an array has an entry for each
distinct element. `value` has no declared type, so that SQLite stores and compares integers, floats
and text as given. String and UUID IDs have no entries, as the keys of `docs` are in their order.

MAX_CONDITIONS bounds one interval, as SQLite refuses expressions nested deeper than 1,000 terms, and
MAX_OPERANDS its parameters. UNSORTABLE stands for a stored value that is not of the declared type,
for which only the document itself can answer. An IGlob is read as at most MAX_CASES prefixes.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from heapq import nsmallest
from itertools import groupby
from operator import itemgetter
from typing import NamedTuple

from . import attributes, bulk
from .aggregate_expr import _wire_datetime
from .attributes import delete_keys, filterable, insert_rows, outdated, to_index
from .config import index_settings
from .deadline import checked
from .filters import _case_variants, _datetime
from .schema import _scalar, type_of

SORTED = {"int": int, "uint": int, "float": float, "datetime": str}
_KINDS = SORTED | {"string": str, "uuid": str}
_ELEMENTS = _KINDS | {"bool": bool}
_TEXTS = {"string", "uuid"}
TABLES = {"ordered": "field,value,key"}
DDL = """
CREATE TABLE IF NOT EXISTS ordered(
    name TEXT REFERENCES namespaces ON DELETE CASCADE,
    field TEXT NOT NULL, value NOT NULL, key TEXT NOT NULL,
    PRIMARY KEY(name, field, value, key)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ordered_keys ON ordered(name, key);
"""
_SQL_OPERATORS = {"Lt": "<", "Lte": "<=", "Gt": ">", "Gte": ">="}
_EQUALITIES = {"Eq", "In", "Contains", "ContainsAny"}
_SIGNED_LIMIT = 2**63
MAX_CONDITIONS = 100
MAX_OPERANDS = 2000
MAX_CASES = 32
_GLOB_SYNTAX = frozenset("*?[]{}\\")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def fields(schema):
    """The filterable attributes that have entries, mapped to their types."""
    return {
        name: kind
        for name, spec in schema.items()
        if (kind := type_of(spec))
        and (kind in _KINDS or kind.startswith("[]") and kind[2:] in _ELEMENTS)
        and not is_key(name, kind)
        and filterable(spec)
    }


def sorted_fields(schema):
    """Those attributes of fields() whose entries hold every value exactly: numbers and datetimes."""
    return {name: kind for name, kind in fields(schema).items() if kind in SORTED}


def is_key(field, kind):
    """Whether the stored key is the value of `field`: a string or UUID ID, which is never null."""
    return field == "id" and kind in _TEXTS


UNSORTABLE = b""


def _well_formed(value, kind):
    """Whether a stored value has the form validation gives it, e.g. 2024-01-31T23:59:59.123000000Z."""
    if type(value) is not _ELEMENTS[kind]:
        return False
    if kind == "uuid":
        return len(value) == 36 and value == value.lower()
    return kind != "datetime" or len(value) == 30 and value[10] == "T" and value.endswith("000000Z")


def _cut(text):
    """The beginning of a text that decides how it compares with any text that fits() accepts.

    It is the whole text up to the limit for postings, else the first characters that exceed it.
    """
    encoded, end = text.encode(), attributes.MAX_POSTING_BYTES + 1
    if len(encoded) < end:
        return text
    while end < len(encoded) and encoded[end] & 0xC0 == 0x80:
        end += 1
    return encoded[:end].decode()


def fits(text):
    """Whether a text is short enough to be compared with the entries of strings."""
    return len(text.encode()) <= attributes.MAX_POSTING_BYTES


def sortable(value, kind):
    """A stored value as SQLite sorts it: same order and same ties as the value has in Python.

    Integers and floats are kept. A uint of 2**63 or more becomes 20 digits of text, which sorts
    after every integer. A stored datetime is a fixed-width UTC string with millisecond precision,
    so its milliseconds since 1970 order it as the string does. UTF-8 sorts texts as code points
    do; only long ones tie, see _cut.
    """
    if kind == "datetime":
        return _datetime(value)
    if kind == "uint" and value >= _SIGNED_LIMIT:
        return f"{value:020}"
    if kind in _TEXTS:
        return _cut(value)
    return int(value) if kind == "bool" else value


def _stored_datetime(milliseconds):
    """The string a datetime is stored as, from its sortable value."""
    return _wire_datetime(_EPOCH + timedelta(milliseconds=milliseconds))


def _entry(value, kind):
    return sortable(value, kind) if _well_formed(value, kind) else UNSORTABLE


def entries(row, indexed):
    """The (field, sortable value, key) entries of one row."""
    key = str(row["id"])
    for field in row.keys() & indexed.keys():
        if (value := row[field]) is None:
            continue
        kind = indexed[field]
        if not kind.startswith("[]"):
            yield field, _entry(value, kind), key
        elif isinstance(value, list):
            for entry in {_entry(item, kind[2:]) for item in value}:
                yield field, entry, key
        else:
            yield field, UNSORTABLE, key


class Span(NamedTuple):
    """The documents of which one value of `field` satisfies every one of `conditions`.

    A condition is a pair of a comparison in SQL and its operand, or of IN and a tuple of operands.
    `array` says that a document can have several values.
    """

    field: str
    conditions: tuple = ()
    missing: bool = False
    array: bool = False

    def both(self, other):
        """The documents in this span and in another one over the same field, which is no array."""
        return Span(self.field, self.conditions + other.conditions, self.missing and other.missing)

    @property
    def operands(self):
        """How many statement parameters the conditions take."""
        return sum(len(operand) if operator == "IN" else 1 for operator, operand in self.conditions)


def _switched_off(op, kind):
    """Whether REEF_DISABLE_PATHS excludes an operator on a type from the ordered index."""
    if op in _EQUALITIES:
        return "float-equality" in index_settings.disabled
    if kind.startswith("[]"):
        return "array-ranges" in index_settings.disabled
    return kind in _TEXTS and "text-ranges" in index_settings.disabled


def _operand(value, kind):
    """The operand of a valid filter as entries compare with it, or None for a text that is too long.

    It is converted as compile_filter does. Datetimes are clamped into 64 bits, which changes no
    comparison, as stored milliseconds are far inside that range.
    """
    if kind == "datetime":
        return max(-_SIGNED_LIMIT, min(_datetime(value), _SIGNED_LIMIT - 1))
    value = _scalar(value, kind, False)
    return None if kind in _TEXTS and not fits(value) else sortable(value, kind)


def span(expr, kind_of):
    """The Span matching exactly what a validated condition matches, or None if it is not one.

    It has to be a comparison with a value, or with Any one of an array, or an equality of floats or
    datetimes, on a field whose type `kind_of` returns. The postings answer other equalities.
    """
    if len(expr) != 3:
        return None
    field, op, operand = expr
    compared = op.removeprefix("Any")
    if compared not in _SQL_OPERATORS and op not in _EQUALITIES or (kind := kind_of(field)) is None:
        return None
    array, element = kind.startswith("[]"), kind.removeprefix("[]")
    if _switched_off(op, kind):
        return None
    if op in _EQUALITIES:
        if element not in ("float", "datetime") or op == "Eq" and array:
            return None
        values = operand if op in ("In", "ContainsAny") else (operand,)
        found = tuple({_operand(value, element): None for value in values if value is not None})
        if len(found) > MAX_OPERANDS:
            return None
        return Span(field, (("IN", found),), missing=not array and None in values, array=array)
    if operand is None or array != (op != compared) or (value := _operand(operand, element)) is None:
        return None
    missing = not array and op in ("Lt", "Lte")
    return Span(field, ((_SQL_OPERATORS[compared], value),), missing, array)


def after(prefix):
    """The least string above every string that starts with `prefix`, or None if there is none.

    SQLite compares UTF-8 bytes, which is code point order. The surrogates between U+D7FF and U+E000
    are not characters and cannot be bound.
    """
    kept = prefix.rstrip("\U0010ffff")
    if not kept:
        return None
    last = ord(kept[-1]) + 1
    return kept[:-1] + chr(0xE000 if last == 0xD800 else last)


def _prefixes(pattern, ignore_case):
    """Texts with one of which every match of a valid glob pattern begins, or [""].

    They are the characters before the first one with a meaning in patterns, in every case that
    IGlob takes for the same.
    """
    variants = _case_variants() if ignore_case else {}
    found = [""]
    for char in pattern:
        if char in _GLOB_SYNTAX:
            break
        longer = [prefix + other for prefix in found for other in sorted(variants.get(char, char))]
        if len(longer) > MAX_CASES or not all(map(fits, longer)):
            break
        found = longer
    return found


def glob_spans(expr, kind_of):
    """Spans of which one has each document that a valid Glob or IGlob matches, or None.

    Texts in them need not match the rest of the pattern.
    """
    if len(expr) != 3 or expr[1] not in ("Glob", "IGlob") or "glob-prefix" in index_settings.disabled:
        return None
    field, op, pattern = expr
    if (kind := kind_of(field)) not in ("string", "[]string"):
        return None
    prefixes = _prefixes(pattern, op == "IGlob")
    if prefixes == [""]:
        return None
    return [
        Span(
            field,
            ((">=", prefix), *([("<", end)] if (end := after(prefix)) is not None else [])),
            array=kind != "string",
        )
        for prefix in prefixes
    ]


def _sql(conditions, column="value", tested=False):
    """(SQL text, operands) that add the conditions of a Span to a WHERE clause.

    The + in a test of one entry keeps SQLite from looking up every operand of a list.
    """
    text, operands = "", []
    for operator, operand in conditions:
        if operator == "IN":
            text += f" AND {'+' if tested else ''}{column} IN ({','.join('?' * len(operand))})"
            operands += operand
        else:
            text += f" AND {column}{operator}?"
            operands.append(operand)
    return text, operands


class Order(NamedTuple):
    """An attribute sort the index can follow; ties are in ascending ID order, as in rank()."""

    field: str
    descending: bool
    identity: Callable


class Reader:
    """Queries over the ordered index of one namespace of `docs` documents.

    Unless `complete`, it has only the entries of sorted_fields(), which an older release wrote.
    """

    def __init__(self, db, name, schema, docs, complete=True):
        self.db, self.name, self.docs = db, name, docs
        self._sorted = sorted_fields(schema)
        self._fields = fields(schema) if complete else self._sorted
        self._id_kind = type_of(schema.get("id"))
        self._usable = {}

    def kind(self, field):
        """The type of `field` if the index holds the order of all its values, else None."""
        return self.entry_kind(field) if field in self._sorted else None

    def entry_kind(self, field):
        """The type of `field` if a Span over it can be read, else None."""
        if self._is_key(field):
            return self._id_kind
        if field not in self._usable:
            kind = self._fields.get(field)
            unsortable = kind and self._select("1", Span(field, (("=", UNSORTABLE),)), " LIMIT 1")
            self._usable[field] = None if unsortable and unsortable.fetchone() else kind
        return self._usable[field]

    def holds(self, field):
        """Whether `field` is an attribute whose values have entries here."""
        return field in self._fields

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
        return is_key(field, self._id_kind)

    def spans(self, children):
        """(Spans, other children) of an And: comparisons of one scalar field become one Span.

        Those of an array stay apart, because different elements may satisfy them.
        """
        found, arrays, others = {}, [], []
        for child in children:
            one = span(child, self.entry_kind)
            earlier = found.get(one.field) if one else None
            if one is None or earlier and not self._joins(earlier, one):
                others.append(child)
            elif one.array:
                arrays.append(one)
            else:
                found[one.field] = one.both(earlier) if earlier else one
        return [*found.values(), *arrays], others

    @staticmethod
    def _joins(one, other):
        return len(one.conditions) < MAX_CONDITIONS and one.operands + other.operands <= MAX_OPERANDS

    def single(self, expr):
        """The one Span that an entire filter amounts to, or None."""
        if len(expr) != 2:
            return span(expr, self.entry_kind)
        spans, others = self.spans(expr[1]) if expr[0] == "And" else ((), ())
        return spans[0] if len(spans) == 1 and not others else None

    def glob_spans(self, expr):
        """glob_spans() of a condition over this namespace, or None."""
        return glob_spans(expr, self.entry_kind)

    def _entries(self, field):
        """(table with its conditions, their parameters, column of the values) of a field."""
        if self._is_key(field):
            return "docs WHERE name=?", (self.name,), "key"
        return "ordered WHERE name=? AND field=?", (self.name, field), "value"

    def _select(self, columns, found, suffix=""):
        source, params, column = self._entries(found.field)
        where, operands = _sql(found.conditions, column)
        return self.db.execute(f"SELECT {columns} FROM {source}{where}{suffix}", (*params, *operands))

    def absent(self, field):
        """How many documents have no value for `field`, which is no array."""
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
        counted = "count(DISTINCT key)" if found.array else "count(*)"
        matching = self._select(counted, found).fetchone()[0]
        return matching + (self.absent(found.field) if found.missing else 0)

    def keys(self, found, cap):
        """The keys the Span matches, or None if it has more than `cap` entries."""
        source, params, column = self._entries(found.field)
        where, operands = _sql(found.conditions, column)
        keys = bulk.keys(
            self.db,
            source,
            params,
            order=("key",) if column == "key" else ("value", "key"),
            rest=where,
            rest_params=operands,
            limit=cap + 1,
        )
        if len(keys) > cap:
            return None
        keys = set(keys)
        if found.missing and (absent := self.absent(found.field)):
            if len(keys) + absent > cap:
                return None
            keys |= self.absent_keys(found.field)
        return keys

    def values(self, field):
        """(key, stored value) of every document that has a value for the field.

        The rows are read one by one, because bulk.py cannot carry floats.
        """
        decode = {"datetime": _stored_datetime, "uint": int}.get(self.kind(field))
        rows = self._select("key,value", Span(field))
        return ((key, decode(value)) for key, value in rows) if decode else rows

    def _walk(self, found, descending):
        """(sortable value, key) of the documents in the Span that have a value, in value order."""
        direction = "DESC" if descending else "ASC"
        column = "key" if self._is_key(found.field) else "value"
        return self._select(f"{column},key", found, f" ORDER BY {column} {direction}")

    def first_keys(self, order, needed, found, allowed=None):
        """Keys of the first `needed` documents of a Span in the given Order.

        `allowed` restricts them to a set of keys. Documents without a value come first ascending
        and last descending. Sortable values tie exactly when the values do, so ties are ordered by
        ID as in rank().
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


def _place(entry):
    """What sorts the entries of a write; values of different types do not compare in Python."""
    field, value, key = entry
    return field, type(value).__name__, value, key


def insert(db, name, indexed, rows):
    """Add the entries of `rows` for the `indexed` fields.

    They are inserted in about the order of the table, which takes SQLite less time.
    """
    if indexed:
        found = sorted((entry for row in rows for entry in entries(row, indexed)), key=_place)
        insert_rows(db, "ordered(name,field,value,key)", ((name, *entry) for entry in found))


def update(db, name, old, indexed, deleted, changed, patched=None):
    """Maintain the index for one write; the arguments are those of attributes.update."""
    db.executemany(
        "DELETE FROM ordered WHERE name=? AND field=?",
        [(name, field) for field in old.keys() - indexed],
    )
    for entries_of in outdated("ordered", name, old, deleted, changed, patched):
        delete_keys(db, *entries_of)
    insert(db, name, to_index(indexed, patched), changed.values())
