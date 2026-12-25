"""Persistent attribute postings and conservative filter candidate selection."""

import json
import os
from itertools import batched, chain

from . import bulk
from .config import env_int, index_settings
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


# Rows written, or keys deleted, by one SQL statement of a write. After every statement the thread may
# lose the interpreter lock to a query, so a write of one statement per row crawls beside a search.
WRITE_BATCH = 500
# REEF_WRITE_BATCH=0 writes row by row and indexes a patched row like a new one, as releases before
# this setting did. The stored rows are the same.
BATCHED_WRITES = os.environ.get("REEF_WRITE_BATCH") != "0"
# Key in the settings of an attribute of an effective schema (index_meta.effective): the entries for
# its filters are still being built. No request can set a key that begins with $.
UNBUILT = "$filters_unbuilt"
# Longer values (chunk text, long URLs) are not posted: a filter on one falls back to the scan.
MAX_POSTING_BYTES = env_int("REEF_ATTRIBUTE_POSTING_MAX_BYTES", 256, minimum=1)
# Bytes of the longest encoded value other than a string: a UUID in quotes.
LONGEST_FIXED_VALUE = 38
# Candidate sets larger than 1/CANDIDATE_FRACTION of the namespace are cheaper to scan.
CANDIDATE_FRACTION = 4
# Most keys one leaf of a filter may contribute when only keys are needed, not documents. Reading a
# key takes about 0.4 us and 60 bytes, a hundredth of what scanning its document takes.
MATCHING_KEY_BUDGET = 500_000
# A list with more operands than this is looked up, one operand after the other, only if the namespace
# has at least OPERAND_FRACTION documents for each: a lookup takes about twice as long as reading and
# testing a document in a scan.
FREE_OPERANDS = 1000
OPERAND_FRACTION = 2
# A filter whose lists together have more operands than this, and than the namespace has documents, is
# left to the scan, which looks each document up in the lists: the index has to look each operand up.
# At 3,000 and at 20,000 documents, as many operands as documents took about as long either way.
SCANNED_OPERANDS = 1000
# Most operands of an In whose matches scalar_equality_keys reads as one stream.
MAX_STREAM_OPERANDS = 1000


def write_batch():
    """How many rows one statement of a write covers."""
    return WRITE_BATCH if BATCHED_WRITES else 1


def _marks(values):
    return ",".join("?" for _ in values)


def insert_rows(db, target, rows, verb="INSERT"):
    """Insert tuples of equal length into `target`, a table with or without a column list."""
    for group in batched(rows, write_batch()):
        row = f"({_marks(group[0])})"
        values = ",".join([row] * len(group))
        db.execute(f"{verb} INTO {target} VALUES {values}", tuple(chain.from_iterable(group)))


def select_keys(db, columns, source, args, keys, suffix=""):
    """Rows of `source`, a table with a WHERE clause taking `args`, that have one of the keys."""
    for group in batched(keys, write_batch()):
        sql = f"SELECT {columns} FROM {source} AND key IN ({_marks(group)}){suffix}"
        yield from db.execute(sql, (*args, *group))


def delete_keys(db, source, args, keys):
    """Delete the rows of `source` (see select_keys) that have one of the keys; return their number."""
    return sum(
        db.execute(f"DELETE FROM {source} AND key IN ({_marks(group)})", (*args, *group)).rowcount
        for group in batched(keys, write_batch())
    )


def outdated(table, name, old, deleted, changed, patched, stored=None):
    """(source, args, keys) for delete_keys of the entries that a write removes or replaces.

    `old` are the fields the table held before the write. If `patched` is not None, only those
    attributes may differ in the changed rows, and the entries of their other fields stay. `stored`
    maps the fields that the table knows under another name to that name.
    """
    # SQLite otherwise sometimes reads all entries of a namespace for each key.
    source = f"{table} INDEXED BY {table}_keys WHERE name=?"
    if not old:
        return
    if patched is None:
        yield source, (name,), [str(key) for key in (*deleted, *changed)]
        return
    yield source, (name,), [str(key) for key in deleted]
    if fields := [(stored or {}).get(field, field) for field in old.keys() & patched]:
        yield f"{source} AND field IN ({_marks(fields)})", (name, *fields), [str(key) for key in changed]


def to_index(indexed, patched):
    """The fields to index again for the changed rows of a write (see outdated)."""
    if patched is None:
        return indexed
    return {field: kind for field, kind in indexed.items() if field in patched}


