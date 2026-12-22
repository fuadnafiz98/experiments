"""Row sources: the documents each query part is evaluated over."""

import json
from functools import cached_property

from . import ann, attributes, index, text_index
from .config import index_settings
from .deadline import check, checked
from .layout import Codec, read_layout
from .schema import _DENSE, type_of

# Query options that name attributes only to choose what a hit returns; see unread_vectors.
PROJECTIONS = {"include_attributes", "exclude_attributes"}


def payload_totals(db, name):
    """Count documents and stored bytes without transferring payloads into Python."""
    return db.execute(
        "SELECT count(*),coalesce(sum(length(body)),0) FROM docs JOIN payloads USING(pid) WHERE name=?",
        (name,),
    ).fetchone()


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
        self.examined = self.size = self.vectors = 0
        self.fetched = {}
        self.scanned = None
        # (names of the vectors left out, every row without them) after a partial scan.
        self.partial = None
        # Vector attributes that rows handed out by scan() may lack.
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

    def fetch(self, keys):
        """Documents by stored key, with point lookups."""
        if self.scanned is not None:
            return {key: self.by_key[key] for key in keys if key in self.by_key}
        for key in checked(keys):
            if key not in self.fetched:
                row = None
                if (data := self._body(key)) is not None:
                    row = json.loads(data)
                    if not self.accounted:
                        self.examined += 1
                        self.size += len(data)
                self.fetched[key] = row
        return {key: self.fetched[key] for key in keys if self.fetched[key] is not None}

    def select(self, part, schema, metric):
        """(candidate rows, rows) for a query part: index candidates when exact, else every row."""
        if self.indexed:
            if part.get("filters") is not None:
                cap = attributes.candidate_cap(index_settings.attribute_cap, self.count)
                keys = attributes.candidates(self, part, schema, cap)
                if keys is not None:
                    rows = list(self.fetch(sorted(keys)).values())
                    return rows, rows
            if (
                selected := text_index.select(
                    self,
                    part,
                    schema,
                    metric,
                    index_settings.posting_budget,
                    index_settings.attribute_cap,
                )
            ) is not None:
                return selected
            try:
                rows = ann.select(self, part, schema, metric)
                return rows, rows
            except ann.Fallback:
                pass
        rows = self.scan(part, schema)
        return rows, rows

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
        Unlike the smaller candidate sets of select(), these replace a scan and are billed as one.
        """
        if not self.indexed or part.get("filters") is None:
            return None
        cap = attributes.candidate_cap(index_settings.filter_budget, self.count)
        keys = attributes.candidates(self, part, schema, cap)
        if keys is None:
            return None
        if not self.accounted:
            self.count_all()
            self.accounted = True
        self.omitted |= unread.keys()
        openings = tuple(unread.values())
        rows = []
        for key in checked(sorted(keys)):
            if (row := self.fetched.get(key)) is None and (data := self._body(key)) is not None:
                row = json.loads(without_members(data, openings))
            if row is not None:
                rows.append(row)
        return rows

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
        """`rows` with every attribute, if scan() may have left out a vector `wanted(name)` selects."""
        if not any(map(wanted, self.omitted)):
            return rows
        keys = [str(row["id"]) for row in rows]
        full = self.fetch(keys)
        return [full[key] for key in keys]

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
