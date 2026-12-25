"""Counts by more attributes than one SQLite statement can join are answered from the documents."""

import pytest

from reef import counts

ROWS = [
    {"id": number, "cat": f"c{number % 3}", "n": number % 5, "long": "x" * (300 if number == 7 else 3)}
    for number in range(400)
]


@pytest.fixture
def wide(client):
    schema = {"cat": "string", "n": "uint", "long": "string"}
    body = {"schema": schema, "upsert_rows": ROWS}
    assert client.post("/v2/namespaces/wide", json=body).status_code == 200
    return client


def check(client, monkeypatch, body):
    """Fail unless the index answers like the scan, and explain_query answers too."""
    found = client.post("/v2/namespaces/wide/query", json=body)
    assert found.status_code == 200, found.text
    explained = client.post("/v2/namespaces/wide/explain_query", json=body)
    assert explained.status_code == 200, explained.text
    monkeypatch.setenv("REEF_INDEX", "0")
    scanned = client.post("/v2/namespaces/wide/query", json=body).json()
    monkeypatch.delenv("REEF_INDEX")
    keys = "aggregations", "aggregation_groups"
    assert [found.json().get(key) for key in keys] == [scanned.get(key) for key in keys]


@pytest.mark.parametrize("filters", [None, ["n", "Eq", 1], ["id", "Lt", 9]])
@pytest.mark.parametrize("distinct", [0, 7])
@pytest.mark.parametrize("columns", [60, 61, 64, 65, 200])
def test_any_number_of_groups_is_counted(wide, monkeypatch, columns, distinct, filters):
    groups = [{f"g{i}": ("cat", "n")[i % 2]} for i in range(columns - distinct)]
    aggregates = {"c": ["Count"]} | {f"d{i}": ["CountDistinct", "n"] for i in range(distinct)}
    body = {"aggregate_by": aggregates, "group_by": groups, "limit": 100}
    statements = []
    count = counts._count_groups
    monkeypatch.setattr(counts, "_count_groups", lambda *args: statements.append(1) or count(*args))
    check(wide, monkeypatch, body | ({"filters": filters} if filters else {}))
    assert columns <= 60 or not statements
