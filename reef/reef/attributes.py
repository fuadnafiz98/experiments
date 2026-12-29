"""Persistent attribute postings and conservative filter candidate selection.

The table `attrs` has the postings of the attributes that the ordered index (ordered.py) lacks:
booleans, and string and UUID IDs. For all others, an entry of the ordered index is the posting.

A write changes WRITE_BATCH rows per statement, because after every statement the thread may lose
the interpreter lock to a query. No request can set a key that begins with $, such as UNBUILT.

Reading a key costs far less than scanning its document, hence MATCHING_KEY_BUDGET. The patterns of a
filter together read at most PATTERN_READS keys for each document of the namespace. Looking up an
operand costs more than testing a document in a scan, hence FREE_OPERANDS and SCANNED_OPERANDS.
"""

import json
from itertools import batched, chain
from typing import NamedTuple

from . import bulk
from .config import env_int, index_settings
from .deadline import checked
from .filters import candidate_safe, compile_filter
from .schema import _scalar, plain_uuids, type_of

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


WRITE_BATCH = 500
UNBUILT = "$filters_unbuilt"
MAX_POSTING_BYTES = env_int("REEF_ATTRIBUTE_POSTING_MAX_BYTES", 256, minimum=1)
LONGEST_FIXED_VALUE = 38
CANDIDATE_FRACTION = 4
MATCHING_KEY_BUDGET = 500_000
PATTERN_READS = 4
FREE_OPERANDS = 1000
OPERAND_FRACTION = 2
SCANNED_OPERANDS = 1000
MAX_STREAM_OPERANDS = 1000
PATTERNS = {"Glob", "IGlob", "Regex", "Fuzzy"}


def _marks(values):
    return ",".join("?" for _ in values)


def insert_rows(db, target, rows, verb="INSERT"):
    """Insert tuples of equal length into `target`, a table with or without a column list."""
    for group in batched(rows, WRITE_BATCH):
        row = f"({_marks(group[0])})"
        values = ",".join([row] * len(group))
        db.execute(f"{verb} INTO {target} VALUES {values}", tuple(chain.from_iterable(group)))


def select_keys(db, columns, source, args, keys, suffix=""):
    """Rows of `source`, a table with a WHERE clause taking `args`, that have one of the keys."""
    for group in batched(keys, WRITE_BATCH):
        sql = f"SELECT {columns} FROM {source} AND key IN ({_marks(group)}){suffix}"
        yield from db.execute(sql, (*args, *group))


def delete_keys(db, source, args, keys):
    """Delete the rows of `source` (see select_keys) that have one of the keys; return their number."""
    return sum(
        db.execute(f"DELETE FROM {source} AND key IN ({_marks(group)})", (*args, *group)).rowcount
        for group in batched(keys, WRITE_BATCH)
    )


def outdated(table, name, old, deleted, changed, patched, stored=None):
    """(source, args, keys) for delete_keys of the entries that a write removes or replaces.

    `old` are the fields the table held before the write. If `patched` is not None, only those
    attributes may differ in the changed rows, and the entries of other fields stay. `stored` maps
    fields to the other names under which the table knows them. The source names its index, as
    SQLite may otherwise read all entries of a namespace for each key.
    """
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


def posted(schema):
    """Those of fields() that have their postings in `attrs`, as the ordered index lacks them."""
    from . import ordered

    elsewhere = ordered.fields(schema)
    return {name: kind for name, kind in fields(schema).items() if name not in elsewhere}


def filterable(spec):
    """Whether the settings of an attribute allow filters on it and its entries for them are built."""
    return not isinstance(spec, dict) or spec.get("filterable") is not False and UNBUILT not in spec


def _value(value):
    """The JSON text under which a value is posted.

    Text keeps all 64 bits of a uint, and booleans distinct from integers.
    """
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def postable(encoded):
    """Whether an encoded value is short enough to have postings (same rule on write and lookup)."""
    return len(encoded.encode()) <= MAX_POSTING_BYTES


def may_be_unposted(kind):
    """Whether a non-null scalar of this type can lack a posting, rather than only a null."""
    return kind == "string" or MAX_POSTING_BYTES < LONGEST_FIXED_VALUE


