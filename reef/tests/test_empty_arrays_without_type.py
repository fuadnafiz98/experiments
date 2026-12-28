"""Filters, counts and limits for attributes of which documents hold nothing but empty arrays."""

import json
import random
import time

import pytest
from conftest import write

from reef.models import search
from reef.source import IndexedSource, ListSource
from reef.store import Store

URL = "/v2/namespaces/n"
OPERATIONS = [
    ("Eq", None, 1),
    ("Eq", [], 1),
    ("NotEq", None, 1),
    ("NotEq", [], 1),
    ("NotIn", [None], 1),
]
RANKINGS = [
    ["id", "asc"],
    ["full", "desc"],
    [["full", "asc"], ["n", "desc"]],
    ["text", "BM25", "reef"],
    ["vector", "ANN", [1, 1]],
    ["vector", "kNN", [1, 1]],
    ["sparse", "SparseKNN", {"a": 1.0}],
]


def post(client, path, body):
    response = client.post(path, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def outcome(source, body, info):
    try:
        return json.dumps(search(source, body, info["schema"], info["metric"])[0])
    except ValueError as error:
        return str(error)


def compared(store, bodies):
    with store.transaction() as db:
        info = store.info(db, "ns")
        rows = [row for row, _ in store.scan(db, "ns")]
        for body in bodies:
            found = outcome(IndexedSource(store, db, info), body, info)
            assert found == outcome(ListSource(rows), body, info), body
            yield found


@pytest.mark.parametrize("indexed", ["1", "0"])
@pytest.mark.parametrize(("operator", "operand", "expected"), OPERATIONS)
def test_counts_see_empty_arrays(client, monkeypatch, indexed, operator, operand, expected):
    post(client, URL, {"upsert_rows": [{"id": 1, "t": []}, {"id": 2}]})
    monkeypatch.setenv("REEF_INDEX", indexed)
    condition = ["t", operator, operand]
    listed = {"rank_by": ["id", "asc"], "limit": 9, "filters": condition}
    counted = {"aggregate_by": {"c": ["Count"]}, "filters": condition}
    assert len(post(client, f"{URL}/query", listed)["rows"]) == expected
    assert post(client, f"{URL}/query", counted)["aggregations"] == {"c": expected}


@pytest.mark.parametrize("part", [{}, {"group_by": ["full"], "limit": 10}])
@pytest.mark.parametrize("expr", [["n", "Eq", None], ["n", "NotEq", None], ["n", "Eq", []]])
def test_counts_and_groups_are_those_of_the_scan(tmp_path, expr, part):
    store = Store(tmp_path / "x.db")
    rows = [{"id": i, "full": i % 3} | ({"n": []} if i % 8 == 0 else {}) for i in range(40)]
    write(store, "ns", {"upsert_rows": rows})
    assert [*compared(store, [{"filters": expr, "aggregate_by": {"c": ["Count"]}, **part}])]


def test_a_comparison_fails_like_the_scan(client, monkeypatch):
    rows = [{"id": i, "full": i} | ({"n": []} if i == 0 else {}) for i in range(40)]
    post(client, URL, {"upsert_rows": rows})
    expr = ["And", [["n", "Gt", 0], ["full", "Eq", 7]]]
    body = {"filters": expr, "rank_by": ["id", "asc"], "limit": 5}
    answers = []
    for enabled in "10":
        monkeypatch.setenv("REEF_INDEX", enabled)
        answer = client.post(f"{URL}/query", json=body)
        answers.append((answer.status_code, answer.json().get("error")))
    assert answers[0] == answers[1] == (400, "Incompatible values for Gt")


def test_random_queries_answer_as_the_scan_does(tmp_path):
    rng = random.Random(5)
    store = Store(tmp_path / "x.db")
    rows = [
        {"id": i, "full": i % 7, "n": i, "text": f"reef {i % 3}", "vector": [i, 1], "sparse": {"a": i}}
        | ({"t": rng.choice([[], None])} if rng.random() < 0.3 else {})
        for i in range(60)
    ]
    schema = {"text": {"type": "string", "full_text_search": True}}
    schema["sparse"] = {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}}
    body = {"schema": schema, "distance_metric": "euclidean_squared", "upsert_rows": rows}
    write(store, "ns", body)

    def query():
        op = rng.choice(["Lt", "Lte", "Gt", "Gte", "AnyLt", "AnyGte", "Eq", "NotEq", "In", "NotIn"])
        op = rng.choice([op, "Contains", "ContainsAny"])
        listed = op in ("In", "NotIn", "ContainsAny")
        operand = rng.choice([[], [None], [1]] if listed else [0, "a", None, [], [1], True])
        other = [rng.choice(["full", "n"]), rng.choice(["Eq", "Lt", "Gte"]), rng.randrange(8)]
        expr = rng.choice([["t", op, operand], ["Not", ["t", op, operand]]])
        expr = [rng.choice(["And", "Or"]), rng.sample([expr, other], 2)]
        if rng.random() < 0.7:
            return {"filters": expr, "rank_by": rng.choice(RANKINGS), "limit": 5}
        grouped = {"group_by": [rng.choice(["full", "t"])], "limit": 9} if rng.random() < 0.5 else {}
        return {"filters": expr, "aggregate_by": {"c": ["Count"]}, **grouped}

    outcomes = [*compared(store, [query() for _ in range(1500)])]
    assert any("Incompatible" in found for found in outcomes)
    assert any(found.startswith("{") for found in outcomes)


def test_they_count_towards_the_attributes_of_a_namespace(client):
    names = [{"id": row, **{f"a{row}_{number}": [] for number in range(600)}} for row in (1, 2)]
    typed = [{name: 1 if value == [] else value for name, value in row.items()} for row in names]
    refused = client.post("/v2/namespaces/typed", json={"upsert_rows": typed})
    assert refused.status_code == 400 and "at most 1024 attributes" in refused.text
    mixed = {"upsert_rows": [typed[0], names[1]]}
    for body in ({"upsert_rows": names}, mixed):
        refused = client.post(URL, json=body)
        assert refused.status_code == 400 and "at most 1024 attributes" in refused.text


def test_a_namespace_with_all_its_attributes_takes_known_names_only(client):
    full = {f"a{number}": [] for number in range(1023)}
    post(client, URL, {"upsert_rows": [{"id": 1, **full}]})
    post(client, URL, {"upsert_rows": [{"id": 2, **full}, {"id": 3, "new": None}]})
    post(client, URL, {"patch_rows": [{"id": 2, "a0": [1], "a1": 2}]})
    for value in ([], 1):
        refused = client.post(URL, json={"upsert_rows": [{"id": 4, "new": value}]})
        assert refused.status_code == 400 and "at most 1024 attributes" in refused.text
    post(client, URL, {"schema": {"a5": {"drop": True}}, "upsert_rows": [{"id": 4, "new": []}]})
    post(client, URL, {"deletes": [1, 2, 3, 4]})


def test_deleted_ones_do_not_slow_down_later_writes(client):
    post(client, URL, {"upsert_rows": [{"id": 0}]})
    for row in range(1, 301, 100):
        rows = [
            {"id": key, **{f"a{key}_{number}": [] for number in range(1000)}}
            for key in range(row, row + 100)
        ]
        client.post(URL, json={"upsert_rows": rows})
    post(client, URL, {"deletes": list(range(1, 301))})
    started = time.perf_counter()
    post(client, URL, {"upsert_rows": [{"id": 0}]})
    assert time.perf_counter() - started < 0.25
