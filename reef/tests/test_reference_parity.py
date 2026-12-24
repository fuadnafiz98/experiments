"""Requests written from today's reference documentation: order_by, limit 0, roles, errors."""

import base64
import gzip
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reef import api
from reef.admission import QueryBusy
from reef.config import index_settings
from tests import differential

NAME = "docs"
V1 = f"/v1/namespaces/{NAME}"
V2 = f"/v2/namespaces/{NAME}"
SCHEMA = {
    "text": {"type": "string", "full_text_search": True},
    "vec": {"type": "[2]f32", "ann": True},
}
ROWS = [
    {"id": i, "n": i % 3, "cat": "ab"[i % 2], "text": "coral reef " * i, "vec": [i, 1]}
    for i in range(1, 9)
]
NEWEST = ["id", "desc"]


def auth(key):
    return {"Authorization": f"Bearer {key}"}


def serve(tmp_path, **options):
    """A client of a server that holds ROWS in one namespace."""
    client = TestClient(api.create_app(tmp_path / "parity.db", "admin"), headers=auth("admin"))
    body = {"schema": SCHEMA, "distance_metric": "cosine_distance", "upsert_rows": ROWS}
    response = client.post(V2, json=body | options)
    assert response.is_success, response.text
    return client


@pytest.fixture
def client(tmp_path):
    return serve(tmp_path)


def ids(response):
    assert response.status_code == 200, response.text
    return [row["id"] for row in response.json()["rows"]]


# order_by.


def test_order_by_is_accepted_wherever_rank_by_is(client):
    assert ids(client.post(V2 + "/query", json={"order_by": NEWEST, "limit": 3})) == [8, 7, 6]
    both = {"order_by": [["n", "asc"], NEWEST], "limit": 3}
    assert ids(client.post(V2 + "/query", json=both)) == [6, 3, 7]
    legacy = client.post(V1 + "/query", json={"order_by": NEWEST, "top_k": 2})
    assert [row["id"] for row in legacy.json()] == [8, 7]
    parts = [{"order_by": NEWEST, "limit": 1}, {"rank_by": ["id", "asc"], "limit": 1}]
    many = client.post(V2 + "/query", json={"queries": parts}).json()["results"]
    assert [part["rows"] for part in many] == [[{"id": 8}], [{"id": 1}]]
    for rank in ({"order_by": ["vec", "ANN", [1, 0]]}, {"rank_by": ["vec", "ANN", [1, 0]]}):
        recall = client.post(V1 + "/_debug/recall", json=rank | {"num": 1, "top_k": 2})
        assert recall.is_success and recall.json()["avg_recall"] == 1.0
    assert client.post(V2 + "/explain_query", json={"order_by": NEWEST, "limit": 1}).is_success


def test_a_query_with_rank_by_and_order_by_is_refused(client):
    twice = {"rank_by": NEWEST, "order_by": NEWEST, "limit": 1}
    bodies = [twice, twice | {"order_by": None}, {"queries": [{"rank_by": NEWEST, "limit": 1}, twice]}]
    for body in bodies:
        for path in ("/query", "/explain_query"):
            response = client.post(V2 + path, json=body)
            assert response.status_code == 422
            assert response.json() == {"status": "error", "error": "duplicate field rank_by"}


def test_order_by_is_read_by_the_v1_api_and_explain_query_too(client):
    """Both used to ignore the field; v1 answered in ID order where a query had no ranking."""
    for path in (V1 + "/query", V2 + "/explain_query"):
        assert client.post(path, json={"order_by": NEWEST, "rank_by": None}).status_code == 422
        for value in (5, ["nope", "asc"]):
            answers = [client.post(path, json={field: value}) for field in ("order_by", "rank_by")]
            assert answers[0].status_code == answers[1].status_code
            assert answers[0].json() == answers[1].json()


def test_order_by_errors_are_those_of_rank_by(client):
    for value in (None, [], ["nope", "asc"], ["id", "up"], 5):
        answers = [
            client.post(V2 + "/query", json={field: value, "limit": 1})
            for field in ("order_by", "rank_by")
        ]
        assert answers[0].status_code == answers[1].status_code == 400
        assert answers[0].json() == answers[1].json()
    for body in ({"queries": 5}, {"queries": [5]}, {"queries": [], "order_by": NEWEST}):
        assert client.post(V2 + "/query", json=body).status_code == 400
    # A write is not a query: there it stays an unknown field, or an attribute of a row.
    row = {"id": 9, "vec": [1, 1], "order_by": "x"}
    assert client.post(V2, json={"upsert_rows": [row]}).is_success
    assert client.post(V2, json={"order_by": NEWEST}).status_code == 400


