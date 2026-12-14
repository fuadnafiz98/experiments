"""Write a consistent SQLite backup to stdout, including committed WAL data."""

import os
import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path


def backup(source, output):
    # Use the database volume instead of the smaller container tmpfs.
    with tempfile.TemporaryDirectory(dir=source.parent) as temp:
        target = Path(temp) / "snapshot.sqlite3"
        with (
            closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as db,
            closing(sqlite3.connect(target)) as snapshot,
        ):
            db.backup(snapshot)
            if snapshot.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise RuntimeError("Backup integrity check failed")
        with target.open("rb") as stream:
            shutil.copyfileobj(stream, output)


if __name__ == "__main__":
    if sys.stdout.isatty():
        raise SystemExit("Redirect stdout to a new backup file")
    backup(Path(os.environ.get("REEF_DB", "data/reef.sqlite3")), sys.stdout.buffer)
