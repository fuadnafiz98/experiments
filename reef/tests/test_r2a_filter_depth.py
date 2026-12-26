"""And, Or and Not nest 64 levels deep in every part of a request that takes a filter."""

import pytest

LEVELS = 64
CONDITION = ["n", "Eq", 1]
WRAPPERS = {
    "And": lambda inner: ["And", [inner]],
    "Or": lambda inner: ["Or", [["n", "Eq", 9], inner]],
    "Not": lambda inner: ["Not", inner],
}


def nested(kind, levels):
    """A filter of `levels` operators around one condition."""
    expression = CONDITION
    for _ in range(levels):
        expression = WRAPPERS[kind](expression)
    return expression


@pytest.fixture(params=["1", "0"], ids=["indexed", "unindexed"])
def served(request, client, monkeypatch):
    monkeypatch.setenv("REEF_INDEX", request.param)
    rows = [{"id": key, "n": key, "text": "reef", "vector": [key, 1]} for key in (1, 2)]
    schema = {"text": {"type": "string", "full_text_search": True}}
    body = {"upsert_rows": rows, "schema": schema, "distance_metric": "cosine_distance"}
    assert client.post("/v2/namespaces/n", json=body).status_code == 200
    return client


def requests(expression):
    """(path, body) of requests that use a filter in each place that takes one."""
    listed = {"rank_by": ["id", "asc"], "limit": 5, "filters": expression}
    for part in (
        listed,
        {**listed, "rank_by": ["text", "BM25", "reef"]},
        {**listed, "rank_by": ["vector", "ANN", [1, 1]]},
        {**listed, "rank_by": ["Sum", [["text", "BM25", "reef"], expression]]},
        {"aggregate_by": {"c": ["Count"]}, "filters": expression},
        {"aggregate_by": {"c": ["Count"]}, "group_by": ["n"], "filters": expression},
        {"queries": [listed, listed]},
    ):
        yield "/v2/namespaces/n/query", part
    yield "/v2/namespaces/n", {"patch_by_filter": {"filters": expression, "patch": {"m": 1}}}
    yield "/v2/namespaces/n", {"patch_rows": [{"id": 1, "m": 2}], "patch_condition": expression}
    yield "/v2/namespaces/n", {"delete_by_filter": expression}


@pytest.mark.parametrize("kind", WRAPPERS)
def test_filters_nest_sixty_four_levels(served, kind):
    for path, body in requests(nested(kind, LEVELS)):
        response = served.post(path, json=body)
        assert response.status_code == 200, (body.keys(), response.text)
        if "rows" in response.json():
            assert 1 in [row["id"] for row in response.json()["rows"]]
    left = served.post("/v2/namespaces/n/query", json={"rank_by": ["id", "asc"], "limit": 5}).json()
    assert [row["id"] for row in left["rows"]] == [2]


@pytest.mark.parametrize("kind", WRAPPERS)
@pytest.mark.parametrize("levels", [LEVELS + 1, 70, 500, 20_000])
def test_deeper_filters_are_refused(served, kind, levels):
    opening = {"And": '["And",[', "Or": '["Or",[', "Not": '["Not",'}[kind] * levels
    closing = ("]" if kind == "Not" else "]]") * levels
    text = '{"rank_by":["id","asc"],"limit":5,"filters":' + opening + '["n","Eq",1]' + closing + "}"
    response = served.post("/v2/namespaces/n/query", content=text)
    assert response.status_code == 400 and "nested" in response.text


@pytest.mark.parametrize("levels", [70, 78])
def test_other_deeply_nested_values_are_refused(served, levels):
    ranking = ["text", "BM25", "reef"]
    value = 1
    for _ in range(levels):
        ranking, value = ["Sum", [ranking]], [[value]]
    for path, body in (
        ("/v2/namespaces/n/query", {"rank_by": ranking, "limit": 5}),
        (
            "/v2/namespaces/n/query",
            {"rank_by": ["id", "asc"], "limit": 5, "filters": ["n", "Eq", value]},
        ),
        ("/v2/namespaces/n", {"upsert_rows": [{"id": 3, "deep": value}]}),
        ("/v2/namespaces/n", {"schema": {"deep": {"type": value}}}),
        ("/v2/namespaces/n/query", {"rank_by": ["vector", "ANN", value], "limit": 5}),
        ("/v2/namespaces/n/query", {"aggregate_by": {"c": value}}),
    ):
        response = served.post(path, json=body)
        assert response.status_code == 400, (body.keys(), response.text)
