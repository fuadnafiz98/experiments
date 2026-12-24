"""Counts, and counts per group, of the documents that a predicate selects, from the index alone."""

import json
from typing import NamedTuple

from . import attributes, bulk, ordered
from .config import index_settings
from .deadline import check
from .walk import by_value, selective

# Most groups, and most memberships of documents in groups, that are counted here. They are at most
# the limits of the engine, which then reads the documents and refuses the request in its own words.
MAX_GROUPS = 10_000
MAX_MEMBERSHIPS = 10_000_000
# Most grouped and distinct attributes that one statement joins. SQLite refuses more than 64 tables,
# of which the filter can be one.
MAX_COLUMNS = 60


def matching(source, predicate):
    """How many documents an exact predicate selects."""
    rows, params = predicate.members()
    check()
    found = source.db.execute(f"SELECT count(*) FROM ({rows})", params).fetchone()[0]
    check()
    return found


class _Column(NamedTuple):
    """An attribute whose values the index holds, one entry for each value of a document."""

    field: str
    table: str
    kind: str
    # Whether the attribute is an array, of which every distinct element is a value.
    array: bool

    @property
    def partial(self):
        """Whether a document without an entry can have a value nevertheless."""
        return self.table == "attrs" and attributes.may_be_unposted(self.kind)

    def decode(self, entries):
        """The attribute values that a list of index entries stands for."""
        if self.table == "attrs":
            return list(map(json.loads, entries))
        convert = {"datetime": ordered._stored_datetime, "uint": int}.get(self.kind)
        return list(map(convert, entries)) if convert else entries


def _column(source, schema, field, array=False):
    """The _Column of an attribute, or None if the index does not hold all of its values."""
    if not isinstance(field, str):
        return None
    if field in ordered.fields(schema):
        kind = source.ranges.kind(field)
        return _Column(field, "ordered", kind, False) if kind and not array else None
    kind = attributes.fields(schema).get(field, "")
    if not kind or kind.startswith("[]") != array:
        return None
    column = _Column(field, "attrs", kind.removeprefix("[]"), array)
    # A long string beside short ones has no posting, and the postings do not tell.
    return None if array and column.partial else column


def _requested(source, part, schema):
    """(_Columns of the groups, {label: _Column} of the distinct counts), or None.

    The part has passed validation. None stands for an aggregate or group that is not counted here.
    """
    groups, distinct = [], {}
    for group in part.get("group_by", []):
        expr = group if isinstance(group, str) else next(iter(group.values()))
        array = isinstance(expr, list) and expr[0] == "ForEachUnique"
        groups.append(_column(source, schema, expr[1] if array else expr, array))
        # SQLite reports one of 0.0 and -0.0 for their group, and not the one that the engine does.
        if groups[-1] is None or groups[-1].kind == "float":
            return None
    for label, (operator, *operands) in part["aggregate_by"].items():
        if operator == "CountDistinct":
            distinct[label] = _column(source, schema, *operands)
            if distinct[label] is None:
                return None
        elif operator != "Count" or operands:
            return None
    return groups, distinct


class _Statements:
    """Statements over the entries of the documents that a predicate, or None, selects."""

    def __init__(self, source, predicate):
        self.source = source
        self.members = predicate.members() if predicate else None
        self.few = predicate is not None and selective(predicate, source.count)
        self.documents = matching(source, predicate) if predicate else source.count

    def entries(self, results, column, joins=(), suffix="", names=("a", "b")):
        """Columns `names` of `results` over the entries of `column` as v0, joined with others.

        `joins` are (SQL join, alias, _Column) triples.
        """
        name = self.source.name
        tested, where, operands = "", "v0.name=? AND v0.field=?", [name, column.field]
        rows, params = self.members or (None, [])
        if self.few:
            table, before = f"({rows}) AS matching CROSS JOIN ", [*params]
            tested, where = f" INDEXED BY {column.table}_keys", f"{where} AND v0.key=matching.key"
        else:
            table, before, tested = "", [], f" {by_value(column.table)}"
            if rows is not None:
                # The + keeps the order of the entries, by value, in which they are counted.
                where, operands = f"{where} AND +v0.key IN ({rows})", [*operands, *params]
        for join, alias, other in joins:
            tested += (
                f" {join} {other.table} AS {alias} INDEXED BY {other.table}_keys"
                f" ON {alias}.name=? AND {alias}.key=v0.key AND {alias}.field=?"
            )
            before += [name, other.field]
        sql = f"SELECT {results} FROM {table}{column.table} AS v0{tested} WHERE {where}{suffix}"
        return bulk.columns(self.source.db, sql, (*before, *operands), names)

    def lacking(self, columns, cap):
        """Keys of the selected documents without an entry in one of the columns; None if above cap."""
        name = self.source.name
        if self.members is None:
            table, key, params = "docs WHERE docs.name=?", "docs.key", [name]
        else:
            rows, params = self.members
            table, key = f"({rows}) AS matching WHERE 1", "matching.key"
        tests = []
        for column in columns:
            tests.append(
                f"NOT EXISTS (SELECT 1 FROM {column.table} AS entry INDEXED BY {column.table}_keys"
                f" WHERE entry.name=? AND entry.key={key} AND entry.field=?)"
            )
            params = [*params, name, column.field]
        found = bulk.keys(self.source.db, f"{table} AND ({' OR '.join(tests)})", params, limit=cap + 1)
        return found if len(found) <= cap else None


