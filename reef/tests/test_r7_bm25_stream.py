"""The vectorised single-term BM25 stream against the per-document stream and the exhaustive scan."""

import random
import sqlite3

import numpy as np
import pytest
from conftest import verified, write

from reef import attributes, builder, index, ordered, ranking, text_index
from reef.store import Store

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


# The last category is longer than a posting may be.
KINDS = ["a", "b", "c", "d" * 300]
MANY = [f"nothing {number}" for number in range(38)]
STREAMED = [
    ["kind", "In", ["a"]],
    ["kind", "In", ["b", "a"]],
    ["kind", "In", ["a", "a", "b", "a", "nothing"]],
    ["kind", "In", [*MANY, "a", "c"]],
    ["number", "In", [1, 2, 2]],
    ["And", [["kind", "Eq", "a"]]],
    ["Or", [["And", [["Or", [["kind", "Eq", "a"]]]]]]],
    ["And", [["And", []], ["kind", "In", ["a", "b"]]]],
]
NOT_STREAMED = [
    ["kind", "In", ["a", None]],
    ["kind", "In", ["a", "b", KINDS[3]]],
    ["tags", "In", ["a", "b"]],
    ["Not", ["kind", "Eq", "b"]],
    ["And", [["kind", "Eq", "a"], ["number", "Gt", 0]]],
    ["Or", [["kind", "Eq", "a"], ["kind", "Eq", "b"]]],
]


@pytest.fixture
def filtered(client, monkeypatch):
    """240 documents of which every condition above matches more than the planner may fetch."""
    rng = random.Random(12)
    rows = [
        {
            # Few distinct texts, so many scores are equal.
            "id": key,
            "text": " ".join(["coral"] * rng.choice([1, 1, 2]) + ["reef"] * rng.choice([0, 1])),
            "kind": rng.choice([*KINDS[:2], *KINDS, None]),
            "number": rng.randint(0, 3),
            "tags": rng.sample(KINDS[:3], 2),
        }
        for key in range(240)
    ]
    schema = {"text": {"type": "string", "full_text_search": True}, "tags": "[]string"}
    assert client.post("/v2/namespaces/docs", json={"schema": schema, "upsert_rows": rows}).is_success
    monkeypatch.setattr(index.settings, "attribute_cap", 5)
    monkeypatch.setattr(index.settings, "posting_budget", 50)
    return client


def _streams(client, monkeypatch, body, disabled=()):
    """(rows, how many filters were read as a stream, documents billed)."""
    calls = []
    stream = text_index._stream

    def spy(*args):
        calls.append(args)
        return stream(*args)

    with monkeypatch.context() as patch:
        patch.setattr(text_index, "_stream", spy)
        patch.setattr(index.settings, "disabled", set(disabled))
        response = client.post("/v2/namespaces/docs/query", json=body)
    assert response.is_success, response.text
    answer = response.json()
    return answer["rows"], len(calls), answer["performance"]["exhaustive_search_count"]


@pytest.mark.parametrize("words", ["coral", "reef coral coral"])
@pytest.mark.parametrize("expr", STREAMED + NOT_STREAMED, ids=lambda expr: str(expr)[:40])
def test_filters_read_as_a_stream_equal_the_scan(filtered, monkeypatch, expr, words):
    streamed = expr in STREAMED
    for page in ({"limit": 1}, {"limit": 7, "offset": 5}, {"limit": 500}):
        body = {"rank_by": ["text", "BM25", words], "filters": expr} | page
        monkeypatch.setenv("REEF_INDEX", "0")
        expected, *_ = _streams(filtered, monkeypatch, body)
        monkeypatch.setenv("REEF_INDEX", "1")
        rows, streams, billed = _streams(filtered, monkeypatch, body)
        assert (rows, streams) == (expected, streamed)
        assert billed == (len(expected) + page.get("offset", 0) if streamed else 240)
        off = {"normalise", "in-stream"}
        assert _streams(filtered, monkeypatch, body, off) == (expected, 0, 240)


def test_an_in_with_too_many_operands_is_not_streamed(filtered, monkeypatch):
    monkeypatch.setattr(attributes, "MAX_STREAM_OPERANDS", 3)
    for operands, streams in ((["a", "b", "c"], 1), (["a", "b", "c", "c"], 0)):
        body = {"rank_by": ["text", "BM25", "coral"], "filters": ["kind", "In", operands], "limit": 9}
        assert _streams(filtered, monkeypatch, body)[1] == streams


def test_a_rare_word_is_still_answered_from_its_postings(filtered, monkeypatch):
    """What the planner could answer before the In stream keeps its path and its billing."""
    row = {"id": 999, "text": "anemone", "kind": "a"}
    assert filtered.post("/v2/namespaces/docs", json={"upsert_rows": [row]}).is_success
    for expr in (["kind", "In", ["a", "b"]], ["And", [["kind", "Eq", "a"]]]):
        body = {"rank_by": ["text", "BM25", "anemone"], "filters": expr, "limit": 3}
        rows, streams, billed = _streams(filtered, monkeypatch, body)
        assert ([row["id"] for row in rows], streams, billed) == ([999], 0, 1)


