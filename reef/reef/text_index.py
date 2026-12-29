"""Maintain BM25 postings and plan bounded, exact full-text queries.

VECTOR_BATCH is large because NumPy gives up the interpreter lock in every operation on more than
500 elements, which makes small batches slower beside other queries. MAX_UNION_POSTINGS bounds the
memory of a query, at up to 220 bytes per posting. READ_PER_TEST compares the time for reading a key
with that for testing one. No request can set a key that begins with $, such as STORED, UNBUILT and
REVISED, which marks an attribute whose next entries follow rules that older releases do not know.
"""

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
from .filters import _datetime, candidate_safe, compile_filter
from .ranking import (
    BM25Corpus,
    BM25Field,
    BM25Union,
    Inexact,
    Numbers,
    _bm25_query,
    _score,
    bm25_page,
    bm25_term_scores,
    formula_scores,
    rank,
    reads_attribute,
)
from .schema import type_of
from .text import RULES, revised, tokenize

MAX_EXPRESSION_DEPTH = 64
KEY_BATCH = 500
MIN_STREAM_BATCH = 1024
VECTOR_BATCH = 2048
MAX_UNION_POSTINGS = 500_000
MAX_STREAM_TERMS = 256
MAX_FILTER_POSTINGS = 4096
MAX_TESTED_PAGE = 1000
MIN_TESTED_KEYS = 256
READ_PER_TEST = 4
POSTING = "key", "tf", "len"
TERM = "postings WHERE name=? AND field=? AND term=?"
WORD_OPERATORS = {"ContainsAllTokens", "ContainsAnyToken", "ContainsTokenSequence"}
STORED = "$text_stored"
UNBUILT = "$text_unbuilt"
REVISED = "$text_revised"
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


