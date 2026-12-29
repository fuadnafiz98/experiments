"""The plan that explain_query reports is the one the query takes, and a scan says why it is one."""

import base64
import json
import os
import re
import sqlite3
from contextlib import contextmanager

import pytest
from conftest import write

from reef import attributes, deadline, models, plan, text_index
from reef.config import index_settings
from reef.source import IndexedSource
from reef.store import Store
from tests import differential

SEED = int(os.getenv("REEF_DIFF_SEED", "1"))
QUERIES = max(50, int(os.getenv("REEF_DIFF_QUERIES", "300")) // 3)
URL = "/v2/namespaces/docs"


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    path = tmp_path_factory.mktemp("plans")
    keys = path / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
    with differential.environment(REEF_KEYS_FILE=str(keys)):
        shared = differential.Harness(path, SEED)
        yield shared
        shared.close()


@contextmanager
def no_documents():
    """Fail a request that reads the body of a document."""

    def read(*args):
        raise AssertionError("a document was read")

    with differential.replaced((IndexedSource, "_body", read), (Store, "scan", read)):
        yield


def planned(answer):
    """Return the path in an answer of explain_query."""
    return json.loads(answer.text)["plan_text"].split(" ")[0]


def undecided(body, expected, taken):
    """Whether two plans differ only because the first rows held no full page.

    For a filtered search by dense or sparse vectors, a sort with a phrase in its filter, and groups
    that the index does not hold, only the documents tell that. The query then reads what a query
    without that path reads.
    """
    nearest = expected.startswith(("vector", "sparse")) and taken in ("candidates", plan.SCAN)
    limit = body.get("limit")
    if isinstance(limit, dict) and "per" in limit and taken == plan.SCAN:
        return True
    filters = body.get("filters")
    if expected == "ordered-walk" and taken in ("candidates", plan.SCAN):
        return filters is not None and attributes.has_phrase(filters)
    return nearest and filters is not None


@pytest.mark.parametrize("family", differential.FAMILIES)
@pytest.mark.parametrize("profile", differential.PROFILES)
def test_explain_query_reports_the_plan_the_query_takes(harness, profile, family):
    async def compare():
        same = 0
        async for number, _, namespace, body in harness.cases(profile, family, 0, QUERIES):
            place = f"seed={SEED} profile={profile} family={family} index={number} {json.dumps(body)}"
            if "queries" in body:
                explained = await harness.send("POST", f"/v2/namespaces/{namespace}/explain_query", body)
                assert explained.status == 400 and b"multi-queries" in explained.text, place
                same += 1
                continue
            with no_documents():
                explained = await harness.send("POST", f"/v2/namespaces/{namespace}/explain_query", body)
            answer = await harness.ask(namespace, body)
            assert 500 not in (explained.status, answer.status), (place, explained.text, answer.text)
            if explained.status != 200:
                assert explained.status == answer.status in (400, 422), (
                    place,
                    explained.text,
                    answer.text,
                )
            if answer.status != 200:
                assert answer.plan is None, place
                continue
            expected, taken = planned(explained), answer.plan
            assert {expected, taken} <= set(plan.PATHS), place
            assert expected == taken or undecided(body, expected, taken), (place, expected, taken)
            same += expected == taken
        return same

    assert harness.run(compare()) >= QUERIES / 4


SCHEMA = {
    "text": {"type": "string", "full_text_search": True, "filterable": True, "glob": True},
    "cat": "string",
    "tags": "[]string",
    "n": "int",
    "m": "int",
    "u": "uint",
    "vector": {"type": "[2]f32", "ann": True},
    "sparse": {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}},
}
ROWS = [
    {"id": i, "text": f"red coral {i}", "cat": "ab"[i % 2], "tags": ["t"], "n": i, "m": -i, "u": i}
    | {"vector": [i, 1], "sparse": {"a": i, "b": 1}}
    for i in range(40)
]
DOCS = {"schema": SCHEMA, "distance_metric": "cosine_distance", "upsert_rows": ROWS}
BM25 = {"rank_by": ["text", "BM25", "coral"], "limit": 3}
PREFIX = {"rank_by": ["text", "BM25", "cor", {"last_as_prefix": True}], "limit": 3}
LONG = {"rank_by": ["text", "BM25", " ".join(map(str, range(300)))], "limit": 3}
NEWEST = {"rank_by": ["n", "desc"], "limit": 3}
COUNT = {"aggregate_by": {"n": ["Count"]}}
NEAR = {"rank_by": ["vector", "ANN", [1, 0]], "limit": 3}
GLOB = {"filters": ["text", "Glob", "red*"]}
ANYWHERE = {"filters": ["text", "Glob", "*red*"]}
PHRASE = {"filters": ["text", "ContainsTokenSequence", "red coral"]}
FIRST = {"filters": ["cat", "Eq", "a"]}
NEGATED_FIRST = {"filters": ["Not", FIRST["filters"]]}
SPARSE = {"rank_by": ["sparse", "SparseKNN", {"a": 1, "b": 0.5}], "limit": 3}
NEGATED = BM25 | {"filters": ["Not", FIRST["filters"]]}
ANSWERED = [
    (NEWEST, "ordered-walk"),
    (NEWEST | FIRST, "ordered-walk"),
    ({"rank_by": ["id", "asc"], "limit": 3, "filters": ["id", "In", [1, 2]]}, "candidates"),
    (COUNT, "count-index"),
    (COUNT | FIRST, "count-index"),
    (COUNT | {"group_by": ["cat"]}, "group-index"),
    ({"aggregate_by": {"s": ["Sum", "n"]}}, "count-index"),
    (COUNT | GLOB, "count-index"),
    (BM25, "bm25-stream"),
    (BM25 | FIRST, "bm25-filtered"),
    (NEGATED, "bm25-filtered"),
    (BM25 | {"filters": ["And", [["n", "Gt", 1], GLOB["filters"]]]}, "bm25-filtered"),
    (BM25 | GLOB, "bm25-filtered"),
    (PREFIX, "bm25-stream"),
    (LONG | {"filters": ["Not", FIRST["filters"]]}, "bm25-filtered"),
    (NEAR, "vector-exact"),
    (NEAR | {"rank_by": ["vector", "kNN", [1, 0]]} | FIRST, "vector-exact"),
    (NEWEST | {"filters": ["Not", FIRST["filters"]]}, "ordered-walk"),
    (NEWEST | {"filters": ["And", [["n", "Gt", 1], ["text", "ContainsAnyToken", "red"]]]},)
    + ("ordered-walk",),
    (COUNT | {"filters": ["tags", "NotContains", "t"]}, "count-index"),
    ({"rank_by": [["n", "asc"], ["m", "asc"]], "limit": 3}, "ordered-walk"),
    ({"aggregate_by": {"d": ["CountDistinct", "cat"]}, "filters": ["n", "Gt", 3]}, "count-index"),
    (COUNT | {"group_by": ["cat", "u"], "filters": ["n", "Gt", 3]}, "group-index"),
    (NEWEST | {"filters": ["text", "ContainsTokenSequence", "coral 7"]}, "candidates"),
    (NEWEST | PHRASE, "ordered-walk"),
    (NEWEST | {"filters": ["Not", ["text", "ContainsTokenSequence", "coral 7"]]}, "ordered-walk"),
    (NEWEST | {"filters": ["And", [["n", "Gt", 1], PHRASE["filters"]]]}, "ordered-walk"),
    (PHRASE | {"rank_by": [["n", "asc"], ["m", "asc"]], "limit": 3}, "ordered-walk"),
    (BM25 | {"rank_by": ["Sum", [BM25["rank_by"], ["Attribute", "u"]]]}, "bm25-combined"),
    (SPARSE | {"rank_by": ["Sum", [SPARSE["rank_by"], BM25["rank_by"]]]}, "bm25-combined"),
    (SPARSE | {"rank_by": ["Product", 2, SPARSE["rank_by"]]} | NEGATED_FIRST, "formula-index"),
    ({"rank_by": ["Attribute", "u"], "limit": 3}, "formula-index"),
    (NEWEST | {"limit": {"total": 3, "per": {"attributes": ["cat"], "limit": 1}}}, "ordered-walk"),
    (BM25 | {"limit": {"total": 3, "per": {"attributes": ["cat"], "limit": 1}}}, "bm25-stream"),
    (NEAR | {"limit": {"total": 3, "per": {"attributes": ["cat"], "limit": 1}}}, "vector-exact"),
    (SPARSE, "sparse-index"),
    (SPARSE | FIRST, "sparse-index"),
    (SPARSE | ANYWHERE, "sparse-index"),
    (SPARSE | {"limit": {"total": 3, "per": {"attributes": ["cat"], "limit": 1}}}, "sparse-index"),
]
CONDITION = "the filter has a condition the index cannot answer: "
SCANNED = [
    (NEWEST | GLOB, CONDITION + "Glob"),
    (NEWEST | {"filters": ["Not", GLOB["filters"]]}, CONDITION + "Not"),
    (COUNT | PHRASE | {"group_by": [{"t": ["ForEachUnique", "tags"]}]},)
    + (CONDITION + "ContainsTokenSequence",),
    (NEWEST | {"filters": ["Or", [["n", "Gt", 1], ["cat", "Eq", None]]]}, CONDITION + "Eq"),
    (NEWEST | {"filters": ["Or", [["n", "Gt", 1], ["cat", "Eq", "x" * 300]]]}, CONDITION + "Eq"),
    (COUNT | {"filters": ["tags", "NotEq", ["t"]]}, CONDITION + "NotEq"),
    (NEWEST | {"limit": {"total": 3, "per": {"attributes": ["vector"], "limit": 1}}}, "limit.per"),
    ({"rank_by": [["n", "asc"], ["cat", "asc"]], "limit": 3}, "sorting by more than one attribute"),
    ({"rank_by": [["n", "asc"], ["m", "asc"], ["u", "asc"]], "limit": 3},)
    + ("sorting by more than one attribute",),
    ({"rank_by": [["n", "asc"], ["m", "asc"]], "limit": 3} | GLOB, CONDITION + "Glob"),
    (NEWEST | {"rank_by": ["cat", "asc"]},)
    + ("sorting by an attribute that is not in the ordered index",),
    (BM25 | ANYWHERE, CONDITION + "Glob"),
    (PREFIX | ANYWHERE, CONDITION + "Glob"),
    (LONG | ANYWHERE, CONDITION + "Glob"),
    (BM25 | {"limit": {"total": 3, "per": {"attributes": ["vector"], "limit": 1}}}, "limit.per"),
    (BM25 | {"rank_by": ["Sum", [BM25["rank_by"], GLOB["filters"], PHRASE["filters"]]]},)
    + ("ranking formula",),
    (BM25 | {"compute_attributes": {"s": ["text", "BM25", "red"]}},)
    + ("a computed attribute that reads more than the documents of the page",),
    (COUNT | {"group_by": [{"t": ["ForEachUnique", "tags"]}]}, plan.AGGREGATION),
    (NEWEST | {"limit": 100}, "reading in order does not pay off for this page and filter"),
]


