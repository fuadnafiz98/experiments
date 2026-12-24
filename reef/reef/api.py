"""Authenticated HTTP API for Reef's local engine."""

import asyncio
import base64
import gzip
import io
import json
import logging
import os
import shutil
import sqlite3
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, closing
from contextvars import copy_context
from functools import partial
from itertools import islice
from pathlib import Path
from urllib.parse import quote

from anyio import CapacityLimiter, to_thread
from fastapi import BackgroundTasks, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.middleware.gzip import GZipMiddleware

from . import access, index, legacy, metrics, operations, plan, readers, recall, vector_cache
from .admission import LIMIT, QueryBusy, QueryLimit, env_count, is_knn, slots
from .config import index_settings
from .deadline import (
    TIMEOUT_VARIABLE,
    QueryCancelled,
    QueryTimeout,
    active,
    check,
    configured_timeout,
    interruptible,
    query_deadline,
    until_client_leaves,
    watch,
)
from .filters import UnknownOperator
from .layout import Codec, KeyUnavailable, read_layout
from .maintenance import RUNNING, Startup, reclaim, reclaim_pages, storage_stats
from .models import (
    ModelRateLimited,
    ModelUnavailable,
    Reranking,
    Resolved,
    _resolve,
    _with_vectors,
    calls_provider,
    resolve,
    unresolved,
)
from .models import search as run_search
from .query import DuplicateField, accept_order_by, unknown_attributes
from .schema import embedding_aliases, public_schema
from .source import (
    IndexedSource,
    ListSource,
    PlannedSource,
    QueryTooLarge,
    mentioned,
    payload_totals,
)
from .store import Backpressure, Missing, Store, check_name, encode, is_full
from .warm import Warmer

logger = logging.getLogger("reef")

V1 = "/v1/namespaces/{name}"
V2 = "/v2/namespaces/{name}"
WRITE_ROUTES = frozenset({V1, V2})
# Routes whose body ranks documents, by rank_by or its alias order_by.
RANKING_ROUTES = frozenset({V1 + "/query", V2 + "/query", V2 + "/explain_query", V1 + "/_debug/recall"})
DEFAULT_MAX_WRITE_BODY = 512_000_000
# Query, recall, schema, metadata and async-copy bodies are small; bound them well below writes.
DEFAULT_MAX_QUERY_BODY = 4 * 1024**2
DEFAULT_MAX_QUERY_CONTAINERS = 100_000

# zlib level of response bodies for clients that accept gzip. Level 1 trades bytes for time: on 1,000
# rows with 384-dimension vectors it took 73 ms where level 9 (the default) took 755 to 1,682 ms, for a
# body 8% to 43% larger depending on how compressible the vector digits are. Level 4 took about 135 ms
# and sits in between; it only wins on links slower than roughly 20 to 80 Mbit/s. Measurements:
# benchmarks/read_perf/results/r8-master-vs-tree/gzip-levels.txt.
GZIP_LEVEL = 1


# Sections of README.md that explain an error, as the fragments of a link to it.
HELP_ACCESS = "api-compatibility-and-scoped-access"
HELP_DISK_SPACE = "disk-space-and-maintenance"
HELP_ENCRYPTION = "optional-encrypted-payloads"
HELP_LIMITS = "limits"
HELP_MODELS = "automatic-embeddings-and-reranking"


def error(message, status=400, help_section=None):
    """An error response; `message` may be an exception, whose `headers` dict, if any, is sent too.

    With REEF_HELP_URL, the address where the operator publishes README.md, the body links to the
    section that explains the error.
    """
    body = {"status": "error", "error": str(message)}
    if help_section and (address := os.environ.get("REEF_HELP_URL")):
        body["help_url"] = f"{address}#{help_section}"
    return JSONResponse(body, status_code=status, headers=getattr(message, "headers", None))


class BodyTooLarge(ValueError):
    """A request body exceeds the byte limit of its route."""


def body_limits(route):
    """Return (decoded byte limit, JSON container limit or None) for a route; writes get the large limit."""
    if route in WRITE_ROUTES:
        return env_count("REEF_MAX_WRITE_BODY_BYTES", DEFAULT_MAX_WRITE_BODY), None
    return (
        env_count("REEF_MAX_QUERY_BODY_BYTES", DEFAULT_MAX_QUERY_BODY),
        env_count("REEF_MAX_QUERY_JSON_CONTAINERS", DEFAULT_MAX_QUERY_CONTAINERS),
    )


