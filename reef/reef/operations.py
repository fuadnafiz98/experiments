"""Durable asynchronous copies. Completion and publication share a transaction."""

import json
import secrets

from .layout import KeyUnavailable
from .store import Missing, check_name, encode, normalize_copy, now


def enqueue(store, name, body):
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
    token = secrets.token_urlsafe(24)
    with store.transaction(write=True) as db:
        db.execute(
            "DELETE FROM operations WHERE created<unixepoch()-3600 AND token NOT IN (SELECT token FROM pending)"
        )
        state = encode({"status": "running", "start_time": now()})
        db.execute("INSERT INTO operations VALUES(?,?,?,unixepoch())", (token, name, state))
        db.execute("INSERT INTO pending VALUES(?,?)", (token, encode(body)))
    return token


def complete(store, token):
    with store.transaction(write=True) as db:
        row = db.execute(
            "SELECT name,result,body FROM operations JOIN pending USING(token) WHERE token=?", (token,)
        ).fetchone()
        if row is None:
            return
        name, result, body = row
        state = json.loads(result)
        db.execute("SAVEPOINT clone")
        try:
            state["result"] = {"success": store.write(db, name, json.loads(body))}
        except (ValueError, KeyUnavailable) as exc:
            db.execute("ROLLBACK TO clone")
            code = 503 if isinstance(exc, KeyUnavailable) else 404 if isinstance(exc, Missing) else 400
            state["result"] = {
                "error": {"status_code": code, "detail": {"error": str(exc), "status": "error"}}
            }
        db.execute("RELEASE clone")
        state.update(status="finished", finish_time=now())
        db.execute(
            "UPDATE operations SET result=?,created=unixepoch() WHERE token=?", (encode(state), token)
        )
        db.execute("DELETE FROM pending WHERE token=?", (token,))


def recover(store):
    with store.transaction() as db:
        tokens = db.execute("SELECT token FROM pending ORDER BY rowid").fetchall()
    for (token,) in tokens:
        complete(store, token)
