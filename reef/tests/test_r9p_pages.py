"""Ranked pages read only what they need: BM25 pages parse only the documents they return."""

import json
import random
import uuid
from itertools import cycle

import pytest

from reef import bodies, index, source, text_index
from reef.deadline import QueryTimeout, query_deadline
from reef.source import IndexedSource
from reef.store import Store
from reef.writes import logical_size

URL = "/v2/namespaces/docs"
SCHEMA = {
    "text": {"type": "string", "full_text_search": True},
    "note": {"type": "string", "full_text_search": True},
    "cat": "string",
    "n": "int",
    "vec": {"type": "[4]f32", "ann": True},
    "other": {"type": "[2]f32", "ann": True},
}
WORDS = ["coral", "reef", "kelp", "wrasse"]
SIZE = 120
IDS = {
    "uint": lambda i: i * 7 + 1,
    "string": lambda i: f"k{i}é",
    "uuid": lambda i: str(uuid.UUID(int=i * 7919 + 5)),
}
CORAL = {"rank_by": ["text", "BM25", "coral"]}
TWO = {"rank_by": ["text", "BM25", "coral reef"]}
SUM = {
    "rank_by": [
        "Sum",
        [["text", "BM25", "coral reef"], ["Product", 0.5, ["note", "BM25", "kelp coral"]]],
    ]
}
EQ = {"filters": ["cat", "Eq", "a"]}
PROJECTIONS = [
    {},
    {"include_attributes": False},
    {"include_attributes": []},
    {"include_attributes": ["id"]},
    {"include_attributes": True},
    {"include_attributes": ["cat"]},
    {"include_attributes": ["vec", "cat"]},
    {"include_attributes": ["other"]},
    {"exclude_attributes": ["vec"]},
    {"exclude_attributes": []},
    {"exclude_attributes": [name for name in SCHEMA if name != "n"]},
]


def make_rows(kind):
    """Return documents with ties, nulls, missing attributes and members in varying order."""
    rng = random.Random(3)
    rows = []
    for i in range(SIZE):
        row = {
            "text": " ".join(rng.choices(WORDS, k=rng.randrange(1, 7))),
            "note": " ".join(rng.choices(WORDS, k=rng.randrange(3))),
            "cat": rng.choice("ab"),
            "n": rng.choice([None, 1, 2]),
            "vec": [round(rng.gauss(0, 1), 3) for _ in range(4)],
            "other": [i, 1],
        }
        members = list(row.items())
        rng.shuffle(members)
        rows.append({"id": IDS[kind](i), **dict(members)})
    rng.shuffle(rows)
    return rows


@pytest.fixture(params=bodies.FORMATS)
def body_format(request, monkeypatch):
    """Create databases in each of the forms of a stored document; name it before the client."""
    monkeypatch.setenv(bodies.FORMAT_VARIABLE, str(request.param))
    return request.param


@pytest.fixture(params=IDS)
def docs(client, request):
    body = {"schema": {"id": request.param} | SCHEMA, "distance_metric": "cosine_distance"}
    response = client.post(URL, json=body | {"upsert_rows": make_rows(request.param)})
    assert response.is_success, response.text
    return client


@pytest.fixture
def parsed(monkeypatch):
    """Collect the keys of the documents whose body is read on demand, in order; a scan adds "scan"."""
    seen = []
    body, scan = IndexedSource._body, Store.scan

    def read(self, key):
        seen.append(key)
        return body(self, key)

    def scanned(self, *args, **options):
        seen.append("scan")
        return scan(self, *args, **options)

    monkeypatch.setattr(IndexedSource, "_body", read)
    monkeypatch.setattr(Store, "scan", scanned)
    return seen


def ask(client, body):
    """Return (rows or results, bytes queried, documents examined) of a query."""
    response = client.post(f"{URL}/query", json=body)
    assert response.status_code == 200, response.text
    answer = response.json()
    billed = answer["billing"]["billable_logical_bytes_queried"]
    examined = answer["performance"]["exhaustive_search_count"]
    return json.dumps(answer.get("rows", answer.get("results"))), billed, examined


def reference(client, monkeypatch, body):
    """Return the rows of a query as the exhaustive engine answers it."""
    with monkeypatch.context() as patch:
        patch.setenv("REEF_INDEX", "0")
        return ask(client, body)[0]