def parse_body(data, encoding, limit, max_containers=None):
    if encoding == "gzip":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
                data = stream.read(limit + 1)
        except (OSError, EOFError, zlib.error) as exc:
            raise ValueError("Invalid gzip body") from exc
        if len(data) > limit:
            raise BodyTooLarge(f"Decoded request exceeds {limit} bytes")
    elif encoding != "identity":
        raise ValueError("Unsupported Content-Encoding")
    # Count brackets before parsing so a tiny compressed body cannot build millions of objects.
    # Brackets inside strings are counted too, which only makes the bound stricter.
    if max_containers is not None and data.count(b"[") + data.count(b"{") > max_containers:
        raise ValueError(f"JSON request has more than {max_containers} arrays and objects")
    try:
        body = json.loads(data or b"{}")
        # Reject non-finite numbers, invalid UTF-8 scalar values and excessive nesting before dispatch.
        encode(body)
    except RecursionError as exc:
        raise ValueError("JSON request too deeply nested") from exc
    stack = [(body, 0)]
    while stack:
        item, depth = stack.pop()
        if depth > 96:
            raise ValueError("JSON request too deeply nested")
        if isinstance(item, (dict, list)):
            values = item.values() if isinstance(item, dict) else item
            stack.extend((v, depth + 1) for v in values if isinstance(v, (list, dict)))
    if not isinstance(body, dict):
        raise ValueError("Expected a JSON object")
    return body


async def payload(request: Request):
    route = request.scope["route"].path
    limit, max_containers = body_limits(route)
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > limit:
            raise BodyTooLarge(f"Request exceeds {limit} bytes")
    encoding = request.headers.get("content-encoding", "identity").lower()
    body = await run_in_threadpool(parse_body, data, encoding, limit, max_containers)
    if route in RANKING_ROUTES:
        accept_order_by(body)
    if route in (V1, V2, V2 + "/async"):
        body = request.state.grant.check_sources(
            body, request.app.state.grants, request.app.state.region
        )
    if request.app.state.require_knn_filters and route in (V1 + "/query", V2 + "/query"):
        parts = body.get("queries", [body]) if route == V2 + "/query" else [body]
        if isinstance(parts, list) and any(
            is_knn(part) and part.get("filters") is None for part in parts
        ):
            raise ValueError("kNN requires filters")
    return body


def index_status(db, info, rows, size):
    """Metadata index status: 'updating' while a namespace that should be indexed is not yet."""
    if not index.enabled() or index.valid(db, info) or read_layout(db, info["name"]).encrypted:
        return {"status": "up-to-date"}
    return {"status": "updating", "unindexed_bytes": size, "unindexed_rows": rows}


def metadata(db, info, v1=False, cache=None):
    count, size = payload_totals(db, info["name"])
    result = {
        "schema": public_schema(info["schema"], info["metric"], metadata=True),
        "created_at": info["created"],
        "updated_at": info["updated"],
        "index": index_status(db, info, count, size),
        "encryption": {"sse": False} if v1 else {"mode": "default"},
    }
    shards, key, _ = read_layout(db, info["name"])
    if shards > 1:
        result["sharding"] = {"num_shards": shards}
    if key is not None:
        # Logical sizes exclude the AES-GCM nonce and authentication tag.
        size -= 28 * count
        result["encryption"] = {"mode": "customer-managed", "key_name": key}
    if v1:
        result.update(approx_num_rows=count, approx_size_bytes=size)
    else:
        result.update(approx_row_count=count, approx_logical_bytes=size)
    lineage = db.execute("SELECT parent, depth FROM branches WHERE name=?", (info["name"],)).fetchone()
    if lineage:
        result["branching"] = dict(lineage)
    pin = db.execute("SELECT workers,generation FROM pins WHERE name=?", (info["name"],)).fetchone()
    if pin:
        result["pinning"] = {"replicas": pin[0]}
        if cache is not None:
            result["pinning"]["status"] = cache.status(info["name"], pin[1], pin[0])
    if info.get("last_write_at"):
        result["last_write_at"] = info["last_write_at"]
    if info["read_only"]:
        result["read_only"] = True
    return result


def v1_encryption(encryption):
    """The v1 form of a namespace's `encryption`; Reef's default is no encryption, hence sse false."""
    if "key_name" in encryption:
        return {"cmek": {"key_name": encryption["key_name"]}}
    return {"sse": False}


