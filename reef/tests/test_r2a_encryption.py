"""An unchanged encryption setting may be sent again; it never changes or weakens the encryption."""

import base64
import json

import pytest
from conftest import API_KEY
from fastapi.testclient import TestClient

from reef.api import create_app
from reef.layout import read_layout
from reef.store import Store

REFUSAL = "Cannot change the {} of an existing namespace"
DEFAULT = {"mode": "default"}
SECRET = "only for the holder of the key"


def customer(name):
    return {"mode": "customer-managed", "key_name": name}


def key(number):
    return base64.b64encode(bytes([number]) * 32).decode()


@pytest.fixture
def serve(tmp_path, monkeypatch):
    """Start a server on the same database with the given {name: key number}."""
    clients = []

    def start(**keys):
        path = tmp_path / "keys.json"
        path.write_text(json.dumps({name: key(number) for name, number in keys.items()}))
        monkeypatch.setenv("REEF_KEYS_FILE", str(path))
        client = TestClient(
            create_app(tmp_path / "test.db", API_KEY), headers={"Authorization": f"Bearer {API_KEY}"}
        )
        clients.append(client)
        return client

    yield start
    for client in clients:
        client.close()


def write(client, body, name="n"):
    return client.post(f"/v2/namespaces/{name}", json=body)


def stored(folder, name="n"):
    """The layout record and all stored bodies of a namespace."""
    with Store(folder / "test.db").transaction() as db:
        sql = "SELECT key,body FROM docs JOIN payloads USING(pid) WHERE name=? ORDER BY key"
        return read_layout(db, name), db.execute(sql, (name,)).fetchall()


@pytest.mark.parametrize("encryption", [customer("a"), DEFAULT], ids=["customer", "default"])
def test_the_same_encryption_may_be_sent_with_every_write(serve, tmp_path, encryption):
    client = serve(a=1)
    body = {"upsert_rows": [{"id": 0, "t": SECRET}], "encryption": encryption}
    assert write(client, body).status_code == 200
    layout, _ = stored(tmp_path)
    for change in (
        {"upsert_rows": [{"id": 1, "t": SECRET, "n": 1}]},
        {"patch_rows": [{"id": 1, "n": 5}]},
        {"patch_by_filter": {"filters": ["n", "Eq", 5], "patch": {"n": 6}}},
        {"delete_by_filter": ["n", "Eq", 7]},
        {"deletes": [0]},
        {"schema": {"b": "int"}},
        {"create_namespace": True},
        {},
    ):
        response = write(client, {**change, "encryption": encryption})
        assert response.status_code == 200, response.text
    after, documents = stored(tmp_path)
    assert after == layout and len(documents) == 1
    assert (SECRET.encode() in documents[0][1]) == (encryption == DEFAULT)
    assert client.get("/v2/namespaces/n/metadata").json()["encryption"] == encryption


def test_an_unset_encryption_may_be_named_as_the_default(serve):
    client = serve(a=1)
    assert write(client, {"upsert_rows": [{"id": 1}]}).status_code == 200
    assert write(client, {"upsert_rows": [{"id": 2}], "encryption": DEFAULT}).status_code == 200


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (customer("a"), DEFAULT),
        (customer("a"), customer("b")),
        (customer("a"), customer("unknown")),
        (customer("a"), customer("a") | {"encryption_context": {"team": "x"}}),
        (customer("a"), {"mode": "customer-managed"}),
        (customer("a"), {"key_name": "a"}),
        (customer("a"), {}),
        (customer("a"), None),
        (customer("a"), "a"),
        (DEFAULT, customer("a")),
        (DEFAULT, DEFAULT | {"key_name": "a"}),
        (DEFAULT, None),
    ],
)
def test_another_encryption_is_refused_and_changes_nothing(serve, tmp_path, first, second):
    client = serve(a=1, b=1)
    body = {"upsert_rows": [{"id": 1, "t": SECRET}], "encryption": first}
    assert write(client, body).status_code == 200
    before = stored(tmp_path)
    response = write(client, {"upsert_rows": [{"id": 1, "t": "new"}], "encryption": second})
    assert response.status_code == 400 and REFUSAL.format("encryption") in response.text
    assert stored(tmp_path) == before


@pytest.mark.parametrize("keys", [{"a": 2}, {"b": 1}], ids=["wrong", "missing"])
def test_the_same_key_name_needs_the_right_key(serve, tmp_path, keys):
    first = serve(a=1)
    body = {"upsert_rows": [{"id": 1, "t": SECRET}], "encryption": customer("a")}
    assert write(first, body).status_code == 200
    before = stored(tmp_path)
    client = serve(**keys)
    for change in ({"upsert_rows": [{"id": 1, "t": "new"}]}, {"schema": {"b": "int"}}, {}):
        response = write(client, {**change, "encryption": customer("a")})
        assert response.status_code == 503, response.text
    assert stored(tmp_path) == before


def test_the_same_encryption_does_not_excuse_another_sharding(serve):
    client = serve(a=1)
    body = {"upsert_rows": [{"id": 1}], "encryption": customer("a"), "sharding": {"num_shards": 3}}
    assert write(client, body).status_code == 200
    assert write(client, body).status_code == 200
    response = write(client, body | {"sharding": {"num_shards": 4}})
    assert response.status_code == 400 and REFUSAL.format("sharding") in response.text


def test_text_is_embedded_before_the_write_lock_when_the_encryption_is_repeated(tmp_path):
    store = Store(tmp_path / "test.db")
    schema = {"text": {"type": "string", "embed": "local/hash-v1"}}
    body = {"upsert_rows": [{"id": 1, "text": "x"}], "encryption": DEFAULT}
    store.submit("n", {"schema": schema, **body})
    with store.transaction() as db:
        assert store.prepare(db, "n", body) is not None
        assert store.prepare(db, "n", body | {"encryption": customer("a")}) is None
    store.submit("n", body)
