"""The vectorised single-term BM25 stream against the per-document stream and the exhaustive scan."""

import random

import numpy as np
import pytest

from reef import index, ranking, text_index

QUERIES = [
    {"rank_by": ["text", "BM25", "coral"], "top_k": 1},
    {"rank_by": ["text", "BM25", "coral"], "top_k": 7},
    {"rank_by": ["text", "BM25", "coral coral"], "top_k": 9, "offset": 4},
    {"rank_by": ["text", "BM25", "coral", {"last_as_prefix": False}], "limit": 25, "offset": 30},
    {"rank_by": ["text", "BM25", "coral"], "top_k": 10, "offset": 200},
]


def rows_of(client, monkeypatch, body, *, indexed, budget=None, single=True, batch=None):
    """Rows of one query; with `indexed`, assert the streaming path served it."""
    calls = []
    original = text_index._single_term_winners

    def spy(*args):
        calls.append(args)
        return original(*args)

    monkeypatch.setenv("REEF_INDEX", "1" if indexed else "0")
    with monkeypatch.context() as patch:
        patch.setattr(text_index, "_single_term_winners", spy)
        if budget is not None:
            patch.setattr(index.settings, "posting_budget", budget)
        if batch is not None:
            patch.setattr(text_index, "VECTOR_BATCH", batch)
        if not single:
            # Force the per-document stream that served every streamed query before.
            patch.setattr(text_index, "_stream", _legacy_stream(text_index._stream))
            # Two terms would otherwise be ranked by the vectorised union.
            patch.setattr(text_index, "MAX_UNION_POSTINGS", 0)
        response = client.post("/v2/namespaces/docs/query", json=body)
    assert response.status_code == 200, response.text
    if indexed and single:
        assert calls, body
    return response.json()


def _legacy_stream(stream):
    """_stream with the single-term branch disabled (a second, unused term defeats it)."""

    def run(source, expr, terms, *args, **kwargs):
        return stream(source, expr, set(terms) | {"\x00unused"}, *args, **kwargs)

    return run


@pytest.mark.parametrize("id_kind", ["uint", "string"])
def test_single_term_stream_matches_both_reference_paths(client, monkeypatch, id_kind):
    make_id = int if id_kind == "uint" else str
    rng = random.Random(7)
    rows = []
    for key in range(1, 241):
        # Few distinct (tf, length) pairs, so long runs of tied scores cross batch boundaries.
        words = ["coral"] * rng.choice([1, 1, 1, 2, 3]) + ["kelp"] * rng.choice([0, 1, 4])
        rows.append({"id": make_id(key), "text": " ".join(words) if key % 9 else "sand"})
    schema = {"id": id_kind, "text": {"type": "string", "full_text_search": True}}
    response = client.post("/v2/namespaces/docs", json={"schema": schema, "upsert_rows": rows})
    assert response.is_success
    for body in QUERIES:
        exhaustive = rows_of(client, monkeypatch, body, indexed=False)
        for batch in (3, 7, 64, 8192):
            fast = rows_of(client, monkeypatch, body, indexed=True, budget=5, batch=batch)
            assert fast["rows"] == exhaustive["rows"], (body, batch)
        legacy = rows_of(client, monkeypatch, body, indexed=True, budget=5, single=False)
        fast = rows_of(client, monkeypatch, body, indexed=True, budget=5, batch=7)
        assert fast == {**legacy, "performance": fast["performance"]}, body


def test_term_scores_equal_the_per_document_scores():
    rng = random.Random(11)
    schema = {"text": {"type": "string", "full_text_search": {"k1": 1.7, "b": 0.3}}}
    lengths = [rng.randint(1, 400) for _ in range(500)]
    frequencies = [rng.randint(1, min(9, length)) for length in lengths]
    field = ranking.BM25Field(
        sum(lengths), {"coral": 400}, {key: {"coral": tf} for key, tf in enumerate(frequencies)}, {}
    )
    field.lengths = dict(enumerate(lengths))
    corpus = ranking.BM25Corpus(900, {"text": field})
    expr = ["text", "BM25", "coral coral"]
    expected = ranking._bm25(list(range(500)), corpus, "text", expr[2], schema, ids_only=True)
    scores = ranking.bm25_term_scores(
        np.array(frequencies, dtype=np.float64),
        np.array(lengths, dtype=np.float64),
        corpus,
        expr,
        schema,
    )
    assert scores.tolist() == expected
    with pytest.raises(ValueError):
        ranking.bm25_term_scores(np.ones(1), np.ones(1), corpus, ["text", "BM25", "a b"], schema)
