"""The conversion of documents beside a namespace whose removal is not finished."""

import sqlite3
from contextlib import closing

import pytest

from reef import bodies, builder
from reef.rewrite import rewrite
from reef.store import Store

ROWS = [{"id": number, "vector": [1.0, 2.0]} for number in range(40)]
BODY = {"upsert_rows": ROWS, "distance_metric": "cosine_distance"}


def interrupted_delete(path, monkeypatch, branch=False):
    """A store with the namespace `kept`, and `gone`, of which the delete has left most rows."""
    store = Store(path)
    store.submit("gone", BODY)
    store.submit("kept", BODY)
    if branch:
        store.submit("later", {"branch_from_namespace": "gone"})
    with monkeypatch.context() as patch:
        patch.setattr("reef.store.FIRST_DROP_SECONDS", 0)
        patch.setattr(builder, "DROPPED_DOCUMENTS", 5)
        patch.setattr(builder, "finish_drop", lambda *args, **options: False)
        assert store.drop("gone")
    assert builder.dropped(store) == ["gone"]
    return store


@pytest.mark.parametrize("branch", [False, True])
def test_a_rewrite_passes_over_a_deleted_namespace(tmp_path, monkeypatch, branch):
    store = interrupted_delete(tmp_path / "test.db", monkeypatch, branch)
    assert rewrite(store, bodies.BINARY_FORMAT).finished
    names = ["kept", "later"] if branch else ["kept"]
    with store.transaction() as db:
        for name in names:
            assert [row["id"] for row in store.documents(db, name)] == sorted(range(40), key=str)
            sql = "SELECT count(*) FROM docs JOIN payloads USING(pid) WHERE name=? AND size IS NULL"
            assert db.execute(sql, (name,)).fetchone()[0] == 0


def test_the_way_back_to_format_1_removes_what_a_delete_left(tmp_path, monkeypatch):
    """An earlier release opens the file only if no document of format 2 is left in it."""
    monkeypatch.setenv("REEF_BODY_FORMAT", "2")
    store = interrupted_delete(tmp_path / "test.db", monkeypatch)
    assert rewrite(store, bodies.JSON_FORMAT).finished
    assert builder.dropped(store) == []
    with closing(sqlite3.connect(store.path)) as db:
        assert not bodies.marked(db)