@pytest.fixture
def docs(client):
    assert client.post(URL, json=DOCS).is_success
    assert client.app.state.startup.wait(10)
    return client


def ask(client, body):
    """Return (plan header of the query, plan text of explain_query)."""
    explained = client.post(URL + "/explain_query", json=body)
    answer = client.post(URL + "/query", json=body)
    assert (explained.status_code, answer.status_code) == (200, 200), (explained.text, answer.text)
    assert explained.json().keys() == {"plan_text"}
    return answer.headers["x-reef-plan"], explained.json()["plan_text"]


@pytest.mark.parametrize(("body", "path"), ANSWERED)
def test_paths_that_use_the_index(docs, body, path):
    header, text = ask(docs, body)
    assert header == path == text.split(" ")[0]
    assert "\n" not in text and "reads every one" not in text


def test_a_multi_query_names_a_path_per_part_and_is_not_explained(docs):
    """The documentation says that explain_query answers a multi-query with 400."""
    body = {"queries": [NEWEST, COUNT, BM25]}
    answer = docs.post(URL + "/query", json=body)
    assert answer.headers["x-reef-plan"] == "ordered-walk,count-index,bm25-stream"
    refused = docs.post(URL + "/explain_query", json=body)
    assert refused.status_code == 400 and "does not support multi-queries" in refused.json()["error"]


