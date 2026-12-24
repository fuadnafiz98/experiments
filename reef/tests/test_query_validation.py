import sqlite3
from urllib.parse import unquote
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from reef.api import create_app
from reef.layout import KeyUnavailable
from reef.metrics import REGISTRY
from reef.query import query
from reef.ranking import rank
from reef.source import IndexedSource
from reef.store import Store, WriteBusy


def test_query_sort_rejects_arrays_and_ninth_key():
    rows = [{"id": 2, "tags": ["b"]}, {"id": 1, "tags": ["a"]}]
    schema = {"id": "uint", "tags": "[]string", **{f"n{i}": "int" for i in range(9)}}
    keys = [[f"n{i}", "asc"] for i in range(9)]
    assert [row["id"] for row, _ in rank(rows, keys[:8], schema, None)] == [1, 2]
    with pytest.raises(ValueError, match="at most 8"):
        rank(rows, keys, schema, None)
    with pytest.raises(ValueError, match="array"):
        rank(rows, ["tags", "asc"], schema, None)


def test_bm25_length_validation_precedes_tokenization_for_strings_and_arrays():
    schema = {
        "text": {"type": "string", "full_text_search": True},
        "terms": {"type": "[]string", "full_text_search": {"tokenizer": "pre_tokenized_array"}},
    }
    rows = [{"id": 0, "text": "coral", "terms": ["reef"]}]
    assert rank(rows, ["text", "BM25", "coral" + " " * 8187], schema, None)
    for expr in (["text", "BM25", "é" * 8193], ["terms", "BM25", ["x" * 4096, "y" * 4097]]):
        with pytest.raises(ValueError, match="8192"):
            rank(rows, expr, schema, None)


def test_eventual_staleness_requires_one_to_3600_seconds():
    rows = [{"id": 0}]
    for value in (1, 3600, 0, 3601, True):
        spec = {
            "consistency": {"level": "eventual", "max_staleness_seconds": value},
            "rank_by": ["id", "asc"],
            "top_k": 1,
        }
        if type(value) is int and 1 <= value <= 3600:
            assert query(rows, spec, {"id": "uint"}, None)["rows"] == [{"id": 0}]
        else:
            with pytest.raises(ValueError, match="max_staleness_seconds"):
                query(rows, spec, {"id": "uint"}, None)


@pytest.mark.parametrize("kind", ["int", "float"])
def test_signed_attribute_ranking_requires_protection(kind):
    rows = [{"id": 0, "score": -2}, {"id": 1, "score": 3}]
    schema = {"score": kind}
    value = ["Attribute", "score"]
    for expr in (value, ["Sum", [3, value]], ["Max", [-1, value]], ["Product", 2, value]):
        with pytest.raises(ValueError, match="protected signed"):
            rank(rows, expr, schema, None)
    assert rank(rows, ["Max", [0, value]], schema, None) == [(rows[1], 3)]
    assert [row["id"] for row, _ in rank(rows, ["Saturate", value, {"midpoint": 3}], schema, None)] == [
        1
    ]
    assert rank(rows, ["Decay", value, {"midpoint": 3}], schema, None) == [(rows[0], 1), (rows[1], 0.5)]
    assert rank(rows, ["Dist", value, 0], schema, None) == [(rows[1], 3), (rows[0], 2)]


def test_datetime_dist_maps_missing_values_to_epoch_without_query_error():
    rows = [{"id": 0}, {"id": 1, "at": None}, {"id": 2, "at": "1970-01-02T00:00:00Z"}]
    schema = {"at": "datetime"}
    expr = ["Dist", ["Attribute", "at"], "1970-01-03T00:00:00Z"]
    assert rank(rows, expr, schema, None) == [
        (rows[0], 172800000),
        (rows[1], 172800000),
        (rows[2], 86400000),
    ]
    decay = ["Decay", expr, {"midpoint": "1d"}]
    assert [row["id"] for row, _ in rank(rows, decay, schema, None)] == [2, 0, 1]


