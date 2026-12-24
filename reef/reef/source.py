"""Row sources: the documents each query part is evaluated over."""

import json
from collections import Counter
from functools import cached_property

from . import ann, attributes, bulk, index, ordered, text_index
from .config import index_settings
from .deadline import check, checked
from .index_meta import measured_totals
from .layout import Codec, read_layout
from .schema import _DENSE, type_of

# Query options that name attributes only to choose what a hit returns; see unread_vectors.
PROJECTIONS = {"include_attributes", "exclude_attributes"}


def payload_totals(db, name):
    """Count documents and stored bytes without transferring payloads into Python.

    An indexed namespace has a row that triggers keep exact; others are measured.
    """
    tracked = db.execute("SELECT docs,bytes FROM namespace_sizes WHERE name=?", (name,)).fetchone()
    return tracked or measured_totals(db, name)


# What can follow the closing quote of a string in compact JSON.
AFTER_STRING = (",", ":", "]", "}")


def _separable(name, kind):
    """Whether without_members can cut the attribute: one flat array of numbers, unambiguous name."""
    dense = _DENSE.fullmatch(kind) if isinstance(kind, str) else None
    return dense is not None and not dense["multi"] and not name.startswith(AFTER_STRING)


def mentioned(part):
    """Every string inside a query or query part, dictionary keys included, except in its projections."""
    pending = [value for option, value in part.items() if option not in PROJECTIONS]
    found = set()
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            found.add(item)
        elif isinstance(item, dict):
            found.update(item)
            pending.extend(item.values())
        elif isinstance(item, (list, tuple)):
            pending.extend(item)
    return found


def unread_vectors(part, schema):
    """Dense vector attributes that evaluating `part` cannot read, mapped to their text in a body.

    Filters, rankings, aggregations, groups, computed attributes and per-attribute limits reach an
    attribute only through its name in the request, so an attribute whose name occurs nowhere in
    the part (in any position, which over-approximates) is not read. Projections are the one
    exception: they need the attribute only for the hits returned, see IndexedSource.complete.
    """
    dense = [name for name, spec in schema.items() if _separable(name, type_of(spec))]
    if not dense:
        return {}
    named = mentioned(part)
    return {
        name: b"," + json.dumps(name, ensure_ascii=False).encode() + b":["
        for name in dense
        if name not in named
    }


def without_members(data, openings):
    """An encoded document without the flat numeric arrays that start with one of `openings`.

    `openings` are `,"name":[` texts. Bodies are compact JSON, where a quote inside a string always
    follows a backslash, so the quote after the comma opens or closes a string. It cannot close
    one: the name would have to start with one of AFTER_STRING, which _separable excludes. So it
    opens a string that is exactly the name, and the colon makes it a key holding an array. Only a
    top-level attribute can match: the only nested objects are sparse vectors, whose values are
    numbers. A dense vector holds numbers only, so the first `]` ends it, and removing the text
    from the leading comma to that bracket leaves the other members byte for byte. A vector that
    is null, or written any other way, does not match and is simply decoded.
    """
    for opening in openings:
        start = data.find(opening)
        if start >= 0:
            end = data.index(b"]", start) + 1
            data = data[:start] + data[end:]
    return data


# Index entries a sort can walk in the time it takes to read one document by key: 0.5 against 8 us.
# With few matches it reads them all rather than walk past everything else.
WALKED_PER_READ = 16
# Costs of aggregating without documents and with them, in units of one attribute value or one row
# built from the index (about 1 us). Measured on 50,000 documents of 170 and of 7,700 bytes: a
# document read by key took 7 to 11 us, one read by a scan 3.9 and 7.5.
READ_COST = 8
SCAN_COST = 4


def _rows_needed(part, schema):
    """How many leading rows the page of a ranked part ends at; None if it depends on their content.

    Also None for an invalid limit, which the query engine rejects once the rows are read.
    """
    from .query import _parse_limit

    try:
        limit, offset, per = _parse_limit(part, schema, required=True)
    except ValueError:
        return None
    return limit + offset if per is None else None


