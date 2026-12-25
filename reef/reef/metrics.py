"""A tiny in-process metrics registry served in the Prometheus text format, and the access log.

Counters and histograms live in one process-wide `REGISTRY`; gauges that describe current
state (query slots, database files, startup) are computed by callbacks when /metrics is
scraped. No dependency beyond the standard library.
"""

import asyncio
import logging
import math
import time
from bisect import bisect_left
from collections import defaultdict
from threading import Event, Lock

from . import deadline

access_logger = logging.getLogger("reef.access")

# Upper bounds, in seconds, of the request duration histogram buckets (plus +Inf).
DURATION_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0)
# The same for a share of the right answers that a search found, from 0 to 1.
RECALL_BUCKETS = (0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95, 0.98, 0.99, 1.0)
# Buckets of the histograms that do not count seconds.
BUCKETS = {"reef_ann_recall": RECALL_BUCKETS}
# Route label for requests that matched no route (unknown paths are never logged verbatim).
UNMATCHED_ROUTE = "<unmatched>"
# Status label of a request whose client went away before the response was sent.
DISCONNECTED = "disconnected"
# Status Starlette sends for an exception that no handler turned into a response.
UNHANDLED_ERROR_STATUS = 500

HELP = {
    "reef_http_requests_total": "HTTP requests by route template, method and status class",
    "reef_http_request_duration_seconds": "HTTP request duration by route template",
    "reef_queries_admitted_total": "Queries that got an executing slot",
    "reef_queries_rejected_total": "Queries rejected with HTTP 429 by admission",
    "reef_queries_timed_out_total": "Queries stopped by the query deadline (HTTP 503 or 408)",
    "reef_queries_unknown_attribute_total": "Queries with a filter on an attribute the namespace lacks",
    "reef_query_plans_total": "Parts of answered /v2 queries by the path that answered them (x-reef-plan)",
    "reef_embedding_tokens_sent_total": "Tokens of the texts sent to the embedding provider",
    "reef_write_lock_wait_seconds": "Time writes waited for the write lock",
    "reef_write_lock_held_seconds": "Time writes held the write lock",
    "reef_storage_full_total": "Requests that failed because the database or disk is full",
    "reef_index_rebuilds_total": "Namespace index rebuilds by startup backfill",
    "reef_worker_step_seconds": "Time one step of a background job held the write lock",
    "reef_warm_runs_total": "Namespaces warmed after a cache warm hint",
    "reef_warm_failures_total": "Warm runs that ended with an error",
    "reef_ann_recall": "Recall of sampled approximate vector searches",
    "reef_ann_recall_low_total": "Sampled vector searches with a recall under REEF_RECALL_FLOOR",
    "reef_ann_recall_samples_total": "Sampled approximate vector searches by what became of the sample",
    "reef_ann_tunings_total": "Changes of the number of clusters that a vector column probes",
    "reef_shadow_samples_total": "Sampled queries for REEF_SHADOW_PATHS by what became of the sample",
    "reef_shadow_compared_total": "Sampled queries that the path answered, answered again without it",
    "reef_shadow_mismatch_total": "Sampled queries that had another answer without the path",
    "reef_index_maintenance_runs_total": "Post-commit vector index maintenance runs (drain and training)",
}
# The label of each counter that has one, and those of its values that are reported as 0 before their
# first increment. A name without its label is never reported: that series would end with the first.
LABELS = {
    "reef_http_requests_total": ("route", ()),
    "reef_query_plans_total": (
        "path",
        ("candidates", "ordered-walk", "count-index", "group-index", "bm25-stream", "bm25-filtered")
        + ("vector-exact", "vector-probe", "scan"),
    ),
    "reef_ann_recall_samples_total": (
        "result",
        ("measured", "tried", "empty", "stale", "overrun", "dropped", "failed"),
    ),
    "reef_ann_tunings_total": ("direction", ("more", "fewer")),
    "reef_shadow_samples_total": (
        "result",
        ("compared", "unaffected", "stale", "overrun", "dropped", "failed"),
    ),
    # sampler.py reports the paths of REEF_SHADOW_PATHS from the start.
    "reef_shadow_compared_total": ("path", ()),
    "reef_shadow_mismatch_total": ("path", ()),
}
# (name, labels) of every counter that is reported as 0 before its first increment.
ZEROS = [(name, ()) for name in HELP if name.endswith("_total") and name not in LABELS] + [
    (name, ((label, value),)) for name, (label, values) in LABELS.items() for value in values
]


