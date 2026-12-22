"""The vectorised multi-term BM25 union against _bm25, the per-document merge and the scan."""

import itertools
import random
import uuid
from collections import Counter

import numpy as np
import pytest

from reef import deadline, index, ranking, text_index

VOCABULARY = [f"w{i}" for i in range(12)]
OPTIONS = [
    {},
    {"k1": 1e-9},
    {"k1": 1e6, "k3": 1e-9},
    {"b": 0},
    {"b": 1, "k1": 0.37},
    {"k1": 1.7, "b": 0.3, "k3": 1e9},
]


def schema_of(options):
    """A schema whose ``text`` field has the given BM25 options."""
    return {"text": {"type": "string", "full_text_search": options}}


def random_corpus(rng, size, terms):
    """A corpus of ``size`` documents over ``terms``; ``w0`` occurs in every document."""
    documents, lengths = {}, {}
    for key in range(size):
        present = [term for term in terms if term == "w0" or rng.random() < 0.6]
        documents[key] = Counter({term: rng.choice([1, 1, 2, 3, 17, 400]) for term in present})
        # Lengths are independent of the frequencies, so that every pair of them occurs.
        lengths[key] = rng.choice([1, 2, 5, 1000, 8191]) + rng.randrange(50)
    frequencies = Counter(term for words in documents.values() for term in words)
    field = ranking.BM25Field(sum(lengths.values()), frequencies, documents, lengths)
    return ranking.BM25Corpus(size, {"text": field})


def union_scores(corpus, expr, schema, batch):
    """Scores of every document from BM25Union, fed in batches of ``batch`` postings."""
    stats = corpus.fields["text"]
    union = ranking.BM25Union(corpus, expr, schema, len(stats.documents))
    for term in union.terms:
        holders = [key for key, words in stats.documents.items() if term in words]
        for keys in itertools.batched(holders, batch):
            union.add(
                term,
                np.array(keys),
                np.array([stats.documents[key][term] for key in keys], dtype=np.float64),
                np.array([stats.lengths[key] for key in keys], dtype=np.float64),
            )
    return union.scores(len(stats.documents)).tolist()


@pytest.mark.parametrize("options", OPTIONS)
def test_union_scores_equal_the_per_document_scores_bit_for_bit(options):
    rng = random.Random(repr(options))
    schema = schema_of(options)
    differs_from_plain_addition = 0
    for count in range(2, 9):
        corpus = random_corpus(rng, 700, VOCABULARY[:count])
        # Shuffled order, repeated terms and one term that no document contains.
        query = VOCABULARY[:count] + rng.choices(VOCABULARY[:count], k=3) + ["absent"]
        rng.shuffle(query)
        expr = ["text", "BM25", " ".join(query)]
        keys = list(corpus.fields["text"].documents)
        expected = ranking._bm25(keys, corpus, "text", expr[2], schema, ids_only=True)
        assert min(expected) > 0
        for batch in (64, 8192):
            assert union_scores(corpus, expr, schema, batch) == expected
        plain = np.zeros(len(keys))
        for term in dict.fromkeys(query):
            alone = ranking._bm25(
                keys, corpus, "text", " ".join([term] * query.count(term)), schema, ids_only=True
            )
            plain = plain + np.array(alone)
        differs_from_plain_addition += int((plain != np.array(expected)).sum())
    # The corpora must exercise the compensation in sum(), or the equality above proves little.
    assert differs_from_plain_addition > 0


def test_union_adds_in_query_order_like_the_builtin_sum(monkeypatch):
    # Ordinary scores hardly ever depend on the order, so feed chosen contributions directly.
    monkeypatch.setattr(ranking, "_bm25_contributions", lambda weight, values, *others: values)
    rng = random.Random(5)
    terms = VOCABULARY[:5]
    corpus = random_corpus(rng, 5000, terms)
    documents = corpus.fields["text"].documents
    exponents = [0, 1, 52, 53, 54, 105, 106, 107, 108]
    for words in documents.values():
        for term in words:
            words[term] = rng.choice([1.0, 1.5, 1 + 2**-52]) * 2.0 ** -rng.choice(exponents)
    query = ["w3", "w0", "w4", "w1", "w2"]
    contributions = [[words[term] for term in query if term in words] for words in documents.values()]
    expected = [sum(values) for values in contributions]
    assert expected != [sum(reversed(values)) for values in contributions]
    expr = ["text", "BM25", " ".join(query)]
    assert union_scores(corpus, expr, schema_of({}), 512) == expected


