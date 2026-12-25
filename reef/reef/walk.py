"""The first page of an attribute sort over the documents that a predicate selects.

Starting from the keys of a filter costs less than testing all entries if it matches fewer than one
document in SELECTIVE.
"""

from . import bulk, ordered
from .config import index_settings

SELECTIVE = 8


def by_value(table):
    """The hint to read `ordered` or `attrs` by primary key, which has the values in order.

    SQLite sometimes prefers the index by key, for example if IDs are sorted by their length, and
    then sorts the entries of every attribute.
    """
    return f"INDEXED BY sqlite_autoindex_{table}_1"


def selective(predicate, documents):
    """Whether to start from the keys of the predicate instead of from the entries it tests."""
    counted = predicate.estimate <= index_settings.filter_budget
    return counted and predicate.estimate * SELECTIVE < documents


class FilteredReader(ordered.Reader):
    """The ordered index as if the namespace had only the documents an exact predicate selects.

    Only first_keys() is meant to be called, for a Span that no selected document is outside of:
    kind() and count() still answer for the namespace.
    """

    def __init__(self, source, predicate):
        super().__init__(source.db, source.name, source.info["schema"], source.count)
        self.predicate = predicate
        self.members = predicate.members() if selective(predicate, self.docs) else None
        self._absent = {}

    def absent(self, field):
        """How many of the documents have no value for `field`."""
        return len(self.absent_keys(field)) if super().absent(field) else 0

    def absent_keys(self, field):
        """Keys of the documents without a value for the indexed `field`."""
        if field not in self._absent:
            self._absent[field] = self._read_absent_keys(field)
        return self._absent[field]

    def _read_absent_keys(self, field):
        if self.members is None:
            condition, params = self.predicate.probe("docs.key")
            table, params = f"docs WHERE docs.name=? AND {condition}", [self.name, *params]
            key = "docs.key"
        else:
            rows, params = self.members
            table, key = f"({rows}) AS matching WHERE 1", "matching.key"
        absent = f"""{table} AND NOT EXISTS (SELECT 1 FROM ordered AS entry INDEXED BY ordered_keys
            WHERE entry.name=? AND entry.key={key} AND entry.field=?)"""
        return set(bulk.keys(self.db, absent, (*params, self.name, field)))

    def _walk(self, found, descending):
        """(sortable value, key) of the documents that have a value for the field, in value order."""
        direction = "DESC" if descending else "ASC"
        if self.members is None:
            return self._test_entries(found, direction)
        rows, params = self.members
        if self._is_key(found.field):
            return self.db.execute(f"SELECT key,key FROM ({rows}) ORDER BY key {direction}", params)
        return self.db.execute(
            f"""SELECT entry.value,entry.key FROM ({rows}) AS matching
                CROSS JOIN ordered AS entry INDEXED BY ordered_keys
                ON entry.name=? AND entry.key=matching.key AND entry.field=?
                ORDER BY entry.value {direction}""",
            (*params, self.name, found.field),
        )

    def _test_entries(self, found, direction):
        if self._is_key(found.field):
            condition, params = self.predicate.probe("docs.key")
            return self.db.execute(
                f"SELECT key,key FROM docs WHERE name=? AND {condition} ORDER BY key {direction}",
                (self.name, *params),
            )
        within, operands = ordered._sql(found.conditions)
        condition, params = self.predicate.probe("ordered.key")
        return self.db.execute(
            f"""SELECT value,key FROM ordered {by_value("ordered")}
                WHERE name=? AND field=?{within} AND {condition} ORDER BY value {direction}""",
            (self.name, found.field, *operands, *params),
        )


def two_sorts(reader, rank_by):
    """The two (attribute, direction) pairs that `rank_by` sorts by, or None if it is something else.

    Both attributes need to be in the ordered index. A last sort by ascending ID only repeats how
    ties are broken.
    """
    if not isinstance(rank_by, list) or not all(isinstance(pair, list) for pair in rank_by):
        return None
    pairs = rank_by[:-1] if rank_by[2:] == [["id", "asc"]] else rank_by
    sorts = len(pairs) == 2 and all(
        len(pair) == 2 and isinstance(pair[0], str) and pair[1] in ("asc", "desc") for pair in pairs
    )
    return pairs if sorts and all(reader.kind(field) for field, _ in pairs) else None


def first_by_two(source, sorts, needed, uint_ids, predicate=None):
    """Keys of the first `needed` documents sorted by two attributes and then by ascending ID.

    A missing value sorts below every value, as in SQLite and in rank(). The documents with a value
    of the first attribute are read in the order of the index, so SQLite sorts only the documents
    that tie on it, and stops after the last one that is needed. If the filter is selective, SQLite
    looks up its documents and sorts them all.

    Decimal IDs without leading zeros sort by their length, then by their digits.
    """
    (first, way), (second, second_way) = sorts
    ties = "length({0}),{0}" if uint_ids else "{0}"
    rows, params = predicate.members() if predicate else (None, [])
    few = predicate is not None and selective(predicate, source.count)

    def read(table, where, operands, order, key, count):
        """Read keys in the order of the sort.

        The + before the key keeps SQLite from looking up every matching key instead of following
        the order.
        """
        matching = f" AND {'' if few else '+'}{key} IN ({rows})" if rows else ""
        sql = f"""SELECT {key} AS key FROM {table} LEFT JOIN ordered AS other INDEXED BY ordered_keys
            ON other.name=? AND other.key={key} AND other.field=?
            WHERE {where}{matching}
            ORDER BY {order}other.value {second_way},{ties.format(key)} LIMIT ?"""
        values = (source.name, second, *operands, *params, count)
        return bulk.columns(source.db, sql, values, ["key"])[0]

    def valued(count):
        where, operands = "entry.name=? AND entry.field=?", (source.name, first)
        table = f"ordered AS entry {'INDEXED BY ordered_keys' if few else by_value('ordered')}"
        return read(table, where, operands, f"entry.value {way},", "entry.key", count)

    def absent(count):
        if not source.ranges.absent(first):
            return []
        where = """docs.name=? AND NOT EXISTS (SELECT 1 FROM ordered AS entry INDEXED BY ordered_keys
            WHERE entry.name=docs.name AND entry.key=docs.key AND entry.field=?)"""
        return read("docs", where, (source.name, first), "", "docs.key", count)

    parts = (absent, valued) if way == "asc" else (valued, absent)
    page = []
    for part in parts:
        if len(page) < needed:
            page += part(needed - len(page))
    return page
