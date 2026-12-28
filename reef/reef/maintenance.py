"""Background startup work and offline space maintenance.

`Startup` runs pending-operation recovery and index backfill on one daemon thread after the server
starts listening, and starts the worker that maintains the indexes from then on. The command line
reclaims space and prints storage statistics:

    python -m reef.maintenance stats [--db PATH]
    python -m reef.maintenance vacuum [--db PATH]
    python -m reef.maintenance rewrite

The last one runs the command of rewrite.py. A reclaim step releases at least MIN_RECLAIM_PAGES
unless REEF_RECLAIM_PAGES is lower, and pauses in between so that waiting writers can take the lock.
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
from contextlib import closing, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

from . import builder, index, ivf, metrics, operations
from .config import db_path, env_int
from .store import AUTO_VACUUM_INCREMENTAL
from .worker import AGAIN, BUILD, DROP, MAINTAIN, RECLAIM, RETRY_SECONDS, Worker, is_busy, next_size

logger = logging.getLogger(__name__)

AUTO_VACUUM_NAMES = {0: "none", 1: "full", 2: "incremental"}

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
    """Recovery and backfill on a background thread, stoppable between operations and build steps.

    `worker` runs the background jobs of the store from the start to the stop.
    """

    def __init__(self, store):
        self.store = store
        jobs = {
            MAINTAIN: self._maintain,
            RECLAIM: self._reclaim,
            BUILD: self._build,
            DROP: self._drop,
        }
        self.worker = Worker(store, jobs, self._gauges)
        self._stop = threading.Event()
        self._done = threading.Event()
        self._thread = None
        self._switching = threading.Lock()

    @property
    def state(self):
        """RUNNING until the work has finished, then DONE; not if it stopped with namespaces left."""
        return DONE if self._done.is_set() and not index.backfill_left(self.store) else RUNNING

    def _gauges(self):
        help_text = "Namespaces that the startup backfill has yet to check or index"
        return [("reef_index_backfill_namespaces_left", help_text, index.backfill_left(self.store))]

    def start(self):
        """Start the worker and the background thread unless they run; again after a stop."""
        with self._switching:
            self.worker.start()
            if self._thread is not None:
                return
            self._stop, self._done = threading.Event(), threading.Event()
            self._thread = threading.Thread(
                target=self._run, args=(self._stop, self._done), name="reef-startup", daemon=True
            )
            self._thread.start()

    def _run(self, stop, done):
        """Go on removing deleted namespaces, recover pending operations, then backfill indexes.

        What fails is logged and tried again, after pauses that grow; queries scan meanwhile.
        """
        started, pause = time.monotonic(), RETRY_SECONDS
        tasks = [
            self._resume_drops,
            lambda: operations.recover(self.store, stop),
            lambda: index.backfill(self.store, stop),
        ]
        try:
            while tasks and not stop.is_set():
                tasks = [task for task in tasks if not self._succeeds(task)]
                if tasks:
                    stop.wait(pause)
                    pause = min(2 * pause, index.MAX_RETRY_SECONDS)
        finally:
            done.set()
        ended = "stopped after" if stop.is_set() else "finished in"
        logger.info("startup work %s %.1f s", ended, time.monotonic() - started)

    @staticmethod
    def _succeeds(task):
        try:
            task()
        except Exception:
            logger.exception("startup recovery or index backfill failed; will retry")
            return False
        return True

    def wait(self, timeout=None):
        """Block until the startup work is done; return whether it is."""
        return self._done.wait(timeout)

    def stop(self, timeout):
        """Ask the work to stop after its current step and wait up to `timeout` seconds.

        A step that waits for a write lock held by another process does not notice the stop: SQLite
        does not end that wait when interrupted. The thread is then abandoned and ends by itself.
        """
        with self._switching:
            deadline = time.monotonic() + timeout
            self._stop.set()
            self.worker.cancel()
            if self._thread is not None:
                self._thread.join(timeout)
                if self._thread.is_alive():
                    logger.warning("startup work still running after %.1f s; abandoning it", timeout)
                self._thread = None
            self.worker.stop(max(0.0, deadline - time.monotonic()))

    def _maintain(self, name, stop):
        metrics.inc("reef_index_maintenance_runs_total")
        ivf.run_maintenance(self.store, name, stop)

    def _build(self, name, stop):
        return builder.run_sets(self.store, name, stop, self.worker.make_way)

    def _resume_drops(self):
        """Queue the deleted namespaces whose rows an earlier process did not finish removing."""
        for name in builder.dropped(self.store):
            self.worker.submit(DROP, name)

    def _drop(self, name, stop):
        """Remove the rows of a deleted namespace; the space of the last ones is returned after it."""

        def make_way():
            return self.worker.make_way((MAINTAIN, BUILD))

        ended = builder.finish_drop(self.store, name, stop, make_way)
        if ended is True:
            self.worker.submit(RECLAIM)
        return ended

    def _reclaim(self, name, stop):
        """Return the free pages of the whole database; the job names no namespace."""
        ended = None

        def make_way():
            nonlocal ended
            ended = AGAIN if self.worker.make_way() else None
            return ended is AGAIN

        turn = self.store.write_queue.turn
        freed = reclaim_steps(self.store.path, reclaim_pages(), turn, stop, make_way)
        if freed:
            logger.info("returned %d free pages of %s to the file system", freed, self.store.path)
        return ended


FIRST_RECLAIM_PAGES = 512
DEFAULT_RECLAIM_PAGES = 2048
MIN_RECLAIM_PAGES = 64
RECLAIM_PAUSE_SECONDS = 0.01
RECLAIM_LOCK_TIMEOUT_SECONDS = 1.0
RECLAIM_ATTEMPTS = 5
_reclaiming = threading.Lock()
_retrying = threading.Lock()


def reclaim_pages():
    """Most pages per reclaim step, from REEF_RECLAIM_PAGES (default DEFAULT_RECLAIM_PAGES)."""
    return env_int("REEF_RECLAIM_PAGES", DEFAULT_RECLAIM_PAGES, minimum=1)


def reclaim_steps(path, pages, turn=nullcontext, stop=None, make_way=None):
    """Return free pages to the file system, at most `pages` per step; return pages freed.

    Only databases with auto_vacuum=INCREMENTAL can shrink this way; for others this does nothing.
    Each step is a short write transaction inside `turn()`; none begins once `stop` is set or, after
    the first, once `make_way` returns true. The checkpoint between steps shrinks the file. Raises
    sqlite3.Error when a step fails or finds the write lock taken.
    """
    if not _reclaiming.acquire(blocking=False):
        return 0
    freed, size = 0, min(FIRST_RECLAIM_PAGES, pages)
    try:
        with closing(sqlite3.connect(path, timeout=RECLAIM_LOCK_TIMEOUT_SECONDS)) as db:
            if db.execute("PRAGMA auto_vacuum").fetchone()[0] != AUTO_VACUUM_INCREMENTAL:
                return 0
            db.execute("PRAGMA wal_autocheckpoint=0").fetchall()
            while (free := db.execute("PRAGMA freelist_count").fetchone()[0]) > 0:
                if stop is not None and stop.is_set():
                    break
                if make_way is not None and freed and make_way():
                    break
                with turn():
                    started = time.monotonic()
                    db.execute(f"PRAGMA incremental_vacuum({size})").fetchall()
                    held = time.monotonic() - started
                freed += min(size, free)
                size = next_size(RECLAIM, size, held, least=MIN_RECLAIM_PAGES, most=pages)
                db.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchall()
                time.sleep(RECLAIM_PAUSE_SECONDS)
    finally:
        _reclaiming.release()
    return freed


def reclaim(path, pages=None):
    """Return free pages like reclaim_steps, but log an error and give up until the next delete.

    It tries again after pauses that double while the database is busy, RECLAIM_ATTEMPTS times in all.
    Only one call waits like that; others leave the pages to it.
    """
    pages, pause = pages or reclaim_pages(), RETRY_SECONDS
    try:
        return reclaim_steps(path, pages)
    except sqlite3.Error as error:
        if not is_busy(error):
            logger.warning("reclaiming free pages of %s stopped", path, exc_info=True)
            return 0
    if not _retrying.acquire(blocking=False):
        return 0
    try:
        for _ in range(RECLAIM_ATTEMPTS - 1):
            logger.info("reclaiming free pages of %s found the database busy; will retry", path)
            time.sleep(pause)
            pause *= 2
            try:
                return reclaim_steps(path, pages)
            except sqlite3.Error as error:
                if not is_busy(error):
                    logger.warning("reclaiming free pages of %s stopped", path, exc_info=True)
                    return 0
    finally:
        _retrying.release()
    logger.warning("reclaiming free pages of %s gave up; the database stayed busy", path)
    return 0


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

    It takes the server's `<db>.lock`, so it fails while a server runs, even one in the calling
    process. The copy is made next to the database, as the /tmp of a container may be too small,
    gets auto_vacuum=INCREMENTAL so that later deletes can shrink it, and is checked before it
    replaces the original. Returns (bytes before, bytes after).
    """
    path = Path(path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Database file does not exist: {path}")
    with open(f"{path}.lock", "a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise VacuumRefused("stop the server before running vacuum") from None
        with TemporaryDirectory(dir=path.parent, prefix=".reef-vacuum-") as directory:
            return _compact(path, Path(directory) / "copy.db")


def _compact(path, compact):
    """Build and verify a private copy under the offline lock before replacing the original.

    A source with -wal or -shm files is refused, as a live log must not be detached from its
    database.
    """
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
    if any(Path(f"{path}{suffix}").exists() for suffix in ("-wal", "-shm")):
        raise VacuumRefused("close remaining SQLite connections before running vacuum")
    os.replace(compact, path)
    return before["database_bytes"], path.stat().st_size


def main(argv=None):
    """Run the stats, vacuum or rewrite command; return the exit code."""
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["rewrite"]:
        from .rewrite import main as rewrite

        return rewrite(argv[1:])
    parser = argparse.ArgumentParser(
        prog="python -m reef.maintenance", description=__doc__.split("\n")[0]
    )
    parser.add_argument("command", choices=("stats", "vacuum", "rewrite"))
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
