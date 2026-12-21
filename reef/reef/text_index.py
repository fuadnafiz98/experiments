"""Maintain BM25 postings and plan bounded, exact full-text queries."""

from collections import Counter
from heapq import merge
from itertools import batched, groupby, islice
from operator import itemgetter

import numpy as np

from .attributes import candidate_cap, fields_to_backfill, filter_keys, scalar_equality_keys
from .deadline import check, checked
from .filters import candidate_safe
from .ranking import BM25Corpus, BM25Field, _bm25_query, bm25_page, bm25_term_scores, rank
from .schema import type_of
from .text import tokenize

# Deeper rank expressions are left to the exhaustive engine.
MAX_EXPRESSION_DEPTH = 64
# Keys per `IN (...)` lookup, well below SQLite's bound on statement parameters.
KEY_BATCH = 500
# Documents ranked per streaming step (at least the rows the page needs).
MIN_STREAM_BATCH = 1024
# Postings scored per vectorised step when a single term is streamed.
VECTOR_BATCH = 8192
# A single-field query with more distinct terms is not streamed.
MAX_STREAM_TERMS = 256
# Bound work before falling back to an equality stream or a full scan.
MAX_FILTER_POSTINGS = 4096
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
    """Fields with full-text search enabled, mapped to their tokenizer configuration."""
    return {
        field: config
        for field, spec in schema.items()
        if isinstance(spec, dict) and (config := spec.get("full_text_search")) not in (None, False)
    }


def entries(row, indexed):
    """(field, key, term counts, token count) for each non-empty full-text field of a row."""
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
    """Add BM25 postings, lengths and totals for `rows`."""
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
    """Maintain BM25 postings for one write; `old_schema` is {} when the write created the namespace."""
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
    if populate := fields_to_backfill(old, indexed, old_schema):
        insert(
            db, name, populate, (row for row in store.documents(db, name) if row["id"] not in changed)
        )


class _Fallback(Exception):
    pass


class _PostingBudgetExceeded(_Fallback):
    pass


def _leaves(expr, depth=0):
    if (
        depth >= MAX_EXPRESSION_DEPTH
        or not isinstance(expr, (list, tuple))
        or not expr
        or not isinstance(expr[0], str)
    ):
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
            raise _PostingBudgetExceeded
        return rows, len(rows), budget - len(rows)
    budget -= len(filtered)
    if budget < 0:
        raise _Fallback
    frequency = _frequency(db, *args)
    rows = []
    for keys in checked(batched(filtered, KEY_BATCH), interval=1):
        rows.extend(_postings_by_key(db, *args, keys))
    return rows, frequency, budget


def _postings_by_key(db, name, field, term, keys):
    placeholders = ",".join("?" for _ in keys)
    return db.execute(
        f"SELECT key,tf,len FROM postings WHERE name=? AND field=? AND term=? AND key IN ({placeholders})",
        (name, field, term, *keys),
    )


def _frequency(db, name, field, term):
    return db.execute(
        "SELECT count(*) FROM postings WHERE name=? AND field=? AND term=?", (name, field, term)
    ).fetchone()[0]


def _total(db, name, field):
    stored = db.execute("SELECT len FROM text_totals WHERE name=? AND field=?", (name, field)).fetchone()
    return stored[0] if stored is not None else 0


def _load(source, terms, schema, budget, filtered):
    stats = {}
    ids = set()
    numeric = type_of(schema.get("id")) == "uint"
    for field, queries in terms.items():
        stats[field] = field_stats = BM25Field(_total(source.db, source.name, field), Counter(), {}, {})
        for term in checked(queries, interval=1):
            rows, frequency, budget = _lookup(source, field, term, budget, filtered)
            field_stats.frequencies[term] = frequency
            for key, tf, length in checked(rows):
                key = int(key) if numeric else key
                field_stats.documents.setdefault(key, {})[term] = tf
                field_stats.lengths[key] = length
                ids.add(key)
    return ids, BM25Corpus(source.count, stats)


def _documents(db, name, field, terms):
    def postings(term):
        for key, tf, length in db.execute(
            "SELECT key,tf,len FROM postings WHERE name=? AND field=? AND term=? ORDER BY key",
            (name, field, term),
        ):
            yield key, term, tf, length

    merged = merge(*(postings(term) for term in terms), key=itemgetter(0))
    for key, hits in groupby(merged, key=itemgetter(0)):
        words = Counter()
        for _, term, tf, length in hits:
            words[term] = tf
        yield key, words, length


def _filtered_documents(db, name, field, terms, filtered):
    for keys in checked(batched(filtered, KEY_BATCH), interval=1):
        documents = {}
        lengths = {}
        for term in terms:
            for key, tf, length in _postings_by_key(db, name, field, term, keys):
                documents.setdefault(key, Counter())[term] = tf
                lengths[key] = length
        yield from ((key, words, lengths[key]) for key, words in documents.items())


def _page_candidates(scores, needed):
    """Indices of the nonzero scores that can be among the `needed` best of their batch.

    Everything scoring below the batch's needed-th best nonzero score has `needed` entries of the
    same batch strictly ahead of it, so it can never reach the page. Ties with that score are kept
    because their order depends on the ID.
    """
    nonzero = np.flatnonzero(scores != 0)
    if len(nonzero) > needed:
        values = scores[nonzero]
        threshold = np.partition(values, len(values) - needed)[len(values) - needed]
        nonzero = nonzero[values >= threshold]
    return nonzero


