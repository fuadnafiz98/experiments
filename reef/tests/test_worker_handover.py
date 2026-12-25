"""A stop that takes the worker away from the store while a write hands work to it."""

from conftest import verified, write

from reef import builder
from reef.store import Store
from reef.worker import MAINTAIN, Worker


class Stopping(Store):
    """A store whose worker is gone after `left` more looks at it."""

    left = None

    @property
    def worker(self):
        if self.left is not None:
            self.left -= 1
            if self.left < 0:
                return None
        return self._worker

    @worker.setter
    def worker(self, value):
        self._worker = value


def test_a_write_succeeds_whenever_the_worker_is_taken_away(tmp_path, monkeypatch):
    monkeypatch.setattr(builder, "GROUP_ROWS", 4)
    for left in range(8):
        store = Stopping(tmp_path / f"{left}.db")
        worker = store.worker = Worker(store, {builder.BUILD: None, MAINTAIN: None})
        text = {"type": "string", "full_text_search": True}
        rows = [{"id": i, "body": f"reefs {i}"} for i in range(20)]
        write(store, "ns", {"schema": {"body": text}, "upsert_rows": rows})
        store.left = left
        changed = text | {"full_text_search": {"stemming": True}}
        write(store, "ns", {"schema": {"body": changed}})
        store.left = None
        with store.transaction() as db:
            unfinished = builder.unfinished_sets(db, "ns")
        # The work is done, or waits in the queue that the next start goes through.
        assert not unfinished or (builder.BUILD, "ns") in worker._waiting, left
        assert verified(store, "ns") == []
