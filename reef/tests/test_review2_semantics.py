"""Regression tests for the second review's query-semantics and security findings."""

import pytest
from fastapi.testclient import TestClient

from reef.api import create_app
from reef.query import query
from reef.ranking import rank

KEY = "review2-key"


@pytest.fixture
def client(tmp_path):
    """An admin client on a fresh database."""
    app = create_app(tmp_path / "review2.db", KEY)
    with TestClient(app, headers={"Authorization": f"Bearer {KEY}"}) as test_client:
        yield test_client

INT_ROWS = [{"id": 0, "i": 10, "u": 10}, {"id": 1, "i": 7, "u": 7}]
INT_SCHEMA = {"i": "int", "u": "uint"}


def _aggregate(rows, schema, expr):
    """Run one aggregate expression and return its value."""
    return query(rows, {"aggregate_by": {"s": expr}}, schema, None)["aggregations"]["s"]


@pytest.mark.parametrize(
    "expr",
    [
        ["Mul", "i", 0.5],
        ["Mul", 0.5, "i"],
        ["Div", "i", 0.4],
        ["Add", "i", 1.5],
        ["Mul", "u", 2.5],
        ["Mul", "i", float("inf")],
    ],
)
def test_fractional_literal_with_integer_operand_is_rejected(expr):
    with pytest.raises(ValueError, match="fractional literal"):
        _aggregate(INT_ROWS, INT_SCHEMA, ["Distinct", expr])


def test_integral_float_literal_and_cast_still_work():
    assert _aggregate(INT_ROWS, INT_SCHEMA, ["Distinct", ["Mul", "i", 2.0]]) == [14, 20]
    halved = ["Distinct", ["Mul", ["Cast", "float", "i"], 0.5]]
    assert _aggregate(INT_ROWS, INT_SCHEMA, halved) == [3.5, 5.0]


@pytest.mark.parametrize(
    ("kind", "value"), [("int", 2**63 - 1), ("int", -(2**63)), ("uint", 2**64 - 1)]
)
def test_integer_sum_is_range_checked(kind, value):
    schema = {"n": kind}
    assert _aggregate([{"id": 0, "n": value}], schema, ["Sum", "n"]) == value
    rows = [{"id": key, "n": value} for key in range(3)]
    with pytest.raises(ValueError, match=f"64-bit {kind}"):
        _aggregate(rows, schema, ["Sum", "n"])
    grouped = {"aggregate_by": {"s": ["Sum", "n"]}, "group_by": ["n"]}
    with pytest.raises(ValueError, match=f"64-bit {kind}"):
        query(rows, grouped, schema, None)


SIGNED_ROWS = [
    {"id": 0, "n": -2, "txt": "coral"},
    {"id": 1, "n": 3, "txt": "kelp"},
    {"id": 2, "n": 1, "txt": "coral coral"},
]
SIGNED_SCHEMA = {"n": "int", "txt": {"type": "string", "full_text_search": True}}


def test_max_protects_signed_attribute_without_a_literal():
    attribute = ["Attribute", "n"]
    assert [row["id"] for row, _ in rank(SIGNED_ROWS, ["Max", [attribute]], SIGNED_SCHEMA, None)] == [
        1,
        2,
    ]
    mixed = ["Max", [attribute, ["txt", "BM25", "coral"]]]
    ranked = rank(SIGNED_ROWS, mixed, SIGNED_SCHEMA, None)
    assert {row["id"] for row, _ in ranked} == {0, 1, 2}
    assert all(score > 0 for _, score in ranked)
    nested = ["Sum", [["txt", "BM25", "coral"], ["Max", [attribute]]]]
    assert all(score >= 0 for _, score in rank(SIGNED_ROWS, nested, SIGNED_SCHEMA, None))
    with pytest.raises(ValueError, match="protected signed"):
        rank(SIGNED_ROWS, ["Sum", [attribute]], SIGNED_SCHEMA, None)


def _knn_multi_query(count):
    """Build a multi-query of ``count`` filtered kNN subqueries."""
    subquery = {"rank_by": ["v", "kNN", [1.0, 0.0]], "filters": ["id", "Gte", 0], "top_k": 1}
    return {"queries": [subquery] * count}


def test_multi_query_with_nine_to_sixteen_knn_subqueries_is_admitted(client):
    ns = "/v2/namespaces/knn"
    assert client.post(ns, json={"upsert_rows": [{"id": 1, "v": [1.0, 0.0]}]}).status_code == 200
    for count in (9, 16):
        response = client.post(ns + "/query", json=_knn_multi_query(count))
        assert response.status_code == 200, response.text
        assert len(response.json()["results"]) == count
    response = client.post(ns + "/query", json=_knn_multi_query(17))
    assert response.status_code == 400
    assert "sixteen" in response.json()["error"]