@pytest.mark.parametrize(("body", "reason"), SCANNED)
def test_a_scan_names_its_reason(docs, body, reason):
    header, text = ask(docs, body)
    assert header == "scan"
    assert text.startswith(f"scan (40 documents; reads every one: {reason}) -> ")


@pytest.mark.parametrize(
    ("query", "owner", "limit", "reason"),
    [
        (PREFIX, text_index, "MAX_UNION_POSTINGS", text_index.MANY_POSTINGS),
        (NEGATED, text_index, "MAX_UNION_POSTINGS", text_index.MANY_POSTINGS),
        (NEGATED, index_settings, "posting_budget", text_index.MANY_TERMS),
    ],
)
def test_the_text_planner_names_its_own_reasons(docs, monkeypatch, query, owner, limit, reason):
    monkeypatch.setattr(owner, limit, 0)
    header, text = ask(docs, query)
    assert header == "scan"
    assert text.startswith(f"scan (40 documents; reads every one: {reason}) -> ")


def test_plans_are_counted_and_logged(docs, caplog):
    def counted():
        found = re.findall(
            r'reef_query_plans_total{path="([a-z0-9-]+)"} (\d+)', docs.get("/metrics").text
        )
        return {path: int(count) for path, count in found}

    before = counted()
    with caplog.at_level("INFO", logger="reef.access"):
        assert docs.post(URL + "/explain_query", json=NEWEST).is_success
        assert docs.post(URL + "/query", json={"queries": [NEWEST, NEWEST | GLOB, COUNT]}).is_success
    after = counted()
    assert after.keys() <= {*plan.PATHS}
    grown = {path: after[path] - before.get(path, 0) for path in after}
    assert {path: count for path, count in grown.items() if count} == {
        "ordered-walk": 1,
        "scan": 1,
        "count-index": 1,
    }
    explained, answered = (r.getMessage() for r in caplog.records if r.name == "reef.access")
    assert "plan" not in explained.split("explain_query")[1]
    assert answered.endswith(" plan=ordered-walk,scan,count-index")


