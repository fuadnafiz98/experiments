"""Check the indexed BM25 page against the streaming path and the exhaustive scan over HTTP."""

import pytest

from reef import index, text_index

TOP = {7, 14, 21, 28}
QUERIES = [
    {"rank_by": ["text", "BM25", "coral"], "top_k": 3},
    {"rank_by": ["text", "BM25", "coral"], "top_k": 6},
    {"rank_by": ["text", "BM25", "coral"], "top_k": 5, "offset": 11},
    {"rank_by": ["text", "BM25", "coral"], "limit": 2, "offset": 21},
    {"rank_by": ["text", "BM25", "coral"], "top_k": 4, "offset": 40},
]
PATHS = {name: getattr(text_index, name) for name in ("bm25_page", "_stream")}


def page(client, monkeypatch, body, path, budget=None):
    """Return the rows of one query, asserting which indexed path selected the page."""
    used = []
    for name, original in PATHS.items():

        def spy(*args, original=original, name=name):
            used.append(name)
            return original(*args)

        monkeypatch.setattr(text_index, name, spy)
    monkeypatch.setenv("REEF_INDEX", "0" if path is None else "1")
    with monkeypatch.context() as patch:
        if budget is not None:
            patch.setattr(index.settings, "posting_budget", budget)
        response = client.post("/v2/namespaces/docs/query", json=body)
    assert response.status_code == 200, response.text
    assert used == ([] if path is None else [path]), body
    return response.json()["rows"]


@pytest.mark.parametrize("id_kind", ["uint", "string"])
def test_bm25_page_cuts_ties_in_typed_id_order(client, monkeypatch, id_kind):
    make_id = int if id_kind == "uint" else str
    rows = [
        {"id": make_id(key), "text": "coral coral" if key in TOP else "coral" if key < 25 else "kelp"}
        for key in range(1, 31)
    ]
    schema = {"id": id_kind, "text": {"type": "string", "full_text_search": True}}
    body = {"schema": schema, "upsert_rows": list(reversed(rows))}
    assert client.post("/v2/namespaces/docs", json=body).is_success
    ranked = sorted(map(make_id, TOP)) + sorted(make_id(key) for key in range(1, 25) if key not in TOP)
    if id_kind == "uint":
        assert ranked[4:7] == [1, 2, 3]
    else:
        assert ranked[4:7] == ["1", "10", "11"]
    for body in QUERIES:
        offset = body.get("offset", 0)
        size = body.get("top_k", body.get("limit"))
        indexed = page(client, monkeypatch, body, "bm25_page")
        assert [row["id"] for row in indexed] == ranked[offset : offset + size], body
        assert indexed == page(client, monkeypatch, body, "_stream", budget=2)
        assert indexed == page(client, monkeypatch, body, None)
