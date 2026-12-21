"""Background startup work and offline space maintenance.

`Startup` runs pending-operation recovery and index backfill on one daemon thread after the
server starts listening. The command line reclaims space and prints storage statistics:

    python -m reef.maintenance stats [--db PATH]
    python -m reef.maintenance vacuum [--db PATH]
"""

import argparse
import fcntl
import logging
import os
import shutil
import sqlite3
import sys
import threading
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from . import index, operations
from .config import db_path, env_int
from .store import AUTO_VACUUM_INCREMENTAL

logger = logging.getLogger(__name__)

# PRAGMA auto_vacuum values by name.
AUTO_VACUUM_NAMES = {0: "none", 1: "full", 2: "incremental"}

# Startup states reported by /healthz (x-reef-startup) and /metrics.
RUNNING = "running"
DONE = "done"


def _file_size(path):
    """Size of a file in bytes, 0 when it does not exist."""
    try:
        return os.path.getsize(path)
    except FileNotFoundError:
        return 0


def storage_stats(path):
    """Database, WAL, free-page and free-disk bytes of a database file, read without writing."""
    path = Path(path)
    stats = {
        "database_bytes": _file_size(path),
        "wal_bytes": _file_size(f"{path}-wal"),
        "disk_free_bytes": shutil.disk_usage(path.parent).free,
        "freelist_bytes": 0,
    }
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            pages = db.execute("PRAGMA freelist_count").fetchone()[0]
            stats["freelist_bytes"] = pages * db.execute("PRAGMA page_size").fetchone()[0]
    except sqlite3.Error:
        logger.warning("could not read the free page count of %s", path, exc_info=True)
    return stats


class Startup:
    """Recovery and backfill on a background thread, stoppable between namespaces and operations."""

    def __init__(self, store):
        self.store = store
        self._stop = threading.Event()
        self._done = threading.Event()
        self._thread = None

    @property
    def state(self):
        """RUNNING until the work has finished (or stopped), then DONE."""
        return DONE if self._done.is_set() else RUNNING

    def start(self):
        """Start the background thread (once)."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="reef-startup", daemon=True)
            self._thread.start()

    def _run(self):
        """Recover pending operations, then backfill indexes; failures are logged, never raised."""
        started = time.monotonic()
        try:
            operations.recover(self.store, self._stop)
            index.backfill(self.store, self._stop)
        except Exception:
            logger.exception("startup recovery or index backfill failed; queries fall back to scans")
        finally:
            self._done.set()
        logger.info("startup work finished in %.1f s", time.monotonic() - started)

    def wait(self, timeout=None):
        """Block until the startup work is done; return whether it is."""
        return self._done.wait(timeout)

    def stop(self, timeout):
        """Ask the work to stop after the current namespace and wait up to `timeout` seconds."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            if self._thread.is_alive():
                logger.warning("startup work still running after %.1f s; abandoning it", timeout)


# Free pages released per incremental_vacuum step after a namespace or index is deleted.
DEFAULT_RECLAIM_PAGES = 2048
# Pause between reclaim steps so writers waiting for the SQLite lock can take it.
RECLAIM_PAUSE_SECONDS = 0.01
# How long one reclaim step waits for the write lock before giving up until the next delete.
RECLAIM_LOCK_TIMEOUT_SECONDS = 1.0
_reclaiming = threading.Lock()


def reclaim_pages():
    """Pages per reclaim step from REEF_RECLAIM_PAGES (default DEFAULT_RECLAIM_PAGES)."""
    return env_int("REEF_RECLAIM_PAGES", DEFAULT_RECLAIM_PAGES, minimum=1)


def reclaim(path, pages=None):
    """Return free pages to the file system in bounded incremental_vacuum steps; return pages freed.

    Only databases created with auto_vacuum=INCREMENTAL (new databases, or after `vacuum`) can
    shrink this way; for others this does nothing. Each step is its own short write transaction.
    """
    pages = pages or reclaim_pages()
    if not _reclaiming.acquire(blocking=False):
        return 0  # Another reclaim is running and will continue to an empty freelist.
    freed = 0
    try:
        with closing(sqlite3.connect(path, timeout=RECLAIM_LOCK_TIMEOUT_SECONDS)) as db:
            if db.execute("PRAGMA auto_vacuum").fetchone()[0] != AUTO_VACUUM_INCREMENTAL:
                return 0
            while (free := db.execute("PRAGMA freelist_count").fetchone()[0]) > 0:
                db.execute(f"PRAGMA incremental_vacuum({pages})").fetchall()
                freed += free - db.execute("PRAGMA freelist_count").fetchone()[0]
                time.sleep(RECLAIM_PAUSE_SECONDS)
    except sqlite3.Error:
        logger.warning("reclaiming free pages of %s stopped after %d pages", path, freed, exc_info=True)
    finally:
        _reclaiming.release()
    return freed