def test_partitioned_dense_query_enforces_same_offset_boundary(tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_INDEX", "0")
    base = "/v2/namespaces/shards"
    with TestClient(
        create_app(tmp_path / "shards.db", "local"), headers={"Authorization": "Bearer local"}
    ) as client:
        assert client.post(
            base,
            json={
                "sharding": {"num_shards": 2},
                "distance_metric": "cosine_distance",
                "upsert_rows": [{"id": 1, "vector": [1, 0]}, {"id": 2, "vector": [0, 1]}],
            },
        ).is_success
        spec = {"rank_by": ["vector", "ANN", [1, 0]]}
        path = base + "/query"
        assert client.post(path, json=spec | {"top_k": 10000}).is_success
        allowed = client.post(path, json=spec | {"top_k": 9998, "offset": 1})
        assert allowed.status_code == 200 and [row["id"] for row in allowed.json()["rows"]] == [2]
        assert client.post(path, json=spec | {"top_k": 9999, "offset": 1}).status_code == 400


@pytest.mark.parametrize("required", [False, True])
def test_require_knn_filters_is_opt_in_for_public_queries(tmp_path, monkeypatch, required):
    monkeypatch.setenv("REEF_REQUIRE_KNN_FILTERS", "1" if required else "0")
    base = "/v2/namespaces/docs"
    legacy = "/v1/namespaces/docs"
    spec = {"rank_by": ["vector", "kNN", [1, 0]], "top_k": 1}
    filtered = spec | {"filters": ["id", "Eq", 1]}
    with TestClient(
        create_app(tmp_path / "vectors.db", "local"), headers={"Authorization": "Bearer local"}
    ) as client:
        assert client.post(
            base,
            json={
                "upsert_rows": [{"id": 1, "vector": [1, 0]}],
                "distance_metric": "cosine_distance",
            },
        ).is_success
        for route, body in (
            (base + "/query", spec),
            (base + "/query", spec | {"filters": None}),
            (base + "/query", {"queries": [filtered, spec]}),
            (legacy + "/query", spec),
        ):
            response = client.post(route, json=body)
            assert response.status_code == (400 if required else 200)
            if required:
                assert response.json()["error"] == "kNN requires filters"
        assert client.post(base + "/query", json={"queries": [filtered, filtered]}).is_success
        assert client.post(legacy + "/query", json=spec | {"filters": {"id": [["Eq", 1]]}}).is_success
        assert client.post(legacy + "/_debug/recall", json=spec).is_success


def test_invalid_limit_is_rejected_before_documents_are_read(client, monkeypatch):
    url = "/v2/namespaces/docs"
    rows = [{"id": i, "t": "coral", "v": [1.0, i, 0.0]} for i in range(50)]
    schema = {"t": {"type": "string", "full_text_search": True}, "v": {"type": "[3]f32", "ann": True}}
    body = {"schema": schema, "distance_metric": "cosine_distance", "upsert_rows": rows}
    assert client.post(url, json=body).is_success
    scans = []
    scan = Store.scan

    def counted(*args):
        scans.append(args[2])
        return scan(*args)

    monkeypatch.setattr(Store, "scan", counted)
    message = "limit must be an integer from 1 to 10000"
    for rank_by in (["id", "asc"], ["t", "BM25", "coral"], ["v", "ANN", [1, 0, 0]]):
        response = client.post(url + "/query", json={"rank_by": rank_by, "top_k": -1})
        assert (response.status_code, response.json()["error"]) == (400, message)
    response = client.post(url + "/query", json={"aggregate_by": {"n": ["Count"]}, "limit": -1})
    assert (response.status_code, response.json()["error"]) == (400, message)
    assert scans == []
    # A filter is still validated first, so its error wins over the limit's.
    response = client.post(url + "/query", json={"rank_by": ["id", "asc"], "top_k": -1, "filters": "x"})
    assert (response.status_code, response.json()["error"]) == (400, "Invalid filter expression")


NEWEST = {"rank_by": ["n", "desc"], "limit": 2}
COUNT = {"aggregate_by": {"c": ["Count"]}}
WORD = {"rank_by": ["t", "BM25", "coral"], "limit": 2}
# (request, whether it is refused before any part of it is planned)
REFUSED = [
    ({"rank_by": ["n", "desc"], "top_k": -1}, True),
    ({"rank_by": ["n", "desc"], "top_k": -1, "filters": ["s", "Glob", "a*"]}, True),
    ({"rank_by": ["tags", "asc"], "limit": 2}, True),
    ({"rank_by": ["s", "up"], "limit": 2}, False),
    ({"rank_by": ["v", "ANN", [1]], "limit": 2, "filters": ["s", "Glob", "a*"]}, True),
    ({"rank_by": ["s", "BM25", "coral"], "limit": 2}, True),
    ({"rank_by": {"n": "desc"}, "limit": 2}, True),
    ({"queries": [NEWEST, COUNT, WORD, NEWEST | {"limit": -1}]}, True),
    ({"queries": [NEWEST, COUNT | {"group_by": ["s"]}], "rerank_by": ["RRF"]}, True),
    ({"queries": [NEWEST, WORD], "rerank_by": ["RRF", {"weights": [1]}]}, True),
    ({"queries": [NEWEST, WORD], "limit": 2}, True),
    # A document could make the first part fail, and its error would come first.
    ({"queries": [{"aggregate_by": {"m": ["Sum", "n"]}}, NEWEST | {"limit": -1}]}, False),
    ({"rank_by": ["n", "desc"], "top_k": -1, "filters": ["tags", "Lt", ["x", None]]}, False),
]


@pytest.mark.parametrize(("body", "unplanned"), REFUSED)
def test_an_invalid_query_is_refused_before_it_is_planned(client, monkeypatch, body, unplanned):
    schema = {
        "t": {"type": "string", "full_text_search": True},
        "s": "string",
        "n": "int",
        "tags": "[]string",
        "v": {"type": "[3]f32", "ann": True},
    }
    rows = [{"id": i, "t": "coral", "s": "a", "n": i, "tags": ["w"], "v": [1, i, 0]} for i in range(9)]
    url = "/v2/namespaces/docs"
    write = {"schema": schema, "distance_metric": "cosine_distance", "upsert_rows": rows}
    assert client.post(url, json=write).is_success
    records = []

    def recorded(name):
        original = getattr(IndexedSource, name)
        return lambda self, text: records.append(text) or original(self, text)

    for name in ("_planned", "_declined"):
        monkeypatch.setattr(IndexedSource, name, recorded(name))
    answers = []
    for enabled in "01":
        monkeypatch.setenv("REEF_INDEX", enabled)
        answers.append(client.post(url + "/query", json=body))
    assert [answer.status_code for answer in answers] == [400, 400]
    assert answers[0].json() == answers[1].json()
    assert bool(records) != unplanned


MESSAGES = {
    "schema": {
        "name": "string",
        "tags": "[]string",
        "n": "int",
        "key": "uuid",
        "ts": "datetime",
        "times": "[]datetime",
        "text": {"type": "string", "full_text_search": True, "fuzzy": True, "embed": "local/hash-v1"},
    },
    "distance_metric": "cosine_distance",
    "upsert_rows": [
        {
            "id": i,
            "name": "ab"[i % 2],
            "tags": ["x"],
            "n": i,
            "key": str(UUID(int=i)),
            "ts": "2026-01-31T00:00:00Z",
            "times": ["2026-01-31T00:00:00Z"],
            "text": "coral reef",
        }
        for i in range(1, 9)
    ],
}
ORDER = {"rank_by": ["id", "asc"], "limit": 3}
DATE_HINT = ": expected a date and time such as 2026-01-31T00:00:00Z"


def ordered(*condition):
    return ORDER | {"filters": list(condition)}


def fuzzy(options):
    return ordered("text", "Fuzzy", "coral", options)


@pytest.fixture(params=["1", "0"], ids=["index", "scan"])
def messages(request, client, monkeypatch):
    """Sends a query to a small namespace, through the index and as a scan."""
    monkeypatch.setenv("REEF_INDEX", request.param)
    assert client.post("/v2/namespaces/docs", json=MESSAGES).is_success
    return lambda body: client.post("/v2/namespaces/docs/query", json=body)


# (query, the text before the package that explained it, what follows that text now)
EXPLAINED = [
    (
        ordered("ts", "Gte", "last week"),
        "Invalid isoformat string: 'last week'",
        " for attribute 'ts'" + DATE_HINT,
    ),
    (
        ordered("times", "AnyLt", "2026-13-01"),
        "month must be in 1..12",
        " for attribute 'times'" + DATE_HINT,
    ),
    (
        {"rank_by": ["Dist", ["Attribute", "ts"], "today"], "limit": 3},
        "Invalid isoformat string: 'today'",
        " for attribute 'ts'" + DATE_HINT,
    ),
    (
        {"rank_by": ["body", "BM25", "coral"], "limit": 3},
        "body must have full_text_search enabled",
        ": unknown attribute 'body'",
    ),
    ({"rank_by": ["name", "BM25", "a"], "limit": 3}, "name must have full_text_search enabled", ""),
    (ordered("name", "Eq", 5), "Expected string value", " for attribute 'name'"),
    (ordered("name", "In", ["a", 5]), "Expected string value", " for attribute 'name'"),
    (ordered("tags", "Contains", 5), "Expected string value", " for attribute 'tags'"),
    (ordered("n", "Lt", "5"), "Expected int value", " for attribute 'n'"),
    (ordered("key", "Eq", "x"), "badly formed hexadecimal UUID string", " for attribute 'key'"),
    (
        fuzzy({}),
        "Fuzzy requires max_edit_distance thresholds",
        ', for example [{"min_query_chars": 6, "distance": 1}]',
    ),
    (
        fuzzy({"max_edit_distance": [{"min_query_chars": 5, "distance": 1}]}),
        "Invalid Fuzzy threshold order or minimum",
        ": min_query_chars must be at least 3 times (distance + 1) and increase",
    ),
    (
        {"queries": [{"rank_by": ["embed_text", "kNN", [1.0] * 256], "limit": 1}] * 9},
        "Query requires more than 16 slots",
        ": a request can hold at most 16 queries, and a kNN query counts twice",
    ),
    (
        {"aggregate_by": {"n": ["Count"]}, "group_by": [{"m": ["DateTrunc", "month", "ts"]}]},
        "Invalid date expression unit",
        " 'month': expected second, minute, hour or day",
    ),
    (
        ORDER | {"offset": 9_999},
        "offset must be an integer from 0 to 9998",
        "; to read further, filter on the ranking attribute and repeat",
    ),
    (ORDER | {"limit": 10_001}, "limit must be an integer from 1 to 10000", ""),
    (
        {"rank_by": ["text", "ANN", [1, 0]], "limit": 3},
        "query vector dimension does not match stored vectors",
        ": 'text' is not a vector attribute; rank by its vector attribute 'embed_text'",
    ),
    (
        {"rank_by": ["name", "kNN", [1, 0]], "limit": 3},
        "query vector dimension does not match stored vectors",
        ": 'name' is not a vector attribute",
    ),
]


@pytest.mark.parametrize(("body", "before", "added"), EXPLAINED)
def test_messages_keep_their_beginning_and_name_the_attribute_or_the_rule(messages, body, before, added):
    response = messages(body)
    assert (response.status_code, response.json()) == (400, {"status": "error", "error": before + added})


def test_fuzzy_example_of_the_message_is_accepted(messages):
    options = {"max_edit_distance": [{"min_query_chars": 6, "distance": 1}]}
    assert messages(fuzzy(options)).is_success


def test_ranking_by_an_attribute_without_vectors_fails_only_when_a_row_is_ranked(messages):
    query = {"rank_by": ["text", "ANN", [1, 0]], "limit": 3}
    for name in ("absent", "name"):
        response = messages(query | {"filters": [name, "Eq", "nothing"]})
        assert (response.status_code, response.json()["rows"]) == (200, [])


def test_timeout_points_to_explain_query(messages, monkeypatch):
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "0.0000001")
    response = messages(ORDER)
    assert response.status_code == 503
    assert response.json()["error"] == (
        "Query exceeded the REEF_QUERY_TIMEOUT_SECONDS limit; "
        "see explain_query for whether the query reads every document"
    )


