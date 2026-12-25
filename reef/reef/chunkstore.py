"""Incremental backups of a Reef database: python -m reef.chunkstore backup|restore|prune.

A backup directory holds chunks/<first two digits>/<SHA-256>, each a piece of a database file, and
manifests/<time>.json, each the list of the pieces of one backup. Pieces never change and are named
by their content, so a backup writes only those that no earlier one wrote, and any tool that copies
new files can ship the directory to another machine.
"""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .backup import atomic_file, check_integrity, exit_on_sigterm, staged_snapshot
from .config import db_path

FORMAT = 1
CHUNK_BYTES = 64 * 1024
NAME_FORMAT = "%Y%m%dT%H%M%S.%fZ"
NAME = re.compile(r"\d{8}T\d{6}\.\d{6}Z\.json")
DIGEST = re.compile(r"[0-9a-f]{64}")
FILE_MODE, DIRECTORY_MODE = 0o600, 0o700


@contextmanager
def _locked(directory):
    """Hold a backup directory: pruning beside a backup could delete the chunks that it reuses."""
    with (directory / "lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(f"Another backup or prune is using {directory}") from None
        yield


def _chunk_path(directory, digest):
    return directory / "chunks" / digest[:2] / digest


def _flush_directory(path):
    """Make the names of the files in a directory durable."""
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write(path, data):
    with atomic_file(path) as partial:
        partial.touch(FILE_MODE)
        partial.write_bytes(data)


def _read_manifest(path):
    manifest = json.loads(path.read_bytes())
    if isinstance(manifest, dict) and manifest.get("format") == FORMAT:
        chunks = manifest.get("chunks")
        if type(manifest.get("size")) is int and isinstance(chunks, list) and chunks:
            if all(isinstance(digest, str) and DIGEST.fullmatch(digest) for digest in chunks):
                return manifest
    raise ValueError(f"{path} is not a backup manifest of format {FORMAT}")


def _backups(directory):
    """The manifests with the names that backups give them, oldest first."""
    paths = (directory / "manifests").glob("*.json")
    return sorted(path for path in paths if NAME.fullmatch(path.name))


def _new_manifest_path(directory, taken):
    """A name that sorts after all others, also when the clock has been set back."""
    if existing := _backups(directory):
        last = datetime.strptime(existing[-1].stem, NAME_FORMAT).replace(tzinfo=UTC)
        taken = max(taken, last + timedelta(microseconds=1))
    return directory / "manifests" / f"{taken.strftime(NAME_FORMAT)}.json"


def _holds(path, chunk):
    """Whether a file has exactly the content of a chunk."""
    try:
        with path.open("rb") as stream:
            return stream.read(len(chunk) + 1) == chunk
    except FileNotFoundError:
        return False


def _store_chunks(directory, stream):
    """Write the chunks of a file that are missing or damaged; return all digests and the bytes written.

    Every chunk that is reused is read, since a backup that names a damaged one could not be restored.
    """
    digests, written, folders = [], 0, set()
    while chunk := stream.read(CHUNK_BYTES):
        digest = hashlib.sha256(chunk).hexdigest()
        digests.append(digest)
        path = _chunk_path(directory, digest)
        if _holds(path, chunk):
            continue
        path.parent.mkdir(mode=DIRECTORY_MODE, exist_ok=True)
        _write(path, chunk)
        folders.add(path.parent)
        written += len(chunk)
    for folder in (*folders, directory / "chunks"):
        _flush_directory(folder)
    return digests, written


def backup(source, directory):
    """Add a backup of the database `source`; return its manifest's path and the bytes written.

    The manifest is written last, so that it never names a chunk that is not on the disk.
    """
    for folder in (directory, directory / "chunks", directory / "manifests"):
        folder.mkdir(mode=DIRECTORY_MODE, parents=True, exist_ok=True)
    with _locked(directory), staged_snapshot(source) as snapshot:
        taken = datetime.now(UTC)
        with closing(sqlite3.connect(snapshot)) as db:
            page_size = db.execute("PRAGMA page_size").fetchone()[0]
        with snapshot.open("rb") as stream:
            digests, written = _store_chunks(directory, stream)
        manifest = {
            "format": FORMAT,
            "taken": taken.isoformat(),
            "size": snapshot.stat().st_size,
            "page_size": page_size,
            "integrity_check": "ok",
            "chunks": digests,
        }
        path = _new_manifest_path(directory, taken)
        _write(path, json.dumps(manifest).encode())
        _flush_directory(path.parent)
    return path, written


def _read_chunk(directory, digest, size):
    """A chunk of `size` bytes, never reading much more than that from a file that is longer."""
    with _chunk_path(directory, digest).open("rb") as stream:
        chunk = stream.read(size + 1)
    if len(chunk) != size or hashlib.sha256(chunk).hexdigest() != digest:
        raise ValueError(f"Chunk {digest} is damaged")
    return chunk


def restore(manifest_path, output):
    """Write the database file of one backup to the new file `output`, checking every chunk.

    The directory may come from another machine, so no more than the manifest's size is written.

    An existing write-ahead log is refused, because SQLite would apply it to the restored database.
    The partial file is opened as immutable, so that SQLite creates no files beside it.
    """
    for path in (output, Path(f"{output}-wal"), Path(f"{output}-shm")):
        if path.exists():
            raise FileExistsError(f"{path} exists; restore to a new path")
    manifest = _read_manifest(manifest_path)
    directory, left = manifest_path.parent.parent, manifest["size"]
    if len(manifest["chunks"]) != (left + CHUNK_BYTES - 1) // CHUNK_BYTES:
        raise ValueError(f"The chunks of {manifest_path} do not add up to its size")
    if left > (free := shutil.disk_usage(output.absolute().parent).free):
        raise ValueError(f"{output} needs {left} bytes, and the disk has {free} free")
    with atomic_file(output) as partial:
        partial.touch(FILE_MODE)
        with partial.open("wb") as stream:
            for digest in manifest["chunks"]:
                chunk = _read_chunk(directory, digest, min(left, CHUNK_BYTES))
                stream.write(chunk)
                left -= len(chunk)
        uri = f"{partial.resolve().as_uri()}?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            check_integrity(db)


def _delete_unused(chunks, used):
    """Delete the chunks that are not in `used`, and partial files; return how many.

    Files are deleted through their open folder, and a folder that is a symbolic link is not opened, so
    nothing outside the backup directory is deleted, even if the folder is replaced meanwhile.
    """
    deleted = 0
    for folder in sorted(chunks.iterdir()) if chunks.is_dir() else ():
        try:
            opened = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except NotADirectoryError:
            continue
        try:
            for name in os.listdir(opened):
                if name.endswith(".partial") or DIGEST.fullmatch(name) and name not in used:
                    os.unlink(name, dir_fd=opened)
                    deleted += 1
        finally:
            os.close(opened)
    return deleted


def prune(directory, keep):
    """Delete all but the newest `keep` backups and unused chunks; return how many of each.

    A manifest that was given another name, of any ending, is not counted, and is kept with its
    chunks. Any other file in the manifests folder stops the run. Files that no
    backup wrote are kept too, and symbolic links are not followed.

    The kept manifests are read before anything is deleted, so that a damaged one stops the run.
    """
    if keep < 1:
        raise ValueError("At least one backup must be kept")
    if not (directory / "manifests").is_dir():
        raise ValueError(f"{directory} is not a backup directory")
    for folder in (directory / "chunks", directory / "manifests"):
        if folder.is_symlink():
            raise ValueError(f"{folder} is a symbolic link; prune the directory it belongs to")
    with _locked(directory):
        old = _backups(directory)[:-keep]
        kept = {path for path in (directory / "manifests").iterdir() if path.is_file()}.difference(old)
        used = {digest for path in kept for digest in _read_manifest(path)["chunks"]}
        for path in old:
            path.unlink()
        _flush_directory(directory / "manifests")
        unused = _delete_unused(directory / "chunks", used)
    return len(old), unused


def main(argv=None):
    """Run one command; return the process exit code."""
    parser = argparse.ArgumentParser(prog="python -m reef.chunkstore", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("backup", help="add a backup of the database to a directory")
    command.add_argument("directory", type=Path)
    command.add_argument("--db", type=Path, default=db_path())
    command = commands.add_parser("restore", help="write the database of one backup to a new file")
    command.add_argument("manifest", type=Path)
    command.add_argument("--output", type=Path, required=True)
    command = commands.add_parser("prune", help="delete old backups and the chunks only they use")
    command.add_argument("directory", type=Path)
    command.add_argument("--keep", type=int, required=True, help="how many of the newest to keep")
    args = parser.parse_args(argv)
    if args.command == "backup" and not args.db.is_file():
        parser.error(f"database file does not exist: {args.db}")
    exit_on_sigterm()
    try:
        if args.command == "backup":
            path, written = backup(args.db, args.directory)
            print(f"{path}: {written} bytes of new chunks")
        elif args.command == "restore":
            restore(args.manifest, args.output)
            print(f"{args.output}: restored")
        else:
            backups, chunks = prune(args.directory, args.keep)
            print(f"{args.directory}: {backups} backups and {chunks} chunks deleted")
    except (OSError, RuntimeError, ValueError, KeyError, sqlite3.Error) as error:
        print(f"{args.command} failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
