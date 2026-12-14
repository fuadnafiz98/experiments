"""Row sources: the documents each query part is evaluated over."""

from functools import cached_property


class ListSource:
    """Every decoded row of a namespace snapshot."""

    def __init__(self, rows, size=0):
        self.rows = rows
        self.size = size

    def select(self, part, schema, metric):
        return self.rows, self.rows

    @cached_property
    def _by_id(self):
        return {row["id"]: row for row in self.rows}

    def lookup(self, ids):
        return {key: self._by_id[key] for key in ids if key in self._by_id}

    def all(self):
        return self.rows

    @property
    def count(self):
        return len(self.rows)

    @property
    def examined(self):
        return len(self.rows)