def test_a_selective_filter_is_charged_for_the_postings_it_reads(client, monkeypatch):
    """1,000 matching documents and 30 words: 30,000 look-ups, but few postings."""
    rng = random.Random(30)
    words = [f"word{number}" for number in range(3000)]
    rows = [
        {"id": key, "text": " ".join(rng.sample(words, 20)), "kind": "a" if key < 1000 else "b"}
        for key in range(4100)
    ]
    schema = {"text": {"type": "string", "full_text_search": True}}
    assert client.post("/v2/namespaces/docs", json={"schema": schema, "upsert_rows": rows}).is_success
    query = " ".join(words[:30])
    body = {"rank_by": ["text", "BM25", query], "filters": ["kind", "Eq", "a"], "limit": 10}
    rows, _, billed = _streams(client, monkeypatch, body)
    assert len(rows) == 10 and billed <= 1000
    assert _streams(client, monkeypatch, body, {"term-budget"}) == (rows, 0, 4100)
    monkeypatch.setenv("REEF_INDEX", "0")
    assert _streams(client, monkeypatch, body)[0] == rows
    # The postings themselves still have a limit.
    monkeypatch.setenv("REEF_INDEX", "1")
    monkeypatch.setattr(index.settings, "posting_budget", 100)
    assert _streams(client, monkeypatch, body) == (rows, 0, 4100)


PLAIN = {
    "text": {"type": "string", "full_text_search": True},
    "kind": {"type": "string", "filterable": False},
    "n": {"type": "int", "filterable": False},
}
CHANGED = {
    "text": {"type": "string", "full_text_search": {"ascii_folding": True}},
    "kind": {"type": "string", "filterable": True},
    "n": {"type": "int", "filterable": True},
}


def _interrupt(patch, module):
    """Let the entries of one document fail."""
    entries = module.entries

    def interrupted(row, indexed):
        if row["id"] == 5:
            raise sqlite3.OperationalError("interrupted")
        return entries(row, indexed)

    patch.setattr(module, "entries", interrupted)


def _twenty_documents(path, schema):
    store = Store(path)
    rows = [{"id": key, "text": "coral", "kind": "a", "n": key} for key in range(20)]
    write(store, "docs", {"schema": schema, "upsert_rows": rows})
    return store


@pytest.mark.parametrize("module", [text_index, attributes, ordered])
def test_an_interrupted_backfill_closes_its_documents(tmp_path, monkeypatch, module):
    """The exception keeps the frames of the write alive, and perhaps ends on another thread."""
    store = _twenty_documents(tmp_path / "docs.db", PLAIN)
    groups, opened = builder._groups, []

    def watched(stored, *args):
        opened.append(stored)
        return groups(stored, *args)

    with monkeypatch.context() as patch:
        patch.setattr(builder, "_groups", watched)
        _interrupt(patch, module)
        with pytest.raises(sqlite3.OperationalError, match="interrupted") as failure:
            write(store, "docs", {"schema": CHANGED})
        assert opened, failure
        for cursor in opened:
            # Not only its connection, of which the message would speak otherwise.
            with pytest.raises(sqlite3.ProgrammingError, match="closed cursor"):
                cursor.fetchone()
    assert verified(store, "docs") == []
    write(store, "docs", {"schema": CHANGED})
    assert verified(store, "docs") == []


@pytest.mark.parametrize(
    ("build", "module"),
    [
        (index.rebuild, text_index),
        (index.rebuild, attributes),
        (index.rebuild, ordered),
        (index.upgrade, ordered),
    ],
)
def test_an_interrupted_rebuild_closes_its_documents(tmp_path, monkeypatch, build, module):
    """In one transaction, as for a namespace with few documents."""
    store = _twenty_documents(tmp_path / "docs.db", CHANGED)
    documents, opened, closed = store.documents, [], []

    def watched(db, name):
        opened.append(name)
        try:
            yield from documents(db, name)
        finally:
            closed.append(db.in_transaction)

    # Smaller than the namespace, so that documents are left to read when the build fails.
    monkeypatch.setattr(index, "REBUILD_BATCH_ROWS", 7)
    with monkeypatch.context() as patch:
        patch.setattr(store, "documents", watched)
        _interrupt(patch, module)
        with pytest.raises(sqlite3.OperationalError, match="interrupted") as failure:
            with store.transaction(write=True) as db:
                build(store, db, "docs")
        assert opened == ["docs"] and closed == [True], failure
    assert verified(store, "docs") == []
    with store.transaction(write=True) as db:
        build(store, db, "docs")
    assert verified(store, "docs") == []
