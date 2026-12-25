"""Write a namespace to a file, or load such a file: python -m reef.export dump|load NAMESPACE.

The file is JSON, one value per line: first the namespace's schema and settings with the number of
its documents, then the documents in the order of their ids written as text, exactly as they are
stored. All of it is read from one snapshot, whatever is written meanwhile.
"""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from . import bodies, index, operations
from .backup import atomic_file, exit_on_sigterm
from .config import db_path
from .layout import Codec, KeyUnavailable, read_layout
from .provider import ModelUnavailable
from .store import Store, encode

FORMAT = 1
LOAD_ROWS = 500
LOAD_BYTES = 32 * 1024 * 1024
MAX_DEPTH = 96
FILE_MODE = 0o600
REPORTED = (OSError, ValueError, KeyUnavailable, ModelUnavailable, sqlite3.Error)


def _count(db, name):
    return db.execute("SELECT count(*) FROM docs WHERE name=?", (name,)).fetchone()[0]


def _describe(db, name):
    """The first line of a namespace's file. A layout is named only if it is not the default."""
    info, layout = Store.info(db, name), read_layout(db, name)
    header = {"schema": info["wanted_schema"], "distance_metric": info["metric"], "format": FORMAT}
    if layout.shards != 1:
        header["sharding"] = {"num_shards": layout.shards}
    if layout.encrypted:
        header["encryption"] = {"mode": "customer-managed", "key_name": layout.key_name}
    header["documents"] = _count(db, name)
    return header


def dump(store, name, output):
    """Write a namespace to the binary file object `output`; return the number of documents."""
    with store.transaction() as db:
        header = _describe(db, name)
        codec = Codec(read_layout(db, name), store.keys)
        output.write(encode(header) + b"\n")
        rows = db.execute(
            "SELECT key,body FROM docs JOIN payloads USING(pid) WHERE name=? ORDER BY key", (name,)
        )
        output.writelines(bodies.text(codec.open(key, body)) + b"\n" for key, body in rows)
    return header["documents"]


def _parse(line):
    """The value of a line; raises ValueError also for one that is nested too deeply."""
    try:
        value = json.loads(line)
    except RecursionError:
        raise ValueError("A line is nested too deeply") from None
    level = [value] if line.count(b"[") + line.count(b"{") > MAX_DEPTH else []
    for _ in range(MAX_DEPTH + 1):
        level = [
            child
            for item in level
            for child in (item.values() if isinstance(item, dict) else item)
            if isinstance(child, (dict, list))
        ]
    if level:
        raise ValueError("A line is nested too deeply")
    return value


def _read_header(line):
    try:
        header = _parse(line)
    except ValueError:
        header = None
    required = {"schema", "distance_metric", "format", "documents"}
    if (
        not isinstance(header, dict)
        or not required <= header.keys() <= required | {"sharding", "encryption"}
        or header["format"] != FORMAT
        or type(header["documents"]) is not int
    ):
        raise ValueError(f"The input is not a namespace file of format {FORMAT}")
    return header


def _batches(lines):
    """Lists of parsed documents, each of a size for one write request."""
    batch, size = [], 0
    for line in lines:
        batch.append(_parse(line))
        size += len(line)
        if len(batch) == LOAD_ROWS or size >= LOAD_BYTES:
            yield batch
            batch, size = [], 0
    if batch:
        yield batch


RECORD = "SELECT schema_json,metric,updated,last_write_at FROM namespaces WHERE name=?"


def _check_target(store, name, header):
    """Refuse a namespace that has documents or other settings; return its RECORD, None if absent."""
    with store.transaction() as db:
        if Store.info(db, name, optional=True) is None:
            return None
        found, record = _describe(db, name), tuple(db.execute(RECORD, (name,)).fetchone())
    if found["documents"]:
        raise ValueError(f"Namespace {name} has documents; load into a new one")
    if found != {**header, "documents": 0}:
        raise ValueError(f"Namespace {name} exists with other settings; load into a new one")
    return record


def _create(store, name, header):
    settings = {key: header[key] for key in ("schema", "sharding", "encryption") if key in header}
    if header["distance_metric"] is not None:
        settings["distance_metric"] = header["distance_metric"]
    store.submit(name, {"create_namespace": True, **settings})


