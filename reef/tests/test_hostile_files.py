"""Backup directories and namespace files from somewhere else: refused without damage."""

import hashlib
import io
import json
from types import SimpleNamespace

import pytest
from conftest import write

from reef import chunkstore, export
from reef.store import Missing, Store


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "reef.sqlite")
    write(store, "main", {"upsert_rows": [{"id": n, "a": "x" * 900} for n in range(500)]})
    return store


@pytest.fixture
def directory(tmp_path, store):
    chunkstore.backup(store.path, tmp_path / "backups")
    return tmp_path / "backups"


@pytest.fixture
def outside(tmp_path):
    """Create a folder with files that look like chunks and files that do not."""
    folder = tmp_path / "outside"
    folder.mkdir()
    for name in ("notes.txt", "x.partial", "0" * 64):
        (folder / name).write_text("keep")
    return folder


def names(folder):
    return sorted(path.name for path in folder.iterdir())


def test_prune_does_not_follow_a_link_to_a_folder(directory, outside):
    before = names(outside)
    (directory / "chunks" / "zz").symlink_to(outside)
    unused = directory / "chunks" / "00" / ("0" * 64)
    unused.parent.mkdir(exist_ok=True)
    unused.write_bytes(b"x")
    assert chunkstore.prune(directory, 1) == (0, 1)
    assert names(outside) == before and not unused.exists()


def test_prune_deletes_a_link_to_a_file_and_not_the_file(directory, outside):
    target = outside / ("0" * 64)
    link = directory / "chunks" / "00" / target.name
    link.parent.mkdir(exist_ok=True)
    link.symlink_to(target)
    assert chunkstore.prune(directory, 1) == (0, 1)
    assert target.exists() and not link.is_symlink()


def test_prune_keeps_files_that_no_backup_wrote(directory):
    other = next((directory / "chunks").iterdir()) / "README"
    other.write_text("mine")
    (directory / "chunks" / "README").write_text("mine")
    assert chunkstore.prune(directory, 1) == (0, 0)
    assert other.exists()


@pytest.mark.parametrize("folder", ["chunks", "manifests"])
def test_prune_refuses_a_directory_whose_folders_are_links(directory, tmp_path, folder):
    moved = tmp_path / "elsewhere"
    (directory / folder).rename(moved)
    (directory / folder).symlink_to(moved)
    count = len(list(moved.rglob("*")))
    chunkstore.backup(tmp_path / "reef.sqlite", directory)
    with pytest.raises(ValueError, match="is a symbolic link"):
        chunkstore.prune(directory, 1)
    assert len(list(moved.rglob("*"))) >= count


def plant(directory, data):
    """Store a chunk of any size; return its digest."""
    digest = hashlib.sha256(data).hexdigest()
    path = directory / "chunks" / digest[:2] / digest
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(data)
    return digest


@pytest.fixture
def written(monkeypatch):
    """Collect the sizes of the files that restore() gave up."""
    sizes = []
    original = chunkstore.atomic_file

    class Watched:
        def __init__(self, path):
            self.context = original(path)

        def __enter__(self):
            self.partial = self.context.__enter__()
            return self.partial

        def __exit__(self, *error):
            sizes.append(self.partial.stat().st_size)
            return self.context.__exit__(*error)

    monkeypatch.setattr(chunkstore, "atomic_file", Watched)
    return sizes


def hostile(directory, size, chunks):
    path = directory / "manifests" / "bad.json"
    path.write_text(json.dumps({"format": 1, "size": size, "chunks": chunks}))
    return path


def test_restore_writes_nothing_for_more_chunks_than_the_size_has(directory, tmp_path, written):
    big = plant(directory, b"x" * chunkstore.CHUNK_BYTES)
    manifest = hostile(directory, 3 * chunkstore.CHUNK_BYTES, [big] * 40)
    with pytest.raises(ValueError, match="do not add up"):
        chunkstore.restore(manifest, tmp_path / "restored")
    assert written == []


def test_restore_does_not_read_or_write_a_chunk_that_is_too_large(directory, tmp_path, written):
    huge = plant(directory, b"x" * (50 * chunkstore.CHUNK_BYTES))
    manifest = hostile(directory, 3 * chunkstore.CHUNK_BYTES, [huge] * 3)
    with pytest.raises(ValueError, match="is damaged"):
        chunkstore.restore(manifest, tmp_path / "restored")
    assert written == [0]