def test_non_finite_scores_are_rejected_like_rank():
    schema = schema_of({"k1": 1e308})
    corpus = random_corpus(random.Random(1), 20, VOCABULARY[:2])
    expr = ["text", "BM25", "w0 w1"]
    rows = [{"id": key} for key in range(20)]
    with pytest.raises(ValueError, match="expected finite number"):
        ranking.rank(rows, expr, schema, None, corpus=corpus)
    with pytest.raises(ValueError, match="expected finite number"):
        union_scores(corpus, expr, schema, 8)


def test_union_rejects_prefix_queries():
    corpus = random_corpus(random.Random(1), 5, VOCABULARY[:2])
    expr = ["text", "BM25", "w0 w1", {"last_as_prefix": True}]
    with pytest.raises(ValueError):
        ranking.BM25Union(corpus, expr, schema_of({}), 5)


def spied(patch, name, calls):
    """Record in ``calls`` when the text_index function ``name`` runs."""
    original = getattr(text_index, name)

    def spy(*args):
        calls.append(name)
        return original(*args)

    patch.setattr(text_index, name, spy)


def answer(client, monkeypatch, body, path, *, budget=5, cap=None, batch=None, expected_calls=1):
    """The response to ``body``, asserting that ``path`` (None: the scan) selected its rows."""
    calls = []
    with monkeypatch.context() as patch:
        patch.setenv("REEF_INDEX", "0" if path is None else "1")
        patch.setattr(index.settings, "posting_budget", budget)
        # A cap of one keeps filters away from the point-lookup path, so they are streamed too.
        patch.setattr(index.settings, "attribute_cap", 1)
        if cap is not None:
            patch.setattr(text_index, "MAX_UNION_POSTINGS", cap)
        if batch is not None:
            patch.setattr(text_index, "VECTOR_BATCH", batch)
            patch.setattr(text_index, "KEY_BATCH", batch)
        for name in ("_union_winners", "_merged_winners", "bm25_page"):
            spied(patch, name, calls)
        response = client.post("/v2/namespaces/docs/query", json=body)
    assert response.status_code == 200, response.text
    assert calls == ([] if path is None else [path] * expected_calls), body
    result = response.json()
    for timer in ("server_total_ms", "query_execution_ms"):
        result["performance"].pop(timer, None)
    return result


MAKE_ID = {
    # Above 2**63, where a signed or floating-point conversion would lose the ID.
    "uint": lambda n: n if n % 2 else 2**64 - 1 - n,
    "string": lambda n: f'{n},"é',
    "uuid": lambda n: str(uuid.UUID(int=n * 2654435761 % 2**128)),
}


def load(client, id_kind, size=240):
    """Write documents with few distinct scores, so that long runs of them tie."""
    rng = random.Random(7)
    rows = []
    for n in range(1, size + 1):
        words = ["coral"] * rng.choice([0, 1, 1, 2]) + ["kelp"] * rng.choice([0, 0, 1])
        words += ["reef"] * (n % 5 != 0) + ["sand"] * 2 + ["pearl"] * (n % 80 == 0)
        rows.append({"id": MAKE_ID[id_kind](n), "text": " ".join(words), "group": n % 2})
    rng.shuffle(rows)
    schema = {"id": id_kind, "text": {"type": "string", "full_text_search": True}}
    response = client.post("/v2/namespaces/docs", json={"schema": schema, "upsert_rows": rows})
    assert response.is_success, response.text
    return rows


def postings_of(rows, terms):
    """Number of postings the terms have together."""
    return sum(term in row["text"].split() for row in rows for term in terms)


