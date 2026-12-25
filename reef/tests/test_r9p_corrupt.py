"""What a query answers when a stored document is damaged, for valid and invalid requests.

These tests pin down behaviour rather than prescribe it. A request is checked as far as possible
before documents are read, so an invalid one is rejected (400) even when reading would have failed.
"""

import base64
import json

import pytest
from fastapi.testclient import TestClient

from reef.api import create_app

SCHEMA = {
    "id": "uint",
    "cat": "string",
    "nums": "[]int",
    "text": {"type": "string", "full_text_search": True},
    "vec": {"type": "[2]f32", "ann": True},
}
# Document 8 ranks first for "coral", document 1 last; document 3 is the damaged one.
ROWS = [
    {"id": i, "cat": "ab"[i % 2], "nums": [1, i], "text": "coral " * i, "vec": [i, 1]}
    for i in range(1, 9)
]
DAMAGED = "3"
SEALED = {"encryption": {"mode": "customer-managed", "key_name": "local"}}
LAYOUTS = {"plain": {}, "pinned": {}, "sealed": SEALED, "sealed-pinned": SEALED}
ORDER = {"rank_by": ["id", "asc"], "limit": 3}
BM25 = {"rank_by": ["text", "BM25", "coral"], "limit": 2}
ANN = {"rank_by": ["vec", "ANN", [1, 0]], "limit": 8}
WRONG_DIMENSION = ORDER | {"rank_by": ["vec", "ANN", [1]]}
VALID = [
    ORDER,
    ORDER | {"filters": ["cat", "Eq", "b"]},
    BM25 | {"limit": 8, "include_attributes": ["cat"]},
    ANN | {"include_attributes": ["cat"]},
    {"aggregate_by": {"n": ["Count"]}, "filters": ["text", "ContainsTokenSequence", "coral"]},
]
UNFAILING = ["cat", "Eq", "b"]
MAY_FAIL = ["nums", "Lt", [9, None]]
LIMIT = "limit must be an integer from 1 to 10000"
# (request, error) of queries rejected without reading documents.
INVALID = [
    (ORDER | {"limit": -1}, LIMIT),
    (ORDER | {"limit": -1, "filters": UNFAILING}, LIMIT),
    (ORDER | {"rank_by": ["nope", "asc"]}, "Unknown attribute 'nope'"),
    (ORDER | {"include_attributes": ["nope"], "filters": UNFAILING}, "Unknown attribute 'nope'"),
    (ORDER | {"filters": ["cat", "Bogus", 1]}, "Unknown operator: Bogus"),
    (
        {"aggregate_by": {"n": ["Sum", "cat"]}, "filters": UNFAILING},
        "Sum requires a numeric scalar attribute",
    ),
    (WRONG_DIMENSION, "query vector dimension does not match schema"),
    (WRONG_DIMENSION | {"filters": UNFAILING}, "query vector dimension does not match schema"),
]
# Invalid too, but a document could make the filter fail, which is reported first: so is the damage.
FOUND_LATE = [
    ORDER | {"limit": -1, "filters": MAY_FAIL},
    WRONG_DIMENSION | {"filters": MAY_FAIL},
]