def test_later_parts_of_a_request_use_the_documents_an_earlier_one_read(tmp_path):
    store = Store(tmp_path / "parts.db")
    write(store, "docs", DOCS)
    body = {"queries": [NEWEST | GLOB, NEWEST], "rerank_by": ["RRF"], "limit": 2}
    with store.transaction() as db:
        info = store.info(db, "docs")
        source = IndexedSource(store, db, info)
        models.search(source, body, info["schema"], info["metric"])
    assert source.plans == [("scan", CONDITION + "Glob"), ("scan", plan.ALREADY_READ)]


def test_a_filtered_vector_search_says_that_it_may_need_every_document(docs):
    header, text = ask(docs, NEAR | GLOB)
    assert header == "vector-exact"
    assert "every one, if the page is not settled by the nearest 20000" in text


def test_a_namespace_without_an_index_in_use_says_so(docs, monkeypatch):
    assert docs.patch("/v1/namespaces/docs/metadata", json={"pinning": True}).is_success
    header, text = ask(docs, NEWEST)
    assert header == "ordered-walk" and plan.PINNED not in text
    monkeypatch.setenv("REEF_INDEX", "0")
    header, text = ask(docs, NEWEST)
    assert header == "scan" and plan.PINNED in text
    assert docs.patch("/v1/namespaces/docs/metadata", json={"pinning": None}).is_success
    for body in (NEWEST, COUNT):
        header, text = ask(docs, body)
        assert header == "scan" and plan.NOT_IN_USE in text
    monkeypatch.delenv("REEF_INDEX")
    assert docs.delete("/v1/namespaces/docs/index").is_success
    header, text = ask(docs, NEWEST)
    assert header == "scan" and plan.NOT_BUILT in text


INVALID = [
    {"rank_by": rank, "limit": 3} | rest
    for rank in (5, "n", {}, [], [[]], [["n"]], [5, "asc"], [["n", "asc"], 5], [{}, "ANN", 1], ["n", {}])
    for rest in ({}, GLOB, {"filters": ["Not", ["cat", "Eq", None]]})
]


@pytest.mark.parametrize("body", INVALID)
def test_an_invalid_ranking_fails_as_it_does_without_the_index(docs, body, monkeypatch):
    """Check the error when the reason of a scan is looked for before the ranking is checked."""
    indexed = docs.post(URL + "/query", json=body)
    monkeypatch.setenv("REEF_INDEX", "0")
    assert (indexed.status_code, indexed.text) == (400, docs.post(URL + "/query", json=body).text)
    assert "x-reef-plan" not in indexed.headers


