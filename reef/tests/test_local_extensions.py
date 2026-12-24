import base64
import json
import os
import random
import struct
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from reef import config, index, models
from reef.api import create_app
from reef.store import Store


def _b64(*values):
    return base64.b64encode(struct.pack(f"<{len(values)}f", *values)).decode()


def test_concatenated_base64_upsert_columns_is_validated_atomically(tmp_path):
    store = Store(tmp_path / "vectors.db")
    store.submit(
        "docs",
        {
            "distance_metric": "cosine_distance",
            "upsert_columns": {"id": [1, 2], "vector": _b64(1.0, 0.5, 0.25, 2.0), "tag": ["a", "b"]},
        },
    )
    expected = [
        {"id": 1, "vector": [1.0, 0.5], "tag": "a"},
        {"id": 2, "vector": [0.25, 2.0], "tag": "b"},
    ]
    assert store.snapshot("docs")[1] == expected
    for ids, vector in [
        ([1, 2], _b64(1, 2, 3)),
        ([1, 2], _b64(1, 2, 3, 4, 5, 6)),
        ([1], _b64(1, float("nan"))),
        ([1], ""),
        ([], ""),
        ([1], "not-base64"),
        ([1], base64.b64encode(b"123").decode()),
    ]:
        with pytest.raises(ValueError):
            store.submit(
                "docs", {"upsert_rows": [{"id": 3}], "upsert_columns": {"id": ids, "vector": vector}}
            )
        assert store.snapshot("docs")[1] == expected


@pytest.mark.parametrize(
    ("model", "usage", "tokens"),
    [
        (models.LEXICAL, None, 6),
        ("remote", {"total_tokens": 15}, 15),
        ("remote", None, 7),
    ],
)
def test_rerank_performance_reports_local_provider_or_estimated_tokens(
    tmp_path, monkeypatch, model, usage, tokens
):
    monkeypatch.setenv("REEF_RERANK_URL", "http://unused")
    monkeypatch.setenv("REEF_RERANK_MODEL", "remote")

    def provide(task, request):
        assert task == "RERANK" and request["documents"] == ["red reef", "coral kelp"]
        return {
            "results": [{"index": 0, "relevance_score": 1}, {"index": 1, "relevance_score": 0}],
            "usage": usage,
        }

    monkeypatch.setattr(models, "_post", provide)
    with TestClient(
        create_app(tmp_path / "rank.db", "local"), headers={"Authorization": "Bearer local"}
    ) as client:
        path = "/v2/namespaces/docs"
        assert client.post(
            path,
            json={
                "upsert_rows": [
                    {"id": 1, "text": "red reef"},
                    {"id": 2, "text": "coral kelp"},
                    {"id": 3},
                ]
            },
        ).is_success
        response = client.post(
            path + "/query",
            json={
                "rank_by": ["id", "asc"],
                "top_k": 3,
                "rerank_by": {"model": model, "query": "red", "attribute": "text"},
            },
        )
        assert response.status_code == 200, response.text
        performance = response.json()["performance"]
        assert performance["reranking_tokens"] == tokens
        assert type(performance["reranking_ms"]) is int and performance["reranking_ms"] >= 0


