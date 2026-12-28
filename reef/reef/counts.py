"""Counts, and counts per group, of the documents that a predicate selects, from the index alone.

MAX_GROUPS and MAX_MEMBERSHIPS are at most the limits of the engine, so that the engine itself
refuses a request above them. MAX_COLUMNS stays below the 64 tables that SQLite joins, of which the
filter can be one.
"""

import json

from . import attributes, bulk, ordered
from .attributes import Postings
from .config import index_settings
from .deadline import check
from .predicate import compile
from .walk import selective

MAX_GROUPS = 10_000
MAX_MEMBERSHIPS = 10_000_000
MAX_COLUMNS = 60


def matching(source, predicate):
    """How many documents an exact predicate selects."""
    rows, params = predicate.members()
    check()
    found = source.db.execute(f"SELECT count(*) FROM ({rows})", params).fetchone()[0]
    check()
    return found


def _column(source, schema, field, array=False):
    """The Postings of an attribute, or None if the index does not hold all of its values."""
    if not isinstance(field, str):
        return None
    if field in ordered.sorted_fields(schema):
        kind = source.ranges.kind(field)
        return Postings(field, "ordered", kind, False) if kind and not array else None
    kind = attributes.fields(schema).get(field, "")
    if not kind or kind.startswith("[]") != array:
        return None
    column = attributes.postings(source, field, kind)
    return None if column is None or array and column.partial else column


def _requested(source, part, schema):
    """(Postings of the groups, {label: Postings} of the distinct counts), or None.

    The part has passed validation. None stands for an aggregate or group that is not counted here.
    Groups of floats are left to the engine, as SQLite reports either of 0.0 and -0.0 for their
    group.
    """
    groups, distinct = [], {}
    for group in part.get("group_by", []):
        expr = group if isinstance(group, str) else next(iter(group.values()))
        array = isinstance(expr, list) and expr[0] == "ForEachUnique"
        groups.append(_column(source, schema, expr[1] if array else expr, array))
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


def cut_keys(source, column, cap, members=None):
    """Keys of the documents with an entry that is only the beginning of a long text, or None if above cap.

    This is for a string in the ordered index, where every value has an entry. So a document
    without any has no value. `members` are those of an exact Predicate that the documents match.
    """
    rows, params = members or (None, [])
    among = f" AND +cut.key IN ({rows})" if rows else ""
    entries = f"""{column.table} AS cut {bulk.by_value(column.table)} WHERE cut.name=? AND cut.field=?
        AND length(CAST(cut.value AS BLOB))>{attributes.MAX_POSTING_BYTES}{among}"""
    sql = f"SELECT cut.key AS key FROM {entries} LIMIT ?"
    (found,) = bulk.columns(source.db, sql, (source.name, column.field, *params, cap + 1), ["key"])
    return found if len(found) <= cap else None


def scan_is_less_work(source, expr, schema, walked_per_read):
    """Whether reading the entries of every condition of a valid Or takes longer than a scan.

    A scan reads each document in the time of `walked_per_read` entries. It tests one that matches
    nothing for every condition, and one that matches for few, as the conditions have to overlap
    much to have so many entries. A condition with the most matches tells how many match at least.
    The answer is no if one condition cannot be read by entries, because then none is.
    """
    conditions, documents = _conditions(source, expr), source.count
    if _overlapping(conditions) <= walked_per_read:
        return False
    entries = widest = 0
    for condition, decides in conditions:
        if (found := _entries_of(source, condition, schema)) is None:
            return False
        entries += found
        if decides:
            widest = max(widest, min(found, documents))
        if entries > documents * walked_per_read + (documents - widest) * len(conditions):
            return True
    return False


def _conditions(source, expr):
    """[(Span or other condition, whether it decides)] of a normalised filter, in the order of reading.

    A condition decides if each document that it matches needs no other test in its Or. The
    comparisons of one attribute in an And are one Span, as the index reads them.
    """
    found, pending = [], [(expr, True)]
    while pending:
        node, decides = pending.pop()
        if len(node) != 2:
            found.append((node, decides))
        elif node[0] == "Not":
            pending.append((node[1], False))
        else:
            spans, children = source.ranges.spans(node[1]) if node[0] == "And" else ((), node[1])
            if node[0] == "And" and node is not expr and len(spans) + len(children) > 1:
                decides = False
            found += [(span, decides) for span in spans]
            pending += [(child, decides) for child in reversed(children)]
    return found


def _overlapping(conditions):
    """How many conditions can match one document at most: those for different values of one cannot."""
    values, others = {}, 0
    for condition, _ in conditions:
        if isinstance(condition, ordered.Span) or condition[1] not in ("Eq", "In"):
            others += 1
            continue
        field, op, value = condition
        for one in set(map(json.dumps, value if op == "In" else [value])):
            counted = values.setdefault(field, {})
            counted[one] = counted.get(one, 0) + 1
    return others + sum(max(counted.values(), default=0) for counted in values.values())


