"""Optional phase timings for the disposable benchmark server only."""

import json
import os
from contextvars import ContextVar
from functools import wraps
from time import perf_counter

from reef import ann, api, text_index
from reef.source import IndexedSource

current = ContextVar("current", default=None)


def measure(module, name, phase):
    original = getattr(module, name)

    @wraps(original)
    def measured(*args, **kwargs):
        start = perf_counter()
        try:
            return original(*args, **kwargs)
        finally:
            record = current.get()
            if record is not None:
                record[phase] = record.get(phase, 0) + (perf_counter() - start) * 1000

    setattr(module, name, measured)


def create_app():
    measure(api, "metadata", "metadata")
    measure(IndexedSource, "all", "scan")
    measure(ann, "select", "vector")
    measure(text_index, "select", "postings")
    measure(api, "run_search", "search")
    app = api.create_app()
    output = open(os.environ["TRACE"], "w", buffering=1)

    async def trace(scope, receive, send):
        if scope["type"] != "http":
            return await app(scope, receive, send)
        record = {}
        token = current.set(record)
        start = perf_counter()
        try:
            await app(scope, receive, send)
        finally:
            current.reset(token)
            record["total"] = (perf_counter() - start) * 1000
            kind = dict(scope["headers"]).get(b"x-benchmark", b"").decode()
            if kind:
                output.write(json.dumps([kind, record]) + "\n")

    return trace
