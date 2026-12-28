import json

from reef.operations import complete, enqueue, recover
from reef.store import Store


def test_recover_pending_copy_once(tmp_path):
    store = Store(tmp_path / "work.db")
    with store.transaction(write=True) as db:
        store.write(db, "src", {"upsert_rows": [{"id": 1}]})
    token = enqueue(store, "copy", {"copy_from_namespace": "src"})
    with store.transaction() as db:
        assert (
            json.loads(db.execute("SELECT result FROM operations").fetchone()[0])["status"] == "running"
        )
    other = Store(store.path)
    recover(other)
    complete(other, token)
    with other.transaction() as db:
        assert not db.execute("SELECT * FROM pending").fetchall()
        op = json.loads(db.execute("SELECT result FROM operations").fetchone()[0])
        assert op["status"] == "finished"
        assert op["result"]["success"]["rows_affected"] == 1
    assert other.snapshot("copy")[1] == [{"id": 1}]