class Postings(NamedTuple):
    """Where the values of an attribute are found: in `attrs` as JSON text, or in the ordered index.

    `kind` is the type of a value, or of an element of an `array`.
    """

    field: str
    table: str
    kind: str
    array: bool

    @property
    def partial(self):
        """Whether a document can have a value of which there is no whole entry."""
        from . import ordered

        return self.kind not in ordered.SORTED and may_be_unposted(self.kind)

    def encode(self, value):
        """An operand as it is stored, or None if it is too long to be posted.

        A null, which no array holds, is encoded as something that no usable entry has.
        """
        if self.table == "ordered" and type(value) is int and 0 <= value < 2**63:
            if self.kind in ("int", "uint"):
                return value
        from . import ordered

        value = None if value is None else _scalar(value, self.kind, False)
        if self.table == "attrs":
            encoded = _value(value)
            return encoded if postable(encoded) else None
        if value is None:
            return ordered.UNSORTABLE
        texts = isinstance(value, str) and self.kind != "datetime"
        return None if texts and not ordered.fits(value) else ordered.sortable(value, self.kind)

    def encode_all(self, values):
        """What encode() returns for each of the operands, which is faster for long lists of integers.

        It also is for UUIDs that are written as Reef stores them.
        """
        types = set(map(type, values))
        if self.table == "ordered" and types == {int} and self.kind in ("int", "uint"):
            if (0 if self.kind == "uint" else -(2**63)) <= min(values) and max(values) < 2**63:
                return list(values)
        if self.kind == "uuid" and types == {str} and self.encode(values[0]) and plain_uuids(values):
            return [f'"{value}"' for value in values] if self.table == "attrs" else list(values)
        return [self.encode(value) for value in checked(values)]

    def decode(self, entries):
        """The attribute values that a list of entries stands for."""
        from . import ordered

        if self.table == "attrs":
            return list(map(json.loads, entries))
        convert = {"datetime": ordered._stored_datetime, "uint": int, "bool": bool}.get(self.kind)
        return list(map(convert, entries)) if convert else entries

    def whole(self, alias=None):
        """SQL that adds to a WHERE clause that an entry is not the cut beginning of a long text."""
        if self.table == "attrs" or not self.partial:
            return ""
        column = f"{alias}.value" if alias else "value"
        return f" AND length(CAST({column} AS BLOB))<={MAX_POSTING_BYTES}"


def postings(source, field, kind):
    """The Postings of an attribute with an entry in fields(), or None if only documents can tell.

    An index of an older format has all of them in `attrs`.
    """
    table = "attrs"
    if source.ranges is not None and source.ranges.holds(field):
        if source.ranges.entry_kind(field) is None:
            return None
        table = "ordered"
    return Postings(field, table, kind.removeprefix("[]"), kind.startswith("[]"))


def entries(row, indexed):
    """The (field, encoded value, key) postings in `attrs` of one row."""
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