def _entries_of(source, condition, schema):
    """How many index entries have the keys of a condition, or None if it is not read by entries."""
    one = isinstance(condition, ordered.Span)
    if (span := condition if one else source.ranges.single(condition)) is not None:
        table, operands, column = source.ranges._entries(span.field)
        where, values = ordered._sql(span.conditions, column)
        rows, params = f"SELECT 1 FROM {table}{where}", (*operands, *values)
    elif condition[1] in ("Eq", "In", "Contains", "ContainsAny"):
        if (found := compile(source, condition, schema)) is None or found.residual is not None:
            return None
        rows, params = found.members()
    else:
        return None
    check()
    return source.db.execute(f"SELECT count(*) FROM ({rows})", params).fetchone()[0]


class _Statements:
    """Statements over the entries of the documents that a predicate, or None, selects."""

    def __init__(self, source, predicate):
        self.source = source
        self.members = predicate.members() if predicate else None
        self.few = predicate is not None and selective(predicate, source.count)
        self.documents = matching(source, predicate) if predicate else source.count

    def entries(self, results, column, joins=(), suffix="", names=("a", "b")):
        """Columns `names` of `results` over the entries of `column` as v0, joined with others.

        `joins` are (SQL join, alias, Postings) triples. The + before the key keeps the entries in
        the order of their values, in which they are counted.
        """
        name = self.source.name
        tested, operands = "", [name, column.field]
        where = f"v0.name=? AND v0.field=?{column.whole('v0')}"
        rows, params = self.members or (None, [])
        if self.few:
            table, before = f"({rows}) AS matching CROSS JOIN ", [*params]
            tested, where = f" INDEXED BY {column.table}_keys", f"{where} AND v0.key=matching.key"
        else:
            table, before, tested = "", [], f" {bulk.by_value(column.table)}"
            if rows is not None:
                where, operands = f"{where} AND +v0.key IN ({rows})", [*operands, *params]
        for join, alias, other in joins:
            tested += (
                f" {join} {other.table} AS {alias} INDEXED BY {other.table}_keys"
                f" ON {alias}.name=? AND {alias}.key=v0.key AND {alias}.field=?"
                f"{other.whole(alias)}"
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
                f" WHERE entry.name=? AND entry.key={key} AND entry.field=?"
                f"{column.whole('entry')})"
            )
            params = [*params, name, column.field]
        found = bulk.keys(self.source.db, f"{table} AND ({' OR '.join(tests)})", params, limit=cap + 1)
        return found if len(found) <= cap else None


def grouped(source, part, schema, predicate):
    """({group: {label: count}}, keys of other documents to count), or None to read documents.

    A part without groups has the one group (). The documents to count lack a whole entry for a
    grouped attribute, because their value is null or too long. They are in none of the counted
    groups, except in (), for which add_unposted() completes the counts. The nulls of a single
    attribute are counted as the difference to all documents.
    """
    if (requested := _requested(source, part, schema)) is None:
        return None
    groups, distinct = requested
    if groups and len(groups) + len(distinct) > MAX_COLUMNS:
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


def add_unposted(source, counts, part, schema, rows):
    """Add the values without a posting to the distinct counts of a part without groups."""
    for label, (_, *operands) in part["aggregate_by"].items():
        for field in operands:
            if field in ordered.sorted_fields(schema):
                continue
            column = _column(source, schema, field)
            values = {value for row in rows if (value := row.get(field)) is not None}
            counts[label] += sum(column.encode(value) is None for value in values)


def _count_groups(statements, part, groups, distinct, cap):
    """What grouped() returns for a part with groups, at most MAX_COLUMNS of them.

    A distinct value without a posting needs its document, as only that tells the group.
    """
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
        return None
    missing = statements.documents - sum(documents)
    if not arrays and not missing:
        return counts, []
    if len(groups) == 1 and not arrays and not distinct:
        cut = _with_cut_values(statements, groups[0], cap)
        if cut is not None and missing > len(cut):
            counts[(None,)] = dict.fromkeys(part["aggregate_by"], missing - len(cut))
        if cut is not None:
            return counts, cut
    if not arrays and missing > cap:
        return None
    keys = statements.lacking(groups, cap)
    return None if keys is None else (counts, keys)


def _with_cut_values(statements, column, cap):
    """Keys of the documents with a value but no whole entry, or None if only documents can tell."""
    if not column.partial:
        return []
    if column.table != "ordered":
        return None
    return cut_keys(statements.source, column, cap, statements.members)


def values(source, field, kind):
    """(key, value) of every document that has a value for an attribute in the ordered index.

    Floats are read row by row, as bulk.py cannot carry them.
    """
    if kind == "float":
        yield from source.ranges.values(field)
        return
    column = Postings(field, "ordered", kind, False)
    entries, names = "ordered WHERE name=? AND field=?", ("value", "key")
    for found, keys in bulk.pages(source.db, entries, (source.name, field), names, order=names):
        yield from zip(keys, column.decode(found), strict=True)