def test_order_by_counts_as_a_knn_query(tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_REQUIRE_KNN_FILTERS", "1")
    client = serve(tmp_path)
    response = client.post(V2 + "/query", json={"order_by": ["vec", "kNN", [1, 0]], "limit": 1})
    assert (response.status_code, response.json()["error"]) == (400, "kNN requires filters")
    parts = [{"order_by": ["vec", "kNN", [1, 0]], "limit": 1, "filters": ["n", "Eq", 1]}] * 9
    response = client.post(V2 + "/query", json={"queries": parts})
    assert response.status_code == 400 and "a kNN query counts twice" in response.json()["error"]


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    path = tmp_path_factory.mktemp("parity")
    keys = path / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
    with differential.environment(REEF_KEYS_FILE=str(keys)):
        shared = differential.Harness(path, 71)
        yield shared
        shared.close()


def with_order_by(body):
    """A query request with every rank_by renamed."""
    renamed = {"order_by" if name == "rank_by" else name: value for name, value in body.items()}
    if isinstance(body.get("queries"), list):
        renamed["queries"] = [
            with_order_by(part) if isinstance(part, dict) else part for part in body["queries"]
        ]
    return renamed


@pytest.mark.parametrize("profile", differential.PROFILES)
@pytest.mark.parametrize("family", differential.FAMILIES)
def test_order_by_answers_exactly_as_rank_by(harness, family, profile):
    async def compare():
        async for number, _, namespace, body in harness.cases(profile, family, 0, 50):
            expected = await harness.ask(namespace, body)
            answer = await harness.ask(namespace, with_order_by(body))
            assert answer.differs(expected, False) is None, (number, namespace, body, answer.text)

    harness.run(compare())


# limit 0.

RANKINGS = [
    ["id", "asc"],
    ["n", "desc"],
    [["n", "asc"], ["id", "desc"]],
    ["text", "BM25", "coral"],
    ["Sum", [["text", "BM25", "coral"], ["text", "BM25", "reef"]]],
    ["vec", "ANN", [1, 0]],
    ["vec", "kNN", [1, 0]],
]
FILTERS = [None, ["cat", "Eq", "a"], ["n", "Gte", 1], ["cat", "Eq", "missing"], ["Not", ["n", "Eq", 1]]]
NO_ROWS = [{"limit": 0}, {"top_k": 0}, {"limit": {"total": 0}}, {"limit": 0, "offset": 3}]
NO_ROWS += [{"limit": {"total": 0, "per": {"attributes": ["cat"], "limit": 1}}}]
NO_ROWS += [{"limit": 0, "offset": 9_998}]


@pytest.mark.parametrize("path", ["indexed", "scanned", "sharded", "pinned"])
def test_limit_0_returns_the_usual_envelope_without_rows(tmp_path, monkeypatch, path):
    monkeypatch.setenv("REEF_INDEX", "0" if path in ("scanned", "sharded") else "1")
    client = serve(tmp_path, **({"sharding": {"num_shards": 3}} if path == "sharded" else {}))
    if path == "pinned":
        assert client.patch(V1 + "/metadata", json={"pinning": True}).is_success
    for rank_by in RANKINGS:
        for expr in FILTERS:
            query = {"rank_by": rank_by, "include_attributes": True}
            query |= {"filters": expr} if expr else {}
            usual = client.post(V2 + "/query", json=query | {"limit": 2}).json()
            for page in NO_ROWS:
                response = client.post(V2 + "/query", json=query | page)
                assert response.status_code == 200, (response.text, query, page)
                answer = response.json()
                assert answer.pop("rows") == []
                assert answer["billing"].keys() == usual["billing"].keys()
                assert answer["performance"].keys() == usual["performance"].keys()


def test_limit_0_in_groups_fusion_reranking_and_the_v1_api(client):
    count = {"aggregate_by": {"n": ["Count"]}}
    answer = client.post(V2 + "/query", json=count | {"limit": 0}).json()
    assert answer["aggregations"] == {"n": 8}
    answer = client.post(V2 + "/query", json=count | {"group_by": ["cat"], "limit": 0}).json()
    assert answer["aggregation_groups"] == []
    parts = [{"rank_by": NEWEST, "limit": 0}, {"rank_by": ["id", "asc"], "limit": 1}]
    model = {"model": "local/lexical-v1", "query": "coral", "attribute": "text"}
    projected = [part | {"include_attributes": ["text"]} for part in parts]
    for body, rows in (
        ({"queries": parts}, [0, 1]),
        ({"queries": parts, "rerank_by": ["RRF"]}, [1]),
        ({"queries": parts, "rerank_by": ["RRF"], "limit": 0}, [0]),
        ({"queries": projected, "rerank_by": model}, [1]),
        ({"queries": projected, "rerank_by": model, "limit": 0}, [0]),
    ):
        response = client.post(V2 + "/query", json=body)
        assert response.status_code == 200, response.text
        assert [len(result["rows"]) for result in response.json()["results"]] == rows
    single = client.post(V2 + "/query", json=projected[0] | {"rerank_by": model})
    assert single.status_code == 200 and single.json()["rows"] == []
    legacy = client.post(V1 + "/query", json={"top_k": 0})
    assert (legacy.status_code, legacy.json()) == (200, [])


def test_other_limits_are_refused_as_before(client):
    message = "limit must be an integer from 1 to 10000"
    for limit in (-1, 10_001, 0.0, False, None, "0"):
        response = client.post(V2 + "/query", json={"rank_by": NEWEST, "limit": limit})
        assert (response.status_code, response.json()["error"]) == (400, message)
    # A page without rows still has to be a valid query.
    for body in (
        {"rank_by": ["vec", "ANN", [1]], "limit": 0},
        {"rank_by": NEWEST, "limit": 0, "include_attributes": ["nope"]},
        {"rank_by": NEWEST, "limit": 0, "top_k": 0},
        {"rank_by": NEWEST, "limit": {"total": 1, "per": {"attributes": ["cat"], "limit": 0}}},
    ):
        assert client.post(V2 + "/query", json=body).status_code == 400


def test_limit_0_agrees_with_the_scan(harness):
    """Every family with its page replaced by one of no rows, on every path."""

    async def compare():
        for profile in differential.PROFILES:
            for family in differential.FAMILIES:
                async for number, _, namespace, body in harness.cases(profile, family, 0, 30):
                    for part in body.get("queries", [body]):
                        part.pop("top_k", None)
                        part["limit"] = 0
                    found = await harness.compare(namespace, body)
                    assert found is None, (profile, family, number, namespace, body, found[0])

    assert not index_settings.disabled
    harness.statuses.clear()
    harness.run(compare())
    assert harness.statuses[200] > harness.statuses.total() / 2


# Roles.


def test_roles_follow_the_reference_table(tmp_path, monkeypatch):
    path = tmp_path / "access.json"
    roles = ("read", "write", "list")
    path.write_text(json.dumps([{"key": r, "prefix": "team-", "permissions": [r]} for r in roles]))
    monkeypatch.setenv("REEF_ACCESS_FILE", str(path))
    client = serve(tmp_path)
    query = {"rank_by": NEWEST, "limit": 1}
    requests = [
        ("POST", "/v2", "", {"upsert_rows": [{"id": 1}]}, {"write"}),
        ("POST", "/v2", "/query", query, {"read"}),
        ("POST", "/v2", "/explain_query", query, {"read"}),
        ("GET", "/v1", "/metadata", None, {"read"}),
        ("GET", "/v1", "/schema", None, {"read"}),
        ("GET", "/v1", "/hint_cache_warm", None, {"read", "write"}),
        ("PATCH", "/v1", "/metadata", {"read_only": False}, {"write"}),
        ("DELETE", "/v1", "/index", None, set()),
        ("DELETE", "/v1", "", None, {"write"}),
        ("DELETE", "/v2", "", None, {"write"}),
    ]
    for method, version, tail, body, allowed in requests:
        for role in roles:
            for name in ("team-a", "outside"):
                rows = {"upsert_rows": [{"id": 1}]}
                assert client.post(f"/v2/namespaces/{name}", json=rows).is_success
                url = f"{version}/namespaces/{name}{tail}"
                response = client.request(method, url, json=body, headers=auth(role))
                expected = role in allowed and name == "team-a"
                assert response.is_success if expected else response.status_code == 403, (method, url)
    denied = client.get("/v1/namespaces/team-a/hint_cache_warm", headers=auth("list")).json()
    assert denied == {"status": "error", "error": "read or write permission required"}


# The v1 encryption form.


def test_the_metadata_patch_answers_the_v1_encryption_form(tmp_path, monkeypatch):
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"local": base64.b64encode(bytes(32)).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    client = serve(tmp_path)
    sealed = {"encryption": {"mode": "customer-managed", "key_name": "local"}}
    body = {"upsert_rows": [{"id": 1}]} | sealed
    assert client.post("/v2/namespaces/sealed", json=body).is_success
    cases = [
        (NAME, {"sse": False}, {"mode": "default"}),
        ("sealed", {"cmek": {"key_name": "local"}}, sealed["encryption"]),
    ]
    for name, v1, v2 in cases:
        url = f"/v1/namespaces/{name}/metadata"
        patched = client.patch(url, json={"read_only": True}).json()
        assert patched.pop("encryption") == v1
        # Everything else is what the v2 GET returns, which keeps its own form.
        read = client.get(f"/v2/namespaces/{name}/metadata").json()
        assert read.pop("encryption") == v2
        assert patched == read


# Status codes and help links.

OVERSIZED = {"rank_by": NEWEST, "limit": 1, "filters": ["cat", "Eq", "x" * 2000]}


def oversized(client):
    """The responses to a query body that is too large as sent, and once decompressed."""
    packed = gzip.compress(json.dumps(OVERSIZED).encode())
    headers = {"Content-Encoding": "gzip", "Content-Type": "application/json"}
    return [
        client.post(V2 + "/query", json=OVERSIZED),
        client.post(V2 + "/query", content=packed, headers=headers),
    ]


@pytest.mark.parametrize("setting", [None, "0", "1"])
def test_reference_status_codes_are_a_setting(tmp_path, monkeypatch, setting):
    if setting is not None:
        monkeypatch.setenv("REEF_REFERENCE_STATUS", setting)
    client = serve(tmp_path)
    monkeypatch.setenv("REEF_MAX_QUERY_BODY_BYTES", "1000")
    too_large = oversized(client)
    assert [response.status_code for response in too_large] == [413 if setting == "1" else 400] * 2
    assert [response.json()["error"] for response in too_large] == [
        "Request exceeds 1000 bytes",
        "Decoded request exceeds 1000 bytes",
    ]
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "0.000001")
    late = client.post(V2 + "/query", json={"rank_by": NEWEST, "limit": 1})
    assert late.headers["x-should-retry"] == "false"
    if setting == "1":
        assert late.status_code == 408
        assert late.json() == {"status": "error", "error": "Request timed out."}
    else:
        assert late.status_code == 503 and "REEF_QUERY_TIMEOUT_SECONDS" in late.json()["error"]


