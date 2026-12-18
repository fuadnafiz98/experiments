"""Maintain BM25 postings and plan bounded, exact full-text queries."""

from collections import Counter
from itertools import batched

from .attributes import filter_keys
from .ranking import BM25Corpus, BM25Field, _bm25_query, rank
from .schema import type_of
from .text import tokenize

TABLES = {
    "postings": "field,term,key,tf,len",
    "text_lengths": "field,key,len",
    "text_totals": "field,len",
}
DDL = """
CREATE TABLE IF NOT EXISTS postings(
    name TEXT REFERENCES namespaces ON DELETE CASCADE,
    field TEXT NOT NULL, term TEXT NOT NULL, key TEXT NOT NULL, tf INTEGER NOT NULL,
    len INTEGER NOT NULL, PRIMARY KEY(name, field, term, key)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS postings_keys ON postings(name, key);
CREATE TABLE IF NOT EXISTS text_lengths(
    name TEXT REFERENCES namespaces ON DELETE CASCADE,
    field TEXT NOT NULL, key TEXT NOT NULL, len INTEGER NOT NULL,
    PRIMARY KEY(name, field, key)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS text_lengths_keys ON text_lengths(name, key);
CREATE TABLE IF NOT EXISTS text_totals(
    name TEXT REFERENCES namespaces ON DELETE CASCADE,
    field TEXT NOT NULL, len INTEGER NOT NULL, PRIMARY KEY(name, field)
) WITHOUT ROWID;
"""


def fields(schema):
    return {
        field: config
        for field, spec in schema.items()
        if isinstance(spec, dict) and (config := spec.get("full_text_search")) not in (None, False)
    }


def entries(row, indexed):
    key = str(row["id"])
    for field in row.keys() & indexed.keys():
        words = Counter(tokenize(row[field], indexed[field]))
        if words:
            yield field, key, words, words.total()


def _totals(db, name, totals):
    db.executemany(
        """INSERT INTO text_totals VALUES(?,?,?) ON CONFLICT(name,field)
        DO UPDATE SET len=len+excluded.len""",
        ((name, field, length) for field, length in totals.items() if length),
    )
    db.execute("DELETE FROM text_totals WHERE name=? AND len=0", (name,))


def insert(db, name, indexed, rows):
    if not indexed:
        return
    lengths = []
    totals = Counter()

    def postings():
        for row in rows:
            for field, key, words, length in entries(row, indexed):
                lengths.append((name, field, key, length))
                totals[field] += length
                for term, frequency in words.items():
                    yield name, field, term, key, frequency, length

    db.executemany("INSERT INTO postings VALUES(?,?,?,?,?,?)", postings())
    db.executemany("INSERT INTO text_lengths VALUES(?,?,?,?)", lengths)
    if totals:
        _totals(db, name, totals)


def update(store, db, name, old_schema, schema, deleted, changed):
    old, indexed = fields(old_schema), fields(schema)
    if old:
        reset = [(name, field) for field, config in old.items() if indexed.get(field) != config]
        for table in TABLES:
            db.executemany(f"DELETE FROM {table} WHERE name=? AND field=?", reset)
        totals = Counter()
        for key in (*deleted, *changed):
            args = (name, str(key))
            for field, length in db.execute(
                """DELETE FROM text_lengths INDEXED BY text_lengths_keys
                WHERE name=? AND key=? RETURNING field,len""",
                args,
            ):
                totals[field] -= length
            # SQLite otherwise sometimes scans all postings in a namespace for each key.
            db.execute("DELETE FROM postings INDEXED BY postings_keys WHERE name=? AND key=?", args)
        if totals:
            _totals(db, name, totals)
    insert(db, name, indexed, changed.values())
    populate = {
        field: config
        for field, config in indexed.items()
        if field in old_schema and old.get(field) != config
    }
    if populate:
        insert(
            db, name, populate, (row for row in store.documents(db, name) if row["id"] not in changed)
        )


class _Fallback(Exception):
    pass


