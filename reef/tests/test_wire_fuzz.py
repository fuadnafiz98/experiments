"""Mutate a corpus of valid JSON requests and surface every unhandled exception."""

import copy
import os
import random

from fastapi.testclient import TestClient

from reef.api import create_app

BASE = "/v2/namespaces/wire"
CORPUS = [
    (BASE + "/query", {"rank_by": ["text", "BM25", "reef"], "filters": ["n", "Gte", 1], "limit": 3}),
    (
        BASE + "/query",
        {"rank_by": ["vec", "ANN", [0, 1]], "include_attributes": True, "limit": {"total": 3}},
    ),
    (
        BASE + "/query",
        {
            "rank_by": ["id", "asc"],
            "compute_attributes": {"h": ["Highlight", "text", {"fragment_limit": 1}]},
            "top_k": 1,
        },
    ),
    (BASE + "/query", {"aggregate_by": {"count": ["Count"]}, "group_by": ["n"]}),
    (BASE + "/query", {"queries": [{"rank_by": ["id", "asc"], "limit": 1}], "rerank_by": ["RRF"]}),
    (
        BASE,
        {
            "upsert_rows": [{"id": 2, "text": "reef", "n": 1, "vec": [0, 1]}],
            "schema": {"text": {"type": "string", "full_text_search": True}},
        },
    ),
    (BASE, {"patch_by_filter": {"filters": ["n", "Eq", 1], "patch": {"n": 2}}}),
    (BASE, {"deletes": [2], "delete_condition": ["n", "Lt", 3]}),
    (BASE, {"upsert_columns": {"id": [2], "text": ["fox"], "vec": [[0, 1]]}}),
    ("/v1/namespaces/wire/query", {"vector": [0, 1], "include_attributes": ["text"], "top_k": 2}),
    ("/v1/namespaces/wire", {"upserts": [{"id": 2, "vector": [0, 1]}]}),
]
VALUES = [None, True, False, {}, [], [{}], 1, -1, 2**80, 1.25, "", "id", "?", "\u0000"]


def mutate(rng, body):
    body = copy.deepcopy(body)
    obj = body
    while True:
        key = rng.choice(list(obj) if isinstance(obj, dict) else range(len(obj)))
        if not isinstance(obj[key], (list, dict)) or not obj[key] or rng.random() < 0.45:
            obj[key] = rng.choice(VALUES)
            return body
        obj = obj[key]


def test_wire_mutations(tmp_path):
    seed = int(os.environ.get("REEF_WIRE_SEED", "82"))
    rng = random.Random(seed)
    with TestClient(
        create_app(tmp_path / "wire.db", "test"), headers={"Authorization": "Bearer test"}
    ) as c:
        initial = {
            "schema": {"text": {"type": "string", "full_text_search": True}, "vec": "[2]f32"},
            "distance_metric": "cosine_distance",
            "upsert_rows": [{"id": 1, "vec": [1, 0], "text": "reef", "n": 1}],
        }
        assert c.post(BASE, json=initial).is_success
        for index in range(int(os.getenv("REEF_WIRE_STEPS", "240"))):
            path, template = rng.choice(CORPUS)
            body = mutate(rng, template)
            try:
                response = c.post(path, json=body)
                assert response.status_code in (200, 400, 404, 422), response.text
            except Exception as exc:
                exc.add_note(f"{seed=} {index=} {path=} {body=}")
                raise