def candidate_cap(attribute_cap, count):
    """Most candidate keys a planner may use for a namespace of `count` documents (at least 1)."""
    return min(attribute_cap, max(1, count // CANDIDATE_FRACTION))


def fields(schema):
    """Filterable scalar and array fields that get attribute postings, mapped to their types."""
    return {
        name: kind
        for name, spec in schema.items()
        if (kind := type_of(spec)) and kind.removeprefix("[]") in _KINDS and filterable(spec)
    }


def filterable(spec):
    """Whether the settings of an attribute allow filters on it and its entries for them are built."""
    return not isinstance(spec, dict) or spec.get("filterable") is not False and UNBUILT not in spec


def _value(value):
    # Text preserves all 64 bits of uint and keeps booleans distinct from integers.
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def postable(encoded):
    """Whether an encoded value is short enough to have postings (same rule on write and lookup)."""
    return len(encoded.encode()) <= MAX_POSTING_BYTES


def may_be_unposted(kind):
    """Whether a non-null scalar of this type can lack a posting, rather than only a null."""
    return kind == "string" or MAX_POSTING_BYTES < LONGEST_FIXED_VALUE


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
        insert_rows(
            db,
            "attrs(name,field,value,key)",
            ((name, *entry) for row in rows for entry in entries(row, indexed)),
        )


def update(db, name, old, indexed, deleted, changed, patched=None):
    """Maintain attribute postings for one write; `old` and `indexed` are the fields before and after it.

    A field that only `indexed` has is new: no stored document has a value for it. `patched` names
    the attributes that may differ in the changed rows, or is None if all may.
    """
    db.executemany(
        "DELETE FROM attrs WHERE name=? AND field=?", [(name, field) for field in old.keys() - indexed]
    )
    for entries_of in outdated("attrs", name, old, deleted, changed, patched):
        delete_keys(db, *entries_of)
    insert(db, name, to_index(indexed, patched), changed.values())


def many_operands(expr, count):
    """Whether a valid filter lists so many values that a scan of `count` documents is less work."""
    operands, pending = 0, [expr]
    while pending:
        node = pending.pop()
        if len(node) == 2:
            pending.extend([node[1]] if node[0] == "Not" else node[1])
        elif isinstance(node[2], (list, tuple)):
            operands += len(node[2])
    return operands > max(SCANNED_OPERANDS, count)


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


def needs_corpus(part):
    """Whether computing attributes for the page may read documents outside it, as BM25 does.

    Highlight ranks the fragments of one document against each other, and VectorDist reads one
    vector. Anything else, malformed expressions included, needs the scan.
    """
    if "compute_attributes" not in part:
        return False
    computed = part["compute_attributes"]
    if "computed-page" in index_settings.disabled or not isinstance(computed, dict):
        return True
    return not all(
        isinstance(expr, list)
        and (
            len(expr) in (2, 3) and expr[0] == "Highlight" or len(expr) == 3 and expr[1] == "VectorDist"
        )
        for expr in computed.values()
    )


def normalised(expr):
    """An equivalent of a validated filter for planning: the engine still applies the original.

    An And or Or of one condition is that condition, and an And directly inside an And joins it.
    One without conditions is constant and stays.
    """
    if len(expr) != 2 or expr[0] == "Not" or "normalise" in index_settings.disabled:
        return expr
    op, children = expr
    children = [normalised(child) for child in children]
    if op == "And":
        nested = (child[1] if len(child) == 2 and child[0] == "And" else [child] for child in children)
        children = [child for group in nested for child in group]
    return children[0] if len(children) == 1 else [op, children]


class _Planner:
    """Finds the keys a filter can match: a superset, or with `exact` precisely the matches.

    `ranges` is an ordered.Reader that also answers range comparisons, or None to leave them open.
    """

    def __init__(self, source, indexed, cap, ranges=None, exact=False):
        self.db = source.db
        self.name = source.name
        self.indexed = indexed
        self.cap = cap
        self.most_operands = min(cap, max(FREE_OPERANDS, source.count // OPERAND_FRACTION))
        self.ranges = ranges
        self.exact = exact

    def combine(self, groups, union):
        result = set() if union else None
        for keys in checked(groups):
            if keys is None:
                if union or self.exact:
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
        source = "attrs WHERE name=? AND field=? AND value=?"
        keys = bulk.keys(self.db, source, (self.name, field, value), limit=self.cap + 1)
        return set(keys) if len(keys) <= self.cap else None

    def conjunction(self, children):
        """Keys matching every child; the ranges of one attribute are read as one interval."""
        spans, others = self.ranges.spans(children) if self.ranges else ((), children)
        groups = chain(
            (self.ranges.keys(span, self.cap) for span in spans),
            (self.keys(child) for child in others),
        )
        return self.combine(groups, union=False)

    def keys(self, expr):
        if len(expr) == 2:
            op, children = expr
            if op == "And":
                return self.conjunction(children)
            if op == "Or":
                return self.combine((self.keys(child) for child in children), union=True)
            return None
        if self.ranges and (span := self.ranges.single(expr)):
            return self.ranges.keys(span, self.cap)
        field, op, expected = expr[:3]
        kind = self.indexed.get(field)
        if kind is None or op not in ("Eq", "In", "Contains", "ContainsAny"):
            return None
        array = kind.startswith("[]")
        kind = kind.removeprefix("[]")
        if op == "Eq" and array:
            # The postings hold the elements but not their order or number.
            if not expected or self.exact:
                return None
            values = expected
        else:
            values = expected if op in ("In", "ContainsAny") else (expected,)
        if not array and None in values:
            return None
        # Before the work of encoding them. Repeated operands count once.
        if len(values) > self.most_operands and len(set(values)) > self.most_operands:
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


def candidates(source, part, schema, cap, ranges=None):
    """Return bounded candidate keys, or None when a query needs the regular row source.

    The query engine has validated the filter: doing it again takes long for a long list. `ranges` is passed only where candidates replace a scan: elsewhere the number of candidates is
    billed, so range comparisons must stay out of it.
    """
    expr = part.get("filters")
    if expr is None or needs_corpus(part) or _uses_corpus(part.get("rank_by")):
        return None
    return _keys(source, expr, schema, cap, ranges)


def filter_keys(source, expr, schema, cap, ranges=None):
    """Exact candidate keys for a filter, or None when it cannot be answered from postings within `cap`."""
    compile_filter(expr, schema, allow_ref_new=False)
    return _keys(source, expr, schema, cap, ranges)


def _keys(source, expr, schema, cap, ranges):
    if not candidate_safe(expr, schema):
        return None
    return _Planner(source, fields(schema), cap, ranges).keys(normalised(expr))


def matching_keys(source, expr, schema, ranges):
    """The keys of precisely the documents a valid filter matches, or None when the index cannot tell.

    Every leaf has to be a range, or an Eq, In, Contains or ContainsAny whose operands have
    postings: those answer exactly (see scalar_equality_keys), and so do their unions and
    intersections. A filter that a document can make fail is refused: an intersection stops at an
    empty part, which would hide the failure the scan reports.
    """
    if not candidate_safe(expr, schema):
        return None
    planner = _Planner(source, fields(schema), MATCHING_KEY_BUDGET, ranges, exact=True)
    return planner.keys(normalised(expr))


def scalar_equality_keys(source, expr, schema):
    """Stream exact matches, in key order, for a validated Eq or In on a scalar attribute, or None.

    A document has one value, so it has a posting under at most one operand of an In: no key comes
    twice, and exactly the documents with such a posting match.
    """
    expr = normalised(expr)
    if len(expr) != 3:
        return None
    field, op, value = expr
    kind = fields(schema).get(field)
    if kind is None or kind.startswith("[]"):
        return None
    if op == "Eq":
        operands = (value,)
    elif op == "In" and len(value) <= MAX_STREAM_OPERANDS and "in-stream" not in index_settings.disabled:
        operands = value
    else:
        return None
    if None in operands:
        return None
    encoded = {_value(_scalar(operand, kind, False)) for operand in operands}
    if not all(map(postable, encoded)):
        # Callers treat the stream as the exact match set, and long values have no postings.
        return None
    if op == "Eq":
        rows = source.db.execute(
            "SELECT key FROM attrs WHERE name=? AND field=? AND value=? ORDER BY key",
            (source.name, field, *encoded),
        )
        return (row[0] for row in checked(rows))
    matching = f"attrs WHERE name=? AND field=? AND value IN ({','.join('?' for _ in encoded)})"
    return iter(bulk.keys(source.db, matching, (source.name, field, *encoded)))


def value_counts(source, field):
    """{value: number of postings} of a scalar field, whose documents have one posting or none."""
    rows = source.db.execute(
        "SELECT value,count(*) FROM attrs WHERE name=? AND field=? GROUP BY value", (source.name, field)
    )
    return {json.loads(value): count for value, count in checked(rows)}


def unposted_keys(source, field):
    """Keys of the documents without a posting for `field`."""
    unposted = """docs WHERE name=? AND NOT EXISTS (SELECT 1 FROM attrs
        WHERE attrs.name=docs.name AND attrs.key=docs.key AND field=?)"""
    return bulk.keys(source.db, unposted, (source.name, field))


def values(source, field):
    """(key, value) of every posting of a scalar field."""
    postings = "attrs WHERE name=? AND field=?"
    names = order = "value", "key"
    encoded = value = None
    for texts, keys in bulk.pages(source.db, postings, (source.name, field), names, order=order):
        for text, key in zip(texts, keys, strict=True):
            # Equal values follow each other, so each is decoded once.
            if text != encoded:
                encoded, value = text, json.loads(text)
            yield key, value
