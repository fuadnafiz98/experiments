"""Durable asynchronous copies and recall evaluations. Completion and publication share a transaction."""

import json
import logging
import secrets
import sqlite3
import time
from contextlib import contextmanager

from . import index, metrics, recall
from .admission import QueryBusy
from .config import env_int
from .deadline import QueryTimeout
from .layout import Codec, KeyUnavailable, Layout, read_layout
from .source import QueryTooLarge
from .store import Missing, check_name, encode, normalize_copy, now


def enqueue(store, name, body):
    """Validate and queue an asynchronous copy; return its operation token."""
    check_name(name)
    if "copy_from_namespace" not in body or body.keys() - {
        "copy_from_namespace",
        "sharding",
        "encryption",
        "create_namespace",
        "disable_backpressure",
    }:
        raise ValueError("Expected a standalone copy request")
    body = normalize_copy(body)
    check_name(body["copy_from_namespace"])
    return _schedule(store, name, body, "copy")


DEFAULT_MAX_PENDING_RECALLS = 4
# Finished operations are kept this long for polling, then expired.
OPERATION_TTL_SECONDS = 3600
# Random bytes in an operation token.
TOKEN_BYTES = 24


def schedule_recall(store, name, body):
    """Validate and queue an asynchronous recall; at most REEF_MAX_PENDING_RECALLS per namespace."""
    recall.validate(body)
    return _schedule(store, name, body, "recall")


def _check_pending_recalls(db, name):
    """Raise QueryBusy when the namespace already has the maximum number of queued recalls."""
    limit = env_int("REEF_MAX_PENDING_RECALLS", DEFAULT_MAX_PENDING_RECALLS, minimum=1)
    queued = db.execute(
        """SELECT count(*) FROM pending JOIN operations USING(token)
        WHERE operations.name=? AND json_extract(pending.body, '$.recall') IS NOT NULL""",
        (name,),
    ).fetchone()[0]
    if queued >= limit:
        raise QueryBusy(f"Namespace already has {limit} pending recall operations")


class LifetimeChanged(ValueError):
    """A pending operation cannot publish against its original namespace lifetimes."""


def _lifetime(db, name):
    row = db.execute("SELECT generation FROM namespace_lifetimes WHERE name=?", (name,)).fetchone()
    return row[0] if row is not None else None


def _check_lifetimes(db, raw):
    if raw is None:
        raise LifetimeChanged("Operation predates namespace lifetime tracking; submit it again")
    if any(_lifetime(db, name) != expected for name, expected in json.loads(raw).items()):
        raise LifetimeChanged("A namespace was replaced after this operation was queued")


def _schedule(store, name, body, kind):
    token = secrets.token_urlsafe(TOKEN_BYTES)
    with store.transaction(write=True) as db:
        expire(db)
        lifetimes = {name: _lifetime(db, name)}
        if kind == "recall":
            store.info(db, name)
            _check_pending_recalls(db, name)
            layout = read_layout(db, name)
            codec = Codec(layout, store.keys)
            body = {
                "recall": codec.seal("request:" + token, encode(body)).hex(),
                "key": layout.key_name,
                "salt": (layout.salt or b"").hex(),
            }
        else:
            source = body["copy_from_namespace"]
            lifetimes[source] = _lifetime(db, source)
        state = encode({"status": "running", "start_time": now(), "progress": kind + ": queued"})
        db.execute("INSERT INTO operations VALUES(?,?,?,unixepoch())", (token, name, state))
        db.execute(
            "INSERT INTO pending(token,body,lifetimes) VALUES(?,?,?)",
            (token, encode(body), encode(lifetimes)),
        )
    return token


def expire(db):
    """Delete finished operations older than OPERATION_TTL_SECONDS."""
    db.execute(
        "DELETE FROM operations WHERE created<unixepoch()-? AND token NOT IN (SELECT token FROM pending)",
        (OPERATION_TTL_SECONDS,),
    )


def cleanup(store):
    """Expire old operations; a busy database is ignored."""
    try:
        with store.transaction(write=True) as db:
            expire(db)
    except sqlite3.OperationalError:
        pass