def test_delete_index_requires_scoped_admin_and_rebuilds_on_backfill(tmp_path, monkeypatch):
    grants = tmp_path / "keys.json"
    grants.write_text(
        json.dumps(
            [
                {"key": "scoped", "prefix": "own", "permissions": ["admin"]},
                {"key": "writer", "prefix": "own", "permissions": ["read", "write"]},
            ]
        )
    )
    monkeypatch.setenv("REEF_ACCESS_FILE", str(grants))
    path = tmp_path / "index.db"

    def auth(key):
        return {"Authorization": f"Bearer {key}"}

    with TestClient(create_app(path, "local"), headers=auth("local")) as client:
        namespace = "/v2/namespaces/owned"
        legacy = "/v1/namespaces/owned"
        endpoint = legacy + "/index"
        assert client.post(
            namespace,
            json={
                "upsert_rows": [{"id": 1, "vector": [1, 0]}],
                "distance_metric": "cosine_distance",
            },
        ).is_success
        assert client.delete(endpoint, headers=auth("writer")).status_code == 403
        assert client.delete("/v1/namespaces/other/index", headers=auth("scoped")).status_code == 403
        assert client.delete("/v1/namespaces/missing/index").status_code == 404
        assert client.patch(legacy + "/metadata", json={"read_only": True}).is_success
        assert client.delete(endpoint, headers=auth("scoped")).status_code == 400
        assert client.patch(legacy + "/metadata", json={"read_only": False}).is_success
        assert client.delete(endpoint, headers=auth("scoped")).json() == {"status": "ok"}
        spec = {"rank_by": ["vector", "ANN", [1, 0]], "top_k": 5}
        assert [row["id"] for row in client.post(namespace + "/query", json=spec).json()["rows"]] == [1]
        assert client.post(namespace, json={"upsert_rows": [{"id": 2, "vector": [0, 1]}]}).is_success
        assert [row["id"] for row in client.post(namespace + "/query", json=spec).json()["rows"]] == [
            1,
            2,
        ]
    store = Store(path)
    with store.transaction() as db:
        assert all(
            db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0 for table in index.TABLES
        )
    index.backfill(store)
    with store.transaction() as db:
        assert index.indexed(db, store.info(db, "owned"))
        assert index.verify(store, db, "owned") == []


DOCS = "/v2/namespaces/docs"


@pytest.fixture(params=["1", "0"], ids=["index", "scan"])
def client(request, tmp_path, monkeypatch):
    """A server that answers through the index, and one that reads every document."""
    monkeypatch.setenv("REEF_INDEX", request.param)
    with TestClient(
        create_app(tmp_path / "docs.db", "local"), headers={"Authorization": "Bearer local"}
    ) as client:
        yield client


@pytest.fixture
def extend(monkeypatch):
    """Switches exactly the named extensions on."""
    return lambda *names: monkeypatch.setattr(config, "extensions", set(names))


def ask(client, body, namespace="docs"):
    return client.post(f"/v2/namespaces/{namespace}/query", json=body)


def error(response):
    assert response.status_code == 400, response.text
    return response.json()["error"]


def test_extensions_are_a_list_of_known_names(monkeypatch):
    known = ("strict-filters", "date-units")
    for value, names in [
        (None, set()),
        ("", set()),
        (" , ", set()),
        ("date-units", {"date-units"}),
        (" date-units , strict-filters,", {"date-units", "strict-filters"}),
    ]:
        if value is None:
            monkeypatch.delenv("REEF_EXTENSIONS", raising=False)
        else:
            monkeypatch.setenv("REEF_EXTENSIONS", value)
        assert config.env_names("REEF_EXTENSIONS", known) == names
    monkeypatch.setenv("REEF_EXTENSIONS", "date-units,strict_filters")
    with pytest.raises(ValueError, match="REEF_EXTENSIONS has unknown name 'strict_filters'; known"):
        config.env_names("REEF_EXTENSIONS", known)


def test_an_unknown_extension_stops_the_start():
    def start(value):
        command = [sys.executable, "-c", "import reef.api, reef.config as c; print(*c.extensions)"]
        environment = os.environ | {"REEF_EXTENSIONS": value}
        return subprocess.run(command, env=environment, capture_output=True, text=True)

    refused = start("max-distances")
    assert refused.returncode and "REEF_EXTENSIONS has unknown name 'max-distances'" in refused.stderr
    accepted = start("max-distance")
    assert (accepted.returncode, accepted.stdout.split()) == (0, ["max-distance"])


MESSAGES = {
    "schema": {
        "channel_id": "string",
        "ts": "datetime",
        "text": {
            "type": "string",
            "full_text_search": True,
            "embed": {"model": models.HASH, "dims": 8},
        },
    },
    "distance_metric": "cosine_distance",
    "upsert_rows": [
        {"id": 1, "channel_id": "a", "text": "red reef", "ts": "2024-12-31T23:59:59Z"},
        {"id": 2, "channel_id": "b", "text": "blue reef", "ts": "2025-01-01T00:00:00Z"},
        {"id": 3, "text": "coral"},
    ],
}
ORDER = {"rank_by": ["id", "asc"], "limit": 10}
MISSPELLED = "Unknown attribute 'chanel_id' in filters; known attributes: channel_id, "
WRONG = ["chanel_id", "Eq", "a"]


