"""Check or rebuild the derived index of a Reef database: python -m reef.index check|rebuild."""

import argparse
import sqlite3
import sys
from pathlib import Path

from .config import db_path
from .index import TABLES, read_meta, rebuild, verify
from .store import Store


def main(argv=None):
    """Run `check` or `rebuild` on a database file; return the process exit code."""
    parser = argparse.ArgumentParser(prog="python -m reef.index", description=__doc__)
    parser.add_argument("command", choices=["check", "rebuild"])
    parser.add_argument("--db", type=Path, default=db_path())
    parser.add_argument("--namespace")
    args = parser.parse_args(argv)
    if not args.db.is_file():
        parser.error(f"database file does not exist: {args.db}")
    if args.command == "check":
        try:
            return _check(Store(args.db, read_only=True), args.namespace)
        except sqlite3.DatabaseError as error:
            print(f"{args.db}: cannot be checked: {error}")
            return 1
    store = Store(args.db)
    names = _selected_namespaces(store, args.namespace)
    if names is None:
        return 1
    for name in names:
        # One write transaction per namespace: other writers wait until it finishes.
        with store.transaction(write=True) as db:
            rebuild(store, db, name)
            state = "rebuilt" if read_meta(db, name) else "not indexed (encrypted or disabled)"
        print(f"{name}: {state}")
    return 0


def _selected_namespaces(store, namespace):
    """All namespace names, or just `namespace`; None (after printing why) if it does not exist."""
    with store.transaction() as db:
        names = [row[0] for row in db.execute("SELECT name FROM namespaces ORDER BY name")]
    if namespace is None:
        return names
    if namespace not in names:
        print(f"{namespace}: no such namespace")
        return None
    return [namespace]


def _outdated_tables(db):
    """Index tables or columns missing from a database written by an older Reef version."""
    missing = []
    # `changes` is maintained by triggers, so it is not among the copied TABLES fields.
    for table, fields in {**TABLES, "index_meta": TABLES["index_meta"] + ",changes"}.items():
        found = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
        missing.extend(f"{table}.{field}" for field in fields.split(",") if field not in found)
    return missing


def _check(store, namespace):
    """Verify the index of a read-only store; return the process exit code."""
    with store.transaction() as db:
        missing = _outdated_tables(db)
    if missing:
        print(
            f"index tables predate this version (missing {', '.join(missing[:3])}); "
            "start the server once or run rebuild to upgrade"
        )
        return 1
    names = _selected_namespaces(store, namespace)
    if names is None:
        return 1
    problems = []
    for name in names:
        with store.transaction() as db:
            problems.extend(verify(store, db, name))
    for problem in problems:
        print(problem)
    print(f"{len(names)} namespaces checked, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
