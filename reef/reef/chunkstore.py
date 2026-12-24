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
import sqlite3
import sys
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .backup import atomic_file, check_integrity, exit_on_sigterm, staged_snapshot
from .config import db_path

FORMAT = 1
CHUNK_BYTES = 64 * 1024
# Manifests are named by time, so that their names sort in the order of the backups.
NAME_FORMAT = "%Y%m%dT%H%M%S.%fZ"
NAME = re.compile(r"\d{8}T\d{6}\.\d{6}Z\.json")
DIGEST = re.compile(r"[0-9a-f]{64}")
# Backups hold everything the database holds, so only their owner may read them.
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
    if isinstance(manifest, dict) and manifest.get("format") == FORMAT and "size" in manifest:
        chunks = manifest.get("chunks")
        if isinstance(chunks, list) and chunks:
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


def _store_chunks(directory, stream):
    """Write the chunks of a file that are missing or cut short; return all digests and the bytes written."""
    digests, written, folders = [], 0, set()
    while chunk := stream.read(CHUNK_BYTES):
        digest = hashlib.sha256(chunk).hexdigest()
        digests.append(digest)
        path = _chunk_path(directory, digest)
        if path.exists() and path.stat().st_size == len(chunk):
            continue
        path.parent.mkdir(mode=DIRECTORY_MODE, exist_ok=True)
        _write(path, chunk)
        folders.add(path.parent)
        written += len(chunk)
    for folder in (*folders, directory / "chunks"):
        _flush_directory(folder)
    return digests, written


def backup(source, directory):
    """Add a backup of the database `source`; return its manifest's path and the bytes written."""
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
            # A snapshot that fails the check raises before it gets here.
            "integrity_check": "ok",
            "chunks": digests,
        }
        # Last, so that a manifest never names a chunk that is not on the disk.
        path = _new_manifest_path(directory, taken)
        _write(path, json.dumps(manifest).encode())
        _flush_directory(path.parent)
    return path, written


def restore(manifest_path, output):
    """Write the database file of one backup to the new file `output`, checking every chunk."""
    for path in (output, Path(f"{output}-wal"), Path(f"{output}-shm")):
        # SQLite would apply the log of another database to the restored one.
        if path.exists():
            raise FileExistsError(f"{path} exists; restore to a new path")
    manifest = _read_manifest(manifest_path)
    directory = manifest_path.parent.parent
    with atomic_file(output) as partial:
        partial.touch(FILE_MODE)
        with partial.open("wb") as stream:
            for digest in manifest["chunks"]:
                chunk = _chunk_path(directory, digest).read_bytes()
                if hashlib.sha256(chunk).hexdigest() != digest:
                    raise ValueError(f"Chunk {digest} is damaged")
                stream.write(chunk)
        if partial.stat().st_size != manifest["size"]:
            raise ValueError(f"The chunks of {manifest_path} do not add up to its size")
        # Immutable: SQLite then creates no files beside the one it reads.
        uri = f"{partial.resolve().as_uri()}?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            check_integrity(db)


def prune(directory, keep):
    """Delete all but the newest `keep` backups and unused chunks; return how many of each.

    A manifest that was given another name is not counted, and is kept with its chunks.
    """
    if keep < 1:
        raise ValueError("At least one backup must be kept")
    if not (directory / "manifests").is_dir():
        raise ValueError(f"{directory} is not a backup directory")
    with _locked(directory):
        old = _backups(directory)[:-keep]
        kept = set((directory / "manifests").glob("*.json")).difference(old)
        # Read before anything is deleted, so that a damaged manifest stops the run.
        used = {digest for path in kept for digest in _read_manifest(path)["chunks"]}
        for path in old:
            path.unlink()
        _flush_directory(directory / "manifests")
        # Includes the chunks and partial files of backups that did not finish.
        unused = [path for path in (directory / "chunks").glob("*/*") if path.name not in used]
        for path in unused:
            path.unlink()
    return len(old), len(unused)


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