@pytest.mark.parametrize(
    "filters",
    [
        WRONG,
        ["And", [["channel_id", "Eq", "a"], WRONG]],
        ["Or", [["channel_id", "Eq", "a"], ["And", [WRONG]]]],
        ["Not", WRONG],
        ["Not", ["Not", ["Or", [WRONG]]]],
        ["And", [["id", "Gt", 5], ["Or", [["id", "Eq", 1], WRONG]], ["zzz", "Eq", 1]]],
        ["chanel_id", "NotEq", "a"],
        ["chanel_id", "NotIn", ["a"]],
        ["chanel_id", "NotContains", "a"],
        ["chanel_id", "NotContainsAny", ["a"]],
        ["chanel_id", "NotGlob", "a*"],
        ["chanel_id", "NotIGlob", "a*"],
        ["chanel_id", "Eq", None],
        # Without the extension these are refused because the attribute is not set up for them.
        ["chanel_id", "ContainsAllTokens", "reef"],
        ["chanel_id", "Regex", "a"],
    ],
)
def test_strict_filters_refuse_an_unknown_attribute(client, extend, filters):
    assert client.post(DOCS, json=MESSAGES).is_success
    counted = {"aggregate_by": {"n": ["Count"]}}
    before = [ask(client, part | {"filters": filters}) for part in (ORDER, counted)]
    extend("date-units", "max-distance")
    for part, response in zip((ORDER, counted), before, strict=True):
        again = ask(client, part | {"filters": filters})
        assert again.status_code == response.status_code
        assert again.json().get("rows") == response.json().get("rows")
        assert again.headers.get("x-reef-warnings") == response.headers.get("x-reef-warnings")
    extend("strict-filters")
    for part in (
        ORDER | {"filters": filters},
        counted | {"filters": filters},
        {"queries": [ORDER, ORDER | {"filters": filters}]},
        {"queries": [counted | {"filters": filters}, ORDER]},
        {"rank_by": ["text", "ANN", ["Embed", "reef"]], "limit": 2, "filters": filters},
    ):
        assert error(ask(client, part)).startswith(MISSPELLED)
        assert error(client.post(DOCS + "/explain_query", json=part)).startswith(MISSPELLED)


def test_strict_filters_accept_what_the_namespace_has(client, extend):
    assert client.post(DOCS, json=MESSAGES).is_success
    alias = ["Not", ["$embed_text", "Eq", None]]
    accepted = [
        None,
        ["id", "Eq", 1],
        ["And", [["channel_id", "NotEq", "a"], ["text", "ContainsAllTokens", "reef"]]],
        ["Or", []],
        alias,
    ]
    before = [ask(client, ORDER | {"filters": filters}) for filters in accepted]
    extend("strict-filters")
    after = [ask(client, ORDER | {"filters": filters}) for filters in accepted]
    assert [response.status_code for response in after] == [200] * len(accepted)
    assert [response.json()["rows"] for response in after] == [
        response.json()["rows"] for response in before
    ]


def test_strict_filters_leave_the_errors_of_a_malformed_filter(client, extend):
    assert client.post(DOCS, json=MESSAGES).is_success
    nested = WRONG
    for _ in range(70):
        nested = ["Not", nested]
    malformed = [
        *([], ["And"], ["And", 3], ["Not"], ["And", ["id", "Eq", 1]], ["id", "Bad", 1], "x", 3),
        # These have a name that is not an attribute where a condition has its attribute.
        ["And", [["id", "Eq", 1]], "x"],
        ["chanel_id", 5, 1],
        ["chanel_id", "Bad", 1],
        ["chanel_id", "Eq", 1, {}, 5],
        ["chanel_id", "In", 1],
        ["", "Eq", 1],
        ["Or", [WRONG, ["id"]]],
        nested,
    ]
    before = [ask(client, ORDER | {"filters": filters}) for filters in malformed]
    assert {response.status_code for response in before} == {400, 422}
    extend("strict-filters")
    after = [ask(client, ORDER | {"filters": filters}) for filters in malformed]
    assert [(response.status_code, response.text) for response in after] == [
        (response.status_code, response.text) for response in before
    ]