def has_phrase(expr):
    """Whether a validated filter has a ContainsTokenSequence, whose word order no index knows."""
    if len(expr) != 2:
        return expr[1] == "ContainsTokenSequence"
    return has_phrase(expr[1]) if expr[0] == "Not" else any(map(has_phrase, expr[1]))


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

    `ranges` is an ordered.Reader that also answers what has a Span, or None to leave that open.
    """

    def __init__(self, source, indexed, cap, ranges=None, exact=False):
        self.source = source
        self.db = source.db
        self.name = source.name
        self.indexed = indexed
        self.cap = cap
        self.most_operands = min(cap, max(FREE_OPERANDS, source.count // OPERAND_FRACTION))
        self.ranges = ranges
        self.exact = exact
        self.readable = PATTERN_READS * source.count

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

    def lookup(self, found, value):
        """The keys of one encoded value of a Postings, or None if there are more than the cap."""
        source = f"{found.table} WHERE name=? AND field=? AND value=?"
        keys = bulk.keys(self.db, source, (self.name, found.field, value), limit=self.cap + 1)
        return set(keys) if len(keys) <= self.cap else None

    def lookups(self, found, values):
        """The keys of any of several encoded values, or None if there are more than the cap.

        One statement reads the keys of many values, unless those have so many that it is cut off.
        """
        result, limit = set(), min(self.cap, bulk.PAGE) + 1
        for group in batched(values, WRITE_BATCH):
            sql = f"""SELECT key FROM {found.table}
                WHERE name=? AND field=? AND value IN ({_marks(group)}) LIMIT ?"""
            params = self.name, found.field, *group, limit
            (keys,) = bulk.columns(self.db, sql, params, ["key"])
            if len(keys) == limit:
                keys = self.combine((self.lookup(found, value) for value in group), union=True)
            if keys is None or len(result := result.union(keys)) > self.cap:
                return None
        return result

    def conjunction(self, children):
        """Keys matching every child; the ranges of one attribute are read as one interval."""
        spans, others = self.ranges.spans(children) if self.ranges else ((), children)
        groups = chain(
            (self.ranges.keys(span, self.cap) for span in spans),
            (self.keys(child) for child in others),
        )
        return self.combine(groups, union=False)

    def beginning(self, span):
        """The keys of a Span of texts that begin alike, or None if they are too many to read."""
        cap = min(self.cap, self.readable)
        keys = self.ranges.keys(span, cap) if cap >= 0 else None
        self.readable -= cap + 1 if keys is None else len(keys)
        return keys

    def pattern(self, expr):
        """Keys among which are all that can match a pattern, from its first characters or trigrams."""
        from . import grams

        if (spans := self.ranges.glob_spans(expr)) is not None:
            keys = self.combine(map(self.beginning, spans), union=True)
            if keys is not None:
                return keys
        return grams.keys(self.source, expr, self.source.info["schema"], self.cap)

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
        if self.ranges and not self.exact and expr[1] in PATTERNS:
            return self.pattern(expr)
        field, op, expected = expr[:3]
        kind = self.indexed.get(field)
        if kind is None or op not in ("Eq", "In", "Contains", "ContainsAny"):
            return None
        array = kind.startswith("[]")
        if op == "Eq" and array:
            if not expected or self.exact:
                return None
            values = expected
        else:
            values = expected if op in ("In", "ContainsAny") else (expected,)
        if not array and None in values:
            return None
        if len(values) > self.most_operands and len(set(values)) > self.most_operands:
            return None
        if (found := postings(self.source, field, kind)) is None:
            return None
        encoded = {*found.encode_all(values)}
        if len(encoded) > self.cap or None in encoded:
            return None
        if op != "Eq" or not array:
            return self.lookups(found, encoded)
        return self.combine((self.lookup(found, value) for value in encoded), union=False)


def candidates(source, part, schema, cap, ranges=None):
    """Return bounded candidate keys, or None when a query needs the regular row source.

    The filter must have been validated by the query engine. Pass `ranges` only where candidates
    replace a scan: elsewhere the number of candidates is billed, and range comparisons would change
    it.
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

    Every leaf has to have a Span, or to be an Eq, In, Contains or ContainsAny whose operands have
    postings. A filter that a document can make fail is refused: an intersection stops at an empty
    part, which would hide the failure that the scan reports.
    """
    if not candidate_safe(expr, schema):
        return None
    planner = _Planner(source, fields(schema), MATCHING_KEY_BUDGET, ranges, exact=True)
    return planner.keys(normalised(expr))


def listed_ids(expr, schema):
    """The keys of the documents that an In filter on the ID can match, or None for other filters.

    None also if an ID in the list is not written as Reef stores it, or may be invalid.
    """
    if not isinstance(expr, (list, tuple)) or len(expr) != 3 or expr[:2] != ["id", "In"]:
        return None
    values, spec = expr[2], schema.get("id")
    if not isinstance(values, list) or not values or not filterable(spec):
        return None
    kind, types = type_of(spec), set(map(type, values))
    if kind == "uint" and types == {int} and min(values) >= 0 and max(values) < 2**64:
        return frozenset(map(str, values))
    if types == {str} and kind == "uuid" and plain_uuids(values):
        return frozenset(values)
    if types == {str} and kind == "string" and max(map(len, values)) <= MAX_POSTING_BYTES:
        return frozenset(values)
    return None


def scalar_equality_keys(source, expr, schema):
    """Stream exact matches, in key order, for a validated Eq or In on a scalar attribute, or None.

    No key comes twice, since a document has one value. The result is None for a value too long for
    a posting, because callers treat the stream as the exact match set.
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
    if (found := postings(source, field, kind)) is None:
        return None
    encoded = {found.encode(operand) for operand in operands}
    if None in encoded:
        return None
    if op == "Eq":
        rows = source.db.execute(
            f"SELECT key FROM {found.table} WHERE name=? AND field=? AND value=? ORDER BY key",
            (source.name, field, *encoded),
        )
        return (row[0] for row in checked(rows))
    among = ",".join("?" for _ in encoded)
    matching = f"""{found.table} {bulk.by_value(found.table)}
        WHERE name=? AND field=? AND value IN ({among})"""
    keys = bulk.keys(source.db, matching, (source.name, field, *encoded), order=("value", "key"))
    return iter(sorted(keys))


def value_counts(source, found):
    """{value: number of postings} of the Postings of a scalar, of which a document has one or none."""
    rows = source.db.execute(
        f"SELECT value,count(*) FROM {found.table} WHERE name=? AND field=?{found.whole()} GROUP BY value",
        (source.name, found.field),
    )
    encoded, counts = [], []
    for value, count in checked(rows):
        encoded.append(value)
        counts.append(count)
    return dict(zip(found.decode(encoded), counts, strict=True))


def unposted_keys(source, found):
    """Keys of the documents without an entry of a Postings."""
    unposted = f"""docs WHERE name=? AND NOT EXISTS (SELECT 1 FROM {found.table} AS entry
        WHERE entry.name=docs.name AND entry.key=docs.key AND entry.field=?{found.whole("entry")})"""
    return bulk.keys(source.db, unposted, (source.name, found.field))


def values(source, found):
    """(key, value) of every entry of the Postings of a scalar."""
    entries = f"{found.table} WHERE name=? AND field=?{found.whole()}"
    names = order = "value", "key"
    for encoded, keys in bulk.pages(source.db, entries, (source.name, found.field), names, order=order):
        distinct = list(dict.fromkeys(encoded))
        decoded = dict(zip(distinct, found.decode(distinct), strict=True))
        yield from zip(keys, map(decoded.__getitem__, encoded), strict=True)
