"""An empty array stays an empty array, distinct from null, also before its attribute has a type."""

import io
import itertools
import json
import sqlite3

import pytest
from conftest import API_KEY, verified
from fastapi.testclient import TestClient

from reef.api import create_app
from reef.export import dump, load
from reef.store import Store

ABSENT = object()
VALUES = {1: [], 2: None, 3: ABSENT, 4: ["x"]}
LEARNED = {1: [], 2: None, 3: None, 4: ["x"]}
UNTYPED = {1: [], 2: None, 3: None}
ORDERS = list(itertools.permutations(VALUES))


@pytest.fixture(params=["1", "0"], ids=["indexed", "unindexed"])
def served(request, tmp_path, monkeypatch):
    """A client of a server on tmp_path/test.db, with the index on and off."""
    monkeypatch.setenv("REEF_INDEX", request.param)
    app = create_app(tmp_path / "test.db", API_KEY)
    with TestClient(app, headers={"Authorization": f"Bearer {API_KEY}"}) as client:
        yield client


def row(key):
    return {"id": key, "n": key} | ({} if VALUES[key] is ABSENT else {"t": VALUES[key]})


def write(client, name, **body):
    response = client.post(f"/v2/namespaces/{name}", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def query(client, name, **body):
    body = {"rank_by": ["id", "asc"], "limit": 100, **body}
    response = client.post(f"/v2/namespaces/{name}/query", json=body)
    assert response.status_code == 200, response.text
    return response.json()["rows"]


def matching(client, name, *condition):
    return [found["id"] for found in query(client, name, filters=["t", *condition])]


def check(client, name, expected):
    """Compare the stored values and the filters on `t` with the {id: value} that was written."""
    rows = query(client, name, include_attributes=True)
    assert {found["id"]: found.get("t") for found in rows} == expected
    assert all(("t" in found) >= (expected[found["id"]] is not None) for found in rows)
    ids = sorted(expected)
    empty = [key for key in ids if expected[key] == []]
    null = [key for key in ids if expected[key] is None]
    having = [key for key in ids if expected[key] and "x" in expected[key]]
    assert matching(client, name, "Eq", []) == empty
    assert matching(client, name, "NotEq", []) == [key for key in ids if key not in empty]
    assert matching(client, name, "Eq", None) == null
    assert matching(client, name, "NotEq", None) == [key for key in ids if key not in null]
    assert matching(client, name, "ContainsAny", ["x", "y"]) == having
    assert matching(client, name, "Contains", "x") == having
    assert matching(client, name, "NotContainsAny", ["x"]) == [key for key in ids if key not in having]


def kind(client, name):
    entry = client.get(f"/v1/namespaces/{name}/schema").json().get("t")
    return entry and entry["type"]


def documents(path, name):
    return {found["id"]: found for found in Store(path).snapshot(name)[1]}


@pytest.mark.parametrize("form", ["rows", "requests", "columns", "patches", "patch columns"])
def test_every_order_keeps_the_empty_array(served, tmp_path, form):
    for at, order in enumerate(ORDERS):
        name, bare = f"n{at}", [{"id": key, "n": key} for key in order]
        nullable = [None if VALUES[key] is ABSENT else VALUES[key] for key in order]
        columns = {"id": list(order), "t": nullable}
        if form == "rows":
            write(served, name, upsert_rows=[row(key) for key in order])
        elif form == "requests":
            for key in order:
                write(served, name, upsert_rows=[row(key)])
        elif form == "columns":
            write(served, name, upsert_columns={**columns, "n": list(order)})
        else:
            write(served, name, upsert_rows=bare)
            if form == "patches":
                write(served, name, patch_rows=[row(key) for key in order])
            else:
                write(served, name, patch_columns=columns)
        check(served, name, LEARNED)
        assert kind(served, name) == "[]string"
        assert verified(Store(tmp_path / "test.db"), name) == []


def test_an_empty_array_is_kept_while_its_attribute_has_no_type(served):
    write(served, "n", upsert_rows=[row(key) for key in (1, 2, 3)])
    assert kind(served, "n") is None
    check(served, "n", UNTYPED)
    write(served, "n", patch_rows=[{"id": 1, "n": 9}])
    check(served, "n", UNTYPED)
    write(served, "n", schema={"t": "[]string"})
    check(served, "n", UNTYPED)


def test_empty_arrays_count_among_the_attributes_of_a_document(client):
    write(client, "n", upsert_rows=[{"id": 1, **{f"a{number}": [] for number in range(600)}}])
    body = {"patch_rows": [{"id": 1, **{f"b{number}": [] for number in range(600)}}]}
    response = client.post("/v2/namespaces/n", json=body)
    assert response.status_code == 400 and "at most 1024 attributes" in response.text


def test_one_request_drops_an_attribute_and_retypes_another(served, tmp_path):
    rows = [{"id": 1, "t": [], "gone": 5}, {"id": 2, "gone": 6}]
    write(served, "n", upsert_rows=rows)
    write(served, "n", schema={"gone": {"drop": True}}, upsert_rows=[{"id": 3, "t": "abc"}])
    assert documents(tmp_path / "test.db", "n") == {1: {"id": 1}, 2: {"id": 2}, 3: {"id": 3, "t": "abc"}}
    assert verified(Store(tmp_path / "test.db"), "n") == []


@pytest.mark.parametrize("typed", [False, True])
def test_a_filter_patch_writes_an_empty_array(served, typed):
    first = [{"id": 0, "n": 9} | ({"t": ["x"]} if typed else {})]
    write(served, "n", upsert_rows=first + [{"id": key, "n": key} for key in (1, 2, 3)])
    write(served, "n", patch_by_filter={"filters": ["n", "Lte", 2], "patch": {"t": []}})
    check(served, "n", {0: ["x"] if typed else None, 1: [], 2: [], 3: None})


def test_a_filter_write_selects_empty_arrays_without_a_type(served):
    write(served, "n", upsert_rows=[row(key) for key in (1, 2, 3)])
    done = write(served, "n", patch_by_filter={"filters": ["t", "Eq", []], "patch": {"n": 7}})
    assert done["rows_affected"] == 1
    check(served, "n", UNTYPED)
    assert write(served, "n", delete_by_filter=["t", "Eq", []])["rows_affected"] == 1


@pytest.mark.parametrize("how", ["copy_from_namespace", "branch_from_namespace", "file"])
@pytest.mark.parametrize("typed", [False, True])
def test_copies_keep_empty_arrays(served, tmp_path, how, typed):
    keys = (1, 2, 3, 4) if typed else (1, 2, 3)
    write(served, "n", upsert_rows=[row(key) for key in keys])
    if how == "file":
        store, file = Store(tmp_path / "test.db"), io.BytesIO()
        dump(store, "n", file)
        load(store, "copy", file.getvalue().splitlines(keepends=True))
    else:
        write(served, "copy", **{how: "n"})
    check(served, "copy", LEARNED if typed else UNTYPED)
    write(served, "copy", upsert_rows=[{"id": 4, "t": ["x"], "n": 4}])
    check(served, "copy", LEARNED)
    check(served, "n", LEARNED if typed else UNTYPED)


@pytest.mark.parametrize("copied", [None, "copy_from_namespace", "branch_from_namespace"])
@pytest.mark.parametrize(
    "learn",
    [
        {"upsert_rows": [{"id": 4, "t": "abc"}]},
        {"upsert_rows": [{"id": 4}], "schema": {"t": "string"}},
        {"schema": {"t": "string"}},
        {"patch_rows": [{"id": 2, "t": "abc"}, {"id": 1, "n": 5}]},
        {"patch_by_filter": {"filters": ["n", "Eq", 2], "patch": {"t": "abc"}}},
        {"schema": {"t": "string"}, "delete_by_filter": ["t", "NotEq", None]},
    ],
)
def test_an_attribute_that_becomes_a_single_value_has_no_empty_arrays(served, tmp_path, learn, copied):
    write(served, "n", upsert_rows=[row(key) for key in (1, 2, 3)])
    name = "n"
    if copied:
        name = "copy"
        write(served, name, **{copied: "n"})
    write(served, name, **learn)
    assert kind(served, name) == "string"
    expected = {1, 2, 3} | {found["id"] for found in learn.get("upsert_rows", ())}
    abc = [4] if "t" in str(learn.get("upsert_rows")) else [2] if "patch" in str(learn) else []
    assert matching(served, name, "Eq", None) == sorted(expected - set(abc))
    assert matching(served, name, "Eq", "abc") == abc
    stored = documents(tmp_path / "test.db", name)
    assert all(found.get("t") != [] for found in stored.values())
    assert stored[1]["n"] == (5 if "patch_rows" in learn else 1)
    if copied:
        check(served, "n", UNTYPED)
    with sqlite3.connect(tmp_path / "test.db") as db:
        marked = db.execute("SELECT field FROM untyped_arrays WHERE name=?", (name,)).fetchall()
    assert marked == []


def test_a_dropped_attribute_loses_its_empty_arrays(served):
    write(served, "n", upsert_rows=[row(key) for key in (1, 2, 3)])
    write(served, "n", schema={"t": {"drop": True}})
    check(served, "n", {1: None, 2: None, 3: None})
    write(served, "n", upsert_rows=[row(4)])
    check(served, "n", {1: None, 2: None, 3: None, 4: ["x"]})


def test_a_condition_sees_an_empty_array_without_a_type(served):
    write(served, "n", upsert_rows=[row(key) for key in (1, 2, 3)])
    rows = [{"id": key, "n": 8} for key in (1, 2)]
    done = write(served, "n", patch_rows=rows, patch_condition=["t", "Eq", []])
    assert done["rows_affected"] == 1
    assert [found["id"] for found in query(served, "n", filters=["n", "Eq", 8])] == [1]


def test_a_database_without_the_table_of_untyped_arrays_is_read_and_written(tmp_path):
    path = tmp_path / "old.db"
    Store(path).submit("n", {"upsert_rows": [row(3), {"id": 4, "t": ["x"], "n": 4}]})
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE untyped_arrays")
        before = db.execute("SELECT body FROM payloads ORDER BY pid").fetchall()
    assert set(documents_read_only(path)) == {3, 4}
    Store(path).submit("n", {"upsert_rows": [row(1), row(2)]})
    stored = documents(path, "n")
    assert stored[1]["t"] == [] and stored[2]["t"] is None and "t" not in stored[3]
    assert verified(Store(path), "n") == []
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT body FROM payloads ORDER BY pid").fetchall()[:2] == before


def documents_read_only(path):
    with Store(path, read_only=True).transaction() as db:
        rows = db.execute("SELECT body FROM payloads").fetchall()
    return [json.loads(body)["id"] for (body,) in rows]