def _undo(store, name, record, sent):
    """Take back a load that may have stored up to `sent` documents; return whether that worked.

    Without the `record` of an earlier namespace the load created it, and it is deleted. Nothing
    changes if there are more documents than were sent: another client then writes to it.
    """
    try:
        with store.transaction(write=True) as db:
            if _count(db, name) > sent:
                return False
            if record is None:
                db.execute("DELETE FROM namespaces WHERE name=?", (name,))
                operations.forget(db, name)
            elif Store.info(db, name, optional=True) is not None:
                db.execute("DELETE FROM docs WHERE name=?", (name,))
                db.execute(
                    """UPDATE namespaces SET schema_json=?,metric=?,updated=?,last_write_at=?
                    WHERE name=?""",
                    (*record, name),
                )
                index.rebuild(store, db, name)
    except sqlite3.Error:
        return False
    return True


def load(store, name, lines):
    """Write the documents of a file, given as its lines, to an empty namespace; return how many.

    If that fails or is interrupted, a namespace that did not exist before is deleted again, and one
    that did is empty again. The documents are counted at the end, since a repeated line replaces
    its first document and can hide a lost one. Backpressure is off, as the limit on written bytes
    per second is for clients of the server.
    """
    lines = iter(lines)
    header = _read_header(next(lines, b""))
    record = _check_target(store, name, header)
    exists = record is not None
    loaded, sent, expected = 0, 0, header["documents"]
    try:
        if not exists:
            _create(store, name, header)
            exists = True
        for batch in _batches(lines):
            sent = loaded + len(batch)
            store.submit(name, {"upsert_rows": batch, "disable_backpressure": True})
            loaded = sent
        if loaded != expected:
            raise ValueError("The input is not complete, or has lines added")
        with store.transaction() as db:
            if _count(db, name) != loaded:
                raise ValueError("The input has a document ID twice, or another client wrote meanwhile")
    except BaseException as error:
        if not exists and isinstance(error, ValueError):
            raise
        undone = _undo(store, name, record, loaded if isinstance(error, ValueError) else sent)
        if not isinstance(error, REPORTED):
            raise
        if undone and record is None:
            advice = "; the namespace was deleted again"
        elif undone:
            advice = "; they were deleted again" if loaded else ""
        else:
            advice = "; delete the namespace to start again" if loaded or record is None else ""
        raise ValueError(f"{error} ({loaded} of {expected} documents loaded{advice})") from error
    return loaded


def main(argv=None):
    """Run `dump` or `load` on a database file; return the process exit code."""
    parser = argparse.ArgumentParser(prog="python -m reef.export", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("dump", help="write a namespace to stdout or --output")
    command.add_argument("--output", type=Path, help="write here instead (atomic rename)")
    command.add_argument("namespace")
    command.add_argument("--db", type=Path, default=db_path())
    command = commands.add_parser("load", help="read a file from stdin or --input into a namespace")
    command.add_argument("--input", type=Path, help="read this file instead")
    command.add_argument("namespace")
    command.add_argument("--db", type=Path, default=db_path())
    args = parser.parse_args(argv)
    if not args.db.is_file():
        parser.error(f"database file does not exist: {args.db}")
    exit_on_sigterm()
    try:
        if args.command == "dump":
            count = _dump_to(args.output, Store(args.db, read_only=True), args.namespace)
        elif args.input is None:
            count = load(Store(args.db), args.namespace, sys.stdin.buffer)
        else:
            with args.input.open("rb") as stream:
                count = load(Store(args.db), args.namespace, stream)
    except (OSError, ValueError, KeyUnavailable, sqlite3.Error) as error:
        print(f"{args.command} failed: {error}", file=sys.stderr)
        return 1
    print(f"{args.namespace}: {count} documents", file=sys.stderr)
    return 0


def _dump_to(path, store, name):
    """Dump to a new file at `path`, or to stdout if it is None."""
    if path is None:
        count = dump(store, name, sys.stdout.buffer)
        sys.stdout.buffer.flush()
        return count
    with atomic_file(path) as partial:
        partial.touch(FILE_MODE)
        with partial.open("wb") as stream:
            return dump(store, name, stream)


if __name__ == "__main__":
    sys.exit(main())
