"""Offline maintenance must preserve committed data and unrelated files."""

import sqlite3
from contextlib import closing

import pytest

from reef import maintenance
from reef.store import Store


def test_vacuum_preserves_sibling_and_original_on_swap_failure(tmp_path, monkeypatch):
    path = tmp_path / "reef.db"
    sibling = tmp_path / "reef.db.vacuum"
    sibling.write_bytes(b"unrelated file")
    store = Store(path)
    store.submit("docs", {"upsert_rows": [{"id": 42}]})
    path.chmod(0o600)
    original = path.stat().st_ino

    def fail_swap(source, destination):
        assert destination == path
        assert source.parent.parent == tmp_path
        assert source.parent.stat().st_mode & 0o077 == 0
        raise OSError("simulated failure")

    with monkeypatch.context() as patch:
        patch.setattr(maintenance.os, "replace", fail_swap)
        with pytest.raises(OSError, match="simulated failure"):
            maintenance.vacuum(path)
    assert path.stat().st_ino == original
    assert store.snapshot("docs")[1] == [{"id": 42}]
    assert not list(tmp_path.glob(".reef-vacuum-*"))
    maintenance.vacuum(path)
    assert path.stat().st_ino != original
    assert path.stat().st_mode & 0o777 == 0o600
    assert sibling.read_bytes() == b"unrelated file"
    assert store.snapshot("docs")[1] == [{"id": 42}]
    assert not list(tmp_path.glob(".reef-vacuum-*"))


def test_vacuum_excludes_server_in_same_process(tmp_path):
    path = tmp_path / "reef.db"
    server = Store(path, exclusive=True)
    with pytest.raises(maintenance.VacuumRefused, match="stop the server"):
        maintenance.vacuum(path)
    server.submit("docs", {"upsert_rows": [{"id": 1}]})


def test_vacuum_refuses_busy_wal_and_preserves_both_snapshots(tmp_path):
    path = tmp_path / "reef.db"
    store = Store(path)
    store.submit("docs", {"upsert_rows": [{"id": 1}]})
    with closing(sqlite3.connect(path)) as reader:
        reader.execute("BEGIN")
        assert reader.execute("SELECT count(*) FROM docs").fetchone() == (1,)
        store.submit("docs", {"upsert_rows": [{"id": 2}]})
        with pytest.raises(maintenance.VacuumRefused, match="active database"):
            maintenance.vacuum(path)
        assert reader.execute("SELECT count(*) FROM docs").fetchone() == (1,)
        assert len(store.snapshot("docs")[1]) == 2
    maintenance.vacuum(path)
    assert len(store.snapshot("docs")[1]) == 2
