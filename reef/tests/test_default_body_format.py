"""A new database keeps vectors in binary by default, and an existing one keeps the format it has."""

import pytest
from conftest import API_KEY, open_store, verified, write
from fastapi.testclient import TestClient

from reef import bodies, rewrite
from reef.api import create_app
from reef.store import Store

PATH = "/v2/namespaces/docs"
ROWS = [{"id": number, "vector": [number + 0.5, 1.0, -2.0]} for number in range(1, 6)]
WRITE = {"distance_metric": "euclidean_squared", "upsert_rows": ROWS}
SEARCH = {"rank_by": ["vector", "ANN", [2.5, 1.0, -2.0]], "limit": 5, "include_attributes": True}


@pytest.fixture(autouse=True)
def unset(monkeypatch):
    monkeypatch.delenv(bodies.FORMAT_VARIABLE, raising=False)


def write_and_search(path, body=WRITE):
    """Start a server, send a write if there is one, and return the rows of a search."""
    app = create_app(path, API_KEY)
    with TestClient(app, headers={"Authorization": f"Bearer {API_KEY}"}) as client:
        if body is not None:
            assert client.post(PATH, json=body).status_code == 200
        found = client.post(PATH + "/query", json=SEARCH).json().get("rows")
        client.app.state.startup.worker.wait_idle(30)
    return found


def stored(path):
    """Return ({format: documents}, whether the database is marked) of a consistent database."""
    store = Store(path, read_only=True)
    with store.transaction() as db:
        found = db.execute("SELECT size IS NOT NULL,count(*) FROM payloads GROUP BY 1").fetchall()
        marked = bodies.marked(db)
        names = [name for (name,) in db.execute("SELECT name FROM namespaces")]
    assert all(verified(store, name) == [] for name in names)
    return {2 if binary else 1: count for binary, count in found}, marked


def more(first):
    """Return a write of five other documents."""
    return {"upsert_rows": [row | {"id": row["id"] + first} for row in ROWS]}


def test_a_new_database_gets_format_2(tmp_path):
    path = tmp_path / "new.db"
    assert [row["id"] for row in write_and_search(path)][:1] == [2]
    assert stored(path) == ({2: 5}, True)


def test_a_new_database_gets_format_1_if_the_setting_says_so_and_keeps_it(tmp_path, monkeypatch):
    path = tmp_path / "text.db"
    monkeypatch.setenv(bodies.FORMAT_VARIABLE, "1")
    answer = write_and_search(path)
    monkeypatch.delenv(bodies.FORMAT_VARIABLE)
    assert write_and_search(path, None) == answer
    write_and_search(path, more(10))
    assert stored(path) == ({1: 10}, False)


def test_an_existing_database_keeps_format_1(tmp_path):
    path = tmp_path / "old.db"
    store = open_store(path, bodies.JSON_FORMAT)
    write(store, "docs", WRITE)
    write_and_search(path, more(10))
    assert stored(path) == ({1: 10}, False)


def test_an_existing_database_without_documents_keeps_format_1(tmp_path):
    path = tmp_path / "empty.db"
    open_store(path, bodies.JSON_FORMAT)
    write_and_search(path)
    assert stored(path) == ({1: 5}, False)


def test_a_new_database_keeps_format_2_when_it_starts_again_before_its_first_document(tmp_path):
    path = tmp_path / "idle.db"
    write_and_search(path, None)
    write_and_search(path)
    assert stored(path) == ({2: 5}, True)


def test_a_database_converted_to_format_1_stays_in_it(tmp_path):
    path = tmp_path / "back.db"
    answer = write_and_search(path)
    assert rewrite.main(["--body-format", "1", "--db", str(path)]) == 0
    assert write_and_search(path, None) == answer
    write_and_search(path, more(10))
    assert stored(path) == ({1: 10}, False)


def test_a_database_converted_to_format_2_stays_in_it(tmp_path, monkeypatch):
    path = tmp_path / "forth.db"
    monkeypatch.setenv(bodies.FORMAT_VARIABLE, "1")
    write_and_search(path)
    monkeypatch.delenv(bodies.FORMAT_VARIABLE)
    assert rewrite.main(["--body-format", "2", "--db", str(path)]) == 0
    write_and_search(path, more(10))
    assert stored(path) == ({2: 10}, True)


@pytest.mark.parametrize("value", ["3", "0", "text"])
def test_a_wrong_setting_stops_the_start(tmp_path, monkeypatch, value):
    monkeypatch.setenv(bodies.FORMAT_VARIABLE, value)
    with pytest.raises(ValueError, match="REEF_BODY_FORMAT must be"):
        create_app(tmp_path / "wrong.db", API_KEY)
