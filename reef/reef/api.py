"""Authenticated HTTP API for Reef's local engine."""

import base64
import gzip
import hmac
import io
import json
import os
import random
import secrets
import sqlite3
import time
import zlib

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.gzip import GZipMiddleware

from . import legacy, readers
from .filters import UnknownOperator
from .query import query
from .schema import public_schema
from .store import Missing, Store, check_name, encode, now

MAX_BODY = 64 * 1024**2
V1 = "/v1/namespaces/{name}"
V2 = "/v2/namespaces/{name}"


def error(message, status=400):
    return JSONResponse({"status": "error", "error": str(message)}, status_code=status)


async def payload(request: Request):
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > MAX_BODY:
            raise ValueError("Request exceeds 64 MiB")
    encoding = request.headers.get("content-encoding", "identity").lower()
    if encoding == "gzip":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
                data = stream.read(MAX_BODY + 1)
        except (OSError, EOFError, zlib.error) as exc:
            raise ValueError("Invalid gzip body") from exc
        if len(data) > MAX_BODY:
            raise ValueError("Decoded request exceeds 64 MiB")
    elif encoding != "identity":
        raise ValueError("Unsupported Content-Encoding")
    body = json.loads(data or b"{}")
    if not isinstance(body, dict):
        raise ValueError("Expected a JSON object")
    return body


def metadata(db, info, v1=False):
    count, size = db.execute(
        "SELECT count(*),coalesce(sum(length(body)),0) FROM docs JOIN payloads USING(pid) WHERE name=?",
        (info["name"],),
    ).fetchone()
    result = {
        "schema": public_schema(info["schema"], info["metric"], metadata=True),
        "created_at": info["created"],
        "updated_at": info["updated"],
        "index": {"status": "up-to-date"},
        "encryption": {"sse": False} if v1 else {"mode": "default"},
    }
    if v1:
        result.update(approx_num_rows=count, approx_size_bytes=size)
    else:
        result.update(approx_row_count=count, approx_logical_bytes=size)
    lineage = db.execute("SELECT parent, depth FROM branches WHERE name=?", (info["name"],)).fetchone()
    if lineage:
        result["branching"] = dict(lineage)
    pin = db.execute("SELECT workers FROM pins WHERE name=?", (info["name"],)).fetchone()
    if pin:
        result["pinning"] = {"replicas": pin[0]}
    if info["read_only"]:
        result["read_only"] = True
    return result


def elapsed(start):
    return round((time.monotonic() - start) * 1000)


