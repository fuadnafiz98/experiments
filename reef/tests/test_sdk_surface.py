"""Every namespace method and parameter of the official Python SDK, with answers as the OpenAPI file has them.

The server runs in this process and nothing uses the network. data/turbopuffer-answers.json holds the
schemas of the answers, copied from the commit that its `source` names.
"""

import base64
import inspect
import json
import re
from datetime import datetime
from pathlib import Path

import httpx2
import pytest
import turbopuffer
from conftest import API_KEY, settle
from fastapi.testclient import TestClient

from reef import models
from reef.api import create_app

CONTRACT = json.loads((Path(__file__).parent / "data" / "turbopuffer-answers.json").read_text())
PER_REQUEST = {"self", "namespace", "extra_headers", "extra_query", "extra_body", "timeout"}
KINDS = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "integer": int,
    "number": (int, float),
    "null": type(None),
}
KEYWORDS = {"$ref", "allOf", "anyOf", "oneOf", "const", "type", "format", "minimum", "maximum"}
HOSTED = re.compile(
    r"\.(full_text_search|filterable): .*\bNone\b|^\.encryption: 0 of oneOf fit \{'sse': False\}$"
)
KEYWORDS |= {"required", "properties", "additionalProperties", "items"}


def mismatches(value, schema, place=""):
    """Yield a text for each way in which a JSON value differs from a schema of the contract."""
    assert schema.keys() <= KEYWORDS, schema.keys() - KEYWORDS
    if "$ref" in schema:
        yield from mismatches(value, CONTRACT["schemas"][schema["$ref"].rpartition("/")[2]], place)
    for part in schema.get("allOf", ()):
        yield from mismatches(value, part, place)
    for word in ("anyOf", "oneOf"):
        if word in schema:
            fitting = sum(not any(mismatches(value, option)) for option in schema[word])
            if not fitting or (word == "oneOf" and fitting > 1):
                yield f"{place}: {fitting} of {word} fit {value!r}"
    if "const" in schema and value != schema["const"]:
        yield f"{place}: {value!r} is not {schema['const']!r}"
    kind = schema.get("type")
    if kind and (not isinstance(value, KINDS[kind]) or (isinstance(value, bool) and kind != "boolean")):
        yield f"{place}: {value!r} is not of type {kind}"
        return
    if schema.get("format") == "date-time" and datetime.fromisoformat(value).tzinfo is None:
        yield f"{place}: {value!r} has no time zone"
    low, high = schema.get("minimum"), schema.get("maximum")
    if (low is not None and value < low) or (high is not None and value > high):
        yield f"{place}: {value!r} is out of range"
    if isinstance(value, dict):
        for name in set(schema.get("required", ())) - value.keys():
            yield f"{place}.{name} is missing"
        known, others = schema.get("properties", {}), schema.get("additionalProperties", True)
        for name, item in value.items():
            if name in known or isinstance(others, dict):
                yield from mismatches(item, known.get(name, others), f"{place}.{name}")
    if isinstance(value, list) and "items" in schema:
        for item in value:
            yield from mismatches(item, schema["items"], f"{place}[]")


def check_answer(method, path, status, body):
    """Compare an answer with the schemas for its route and status; one of them must fit.

    The SDK sends `Prefer: respond-async` with recalls and copies. The contract does not have the
    answers to that: a token as from the `/async` route, and an operation with the result of a recall.
    HOSTED are the differences that the hosted service has too: null in the schema of an attribute, and
    the v1 form of the encryption in the answer to a change of metadata.
    """
    if method == "POST" and status == 202:
        path = "/v2/namespaces/ns/async"
    result = body.get("result", {}).get("success", {})
    if "/operations/" in path and "avg_recall" in result:
        method, path, body = "POST", "/v1/namespaces/ns/_debug/recall", result
    routes = [
        answer
        for answer in CONTRACT["answers"]
        if answer["method"] == method and re.fullmatch(re.sub(r"\{\w+\}", "[^/]+", answer["path"]), path)
    ]
    schemas = [a["schema"] for a in routes if a["status"] == str(status)]
    schemas = schemas or [a["schema"] for a in routes if a["status"] == "default" and status >= 400]
    assert schemas, f"{method} {path} has no answer with status {status}"
    found = [[t for t in mismatches(body, schema) if not HOSTED.search(t)] for schema in schemas]
    assert [] in found, (method, path, status, found)


