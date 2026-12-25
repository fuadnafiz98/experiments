"""Maintain BM25 postings and plan bounded, exact full-text queries."""

from collections import Counter
from heapq import merge
from itertools import batched, count, groupby, islice
from operator import itemgetter
from typing import NamedTuple

import numpy as np

from . import attributes, bodies, bulk
from .attributes import (
    candidate_cap,
    delete_keys,
    filter_keys,
    insert_rows,
    needs_corpus,
    outdated,
    scalar_equality_keys,
    select_keys,
    to_index,
)
from .config import index_settings
from .deadline import check, checked
from .filters import candidate_safe, compile_filter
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
# The documents of a page of at most so many rows are found by testing the best ranked ones, a larger
# page by reading the key of every document that matches the filter.
MAX_TESTED_PAGE = 1000
# Ranked documents tested in the first step; every further step tests twice as many.
MIN_TESTED_KEYS = 256
# Matching keys read, all at once, in the time it takes to test one key: 0.2 to 1.8 us against 3 us.
READ_PER_TEST = 4
# A posting as it is read, and one term's postings as a source for bulk.pages.
POSTING = "key", "tf", "len"
TERM = "postings WHERE name=? AND field=? AND term=?"
# Conditions that analyse the text of a document.
WORD_OPERATORS = {"ContainsAllTokens", "ContainsAnyToken", "ContainsTokenSequence"}
# Keys in the settings of an attribute of an effective schema (index_meta.effective). No request can
# set a key that begins with $. STORED holds the value of the column `field` in the tables below, if
# it is not the name of the attribute. UNBUILT marks an attribute whose entries are still being built.
STORED = "$text_stored"
UNBUILT = "$text_unbuilt"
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
    """Fields with full-text search enabled and built, mapped to their tokenizer configuration."""
    return {
        field: config
        for field, spec in schema.items()
        if isinstance(spec, dict)
        and (config := spec.get("full_text_search")) not in (None, False)
        and UNBUILT not in spec
    }


def stored_names(schema):
    """{field: value of the column `field`} of the fields stored under another name than their own."""
    return {
        field: spec[STORED]
        for field, spec in schema.items()
        if isinstance(spec, dict) and STORED in spec
    }


def stored_field(source, field):
    """The value of the column `field` in the rows of a full-text field of an IndexedSource."""
    spec = source.info["schema"].get(field)
    return spec.get(STORED, field) if isinstance(spec, dict) else field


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


def insert(db, name, indexed, rows, stored=None):
    """Add BM25 postings, lengths and totals for `rows`; `stored` are the stored_names of the fields."""
    if not indexed:
        return
    stored = stored or {}
    lengths = []
    totals = Counter()

    def postings():
        for row in rows:
            for field, key, words, length in entries(row, indexed):
                field = stored.get(field, field)
                lengths.append((name, field, key, length))
                totals[field] += length
                for term, frequency in words.items():
                    yield name, field, term, key, frequency, length

    insert_rows(db, "postings", postings())
    insert_rows(db, "text_lengths", lengths)
    if totals:
        _totals(db, name, totals)


def update(db, name, old, indexed, deleted, changed, patched=None, stored=None):
    """Maintain BM25 postings for one write; the arguments are those of attributes.update and insert."""
    stored = stored or {}
    if old:
        dropped = [(name, stored.get(field, field)) for field in old.keys() - indexed]
        for table in TABLES:
            db.executemany(f"DELETE FROM {table} WHERE name=? AND field=?", dropped)
        totals = Counter()
        for lengths_of in outdated("text_lengths", name, old, deleted, changed, patched, stored):
            totals.subtract(delete_lengths(db, *lengths_of))
        for postings_of in outdated("postings", name, old, deleted, changed, patched, stored):
            delete_keys(db, *postings_of)
        if totals:
            _totals(db, name, totals)
    insert(db, name, to_index(indexed, patched), changed.values(), stored)


