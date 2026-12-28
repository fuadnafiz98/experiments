"""An attribute with nothing but empty arrays exists, although it has no type yet."""

import sqlite3

import pytest

from reef import config
from reef.store import Store


@pytest.fixture(params=["indexed", "unindexed", "pinned"])
def served(request, client, monkeypatch):
    """A client of a namespace whose documents have a `t` of [], null or nothing."""
    monkeypatch.setenv("REEF_INDEX", "0" if request.param == "unindexed" else "1")
    rows = [{"id": 1, "t": []}, {"id": 2, "t": None}, {"id": 3}]
    write(client, "bare", rows)
    rows = [row | {"n": row["id"], "text": "reef", "vector": [row["id"], 1]} for row in rows]
    schema = {"text": {"type": "string", "full_text_search": True}}
    write(client, "n", rows, schema=schema, distance_metric="cosine_distance")
    if request.param == "pinned":
        for name in ("n", "bare"):
            body = {"pinning": {"replicas": 1}}
            assert client.patch(f"/v1/namespaces/{name}/metadata", json=body).status_code == 200
    return client


def write(client, name, rows, **body):
    response = client.post(f"/v2/namespaces/{name}", json={"upsert_rows": rows, **body})
    assert response.status_code == 200, response.text


def query(client, name="n", **body):
    body = {"rank_by": ["id", "asc"], "limit": 10, **body}
    return client.post(f"/v2/namespaces/{name}/query", json=body)


RANKINGS = (["id", "asc"], ["n", "asc"], ["text", "BM25", "reef"], ["vector", "ANN", [1, 1]])


@pytest.mark.parametrize("rank_by", RANKINGS, ids=str)
@pytest.mark.parametrize("names", [["t"], ["t", "n"], True])
def test_it_may_be_included(served, rank_by, names):
    response = query(served, rank_by=rank_by, include_attributes=names)
    assert response.status_code == 200, response.text
    rows = {row["id"]: row for row in response.json()["rows"]}
    assert {key: row.get("t") for key, row in rows.items()} == {1: [], 2: None, 3: None}
    assert all(("n" in row) == (names != ["t"]) for row in rows.values())
    assert all(("text" in row) == (names is True) for row in rows.values())


@pytest.mark.parametrize("options", [{"include_attributes": True}, {"include_attributes": ["t"]}])
def test_it_is_shown_when_no_attribute_has_a_type(served, options):
    response = query(served, "bare", **options)
    assert response.status_code == 200, response.text
    assert [row.get("t") for row in response.json()["rows"]] == [[], None, None]


def test_it_may_be_included_in_a_part_and_left_out(served):
    parts = [{"rank_by": ["id", "asc"], "limit": 1, "include_attributes": [name]} for name in "tn"]
    response = served.post("/v2/namespaces/n/query", json={"queries": parts})
    assert [part["rows"] for part in response.json()["results"]] == [
        [{"id": 1, "t": []}],
        [{"id": 1, "n": 1}],
    ]
    assert "t" not in query(served, exclude_attributes=["t"]).json()["rows"][0]


def test_strict_filters_accept_it(served, monkeypatch):
    monkeypatch.setattr(config, "extensions", frozenset({"strict-filters"}))
    response = query(served, filters=["t", "Eq", []])
    assert response.status_code == 200, response.text
    assert [row["id"] for row in response.json()["rows"]] == [1]
    assert query(served, filters=["other", "Eq", []]).status_code == 400


def test_a_filter_on_it_gives_no_warning(served):
    assert "x-reef-warnings" not in query(served, filters=["t", "Eq", []]).headers
    assert "x-reef-warnings" in query(served, filters=["other", "Eq", []]).headers


def test_unknown_attributes_stay_refused(served):
    response = query(served, include_attributes=["t", "other"])
    assert response.status_code == 400 and "Unknown attribute 'other'" in response.text
    write(served, "n", [], schema={"t": {"drop": True}})
    assert query(served, include_attributes=["t"]).status_code == 400


def test_a_file_without_the_table_of_untyped_arrays_can_be_read(tmp_path):
    path = tmp_path / "old.db"
    Store(path).submit("n", {"upsert_rows": [{"id": 1, "n": 1}]})
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE untyped_arrays")
    with Store(path, read_only=True).transaction() as db:
        assert Store.info(db, "n")["schema"].keys() == {"id", "n"}