def test_errors_link_to_the_published_documentation(tmp_path, monkeypatch):
    client = serve(tmp_path)

    def failures():
        monkeypatch.setenv("REEF_MAX_QUERY_BODY_BYTES", "1000")
        yield oversized(client)[0]
        yield client.post(V2 + "/query", json={}, headers=auth("unknown"))
        with monkeypatch.context() as patch:

            def busy():
                raise QueryBusy("busy")

            patch.setattr(client.app.state.query_limit, "ticket", busy)
            yield client.post(V2 + "/query", json={"rank_by": NEWEST, "limit": 1})

    for response in failures():
        assert response.json().keys() == {"status", "error"}
    address = "https://docs.example/README.md"
    monkeypatch.setenv("REEF_HELP_URL", address)
    sections = [api.HELP_LIMITS, api.HELP_ACCESS, api.HELP_LIMITS]
    for response, section in zip(failures(), sections, strict=True):
        assert response.json()["help_url"] == f"{address}#{section}"
    # An error that no section explains has no link.
    missing = client.post("/v2/namespaces/missing/query", json={"rank_by": NEWEST, "limit": 1})
    assert missing.status_code == 404 and "help_url" not in missing.json()


def test_every_help_section_exists():
    text = (Path(__file__).parents[1] / "README.md").read_text()
    headings = re.findall(r"^#+ (.+)$", text, re.MULTILINE)
    anchors = {re.sub(r"[^\w -]", "", heading).lower().replace(" ", "-") for heading in headings}
    sections = {value for name, value in vars(api).items() if name.startswith("HELP_")}
    assert len(sections) == 5 and sections <= anchors
