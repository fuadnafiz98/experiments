"""A new embedding target is decided by the namespace that the write itself sees."""

import pytest
from conftest import write

from reef.store import Store

EMBED = {"model": "local/hash-v1", "attribute": "vector", "dims": 16}
BODY = {
    "upsert_rows": [{"id": 1, "text": "kelp"}],
    "schema": {"text": {"type": "string", "embed": EMBED}},
    "distance_metric": "cosine_distance",
}


@pytest.mark.parametrize("body", [BODY, BODY | {"create_namespace": True}])
def test_the_store_itself_creates_the_target(tmp_path, body):
    store = Store(tmp_path / "test.db")
    store.submit("n", body)
    with store.transaction() as db:
        assert store.info(db, "n")["schema"]["vector"]["type"] == "[16]f32"
    assert len(store.snapshot("n")[1][0]["vector"]) == 16


def test_a_namespace_that_another_client_creates_meanwhile_gets_no_vector(tmp_path, monkeypatch):
    """The other client writes between the preparation of the request and its write lock."""
    store = Store(tmp_path / "test.db")
    prepare = store.prepare

    def raced(db, name, body):
        plan = prepare(db, name, body)
        monkeypatch.setattr(store, "prepare", prepare)
        write(Store(tmp_path / "test.db"), name, {"upsert_rows": [{"id": 7, "text": "first"}]})
        return plan

    monkeypatch.setattr(store, "prepare", raced)
    with pytest.raises(ValueError, match="configured at namespace creation"):
        store.submit("n", BODY)
    assert store.snapshot("n")[1] == [{"id": 7, "text": "first"}]