def log_storage_error(request, exc):
    """Log a storage failure with method, route template and namespace; never bodies or keys."""
    route = request.scope.get("route")
    logger.error(
        "storage error on %s %s namespace=%s: %s: %s",
        request.method,
        route.path if route is not None else request.url.path,
        request.path_params.get("name", "-"),
        type(exc).__name__,
        exc,
    )


# Status of the empty response to a client that has already disconnected; nobody receives it.
CLIENT_CLOSED_REQUEST = 499

WARNINGS_HEADER = "x-reef-warnings"
# Bounds that keep the header below what proxies accept: at most 2 KB with every byte escaped.
MAX_WARNINGS = 5
MAX_WARNING_NAME_BYTES = 128


def attribute_warnings(names):
    """The x-reef-warnings header for attributes that filters name but the namespace does not have.

    The names come from the client, so everything but letters, digits and `_.-~` is
    percent-encoded: a line break or a character outside Latin-1 cannot be sent in a header.
    """
    shown = [
        name.encode()[:MAX_WARNING_NAME_BYTES].decode(errors="ignore")
        for name in islice(names, MAX_WARNINGS)
    ]
    return {WARNINGS_HEADER: ", ".join(f"unknown-attribute={quote(name, safe='')}" for name in shown)}


# The path that answered each part of a query, one of plan.PATHS, in the order of the parts.
PLAN_HEADER = "x-reef-plan"
# A timeout is put down to the wait for other queries when that took this share of the time limit, and
# this many seconds.
WAIT_SHARE = 0.1
WAIT_SECONDS = 0.05


def blame_wait(timeout):
    """Change the QueryTimeout of a query that lost its time waiting: a repeat need not time out again."""
    seconds = readers.waited.get()
    if seconds >= max(WAIT_SECONDS, WAIT_SHARE * configured_timeout()):
        timeout.args = (
            f"Query exceeded the {TIMEOUT_VARIABLE} limit; "
            f"it waited {seconds:.2f} seconds of that for other queries",
        )
        timeout.headers = {}


def without_embedding(body, schema):
    """A query with a placeholder for the vector of each text to embed, so that no model is called.

    A query that is invalid is returned as it is, and running it raises its error before any call.
    """
    parts = body.get("queries", [body])
    if "Embed" not in mentioned(body) or not isinstance(parts, list):
        return body
    aliases, requests = embedding_aliases(schema), {}

    def resolved(part):
        part = part.copy()
        if "rank_by" in part:
            part["rank_by"] = _resolve(part["rank_by"], schema, aliases, requests)
        if isinstance(computed := part.get("compute_attributes"), dict):
            part["compute_attributes"] = {
                name: _resolve(expr, schema, aliases, requests) for name, expr in computed.items()
            }
        return part

    try:
        parts = [resolved(part) for part in parts]
    except (AttributeError, ValueError):
        return body
    multi = "queries" in body
    placeholders = {wanted: [1.0] * wanted.dims for wanted in requests}
    return _with_vectors(body | {"queries": parts} if multi else parts[0], multi, placeholders)


HEALTH_CACHE_SECONDS = 1.0
HEALTH_WRITABLE_HEADER = "x-reef-writable"
HEALTH_DISK_FREE_HEADER = "x-reef-disk-free-bytes"
STORAGE_FULL_MESSAGE = (
    "Database or disk is full: free disk space, delete namespaces, "
    "or stop the server and run python -m reef.maintenance vacuum"
)
# running while startup recovery and index backfill continue in the background, then done.
HEALTH_STARTUP_HEADER = "x-reef-startup"
# How long shutdown waits for the startup thread to stop after its current namespace.
STARTUP_STOP_TIMEOUT_SECONDS = 5.0
HEALTH_PROBE_TIMEOUT = 1.0
HEALTH_LOCK_TIMEOUT = 0.2
# Threads that accept cache warm hints. They are apart from those of queries and writes, which wait.
HINT_THREADS = 4


def probe_storage(path):
    """Run one short read and one write-lock probe; return whether each succeeded."""
    readable = writable = False
    try:
        with closing(sqlite3.connect(path, timeout=HEALTH_PROBE_TIMEOUT)) as db:
            db.execute("SELECT name FROM namespaces LIMIT 1").fetchone()
            readable = True
            db.execute(f"PRAGMA busy_timeout={int(HEALTH_LOCK_TIMEOUT * 1000)}")
            db.execute("BEGIN IMMEDIATE")
            db.execute("ROLLBACK")
            writable = True
    except sqlite3.Error as exc:
        logger.warning("health probe failed (readable=%s): %s", readable, exc)
    free = shutil.disk_usage(Path(path).parent).free
    return {"readable": readable, "writable": writable, "disk_free": free}