def forget(db, name):
    """Delete every operation of a namespace."""
    db.execute("DELETE FROM pending WHERE token IN (SELECT token FROM operations WHERE name=?)", (name,))
    db.execute("DELETE FROM operations WHERE name=?", (name,))


# Percentage done of the copies that this process is running, by operation token. It is not stored with
# the operation, because a copy is one transaction, before whose end nobody would see it.
_percent_done = {}
# A copied document takes about as long as this many index rows (measured on 67,763 chat messages).
DOCUMENT_WEIGHT = 80
# SQLite instructions between two updates of a percentage: some thousand rows.
PROGRESS_INTERVAL = 100_000


def _copy_size(store, name):
    """(documents, index rows) of a namespace; both 0 if it does not exist."""
    with store.transaction() as db:
        return tuple(
            sum(
                db.execute(f"SELECT count(*) FROM {table} WHERE name=?", (name,)).fetchone()[0]
                for table in tables
            )
            for tables in (["docs"], index.TABLES)
        )


@contextmanager
def _measured(db, token, documents, rows):
    """Keep the percentage of the enclosed copy, of a namespace of this size, for unpack()."""
    before = db.total_changes
    total = documents * DOCUMENT_WEIGHT + rows

    def update():
        # First the documents, two changed rows each, then the index.
        changes = db.total_changes - before
        copied = min(changes // 2, documents)
        done = copied * DOCUMENT_WEIGHT + changes - 2 * copied
        _percent_done[token] = min(99, 100 * done // max(total, 1))

    db.set_progress_handler(update, PROGRESS_INTERVAL)
    try:
        yield
    finally:
        db.set_progress_handler(None, 0)


def unpack(store, token, raw):
    """An operation's state as JSON bytes, decrypting a sealed recall result.

    A copy that is running now also has `progress_percent`.
    """
    state = json.loads(raw)
    if state.get("status") == "running" and (percent := _percent_done.get(token)) is not None:
        return encode(state | {"progress_percent": percent})
    if "sealed" in state:
        codec = Codec(Layout(1, state["key"], bytes.fromhex(state["salt"])), store.keys)
        return codec.open("response:" + token, bytes.fromhex(state["sealed"]))
    return raw


def _finish(db, token, raw):
    db.execute("UPDATE operations SET result=?,created=unixepoch() WHERE token=?", (raw, token))
    db.execute("DELETE FROM pending WHERE token=?", (token,))


def _failure(exc):
    code = {
        KeyUnavailable: 503,
        Missing: 404,
        LifetimeChanged: 409,
        QueryBusy: 429,
        QueryTimeout: 503,
        QueryTooLarge: 503,
    }.get(type(exc), 400)
    return {"error": {"status_code": code, "detail": {"error": str(exc), "status": "error"}}}


def complete(store, token):
    # Publish progress before the copy takes the writer lock. Readers can
    # continue polling it from WAL snapshots until publication.
    """Run one pending operation and record its result; storage errors propagate for retry."""
    with store.transaction(write=True) as db:
        row = db.execute(
            "SELECT name,result,body,lifetimes FROM operations JOIN pending USING(token) WHERE token=?",
            (token,),
        ).fetchone()
        if not row:
            return
        name, raw, request, lifetimes = row
        body = json.loads(request)
        state = json.loads(raw)
        if "recall" in body:
            state["progress"] = "recall: evaluating nearest neighbors"
        else:
            state["progress"] = "copy: cloning documents"
        db.execute("UPDATE operations SET result=? WHERE token=?", (encode(state), token))
    if "recall" in body:
        codec = None
        try:
            with store.transaction() as db:
                _check_lifetimes(db, lifetimes)
                store.info(db, name)
                layout = read_layout(db, name)
                if (layout.key_name, (layout.salt or b"").hex()) != (body["key"], body["salt"]):
                    raise ValueError("Namespace encryption changed")
                codec = Codec(layout, store.keys)
                args = json.loads(codec.open("request:" + token, bytes.fromhex(body["recall"])))
                with store.admit_query(name, {"rank_by": args.get("rank_by")}, db):
                    state["result"] = {"success": recall.evaluate(store, db, name, args)}
        except (ValueError, KeyUnavailable, QueryBusy, QueryTimeout) as exc:
            if type(exc) is QueryTimeout:
                metrics.inc("reef_queries_timed_out_total")
            elif isinstance(exc, QueryBusy):
                metrics.inc("reef_queries_rejected_total")
            state["result"] = _failure(exc)
        state.pop("progress")
        state.update(status="finished", finish_time=now())
        raw = encode(state)
        if codec and codec.cipher:
            raw = encode(
                {
                    "key": body["key"],
                    "salt": body["salt"],
                    "sealed": codec.seal("response:" + token, raw).hex(),
                }
            )
        with store.transaction(write=True) as db:
            if db.execute("SELECT 1 FROM pending WHERE token=?", (token,)).fetchone():
                try:
                    _check_lifetimes(db, lifetimes)
                except LifetimeChanged as exc:
                    state["result"] = _failure(exc)
                    raw = encode(state)
                _finish(db, token, raw)
        return

    _percent_done[token] = 0
    try:
        _copy(store, token, _copy_size(store, body["copy_from_namespace"]))
    finally:
        _percent_done.pop(token, None)


def _copy(store, token, size):
    """Run a pending copy of a namespace of `size`, as from _copy_size, and record its result."""
    with store.transaction(write=True) as db:
        row = db.execute(
            "SELECT name,result,body,lifetimes FROM operations JOIN pending USING(token) WHERE token=?",
            (token,),
        ).fetchone()
        if row is None:
            return
        name, result, body, lifetimes = row
        state = json.loads(result)
        db.execute("SAVEPOINT clone")
        try:
            _check_lifetimes(db, lifetimes)
            with _measured(db, token, *size):
                copied = store.write(db, name, json.loads(body))
            state["result"] = {"success": copied}
        except (ValueError, KeyUnavailable) as exc:
            db.execute("ROLLBACK TO clone")
            state["result"] = _failure(exc)
        db.execute("RELEASE clone")
        state.pop("progress", None)
        state.update(status="finished", finish_time=now())
        _finish(db, token, encode(state))


logger = logging.getLogger("reef")


def _mark_failed(store, token, status_code=500):
    """Finish a pending operation with an error result; log instead of raising if storage fails."""
    state = {"status": "finished", "finish_time": now()}
    message = "Storage unavailable" if status_code == 503 else "Operation failed"
    state["result"] = {
        "error": {"status_code": status_code, "detail": {"error": message, "status": "error"}}
    }
    try:
        with store.transaction(write=True) as db:
            if db.execute("SELECT 1 FROM pending WHERE token=?", (token,)).fetchone():
                _finish(db, token, encode(state))
    except sqlite3.OperationalError:
        logger.exception("Operation %s could not be marked failed; it stays pending", token)


def run(store, token, sleep=time.sleep, delays=(0.5, 1, 2, 4)):
    """Complete an operation, retrying storage errors after `delays`; other errors mark it failed."""
    for delay in (*delays, None):
        try:
            return complete(store, token)
        except sqlite3.OperationalError:
            if delay is None:
                logger.exception("Operation %s left pending for recovery", token)
                return
            sleep(delay)
        except Exception:
            logger.exception("Operation %s failed", token)
            _mark_failed(store, token)
            return


def recover(store, stop=None):
    """Re-run pending operations at startup; a failing operation is logged and marked failed, never fatal.

    `stop` is an optional threading.Event checked between operations; the rest stay pending.
    """
    with store.transaction() as db:
        tokens = db.execute("SELECT token FROM pending ORDER BY rowid").fetchall()
    if tokens:
        logger.info("recovering %d pending operations", len(tokens))
    for (token,) in tokens:
        if stop is not None and stop.is_set():
            logger.info("operation recovery stopped; remaining operations stay pending")
            return
        try:
            complete(store, token)
        except Exception as exc:
            logger.exception("Pending operation %s failed during startup recovery", token)
            status = 503 if isinstance(exc, sqlite3.OperationalError) else 500
            _mark_failed(store, token, status)
