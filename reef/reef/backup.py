"""Write a consistent SQLite backup to stdout or to --output, including committed WAL data."""

import argparse
import os
import shutil
import signal
import sqlite3
import sys
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path

from .config import db_path

# Staging directories beside the database are named <prefix><pid>-<random>.
STAGING_PREFIX = ".reef-backup-"
# Exit status after SIGTERM, matching the shell convention 128 + signal number.
TERMINATED_EXIT_CODE = 128 + signal.SIGTERM


def check_integrity(db):
    """Raise RuntimeError unless the opened database is intact."""
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise RuntimeError("Backup integrity check failed")


def _snapshot(source, target):
    """Copy the database into `target` with the online backup API and check its integrity."""
    with (
        closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as db,
        closing(sqlite3.connect(target)) as snapshot,
    ):
        db.backup(snapshot)
        check_integrity(snapshot)


def _process_alive(pid):
    """Whether a process with this id exists (it may belong to another user)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def remove_stale_staging(directory):
    """Delete staging directories left by backups whose process no longer runs."""
    for entry in Path(directory).glob(f"{STAGING_PREFIX}*"):
        owner = entry.name.removeprefix(STAGING_PREFIX).split("-", 1)[0]
        if entry.is_dir() and owner.isdigit() and not _process_alive(int(owner)):
            shutil.rmtree(entry, ignore_errors=True)


@contextmanager
def staged_snapshot(source):
    """The path of a checked snapshot of `source`, which exists only inside the `with` block."""
    remove_stale_staging(source.parent)
    # Use the database volume instead of the smaller container tmpfs.
    prefix = f"{STAGING_PREFIX}{os.getpid()}-"
    with tempfile.TemporaryDirectory(prefix=prefix, dir=source.parent) as temp:
        target = Path(temp) / "snapshot.sqlite3"
        _snapshot(source, target)
        yield target


def backup(source, output):
    """Stream a checked snapshot of `source` to the binary file object `output`."""
    with staged_snapshot(source) as target, target.open("rb") as stream:
        shutil.copyfileobj(stream, output)


@contextmanager
def atomic_file(destination):
    """A path to write; it is flushed and renamed to `destination` unless the block fails."""
    partial = destination.with_name(f"{destination.name}.partial")
    # A killed run may have left one, which SQLite would refuse to write to.
    partial.unlink(missing_ok=True)
    try:
        yield partial
        with partial.open("rb+") as stream:
            os.fsync(stream.fileno())
        os.replace(partial, destination)
    finally:
        partial.unlink(missing_ok=True)


def backup_to_file(source, destination):
    """Write a checked snapshot to `destination` atomically; a failed run leaves no file there."""
    with atomic_file(destination) as partial:
        _snapshot(source, partial)


def exit_on_sigterm():
    """Turn SIGTERM into SystemExit so context managers remove staged and partial files."""

    def leave(signum, frame):
        raise SystemExit(TERMINATED_EXIT_CODE)

    signal.signal(signal.SIGTERM, leave)


def main(argv=None):
    """Write a consistent copy of REEF_DB to stdout or --output; return the exit code."""
    parser = argparse.ArgumentParser(prog="python -m reef.backup", description=__doc__)
    parser.add_argument("--output", type=Path, help="write here instead of stdout (atomic rename)")
    args = parser.parse_args(argv)
    source = Path(db_path())
    if not source.is_file():
        parser.error(f"database file does not exist: {source}")
    exit_on_sigterm()
    if args.output is not None:
        backup_to_file(source, args.output)
        return 0
    if sys.stdout.isatty():
        parser.error("Redirect stdout to a new backup file or use --output")
    backup(source, sys.stdout.buffer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