def stored_sizes(client):
    """Return the logical bytes by key of each document, which are billed in either format."""
    with client.app.state.startup.store.transaction() as db:
        store = client.app.state.startup.store
        schema = store.info(db, "docs")["schema"]
        return {str(row["id"]): logical_size(row, schema) for row in store.documents(db, "docs")}


def use_path(patch, path):
    """Make an unfiltered or broadly filtered BM25 query take one of the planner's paths."""
    if path != "page":
        patch.setattr(index.settings, "posting_budget", 8)
        patch.setattr(index.settings, "attribute_cap", 1)
    if path == "merge":
        patch.setattr(text_index, "MAX_UNION_POSTINGS", 0)


@pytest.mark.parametrize("path", ["page", "stream", "merge"])
@pytest.mark.parametrize("ranking", [CORAL, TWO])
def test_deep_pages_parse_only_the_returned_documents(docs, monkeypatch, parsed, ranking, path):
    sizes = stored_sizes(docs)
    ranked = json.loads(reference(docs, monkeypatch, ranking | {"limit": SIZE}))
    order = [str(hit["id"]) for hit in ranked]
    pages = cycle(((30, 5), (0, 1), (60, 7), (1, SIZE), (len(order) - 2, 5), (len(order), 3)))
    for projection, (offset, limit) in zip(PROJECTIONS, pages):
        page = ranking | {"offset": offset, "limit": limit} | projection
        expected = reference(docs, monkeypatch, page)
        with monkeypatch.context() as patch:
            use_path(patch, path)
            parsed.clear()
            rows, billed, examined = ask(docs, page)
        assert rows == expected, page
        included = projection.get("include_attributes", "exclude_attributes" in projection)
        shown = included if isinstance(included, bool) else {*included} - {"id"}
        assert parsed == (order[offset : offset + limit] if shown else [])
        billable = order[: offset + limit]
        assert (billed, examined) == (sum(map(sizes.get, billable)), len(billable)), page


@pytest.mark.parametrize("path", ["page", "stream", "merge"])
def test_filtered_and_composed_pages_match_the_scan(docs, monkeypatch, path):
    bodies = (
        SUM,
        SUM | EQ,
        TWO | EQ,
        CORAL | {"filters": ["n", "Lt", 2]},
        CORAL | {"filters": ["And", [["cat", "Eq", "b"], ["n", "Gte", 1]]]},
        TWO | {"filters": ["text", "ContainsAllTokens", "kelp"]},
    )
    for body, projection in zip(bodies * 4, cycle(PROJECTIONS)):
        page = body | {"offset": 6, "limit": 9} | projection
        expected = reference(docs, monkeypatch, page)
        with monkeypatch.context() as patch:
            use_path(patch, path)
            assert ask(docs, page)[0] == expected, page


def test_filtered_pages_leave_vectors_out_of_the_parse(body_format, docs, monkeypatch):
    """Format 1 is parsed from the text that is left, and format 2 decodes only the vectors asked for."""
    texts = []
    without_members, read = source.without_members, bodies.read

    def spy(data, openings):
        assert body_format == 1
        cut = without_members(data, openings)
        texts.append(cut)
        return cut

    def spy_binary(data, openings=()):
        assert body_format == 2 and bodies.is_binary(data)
        row, size = read(data, openings)
        texts.append(bodies.encode(row))
        return row, size

    monkeypatch.setattr(source, "without_members", spy)
    monkeypatch.setattr(bodies, "read", spy_binary)
    monkeypatch.setattr(index.settings, "attribute_cap", 1)
    for wanted in ("cat", "vec"):
        texts.clear()
        body = TWO | EQ | {"limit": 50, "include_attributes": [wanted]}
        rows = json.loads(ask(docs, body)[0])
        assert len(rows) > 10 and all(wanted in row for row in rows)
        assert not any(b'"other":[' in text for text in texts)
        assert sum(b'"vec":[' in text for text in texts) == (len(rows) if wanted == "vec" else 0)