def _leaves(expr, depth=0):
    if depth >= 64 or not isinstance(expr, (list, tuple)) or not expr or not isinstance(expr[0], str):
        raise _Fallback
    op = expr[0]
    if op in {"Sum", "Max"} and len(expr) == 2 and isinstance(expr[1], (list, tuple)) and expr[1]:
        for child in expr[1]:
            yield from _leaves(child, depth + 1)
    elif op == "Product" and len(expr) == 3:
        if type(expr[1]) is float or type(expr[1]) is int:
            yield from _leaves(expr[2], depth + 1)
        elif type(expr[2]) is float or type(expr[2]) is int:
            yield from _leaves(expr[1], depth + 1)
        else:
            raise _Fallback
    elif len(expr) in (3, 4) and expr[1] == "BM25" and op not in {"Dist", "Saturate", "Decay"}:
        yield expr
    else:
        raise _Fallback


def _lookup(source, field, term, budget, filtered):
    db = source.db
    args = (source.name, field, term)
    if filtered is None:
        rows = db.execute(
            "SELECT key,tf,len FROM postings WHERE name=? AND field=? AND term=? LIMIT ?",
            (*args, budget + 1),
        ).fetchall()
        if len(rows) > budget:
            raise _Fallback
        return rows, len(rows), budget - len(rows)
    budget -= len(filtered)
    if budget < 0:
        raise _Fallback
    frequency = db.execute(
        "SELECT count(*) FROM postings WHERE name=? AND field=? AND term=?", args
    ).fetchone()[0]
    rows = []
    for keys in batched(filtered, 500):
        placeholders = ",".join("?" for _ in keys)
        rows.extend(
            db.execute(
                f"SELECT key,tf,len FROM postings WHERE name=? AND field=? AND term=? AND key IN ({placeholders})",
                (*args, *keys),
            )
        )
    return rows, frequency, budget


def _load(source, terms, schema, budget, filtered):
    stats = {}
    ids = set()
    numeric = type_of(schema.get("id")) == "uint"
    for field, queries in terms.items():
        stored = source.db.execute(
            "SELECT len FROM text_totals WHERE name=? AND field=?", (source.name, field)
        ).fetchone()
        stats[field] = field_stats = BM25Field(0 if stored is None else stored[0], Counter(), {}, {})
        for term in queries:
            rows, frequency, budget = _lookup(source, field, term, budget, filtered)
            field_stats.frequencies[term] = frequency
            for key, tf, length in rows:
                key = int(key) if numeric else key
                field_stats.documents.setdefault(key, Counter())[term] = tf
                field_stats.lengths[key] = length
                ids.add(key)
    return ids, BM25Corpus(source.count, stats)


def select(source, part, schema, metric, budget, attribute_cap):
    if part.keys() & {
        "compute_attributes",
        "aggregate_by",
        "group_by",
    }:
        return None
    from .query import _parse_limit

    expr = part.get("rank_by")
    try:
        field_terms = {}
        for field, _, query, *options in _leaves(expr):
            _, terms, prefix, *_ = _bm25_query(field, query, schema, *options)
            if prefix is not None:
                raise _Fallback
            field_terms.setdefault(field, set()).update(terms)
        limit, offset, per = _parse_limit(part, schema, required=True)
        if per is not None or sum(map(len, field_terms.values())) > budget:
            raise _Fallback
        filtered = None
        if part.get("filters") is not None:
            cap = min(attribute_cap, max(1, source.count // 4))
            filtered = filter_keys(source, part["filters"], schema, cap)
            if filtered is None:
                raise _Fallback
        ids, corpus = _load(source, field_terms, schema, budget, filtered)
        if filtered is None:
            ranked = rank([{"id": key} for key in ids], expr, schema, metric, corpus=corpus)
            keys = [str(row["id"]) for row, _ in ranked[: limit + offset]]
        else:
            keys = sorted(str(key) for key in ids)
    except (_Fallback, ValueError):
        # The exhaustive path preserves the engine's validation order.
        return None
    rows = source.fetch(keys)
    return list(rows.values()), corpus