class HealthProbe:
    """Cache a storage probe for HEALTH_CACHE_SECONDS and run it on a dedicated thread."""

    def __init__(self, path, clock=time.monotonic):
        self.path = path
        self.clock = clock
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="reef-health")
        self._result = None
        self._checked = None
        self._pending = None

    async def check(self):
        """Return the cached probe result, refreshing it at most once per HEALTH_CACHE_SECONDS."""
        fresh = self._checked is not None and self.clock() - self._checked < HEALTH_CACHE_SECONDS
        if fresh:
            return self._result
        if self._pending is None:
            self._pending = self._executor.submit(probe_storage, self.path)
        pending = self._pending
        try:
            result = await asyncio.wait_for(
                asyncio.shield(asyncio.wrap_future(pending)), HEALTH_PROBE_TIMEOUT
            )
        except TimeoutError:
            logger.warning("health probe did not finish within %.1f s", HEALTH_PROBE_TIMEOUT)
            return {"readable": False, "writable": False, "disk_free": None}
        if self._pending is pending:
            self._pending = None
        self._result, self._checked = result, self.clock()
        return result


METRICS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
STORAGE_HELP = {
    "database_bytes": "Size of the SQLite database file",
    "wal_bytes": "Size of the SQLite write-ahead log",
    "freelist_bytes": "Unused pages inside the database file (reusable, or reclaimable by vacuum)",
    "disk_free_bytes": "Free bytes on the database volume",
}


def scrape_gauges(store, startup, warmer):
    """(name, help, value) gauges computed at scrape: query slots, background work and storage sizes."""
    stats = store.query_limit.stats()
    waiting = stats["tickets"] - stats["executing"]
    gauges = [
        ("reef_queries_executing", "Queries executing now", stats["executing"]),
        ("reef_queries_waiting", "Queries waiting for an executing slot", waiting),
        ("reef_startup_running", "1 while startup work runs", int(startup.state == RUNNING)),
        *startup.worker.gauges(),
        *warmer.gauges(),
        ("reef_vector_cache_bytes", "Memory of the cached vector columns", vector_cache.used(store)),
    ]
    for field, value in storage_stats(store.path).items():
        gauges.append((f"reef_{field}", STORAGE_HELP[field], value))
    return gauges


def elapsed(start):
    return round((time.monotonic() - start) * 1000)


LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def configure_logging():
    """Send INFO and above from the 'reef' loggers (access log included) to stderr with timestamps.

    Does nothing when the root or 'reef' logger already has handlers (tests, a --log-config).
    """
    if logging.getLogger().handlers or logger.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def create_app(path=None, key=None):
    configure_logging()
    key = key or access.admin_key_from_env()
    grants = access.load(key)
    configured_timeout()  # Fail at startup on a malformed REEF_QUERY_TIMEOUT_SECONDS.
    reclaim_pages()  # Likewise for REEF_RECLAIM_PAGES.
    store = Store(path or os.environ.get("REEF_DB", "data/reef.sqlite3"), exclusive=True)
    cache = readers.Readers(store)
    startup = Startup(store)
    warmer = Warmer(store)

    @asynccontextmanager
    async def lifespan(app):
        """Start the background threads once serving; on shutdown stop them, the reader pools and the WAL."""
        startup.start()
        warmer.start()
        try:
            async with cache.lifespan(app):
                yield
        finally:
            await asyncio.to_thread(warmer.stop, STARTUP_STOP_TIMEOUT_SECONDS)
            await asyncio.to_thread(startup.stop, STARTUP_STOP_TIMEOUT_SECONDS)
            await asyncio.to_thread(store.final_checkpoint)

    app = FastAPI(title="Reef", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.startup = startup
    app.state.warmer = warmer
    app.state.grants = grants
    app.state.region = os.environ.get("REEF_REGION")
    app.state.require_knn_filters = os.environ.get("REEF_REQUIRE_KNN_FILTERS") == "1"
    # The reference answers 408 and 413 where Reef has always answered 503 and 400.
    reference_status = os.environ.get("REEF_REFERENCE_STATUS") == "1"
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=GZIP_LEVEL)

    @app.middleware("http")
    async def authorize(request, call_next):
        if request.scope["path"] != "/healthz":
            grant = access.authenticate(request, grants)
            if grant is None:
                return error("Invalid API key", 401, HELP_ACCESS)
            try:
                grant.authorize(request)
            except access.Forbidden as exc:
                return error(exc, 403, HELP_ACCESS)
            request.state.grant = grant
        if (
            request.method in ("POST", "PATCH")
            and request.headers.get("content-type", "application/json").split(";")[0].strip().lower()
            != "application/json"
        ):
            return error("Expected content type application/json", 415)
        return await call_next(request)

    @app.exception_handler(access.Forbidden)
    def denied(request, exc):
        return error(exc, 403, HELP_ACCESS)

    @app.exception_handler(RequestValidationError)
    def invalid_params(request, exc):
        return error("Invalid request parameters")

    @app.exception_handler(ModelRateLimited)
    def model_busy(request, exc):
        response = error(exc, 429, HELP_MODELS)
        if exc.retry_after is not None:
            response.headers["Retry-After"] = str(exc.retry_after)
        return response

    @app.exception_handler(ValueError)
    def invalid(request, exc):
        if isinstance(exc, (UnknownOperator, DuplicateField)):
            return error(exc, 422)
        if isinstance(exc, BodyTooLarge):
            return error(exc, 413 if reference_status else 400, HELP_LIMITS)
        return error(exc, 404 if isinstance(exc, Missing) else 400)

    @app.exception_handler(Backpressure)
    def backpressure(request, exc):
        response = error("Write backpressure, retry shortly", 429, HELP_LIMITS)
        response.headers.update(
            {
                "Retry-After": str((exc.wait + 999) // 1000),
                "retry-after-ms": str(exc.wait),
                "x-should-retry": "true",
            }
        )
        return response

    @app.exception_handler(QueryBusy)
    def query_busy(request, exc):
        metrics.inc("reef_queries_rejected_total")
        return error(exc, 429, HELP_LIMITS)

    @app.exception_handler(QueryTimeout)
    def query_timeout(request, exc):
        metrics.inc("reef_queries_timed_out_total")
        if exc.reason is not None:
            request.state.plan = f"{plan.SCAN} ({exc.reason})"
        if not reference_status:
            return error(exc, 503, HELP_LIMITS)
        response = error("Request timed out.", 408, HELP_LIMITS)
        response.headers.update(exc.headers)
        return response

    @app.exception_handler(QueryTooLarge)
    def query_too_large(request, exc):
        return error(exc, 503, HELP_LIMITS)

    @app.exception_handler(QueryCancelled)
    def query_cancelled(request, exc):
        return Response(status_code=CLIENT_CLOSED_REQUEST)

    @app.exception_handler(ModelUnavailable)
    def unavailable_model(request, exc):
        return error(exc, getattr(exc, "status", 502), HELP_MODELS)

    @app.exception_handler(KeyUnavailable)
    def unavailable_key(request, exc):
        response = error(exc, 503, HELP_ENCRYPTION)
        # Repeating the request cannot help until an operator changes the key file.
        response.headers["x-should-retry"] = "false"
        return response

    @app.exception_handler(sqlite3.OperationalError)
    def unavailable(request, exc):
        if is_full(exc):
            store.full = True
            metrics.inc("reef_storage_full_total")
            logger.error(
                "database or disk is full on %s %s: database %s, %d bytes free on its volume",
                request.method,
                metrics.route_template(request.scope),
                store.path,
                shutil.disk_usage(store.path.parent).free,
            )
            response = error(STORAGE_FULL_MESSAGE, 507, HELP_DISK_SPACE)
            # Repeating the request cannot help until someone makes room.
            response.headers["x-should-retry"] = "false"
            return response
        log_storage_error(request, exc)
        response = error("Storage unavailable", 503)
        # A write that waited too long for its turn says when to come back.
        response.headers.update(getattr(exc, "headers", {}))
        return response

    health_probe = HealthProbe(store.path)
    app.state.health_probe = health_probe
    app.state.query_limit = store.query_limit
    query_workers = CapacityLimiter(store.query_limit.executing + store.query_limit.waiting)
    hint_workers = CapacityLimiter(HINT_THREADS)

    async def run_query(function, name, body, *args, weight=None):
        def admitted():
            # Only the deadline of a request that opened it on arrival runs during the wait for the slot.
            arrived = time.monotonic() if active() else None
            try:
                with until_client_leaves(), store.query_slot(name, body, weight=weight):
                    if arrived is not None:
                        readers.waited.set(time.monotonic() - arrived)
                    check()  # The client may have left while its request waited for the slot.
                    return function(name, *args)
            except QueryTooLarge:
                raise  # It would not fit after a shorter wait either.
            except QueryTimeout as timeout:
                blame_wait(timeout)
                raise

        # Reject overflow before taking a worker. Query waiters use a separate
        # budget so configured query capacity cannot exhaust write workers.
        with store.query_limit.ticket():
            return await to_thread.run_sync(admitted, limiter=query_workers)

    # Queries that call a model provider are bounded in number like all others, but by a budget of their
    # own: while they wait for the provider they hold no ticket, no slot and no read transaction.
    provider_limit = QueryLimit(store.query_limit.executing, store.query_limit.waiting)
    provider_workers = CapacityLimiter(provider_limit.executing + provider_limit.waiting)

    @app.get("/healthz")
    @app.get("/")
    async def health():
        # Runs on the event loop with its own probe thread, so a saturated request pool cannot delay it.
        result = await health_probe.check()
        if not result["readable"]:
            return error("Storage unavailable", 503)
        # The body stays {"status": "ok"} for existing probes; write-lock status is a header.
        headers = {
            HEALTH_WRITABLE_HEADER: str(result["writable"] and not store.full).lower(),
            HEALTH_STARTUP_HEADER: startup.state,
        }
        if result["disk_free"] is not None:
            headers[HEALTH_DISK_FREE_HEADER] = str(result["disk_free"])
        return JSONResponse({"status": "ok"}, headers=headers)

    @app.get("/metrics")
    def get_metrics():
        text = metrics.REGISTRY.render(scrape_gauges(store, startup, warmer))
        return Response(text, media_type=METRICS_CONTENT_TYPE)

    @app.get("/v1/namespaces")
    def namespaces(request: Request, prefix: str = "", cursor: str = "", page_size: int = 100):
        if not 1 <= page_size <= 1000:
            raise ValueError("page_size out of range")
        scope = request.state.grant.prefix
        if scope.startswith(prefix):
            prefix = scope
        elif not prefix.startswith(scope):
            return {"namespaces": [], "next_cursor": None}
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
    def write(request: Request, tasks: BackgroundTasks, name: str, body=Depends(payload)):
        if (
            "copy_from_namespace" in body
            and "respond-async" in request.headers.get("prefer", "").lower()
        ):
            response = start_copy(tasks, name, body)
            response.headers["Preference-Applied"] = "respond-async"
            return response
        start = time.monotonic()
        result = store.submit(name, body)
        result.setdefault("performance", {})["server_total_ms"] = elapsed(start)
        return result

    @app.post(V2 + "/async")
    def start_copy(tasks: BackgroundTasks, name: str, body=Depends(payload)):
        token = operations.enqueue(store, name, body)
        tasks.add_task(operations.run, store, token)
        return JSONResponse(
            {"token": token}, 202, headers={"Location": f"/v1/namespaces/{name}/operations/{token}"}
        )

    @app.get(V1 + "/operations/{token}")
    def poll(tasks: BackgroundTasks, name: str, token: str):
        with store.transaction() as db:
            row = db.execute(
                "SELECT result FROM operations WHERE token=? AND name=? AND (created>=unixepoch()-3600 OR token IN (SELECT token FROM pending))",
                (token, name),
            ).fetchone()
            stale = db.execute(
                "SELECT 1 FROM operations WHERE created<unixepoch()-3600 AND token NOT IN (SELECT token FROM pending) LIMIT 1"
            ).fetchone()
        if stale and row:
            tasks.add_task(operations.cleanup, store)
        if not row:
            if stale:
                operations.cleanup(store)
            raise Missing("Operation not found")
        return Response(operations.unpack(store, token, row[0]), media_type="application/json")

    @app.delete(V1)
    @app.delete(V2)
    def delete(request: Request, tasks: BackgroundTasks, name: str):
        check_name(name)
        with store.transaction(write=True) as db:
            db.execute("DELETE FROM namespaces WHERE name=?", (name,))
            operations.forget(db, name)
        cache.release(name)
        tasks.add_task(reclaim, store.path)
        return {"status": "ok" if request.url.path.startswith("/v1/") else "OK"}

    @app.get(V1 + "/metadata")
    @app.get(V2 + "/metadata")
    def get_metadata(request: Request, name: str):
        with store.transaction() as db:
            return metadata(db, store.info(db, name), request.url.path.startswith("/v1/"), cache)

    @app.delete(V1 + "/index")
    def delete_index(tasks: BackgroundTasks, name: str):
        with store.transaction(write=True) as db:
            info = store.info(db, name)
            if info["read_only"]:
                raise ValueError("💔 Writes not permitted. This namespace is read-only.")
            index.drop(db, name)
        cache.release(name)
        tasks.add_task(reclaim, store.path)
        return {"status": "ok"}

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
                    "UPDATE namespaces SET read_only=? WHERE name=?",
                    (body["read_only"], name),
                )
            if "pinning" in body:
                readers.configure(db, name, body["pinning"])
            result = metadata(db, store.info(db, name))
        # This route exists in the v1 API only, so it reports encryption in the v1 form.
        result["encryption"] = v1_encryption(result["encryption"])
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
    async def warm(name: str):
        await to_thread.run_sync(accept_hint, name, limiter=hint_workers)
        return {"status": "ACCEPTED", "message": "cache warm hint accepted"}

    def accept_hint(name):
        with store.transaction() as db:
            store.info(db, name)
        warmer.hint(name)

    @app.post(V2 + "/query")
    async def search(name: str, request: Request, body=Depends(payload)):
        start = time.monotonic()
        # The time for a provider and the wait for a slot count towards the deadline of the query.
        with query_deadline():
            if calls_provider(body):
                with provider_limit.ticket():
                    response = await search_with_provider(name, body, start)
            else:
                response = await run_query(search_admitted, name, body, body, start)
        request.state.plan = response.headers[PLAN_HEADER]
        return response

    async def search_with_provider(name, body, start):
        """Answer a query in stages, so that it holds a slot and a snapshot only while it searches."""

        async def call(function, *args):
            return await to_thread.run_sync(function, *args, limiter=provider_workers)

        resolved = Resolved()
        # It goes back to the embedding provider once, if the schema changed while it was there.
        for repeat in (True, False):
            await call(embed_ahead, name, body, resolved)
            answered = await run_query(search_admitted, name, body, body, start, resolved, repeat)
            if answered is not None:
                break
        return answered if isinstance(answered, Response) else await call(answered)

    def embed_ahead(name, body, resolved):
        """Get the vectors of the texts in a query from the provider, outside its slot and snapshot.

        Whatever makes the query fail without them is left to search_admitted, which reports it.
        """
        if slots(body) > LIMIT:
            return
        try:
            with store.transaction() as db:
                info = store.info(db, name)
                Codec(read_layout(db, name), store.keys)
        except (ValueError, KeyUnavailable):
            return
        if requests := unresolved(body, info["schema"], info["metric"], resolved):
            with until_client_leaves():
                resolve(requests, resolved)

    def search_loaded(db, info, body, *resolved):
        """cache.submit(), once more when it failed because of another request.

        Requests for a pinned namespace share one load of its documents, which ends with
        QueryCancelled for all of them when the client of the loading request leaves.
        """
        while True:
            try:
                return cache.submit(db, info, body, *resolved)
            except QueryCancelled:
                check()  # Raises when it was this request's own client.

    def search_admitted(name, body, start, resolved=None, repeat=False):
        """The Response to a query, or what is left to do for it outside the slot.

        That is a function that calls the reranking model and returns the Response, or, with
        `repeat`, None when the schema now asks for vectors that `resolved` lacks.
        """
        unknown = {}
        unknown_attributes.set(unknown)
        with interruptible(), store.transaction() as db:
            info = store.info(db, name)
            ready = time.monotonic()
            args = info["schema"], info["metric"]
            if repeat and unresolved(body, *args, resolved):
                return None
            if resolved is not None:
                args += (resolved,)
            pin = readers.pin_of(db, name)
            indexed = readers.through_index(db, info, pin)
            split = None if indexed else readers.partitioned(store, db, info, body)
            # Unindexed namespaces (encrypted, or not indexed yet) also read documents on demand;
            # REEF_INDEX=0 keeps loading every document whole, as the reference for the rest.
            on_demand = indexed or (split is None and pin is None and index.enabled())
            if on_demand:
                if pin is None and name in cache.pools:
                    cache.release(name)
                source, hit = IndexedSource(store, db, info), False
                # The other paths read one row at a time and share their work, so only this is watched.
                with watch(db):
                    if pin is None:
                        result, model_stats = run_search(source, body, *args)
                    else:
                        (result, model_stats), hit = cache.search_indexed(source, pin, body, *args)
                total, examined, size = source.count, source.examined, source.size
                paths = [record.path for record in source.plans]
            elif split is None:
                rows, size, hit, future = search_loaded(db, info, body, *args[2:])
        if on_demand:
            pass  # Searched above, inside the read transaction the source reads from lazily.
        elif split is None and future:
            result, model_stats = future.result()
            total = examined = len(rows)
        elif split is None:
            source = ListSource(rows, size)
            result, model_stats = run_search(source, body, *args)
            total, examined, size = source.count, source.examined, source.size
        else:
            result, size, total = split
            examined = total
            model_stats = {}
            hit = False
        if not on_demand:  # The search has checked that `queries` is a list.
            paths = [plan.SCAN] * len(body.get("queries", [body]))

        def respond(result):
            answer = encode(result)
            billing = {
                "billable_logical_bytes_queried": size,
                "billable_logical_bytes_returned": len(answer),
            }
            performance = {
                "server_total_ms": elapsed(start),
                "query_execution_ms": elapsed(ready),
                **model_stats,
                "approx_namespace_size": total,
                "last_included_write_at": info.get("last_write_at") or info["updated"],
                "cache_hit_ratio": float(hit),
                "cache_temperature": "hot" if hit else "cold",
                "exhaustive_search_count": examined,
            }
            # The answer is never empty, so its text can be extended instead of encoding the rows twice.
            accounts = encode({"billing": billing, "performance": performance})
            headers = {PLAN_HEADER: ",".join(paths)}
            for path in paths:
                metrics.inc("reef_query_plans_total", path=path)
            if unknown:
                metrics.inc("reef_queries_unknown_attribute_total")
                headers |= attribute_warnings(unknown)
            return Response(
                answer[:-1] + b"," + accounts[1:], media_type="application/json", headers=headers
            )

        if isinstance(result, Reranking):
            # This context holds the deadline, the client, and the reason to name if the time runs out.
            return partial(copy_context().run, lambda: respond(result.finish(model_stats)))
        return respond(result)

    @app.post(V2 + "/explain_query")
    async def explain(name: str, body=Depends(payload)):
        return await run_query(explain_admitted, name, body, body)

    def explain_admitted(name, body):
        """The plan of a query. The planners run up to the first document that the query would read."""
        with interruptible(), store.transaction() as db, watch(db):
            info = store.info(db, name)
            pin = readers.pin_of(db, name)
            in_memory = pin is not None and not readers.through_index(db, info, pin)
            source = PlannedSource(store, db, info, in_memory)
            body = without_embedding(body, info["schema"])
            run_search(source, body, info["schema"], info["metric"])
            documents, _ = payload_totals(db, name)
        return {"plan_text": plan.describe(body, source.plans, documents, index_settings.filter_budget)}

    async def run_recall_operation(token):
        await to_thread.run_sync(operations.run, store, token, limiter=query_workers)

    @app.post(V1 + "/_debug/recall")
    async def evaluate_recall(
        request: Request, tasks: BackgroundTasks, name: str, body=Depends(payload)
    ):
        recall.validate(body)
        if "respond-async" in request.headers.get("prefer", "").lower():
            token = await run_in_threadpool(operations.schedule_recall, store, name, body)
            tasks.add_task(run_recall_operation, token)
            return JSONResponse(
                {"token": token},
                202,
                headers={
                    "Preference-Applied": "respond-async",
                    "Location": f"/v1/namespaces/{name}/operations/{token}",
                },
            )
        return await run_query(recall_admitted, name, body, body)

    def recall_admitted(name, body):
        with interruptible(), store.transaction() as db, watch(db):
            return recall.evaluate(store, db, name, body)

    @app.get(V1 + "/_debug/recall")
    async def evaluate_recall_legacy(request: Request, name: str):
        # SDK 0.1.x sends GET with num and top_k as query parameters and no body.
        body = {}
        for field in ("num", "top_k"):
            value = request.query_params.get(field)
            if value is not None:
                try:
                    body[field] = int(value)
                except ValueError:
                    raise ValueError(f"Recall {field} must be an integer") from None
        recall.validate(body)
        return await run_query(recall_admitted, name, body, body)

    legacy.register(app, store, payload, run_query)
    # Added last, so it is outermost: it times and logs every request, including 401s.
    app.add_middleware(metrics.AccessMiddleware)
    return app
