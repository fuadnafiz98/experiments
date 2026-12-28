"""Local SQLite snapshot and offline restore. Use trusted operator-owned paths."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def check_runtime():
    v = sqlite3.sqlite_version_info
    require(v >= (3, 51, 3) or (3, 50, 7) <= v < (3, 51, 0)
            or (3, 44, 6) <= v < (3, 45, 0), "need SQLite with the WAL-reset fix")


def inspect(db):
    require(db.execute("PRAGMA integrity_check").fetchone() == ("ok",), "SQLite integrity")
    meta = db.execute("SELECT id,schema_version,generation FROM sync_meta").fetchall()
    require(len(meta) == 1 and meta[0][:2] == (1, 1)
            and isinstance(meta[0][2], bytes) and len(meta[0][2]) == 16, "store metadata")
    # Receipts must partition the room's sequence interval without gaps or overlaps.
    sql = """
    WITH ranges AS (
        SELECT room,first,last,
               lag(last,1,0) OVER (PARTITION BY room ORDER BY first) AS prev,
               typeof(request)='blob' AND length(request) BETWEEN 1 AND 128 AS valid
        FROM sync_request
    ), totals AS (
        SELECT room, count(*) AS entries, max(seq) AS head, 0 AS requests,
               0 AS tail, min(typeof(seq)='integer' AND seq>0 AND
               typeof(delta)='blob' AND length(delta)<=65536) AS valid
        FROM sync_delta GROUP BY room
        UNION ALL
        SELECT room, 0, 0, count(*), max(last),
               min(valid AND typeof(first)='integer' AND typeof(last)='integer'
                   AND first=prev+1 AND last-first BETWEEN 0 AND 255)
        FROM ranges GROUP BY room
    )
    SELECT room,sum(entries),sum(head),sum(requests),sum(tail),min(valid)
    FROM totals GROUP BY room
    """
    rooms = edits = requests = 0
    for room, count, head, receipts, tail, valid in db.execute(sql):
        require(isinstance(room, bytes) and 1 <= len(room) <= 128 and valid
                and count == head == tail and head > 0, "room log or receipt mismatch")
        rooms += 1
        edits += count
        requests += receipts
    return dict(generation=meta[0][2].hex(), rooms=rooms, edits=edits, requests=requests)


def checksum(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def sync_path(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def copy_store(source, target, restore=False):
    check_runtime()
    source = Path(source).resolve(strict=True)
    target = Path(target)
    info = None
    if restore:
        info = json.loads((source/'READY.json').read_text())
        require(info['kind'] == 'snapshot', 'expected a snapshot')
        source = source/'store.db'
        require(checksum(source) == info['sha256'], 'snapshot digest mismatch')
    # Never overwrite a running database. A directory without READY.json is incomplete.
    target.mkdir(mode=0o700, exist_ok=False)
    stage = target/'partial.db'
    uri = source.as_uri() + '?mode=ro' + ('&immutable=1' if restore else '')
    deadline = time.monotonic() + 300

    def progress(status, remaining, total):
        if time.monotonic() > deadline:
            raise TimeoutError('backup exceeded five minutes')

    with closing(sqlite3.connect(uri, uri=True)) as src, closing(sqlite3.connect(stage)) as dest:
        src.backup(dest, pages=256, progress=progress, sleep=0.05)
        require(dest.execute('PRAGMA journal_mode=DELETE').fetchone()==('delete',),
                'snapshot must be self-contained')
        stats = inspect(dest)
        if restore:
            require(stats == info['store'], 'snapshot manifest mismatch')
            with dest:
                dest.execute("UPDATE sync_meta SET generation=? WHERE id=1",
                             (secrets.token_bytes(16),))
            stats = inspect(dest)
            require(stats['generation'] != info['store']['generation'], 'generation reused')

    sync_path(stage)
    final = target/'store.db'
    stage.rename(final)
    manifest = dict(kind='restore' if restore else 'snapshot',
                    completed=datetime.now(timezone.utc).isoformat(),
                    sqlite=sqlite3.sqlite_version, store=stats, sha256=checksum(final))
    if restore:
        manifest['previous_generation'] = info['store']['generation']
    temp = target/'manifest.tmp'
    temp.write_text(json.dumps(manifest, indent=2)+'\n')
    sync_path(temp)
    sync_path(target)
    temp.rename(target/'READY.json')
    sync_path(target)
    sync_path(target.parent)
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['snapshot', 'restore'])
    parser.add_argument('source', help='live DB file for snapshot, sealed directory for restore')
    parser.add_argument('destination', help='new directory in a trusted local parent')
    args = parser.parse_args()
    print(json.dumps(copy_store(args.source, args.destination, args.action == 'restore'), indent=2))
