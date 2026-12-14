import pytest

from reef.store import Missing, Store


def test_conditional_skips_leave_schema_and_write_time_unchanged(tmp_path, monkeypatch):
    store = Store(tmp_path / "reef.db")
    times = iter(["2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"])
    monkeypatch.setattr("reef.store.now", lambda: next(times))
    with store.transaction(write=True) as db:
        store.write(db, "source", {"upsert_rows": [{"id": 1, "version": 2}, {"id": 2, "version": 2}]})
        original = store.info(db, "source")
        result = store.write(
            db,
            "source",
            {
                "upsert_rows": [{"id": 1, "version": 1, "skipped_upsert": 3}],
                "upsert_condition": ["version", "Lt", {"$ref_new": "version"}],
                "patch_rows": [{"id": 2, "version": 0, "skipped_patch": 4}],
                "patch_condition": ["version", "Lt", {"$ref_new": "version"}],
            },
        )
        assert result["rows_affected"] == 0
        assert result["billing"]["billable_logical_bytes_written"] == 0
        assert result["billing"]["query"]["billable_logical_bytes_queried"] > 0
        assert store.info(db, "source") == original
        store.write(db, "source", {"schema": {"extra": "string"}})
        changed = store.info(db, "source")
        assert changed["last_write_at"] == original["last_write_at"]
        assert changed["updated"] == "2026-01-02T00:00:00Z"


def test_patch_bills_changed_fields_and_unfiltered_values_get_discount(tmp_path):
    store = Store(tmp_path / "reef.db")
    with store.transaction(write=True) as db:
        store.write(
            db,
            "source",
            {
                "schema": {"note": {"type": "string", "filterable": False}},
                "upsert_rows": [{"id": 1, "name": "a substantial payload", "note": "old"}],
            },
        )
        result = store.write(db, "source", {"patch_rows": [{"id": 1, "note": "updated!"}]})
        assert result["billing"]["billable_logical_bytes_written"] == 4
        assert result["billing"]["query"]["billable_logical_bytes_queried"] > 4


def test_vector_columns_are_fixed_and_initial_rows_require_vectors(tmp_path):
    store = Store(tmp_path / "reef.db")
    with pytest.raises(ValueError, match="require indexed vector"):
        with store.transaction(write=True) as db:
            store.write(
                db,
                "initial",
                {
                    "distance_metric": "cosine_distance",
                    "upsert_rows": [{"id": 1}, {"id": 2, "vector": [1, 0]}],
                },
            )
    with pytest.raises(Missing):
        store.snapshot("initial")
    with store.transaction(write=True) as db:
        store.write(db, "text", {"upsert_rows": [{"id": 1}]})
    for fields in (
        {"schema": {"position": "[2]f32"}},
        {"upsert_rows": [{"id": 1, "vector": [1, 0]}]},
    ):
        with pytest.raises(ValueError, match="at namespace creation"):
            with store.transaction(write=True) as db:
                store.write(db, "text", {"distance_metric": "cosine_distance", **fields})
    assert store.snapshot("text")[1] == [{"id": 1}]


def test_filter_writes_reject_new_value_refs_without_matching_rows(tmp_path):
    store = Store(tmp_path / "reef.db")
    with store.transaction(write=True) as db:
        store.write(db, "empty", {"create_namespace": True, "schema": {"id": "uint"}})
    with pytest.raises(ValueError, match=r"\$ref_new"):
        with store.transaction(write=True) as db:
            store.write(db, "empty", {"delete_by_filter": ["id", "Eq", {"$ref_new": "id"}]})