ROWS = [
    {
        "id": n,
        "vector": [float(n), 1.0],
        "t": f"quick brown fox number {n}",
        "cat": "ab"[n % 2],
        "n": n,
        "tags": [f"x{n % 3}", "y"],
        "ts": f"2026-01-0{n}T00:00:00Z",
    }
    for n in range(1, 9)
]
SCHEMA = {
    "t": {
        "type": "string",
        "full_text_search": {"language": "english", "tokenizer": "word_v3", "k1": 1.2, "b": 0.75},
        "regex": True,
        "glob": True,
        "fuzzy": True,
    },
    "cat": {"type": "string", "filterable": True},
    "n": "uint",
    "tags": "[]string",
    "ts": "datetime",
    "vector": {"type": "[2]f32", "ann": {"distance_metric": "euclidean_squared"}},
}
NEWEST = {"order_by": ("n", "desc")}
SPARSE = {"rank_by": ("s", "SparseKNN", {"1": 1.0})}
FOX, NEAR = ("t", "BM25", "fox"), ("vector", "ANN", [1.0, 1.0])
RRF = ("RRF", {"rank_constant": 20, "weights": [1, 2]})
RERANK = {"model": models.LEXICAL, "attribute": "t", "query": "fox number 3"}
COUNT = {"aggregate_by": {"n": ("Count",)}}
SEALED = {"mode": "customer-managed", "key_name": "k"}
MORE = {"id": 20, "vector": [1.0, 2.0], "cat": "c", "n": 20}
NEWER = ("n", "Lt", {"$ref_new": "n"})
CREATE = {"schema": SCHEMA, "distance_metric": "euclidean_squared", "sharding": {"num_shards": 2}}
CREATE |= {"encryption": {"mode": "default"}, "create_namespace": True, "disable_backpressure": True}
COLUMNS = {"id": [21, 22], "vector": [[1, 2], [3, 4]], "t": ["alpha", "beta"], "cat": ["a", "b"]}
VECTOR_QUERY = {"include_attributes": ["cat", "vector"], "distance_metric": "cosine_distance"}
VECTOR_QUERY |= {"consistency": {"level": "eventual"}, "filters": ("n", "Gte", 1), "limit": 3}
DISTANCE = ("vector", "VectorDist", [0.0, 0.0])
HIGHLIGHT = ("Highlight", "t", {"rank_fragments_by": FOX})
COMPUTED = {"compute_attributes": {"h": HIGHLIGHT, "b": FOX, "d": DISTANCE}}
EMBEDDED = {
    "upsert_rows": [{"id": 1, "text": "walrus on ice"}, {"id": 2, "text": "sea lion"}],
    "schema": {"text": {"type": "string", "embed": {"model": models.HASH, "attribute": "vec"}}},
    "distance_metric": "cosine_distance",
}
LATE = {"distance_metric": "cosine_distance", "late_interaction": True}
KINDS_OF_VECTORS = {
    "schema": {
        "s": {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}},
        "m": {"type": "[][2]f32", "ann": LATE},
        "h": {"type": "[2]f16", "ann": True},
        "i": {"type": "[2]i8", "ann": {"distance_metric": "euclidean_squared"}},
    },
    "distance_metric": "cosine_distance",
    "upsert_rows": [{"id": 1, "s": {"1": 0.5}, "m": [[1, 0], [0, 1]], "h": [0.5, 0.5], "i": [1, 2]}],
}
STEPS = [
    ("a", "write", CREATE | {"upsert_rows": ROWS, "return_affected_ids": True}),
    ("a", "write", {"upsert_columns": COLUMNS}),
    ("a", "write", {"upsert_rows": [MORE], "upsert_condition": NEWER, "return_affected_ids": True}),
    ("a", "write", {"patch_rows": [{"id": 20, "n": 31}], "patch_condition": NEWER}),
    ("a", "write", {"patch_columns": {"id": [21], "cat": ["c"]}}),
    ("a", "write", {"deletes": [22], "delete_condition": ("cat", "Eq", "b")}),
    ("a", "write", {"patch_by_filter": {"filters": ("cat", "Eq", "c"), "patch": {"cat": "d"}}}),
    ("a", "write", {"patch_by_filter": {"filters": ("n", "Gt", 90), "patch": {"cat": "d"}}})
    + ({"patch_by_filter_allow_partial": True},),
    ("a", "write", {"delete_by_filter": ("cat", "Eq", "d"), "delete_by_filter_allow_partial": True}),
    ("sealed", "write", {"upsert_rows": [{"id": 1}], "encryption": SEALED}),
    ("text", "write", EMBEDDED),
    ("vectors", "write", KINDS_OF_VECTORS),
    ("a", "query", {"limit": 2}),
    ("a", "query", VECTOR_QUERY | {"rank_by": NEAR, "vector_encoding": "base64"}),
    ("a", "query", {"rank_by": ("vector", "kNN", [1.0, 1.0]), "top_k": 2, "vector_encoding": "float"})
    + ({"filters": ("cat", "Eq", "a")},),
    ("a", "query", NEWEST | {"limit": 3, "offset": 1, "exclude_attributes": ["vector"]}),
    ("a", "query", COUNT | {"group_by": ["cat"], "limit": 5}),
    ("a", "query", COUNT),
    ("a", "query", COMPUTED | {"rank_by": FOX, "limit": 3, "rerank_by": RERANK}),
    ("text", "query", {"rank_by": ("text", "ANN", ("Embed", "marine mammal")), "limit": 2}),
    ("vectors", "query", SPARSE | {"limit": 1, "include_attributes": True}),
    ("vectors", "query", {"rank_by": ("m", "ANN", [[1, 0]]), "limit": 1}),
    ("a", "multi_query", {"queries": [{"rank_by": NEAR, "limit": 5}, {"rank_by": FOX, "limit": 5}]})
    + ({"rerank_by": RRF, "limit": {"total": 3}, "offset": 1, "vector_encoding": "base64"},)
    + ({"consistency": {"level": "strong"}},),
    ("a", "multi_query", {"queries": [NEWEST | {"limit": 2}, COUNT]}),
    ("a", "explain_query", VECTOR_QUERY | COMPUTED | {"rank_by": NEAR, "vector_encoding": "float"}),
    ("a", "explain_query", COUNT | {"group_by": ["cat"], "limit": 3}),
    ("a", "explain_query", {"order_by": ("n", "asc"), "top_k": 2, "offset": 1})
    + ({"exclude_attributes": ["vector"]},),
    ("a", "recall", {"num": 3, "top_k": 2, "filters": ("n", "Gt", 0), "include_ground_truth": True}),
    ("text", "recall", {"rank_by": ("text", "ANN", ("Embed", "ice")), "top_k": 1}),
    ("vectors", "schema", {}),
    ("text", "schema", {}),
    ("a", "update_schema", {"schema": {"extra": {"type": "string", "filterable": False}}}),
    ("a", "update_metadata", {"read_only": False, "pinning": {"replicas": 2}}),
    ("a", "metadata", {}),
    ("sealed", "metadata", {}),
    ("a", "hint_cache_warm", {}),
    ("a", "exists", {}),
    ("none", "exists", {}),
    ("branch", "branch_from", {"source_namespace": "a"}),
    ("branch 2", "write", {"branch_from_namespace": "a"}),
    ("copy", "copy_from", {"source_namespace": "a", "source_api_key": API_KEY, "source_region": "here"})
    + ({"dest_encryption": SEALED},),
    ("copy 2", "write", {"copy_from_namespace": {"source_namespace": "a"}}),
    ("later", "start_copy_from", {"source_namespace": "a", "source_region": "here"})
    + ({"source_api_key": API_KEY, "dest_encryption": {"mode": "default"}},),
    ("later", "poll_copy_from", {}),
    ("later", "delete_all", {}),
]