def test_explain_query_refuses_what_the_query_refuses(docs):
    for body in ({}, {"rank_by": ["n", "asc"]}, NEWEST | {"filters": ["n", "Near", 1]}):
        explained, answer = (docs.post(URL + path, json=body) for path in ("/explain_query", "/query"))
        assert (explained.status_code, explained.text) == (answer.status_code, answer.text)
        assert answer.status_code in (400, 422)


def test_explain_query_calls_no_model(docs, monkeypatch):
    def call(*args, **options):
        raise AssertionError("a model was called")

    monkeypatch.setattr(models, "embed", call)
    monkeypatch.setattr(models, "_post", call)
    embedded = {"rank_by": ["vector", "ANN", ["Embed", "red coral", {"model": models.HASH}]], "limit": 3}
    reranked = {"rerank_by": {"model": models.LEXICAL, "query": "red", "attribute": "text"}}
    for body in (embedded, embedded | reranked):
        explained = docs.post(URL + "/explain_query", json=body)
        assert explained.is_success, explained.text
        assert explained.json()["plan_text"].startswith("vector-exact")
    empty = {"rank_by": ["vector", "ANN", ["Embed", " ", {"model": models.HASH}]], "limit": 3}
    assert docs.post(URL + "/explain_query", json=empty).status_code == 400


def test_explain_query_waits_for_a_slot_like_a_query(docs, monkeypatch):
    limit = docs.app.state.query_limit
    monkeypatch.setattr(limit, "executing", 0)
    monkeypatch.setattr(limit, "waiting", 0)
    assert docs.post(URL + "/explain_query", json=NEWEST).status_code == 429


@pytest.fixture
def clock(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(deadline, "monotonic", lambda: now[0])
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "1")
    return now


@pytest.mark.parametrize(
    ("body", "method", "tail"),
    [
        (NEWEST | GLOB, "_scan_partial", f" (it does: {CONDITION}Glob)"),
        (NEWEST | FIRST, "_read_scanned", ""),
    ],
)
def test_a_timeout_says_why_the_query_read_every_document(
    docs, monkeypatch, clock, caplog, body, method, tail
):
    read = getattr(IndexedSource, method)

    def slow(*args):
        clock[0] += 2
        return read(*args)

    monkeypatch.setattr(IndexedSource, method, slow)
    with caplog.at_level("INFO", logger="reef.access"):
        response = docs.post(URL + "/query", json=body)
    assert (response.status_code, response.json()["error"]) == (503, deadline.TIMEOUT_MESSAGE + tail)
    [line] = [r.getMessage() for r in caplog.records if r.name == "reef.access"]
    assert line.partition(" plan=")[2] == (f"scan ({CONDITION}Glob)" if tail else "")
    with pytest.raises(deadline.QueryTimeout) as expired, deadline.query_deadline(1):
        clock[0] += 2
        deadline.check()
    assert str(expired.value) == deadline.TIMEOUT_MESSAGE


def test_an_interrupted_statement_gives_the_reason_too():
    interrupted = sqlite3.OperationalError("interrupted")
    interrupted.sqlite_errorcode = sqlite3.SQLITE_INTERRUPT
    with pytest.raises(deadline.QueryTimeout) as expired, deadline.interruptible():
        with deadline.query_deadline(60):
            deadline.scanning("limit.per")
            raise interrupted
    assert str(expired.value) == deadline.TIMEOUT_MESSAGE + " (it does: limit.per)"


def test_the_records_of_a_source_follow_its_parts(tmp_path):
    store = Store(tmp_path / "records.db")
    write(store, "docs", DOCS)
    with store.transaction() as db:
        info = store.info(db, "docs")
        source = IndexedSource(store, db, info)
        models.search(source, {"queries": [COUNT, NEWEST | GLOB]}, info["schema"], info["metric"])
    assert source.plans == [("count-index", None), ("scan", CONDITION + "Glob")]


def test_a_condition_that_matches_nothing_spares_the_scan(docs):
    """Check such a condition next to one the index cannot answer, whether that is found first or not."""
    nothing = ["And", [["cat", "Eq", "none"], GLOB["filters"]]]
    assert ask(docs, NEWEST | {"filters": nothing})[0] == "candidates"
    assert ask(docs, NEWEST | {"filters": ["Or", [["n", "Gt", 1], nothing]]})[0] == "ordered-walk"
