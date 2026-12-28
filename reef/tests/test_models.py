import pytest

from reef.models import ModelUnavailable, search
from reef.store import Backpressure, Store


def test_deterministic_write_window(tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_WRITE_BYTES_PER_SECOND", "1")
    clock = [100]
    store = Store(tmp_path / "pressure.db", clock=lambda: clock[0])

    def write(name, n, **extra):
        with store.transaction(write=True) as db:
            store.write(db, name, {"upsert_rows": [{"id": n}], **extra})

    write("a", 1)
    write("b", 1)
    clock[0] += 0.25
    with pytest.raises(Backpressure) as exc:
        write("a", 2)
    assert exc.value.wait == 750
    assert store.snapshot("a")[1] == [{"id": 1}]
    write("a", 3, disable_backpressure=True)
    clock[0] += 0.75
    write("a", 2)


def test_embedding_pin_input_and_atomic_failure(tmp_path, monkeypatch):
    store = Store(tmp_path / "models.db")
    with store.transaction(write=True) as db:
        result = store.write(
            db,
            "books",
            {
                "schema": {"text": {"embed": "local/hash-v1"}},
                "upsert_columns": {"id": [1, 2], "text": ["red fox", "brown bear"]},
            },
        )
        assert result["performance"]["embedding_tokens"] == 4
    info, rows = store.snapshot("books")
    hit, stats = search(
        rows, {"rank_by": ["text", "ANN", ["Embed", "bear"]], "top_k": 1}, info["schema"], info["metric"]
    )
    assert hit["rows"][0]["id"] == 2
    assert stats["embedding_tokens"] == 1
    with pytest.raises(ValueError), store.transaction(write=True) as db:
        store.write(db, "books", {"patch_rows": [{"id": 1, "text": "new"}]})
    monkeypatch.setenv("REEF_EMBED_MODEL", "external")
    monkeypatch.setenv("REEF_EMBED_URL", "http://127.0.0.1:1234/")
    monkeypatch.setattr("reef.models._post", lambda *args: {"data": [{"index": 0, "embedding": [1, 2]}]})
    with pytest.raises(ModelUnavailable), store.transaction(write=True) as db:
        store.write(
            db,
            "new",
            {"schema": {"text": {"embed": "external"}}, "upsert_rows": [{"id": 1, "text": "x"}]},
        )
    with store.transaction() as db:
        assert store.info(db, "new", optional=True) is None