def create_app(path=None, key=None):
    key = key or os.environ.get("REEF_API_KEY")
    if not key or not key.isascii() or not key.isprintable() or key.strip() != key:
        raise RuntimeError("Set REEF_API_KEY to a nonempty ASCII bearer token")
    store = Store(path or os.environ.get("REEF_DB", "data/reef.sqlite3"))
    cache = readers.Readers()
    app = FastAPI(title="Reef", lifespan=cache.lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    @app.middleware("http")
    async def authorize(request, call_next):
        if request.url.path != "/healthz" and not hmac.compare_digest(
            request.headers.get("authorization", "").encode(), f"Bearer {key}".encode()
        ):
            return error("Invalid API key", 401)
        if (
            request.method in ("POST", "PATCH")
            and request.headers.get("content-type", "application/json").split(";")[0].strip().lower()
            != "application/json"
        ):
            return error("Expected content type application/json", 415)
        return await call_next(request)

    @app.exception_handler(ValueError)
    def invalid(request, exc):
        if isinstance(exc, UnknownOperator):
            return error(exc, 422)
        return error(exc, 404 if isinstance(exc, Missing) else 400)

    @app.exception_handler(sqlite3.OperationalError)
    def unavailable(request, exc):
        return error("Storage unavailable", 503)

    @app.get("/healthz")
    @app.get("/")
    def health():
        with store.transaction() as db:
            db.execute("SELECT name FROM namespaces LIMIT 1").fetchone()
        return {"status": "ok"}

    @app.get("/v1/namespaces")
    def namespaces(prefix: str = "", cursor: str = "", page_size: int = 100):
        if not 1 <= page_size <= 1000:
            raise ValueError("page_size out of range")
        last = base64.b64decode(cursor, altchars=b"-_", validate=True).decode()
        with store.transaction() as db:
            names = [
                row[0]
                for row in db.execute(
                    """SELECT name FROM namespaces WHERE name > ? AND substr(name,1,length(?))=?
                   ORDER BY name LIMIT ?""",
                    (last, prefix, prefix, page_size + 1),
                )
            ]
        more = len(names) > page_size
        return {
            "namespaces": [{"id": n} for n in names[:page_size]],
            "next_cursor": base64.urlsafe_b64encode(names[page_size - 1].encode()).decode()
            if more
            else None,
        }

    @app.post(V2)
    def write(name: str, body=Depends(payload)):
        start = time.monotonic()
        with store.transaction(write=True) as db:
            result = store.write(db, name, body)
        result["performance"] = {"server_total_ms": elapsed(start)}
        return result

    @app.post(V2 + "/async")
    def start_copy(name: str, body=Depends(payload)):
        check_name(name)
        if "copy_from_namespace" not in body:
            raise ValueError("Expected copy_from_namespace")
        token = secrets.token_urlsafe(24)
        op = {"status": "finished", "start_time": now()}
        with store.transaction(write=True) as db:
            db.execute("SAVEPOINT clone")
            try:
                op["result"] = {"success": store.write(db, name, body)}
            except ValueError as exc:
                db.execute("ROLLBACK TO clone")
                op["result"] = {
                    "error": {
                        "status_code": 404 if isinstance(exc, Missing) else 400,
                        "detail": {"error": str(exc), "status": "error"},
                    }
                }
            db.execute("RELEASE clone")
            op["finish_time"] = now()
            db.execute("DELETE FROM operations WHERE created < unixepoch()-86400")
            db.execute("INSERT INTO operations VALUES(?,?,?,unixepoch())", (token, name, encode(op)))
        return JSONResponse(
            {"token": token}, 202, headers={"Location": f"/v1/namespaces/{name}/operations/{token}"}
        )

    @app.get(V1 + "/operations/{token}")
    def poll(name: str, token: str):
        with store.transaction() as db:
            row = db.execute(
                "SELECT result FROM operations WHERE token=? AND name=? AND created>=unixepoch()-86400",
                (token, name),
            ).fetchone()
            if not row:
                raise Missing("Operation not found")
            return Response(row[0], media_type="application/json")

    @app.delete(V1)
    @app.delete(V2)
    def delete(name: str):
        check_name(name)
        with store.transaction(write=True) as db:
            db.execute("DELETE FROM namespaces WHERE name=?", (name,))
        cache.release(name)
        return {"status": "OK"}

    @app.get(V1 + "/metadata")
    @app.get(V2 + "/metadata")
    def get_metadata(request: Request, name: str):
        with store.transaction() as db:
            return metadata(db, store.info(db, name), request.url.path.startswith("/v1/"))

    @app.patch(V1 + "/metadata")
    def update_metadata(name: str, body=Depends(payload)):
        if not body or body.keys() - {"read_only", "pinning"}:
            raise ValueError("Expected read_only or pinning")
        with store.transaction(write=True) as db:
            store.info(db, name)
            if "read_only" in body:
                if type(body["read_only"]) is not bool:
                    raise ValueError("read_only must be boolean")
                db.execute(
                    "UPDATE namespaces SET read_only=?, updated=? WHERE name=?",
                    (body["read_only"], now(), name),
                )
            if "pinning" in body:
                readers.configure(db, name, body["pinning"])
            result = metadata(db, store.info(db, name))
        cache.release(name)
        return result

    @app.get(V1 + "/schema")
    def get_schema(name: str):
        with store.transaction() as db:
            info = store.info(db, name)
            return public_schema(info["schema"], info["metric"])

    @app.post(V1 + "/schema")
    def update_schema(name: str, body=Depends(payload)):
        with store.transaction(write=True) as db:
            store.write(db, name, {"schema": body, "create_namespace": False})
            info = store.info(db, name)
            return public_schema(info["schema"], info["metric"])

    @app.get(V1 + "/hint_cache_warm", status_code=202)
    def warm(name: str):
        with store.transaction() as db:
            store.info(db, name)
            for _ in db.execute("SELECT body FROM docs JOIN payloads USING(pid) WHERE name=?", (name,)):
                pass
        return {"status": "ACCEPTED", "message": "cache warm hint accepted"}

    @app.post(V2 + "/query")
    def search(name: str, body=Depends(payload)):
        start = time.monotonic()
        with store.transaction() as db:
            info = store.info(db, name)
            ready = time.monotonic()
            rows, size, hit, future = cache.submit(db, info, body)
        result = future.result() if future else query(rows, body, info["schema"], info["metric"])
        result["billing"] = {
            "billable_logical_bytes_queried": size,
            "billable_logical_bytes_returned": len(encode(result)),
        }
        result["performance"] = {
            "server_total_ms": elapsed(start),
            "query_execution_ms": elapsed(ready),
            "approx_namespace_size": size,
            "cache_hit_ratio": float(hit),
            "cache_temperature": "hot" if hit else "cold",
            "exhaustive_search_count": len(rows),
        }
        return Response(encode(result), media_type="application/json")

    @app.post(V2 + "/explain_query")
    def explain(name: str, body=Depends(payload)):
        with store.transaction() as db:
            info = store.info(db, name)
            count = metadata(db, info)["approx_row_count"]
        operations = [
            "Filter" if "filters" in body else None,
            "Aggregate" if "aggregate_by" in body else "Exact ranking",
            "RRF" if "rerank_by" in body else None,
            "Project",
        ]
        return {
            "plan_text": f"SQLite snapshot scan ({count} rows) -> "
            + " -> ".join(filter(None, operations))
        }

    @app.post(V1 + "/_debug/recall")
    def recall(name: str, body=Depends(payload)):
        info, rows = store.snapshot(name)
        rank = body.get("rank_by")
        num = body.get("num") or (1 if rank else 25)
        if type(num) is not int or not 1 <= num <= 100 or rank and num != 1:
            raise ValueError("Invalid recall sample size")
        if rank is None:
            vectors = [row["vector"] for row in rows if row.get("vector")]
            if not vectors:
                raise ValueError("No vectors to sample")
            searches = [["vector", "ANN", vec] for vec in random.choices(vectors, k=num)]
        elif isinstance(rank, list) and len(rank) == 3 and rank[1] in ("ANN", "kNN"):
            searches = [rank]
        else:
            raise ValueError("Expected a vector ranking")
        total = 0
        truth = []
        for expr in searches:
            spec = {
                "rank_by": expr,
                "filters": body.get("filters"),
                "top_k": body.get("top_k", 10),
                "include_attributes": [expr[0]],
            }
            hits = query(rows, spec, info["schema"], info["metric"])["rows"]
            total += len(hits)
            if body.get("include_ground_truth"):
                truth.append({"query_vector": expr[2], "nearest_neighbors": hits})
        # Both ANN and kNN evaluate the exhaustive distance on this engine.
        result = {"avg_ann_count": total / num, "avg_exhaustive_count": total / num, "avg_recall": 1.0}
        if truth:
            result["ground_truth"] = truth
        return result

    legacy.register(app, store, payload)
    return app