def test_restore_refuses_a_last_chunk_that_exceeds_the_size(directory, tmp_path):
    full = plant(directory, b"x" * chunkstore.CHUNK_BYTES)
    manifest = hostile(directory, chunkstore.CHUNK_BYTES + 5, [full] * 2)
    with pytest.raises(ValueError, match="is damaged"):
        chunkstore.restore(manifest, tmp_path / "restored")


@pytest.mark.parametrize("size", ["9", 1.5, True, None])
def test_restore_refuses_a_size_that_is_not_an_integer(directory, tmp_path, size):
    with pytest.raises(ValueError, match="not a backup manifest"):
        chunkstore.restore(hostile(directory, size, ["0" * 64]), tmp_path / "restored")


def test_restore_checks_the_free_space_first(directory, tmp_path, monkeypatch, written):
    monkeypatch.setattr(chunkstore.shutil, "disk_usage", lambda path: SimpleNamespace(free=100))
    manifest = next((directory / "manifests").iterdir())
    with pytest.raises(ValueError, match="the disk has 100 free"):
        chunkstore.restore(manifest, tmp_path / "restored")
    assert written == []


HEADER = {"schema": {"id": "uint"}, "distance_metric": None, "format": 1, "documents": 2}


def lines(*documents, header=HEADER):
    return io.BytesIO(b"\n".join([json.dumps(header).encode(), *documents]) + b"\n")


@pytest.mark.parametrize("depth", [export.MAX_DEPTH + 1, 900, 100_000])
@pytest.mark.parametrize("opening, closing", [(b"[", b"]"), (b'{"a":', b"}")])
def test_load_refuses_a_deeply_nested_line_and_leaves_no_namespace(store, depth, opening, closing):
    deep = b'{"id":2,"x":' + opening * depth + b"1" + closing * depth + b"}"
    with pytest.raises(ValueError, match="nested too deeply.*0 of 2 documents loaded"):
        export.load(store, "new", lines(b'{"id":1}', deep))
    with pytest.raises(ValueError, match="nested too deeply|not a namespace file"):
        export.load(store, "new", io.BytesIO(opening * depth + b"1" + closing * depth))
    with pytest.raises(Missing):
        store.snapshot("new")


def test_a_failed_load_reports_and_exits(store, tmp_path, capsys):
    source = tmp_path / "in.ndjson"
    source.write_bytes(lines(b'{"id":1,"x":' + b"[" * 100_000).getvalue())
    assert export.main(["load", "new", "--input", str(source), "--db", str(store.path)]) == 1
    assert "load failed: A line is nested too deeply" in capsys.readouterr().err


def test_load_deletes_the_documents_it_wrote_into_its_own_namespace(store, monkeypatch):
    monkeypatch.setattr(export, "LOAD_ROWS", 1)
    with pytest.raises(ValueError, match="1 of 2 documents loaded; the namespace was deleted again"):
        export.load(store, "new", lines(b'{"id":1}', b"["))
    with pytest.raises(Missing):
        store.snapshot("new")


def test_load_never_deletes_the_namespace_of_others(store, monkeypatch):
    monkeypatch.setattr(export, "LOAD_ROWS", 1)
    write(store, "old", {"create_namespace": True, "schema": {"id": "uint"}})
    with pytest.raises(ValueError, match="1 of 2 documents loaded; delete the namespace"):
        with store.transaction() as db:
            header = export._describe(db, "old") | {"documents": 2}
        export.load(store, "old", lines(b'{"id":1}', b"[", header=header))
    assert len(store.snapshot("old")[1]) == 1

    def shared():
        yield from lines(b'{"id":1}')
        write(store, "new", {"upsert_rows": [{"id": 9}]})
        yield b"["

    with pytest.raises(ValueError, match="1 of 2 documents loaded; delete the namespace"):
        export.load(store, "new", shared())
    assert len(store.snapshot("new")[1]) == 2


def test_many_brackets_that_are_not_deep_are_accepted():
    line = json.dumps({"id": 1, "v": [[1, 2]] * 500, "text": "[" * 500}).encode()
    assert export._parse(line)["v"] == [[1, 2]] * 500