def delete_lengths(db, source, args, keys):
    """Delete the text_lengths rows of `source`; return the {stored field: tokens} they counted."""
    totals = Counter()
    for field, length in select_keys(db, "field,sum(len)", source, args, keys, " GROUP BY field"):
        totals[field] += length
    delete_keys(db, source, args, keys)
    return totals


def remove(db, name, stored, keys):
    """Delete the entries of some documents in the rows stored under one value of the column `field`."""
    where = "INDEXED BY {0}_keys WHERE name=? AND field=?"
    delete_keys(db, "postings " + where.format("postings"), (name, stored), keys)
    lengths = "text_lengths " + where.format("text_lengths")
    removed = delete_lengths(db, lengths, (name, stored), keys)
    _totals(db, name, {field: -length for field, length in removed.items()})


# Reasons for a scan that plan.declined cannot see in a request.
MANY_TERMS = "the text query has too many different words"
MANY_POSTINGS = "the words of the text query occur too often"
UNFINISHED = "the text index of an attribute is still being built"


class _Fallback(Exception):
    """A route cannot answer; `reason` says why if the request and the schema alone do not."""

    def __init__(self, reason=None):
        super().__init__(reason)
        self.reason = reason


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
    args = (source.name, stored_field(source, field), term)
    if filtered is None:
        rows = []
        for page in bulk.pages(db, TERM, args, POSTING, limit=budget + 1):
            rows.extend(zip(*page, strict=True))
        if len(rows) > budget:
            raise _Fallback
        return rows, len(rows), budget - len(rows)
    frequency = _frequency(source, field, term)
    rows = []
    for keys in checked(batched(filtered, KEY_BATCH), interval=1):
        rows.extend(zip(*_postings_by_key(source, field, term, keys), strict=True))
    budget -= len(filtered if "term-budget" in index_settings.disabled else rows)
    if budget < 0:
        raise _Fallback
    return rows, frequency, budget


def _over_budget(source, field, terms, budget):
    """Whether the terms have more than ``budget`` postings together, reading at most one more."""
    stored = stored_field(source, field)
    for term in checked(terms, interval=1):
        budget -= source.db.execute(
            "SELECT count(*) FROM (SELECT 1 FROM postings WHERE name=? AND field=? AND term=? LIMIT ?)",
            (source.name, stored, term, budget + 1),
        ).fetchone()[0]
        if budget < 0:
            return True
    return False


def _postings_by_key(source, field, term, keys):
    """(keys, term frequencies, lengths) of one term's postings for at most KEY_BATCH keys."""
    placeholders = ",".join("?" for _ in keys)
    sql = f"SELECT key,tf,len FROM {TERM} AND key IN ({placeholders})"
    values = source.name, stored_field(source, field), term, *keys
    return bulk.columns(source.db, sql, values, POSTING)


def _frequency(source, field, term):
    return source.db.execute(
        "SELECT count(*) FROM postings WHERE name=? AND field=? AND term=?",
        (source.name, stored_field(source, field), term),
    ).fetchone()[0]


def _total(source, field):
    total = source.db.execute(
        "SELECT len FROM text_totals WHERE name=? AND field=?",
        (source.name, stored_field(source, field)),
    ).fetchone()
    return total[0] if total is not None else 0


def _load(source, words, schema, budget, filtered):
    stats = {}
    ids = set()
    numeric = type_of(schema.get("id")) == "uint"
    for field, (exact, _) in words.items():
        stats[field] = field_stats = BM25Field(_total(source, field), Counter(), {}, {})
        for term in checked(exact, interval=1):
            rows, frequency, budget = _lookup(source, field, term, budget, filtered)
            field_stats.frequencies[term] = frequency
            for key, tf, length in checked(rows):
                key = int(key) if numeric else key
                field_stats.documents.setdefault(key, {})[term] = tf
                field_stats.lengths[key] = length
                ids.add(key)
    return ids, BM25Corpus(source.count, stats)


