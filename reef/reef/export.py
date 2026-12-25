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

from . import bodies, operations
from .backup import atomic_file, exit_on_sigterm
from .config import db_path
from .layout import Codec, KeyUnavailable, read_layout
from .provider import ModelUnavailable
from .store import Store, encode

FORMAT = 1
# One write request of `load` ends at so many documents or bytes, whichever comes first.
LOAD_ROWS = 500
LOAD_BYTES = 32 * 1024 * 1024
# Deepest nesting of a line, as for the requests of clients. No document that Reef stores comes near.
MAX_DEPTH = 96
# A file holds the documents of an encrypted namespace in clear text: only its owner may read it.
FILE_MODE = 0o600


def _describe(db, name):
    """The first line of a namespace's file. A layout is named only if it is not the default."""
    info, layout = Store.info(db, name), read_layout(db, name)
    header = {"schema": info["wanted_schema"], "distance_metric": info["metric"], "format": FORMAT}
    if layout.shards != 1:
        header["sharding"] = {"num_shards": layout.shards}
    if layout.encrypted:
        header["encryption"] = {"mode": "customer-managed", "key_name": layout.key_name}
    header["documents"] = db.execute("SELECT count(*) FROM docs WHERE name=?", (name,)).fetchone()[0]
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
        # The JSON text of a document has no line breaks.
        output.writelines(bodies.text(codec.open(key, body)) + b"\n" for key, body in rows)
    return header["documents"]


def _parse(line):
    """The value of a line; raises ValueError also for one that is nested too deeply."""
    try:
        value = json.loads(line)
    except RecursionError:
        raise ValueError("A line is nested too deeply") from None
    # A line without that many brackets cannot be nested deeper.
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


def _prepare_target(store, name, header):
    """Create the namespace, unless it exists with the same settings and without documents.

    Returns whether it was created.
    """
    with store.transaction() as db:
        exists = Store.info(db, name, optional=True) is not None
        found = _describe(db, name) if exists else None
    if not exists:
        settings = {key: header[key] for key in ("schema", "sharding", "encryption") if key in header}
        if header["distance_metric"] is not None:
            settings["distance_metric"] = header["distance_metric"]
        store.submit(name, {"create_namespace": True, **settings})
    elif found["documents"]:
        raise ValueError(f"Namespace {name} has documents; load into a new one")
    elif found != {**header, "documents": 0}:
        raise ValueError(f"Namespace {name} exists with other settings; load into a new one")
    return not exists


def _remove(store, name, loaded):
    """Delete a namespace that load() created; return whether it is gone.

    It stays if it does not hold exactly the `loaded` documents: another client then writes to it.
    """
    try:
        with store.transaction(write=True) as db:
            if db.execute("SELECT count(*) FROM docs WHERE name=?", (name,)).fetchone()[0] != loaded:
                return False
            db.execute("DELETE FROM namespaces WHERE name=?", (name,))
            operations.forget(db, name)
    except sqlite3.Error:
        # The error that ended the load, which is about to be reported, says more.
        return False
    return True


def load(store, name, lines):
    """Write the documents of a file, given as its lines, to an empty namespace; return how many.

    If that fails, a namespace that did not exist before is deleted again.
    """
    lines = iter(lines)
    header = _read_header(next(lines, b""))
    created = _prepare_target(store, name, header)
    loaded, expected = 0, header["documents"]
    try:
        for batch in _batches(lines):
            # The limit on written bytes per second is for clients of the server.
            store.submit(name, {"upsert_rows": batch, "disable_backpressure": True})
            loaded += len(batch)
        if loaded != expected:
            raise ValueError("The input is not complete, or has lines added")
    except (ValueError, ModelUnavailable, sqlite3.Error) as error:
        if created and _remove(store, name, loaded):
            advice = "; the namespace was deleted again"
        else:
            advice = "; delete the namespace to start again" if loaded else ""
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
    # Not on stdout, which may be the file.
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