def test_parts_of_a_multi_query_share_rows_and_billing(docs, monkeypatch):
    sizes = stored_sizes(docs)
    near = {"rank_by": ["vec", "ANN", [1, 2, 0, 1]], "limit": 20, "include_attributes": True}
    deep = TWO | {"offset": 10, "limit": 5, "include_attributes": ["other"]}
    filtered = TWO | EQ | {"limit": 30, "include_attributes": ["cat"]}
    vectors = filtered | {"include_attributes": ["vec"]}
    named = filtered | {"filters": ["And", [EQ["filters"], ["n", "Eq", 1]]]}
    order = {"rank_by": ["n", "desc"], "limit": 8, "include_attributes": True}
    monkeypatch.setattr(index.settings, "attribute_cap", 1)
    monkeypatch.setattr(index.settings, "posting_budget", 8)
    alone = {}
    for name, part in {"near": near, "deep": deep, "filtered": filtered}.items():
        body = part | {"offset": 0, "limit": part["limit"] + part.get("offset", 0)}
        alone[name] = {str(hit["id"]) for hit in json.loads(reference(docs, monkeypatch, body))}
    for parts, read in (
        ([near, deep], ("near", "deep")),
        ([deep, near, deep], ("near", "deep")),
        ([filtered, vectors, deep], ("filtered", "deep")),
        ([vectors, filtered, near], ("filtered", "near")),
        ([deep, order, near, filtered], None),
        ([order, deep, filtered, vectors], None),
        ([deep, named, vectors], None),
    ):
        rows, billed, examined = ask(docs, {"queries": parts})
        assert rows == reference(docs, monkeypatch, {"queries": parts}), parts
        keys = sizes.keys() if read is None else set().union(*(alone[name] for name in read))
        assert (billed, examined) == (sum(map(sizes.get, keys)), len(keys)), parts
    fused = {"queries": [deep, near], "rerank_by": ["RRF"], "limit": {"total": 9}}
    fused["limit"]["per"] = {"attributes": ["cat"], "limit": 3}
    keys = alone["deep"] | alone["near"]
    rows, billed, examined = ask(docs, fused)
    assert rows == reference(docs, monkeypatch, fused)
    assert (billed, examined) == (sum(map(sizes.get, keys)), len(keys))


def test_documents_with_only_an_id_are_not_billed_twice(client, monkeypatch):
    rows = [{"id": i} for i in range(1, 9)] + [{"id": 9, "n": 1}]
    schema = {"id": "uint", "n": "int"}
    assert client.post(URL, json={"schema": schema, "upsert_rows": rows}).is_success
    sizes = stored_sizes(client)
    total = sum(sizes.values()), len(sizes)
    ordered = {"rank_by": ["id", "asc"], "limit": 9, "include_attributes": True}
    assert ask(client, ordered) == (reference(client, monkeypatch, ordered), *total)
    two = ordered | {"filters": ["id", "In", [2, 9]]}
    expected = sizes["2"] + sizes["9"], 2
    assert ask(client, two) == (reference(client, monkeypatch, two), *expected)


def test_postings_without_a_document_are_skipped(docs, monkeypatch):
    ranked = json.loads(ask(docs, CORAL | {"limit": 10})[0])
    store = docs.app.state.startup.store
    schema = {"id": docs.get("/v1/namespaces/docs/schema").json()["id"], **SCHEMA}
    with store.transaction() as db:
        reader = IndexedSource(store, db, store.info(db, "docs"))
        keys = [str(ranked[0]["id"]), "absent" if schema["id"] != "uint" else "3", str(ranked[1]["id"])]
        assert text_index._stubs(reader, keys, schema) == [{"id": hit["id"]} for hit in ranked[:2]]
        assert reader.examined == 2
        size = reader.size
        text_index._stubs(reader, keys, schema)
        assert len(reader.fetch(keys)) == 2 and len(reader.fetch(keys, {"vec": b',"vec":['})) == 2
        assert (reader.examined, reader.size) == (2, size)


def test_reading_stubs_stops_at_the_deadline(docs):
    store = docs.app.state.startup.store
    with store.transaction() as db:
        reader = IndexedSource(store, db, store.info(db, "docs"))
        with pytest.raises(QueryTimeout), query_deadline(1e-9):
            text_index._stubs(reader, ["1"], SCHEMA)
