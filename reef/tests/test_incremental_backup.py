"""Incremental backups: what is stored, that every generation restores, and what pruning keeps."""

import json
import os
import random
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import verified, write

from reef import backup, chunkstore
from reef.store import Store


def rows(numbers, text="t"):
    return [{"id": n, "text": f"{text} {n} " + "y" * 900, "vector": [n % 9, 1.0, 0.5]} for n in numbers]


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "reef.sqlite")
    schema = {"text": {"type": "string", "full_text_search": True}}
    body = {"distance_metric": "cosine_distance", "schema": schema, "upsert_rows": rows(range(2000))}
    write(store, "main", body)
    return store


@pytest.fixture
def directory(tmp_path):
    return tmp_path / "backups"


def chunks(directory):
    return sorted(path.name for path in (directory / "chunks").glob("*/*"))


def restored(manifest, target):
    """Return the documents of a restored backup, which must also have a sound file and index."""
    chunkstore.restore(manifest, target)
    with closing(sqlite3.connect(target)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    store = Store(target, read_only=True)
    assert verified(store, "main") == []
    return store.snapshot("main")[1]


def test_a_backup_without_writes_stores_no_chunk(store, directory):
    first, written = chunkstore.backup(store.path, directory)
    size = json.loads(first.read_bytes())["size"]
    assert 0 < written <= size
    before = chunks(directory)
    second, written = chunkstore.backup(store.path, directory)
    assert written == 0 and chunks(directory) == before
    assert first != second
    assert list(store.path.parent.glob(f"{backup.STAGING_PREFIX}*")) == []


def test_a_small_write_stores_less_than_the_file(store, directory):
    chunkstore.backup(store.path, directory)
    write(store, "main", {"patch_rows": [{"id": 7, "text": "changed"}]})
    manifest, written = chunkstore.backup(store.path, directory)
    assert 0 < written < json.loads(manifest.read_bytes())["size"] / 2


def test_the_manifest_describes_the_file(store, directory):
    path, _ = chunkstore.backup(store.path, directory)
    manifest = json.loads(path.read_bytes())
    with closing(sqlite3.connect(store.path)) as db:
        assert manifest["page_size"] == db.execute("PRAGMA page_size").fetchone()[0]
    assert manifest["format"] == 1 and manifest["integrity_check"] == "ok"
    assert len(manifest["chunks"]) == -(-manifest["size"] // chunkstore.CHUNK_BYTES)
    assert set(manifest["chunks"]) == set(chunks(directory))
    for folder in (directory, directory / "chunks", directory / "manifests"):
        assert folder.stat().st_mode & 0o777 == 0o700
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in directory.glob("*/*/*"))


def test_every_generation_restores_and_survives_pruning_of_others(store, directory, tmp_path):
    generator = random.Random(5)
    generations = []
    for step in range(5):
        manifest, _ = chunkstore.backup(store.path, directory)
        generations.append((manifest, store.snapshot("main")[1]))
        ids = generator.sample(range(2500), 40)
        write(store, "main", {"upsert_rows": rows(ids[:30], f"s{step}"), "deletes": ids[30:]})
    for number, (manifest, documents) in enumerate(generations):
        assert restored(manifest, tmp_path / f"all-{number}.sqlite") == documents
    stored = len(chunks(directory))
    leftover = directory / "chunks" / "00" / "unfinished.partial"
    leftover.parent.mkdir(exist_ok=True)
    leftover.write_bytes(b"x")
    deleted, unused = chunkstore.prune(directory, 2)
    assert deleted == 3 and unused > 1 and not leftover.exists()
    assert len(chunks(directory)) == stored + 1 - unused
    assert sorted((directory / "manifests").iterdir()) == [manifest for manifest, _ in generations[3:]]
    for number, (manifest, documents) in enumerate(generations[3:]):
        assert restored(manifest, tmp_path / f"kept-{number}.sqlite") == documents
    assert chunkstore.prune(directory, 2) == (0, 0)


def test_restore_refuses_damage_and_existing_files(store, directory, tmp_path):
    manifest, _ = chunkstore.backup(store.path, directory)
    target = tmp_path / "restored" / "reef.sqlite"
    target.parent.mkdir()
    victim = next((directory / "chunks").glob("*/*"))
    content = victim.read_bytes()
    victim.write_bytes(b"\xff" + content[1:] if content[:1] != b"\xff" else b"\0" + content[1:])
    with pytest.raises(ValueError, match="is damaged"):
        chunkstore.restore(manifest, target)
    victim.unlink()
    with pytest.raises(FileNotFoundError):
        chunkstore.restore(manifest, target)
    victim.write_bytes(content)
    shorter = json.loads(manifest.read_bytes())
    shorter["chunks"].pop()
    cut = manifest.with_name("cut.json")
    cut.write_text(json.dumps(shorter))
    with pytest.raises(ValueError, match="do not add up"):
        chunkstore.restore(cut, target)
    assert list(target.parent.iterdir()) == []
    sidecar = target.with_name("reef.sqlite-wal")
    sidecar.write_bytes(b"")
    with pytest.raises(FileExistsError):
        chunkstore.restore(manifest, target)
    sidecar.unlink()
    chunkstore.restore(manifest, target)
    assert [path.name for path in target.parent.iterdir()] == ["reef.sqlite"]
    assert target.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        chunkstore.restore(manifest, target)


def test_a_backup_that_fails_leaves_no_manifest_and_the_next_one_completes(
    store, directory, tmp_path, monkeypatch
):
    original, calls = chunkstore._write, []

    def failing(path, data):
        calls.append(path)
        if len(calls) == 5:
            raise OSError("disk full")
        original(path, data)

    monkeypatch.setattr(chunkstore, "_write", failing)
    with pytest.raises(OSError, match="disk full"):
        chunkstore.backup(store.path, directory)
    assert list((directory / "manifests").iterdir()) == [] and len(chunks(directory)) == 4
    manifest, _ = chunkstore.backup(store.path, directory)
    assert restored(manifest, tmp_path / "restored.sqlite") == store.snapshot("main")[1]


def test_only_one_command_changes_a_directory_at_a_time(store, directory):
    chunkstore.backup(store.path, directory)
    with chunkstore._locked(directory):
        with pytest.raises(RuntimeError, match="Another backup or prune"):
            chunkstore.backup(store.path, directory)
        with pytest.raises(RuntimeError, match="Another backup or prune"):
            chunkstore.prune(directory, 1)


def test_prune_stops_before_deleting_when_a_kept_manifest_cannot_be_read(store, directory, tmp_path):
    chunkstore.backup(store.path, directory)
    newest, _ = chunkstore.backup(store.path, directory)
    newest.write_text("{}")
    before = sorted(directory.glob("*/*")), chunks(directory)
    with pytest.raises(ValueError, match="not a backup manifest"):
        chunkstore.prune(directory, 1)
    with pytest.raises(ValueError, match="At least one"):
        chunkstore.prune(directory, 0)
    with pytest.raises(ValueError, match="not a backup directory"):
        chunkstore.prune(tmp_path, 1)
    assert (sorted(directory.glob("*/*")), chunks(directory)) == before


def test_pruning_keeps_the_last_backup_when_the_clock_was_set_back(store, directory, monkeypatch):
    chunkstore.backup(store.path, directory)

    class Past(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2020, 1, 1, tzinfo=UTC)

    monkeypatch.setattr(chunkstore, "datetime", Past)
    chunkstore.backup(store.path, directory)
    write(store, "main", {"deletes": [1]})
    last, _ = chunkstore.backup(store.path, directory)
    assert json.loads(last.read_bytes())["taken"].startswith("2020-01-01")
    assert chunkstore.prune(directory, 1)[0] == 2
    assert list((directory / "manifests").iterdir()) == [last]


def test_pruning_neither_counts_nor_deletes_a_renamed_backup(store, directory, tmp_path):
    first, _ = chunkstore.backup(store.path, directory)
    documents = store.snapshot("main")[1]
    renamed = first.rename(first.with_name("release.json"))
    write(store, "main", {"deletes": list(range(1000))})
    last, _ = chunkstore.backup(store.path, directory)
    assert chunkstore.prune(directory, 1) == (0, 0)
    assert last.exists() and restored(renamed, tmp_path / "restored.sqlite") == documents


def test_pruning_keeps_the_chunks_of_a_backup_renamed_to_another_ending(store, directory, tmp_path):
    first, _ = chunkstore.backup(store.path, directory)
    documents = store.snapshot("main")[1]
    renamed = first.rename(first.with_name("before-migration.json.keep"))
    write(store, "main", {"deletes": list(range(1000))})
    chunkstore.backup(store.path, directory)
    assert chunkstore.prune(directory, 1) == (0, 0)
    assert restored(renamed, tmp_path / "restored.sqlite") == documents


@pytest.mark.parametrize(
    "damage",
    [lambda data: b"", lambda data: data[:-1], lambda data: data + b"x", lambda data: b"x" * len(data)],
    ids=["empty", "cut", "longer", "same-size"],
)
def test_a_backup_writes_a_damaged_chunk_again(store, directory, tmp_path, damage):
    chunkstore.backup(store.path, directory)
    victim = next((directory / "chunks").glob("*/*"))
    size = victim.stat().st_size
    victim.write_bytes(damage(victim.read_bytes()))
    manifest, written = chunkstore.backup(store.path, directory)
    assert written == size
    assert restored(manifest, tmp_path / "restored.sqlite") == store.snapshot("main")[1]


@pytest.mark.parametrize(
    "fields",
    [{"chunks": 5}, {"chunks": [5]}, {"chunks": ["../../x"]}, {"chunks": [], "size": 0}, {}],
)
def test_restore_refuses_a_malformed_manifest(directory, tmp_path, fields):
    manifest = directory / "manifests" / "bad.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"format": 1, "size": 1, **fields}))
    target = tmp_path / "restored.sqlite"
    with pytest.raises(ValueError, match="not a backup manifest"):
        chunkstore.restore(manifest, target)
    assert not target.exists()


def test_command_line(store, directory, tmp_path):
    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "reef.chunkstore", *map(str, args)],
            env={**os.environ, "REEF_DB": str(store.path)},
            cwd=Path(chunkstore.__file__).parent.parent,
            capture_output=True,
            text=True,
            timeout=60,
        )

    first = run("backup", directory)
    assert first.returncode == 0, first.stderr
    assert run("backup", directory).stdout.endswith(": 0 bytes of new chunks\n")
    manifest = max((directory / "manifests").iterdir())
    target = tmp_path / "restored.sqlite"
    assert run("restore", manifest, "--output", target).returncode == 0
    assert Store(target, read_only=True).snapshot("main")[1] == store.snapshot("main")[1]
    again = run("restore", manifest, "--output", target)
    assert again.returncode == 1 and "restore to a new path" in again.stderr
    assert "1 backups and 0 chunks deleted" in run("prune", directory, "--keep", 1).stdout


def test_a_killed_whole_file_backup_does_not_block_the_next(store, tmp_path):
    destination = tmp_path / "snapshot.sqlite3"
    destination.with_name("snapshot.sqlite3.partial").write_bytes(b"not a database" * 100)
    backup.backup_to_file(store.path, destination)
    assert Store(destination, read_only=True).snapshot("main")[1] == store.snapshot("main")[1]
