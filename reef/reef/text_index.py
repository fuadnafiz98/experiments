"""Maintain BM25 postings and plan bounded, exact full-text queries."""

from collections import Counter
from contextlib import closing
from heapq import merge
from itertools import batched, count, groupby, islice
from operator import itemgetter

import numpy as np

from . import bulk
from .attributes import (
    candidate_cap,
    fields_to_backfill,
    filter_keys,
    needs_corpus,
    scalar_equality_keys,
)
from .config import index_settings
from .deadline import check, checked
from .filters import candidate_safe
from .ranking import BM25Corpus, BM25Field, BM25Union, _bm25_query, bm25_page, bm25_term_scores, rank
from .schema import type_of
from .text import tokenize

# Deeper rank expressions are left to the exhaustive engine.
MAX_EXPRESSION_DEPTH = 64
# Keys per `IN (...)` lookup, well below SQLite's bound on statement parameters.
KEY_BATCH = 500
# Documents ranked per streaming step (at least the rows the page needs).
MIN_STREAM_BATCH = 1024
# Postings scored per vectorised step of a streamed query. NumPy releases the interpreter lock in
# every operation on more than 500 elements, so with four queries at once 512 was up to 25% slower.
VECTOR_BATCH = 2048
# Postings of one streamed query that may be ranked in memory; above it, documents are merged one by
# one. Measured peak: up to 220 bytes per posting (distinct 36-character IDs: string, dictionary entry,
# slot, array elements), so about 110 MB per query and under 1 GB for the default 8 concurrent ones.
MAX_UNION_POSTINGS = 500_000
# A single-field query with more distinct terms is not streamed.
MAX_STREAM_TERMS = 256
# Bound work before falling back to an equality stream or a full scan.
MAX_FILTER_POSTINGS = 4096
# A posting as it is read, and one term's postings as a source for bulk.pages.
POSTING = "key", "tf", "len"
TERM = "postings WHERE name=? AND field=? AND term=?"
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
        # Closed here, also when a statement fails: SQLite refuses it on any other thread.
        with closing(store.documents(db, name)) as rows:
            insert(db, name, populate, (row for row in rows if row["id"] not in changed))


class _Fallback(Exception):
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
        rows = []
        for page in bulk.pages(db, TERM, args, POSTING, limit=budget + 1):
            rows.extend(zip(*page, strict=True))
        if len(rows) > budget:
            raise _Fallback
        return rows, len(rows), budget - len(rows)
    frequency = _frequency(db, *args)
    rows = []
    for keys in checked(batched(filtered, KEY_BATCH), interval=1):
        rows.extend(zip(*_postings_by_key(db, *args, keys), strict=True))
    budget -= len(filtered if "term-budget" in index_settings.disabled else rows)
    if budget < 0:
        raise _Fallback
    return rows, frequency, budget


def _over_budget(db, name, field, terms, budget):
    """Whether the terms have more than ``budget`` postings together, reading at most one more."""
    for term in checked(terms, interval=1):
        budget -= db.execute(
            "SELECT count(*) FROM (SELECT 1 FROM postings WHERE name=? AND field=? AND term=? LIMIT ?)",
            (name, field, term, budget + 1),
        ).fetchone()[0]
        if budget < 0:
            return True
    return False