def test_strict_filters_list_a_bounded_number_of_attributes(client, extend):
    extend("strict-filters")
    row = {"id": 1} | {f"a{i:03}": i for i in range(60)}
    assert client.post(DOCS, json={"upsert_rows": [row]}).is_success
    message = error(ask(client, ORDER | {"filters": WRONG}))
    assert message.endswith("a048, a049, ...")


def test_strict_filters_do_not_apply_to_writes(client, extend):
    def write():
        # The first of these runs before any document has the attribute.
        bodies = [
            MESSAGES | {"upsert_condition": ["seen", "Eq", None]},
            {"upsert_rows": [{"id": 4, "text": "kelp"}], "upsert_condition": ["seen", "Eq", None]},
            {"patch_rows": [{"id": 1, "channel_id": "c"}], "patch_condition": ["seen", "Eq", 1]},
            {"deletes": [2], "delete_condition": ["seen", "NotEq", None]},
            {"patch_by_filter": {"filters": ["seen", "Eq", 1], "patch": {"channel_id": "d"}}},
            {"delete_by_filter": ["seen", "Eq", None]},
        ]
        assert client.delete(DOCS).status_code in (200, 404)
        answers = [client.post(DOCS, json=body) for body in bodies]
        assert all(answer.is_success for answer in answers), [answer.text for answer in answers]
        return [answer.json()["rows_affected"] for answer in answers]

    before = write()
    extend("strict-filters")
    assert write() == before


def test_strict_filters_cover_recall_and_the_legacy_query(client, extend):
    rows = [{"id": i, "vector": [1, i]} for i in range(5)]
    body = {"upsert_rows": rows, "distance_metric": "cosine_distance"}
    assert client.post(DOCS, json=body).is_success
    legacy = "/v1/namespaces/docs"
    spec = {"filters": ["nope", "Eq", None]}
    assert client.post(legacy + "/_debug/recall", json=spec | {"num": 1}).is_success
    assert client.post(legacy + "/query", json=spec).is_success
    extend("strict-filters")
    for route, extra in (("/_debug/recall", {"num": 1}), ("/query", {})):
        message = error(client.post(legacy + route, json=spec | extra))
        assert message == "Unknown attribute 'nope' in filters; known attributes: id, vector"


def test_long_date_units_group_through_the_api(client, extend):
    assert client.post(DOCS, json=MESSAGES).is_success
    body = {
        "group_by": [{"month": ["DateTrunc", "month", "ts"]}],
        "aggregate_by": {"n": ["Count"], "weekday": ["Max", ["DatePart", "weekday", "ts"]]},
    }
    assert error(ask(client, body | {"aggregate_by": {"n": ["Count"]}})) == (
        "Invalid date expression unit 'month': expected second, minute, hour or day"
    )
    extend("date-units")
    response = ask(client, body)
    assert response.status_code == 200, response.text
    assert response.json()["aggregation_groups"] == [
        {"month": None, "n": 1},
        {"month": "2024-12-01T00:00:00.000000000Z", "n": 1, "weekday": 2},
        {"month": "2025-01-01T00:00:00.000000000Z", "n": 1, "weekday": 3},
    ]


def vectors(rng, count=300):
    """Rows whose few different vectors give many equal distances."""
    points = [[rng.randint(-3, 3), rng.randint(-3, 3), 1] for _ in range(40)]
    return [{"id": i, "vector": rng.choice(points), "kind": rng.randint(0, 3)} for i in range(count)]


