"""Row sources: the documents each query part is evaluated over."""

import json
from functools import cached_property

from . import ann, attributes, index, text_index
from .config import index_settings
from .deadline import check, checked
from .layout import Codec, read_layout


def payload_totals(db, name):
    """Count documents and stored bytes without transferring payloads into Python."""
    return db.execute(
        "SELECT count(*),coalesce(sum(length(body)),0) FROM docs JOIN payloads USING(pid) WHERE name=?",
        (name,),
    ).fetchone()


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

    def count_all(self):
        """Account for the same rows and bytes as a full unencrypted scan.

        One SQL statement, so the query deadline is checked before it starts and after it returns.
        """
        check()
        self.examined, self.size = payload_totals(self.db, self.name)
        check()
        return self.examined

    def fetch(self, keys):
        """Documents by stored key, with point lookups."""
        if self.scanned is not None:
            return {key: self.by_key[key] for key in keys if key in self.by_key}
        for key in checked(keys):
            if key not in self.fetched:
                found = self.db.execute(
                    "SELECT body FROM docs JOIN payloads USING(pid) WHERE name=? AND key=?",
                    (self.name, key),
                ).fetchone()
                row = None
                if found:
                    data = self.codec.open(key, found[0])
                    row = json.loads(data)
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
        return self.all(), self.all()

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
        return len(self.all())
