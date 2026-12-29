"""Durable asynchronous copies and recall evaluations. Completion and publication share a transaction.

Progress is kept in memory, because nobody could see the progress of a copy in the database before its
last transaction. DOCUMENT_WEIGHT is how many index rows take as long to copy as one
document.
"""

import json
import logging
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager

from . import copying, index, metrics, recall
from .admission import QueryBusy
from .config import env_int
from .deadline import QueryTimeout
from .layout import Codec, KeyUnavailable, Layout, read_layout
from .source import QueryTooLarge
from .store import Missing, StillDropped, check_name, encode, normalize_copy, now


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
OPERATION_TTL_SECONDS = 3600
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


_percent_done = {}
DOCUMENT_WEIGHT = 80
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
        size = _copy_size(store, body["copy_from_namespace"])
        try:
            _copy(store, name, token, size)
        except StillDropped:
            store.finish_drop(name)
            _copy(store, name, token, size)
    finally:
        _percent_done.pop(token, None)


def _copy_in_steps(store, name, token, size):
    """Run a pending copy of a large namespace; return whether it did, else _copy() has to."""
    if size[0] <= copying.COPIED_AT_ONCE:
        return False
    total, started = size[0] * DOCUMENT_WEIGHT + size[1], time.monotonic()

    def pending(db):
        found = "SELECT result,body,lifetimes FROM operations JOIN pending USING(token) WHERE token=?"
        if (row := db.execute(found, (token,)).fetchone()) is None:
            raise LifetimeChanged("The operation has finished")
        return row

    def begin(db):
        _check_lifetimes(db, pending(db)[2])

    def finish(db, copied):
        state = json.loads(pending(db)[0])
        state.pop("progress", None)
        copied["performance"] = {"server_total_ms": round(1000 * (time.monotonic() - started))}
        state.update(status="finished", finish_time=now(), result={"success": copied})
        _finish(db, token, encode(state))

    def report(documents, rows):
        _percent_done[token] = min(99, 100 * (documents * DOCUMENT_WEIGHT + rows) // total)

    with store.transaction() as db:
        try:
            body = json.loads(pending(db)[1])
        except LifetimeChanged:
            return False
    try:
        return copying.run(store, name, body, begin, finish, report) is not None
    except (ValueError, KeyUnavailable):
        return False


def _copy(store, name, token, size):
    """Run a pending copy of a namespace of `size`, as from _copy_size, and record its result."""
    if _copy_in_steps(store, name, token, size):
        return
    with store.transaction(write=True, name=name, kind="copy") as db:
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
            started = time.monotonic()
            with _measured(db, token, *size):
                copied = store.write(db, name, json.loads(body))
            copied["performance"] = {"server_total_ms": round(1000 * (time.monotonic() - started))}
            state["result"] = {"success": copied}
        except (ValueError, KeyUnavailable) as exc:
            db.execute("ROLLBACK TO clone")
            state["result"] = _failure(exc)
        db.execute("RELEASE clone")
        state.pop("progress", None)
        state.update(status="finished", finish_time=now())
        _finish(db, token, encode(state))


logger = logging.getLogger("reef")


def _mark_failed(store, token):
    """Finish a pending operation with an error result; storage errors propagate for retry."""
    state = {"status": "finished", "finish_time": now()}
    state["result"] = {
        "error": {"status_code": 500, "detail": {"error": "Operation failed", "status": "error"}}
    }
    with store.transaction(write=True) as db:
        if db.execute("SELECT 1 FROM pending WHERE token=?", (token,)).fetchone():
            _finish(db, token, encode(state))


def _attempt(store, token):
    """Run an operation; return False if it is still pending because storage failed, else True."""
    try:
        try:
            complete(store, token)
        except sqlite3.OperationalError:
            raise
        except Exception:
            logger.exception("Operation %s failed", token)
            _mark_failed(store, token)
    except Exception:
        logger.exception("Operation %s stays pending and is tried again", token)
        return False
    return True


FIRST_RETRY_SECONDS = 8
MAX_RETRY_SECONDS = 60
_unfinished = {}
_unfinished_lock = threading.Lock()


def run(store, token, sleep=time.sleep, delays=(0.5, 1, 2, 4)):
    """Complete an operation, retrying storage errors after `delays`; other errors mark it failed.

    An operation that is still pending then is left to a background thread, which goes on trying.
    """
    for delay in (*delays, None):
        if _attempt(store, token):
            return
        if delay is not None:
            sleep(delay)
    _retry_later(store, token)


def _retry_later(store, token):
    """Leave an operation to the thread that retries those of this store; start it if none runs."""
    with _unfinished_lock:
        if store in _unfinished:
            _unfinished[store].add(token)
            return
        threading.Thread(target=_retry, args=(store,), name="reef-operations", daemon=True).start()
        _unfinished[store] = {token}


def _retry(store, sleep=time.sleep):
    """Try the unfinished operations of a store until none is left, with pauses that grow to a limit.

    A stopped server does not wait for it: what is pending then is recovered at the next start.
    """
    pause = FIRST_RETRY_SECONDS
    while True:
        sleep(pause)
        with _unfinished_lock:
            tokens = sorted(_unfinished[store])
        finished = {token for token in tokens if _attempt(store, token)}
        with _unfinished_lock:
            _unfinished[store] -= finished
            if not _unfinished[store]:
                del _unfinished[store]
                return
        pause = min(2 * pause, MAX_RETRY_SECONDS)


def recover(store, stop=None):
    """Re-run pending operations at startup; a failing operation is logged and marked failed, never fatal.

    One that a storage error leaves pending is left to the background thread that `run` uses.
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
        if not _attempt(store, token):
            _retry_later(store, token)
