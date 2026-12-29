"""Highlights of one chosen document read that document only, though they are accounted as a scan.

The billing and the examined count stay those of a scan by the accounting rule of
docs/IMPROVEMENT-PLAN.md, so only the plan tells whether a query scanned.
"""

import pytest
from fastapi.testclient import TestClient

from reef.api import create_app
from reef.source import IndexedSource
from reef.store import Store

DOCS = 60
URL = "/v2/namespaces/docs"
CORAL = ["text", "BM25", "coral"]
ONE = ["And", [["id", "In", [4]], ["channel", "In", ["a"]]]]
MARK = {"mark": ["Highlight", "text", {"rank_fragments_by": CORAL}]}
ANSWERS = [(["id", "asc"], "candidates"), (CORAL, "bm25-filtered")]


@pytest.fixture
def client(tmp_path):
    schema = {"text": {"type": "string", "full_text_search": True}, "channel": "string"}
    rows = [{"id": i, "text": f"Red coral {i}. The end.", "channel": "ab"[i % 2]} for i in range(DOCS)]
    headers = {"authorization": "Bearer key"}
    with TestClient(create_app(tmp_path / "reef.db", "key"), headers=headers) as client:
        assert client.post(URL, json={"schema": schema, "upsert_rows": rows}).is_success
        yield client


@pytest.fixture
def read(monkeypatch):
    """Collect the documents decoded so far: by key, or by a scan of the namespace."""
    decoded = []
    decode, scan = IndexedSource._decode, Store.scan

    def spy_decode(*args):
        row = decode(*args)
        decoded.append(row["id"])
        return row

    def spy_scan(*args):
        for row, size in scan(*args):
            decoded.append(row["id"])
            yield row, size

    monkeypatch.setattr(IndexedSource, "_decode", spy_decode)
    monkeypatch.setattr(Store, "scan", spy_scan)
    return decoded


@pytest.mark.parametrize("rank_by, path", ANSWERS)
def test_highlighting_one_document_decodes_one(client, read, monkeypatch, rank_by, path):
    body = {"rank_by": rank_by, "filters": ONE, "limit": 1, "compute_attributes": MARK}

    def ask(index):
        monkeypatch.setenv("REEF_INDEX", index)
        read.clear()
        response = client.post(f"{URL}/query", json=body)
        assert response.status_code == 200, response.text
        answer = response.json()
        count = answer["performance"]["exhaustive_search_count"]
        return response.headers["x-reef-plan"], (answer["rows"], answer["billing"], count), [*read]

    plan, answer, decoded = ask("1")
    assert (plan, decoded) == (path, [4])
    assert [fragment["text"].strip() for fragment in answer[0][0]["mark"]] == ["Red coral 4."]

    plan, scanned, decoded = ask("0")
    assert (plan, sorted(decoded)) == ("scan", list(range(DOCS)))
    assert answer == scanned
    assert answer[2] == DOCS


@pytest.mark.parametrize("operator", ["Sum", "Max"])
def test_words_of_a_ranked_document_without_the_highlighted_text(client, operator):
    schema = {name: {"type": "string", "full_text_search": True} for name in ("title", "body")}
    rows = [{"id": 1, "title": "cafe", "body": "C word"}, {"id": 2, "title": "cafe"}]
    url = URL.replace("docs", "partly")
    assert client.post(url, json={"schema": schema, "upsert_rows": rows}).is_success
    rank_by = [operator, [["body", "BM25", "C"], ["title", "BM25", "cafe"]]]
    mark = {"mark": ["Highlight", "body", {"fragment_by": "word"}]}
    body = {"rank_by": rank_by, "limit": 2, "compute_attributes": mark}
    response = client.post(url + "/query", json=body)
    assert response.status_code == 200, response.text
    assert [(row["id"], bool(row["mark"])) for row in response.json()["rows"]] == [(1, True), (2, False)]
