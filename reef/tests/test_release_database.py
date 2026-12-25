"""A database that release 08db7a8 wrote is read, changed and converted without a different answer.

scripts/make_release_database.py wrote both files in tests/data with the release's own code.
"""

import base64
import gzip
import json
from pathlib import Path

import pytest
from conftest import API_KEY, settle, verified
from fastapi.testclient import TestClient

from reef import rewrite
from reef.api import create_app
from reef.store import Store

DATA = Path(__file__).parent / "data"
# What a later release may do better, or a scan otherwise.
VOLATILE = "billing", "performance"
NAMES = "main", "branch", "sealed"


def read(suffix):
    return gzip.decompress((DATA / f"release-08db7a8.{suffix}.gz").read_bytes())


def settled(answer):
    """An answer without its costs and times."""
    if isinstance(answer, dict):
        return {name: settled(value) for name, value in answer.items() if name not in VOLATILE}
    return [settled(value) for value in answer] if isinstance(answer, list) else answer


@pytest.fixture
def path(tmp_path, monkeypatch):
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(b"k" * 32).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    target = tmp_path / "release.db"
    target.write_bytes(read("db"))
    return target


def compare(client):
    for name, body, expected in json.loads(read("json")):
        response = client.post(f"/v2/namespaces/{name}/query", json=body)
        assert response.status_code == 200, (name, body, response.text)
        assert settled(response.json()) == expected, (name, body)


def assert_consistent(store):
    assert [verified(store, name) for name in NAMES] == [[], [], []]


def test_a_read_only_open_reads_it_and_changes_nothing(path):
    before = path.read_bytes()
    store = Store(path, read_only=True)
    first = json.loads(read("json"))[0]
    assert (first[0], first[1]["rank_by"]) == ("main", ["id", "asc"])
    keys = [row["id"] for row in first[2]["rows"]]
    assert sorted(row["id"] for row in store.snapshot("main")[1]) == keys
    assert path.read_bytes() == before


@pytest.mark.parametrize("scan", [False, True])
def test_every_answer_is_the_releases(path, monkeypatch, scan):
    if scan:
        monkeypatch.setenv("REEF_INDEX", "0")
    with TestClient(create_app(path, API_KEY), headers={"Authorization": f"Bearer {API_KEY}"}) as client:
        compare(client)
        settle(client)
        compare(client)
        store = client.app.state.startup.store
        if not scan:
            assert_consistent(store)


def test_it_can_be_written_and_converted_both_ways(path):
    with TestClient(create_app(path, API_KEY), headers={"Authorization": f"Bearer {API_KEY}"}) as client:
        store = client.app.state.startup.store
        settle(client)
        for body_format in (2, 1):
            assert rewrite.rewrite(store, body_format).converted
            compare(client)
            assert_consistent(store)
        assert rewrite.rewrite(store, 2).converted
        # Replacing and deleting documents of format 2 needs the triggers that this release rewrote.
        row = {"id": 900, "text": "written by a later release", "vec": [1, 0, 0, 0]}
        row |= {"half": [1, 0, 0], "small": [1, 1], "multi": [[1, 0]]}
        body = {"upsert_rows": [row, row | {"id": 5}], "deletes": [6], "patch_rows": [{"id": 7, "n": 1}]}
        for name in NAMES:
            assert client.post(f"/v2/namespaces/{name}", json=body).status_code == 200
            found = {"rank_by": ["text", "BM25", "later release"], "limit": 3}
            answer = client.post(f"/v2/namespaces/{name}/query", json=found).json()
            assert sorted(hit["id"] for hit in answer["rows"]) == [5, 900]
        settle(client)
        assert_consistent(store)