class ListSource:
    """Every decoded row of a namespace snapshot."""

    def __init__(self, rows, size=0):
        self.rows = rows
        self.size = size

    def select(self, part, schema, metric):
        """(candidate rows, rows) for a query part: every row."""
        return self.rows, self.rows

    @cached_property
    def _by_id(self):
        return {row["id"]: row for row in self.rows}

    def lookup(self, ids):
        """Rows by id for the ids that exist."""
        return {key: self._by_id[key] for key in ids if key in self._by_id}

    def all(self):
        """Every row."""
        return self.rows

    @property
    def count(self):
        """Number of documents in the namespace."""
        return len(self.rows)

    @property
    def examined(self):
        """Number of documents read to answer the query."""
        return len(self.rows)


class RowsNeeded(Exception):
    """Validation reached the point where evaluating the query needs documents."""


class UnloadedSource:
    """A source without documents, for the checks a query makes before it reads any."""

    def select(self, part, schema, metric):
        """Stop the query: everything before this call depended only on the request and schema."""
        raise RowsNeeded


class IndexedSource:
    """Use persistent index candidates when available and scan on fallback."""

    def __init__(self, store, db, info):
        self.store, self.db, self.info = store, db, info
        self.name = info["name"]
        self.codec = Codec(read_layout(db, self.name), store.keys)
        self.indexed = index.indexed(db, info)
        # Whether the ordered index and the tracked sizes exist too (not while a format upgrade waits).
        self.current = self.indexed and index.current(db, info)
        self.examined = self.size = self.vectors = 0
        self.fetched = {}
        # Rows fetched without some vectors: {names left out: {key: row}}.
        self.light = {}
        # Keys of the documents already in `examined` and `size`.
        self.billed = set()
        self.scanned = None
        # (names of the vectors left out, every row without them) after a partial scan.
        self.partial = None
        # Results of _few_candidates by the identity of the query part.
        self.few = {}
        # Vector attributes that rows handed out by scan() or fetch() may lack.
        self.omitted = set()
        # Whether examined and size already cover the whole namespace.
        self.accounted = False

    def count_all(self):
        """Account for the same rows and bytes as a full unencrypted scan.

        One SQL statement, so the query deadline is checked before it starts and after it returns.
        """
        check()
        self.examined, self.size = payload_totals(self.db, self.name)
        check()
        return self.examined

    def _body(self, key):
        """The encoded document stored under `key`, or None."""
        found = self.db.execute(
            "SELECT body FROM docs JOIN payloads USING(pid) WHERE name=? AND key=?", (self.name, key)
        ).fetchone()
        return self.codec.open(key, found[0]) if found else None

    def bill(self, key, size):
        """Account for reading the document stored under `key` once, however often it is used."""
        if not self.accounted and key not in self.billed:
            self.billed.add(key)
            self.examined += 1
            self.size += size

    def fetch(self, keys, unread=None):
        """Documents by stored key, with point lookups.

        They may lack the `unread` vectors (see unread_vectors): parsing those is most of the work.
        """
        if self.scanned is not None:
            return {key: self.by_key[key] for key in keys if key in self.by_key}
        rows, openings = self.fetched, ()
        if unread:
            rows, openings = self.light.setdefault(frozenset(unread), {}), tuple(unread.values())
            self.omitted |= unread.keys()
        for key in checked(keys):
            if key not in rows:
                row = self.fetched.get(key)
                if row is None and (data := self._body(key)) is not None:
                    row = json.loads(without_members(data, openings))
                    self.bill(key, len(data))
                rows[key] = row
        return {key: rows[key] for key in keys if rows[key] is not None}

    def select(self, part, schema, metric):
        """(candidate rows, rows) for a query part: index candidates when exact, else every row."""
        selected = self._indexed_rows(part, schema, metric) if self.indexed else None
        if selected is None:
            rows = self.scan(part, schema)
            return rows, rows
        if "compute_attributes" in part:
            # Such a query has always read, and been billed, every document.
            self.account_scan()
        return selected

    def _indexed_rows(self, part, schema, metric):
        """What select() returns, from the index, or None when only a scan can tell."""
        if (keys := self._few_candidates(part, schema)) is not None:
            rows = list(self.fetch(sorted(keys)).values())
            return rows, rows
        selected = text_index.select(
            self, part, schema, metric, index_settings.posting_budget, index_settings.attribute_cap
        )
        if selected is not None:
            return selected
        try:
            rows = ann.select(self, part, schema, metric)
        except ann.Fallback:
            return None
        return rows, rows

    def _few_candidates(self, part, schema):
        """Candidate keys few enough to read and bill only those documents, or None.

        Remembered per part, because an aggregation asks before select() does.
        """
        if part.get("filters") is None:
            return None
        if id(part) not in self.few:
            cap = attributes.candidate_cap(index_settings.attribute_cap, self.count)
            # The part is kept with its result, so its identity cannot pass to another object.
            self.few[id(part)] = part, attributes.candidates(self, part, schema, cap)
        return self.few[id(part)][1]

    def count_matches(self, part, schema):
        """How many documents the filter of a scan-shaped part matches, or None to read documents.

        Accounted for as a scan. Refused where select() would bill a few candidates instead.
        """
        if not self.covered:
            return None
        if (expr := part.get("filters")) is None:
            matches = self.count
        elif self._few_candidates(part, schema) is not None:
            return None
        elif (found := self.ranges.single(expr)) is not None:
            matches = self.ranges.count(found)
        elif (keys := attributes.matching_keys(self, expr, schema, self.ranges)) is not None:
            matches = len(keys)
        else:
            return None
        self.account_scan()
        return matches

    def count_values(self, field, schema):
        """{value: documents} of one scalar attribute over all documents, or None to read them.

        Accounted for as a scan. Documents without a posting have null, or a string too long to be
        posted: those are read if they are few.
        """
        if not self.covered:
            return None
        kind = attributes.fields(schema).get(field, "[]")
        if kind.startswith("[]"):
            return None
        counts = Counter(attributes.value_counts(self, field))
        if (missing := self.count - counts.total()) and attributes.may_be_unposted(kind):
            if missing > attributes.candidate_cap(index_settings.filter_budget, self.count):
                return None
            keys = attributes.unposted_keys(self, field)
            unread = unread_vectors({"group_by": [field]}, schema)
            counts.update(row.get(field) for row in self._read_scanned(sorted(keys), unread))
        elif missing:
            counts[None] = missing
        self.account_scan()
        return counts

    def scan(self, part, schema):
        """The rows a scan-shaped query part needs, accounted for as a scan of every document.

        They are every row, or for a filtered part at least every row its filter matches, in the
        order of a full scan. They may lack dense vectors that evaluating the part cannot read;
        complete() adds those back to the hits.
        """
        if self.scanned is not None:
            return self.scanned
        unread = unread_vectors(part, schema)
        if self.partial is not None and self.partial[0] <= unread.keys():
            return self.partial[1]
        rows = self._first_ordered(part, schema, unread)
        if rows is None:
            rows = self._aggregate_rows(part, schema)
        if rows is None:
            rows = self._matching(part, schema, unread)
        if rows is None:
            # At most one partial scan: 16 subqueries reading different vectors must not repeat it.
            rows = self._scan_partial(unread) if unread and self.partial is None else self.all()
        return rows

    def _matching(self, part, schema, unread):
        """Every row the part's filter can match, or None when the postings cannot bound them.

        Exact for the reasons attributes.candidates is: the keys are a superset of the matches, the
        query engine still applies the whole filter to them, no skipped row can make the filter
        fail (candidate_safe), and parts whose result depends on other rows (BM25 statistics,
        computed attributes) are refused. Keys sort like the primary key a scan follows (SQLite
        compares UTF-8 bytes, which is code point order), so order-dependent float sums agree.
        Unlike the smaller candidate sets of select(), these replace a scan and are billed as one, so
        ranges can narrow them without changing what a query costs.
        """
        if not self.indexed or part.get("filters") is None:
            return None
        cap = attributes.candidate_cap(index_settings.filter_budget, self.count)
        keys = attributes.candidates(self, part, schema, cap, self.ranges)
        return None if keys is None else self._read_scanned(sorted(keys), unread)

    @property
    def covered(self):
        """Whether the index can stand in for documents: it exists, and stored bytes are billed bytes.

        Encrypted namespaces are not indexed, but their stored size would be the wrong one.
        """
        return self.current and self.codec.cipher is None

    @cached_property
    def ranges(self):
        """The ordered index of this namespace, or None while it is not in the current format."""
        if not self.current:
            return None
        return ordered.Reader(self.db, self.name, self.info["schema"], self.count)

    def account_scan(self):
        """Bill the whole namespace, as a scan does, for a query answered without one."""
        if not self.accounted:
            self.count_all()
            self.accounted = True

    def _read_scanned(self, keys, unread):
        """The documents under `keys` without the `unread` vectors, accounted for as a scan."""
        self.account_scan()
        self.omitted |= unread.keys()
        openings = tuple(unread.values())
        rows = []
        for key in checked(keys):
            if (row := self.fetched.get(key)) is None and (data := self._body(key)) is not None:
                row = json.loads(without_members(data, openings))
            if row is not None:
                rows.append(row)
        return rows

    def _first_ordered(self, part, schema, unread):
        """The documents on the page of an attribute sort, or None when the index cannot tell.

        They are the first offset + limit documents of the order that rank() gives to all matches.
        rank() orders any subset the same way, so it returns the same page for them. The filter
        still runs on them and, as the index selected precisely its matches, drops none.
        """
        if not self.covered or attributes.needs_corpus(part):
            return None
        if (order := self.ranges.order(part.get("rank_by"))) is None:
            return None
        needed = _rows_needed(part, schema)
        if needed is None or needed > attributes.candidate_cap(index_settings.filter_budget, self.count):
            return None
        walked, allowed = ordered.Span(order.field, missing=True), None
        if (expr := part.get("filters")) is not None:
            found = self.ranges.single(expr)
            if found is not None and found.field == order.field:
                walked = found
            else:
                allowed = attributes.matching_keys(self, expr, schema, self.ranges)
                if allowed is None or needed * self.count > WALKED_PER_READ * len(allowed) ** 2:
                    return None
        return self._read_scanned(self.ranges.first_keys(order, needed, walked, allowed), unread)

    def _aggregate_rows(self, part, schema):
        """Rows for an aggregation holding only the attributes it reads, or None to read documents.

        An aggregation reaches an attribute only through its name in the request (see
        unread_vectors), so if the index holds every value of the named ones, the engine computes the
        same from these rows, in the key order of a scan, as from the documents. This still visits
        every document, but its attributes only, not its text.
        """
        if not self.covered or "aggregate_by" not in part:
            return None
        posted = attributes.fields(schema)
        names = mentioned(part) & schema.keys() - {"id"}
        kinds = [self.ranges.kind(name) or posted.get(name, "[]") for name in names]
        if any(kind.startswith("[]") for kind in kinds):
            return None
        keys = attributes.candidates(self, part, schema, attributes.MATCHING_KEY_BUDGET, self.ranges)
        if keys is None:
            keys = bulk.keys(self.db, "docs WHERE name=?", (self.name,))
        if not self._columns_pay_off(len(keys), len(names)):
            return None
        keys = sorted(keys)
        columns = {}
        for name in names:
            if (column := self._column(name, keys, posted)) is None:
                return None
            columns[name] = column
        identity = int if type_of(schema.get("id")) == "uint" else str
        rows = [{"id": identity(key)} for key in checked(keys)]
        for name, column in columns.items():
            for key, row in zip(keys, rows, strict=True):
                row[name] = column.get(key)
        self.account_scan()
        return rows

    def _columns_pay_off(self, matches, columns):
        """Whether reading whole index columns costs less than the documents a query would read."""
        few = matches <= attributes.candidate_cap(index_settings.filter_budget, self.count)
        reading = matches * READ_COST if few else self.count * SCAN_COST
        return matches + columns * self.count <= reading

    def _column(self, name, keys, posted):
        """{key: value} of an indexed scalar, or None if too many of `keys` have an unposted value."""
        if self.ranges.kind(name):
            return dict(checked(self.ranges.values(name)))
        column = dict(checked(attributes.values(self, name)))
        if attributes.may_be_unposted(posted[name]):
            missing = [key for key in keys if key not in column]
            if len(missing) > attributes.candidate_cap(index_settings.filter_budget, self.count):
                return None
            openings = tuple(unread_vectors({}, self.info["schema"]).values())
            for key in checked(missing):
                column[key] = json.loads(without_members(self._body(key), openings)).get(name)
        return column

    def _scan_partial(self, unread):
        """Read every document, decoding all but the `unread` vectors.

        Most of a document with vectors is their text, and parsing it is most of a scan.
        """
        openings = tuple(unread.values())
        rows = []
        size = 0
        sql = "SELECT key,body FROM docs JOIN payloads USING(pid) WHERE name=?"
        for key, body in checked(self.db.execute(sql, (self.name,))):
            data = self.codec.open(key, body)
            size += len(data)
            rows.append(json.loads(without_members(data, openings)))
        self.partial = frozenset(unread), rows
        self.omitted |= unread.keys()
        self.examined, self.size, self.accounted = len(rows), size, True
        return rows

    def complete(self, rows, wanted):
        """`rows` with every attribute that `wanted(name)` selects.

        They are read again if they may lack such a vector (`omitted`) or if one is a stub, a row
        that has only its ID (text_index.select). A document without other attributes looks like a
        stub too; reading it again returns the same row and is not billed twice.
        """
        if not any(map(wanted, self.omitted)) and all(len(row) > 1 for row in rows):
            return rows
        vectors = unread_vectors({}, self.info["schema"])
        unwanted = {name: opening for name, opening in vectors.items() if not wanted(name)}
        keys = [str(row["id"]) for row in rows]
        read = self.fetch(keys, unwanted)
        return [read[key] for key in keys]

    def lookup(self, ids):
        """Rows by id for the ids that exist, without a scan unless one already happened."""
        if self.scanned is not None:
            by_id = {row["id"]: row for row in self.scanned}
            return {key: by_id[key] for key in ids if key in by_id}
        rows = self.fetch([str(key) for key in ids])
        return {key: rows[str(key)] for key in ids if rows.get(str(key), {}).get("id") == key}

    def all(self):
        """Every row, scanned once and cached."""
        if self.scanned is None:
            self.scanned = []
            # A scan reads every document once, including any fetched by key before it.
            self.fetched.clear()
            self.partial = None
            self.accounted = True
            self.examined = self.size = 0
            for row, length in self.store.scan(self.db, self.name):
                self.scanned.append(row)
                self.examined += 1
                self.size += length
            self.by_key = {str(row["id"]): row for row in self.scanned}
        return self.scanned

    @property
    def count(self):
        """Number of documents: from index_meta when indexed, else by scanning."""
        if self.indexed:
            return self.db.execute("SELECT docs FROM index_meta WHERE name=?", (self.name,)).fetchone()[
                0
            ]
        if self.partial is not None:
            return len(self.partial[1])
        return len(self.all())