def test_a_write_with_a_wrong_date_shows_the_format(client):
    assert client.post("/v2/namespaces/docs", json=MESSAGES).is_success
    response = client.post(
        "/v2/namespaces/docs", json={"upsert_rows": [{"id": 1, "ts": "x", "text": "a"}]}
    )
    message = "Invalid value for ts: Invalid isoformat string: 'x'" + DATE_HINT
    assert (response.status_code, response.json()["error"]) == (400, message)


COUNT = {"aggregate_by": {"n": ["Count"]}}
UNKNOWN = [
    "And",
    [["b", "Eq", None], ["Not", ["Or", [["a", "NotEq", 1], ["b", "Lt", 2]]]], ["n", "Gt", 0]],
]


@pytest.mark.parametrize(
    ("body", "names"),
    [
        (ORDER, None),
        (ordered("id", "Gt", 0), None),
        (ordered("name", "Eq", "a"), None),
        (ordered("chanel", "Eq", "a"), "chanel"),
        (COUNT | {"filters": ["chanel", "Eq", "a"]}, "chanel"),
        (ORDER | {"filters": UNKNOWN}, "b a"),
        ({"queries": [ordered("one", "Eq", 1), ORDER, ordered("two", "Eq", 1)]}, "one two"),
        # Checked twice, before the text is embedded and after it, but reported once.
        (
            {
                "rank_by": ["text", "ANN", ["Embed", "coral"]],
                "limit": 3,
                "filters": ["x", "Eq", None],
            },
            "x",
        ),
    ],
)
def test_filters_on_unknown_attributes_are_answered_with_a_warning(messages, body, names):
    def count():
        return REGISTRY.counter("reef_queries_unknown_attribute_total")

    before = count()
    response = messages(body)
    assert response.status_code == 200
    expected = names and ", ".join(f"unknown-attribute={name}" for name in names.split())
    assert response.headers.get("x-reef-warnings") == expected
    assert count() - before == (names is not None)