def grouped(source, part, schema, predicate):
    """({group: {label: count}}, keys of other documents to count), or None to read documents.

    A part without groups has the one group (). Every document that has an entry for each grouped
    attribute is counted. The others have a null or a value that is not in the index; they are in
    none of the counted groups, except in (), for which add_unposted() completes the counts.
    """
    if (requested := _requested(source, part, schema)) is None:
        return None
    groups, distinct = requested
    if groups and len(groups) + len(distinct) > MAX_COLUMNS:
        # Before the statements that count the documents of the filter.
        return None
    statements = _Statements(source, predicate)
    cap = attributes.candidate_cap(index_settings.filter_budget, source.count)
    count = _count_groups if groups else _count_distinct
    return count(statements, part, groups, distinct, cap)


def _count_distinct(statements, part, _, distinct, cap):
    """What grouped() returns for a part without groups."""
    counts, lacking = {}, []
    for label in part["aggregate_by"]:
        if (column := distinct.get(label)) is None:
            counts[label] = statements.documents
            continue
        (values,), (covered,) = statements.entries("count(DISTINCT v0.value) AS a,count(*) AS b", column)
        counts[label] = values
        if column.partial and covered < statements.documents:
            lacking.append(column)
    keys = statements.lacking(lacking, cap) if lacking else []
    return None if keys is None else ({(): counts}, keys)


def add_unposted(counts, part, schema, rows):
    """Add the values without a posting to the distinct counts of a part without groups."""
    for label, (_, *operands) in part["aggregate_by"].items():
        for field in operands:
            if field in ordered.fields(schema):
                continue
            values = {value for row in rows if (value := row.get(field)) is not None}
            counts[label] += sum(not attributes.postable(attributes._value(value)) for value in values)


def _count_groups(statements, part, groups, distinct, cap):
    """What grouped() returns for a part with groups, at most MAX_COLUMNS of them."""
    names = [f"v{i}" for i in range(len(groups))]
    joins = [("CROSS JOIN", name, column) for name, column in zip(names[1:], groups[1:], strict=True)]
    results = [f"{name}.value AS g{name}" for name in names] + ["count(*) AS documents"]
    outputs = [f"g{name}" for name in names] + ["documents"]
    for i, column in enumerate(distinct.values()):
        joins.append(("LEFT JOIN", f"d{i}", column))
        results += [f"count(DISTINCT d{i}.value) AS distinct{i}", f"count(d{i}.value) AS valued{i}"]
        outputs += [f"distinct{i}", f"valued{i}"]
    by = ",".join(f"{name}.value" for name in names)
    suffix = f" GROUP BY {by} LIMIT {MAX_GROUPS + 1}"
    found = statements.entries(",".join(results), groups[0], joins, suffix, outputs)
    values, (documents, *counted) = found[: len(groups)], found[len(groups) :]
    arrays = any(column.array for column in groups)
    if len(documents) > MAX_GROUPS or arrays and sum(documents) > MAX_MEMBERSHIPS:
        return None
    for column, valued in zip(distinct.values(), counted[1::2], strict=True):
        # Which group a distinct value without a posting belongs to takes the document to tell.
        if column.partial and sum(valued) < sum(documents):
            return None
    by_label = dict(zip(distinct, counted[::2], strict=True))
    columns = [by_label.get(label, documents) for label in part["aggregate_by"]]
    keys = zip(*(column.decode(entries) for column, entries in zip(groups, values, strict=True)))
    counts = {
        key: dict(zip(part["aggregate_by"], numbers, strict=True))
        for key, *numbers in zip(keys, *columns, strict=True)
    }
    if any(None in key for key in counts):
        # A null element, which no request can store, is in one group with the missing arrays.
        return None
    missing = statements.documents - sum(documents)
    if not arrays and not missing:
        return counts, []
    if len(groups) == 1 and not arrays and not distinct and not groups[0].partial:
        return counts | {(None,): dict.fromkeys(part["aggregate_by"], missing)}, []
    if not arrays and missing > cap:
        return None
    keys = statements.lacking(groups, cap)
    return None if keys is None else (counts, keys)


def values(source, field, kind):
    """(key, value) of every document that has a value for an attribute in the ordered index."""
    if kind == "float":
        # bulk.py cannot carry floats.
        yield from source.ranges.values(field)
        return
    column = _Column(field, "ordered", kind, False)
    entries, names = "ordered WHERE name=? AND field=?", ("value", "key")
    for found, keys in bulk.pages(source.db, entries, (source.name, field), names, order=names):
        yield from zip(keys, column.decode(found), strict=True)