@pytest.mark.parametrize("id_kind", list(MAKE_ID))
def test_union_matches_the_merge_and_the_scan(client, monkeypatch, id_kind):
    load(client, id_kind)
    pages = [{"top_k": 1}, {"top_k": 7}, {"top_k": 9, "offset": 4}, {"limit": 25, "offset": 90}]
    pages += [{"limit": 10, "offset": 230}, {"limit": 1000}, {"limit": 10, "offset": 5000}]
    queries = ["coral pearl", "coral kelp reef", "reef coral reef absent", "sand coral pearl kelp reef"]
    filters = [None, ["group", "Eq", 1]]
    for query, page, condition in itertools.product(queries, pages, filters):
        body = {"rank_by": ["text", "BM25", query], **page}
        if condition:
            body["filters"] = condition
        scan = answer(client, monkeypatch, body, None)
        merged = answer(client, monkeypatch, body, "_merged_winners", cap=0)
        assert merged["rows"] == scan["rows"], body
        for batch in (3, 50, 500):
            # Rows and every billing and performance field.
            assert answer(client, monkeypatch, body, "_union_winners", batch=batch) == merged, body


def test_filtered_single_term_uses_the_union(client, monkeypatch):
    load(client, "uint")
    body = {"rank_by": ["text", "BM25", "coral"], "filters": ["group", "Eq", 0], "limit": 12}
    scan = answer(client, monkeypatch, body, None)
    merged = answer(client, monkeypatch, body, "_merged_winners", cap=0)
    assert answer(client, monkeypatch, body, "_union_winners") == merged
    assert merged["rows"] == scan["rows"]
    # No document contains the term, and a query may have no terms at all.
    for text in ("absent", "", "!!"):
        body["rank_by"] = ["text", "BM25", text]
        assert answer(client, monkeypatch, body, "_union_winners")["rows"] == []


def test_both_sides_of_the_posting_budget_and_the_union_cap(client, monkeypatch):
    rows = load(client, "uint")
    body = {"rank_by": ["text", "BM25", "coral kelp"], "limit": 30, "offset": 20}
    postings = postings_of(rows, ["coral", "kelp"])
    assert postings > 100
    results = [
        answer(client, monkeypatch, body, "bm25_page", budget=postings),
        answer(client, monkeypatch, body, "_union_winners", budget=postings - 1),
        answer(client, monkeypatch, body, "_union_winners", cap=postings),
        answer(client, monkeypatch, body, "_merged_winners", cap=postings - 1),
    ]
    assert all(result == results[0] for result in results)
    assert results[0]["rows"] == answer(client, monkeypatch, body, None)["rows"]


def test_hybrid_and_fused_queries_match(client, monkeypatch):
    load(client, "string")
    parts = [
        {"rank_by": ["text", "BM25", "coral kelp"], "limit": 15, "include_attributes": ["group"]},
        {"rank_by": ["text", "BM25", "reef pearl"], "limit": 15},
    ]
    for body in (
        {"queries": parts},
        {"queries": parts, "rerank_by": ["RRF"], "limit": 9},
    ):
        merged = answer(client, monkeypatch, body, "_merged_winners", cap=0, expected_calls=2)
        union = answer(client, monkeypatch, body, "_union_winners", expected_calls=2)
        scan = answer(client, monkeypatch, body, None)
        assert union == merged
        assert union["results"] == scan["results"]


def test_winner_corpus_has_the_shape_the_merge_returns(client, monkeypatch):
    load(client, "uint")
    corpora = []
    original = text_index._stream

    def spy(*args):
        corpora.append(original(*args))
        return corpora[-1]

    monkeypatch.setattr(text_index, "_stream", spy)
    body = {"rank_by": ["text", "BM25", "kelp coral reef"], "limit": 40, "offset": 3}
    answer(client, monkeypatch, body, "_union_winners")
    answer(client, monkeypatch, body, "_merged_winners", cap=0)
    union, merged = corpora
    assert union == merged
    field = union[1].fields["text"]
    assert len(field.documents) == 43
    assert {type(key) for key in field.documents} == {int}
    assert {type(words) for words in field.documents.values()} == {Counter}
    assert {type(length) for length in field.lengths.values()} == {int}


def test_union_checks_the_deadline_for_every_batch(client, monkeypatch):
    rows = load(client, "uint")
    checks = []
    monkeypatch.setattr(text_index, "check", lambda: checks.append(deadline.check()))
    body = {"rank_by": ["text", "BM25", "coral kelp"], "limit": 5}
    answer(client, monkeypatch, body, "_union_winners", batch=10)
    assert len(checks) >= postings_of(rows, ["coral", "kelp"]) / 10