@pytest.fixture
def app(tmp_path, monkeypatch):
    """A client over one namespace per layout, each with one truncated stored document."""
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"local": base64.b64encode(bytes(32)).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    headers = {"Authorization": "Bearer local"}
    with TestClient(create_app(tmp_path / "x.db", "local"), headers=headers) as client:
        for name, layout in LAYOUTS.items():
            body = {"schema": SCHEMA, "distance_metric": "cosine_distance", "upsert_rows": ROWS}
            assert client.post(f"/v2/namespaces/{name}", json=body | layout).is_success
            damage(client, name, lambda body: body[: len(body) // 2])
        yield client


def damage(client, name, change):
    """Replace the stored bytes of one document behind the index's back."""
    with client.app.state.startup.store.transaction(write=True) as db:
        where = "SELECT pid FROM docs WHERE name=? AND key=?"
        (body,) = db.execute(
            f"SELECT body FROM payloads WHERE pid=({where})", (name, DAMAGED)
        ).fetchone()
        db.execute(f"UPDATE payloads SET body=? WHERE pid=({where})", (change(body), name, DAMAGED))


def ask(client, name, body):
    """(status, error text or rows) of a query that finds no loaded snapshot."""
    if name.endswith("pinned"):
        change = {"pinning": {"replicas": 1}}
        assert client.patch(f"/v1/namespaces/{name}/metadata", json=change).is_success
    response = client.post(f"/v2/namespaces/{name}/query", json=body)
    return response.status_code, response.json().get("error", response.json().get("rows"))


def assert_damage_reported(name, answer):
    """An encrypted document fails authentication (503); a plain one fails to parse (400)."""
    status, error = answer
    if name.startswith("sealed"):
        assert (status, error) == (503, "Document authentication failed")
    else:
        assert status == 400 and "delimiter" in error


@pytest.mark.parametrize("enabled", ["0", "1"])
@pytest.mark.parametrize("name", LAYOUTS)
def test_requests_that_read_the_damaged_document_report_it(app, monkeypatch, name, enabled):
    monkeypatch.setenv("REEF_INDEX", enabled)
    for body in VALID + FOUND_LATE:
        assert_damage_reported(name, ask(app, name, body))


@pytest.mark.parametrize("enabled", ["0", "1"])
@pytest.mark.parametrize("name", LAYOUTS)
def test_invalid_requests_are_rejected_before_the_damage_is_found(app, monkeypatch, name, enabled):
    monkeypatch.setenv("REEF_INDEX", enabled)
    for body, error in INVALID:
        assert ask(app, name, body) == (422 if "operator" in error else 400, error), body
    legacy = app.post(f"/v1/namespaces/{name}/query", json={"top_k": -1})
    assert (legacy.status_code, legacy.json()["error"]) == (400, LIMIT)


def test_a_flipped_bit_fails_authentication(app):
    damage(app, "sealed", lambda body: body[:-1] + bytes([body[-1] ^ 1]))
    assert ask(app, "sealed", ORDER) == (503, "Document authentication failed")
    assert ask(app, "sealed", ORDER | {"limit": -1}) == (400, LIMIT)


@pytest.mark.parametrize("name", ["sealed", "sealed-pinned"])
def test_a_missing_key_beats_an_invalid_request(app, monkeypatch, name):
    monkeypatch.setattr(app.app.state.startup.store, "keys", {})
    for body in (ORDER, ORDER | {"limit": -1}, ORDER | {"limit": -1, "filters": UNFAILING}):
        assert ask(app, name, body) == (503, "Namespace key unavailable")


def test_only_queries_that_read_the_damaged_document_notice_it(app, monkeypatch):
    # An index answers without the documents outside the page, and a page of ids without any; the
    # reference reads every one.
    beyond = [
        BM25,
        BM25 | {"offset": 6},
        {"aggregate_by": {"n": ["Count"]}},
        {"aggregate_by": {"n": ["Count"]}, "filters": ["text", "ContainsAllTokens", "coral"]},
    ]
    ids_only = [(BM25 | {"limit": 8}, 8), (BM25 | {"offset": 5}, 2), (ANN, 8)]
    for body, count in ids_only:
        for name in ("plain", "pinned"):
            status, rows = ask(app, name, body)
            assert status == 200, body
            assert len(rows) == count and int(DAMAGED) in [row["id"] for row in rows]
    beyond += [body for body, _ in ids_only]
    for body in beyond:
        assert ask(app, "plain", body)[0] == 200, body
        assert_damage_reported("sealed", ask(app, "sealed", body))
    with_attribute = BM25 | {"offset": 5, "include_attributes": ["cat"]}
    assert_damage_reported("plain", ask(app, "plain", with_attribute))
    monkeypatch.setenv("REEF_INDEX", "0")
    for body in beyond:
        assert_damage_reported("plain", ask(app, "plain", body))