def _labels(pairs):
    """Prometheus label set text for (name, value) pairs, or '' when there are none."""
    if not pairs:
        return ""
    escaped = (
        (k, str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")) for k, v in pairs
    )
    return "{" + ",".join(f'{k}="{v}"' for k, v in escaped) + "}"


def _number(value):
    """A sample value in Prometheus text form."""
    if isinstance(value, float) and math.isinf(value):
        return "+Inf"
    return repr(value) if isinstance(value, float) else str(value)


class Registry:
    """Thread-safe counters and fixed-bucket histograms keyed by metric name and labels."""

    def __init__(self):
        self._lock = Lock()
        self._counters = defaultdict(int)
        # (name, labels) -> [bucket counts..., total count, sum]
        self._histograms = {}

    def inc(self, name, amount=1, **labels):
        """Add `amount` to a counter."""
        key = name, tuple(sorted(labels.items()))
        with self._lock:
            self._counters[key] += amount

    def observe(self, name, value, **labels):
        """Record one histogram observation in the BUCKETS of the metric, or DURATION_BUCKETS."""
        key = name, tuple(sorted(labels.items()))
        buckets = BUCKETS.get(name, DURATION_BUCKETS)
        with self._lock:
            state = self._histograms.setdefault(key, [0] * (len(buckets) + 1) + [0.0])
            state[bisect_left(buckets, value)] += 1
            state[-1] += value

    def counter(self, name, **labels):
        """Current value of a counter (0 when never incremented)."""
        with self._lock:
            return self._counters.get((name, tuple(sorted(labels.items()))), 0)

    def render(self, gauges=()):
        """Every metric, then `gauges`, in the Prometheus text format 0.0.4.

        A gauge is (name, help, value), followed by its (label, value) pairs if it has labels.
        """
        with self._lock:
            counters = sorted(self._counters.items())
            histograms = sorted((k, list(v)) for k, v in self._histograms.items())
        lines = []
        seen = set()

        def header(name, kind, text):
            if name not in seen:
                seen.add(name)
                lines.append(f"# HELP {name} {text}")
                lines.append(f"# TYPE {name} {kind}")

        present = {key for key, _ in counters}
        counters += [(key, 0) for key in ZEROS if key not in present]
        for (name, labels), value in sorted(counters):
            header(name, "counter", HELP.get(name, name))
            lines.append(f"{name}{_labels(labels)} {value}")
        for (name, labels), state in histograms:
            header(name, "histogram", HELP.get(name, name))
            cumulative = 0
            for bound, count in zip(
                (*BUCKETS.get(name, DURATION_BUCKETS), math.inf), state[:-1], strict=True
            ):
                cumulative += count
                le = _labels((*labels, ("le", _number(float(bound)))))
                lines.append(f"{name}_bucket{le} {cumulative}")
            lines.append(f"{name}_count{_labels(labels)} {cumulative}")
            lines.append(f"{name}_sum{_labels(labels)} {_number(float(state[-1]))}")
        for name, text, value, *labels in gauges:
            header(name, "gauge", text)
            lines.append(f"{name}{_labels(labels)} {_number(value)}")
        return "\n".join(lines) + "\n"


REGISTRY = Registry()


def inc(name, amount=1, **labels):
    """Add to a counter of the process-wide registry."""
    REGISTRY.inc(name, amount, **labels)


def status_class(status):
    """'2xx'-style class of an HTTP status, or DISCONNECTED when no response was sent."""
    return DISCONNECTED if status is None else f"{status // 100}xx"


def record_request(scope, status, seconds, size):
    """Count one finished request and write its access-log line (no bodies, queries or headers).

    The line of a query ends with the plan that the route left in the state of the request.
    """
    route, method = route_template(scope), scope.get("method", "-")
    REGISTRY.inc("reef_http_requests_total", route=route, method=method, status=status_class(status))
    REGISTRY.observe("reef_http_request_duration_seconds", seconds, route=route)
    shown = DISCONNECTED if status is None else status
    plan = scope.get("state", {}).get("plan")
    access_logger.info(
        "%s %s %s %.1fms %s%s",
        method,
        logged_path(scope),
        shown,
        seconds * 1000,
        "-" if size is None else size,
        "" if plan is None else f" plan={plan}",
    )


def route_template(scope):
    """The matched route template, such as /v2/namespaces/{name}/query; low-cardinality metric label."""
    return getattr(scope.get("route"), "path", None) or UNMATCHED_ROUTE


def logged_path(scope):
    """The route template with only the namespace name filled in, never other path data."""
    path = route_template(scope)
    name = scope.get("path_params", {}).get("name")
    return path.replace("{name}", name) if isinstance(name, str) else path


def _has_body(scope):
    """Whether the request announces a body (Content-Length above 0 or chunked encoding)."""
    headers = dict(scope.get("headers", ()))
    length = headers.get(b"content-length", b"0").strip()
    return b"transfer-encoding" in headers or length not in (b"", b"0")


class AccessMiddleware:
    """ASGI middleware that records request metrics and one access-log line per HTTP request.

    Once the request body has been read, a watcher waits for `http.disconnect`; one that
    arrives before the response is complete is logged with status DISCONNECTED and stops the
    request's query.
    """

    def __init__(self, app, clock=time.monotonic):
        self.app = app
        self.clock = clock

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = self.clock()
        state = _Exchange(receive, send)
        deadline.client_event.set(state.client_left)
        if not _has_body(scope):
            state.watch()
        failed = False
        try:
            await self.app(scope, state.receive, state.send)
        except Exception:
            failed = True
            raise
        finally:
            state.stop()
            status = None if state.disconnected else state.status
            if status is None and failed and not state.disconnected:
                # Starlette's ServerErrorMiddleware, outside this one, answers an unhandled
                # exception with 500; without this it would be counted as a disconnect.
                status = UNHANDLED_ERROR_STATUS
            size = state.size if state.complete and not state.disconnected else None
            record_request(scope, status, self.clock() - started, size)


class _Exchange:
    """One request's ASGI channels, observing the response and an early client disconnect."""

    def __init__(self, receive, send):
        self._receive, self._send = receive, send
        self._stash = []
        self._watcher = None
        self.status = None
        self.size = 0
        self.complete = False
        self.disconnected = False
        self.client_left = Event()

    def _disconnect(self):
        """Note that the client closed the connection; before the response is complete, it gave up."""
        self.disconnected = not self.complete
        if self.disconnected:
            deadline.client_left(self.client_left)

    async def receive(self):
        """The app's receive: messages the watcher already read come first."""
        message = self._stash.pop(0) if self._stash else await self._receive()
        if message["type"] == "http.disconnect":
            self._disconnect()
        elif not message.get("more_body", False):
            self.watch()
        return message

    async def send(self, message):
        """The app's send, recording status, body bytes and completion."""
        if message["type"] == "http.response.start":
            self.status = message["status"]
        elif message["type"] == "http.response.body":
            self.size += len(message.get("body", b""))
            self.complete = not message.get("more_body", False)
        await self._send(message)

    def watch(self):
        """Start waiting for the client to disconnect (once, after the request body is read)."""
        if self._watcher is None:
            self._watcher = asyncio.ensure_future(self._watch())

    async def _watch(self):
        while True:
            message = await self._receive()
            if message["type"] == "http.disconnect":
                self._disconnect()
                return
            self._stash.append(message)

    def stop(self):
        """Stop the watcher once the app has returned."""
        if self._watcher is not None:
            self._watcher.cancel()