@pytest.mark.parametrize(
    "name",
    ["a\r\nx-injected: 1", "caf\u00e9", "\u65e5\u672c", "a, b=c%", "\U0001f41f" * 5000, "\x00", "~"],
)
def test_unknown_attribute_names_cannot_break_the_header(messages, name):
    response = messages(ordered(name, "Eq", 1))
    assert response.status_code == 200 and "x-injected" not in response.headers
    header = response.headers["x-reef-warnings"]
    assert header.isascii() and header.isprintable() and "," not in header
    shown = unquote(header.removeprefix("unknown-attribute="), errors="strict")
    assert shown == name if len(name) < 100 else name.startswith(shown) and len(shown) == 32


def test_the_warning_header_is_bounded(messages):
    names = [f"{i}" + "\U0001f41f" * 50 for i in range(40)]
    response = messages(ORDER | {"filters": ["Or", [[name, "Eq", 1] for name in names]]})
    header = response.headers["x-reef-warnings"]
    assert header.count("unknown-attribute=") == 5 and len(header) <= 2048


def test_pinned_and_sharded_namespaces_warn_as_well(client):
    url = "/v2/namespaces/docs"
    rows = [{"id": 1, "vector": [1, 0]}, {"id": 2, "vector": [0, 1]}]
    body = {"distance_metric": "cosine_distance", "upsert_rows": rows, "sharding": {"num_shards": 2}}
    assert client.post(url, json=body).is_success
    query = {"rank_by": ["vector", "ANN", [1, 0]], "limit": 1, "filters": ["x", "Eq", None]}

    def warning():
        return client.post(url + "/query", json=query).headers.get("x-reef-warnings")

    assert warning() == "unknown-attribute=x"
    pin = client.patch("/v1/namespaces/docs/metadata", json={"pinning": True})
    assert pin.is_success
    assert [warning() for _ in range(3)] == ["unknown-attribute=x"] * 3
    del query["filters"]
    assert warning() is None


