"""Formulas with filter and decay clauses under limit.per give the rows of the exhaustive scan."""

import random

import pytest

URL = "/v2/namespaces/docs"
LEAF = ["title", "BM25", "kelp"]
SCHEMA = {
    "id": "uint",
    "title": {"type": "string", "full_text_search": True},
    "kind": "string",
    "n": "int",
    "day": "datetime",
}
FORMULAS = [
    ["Max", [["n", "Gte", 1], LEAF]],
    ["Sum", [LEAF, ["Product", 2, ["kind", "Eq", "b"]]]],
    ["Sum", [LEAF, ["Decay", ["Dist", ["Attribute", "day"], "2024-01-20"], {"midpoint": "7d"}]]],
]


@pytest.mark.parametrize("rank_by", FORMULAS, ids=str)
def test_a_boosted_formula_with_a_limit_per_group_equals_the_scan(client, monkeypatch, rank_by):
    rng = random.Random(1)
    rows = [
        {
            "id": number,
            "title": rng.choice(["kelp", "coral kelp", "sand"]),
            "kind": rng.choice("abcd"),
            "n": rng.randrange(4),
            "day": f"2024-01-{rng.randrange(1, 29):02}",
        }
        for number in range(800)
    ]
    assert client.post(URL, json={"schema": SCHEMA, "upsert_rows": rows}).is_success
    limit = {"total": 10, "per": {"attributes": ["kind"], "limit": 1}}
    body = {"rank_by": rank_by, "limit": limit}
    found = client.post(f"{URL}/query", json=body).json()["rows"]
    monkeypatch.setenv("REEF_INDEX", "0")
    assert found == client.post(f"{URL}/query", json=body).json()["rows"]