def _single_term_winners(db, name, expr, term, corpus, schema, numeric, needed):
    """The first `needed` (key, score, tf, length) of one term's postings in rank() order.

    rank() orders nonzero scores by descending score, then typed ID. Scores are computed in
    vectorised batches by bm25_term_scores, which equals _bm25 bit for bit, and only the
    candidates of each batch (see _page_candidates) are compared in Python.
    """
    cursor = db.execute(
        "SELECT key,tf,len FROM postings WHERE name=? AND field=? AND term=?", (name, expr[0], term)
    )
    best = []
    while batch := cursor.fetchmany(VECTOR_BATCH):
        check()
        keys, frequencies, lengths = zip(*batch)
        scores = bm25_term_scores(
            np.array(frequencies, dtype=np.float64),
            np.array(lengths, dtype=np.float64),
            corpus,
            expr,
            schema,
        )
        best.extend(
            (-float(scores[i]), int(keys[i]) if numeric else keys[i], frequencies[i], lengths[i])
            for i in _page_candidates(scores, needed)
        )
        best = sorted(best)[:needed]
    return [(key, -negative, tf, length) for negative, key, tf, length in best]


def _stream(source, expr, terms, schema, metric, needed, filtered=None):
    field = expr[0]
    db, name = source.db, source.name
    stats = BM25Field(
        _total(db, name, field),
        Counter({term: _frequency(db, name, field, term) for term in terms}),
        {},
        {},
    )
    corpus = BM25Corpus(source.count, {field: stats})
    numeric = type_of(schema.get("id")) == "uint"
    if filtered is None and len(terms) == 1:
        (term,) = terms
        winners = _single_term_winners(db, name, expr, term, corpus, schema, numeric, needed)
        stats.documents = {key: Counter({term: tf}) for key, _, tf, _ in winners}
        stats.lengths = {key: length for key, _, _, length in winners}
        return [str(key) for key, _, _, _ in winners], corpus
    if filtered is None:
        # An ordered cursor per term avoids sorting all postings into a temporary table.
        docs = _documents(db, name, field, terms)
    else:
        docs = _filtered_documents(db, name, field, terms, filtered)
    documents = ((int(key) if numeric else key, words, length) for key, words, length in docs)
    winners = []

    def order(hit):
        key, score, _, _ = hit
        return -score, key

    for batch in checked(batched(documents, max(MIN_STREAM_BATCH, needed)), interval=1):
        stats.documents = {key: words for key, words, _ in batch}
        stats.lengths = {key: length for key, _, length in batch}
        rows = [{"id": key} for key, _, _ in batch]
        ranked = rank(rows, expr, schema, metric, corpus=corpus)
        hits = (
            (key, score, stats.documents[key], stats.lengths[key])
            for row, score in ranked
            for key in (row["id"],)
        )
        winners = list(islice(merge(winners, hits, key=order), needed))
    stats.documents = {key: words for key, _, words, _ in winners}
    stats.lengths = {key: length for key, _, _, length in winners}
    return [str(key) for key, _, _, _ in winners], corpus


def select(source, part, schema, metric, budget, attribute_cap):
    """(rows, BM25Corpus) holding every row that can reach the page, or None when the query needs the scan."""
    if part.keys() & {
        "compute_attributes",
        "aggregate_by",
        "group_by",
    }:
        return None
    try:
        keys, corpus = _select_keys(source, part, schema, metric, budget, attribute_cap)
    except (_Fallback, ValueError):
        # The exhaustive path preserves the engine's validation order.
        return None
    return list(source.fetch(keys).values()), corpus


def _select_keys(source, part, schema, metric, budget, attribute_cap):
    from .query import _parse_limit

    expr = part.get("rank_by")
    field_terms = {}
    for field, _, query, *options in _leaves(expr):
        _, terms, prefix, *_ = _bm25_query(field, query, schema, *options)
        if prefix is not None:
            raise _Fallback
        field_terms.setdefault(field, set()).update(terms)
    limit, offset, per = _parse_limit(part, schema, required=True)
    if per is not None or sum(map(len, field_terms.values())) > budget:
        raise _Fallback
    needed = limit + offset
    stream_terms = None
    if len(expr) in (3, 4) and expr[1] == "BM25" and len(field_terms[expr[0]]) <= MAX_STREAM_TERMS:
        stream_terms = field_terms[expr[0]]

    filtered = None
    if (filters := part.get("filters")) is not None:
        count = source.count
        filtered = filter_keys(source, filters, schema, candidate_cap(attribute_cap, count))
        if filtered is None:
            if stream_terms is not None:
                stream_filter = scalar_equality_keys(source, filters, schema)
                if stream_filter is not None:
                    return _stream(source, expr, stream_terms, schema, metric, needed, stream_filter)
            if not candidate_safe(filters, schema):
                raise _Fallback
            # For rare terms, fetch only scored candidates. The query engine
            # applies the complete filter before ranking and taking the page.
            posting_limit = min(budget, candidate_cap(MAX_FILTER_POSTINGS, count))
            ids, corpus = _load(source, field_terms, schema, posting_limit, None)
            return sorted(map(str, ids)), corpus

    try:
        ids, corpus = _load(source, field_terms, schema, budget, filtered)
    except _PostingBudgetExceeded:
        if stream_terms is None:
            raise
        return _stream(source, expr, stream_terms, schema, metric, needed)
    if filtered is not None:
        return sorted(map(str, ids)), corpus
    if stream_terms is not None:
        return bm25_page(ids, corpus, expr, schema, needed), corpus
    ranked = rank([{"id": key} for key in ids], expr, schema, metric, corpus=corpus)
    return [str(row["id"]) for row, _ in ranked[:needed]], corpus