def test_rejected_queries_and_conditional_writes_have_no_warning(client):
    url = "/v2/namespaces/docs"
    assert client.post(url, json=MESSAGES).is_success
    rejected = client.post(url + "/query", json=ordered("x", "Eq", 1) | {"limit": -1})
    written = client.post(url, json={"delete_by_filter": ["x", "Eq", 1]})
    assert (rejected.status_code, written.status_code) == (400, 200)
    assert "x-reef-warnings" not in rejected.headers and "x-reef-warnings" not in written.headers


def write_failing(client, monkeypatch, failure):
    """The response to a write whose storage raises `failure`."""

    def submit(*args):
        raise failure

    monkeypatch.setattr(Store, "submit", submit)
    return client.post("/v2/namespaces/docs", json={"deletes": [1]})


def test_storage_failures_say_whether_to_retry(client, monkeypatch):
    full = sqlite3.OperationalError("database or disk is full")
    full.sqlite_errorcode = sqlite3.SQLITE_FULL
    response = write_failing(client, monkeypatch, full)
    assert (response.status_code, response.headers["x-should-retry"]) == (507, "false")

    response = write_failing(client, monkeypatch, KeyUnavailable("Namespace key unavailable"))
    assert (response.status_code, response.headers["x-should-retry"]) == (503, "false")

    response = write_failing(client, monkeypatch, WriteBusy(0.5))
    assert (response.status_code, response.json()["error"]) == (503, "Storage unavailable")
    assert (response.headers["x-should-retry"], response.headers["retry-after-ms"]) == ("true", "500")

    response = write_failing(client, monkeypatch, sqlite3.OperationalError("disk I/O error"))
    assert response.status_code == 503 and "x-should-retry" not in response.headers