def merged(step):
    """The namespace, method and arguments of a step whose arguments may be split into several parts."""
    name, method, *parts = step
    return name.replace(" ", "-"), method, {key: part[key] for part in parts for key in part}


@pytest.fixture
def served(tmp_path, monkeypatch):
    """A test client of a started server that knows a region and an encryption key."""
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    monkeypatch.setenv("REEF_REGION", "here")
    with TestClient(create_app(tmp_path / "sdk.db", API_KEY)) as client:
        yield client


class Direct:
    """Calls Turbopuffer, whose requests a test client passes to the server."""

    def __init__(self, served, options):
        served.event_hooks = {"request": [], "response": [self.check]}
        self.api = turbopuffer.Turbopuffer(http_client=served, **options)

    def check(self, response):
        response.read()
        check_answer(
            response.request.method, response.request.url.path, response.status_code, response.json()
        )

    def call(self, name, method, arguments):
        return getattr(self.api.namespace(name), method)(**arguments)

    def names(self, **arguments):
        return [entry.id for entry in self.api.namespaces(**arguments)]


class InEventLoop:
    """Calls AsyncTurbopuffer in the event loop that serves the application."""

    def __init__(self, served, options):
        self.served, self.options = served, options

    async def check(self, response):
        await response.aread()
        check_answer(
            response.request.method, response.request.url.path, response.status_code, response.json()
        )

    def run(self, use):
        async def called():
            transport = httpx2.ASGITransport(app=self.served.app)
            hooks = {"response": [self.check]}
            async with httpx2.AsyncClient(transport=transport, event_hooks=hooks) as http:
                return await use(turbopuffer.AsyncTurbopuffer(http_client=http, **self.options))

        return self.served.portal.call(called)

    def call(self, name, method, arguments):
        return self.run(lambda api: getattr(api.namespace(name), method)(**arguments))

    def names(self, **arguments):
        async def listed(api):
            return [entry.id async for entry in api.namespaces(**arguments)]

        return self.run(listed)