@pytest.mark.parametrize("metric", ["cosine_distance", "euclidean_squared"])
def test_max_distance_cuts_the_order_before_the_page(client, extend, metric):
    extend("max-distance")
    rng = random.Random(52)
    layouts = {"docs": {}, "sharded": {"sharding": {"num_shards": 3}}, "pinned": {}}
    for name, options in layouts.items():
        body = {"distance_metric": metric, "upsert_rows": vectors(random.Random(5)), **options}
        assert client.post(f"/v2/namespaces/{name}", json=body).is_success
    pin = client.patch("/v1/namespaces/pinned/metadata", json={"pinning": True})
    assert pin.is_success
    for operator in ("ANN", "kNN"):
        for filters in (None, ["Not", ["kind", "In", [1, 2]]]):
            spec = {"rank_by": ["vector", operator, [1, 2, 1]], "filters": filters}
            response = ask(client, spec | {"limit": 1000})
            path = "vector-exact" if os.environ["REEF_INDEX"] == "1" else "scan"
            assert response.headers["x-reef-plan"] == path
            every = response.json()["rows"]
            distances = sorted({row["$dist"] for row in every})
            assert len(distances) < len(every)
            # Exactly a distance that several rows have, one between two, and beyond both ends.
            limits = [*rng.sample(distances, 3), sum(distances[:2]) / 2, distances[-1] + 1, 0, -1]
            for maximum in limits:
                near = [row for row in every if row["$dist"] <= maximum]
                for offset, limit in ((0, 1), (3, 20), (0, 1000)):
                    part = spec | {"max_distance": maximum, "offset": offset, "limit": limit}
                    for namespace in layouts:
                        response = ask(client, part, namespace)
                        assert response.status_code == 200, response.text
                        assert response.json()["rows"] == near[offset : offset + limit]


def test_max_distance_in_other_queries(client, extend):
    extend("max-distance")
    rows = [
        {"id": 1, "vector": [1, 0], "text": "reef", "group": "a"},
        {"id": 2, "vector": [1, 1], "text": "reef reef", "group": "a"},
        {"id": 3, "vector": [0, 1], "text": "kelp", "group": "b"},
    ]
    schema = {"text": {"type": "string", "full_text_search": True}}
    body = {"distance_metric": "cosine_distance", "schema": schema, "upsert_rows": rows}
    assert client.post(DOCS, json=body).is_success
    near = {"rank_by": ["vector", "ANN", [1, 0]], "limit": 3, "max_distance": 0.5}

    def ids(body):
        response = ask(client, body)
        assert response.status_code == 200, response.text
        parts = response.json().get("results", [response.json()])
        return [[row["id"] for row in part["rows"]] for part in parts]

    assert ids(near) == [[1, 2]]
    assert ids(near | {"limit": {"total": 3, "per": {"attributes": ["group"], "limit": 1}}}) == [[1]]
    assert ids({"queries": [near, near | {"max_distance": 0.1}, ORDER]}) == [[1, 2], [1], [1, 2, 3]]
    words = {"rank_by": ["text", "BM25", "kelp"], "limit": 3}
    assert ids({"queries": [near | {"max_distance": -1}, words], "rerank_by": ["RRF"]}) == [[3]]
    rerank = {"model": models.LEXICAL, "query": "kelp", "attribute": "text"}
    assert ids(near | {"rerank_by": rerank}) == [[1, 2]]
    assert client.post(DOCS + "/explain_query", json=near).is_success


def test_max_distance_is_refused_where_it_has_no_meaning(client, extend):
    assert client.post(DOCS, json=MESSAGES).is_success
    search = {"rank_by": ["embed_text", "ANN", [1.0] * 8], "limit": 3}
    others = [
        {"rank_by": ["text", "BM25", "reef"], "limit": 3},
        ORDER,
        {"aggregate_by": {"n": ["Count"]}},
        {"rank_by": ["embed_text", "VectorDist", [1.0] * 8], "limit": 3},
    ]
    for body in [search, *others]:
        message = error(ask(client, body | {"max_distance": 0.6}))
        assert message == "Unsupported query option 'max_distance'"
    extend("strict-filters", "date-units", "max-distance")
    for body in others:
        message = error(ask(client, body | {"max_distance": 0.6}))
        assert message == "max_distance requires a rank_by with ANN or kNN"
    for value in (None, True, "0.6", [0.6], 10**400):
        message = error(ask(client, search | {"max_distance": value}))
        assert message == "max_distance must be a finite number"
    assert ask(client, search | {"max_distance": 2}).is_success
