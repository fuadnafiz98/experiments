"""A database keeps its body format through an early end, a load and a conversion."""

import io
import sqlite3
from contextlib import closing

import pytest
from conftest import API_KEY
from fastapi.testclient import TestClient

from reef import bodies, export, index, rewrite
from reef.api import create_app
from reef.store import Store

ROWS = [{"id": number, "vector": [number * 0.5, 1.0, 0.25, 0.75]} for number in range(1, 5)]
WRITE = {"upsert_rows": ROWS, "distance_metric": "cosine_distance"}


@pytest.fixture(autouse=True)
def unset(monkeypatch):
    monkeypatch.delenv(bodies.FORMAT_VARIABLE, raising=False)


def serve(path):
    return TestClient(create_app(path, API_KEY), headers={"Authorization": f"Bearer {API_KEY}"})


def in_binary(path, name):
    """Return, for each document of a namespace, whether it is stored in format 2."""
    with closing(sqlite3.connect(path)) as db:
        sql = "SELECT body FROM payloads JOIN docs USING(pid) WHERE name=?"
        return [bodies.is_binary(body) for (body,) in db.execute(sql, (name,))]


@pytest.mark.parametrize("place", [(bodies, "settled_format"), (index, "install"), (bodies, "install")])
def test_a_first_start_that_is_killed_leaves_a_new_database_new(tmp_path, monkeypatch, place):
    path = tmp_path / "reef.db"

    def killed(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(*place, killed)
        with pytest.raises(KeyboardInterrupt):
            create_app(path, API_KEY)
    with serve(path) as client:
        assert client.post("/v2/namespaces/a", json=WRITE).status_code == 200
    assert in_binary(path, "a") == [True] * 4


def test_a_load_keeps_the_format_of_the_database(tmp_path):
    path = tmp_path / "reef.db"
    with serve(path) as client:
        assert client.post("/v2/namespaces/a", json=WRITE).status_code == 200
    out = io.BytesIO()
    export.dump(Store(path, read_only=True), "a", out)
    export.load(Store(path), "b", io.BytesIO(out.getvalue()))
    assert in_binary(path, "a") == [True] * 4
    assert in_binary(path, "b") == [True] * 4


def test_a_conversion_to_format_2_holds_without_a_vector_to_convert(tmp_path, monkeypatch):
    path = tmp_path / "reef.db"
    with monkeypatch.context() as patch:
        patch.setenv(bodies.FORMAT_VARIABLE, "1")
        with serve(path) as client:
            client.post("/v2/namespaces/a", json={"upsert_rows": [{"id": 1, "text": "x"}]})
    assert rewrite.main(["--body-format", "2", "--db", str(path)]) == 0
    with serve(path) as client:
        assert client.post("/v2/namespaces/b", json=WRITE).status_code == 200
    assert in_binary(path, "b") == [True] * 4