def rules(schema):
    """{field: RULES} of the fields whose entries older releases make by other rules."""
    return {
        field: RULES
        for field, spec in schema.items()
        if isinstance(spec, dict) and (REVISED in spec or revised(spec.get("full_text_search")))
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


MANY_TERMS = "the text query has too many different words"
MANY_POSTINGS = "the words of the text query occur too often"
UNFINISHED = "the text index of an attribute is still being built"


class _Fallback(Exception):
    """A route cannot answer; `reason` says why if the request and the schema alone do not."""

    def __init__(self, reason=None):
        super().__init__(reason)
        self.reason = reason


def _leaves(expr, depth=0, others=None):
    """The BM25 leaves of a formula, or _Fallback if it has clauses that are not combined in arrays.

    The other clauses that read documents are added to the list `others`. Without one, only formulas
    of Sum, Max and Product are accepted, whose score is zero for a document without the words.
    """
    if others is not None and type(expr) in (int, float):
        _allow_columns()
        return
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
            yield from _leaves(child, depth + 1, others)
    elif op == "Product" and len(expr) == 3:
        if type(expr[1]) is float or type(expr[1]) is int:
            yield from _leaves(expr[2], depth + 1, others)
        elif type(expr[2]) is float or type(expr[2]) is int:
            yield from _leaves(expr[1], depth + 1, others)
        else:
            raise _Fallback
    elif len(expr) in (3, 4) and expr[1] == "BM25" and op not in {"Dist", "Saturate", "Decay"}:
        yield expr
    elif others is None:
        raise _Fallback
    elif reads_attribute(expr) or op == "Dist" and len(expr) == 3 and reads_attribute(expr[1]):
        _allow_columns()
        others.append(expr)
    elif len(expr) == 3 and (op == "Dist" or op in _CURVES and isinstance(expr[2], dict)):
        _allow_columns()
        yield from _leaves(expr[1], depth + 1, others)
    elif len(expr) == 3 and expr[1] == "SparseKNN" and op not in _CURVES:
        _allow_columns()
        others.append(expr)
    elif _filters(expr):
        others.append(expr)
    else:
        raise _Fallback


_CURVES = {"Saturate", "Decay"}


def _allow_columns():
    """Raise _Fallback if formulas may combine nothing but BM25 leaves and filters."""
    if "formula-columns" in index_settings.disabled:
        raise _Fallback


def _only_words(expr):
    """Whether the score of a formula is zero for every document without one of its words."""
    try:
        return all(True for _ in _leaves(expr))
    except _Fallback:
        return False


def _filters(expr):
    """Whether ranking._score takes a clause that is no BM25 leaf for a filter."""
    if expr[0] in {"Sum", "Max", "Product", "Attribute", "Dist", "Saturate", "Decay"}:
        return False
    return len(expr) == 2 or len(expr) > 2 and expr[1] not in ("BM25", "SparseKNN")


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


def _over_budget(source, words, budget):
    """Whether the exact terms of {field: _Words} have more than ``budget`` postings together."""
    pairs = ((field, term) for field, found in words.items() for term in found.terms)
    for field, term in checked(pairs, interval=1):
        budget -= source.db.execute(
            "SELECT count(*) FROM (SELECT 1 FROM postings WHERE name=? AND field=? AND term=? LIMIT ?)",
            (source.name, stored_field(source, field), term, budget + 1),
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
    """The postings of several terms, merged by document.

    The merge holds a page of every term, so together they are as large as one page.
    """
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

    Scores that tie with the batch's needed-th best are kept, because their order depends on the ID.
    """
    nonzero = np.flatnonzero(scores != 0)
    if len(nonzero) > needed:
        values = scores[nonzero]
        threshold = np.partition(values, len(values) - needed)[len(values) - needed]
        nonzero = nonzero[values >= threshold]
    return nonzero


def _single_term_winners(source, expr, term, corpus, schema, numeric, needed):
    """The first `needed` (key, score, tf, length) of one term's postings in rank() order.

    rank() orders nonzero scores by descending score, then typed ID. The scores come from
    bm25_term_scores, which equals _bm25 bit for bit.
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
    """The scores of documents, each in the slot of its first posting; other slots hold 0.

    The parts are the postings: of a leaf (term, slots, frequencies), of a formula _Hits, which have
    the lengths too.
    """

    keys: list
    scores: np.ndarray
    parts: list
    lengths: np.ndarray | None = None


def _score_union(source, expr, corpus, schema, filtered=None):
    """The _Scored documents of a leaf, of the ``filtered`` keys only if given.

    Every posting of every term is added, so each matching document is scored completely, and the
    scores equal _bm25 bit for bit. The caller bounds the postings by MAX_UNION_POSTINGS.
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
    return _Scored(keys, union.scores(len(keys)), parts, lengths)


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
    """Like _union_winners, but document by document in bounded memory, for any posting count.

    A cursor per term avoids sorting all postings into a temporary table.
    """
    field = expr[0]
    if filtered is None:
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


def _stream(source, expr, terms, schema, metric, needed, filtered=None, selected=None, corpus=None):
    """(stored keys, BM25Corpus) of the ``needed`` best documents of one exact-term BM25 leaf.

    ``filtered`` restricts the documents to an iterable of keys, ``selected`` to those of an exact
    Predicate; the postings may then be MAX_UNION_POSTINGS at most. ``corpus`` is the _leaf_corpus
    if the caller has it.
    """
    field = expr[0]
    corpus = corpus or _leaf_corpus(source, field, terms)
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
    """Like _union_winners, for the documents that a Predicate accepts and whose keys `kept` returns."""
    if not corpus.fields[expr[0]].frequencies.total():
        return []
    scored = _score_union(source, expr, corpus, schema)
    return _winners(scored, _best_selected(source, scored, schema, needed, selected, kept))


def _best_selected(source, scored, schema, needed, selected, kept=set):
    """The first `needed` hits of _in_rank_order that a Predicate accepts and whose keys `kept` returns.

    A small page of a filter that many documents match is found by testing them in rank() order. If
    that takes too many tests, or the page is large or the filter selective, the matching keys are
    read first.
    """
    from .walk import selective

    numeric = type_of(schema.get("id")) == "uint"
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
    return best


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
    """[(field, prefix or None, terms, keys, term frequencies, lengths)].

    An entry without a prefix is of one exact term. Raises _Fallback if the terms, and all terms with
    one of the prefixes, have more than MAX_UNION_POSTINGS postings together.
    """
    from .predicate import _after

    table = "postings WHERE name=? AND field=?"
    ranges = []
    for field, (terms, prefixes) in words.items():
        ranges += [(field, None, " AND term=?", (term,)) for term in terms]
        for prefix in prefixes:
            if (end := _after(prefix)) is None:
                ranges.append((field, prefix, " AND term>=?", (prefix,)))
            else:
                ranges.append((field, prefix, " AND term>=? AND term<?", (prefix, end)))
    budget = MAX_UNION_POSTINGS
    for field, _, among, operands in checked(ranges, interval=1):
        sql = f"SELECT count(*) FROM (SELECT 1 FROM {table}{among} LIMIT ?)"
        values = (source.name, stored_field(source, field), *operands, budget + 1)
        budget -= source.db.execute(sql, values).fetchone()[0]
        if budget < 0:
            raise _Fallback(MANY_POSTINGS)
    found = []
    for field, prefix, among, operands in ranges:
        args = (source.name, stored_field(source, field))
        if prefix is None:
            pages = bulk.pages(source.db, TERM, (*args, *operands), POSTING)
            found += [(field, None, operands * len(page[0]), *page) for page in pages]
        else:
            options = {"order": ("term", "key"), "rest": among, "rest_params": operands}
            pages = bulk.pages(source.db, table, args, ("term", *POSTING), **options)
            found += [(field, prefix, *page) for page in pages]
    return found


def _statistics_of(source, words, postings):
    """The BM25Corpus of the namespace for the _postings_of() of some words, without any document."""
    stats = {field: BM25Field(_total(source, field), Counter(), {}, {}) for field in words}
    for field, prefix, terms, *_ in postings:
        if prefix is None:
            stats[field].frequencies[terms[0]] += len(terms)
    return BM25Corpus(source.count, stats)


def _corpus_of(source, words, schema):
    """The BM25Corpus with every document that has one of the words."""
    postings = _postings_of(source, words)
    corpus = _statistics_of(source, words, postings)
    numeric = type_of(schema.get("id")) == "uint"
    for field, _, *columns in postings:
        stats = corpus.fields[field]
        for term, key, tf, length in checked(zip(*columns, strict=True)):
            key = int(key) if numeric else key
            stats.documents.setdefault(key, {})[term] = tf
            stats.lengths[key] = length
    return corpus


class _Hits(NamedTuple):
    """Postings of one field as arrays, with the slots of their documents; see _postings_of."""

    field: str
    prefix: str | None
    terms: tuple | list
    slots: np.ndarray
    frequencies: np.ndarray
    lengths: np.ndarray


class _Clause(NamedTuple):
    """What a clause of a formula gives the documents under `keys`, and `rest`, which it gives others.

    `whole` tells whether the numbers of the documents are integers in ranking._score.
    """

    keys: list
    scores: np.ndarray
    rest: float
    whole: bool = False


def _column(source, field, schema):
    """(keys, values) of the documents with a value of a number or datetime attribute, or _Fallback.

    The values are a float64 array, or int64 milliseconds.
    """
    kind = type_of(schema.get(field))
    if kind not in ("uint", "int", "float", "datetime") or source.ranges.kind(field) != kind:
        raise _Fallback
    keys, values = [], []
    if kind == "float":
        rows = source.db.execute(
            "SELECT key,value FROM ordered WHERE name=? AND field=?", (source.name, field)
        )
        while page := rows.fetchmany(bulk.PAGE):
            check()
            keys.extend(key for key, _ in page)
            values.extend(value for _, value in page)
        return keys, np.array(values, dtype=np.float64)
    entries, names = "ordered WHERE name=? AND field=?", ("value", "key")
    for page, found in bulk.pages(source.db, entries, (source.name, field), names, order=names):
        keys.extend(found)
        values.extend(map(int, page) if kind == "uint" else page)
    return keys, np.array(values, dtype=np.int64 if kind == "datetime" else np.float64)


def _clause_values(source, clause, schema, columns):
    """The _Clause of a clause that is no BM25 leaf; `columns` keeps the _column() of each attribute.

    Raises _Fallback if the index does not hold what the clause reads. Conditions on words are left
    to _matching_ids().
    """
    from . import sparse_index
    from .source import mentioned

    if source.count > MAX_UNION_POSTINGS:
        raise _Fallback
    op = clause[0]
    if len(clause) == 3 and clause[1] == "SparseKNN" and op != "Dist":
        if (found := sparse_index.nonzero_scores(source, op, clause[2])) is None:
            raise _Fallback
        return _Clause(*found, 0.0)
    distance = op == "Dist" and len(clause) == 3
    if not distance and not reads_attribute(clause):
        if not WORD_OPERATORS.isdisjoint(mentioned({"rank_by": clause})):
            raise _Fallback
        if (selected := source._exact_predicate(clause, schema)) is None:
            raise _Fallback
        rows, params = selected.members()
        (keys,) = bulk.columns(source.db, f"SELECT key FROM ({rows})", params, ["key"])
        return _Clause(keys, np.ones(len(keys)), 0.0)
    field = clause[1][1] if distance else clause[1]
    if field not in columns:
        columns[field] = _column(source, field, schema)
    keys, values = columns[field]
    kind = type_of(schema.get(field))
    if not distance:
        return _Clause(keys, values, 0, whole=kind != "float")
    origin = _datetime(clause[2], field) if kind == "datetime" else float(clause[2])
    with np.errstate(over="ignore"):
        distances = np.abs(values - origin).astype(np.float64)
    if not np.isfinite(distances).all():
        raise ValueError("expected finite number")
    return _Clause(keys, distances, float(abs(origin)))


def _score_formula(source, expr, words, schema, others=()):
    """(_Scored documents of a formula, BM25Corpus without documents).

    The clauses are BM25 leaves and the `others` that _leaves() found. The scores equal those of
    _score bit for bit. The arrays have one more slot, for every document that no clause knows. A
    document in several batches of keys has the slot of the first, and the others stay empty.
    """
    postings = _postings_of(source, words)
    corpus = _statistics_of(source, words, postings)
    if others:
        try:
            _score([], expr, schema, corpus)
        except ValueError:
            raise _Fallback from None
    columns = {}
    clauses = {id(clause): _clause_values(source, clause, schema, columns) for clause in others}
    slot_of, keys, parts, hits_of, slots_by_keys = {}, [], [], {}, {}

    def slots_of(batch):
        slots = np.fromiter(
            map(slot_of.setdefault, batch, count(len(keys))), dtype=np.int64, count=len(batch)
        )
        keys.extend(batch)
        return slots

    for field, prefix, terms, batch, frequencies, lengths in postings:
        check()
        slots = slots_of(batch)
        arrays = (np.array(column, dtype=np.int64) for column in (frequencies, lengths))
        parts.append(_Hits(field, prefix, terms, slots, *arrays))
        found = (field, None, terms[0]) if prefix is None else (field, prefix, None)
        hits_of.setdefault(found, []).append(parts[-1])
    for clause in clauses.values():
        check()
        if id(clause.keys) not in slots_by_keys:
            slots_by_keys[id(clause.keys)] = slots_of(clause.keys)
    size = len(keys) + 1

    def leaf_scores(leaf):
        check()
        if (clause := clauses.get(id(leaf))) is not None:
            slots = slots_by_keys[id(clause.keys)]
            values = np.full(size, clause.rest, dtype=np.float64)
            values[slots] = clause.scores
            whole = np.full(size, type(clause.rest) is int)
            whole[slots] = clause.whole
            return Numbers(values, whole if whole.any() else None)
        field, _, query, *options = leaf
        _, _, prefix, *_ = _bm25_query(field, query, schema, *options)
        if not source.count:
            return Numbers(np.zeros(size))
        union = BM25Union(corpus, leaf, schema, size, exact_part=True)
        for term in union.terms:
            for hits in hits_of.get((field, None, term), ()):
                arrays = (hits.frequencies.astype(np.float64), hits.lengths.astype(np.float64))
                union.add(term, hits.slots, *arrays)
        scores = union.scores(size)
        begins = np.zeros(size)
        for hits in hits_of.get((field, prefix, None), ()) if prefix is not None else ():
            begins[hits.slots] = 1
        return Numbers(scores + begins)

    try:
        scores, rest = np.split(formula_scores(expr, size, leaf_scores), [size - 1])
    except Inexact:
        raise _Fallback from None
    if rest[0]:
        empty = np.ones(len(keys), dtype=bool)
        empty[np.fromiter(slot_of.values(), dtype=np.int64, count=len(slot_of))] = False
        scores[empty] = 0
    if rest[0] and len(slot_of) < source.count:
        if source.count > MAX_UNION_POSTINGS:
            raise _Fallback
        every = bulk.keys(source.db, "docs WHERE name=?", (source.name,))
        unknown = [key for key in every if key not in slot_of]
        keys += unknown
        scores = np.concatenate([scores, np.repeat(rest, len(unknown))])
    return _Scored(keys, scores, parts), corpus


def _combined_page(source, query, schema, selected, kept=set):
    """(stored keys, BM25Corpus) of the page of a _Query, whatever formula it has.

    The corpus has the words of just those documents, which is all that ranking the page reads.
    """
    needed = query.needed
    scored, corpus = _score_formula(source, query.expr, query.words, schema, query.others)
    if selected is None:
        numeric = type_of(schema.get("id")) == "uint"
        best = next(_in_rank_order(scored, numeric, needed), [])[:needed]
    else:
        best = _best_selected(source, scored, schema, needed, selected, kept)
    key_of = {slot: key for _, key, slot in best}
    wanted = np.zeros(len(scored.keys), dtype=bool)
    wanted[[*key_of]] = True
    for hits in scored.parts:
        stats = corpus.fields[hits.field]
        for place in np.flatnonzero(wanted[hits.slots]).tolist():
            key = key_of[int(hits.slots[place])]
            stats.documents.setdefault(key, {})[hits.terms[place]] = int(hits.frequencies[place])
            stats.lengths[key] = int(hits.lengths[place])
    return [str(key) for _, key, _ in best], corpus


def _select_unbounded(source, query, filters, part, schema):
    """(stored keys, BM25Corpus) of the page of a query that _select_bounded declines, or _Fallback.

    Such a query is billed for every document. What the index cannot answer of the filter is tested
    on documents, those that rank first.
    """
    if not source.covered:
        raise _Fallback
    selected, kept = None, set
    if filters is not None:
        if (selected := source._predicate(filters, schema)) is None:
            raise _Fallback
        if selected.residual is not None:
            kept = _filter_test(source, part, schema)
    expr, words, needed, terms, _ = query
    if not words:
        path = "formula-columns"
    elif any(found.prefixes for found in words.values()):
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
        page = _combined_page(source, query, schema, selected, kept)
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

    Raises ValueError if one of them is invalid, because only the ranking knows which error of a
    formula comes first. query._prepare leaves formulas unchecked, so invalid clauses do reach this
    function.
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

    Ranking such rows gives the same page, as BM25 leaves read only a row's ID and the corpus. The
    engine completes the rows of the page (IndexedSource.complete), so documents that an offset
    skips are never parsed.
    """
    sizes = {}
    for batch in checked(batched(keys, KEY_BATCH), interval=1):
        placeholders = ",".join("?" for _ in batch)
        sizes.update(
            source.db.execute(
                f"SELECT key,{bodies.LOGICAL} FROM docs WHERE name=? AND key IN ({placeholders})",
                (source.name, *batch),
            )
        )
    for key, size in sizes.items():
        source.bill(key, size)
    numeric = type_of(schema.get("id")) == "uint"
    return [{"id": int(key) if numeric else key} for key in keys if key in sizes]


def select(source, part, schema, metric, budget, attribute_cap):
    """(rows, BM25Corpus) with every row that can reach the page, or None when the query needs a scan.

    The rows may lack attributes that evaluating the part cannot read; see _stubs and
    unread_vectors. The result is None for an invalid query, whose errors the exhaustive path raises
    in the engine's order.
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
        return None
    if ranks_by_id(part):
        return _stubs(source, keys, schema), corpus
    return list(source.fetch(keys, unread_vectors(part, schema)).values()), corpus


def ranks_by_id(part):
    """Whether the IDs and the corpus are all that ranking the _select_keys() of a part reads."""
    others = []
    list(_leaves(part["rank_by"], others=others))
    return part.get("filters") is None and not others


def _scan_ranked(source, part, schema, budget):
    """What select() returns for a query that needs every document, but not its words, or None."""
    try:
        corpus = _statistics(source, part.get("rank_by"), schema, budget)
    except (_Fallback, ValueError):
        return None
    return source.scan(part, schema), corpus


def _postings_first(source, filters, schema, frequencies):
    """The exact Predicate of an Eq or In that is better tested after scoring, or None.

    `frequencies` are those of the words. Scoring a posting takes about as long as looking up one
    word of one key. So all postings are scored first if they are fewer than the lookups for the
    matching keys and the postings that those find.
    """
    field, op, value = attributes.normalised(filters)
    if value is None or attributes.fields(schema).get(field, "[]").startswith("[]"):
        return None
    if op == "In" and (
        len(value) > attributes.MAX_STREAM_OPERANDS or "in-stream" in index_settings.disabled
    ):
        return None
    if "bm25-filter" in index_settings.disabled or frequencies.total() > MAX_UNION_POSTINGS:
        return None
    selected = source._predicate(filters, schema)
    if selected is None or selected.residual is not None:
        return None
    rows, params = selected.members()
    matches = source.db.execute(f"SELECT count(*) FROM ({rows})", params).fetchone()[0]
    check()
    found = frequencies.total() * matches / max(1, source.count)
    return selected if frequencies.total() <= matches * len(frequencies) + found else None


def combines(rank_by):
    """Whether a ranking that select() answers is a formula, not a single BM25 leaf."""
    return len(rank_by) not in (3, 4) or rank_by[1] != "BM25"


class _Query(NamedTuple):
    """A ranking that combines BM25 leaves and `others`, see _leaves(), and the page it is for."""

    expr: list
    words: dict
    needed: int
    leaf_terms: set | None
    others: list = []


def _parse(part, schema, budget):
    """The _Query of a part, or _Fallback."""
    from .query import FORMULAS, _parse_limit

    expr = part.get("rank_by")
    others = []
    words = _words(_leaves(expr, others=others), schema)
    if not words:
        _allow_columns()
        if not others or expr[0] not in FORMULAS or expr[1] in ("asc", "desc"):
            raise _Fallback
    limit, offset, per = _parse_limit(part, schema, required=True)
    if per is not None:
        raise _Fallback
    if sum(len(found.terms) for found in words.values()) > budget:
        raise _Fallback(MANY_TERMS)
    leaf_terms = None
    if not combines(expr):
        terms, prefixes = words[expr[0]]
        leaf_terms = terms if not prefixes and len(terms) <= MAX_STREAM_TERMS else None
    return _Query(expr, words, limit + offset, leaf_terms, others)


def _select_keys(source, part, schema, metric, budget, attribute_cap):
    """(stored keys, BM25Corpus) of documents among which are those of the page, or _Fallback."""
    query, filters = _parse(part, schema, budget), part.get("filters")
    try:
        if not _only_words(query.expr) or any(found.prefixes for found in query.words.values()):
            raise _Fallback
        if filters is None:
            return _select_unfiltered(source, query, schema, metric, budget)
        return _select_bounded(source, query, filters, schema, metric, budget, attribute_cap)
    except _Fallback:
        return _select_unbounded(source, query, filters, part, schema)


def _select_unfiltered(source, query, schema, metric, budget):
    """The page of exact words without a filter: a stream for many postings, else from all of them."""
    expr, words, needed, leaf_terms, _ = query
    if _over_budget(source, words, budget):
        if leaf_terms is None:
            raise _Fallback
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
        posting_limit = min(budget, candidate_cap(MAX_FILTER_POSTINGS, documents))
        ids, corpus = _load(source, query.words, schema, posting_limit, None)
        return sorted(map(str, ids)), corpus
    except _Fallback:
        if page := _along_filter(source, query, filters, schema, metric):
            return page
        raise


def _along_filter(source, query, filters, schema, metric):
    """The page of one leaf for a filter that amounts to an Eq or In, or None."""
    expr, _, needed, terms, _ = query
    if terms is None or attributes.normalised(filters)[1] not in ("Eq", "In"):
        return None
    corpus = _leaf_corpus(source, expr[0], terms)
    frequencies = corpus.fields[expr[0]].frequencies
    if (selected := _postings_first(source, filters, schema, frequencies)) is not None:
        return _stream(source, expr, terms, schema, metric, needed, None, selected, corpus)
    if (keys := scalar_equality_keys(source, filters, schema)) is None:
        return None
    return _stream(source, expr, terms, schema, metric, needed, keys, None, corpus)