def namespace_counts(db):
    """(namespace, document count) for every namespace, by name."""
    return db.execute(
        """SELECT namespaces.name, count(docs.key) FROM namespaces
        LEFT JOIN docs ON docs.name=namespaces.name GROUP BY namespaces.name ORDER BY namespaces.name"""
    ).fetchall()


def print_stats(path, out):
    """Write storage sizes, the auto_vacuum mode and per-namespace document counts to `out`."""
    stats = storage_stats(path)
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        mode = db.execute("PRAGMA auto_vacuum").fetchone()[0]
        counts = namespace_counts(db)
    for field, value in stats.items():
        print(f"{field}: {value}", file=out)
    print(f"auto_vacuum: {AUTO_VACUUM_NAMES.get(mode, mode)}", file=out)
    print(f"namespaces: {len(counts)}", file=out)
    for name, count in counts:
        print(f"  {name}: {count} documents", file=out)


class VacuumRefused(RuntimeError):
    """The database cannot be vacuumed now (server running or not enough free disk)."""


def vacuum(path):
    """Rewrite the database compactly beside itself and swap it in; the server must be stopped.

    Takes the server's `<db>.lock`, so a running server makes this fail instead of racing it.
    The copy is made with VACUUM INTO next to the database (not in the small container /tmp),
    switched to auto_vacuum=INCREMENTAL so later deletes can shrink it, checked, then renamed
    over the original. Returns (bytes before, bytes after).
    """
    path = Path(path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Database file does not exist: {path}")
    # Store instances share a process-local claim. Maintenance must exclude
    # even a server hosted by the calling Python process.
    with open(f"{path}.lock", "a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise VacuumRefused("stop the server before running vacuum") from None
        with TemporaryDirectory(dir=path.parent, prefix=".reef-vacuum-") as directory:
            return _compact(path, Path(directory) / "copy.db")


def _compact(path, compact):
    """Build and verify a private copy under the offline lock before replacing the original."""
    before = storage_stats(path)
    needed = before["database_bytes"] - before["freelist_bytes"] + before["wal_bytes"]
    if before["disk_free_bytes"] < needed:
        raise VacuumRefused(f"vacuum needs about {needed} free bytes beside {path}")
    with closing(sqlite3.connect(path, timeout=0)) as db:
        busy, _, _ = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if busy:
            raise VacuumRefused("close active database readers and writers before running vacuum")
        db.execute("PRAGMA auto_vacuum=INCREMENTAL")
        db.execute("VACUUM INTO ?", (str(compact),))
    with closing(sqlite3.connect(compact)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RuntimeError("Integrity check of the vacuumed copy failed")
        db.execute("PRAGMA journal_mode=WAL")
    os.chmod(compact, path.stat().st_mode & 0o777)
    with open(compact, "rb+") as stream:
        os.fsync(stream.fileno())
    # SQLite owns the source sidecars. Do not detach a live WAL from its database.
    if any(Path(f"{path}{suffix}").exists() for suffix in ("-wal", "-shm")):
        raise VacuumRefused("close remaining SQLite connections before running vacuum")
    os.replace(compact, path)
    return before["database_bytes"], path.stat().st_size


def main(argv=None):
    """Run the stats or vacuum command; return the exit code."""
    parser = argparse.ArgumentParser(
        prog="python -m reef.maintenance", description=__doc__.split("\n")[0]
    )
    parser.add_argument("command", choices=("stats", "vacuum"))
    parser.add_argument("--db", type=Path, default=None, help="database path (default: REEF_DB)")
    args = parser.parse_args(argv)
    path = args.db or Path(db_path())
    if not path.is_file():
        parser.error(f"database file does not exist: {path}")
    if args.command == "stats":
        print_stats(path, sys.stdout)
        return 0
    try:
        before, after = vacuum(path)
    except VacuumRefused as exc:
        print(f"vacuum refused: {exc}", file=sys.stderr)
        return 1
    print(f"vacuum: {before} -> {after} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