def _postings_by_key(db, name, field, term, keys):
    """(keys, term frequencies, lengths) of one term's postings for at most KEY_BATCH keys."""
    placeholders = ",".join("?" for _ in keys)
    sql = f"SELECT key,tf,len FROM {TERM} AND key IN ({placeholders})"
    return bulk.columns(db, sql, (name, field, term, *keys), POSTING)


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
    # The merge holds a page of every term, so together they are as large as one page.
    size = max(1, bulk.PAGE // len(terms))

    def postings(term):
        for page in bulk.pages(db, TERM, (name, field, term), POSTING, size=size):
            for key, tf, length in zip(*page, strict=True):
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
            for key, tf, length in zip(*_postings_by_key(db, name, field, term, keys), strict=True):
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
    best = []
    for keys, frequencies, lengths in _term_batches(db, name, expr[0], term):
        check()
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


def _term_batches(db, name, field, term):
    """(keys, term frequencies, lengths) of one term's postings, VECTOR_BATCH at a time."""
    for page in bulk.pages(db, TERM, (name, field, term), POSTING):
        for start in range(0, len(page[0]), VECTOR_BATCH):
            yield [column[start : start + VECTOR_BATCH] for column in page]


def _posting_batches(db, name, field, terms, filtered):
    """(term, posting columns) batches that present each document's terms in the order of ``terms``."""
    if filtered is None:
        for term in terms:
            for batch in _term_batches(db, name, field, term):
                yield term, batch
        return
    for keys in batched(filtered, KEY_BATCH):
        for term in terms:
            batch = _postings_by_key(db, name, field, term, keys)
            if batch[0]:
                yield term, batch


def _union_winners(db, name, expr, corpus, schema, numeric, needed, filtered):
    """The first ``needed`` (key, score, words, length) of a leaf's documents in rank() order.

    Every posting of every term (restricted to the ``filtered`` keys, if given) is added to its
    document's score, so each matching document is scored exactly once and completely. BM25Union
    makes the scores equal _bm25 bit for bit, and _page_candidates drops only documents that have
    ``needed`` strictly better ones. The rest are sorted as rank() does: descending score, then
    typed ID. The caller bounds the postings by MAX_UNION_POSTINGS.
    """
    field = expr[0]
    postings = corpus.fields[field].frequencies.total()
    if not postings:
        return []
    union = BM25Union(corpus, expr, schema, postings)
    lengths = np.zeros(postings, dtype=np.int64)
    # A document's slot is the position of its first posting, so slots of repeat postings stay
    # unused. They keep score zero, which _page_candidates skips as rank() does.
    slot_of = {}
    keys = []
    parts = []
    for term, batch in _posting_batches(db, name, field, union.terms, filtered):
        check()
        batch_keys, batch_frequencies, batch_lengths = batch
        slots = np.fromiter(
            map(slot_of.setdefault, batch_keys, count(len(keys))), dtype=np.int64, count=len(batch_keys)
        )
        keys.extend(batch_keys)
        frequencies = np.array(batch_frequencies, dtype=np.int64)
        lengths[slots] = batch_lengths
        union.add(term, slots, frequencies.astype(np.float64), lengths[slots].astype(np.float64))
        parts.append((term, slots, frequencies))
    check()
    scores = union.scores(len(keys))
    best = sorted(
        (-float(scores[slot]), int(keys[slot]) if numeric else keys[slot], int(slot))
        for slot in _page_candidates(scores, needed)
    )[:needed]
    words = _words_by_slot(parts, [slot for _, _, slot in best], len(keys))
    return [(key, -negative, words[slot], int(lengths[slot])) for negative, key, slot in best]


def _words_by_slot(parts, wanted, used):
    """The Counter of query-term frequencies of each ``wanted`` slot, from the added batches."""
    words = {slot: Counter() for slot in wanted}
    is_wanted = np.zeros(used, dtype=bool)
    is_wanted[wanted] = True
    for term, slots, frequencies in parts:
        hits = np.flatnonzero(is_wanted[slots])
        for slot, frequency in zip(slots[hits].tolist(), frequencies[hits].tolist(), strict=True):
            words[slot][term] = frequency
    return words


def _merged_winners(db, name, expr, terms, stats, corpus, schema, metric, numeric, needed, filtered):
    """Like _union_winners, but document by document in bounded memory, for any posting count."""
    field = expr[0]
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
    return winners


def _stream(source, expr, terms, schema, metric, needed, filtered=None):
    """(stored keys, BM25Corpus) of the ``needed`` best documents of one exact-term BM25 leaf.

    The corpus holds the term frequencies and lengths of just those documents, which is all that
    ranking the fetched page reads. ``filtered`` restricts the documents to an iterable of keys.
    """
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
        winners = [
            (key, score, Counter({term: tf}), length)
            for key, score, tf, length in _single_term_winners(
                db, name, expr, term, corpus, schema, numeric, needed
            )
        ]
    elif stats.frequencies.total() <= MAX_UNION_POSTINGS:
        winners = _union_winners(db, name, expr, corpus, schema, numeric, needed, filtered)
    else:
        winners = _merged_winners(
            db, name, expr, terms, stats, corpus, schema, metric, numeric, needed, filtered
        )
    stats.documents = {key: words for key, _, words, _ in winners}
    stats.lengths = {key: length for key, _, _, length in winners}
    return [str(key) for key, _, _, _ in winners], corpus


def _stubs(source, keys, schema):
    """A row with only its ID for each of the `keys` that has a document, billed as if it was read.

    Ranking such rows gives the same page as ranking the documents: a rank expression accepted by
    _leaves combines BM25 leaves only, and those read a row's ID and the corpus. The query engine
    completes the rows of the page (IndexedSource.complete), so documents that only an offset skips
    are never parsed. SQLite takes the length of a blob from its record header, so their bodies are
    not read from disk either. Encrypted namespaces are never indexed, so the stored length is the
    length of the document.
    """
    sizes = {}
    for batch in checked(batched(keys, KEY_BATCH), interval=1):
        placeholders = ",".join("?" for _ in batch)
        sizes.update(
            source.db.execute(
                f"""SELECT key,length(body) FROM docs JOIN payloads USING(pid)
                WHERE name=? AND key IN ({placeholders})""",
                (source.name, *batch),
            )
        )
    for key, size in sizes.items():
        source.bill(key, size)
    numeric = type_of(schema.get("id")) == "uint"
    return [{"id": int(key) if numeric else key} for key in keys if key in sizes]


def select(source, part, schema, metric, budget, attribute_cap):
    """(rows, BM25Corpus) holding every row that can reach the page, or None when the query needs the scan.

    The rows may lack attributes that evaluating the part cannot read; see _stubs and
    unread_vectors.
    """
    from .source import unread_vectors

    if part.keys() & {"aggregate_by", "group_by"} or needs_corpus(part):
        return None
    try:
        keys, corpus = _select_keys(source, part, schema, metric, budget, attribute_cap)
    except (_Fallback, ValueError):
        # The exhaustive path preserves the engine's validation order.
        return None
    if part.get("filters") is None:
        return _stubs(source, keys, schema), corpus
    # The engine applies the filter to these rows, so they need the attributes it names.
    return list(source.fetch(keys, unread_vectors(part, schema)).values()), corpus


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

            def stream():
                """The page read along the keys of a filter that amounts to an Eq or In, or None."""
                if stream_terms is None:
                    return None
                keys = scalar_equality_keys(source, filters, schema)
                if keys is None:
                    return None
                return _stream(source, expr, stream_terms, schema, metric, needed, keys)

            if filters[1] == "Eq" and (selected := stream()):
                return selected
            try:
                if not candidate_safe(filters, schema):
                    raise _Fallback
                # For rare terms, fetch only scored candidates. The query engine
                # applies the complete filter before ranking and taking the page.
                posting_limit = min(budget, candidate_cap(MAX_FILTER_POSTINGS, count))
                ids, corpus = _load(source, field_terms, schema, posting_limit, None)
                return sorted(map(str, ids)), corpus
            except _Fallback:
                # Filters that only amount to an Eq, and In.
                if not (selected := stream()):
                    raise
                return selected

    if (
        filtered is None
        and stream_terms is not None
        and _over_budget(source.db, source.name, expr[0], stream_terms, budget)
    ):
        return _stream(source, expr, stream_terms, schema, metric, needed)
    ids, corpus = _load(source, field_terms, schema, budget, filtered)
    if filtered is not None:
        return sorted(map(str, ids)), corpus
    if stream_terms is not None:
        return bm25_page(ids, corpus, expr, schema, needed), corpus
    ranked = rank([{"id": key} for key in ids], expr, schema, metric, corpus=corpus)
    return [str(row["id"]) for row, _ in ranked[:needed]], corpus