def _documents(source, field, terms):
    # The merge holds a page of every term, so together they are as large as one page.
    size = max(1, bulk.PAGE // len(terms))

    def postings(term):
        args = source.name, stored_field(source, field), term
        for page in bulk.pages(source.db, TERM, args, POSTING, size=size):
            for key, tf, length in zip(*page, strict=True):
                yield key, term, tf, length

    merged = merge(*(postings(term) for term in terms), key=itemgetter(0))
    for key, hits in groupby(merged, key=itemgetter(0)):
        words = Counter()
        for _, term, tf, length in hits:
            words[term] = tf
        yield key, words, length


def _filtered_documents(source, field, terms, filtered):
    for keys in checked(batched(filtered, KEY_BATCH), interval=1):
        documents = {}
        lengths = {}
        for term in terms:
            for key, tf, length in zip(*_postings_by_key(source, field, term, keys), strict=True):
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


def _single_term_winners(source, expr, term, corpus, schema, numeric, needed):
    """The first `needed` (key, score, tf, length) of one term's postings in rank() order.

    rank() orders nonzero scores by descending score, then typed ID. Scores are computed in
    vectorised batches by bm25_term_scores, which equals _bm25 bit for bit, and only the
    candidates of each batch (see _page_candidates) are compared in Python.
    """
    best = []
    for keys, frequencies, lengths in _term_batches(source, expr[0], term):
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


def _term_batches(source, field, term):
    """(keys, term frequencies, lengths) of one term's postings, VECTOR_BATCH at a time."""
    args = source.name, stored_field(source, field), term
    for page in bulk.pages(source.db, TERM, args, POSTING):
        for start in range(0, len(page[0]), VECTOR_BATCH):
            yield [column[start : start + VECTOR_BATCH] for column in page]


def _posting_batches(source, field, terms, filtered):
    """(term, posting columns) batches that present each document's terms in the order of ``terms``."""
    if filtered is None:
        for term in terms:
            for batch in _term_batches(source, field, term):
                yield term, batch
        return
    for keys in batched(filtered, KEY_BATCH):
        for term in terms:
            batch = _postings_by_key(source, field, term, keys)
            if batch[0]:
                yield term, batch


class _Scored(NamedTuple):
    """The scores of a leaf's documents, each in the slot of its first posting; other slots hold 0."""

    keys: list
    scores: np.ndarray
    lengths: np.ndarray
    # The (term, slots, term frequencies) of every batch of postings.
    parts: list


def _score_union(source, expr, corpus, schema, filtered=None):
    """The _Scored documents of a leaf, of the ``filtered`` keys only if given.

    Every posting of every term is added to its document's score, so each matching document is
    scored exactly once and completely, and BM25Union makes the scores equal _bm25 bit for bit. The
    caller bounds the postings by MAX_UNION_POSTINGS.
    """
    field = expr[0]
    postings = corpus.fields[field].frequencies.total()
    union = BM25Union(corpus, expr, schema, postings)
    lengths = np.zeros(postings, dtype=np.int64)
    slot_of = {}
    keys = []
    parts = []
    for term, batch in _posting_batches(source, field, union.terms, filtered):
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
    return _Scored(keys, union.scores(len(keys)), lengths, parts)


def _in_rank_order(scored, numeric, size):
    """Yield lists of (negative score, typed ID, slot): every document that scores, in rank() order.

    The first list holds the best ``size`` documents and those that tie with the last of them, each
    further list twice as many of the rest, so equal scores are never in two lists.
    """
    keys, remaining = scored.keys, scored.scores.copy()
    while len(slots := _page_candidates(remaining, size)):
        yield sorted(
            (-float(remaining[slot]), int(keys[slot]) if numeric else keys[slot], int(slot))
            for slot in slots
        )
        remaining[slots] = 0
        size *= 2


def _winners(scored, best):
    """(key, score, words, length) of each document in ``best``, given as _in_rank_order does."""
    words = _words_by_slot(scored.parts, [slot for _, _, slot in best], len(scored.keys))
    return [(key, -negative, words[slot], int(scored.lengths[slot])) for negative, key, slot in best]


def _union_winners(source, expr, corpus, schema, numeric, needed, filtered):
    """The first ``needed`` (key, score, words, length) of a leaf's documents in rank() order."""
    if not corpus.fields[expr[0]].frequencies.total():
        return []
    scored = _score_union(source, expr, corpus, schema, filtered)
    return _winners(scored, next(_in_rank_order(scored, numeric, needed), [])[:needed])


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


def _merged_winners(source, expr, terms, stats, corpus, schema, metric, numeric, needed, filtered):
    """Like _union_winners, but document by document in bounded memory, for any posting count."""
    field = expr[0]
    if filtered is None:
        # An ordered cursor per term avoids sorting all postings into a temporary table.
        docs = _documents(source, field, terms)
    else:
        docs = _filtered_documents(source, field, terms, filtered)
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


def _leaf_corpus(source, field, terms):
    """The statistics that one exact-term BM25 leaf needs, without any document."""
    frequencies = Counter({term: _frequency(source, field, term) for term in terms})
    return BM25Corpus(source.count, {field: BM25Field(_total(source, field), frequencies, {}, {})})


def _page_of(winners, corpus, field):
    """(stored keys, corpus) of the (key, score, words, length) of a page.

    The corpus gets the term frequencies and lengths of just those documents, which is all that
    ranking the fetched page reads.
    """
    stats = corpus.fields[field]
    stats.documents = {key: words for key, _, words, _ in winners}
    stats.lengths = {key: length for key, _, _, length in winners}
    return [str(key) for key, _, _, _ in winners], corpus


def _stream(source, expr, terms, schema, metric, needed, filtered=None, selected=None):
    """(stored keys, BM25Corpus) of the ``needed`` best documents of one exact-term BM25 leaf.

    ``filtered`` restricts the documents to an iterable of keys, ``selected`` to those of an exact
    Predicate; the postings may then be MAX_UNION_POSTINGS at most.
    """
    field = expr[0]
    corpus = _leaf_corpus(source, field, terms)
    stats = corpus.fields[field]
    numeric = type_of(schema.get("id")) == "uint"
    if selected is not None:
        winners = _selected_winners(source, expr, corpus, schema, needed, selected)
    elif filtered is None and len(terms) == 1:
        (term,) = terms
        winners = [
            (key, score, Counter({term: tf}), length)
            for key, score, tf, length in _single_term_winners(
                source, expr, term, corpus, schema, numeric, needed
            )
        ]
    elif stats.frequencies.total() <= MAX_UNION_POSTINGS:
        winners = _union_winners(source, expr, corpus, schema, numeric, needed, filtered)
    else:
        winners = _merged_winners(
            source, expr, terms, stats, corpus, schema, metric, numeric, needed, filtered
        )
    return _page_of(winners, corpus, field)


# --------------------------------------------------------------------------------------------------
# Filters that the index answers but does not bound (predicate.py), prefixes and score formulas.


def _tested(source, selected, keys):
    """Which of the keys the Predicate `selected` accepts, tested one by one."""
    condition, params = selected.probe("docs.key")
    accepted = set()
    for batch in batched(keys, KEY_BATCH):
        among = ",".join("?" for _ in batch)
        sql = f"SELECT docs.key AS key FROM docs WHERE docs.name=? AND docs.key IN ({among})"
        values = (source.name, *batch, *params)
        accepted.update(bulk.columns(source.db, f"{sql} AND {condition}", values, ["key"])[0])
    return accepted


def _accepted(source, selected, keys):
    """A set with those of the keys that the Predicate `selected` accepts, and perhaps other keys.

    The other keys are of documents that it accepts too.
    """
    few = selected.estimate <= index_settings.filter_budget
    most = min(selected.estimate, source.count) if few else source.count
    if most > min(len(keys) * READ_PER_TEST, MAX_UNION_POSTINGS):
        return _tested(source, selected, keys)
    rows, params = selected.members()
    return set(bulk.columns(source.db, f"SELECT key FROM ({rows})", params, ["key"])[0])


def _filter_test(source, part, schema):
    """A function from keys to the set of those whose documents, which it reads, pass the filter."""
    from .source import unread_vectors

    matches = compile_filter(part["filters"], schema, allow_ref_new=False)
    unread = unread_vectors(part, schema)

    def kept(keys):
        return {key for key, row in source.fetch(keys, unread).items() if matches(row)}

    return kept


def _first_kept(groups, needed, kept, most=None):
    """The first `needed` hits whose keys `kept` returns, or None if that takes `most` tests or more.

    `groups` are lists of (negative score, typed ID, slot) in rank() order.
    """
    page, tested, step = [], 0, MIN_TESTED_KEYS
    for hits in groups:
        start = 0
        while start < len(hits):
            if most is not None and tested >= most:
                return None
            batch = hits[start : start + step]
            passed = kept([str(key) for _, key, _ in batch])
            page += [hit for hit in batch if str(hit[1]) in passed]
            if len(page) >= needed:
                return page[:needed]
            tested += len(batch)
            start += step
            step *= 2
    return page


def _selected_winners(source, expr, corpus, schema, needed, selected, kept=set):
    """Like _union_winners, for the documents that a Predicate accepts and whose keys `kept` returns.

    The score of a document does not depend on the filter, so all are scored. A small page of a
    filter that many documents match is found by testing them in rank() order. If that takes too
    many tests, or the page is large or the filter selective, the matching keys are read first.
    """
    from .walk import selective

    if not corpus.fields[expr[0]].frequencies.total():
        return []
    numeric = type_of(schema.get("id")) == "uint"
    scored = _score_union(source, expr, corpus, schema)
    size = max(MIN_TESTED_KEYS, needed)
    best = None
    if needed <= MAX_TESTED_PAGE and not selective(selected, source.count):

        def passed(keys):
            return kept(_tested(source, selected, keys))

        most = index_settings.filter_budget
        best = _first_kept(_in_rank_order(scored, numeric, size), needed, passed, most)
    if best is None:
        accepted = _accepted(source, selected, scored.keys)
        outside = (key not in accepted for key in scored.keys)
        scored.scores[np.fromiter(outside, dtype=bool, count=len(scored.keys))] = 0
        best = _first_kept(_in_rank_order(scored, numeric, size), needed, kept)
    return _winners(scored, best)


class _Words(NamedTuple):
    """What BM25 leaves look for in one field."""

    terms: set
    prefixes: set


def _words(leaves, schema):
    """{field: _Words} of BM25 leaves; ValueError if one is invalid, _Fallback if one has no index."""
    words, built = {}, fields(schema)
    for field, _, query, *options in leaves:
        _, terms, prefix, *_ = _bm25_query(field, query, schema, *options)
        found = words.setdefault(field, _Words(set(), set()))
        found.terms.update(terms)
        if prefix is not None:
            found.prefixes.add(prefix)
    if words.keys() - built:
        raise _Fallback(UNFINISHED)
    return words


def _postings_of(source, words):
    """[(field, whether they are of one exact term, terms, keys, term frequencies, lengths)].

    _Fallback if the terms, and all terms with one of the prefixes, have more than
    MAX_UNION_POSTINGS postings together.
    """
    from .predicate import _after

    names, table = ("term", *POSTING), "postings WHERE name=? AND field=?"
    ranges = []
    for field, (terms, prefixes) in words.items():
        ranges += [(field, True, " AND term=?", (term,)) for term in terms]
        for prefix in prefixes:
            if (end := _after(prefix)) is None:
                ranges.append((field, False, " AND term>=?", (prefix,)))
            else:
                ranges.append((field, False, " AND term>=? AND term<?", (prefix, end)))
    budget = MAX_UNION_POSTINGS
    for field, _, among, operands in checked(ranges, interval=1):
        sql = f"SELECT count(*) FROM (SELECT 1 FROM {table}{among} LIMIT ?)"
        values = (source.name, stored_field(source, field), *operands, budget + 1)
        budget -= source.db.execute(sql, values).fetchone()[0]
        if budget < 0:
            raise _Fallback(MANY_POSTINGS)
    found = []
    for field, exact, among, operands in ranges:
        args = (source.name, stored_field(source, field))
        options = {"order": ("term", "key"), "rest": among, "rest_params": operands}
        found += [(field, exact, *page) for page in bulk.pages(source.db, table, args, names, **options)]
    return found


def _corpus_of(source, words, schema, selected=None):
    """The BM25Corpus of the documents that have one of the words, or of those a Predicate accepts.

    Its statistics are those of the whole namespace either way.
    """
    postings = _postings_of(source, words)
    if selected is not None:
        accepted = _accepted(source, selected, [key for _, _, _, keys, _, _ in postings for key in keys])
    numeric = type_of(schema.get("id")) == "uint"
    fields = {field: BM25Field(_total(source, field), Counter(), {}, {}) for field in words}
    for field, exact, terms, *columns in postings:
        stats = fields[field]
        if exact:
            stats.frequencies[terms[0]] += len(terms)
        for term, key, tf, length in checked(zip(terms, *columns, strict=True)):
            if selected is None or key in accepted:
                key = int(key) if numeric else key
                stats.documents.setdefault(key, {})[term] = tf
                stats.lengths[key] = length
    return BM25Corpus(source.count, fields)


def _combined_page(source, expr, words, schema, metric, needed, selected, kept=set):
    """(stored keys, BM25Corpus) of the page of any combination of BM25 leaves, ranked by rank()."""
    corpus = _corpus_of(source, words, schema, selected)
    ids = {key for stats in corpus.fields.values() for key in stats.documents}
    ranked = rank([{"id": key} for key in ids], expr, schema, metric, corpus=corpus)
    hits = [(-score, row["id"], None) for row, score in ranked]
    return [str(key) for _, key, _ in _first_kept([hits], needed, kept)], corpus


def _select_unbounded(source, query, filters, part, schema, metric):
    """(stored keys, BM25Corpus) of the page of a query that _select_bounded declines, or _Fallback.

    Such a query has always read, and been billed, every document. Here only what the index cannot
    answer of the filter is tested on documents, those that rank first.
    """
    if not source.covered:
        raise _Fallback
    selected, kept = None, set
    if filters is not None:
        if (selected := source._predicate(filters, schema)) is None:
            raise _Fallback
        if selected.residual is not None:
            kept = _filter_test(source, part, schema)
    expr, words, needed, terms = query
    if any(found.prefixes for found in words.values()):
        path = "bm25-prefix"
    else:
        path = "bm25-filter-composite" if terms is None or selected is None else "bm25-filter"
    if path in index_settings.disabled:
        raise _Fallback
    if path == "bm25-filter":
        corpus = _leaf_corpus(source, expr[0], terms)
        if corpus.fields[expr[0]].frequencies.total() > MAX_UNION_POSTINGS:
            raise _Fallback(MANY_POSTINGS)
        winners = _selected_winners(source, expr, corpus, schema, needed, selected, kept)
        page = _page_of(winners, corpus, expr[0])
    else:
        page = _combined_page(source, expr, words, schema, metric, needed, selected, kept)
    source.account_scan()
    return page


def _leaves_within(expr):
    """Every list inside a rank expression that can be a BM25 leaf, wherever it stands."""
    pending = [expr]
    while pending:
        node = pending.pop()
        if isinstance(node, (list, tuple)):
            if len(node) in (3, 4) and node[1] == "BM25" and isinstance(node[0], str):
                yield node
            pending.extend(node)


def _clauses(expr, depth=0):
    """The filters among the clauses of a score formula, as ranking._score finds them."""
    if not isinstance(expr, (list, tuple)) or not expr or depth >= MAX_EXPRESSION_DEPTH:
        return
    op, size = expr[0], len(expr)
    if op in ("Sum", "Max") and size == 2:
        children = expr[1] if isinstance(expr[1], (list, tuple)) else ()
    elif op == "Product" and size == 3:
        children = expr[1:]
    elif op in ("Dist", "Saturate", "Decay") and size == 3:
        children = expr[1:2]
    else:
        if size > 1 and expr[1] not in ("BM25", "SparseKNN"):
            yield expr
        return
    for child in children:
        yield from _clauses(child, depth + 1)


def _matching_ids(source, expr, schema):
    """{id(clause): IDs} for the clauses of a formula that test words: no other document matches.

    ValueError if one of them is invalid: only the ranking knows which error of a formula comes first,
    and the index code below expects valid filters. query._prepare leaves formulas unchecked.
    """
    from .source import mentioned

    found = {}
    if "rank-clause-candidates" in index_settings.disabled or source.count > MAX_UNION_POSTINGS:
        return found
    identity = int if type_of(schema.get("id")) == "uint" else str
    for clause in _clauses(expr):
        if WORD_OPERATORS.isdisjoint(mentioned({"rank_by": clause})):
            continue
        compile_filter(clause, schema, allow_ref_new=False)
        if (selected := source._predicate(clause, schema)) is not None:
            rows, params = selected.members()
            keys = bulk.columns(source.db, f"SELECT key FROM ({rows})", params, ["key"])[0]
            found[id(clause)] = set(map(identity, keys))
    return found


def _statistics(source, expr, schema, budget):
    """The BM25Corpus for ranking every document without analysing its texts, or _Fallback."""
    if "bm25-formula-stats" in index_settings.disabled:
        raise _Fallback
    words = _words(_leaves_within(expr), schema)
    if not words or sum(len(found.terms) for found in words.values()) > budget:
        raise _Fallback
    corpus = _corpus_of(source, words, schema)
    corpus.matching = _matching_ids(source, expr, schema)
    return corpus


def _stubs(source, keys, schema):
    """A row with only its ID for each of the `keys` that has a document, billed as if it was read.

    Ranking such rows gives the same page as ranking the documents: a rank expression accepted by
    _leaves combines BM25 leaves only, and those read a row's ID and the corpus. The query engine
    completes the rows of the page (IndexedSource.complete), so documents that only an offset skips
    are never parsed. SQLite takes the length of a blob from its record header, so their bodies are
    not read from disk either, with some exceptions in format 2. Encrypted namespaces are never
    indexed, so bodies.SIZE is the length of the document.
    """
    sizes = {}
    for batch in checked(batched(keys, KEY_BATCH), interval=1):
        placeholders = ",".join("?" for _ in batch)
        sizes.update(
            source.db.execute(
                f"""SELECT key,{bodies.SIZE} FROM docs JOIN payloads USING(pid)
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
    except _Fallback as declined:
        source.declined_reason = declined.reason
        return _scan_ranked(source, part, schema, budget)
    except ValueError:
        # The exhaustive path preserves the engine's validation order.
        return None
    if part.get("filters") is None:
        return _stubs(source, keys, schema), corpus
    # The engine applies the filter to these rows, so they need the attributes it names.
    return list(source.fetch(keys, unread_vectors(part, schema)).values()), corpus


def _scan_ranked(source, part, schema, budget):
    """What select() returns for a query that needs every document, but not its words, or None."""
    try:
        corpus = _statistics(source, part.get("rank_by"), schema, budget)
    except (_Fallback, ValueError):
        return None
    return source.scan(part, schema), corpus


def _listed(source, filters, schema, field, terms):
    """The exact Predicate of a filter that scalar_equality_keys reads as an In, or None.

    None too if the leaf has too many postings to score at once. An Eq keeps its stream, which costs
    no more than its matches.
    """
    expr = attributes.normalised(filters)
    if len(expr) != 3 or expr[1] != "In" or len(expr[2]) > attributes.MAX_STREAM_OPERANDS:
        return None
    if "in-stream" in index_settings.disabled or "bm25-filter" in index_settings.disabled:
        return None
    if attributes.fields(schema).get(expr[0], "[]").startswith("[]"):
        return None
    if _over_budget(source, field, terms, MAX_UNION_POSTINGS):
        return None
    selected = source._predicate(filters, schema)
    return selected if selected is not None and selected.residual is None else None


class _Query(NamedTuple):
    """A ranking that only combines BM25 leaves, and the page it is for."""

    expr: list
    # {field: _Words}
    words: dict
    # How many leading documents the page ends at.
    needed: int
    # The terms if the ranking is one leaf without a prefix and with few enough terms to stream.
    leaf_terms: set | None


def _parse(part, schema, budget):
    """The _Query of a part, or _Fallback."""
    from .query import _parse_limit

    expr = part.get("rank_by")
    words = _words(_leaves(expr), schema)
    limit, offset, per = _parse_limit(part, schema, required=True)
    if per is not None:
        raise _Fallback
    if sum(len(found.terms) for found in words.values()) > budget:
        raise _Fallback(MANY_TERMS)
    leaf_terms = None
    if len(expr) in (3, 4) and expr[1] == "BM25":
        terms, prefixes = words[expr[0]]
        leaf_terms = terms if not prefixes and len(terms) <= MAX_STREAM_TERMS else None
    return _Query(expr, words, limit + offset, leaf_terms)


def _select_keys(source, part, schema, metric, budget, attribute_cap):
    """(stored keys, BM25Corpus) of documents among which are those of the page, or _Fallback."""
    query, filters = _parse(part, schema, budget), part.get("filters")
    try:
        if any(found.prefixes for found in query.words.values()):
            raise _Fallback
        if filters is None:
            return _select_unfiltered(source, query, schema, metric, budget)
        return _select_bounded(source, query, filters, schema, metric, budget, attribute_cap)
    except _Fallback:
        return _select_unbounded(source, query, filters, part, schema, metric)


def _select_unfiltered(source, query, schema, metric, budget):
    """The page of exact words without a filter: a stream for many postings, else from all of them."""
    expr, words, needed, leaf_terms = query
    if leaf_terms is not None and _over_budget(source, expr[0], leaf_terms, budget):
        return _stream(source, expr, leaf_terms, schema, metric, needed)
    ids, corpus = _load(source, words, schema, budget, None)
    if leaf_terms is not None:
        return bm25_page(ids, corpus, expr, schema, needed), corpus
    ranked = rank([{"id": key} for key in ids], expr, schema, metric, corpus=corpus)
    return [str(row["id"]) for row, _ in ranked[:needed]], corpus


def _select_bounded(source, query, filters, schema, metric, budget, attribute_cap):
    """The documents of few postings, or the page along the keys of an Eq or In."""
    documents = source.count
    filtered = filter_keys(source, filters, schema, candidate_cap(attribute_cap, documents))
    if filtered is not None:
        ids, corpus = _load(source, query.words, schema, budget, filtered)
        return sorted(map(str, ids)), corpus
    if filters[1] == "Eq" and (page := _along_filter(source, query, filters, schema, metric)):
        return page
    try:
        if not candidate_safe(filters, schema):
            raise _Fallback
        # For rare terms, fetch only scored candidates. The query engine applies the complete
        # filter before ranking and taking the page.
        posting_limit = min(budget, candidate_cap(MAX_FILTER_POSTINGS, documents))
        ids, corpus = _load(source, query.words, schema, posting_limit, None)
        return sorted(map(str, ids)), corpus
    except _Fallback:
        # Filters that only amount to an Eq, and In.
        if page := _along_filter(source, query, filters, schema, metric):
            return page
        raise


def _along_filter(source, query, filters, schema, metric):
    """The page of one leaf for a filter that amounts to an Eq or In, or None."""
    expr, _, needed, terms = query
    if terms is None:
        return None
    if (selected := _listed(source, filters, schema, expr[0], terms)) is not None:
        return _stream(source, expr, terms, schema, metric, needed, None, selected)
    if (keys := scalar_equality_keys(source, filters, schema)) is None:
        return None
    return _stream(source, expr, terms, schema, metric, needed, keys)