@pytest.mark.parametrize("caller", [Direct, InEventLoop])
def test_every_method_answers_as_the_contract_says(served, caller):
    options = {"api_key": API_KEY, "base_url": "http://testserver", "max_retries": 0}
    sdk = caller(served, options | {"_strict_response_validation": True})
    answers = {}
    for step in STEPS:
        name, method, arguments = merged(step)
        if method == "poll_copy_from":
            settle(served)
            arguments = {"token": answers[name, "start_copy_from"].token}
        answers[name, method] = sdk.call(name, method, arguments)
    assert answers["later", "poll_copy_from"].status == "finished"
    assert (answers["a", "exists"], answers["none", "exists"]) == (True, False)
    assert answers["a", "metadata"].pinning.status.ready_replicas == 2
    names = ["a", "branch", "branch-2", "copy", "copy-2", "sealed", "text", "vectors"]
    assert sdk.names(page_size=3) == names
    assert sdk.names(prefix="copy", cursor=base64.urlsafe_b64encode(b"copy").decode()) == ["copy-2"]
    with pytest.raises(turbopuffer.NotFoundError):
        sdk.call("none", "query", {"limit": 1})
    with pytest.raises(turbopuffer.BadRequestError):
        sdk.call("a", "query", {"rank_by": NEAR})


def test_the_steps_use_every_method_and_parameter():
    used = {"poll_copy_from": {"token"}}
    for _, method, arguments in map(merged, STEPS):
        used.setdefault(method, set()).update(arguments)
    offered = {
        name: set(inspect.signature(function).parameters) - PER_REQUEST
        for name, function in inspect.getmembers(turbopuffer.lib.namespace.Namespace, inspect.isfunction)
        if not name.startswith("_")
    }
    assert used == offered
    listing = inspect.signature(turbopuffer.Turbopuffer.namespaces).parameters
    assert set(listing) - PER_REQUEST == {"cursor", "page_size", "prefix"}


@pytest.mark.parametrize(
    ("value", "schema"),
    [
        (True, {"type": "integer"}),
        ({}, {"type": "object", "required": ["id"]}),
        ({"id": -1}, {"type": "object", "properties": {"id": {"type": "integer", "minimum": 0}}}),
        ({"a": 1}, {"type": "object", "additionalProperties": {"type": "string"}}),
        ([1, "a"], {"type": "array", "items": {"type": "number"}}),
        (1, {"oneOf": [{"type": "integer"}, {"type": "number"}]}),
        ("up", {"anyOf": [{"const": "down"}, {"type": "null"}]}),
        ("2026-01-01T00:00:00", {"type": "string", "format": "date-time"}),
        ({"status": "error"}, {"$ref": "#/components/schemas/ErrorResponse"}),
    ],
)
def test_the_comparison_finds_differences(value, schema):
    assert list(mismatches(value, schema))
