"""Seeded sequences of requests over the HTTP application, checked against a dictionary model.

A sequence is a plain list of requests, so a failure is reduced by replaying shorter lists on a
fresh database. After every request: no undocumented status, a body of the documented shape, reads
that see each committed write, no trace of a refused one, no change to other namespaces, the same
answer with REEF_INDEX=0, and a clean index verifier.

REEF_SEQ_SEED is a comma-separated list of seeds, REEF_SEQ_STEPS the number of requests per seed,
REEF_SEQ_LENGTH the length of one sequence. REEF_SEQ_REPLAY names a file holding the JSON object
that a failure prints; it is then the only sequence that runs. That object, unlike the seed, stays valid
when the request generator in tests/differential.py changes.
"""

import base64
import gzip
import json
import os
import random
import re
import time
import traceback
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple
from uuid import UUID

import numpy as np
import pytest
from fastapi.testclient import TestClient

from reef import index
from reef.api import create_app
from tests import differential
from tests.differential import FAMILIES, make_filter, make_request
from tests.test_wire_fuzz import mutate

SEEDS = os.getenv("REEF_SEQ_SEED", "1,2,3").split(",")
STEPS = int(os.getenv("REEF_SEQ_STEPS", "80"))
LENGTH = int(os.getenv("REEF_SEQ_LENGTH", "80"))
REPLAY = os.getenv("REEF_SEQ_REPLAY")
# Bounds of one reduction.
REDUCTION_SECONDS = float(os.getenv("REEF_SEQ_REDUCE_SECONDS", "90"))

NAMESPACES = ("n0", "n1", "n2", "n3")
# Written through the v1 routes, whose rows have one implicit vector attribute.
OLD = "old"
KEY = "sequence"
EVERYTHING = {"rank_by": ["id", "asc"], "limit": 9999, "include_attributes": True}


class Request(NamedTuple):
    """One HTTP request. A `body` that is a string is sent as it is; RESTART reopens the server."""

    method: str
    path: str
    body: dict | str | None = None
    headers: dict = {}


class Broken(AssertionError):
    """An invariant does not hold; `kind` tells one defect from another while reducing."""

    def __init__(self, kind, expected=None, actual=None):
        self.kind = kind
        super().__init__(f"{kind}\n  expected: {_short(expected)}\n  actual:   {_short(actual)}")


def _short(value, size=1500):
    text = value if isinstance(value, str) else json.dumps(value, default=repr)
    return text if len(text) <= size else f"{text[:size]}... ({len(text)} characters)"


def ensure(condition, kind, expected=None, actual=None):
    """Raise Broken unless the condition holds."""
    if not condition:
        raise Broken(kind, expected, actual)


# --------------------------------------------------------------------------------------------------
# The model: rows by id, and what a write does to them. Independent of reef.writes and reef.filters.


def canonical(row):
    """A row as any correct store may return it: no nulls or empty arrays, one form per value."""
    result = {}
    for name, value in row.items():
        if value is None or value == []:
            continue
        try:
            if name in ("d", "ds"):
                value = [_moment(v) for v in value] if name == "ds" else _moment(value)
            elif name in ("v", "vector", "late"):
                value = np.asarray(value, dtype=np.float32).tolist()
            elif name == "h":
                value = np.asarray(value, dtype=np.float16).tolist()
            elif name == "sparse":
                value = {key: float(np.float16(weight)) for key, weight in value.items()}
        except (TypeError, ValueError, OverflowError):
            pass  # A mutated or re-inferred attribute of another type, compared as it is.
        result[name] = value
    return result


def _moment(text):
    moment = datetime.fromisoformat(text)
    if moment.tzinfo:
        moment = moment.astimezone(UTC).replace(tzinfo=None)
    return moment.replace(microsecond=moment.microsecond // 1000 * 1000).isoformat()


class Unknown(Exception):
    """The model cannot tell; the caller asks the scan or adopts the stored state."""


_COMPARE = {
    "Eq": lambda a, b: a == b,
    "Lt": lambda a, b: a < b,
    "Lte": lambda a, b: a <= b,
    "Gt": lambda a, b: a > b,
    "Gte": lambda a, b: a >= b,
}


def matches(expr, row, new=None):
    """Whether a row matches a filter over the attributes n, s, b and id."""
    if len(expr) == 2 and expr[0] in ("And", "Or"):
        return (all if expr[0] == "And" else any)(matches(child, row, new) for child in expr[1])
    if len(expr) == 2 and expr[0] == "Not":
        return not matches(expr[1], row, new)
    name, op, operand = expr
    if name not in ("n", "s", "b", "id") or op not in {*_COMPARE, "NotEq", "In", "NotIn"}:
        raise Unknown(op)
    if isinstance(operand, dict):
        operand = (new or {}).get(operand["$ref_new"])
    value = row.get(name)
    if op.startswith("Not"):
        return not matches([name, op.removeprefix("Not"), operand], row)
    if op == "In":
        return value in operand
    # A missing value sorts before every other one.
    if value is None or operand is None:
        value, operand = value is not None, operand is not None
    return _COMPARE[op](value, operand)


def _listed(body, action):
    rows = list(body.get(f"{action}_rows", []))
    columns = body.get(f"{action}_columns")
    if columns:
        rows += [dict(zip(columns, values)) for values in zip(*columns.values(), strict=True)]
    return rows


def predict(rows, body, select=None):
    """(rows after an accepted write, affected ids by action); `select` finds a filter's ids."""
    select = select or (lambda expr: [key for key, row in rows.items() if matches(expr, row)])
    dropped = [name for name, spec in body.get("schema", {}).items() if spec == {"drop": True}]
    rows = {key: {n: v for n, v in row.items() if n not in dropped} for key, row in rows.items()}
    affected = {"upserted": set(), "patched": set(), "deleted": set()}
    if "delete_by_filter" in body:
        affected["deleted"].update(select(body["delete_by_filter"]))
        rows = {key: row for key, row in rows.items() if key not in affected["deleted"]}
    if "patch_by_filter" in body:
        operation = body["patch_by_filter"]
        chosen = [key for key in select(operation["filters"]) if key in rows]
        affected["patched"].update(chosen)
        rows |= {key: canonical(rows[key] | operation["patch"]) for key in chosen}

    def allowed(action, row, new):
        condition = body.get(f"{action}_condition")
        return condition is None or matches(condition, row, new)

    for new in _listed(body, "upsert"):
        key = new["id"]
        if key not in rows or allowed("upsert", rows[key], new):
            rows[key] = canonical(new)
            affected["upserted"].add(key)
    for new in _listed(body, "patch"):
        key = new["id"]
        if key in rows and allowed("patch", rows[key], new):
            rows[key] = canonical(rows[key] | new)
            affected["patched"].add(key)
    for key in body.get("deletes", []):
        if key in rows and allowed("delete", rows[key], {}):
            del rows[key]
            affected["deleted"].add(key)
    return rows, affected


def translated(body):
    """A v1 write of `upserts` as the v2 body that means the same."""
    documents = body["upserts"]
    kept = [doc for doc in documents if doc["vector"] is not None]
    return {
        "upsert_rows": [{"id": d["id"], "vector": d["vector"]} | d["attributes"] for d in kept],
        "deletes": [doc["id"] for doc in documents if doc["vector"] is None],
    }


# --------------------------------------------------------------------------------------------------
# Generation. Requests are drawn without looking at any response; small pools make them meet.


class World:
    """The ids and the schema shared by the namespaces of one sequence."""

    def __init__(self, rng):
        self.kind = rng.choice(["uint", "string", "uuid"])
        size = rng.choice([8, 16, 60])
        special = {
            "uint": [0, 9, 10, 2**53 + 1, 2**63, 2**64 - 1],
            "string": ["10", "9", *differential.ODD],
            "uuid": [],
        }[self.kind]
        plain = {
            "uint": range(1, 200),
            "string": map(str, range(11, 200)),
            "uuid": (str(UUID(int=i * 0x0123456789ABCDEF0123)) for i in range(200)),
        }[self.kind]
        self.ids = list(dict.fromkeys([*special, *plain]))[:size]
        self.schema = differential._schema(rng, self.kind)
        self.metric = rng.choice(["cosine_distance", "euclidean_squared"])


def _document(rng, key):
    row = differential._document(rng, key)
    if rng.random() < 0.2:
        # Not in any schema: its type is inferred from the first write.
        row["x0"], row["x1"] = rng.choice([1.5, 2.5, None]), rng.choice([["a"], ["b", "a"], None])
        if rng.random() < 0.05:
            row["x0"] = rng.choice(["text", True, [1, 2]])
    return row


def _condition(rng, world, dynamic, depth=0):
    roll = rng.random()
    if depth < 2 and roll < 0.25:
        children = [_condition(rng, world, dynamic, depth + 1) for _ in range(rng.randint(0, 3))]
        return [rng.choice(["And", "Or"]), children]
    if depth < 2 and roll < 0.32:
        return ["Not", _condition(rng, world, dynamic, depth + 1)]
    name = rng.choice(["n", "n", "s", "b", "id"])
    values = world.ids if name == "id" else differential.VALUES[differential.SCALARS[name]]
    if name == "b":
        op = rng.choice(["Eq", "NotEq"])
    else:
        op = rng.choice([*_COMPARE, "NotEq", "In", "NotIn"])
    if op.endswith("In"):
        return [name, op, rng.choices(values, k=rng.randint(0, 4))]
    if dynamic and rng.random() < 0.5:
        return [name, op, {"$ref_new": name}]
    return [name, op, None if rng.random() < 0.1 else rng.choice(values)]


def _patch(rng, key=None):
    row = _document(rng, key)
    names = sorted(row.keys() - {"id", "late", *differential.VECTORS})
    return {name: row[name] for name in rng.sample(names, rng.randint(1, 4))}


def _columns(rows):
    names = dict.fromkeys(name for row in rows for name in row)
    return {name: [row.get(name) for row in rows] for name in names}


def write_body(rng, world):
    """A v2 write of one to three operations, some of them conditional."""
    body = {}
    ids = rng.sample(world.ids, min(len(world.ids), rng.choice([3, 6, 40])))
    if rng.random() < 0.05:
        ids.append(ids[0])
    parts = [ids[i::3] for i in range(3)]
    kinds = ["upsert", "upsert", "patch", "deletes", "delete_by_filter", "patch_by_filter"]
    chosen = set(rng.sample(kinds, rng.choice([1, 1, 2, 3])))
    for part, action in zip(parts, ("upsert", "patch")):
        if action in chosen and part:
            rows = [
                _document(rng, key) if action == "upsert" else {"id": key} | _patch(rng) for key in part
            ]
            columns = rng.random() < 0.25
            body[f"{action}_columns" if columns else f"{action}_rows"] = (
                _columns(rows) if columns else rows
            )
            if rng.random() < 0.4:
                body[f"{action}_condition"] = _condition(rng, world, True)
    if "deletes" in chosen and parts[2]:
        body["deletes"] = parts[2]
        if rng.random() < 0.4:
            body["delete_condition"] = _condition(rng, world, False)
    if "delete_by_filter" in chosen:
        body["delete_by_filter"] = _condition(rng, world, False)
    if "patch_by_filter" in chosen:
        body["patch_by_filter"] = {"filters": _condition(rng, world, False), "patch": _patch(rng)}
    if rng.random() < 0.3:
        body |= {"schema": world.schema, "distance_metric": world.metric}
    if rng.random() < 0.5:
        body["return_affected_ids"] = True
    return body


def _filter_write(rng, world):
    expr = make_filter(rng, world)
    if rng.random() < 0.5:
        return {"delete_by_filter": expr}
    return {"patch_by_filter": {"filters": expr, "patch": _patch(rng)}}


def _schema_change(rng, world):
    roll = rng.random()
    if roll < 0.3:
        return {rng.choice(["s", "n", "cat", "hidden", "x0"]): {"drop": True}}
    if roll < 0.6:
        analyzer = rng.choice([*differential.ANALYZERS, False])
        return {rng.choice(["title", "body"]): {"type": "string", "full_text_search": analyzer}}
    if roll < 0.9:
        name = rng.choice(["hidden", "rank", "s", "n"])
        kind = "string" if name in ("hidden", "s") else "int"
        return {name: {"type": kind, "filterable": rng.random() < 0.6}}
    return {rng.choice(["n", "extra", "id"]): rng.choice(["int", "string", "nonsense", "[]float"])}


BROKEN_BODIES = [
    "",
    "{",
    "[]",
    "null",
    '{"rank_by": ["id", "asc"], "limit": NaN}',
    '{"rank_by": ["id", "asc"], "limit": 1e999}',
    '{"rank_by": ["\\ud800", "asc"], "limit": 1}',
    '{"upsert_rows": [{"id": "\\ud800"}]}',
    '{"upsert_rows": [{"id": 1, "\\ud800": 1}]}',
    '{"filters": ' + "[" * 120 + "]" * 120 + "}",
    '{"upsert_rows": [{"id": 1, "x0": -0.0, "x0": 1' + "0" * 400 + "}]}",
]


def _creation(rng, world, name):
    size = rng.choice([0, 3, len(world.ids) // 2, len(world.ids)])
    body = {"schema": world.schema, "distance_metric": world.metric, "create_namespace": True}
    if size:
        body["upsert_rows"] = [_document(rng, key) for key in rng.sample(world.ids, size)]
    if rng.random() < 0.2:
        body["sharding"] = {"num_shards": rng.choice([1, 3])}
    if rng.random() < 0.15:
        body["encryption"] = {"mode": "customer-managed", "key_name": "k"}
    return Request("POST", f"/v2/namespaces/{name}", body)


def _plain_creation(rng, world, name):
    """An upsert without a schema, so that every type is inferred."""
    rows = [
        {"id": key, "n": rng.randint(-3, 3), "s": rng.choice("wxy"), "x0": rng.random()}
        for key in rng.sample(world.ids, 4)
    ]
    return Request("POST", f"/v2/namespaces/{name}", {"upsert_rows": rows})


def _copy(rng, world, name):
    source = rng.choice([*NAMESPACES, *NAMESPACES, OLD])
    if rng.random() < 0.5:
        body = {"branch_from_namespace": source}
    else:
        body = {"copy_from_namespace": source}
        if rng.random() < 0.25:
            seal = {"mode": "customer-managed", "key_name": "k"}
            body["copy_from_namespace"] = {"source_namespace": source, "dest_encryption": seal}
        if rng.random() < 0.2:
            body["sharding"] = {"num_shards": rng.choice([1, 2, 5])}
        if rng.random() < 0.3:
            return Request("POST", f"/v2/namespaces/{name}/async", body)
    return Request("POST", f"/v2/namespaces/{name}", body)


def _old_write(rng):
    documents = [
        {
            "id": key,
            "vector": None if rng.random() < 0.2 else rng.choices([0, 1, -1, 0.1], k=2),
            "attributes": {"n": rng.randint(-2, 3), "s": rng.choice("wxy")},
        }
        for key in rng.sample(range(40), rng.choice([1, 5, 30]))
    ]
    return Request(
        "POST", f"/v1/namespaces/{OLD}", {"upserts": documents, "distance_metric": "cosine_distance"}
    )


def _old_query(rng):
    body = {"top_k": rng.choice([1, 5, 100]), "include_attributes": rng.choice([True, ["n"], False])}
    if rng.random() < 0.7:
        body["vector"] = rng.choices([0, 1, -1, 0.1], k=2)
        body["include_vectors"] = rng.random() < 0.5
    if rng.random() < 0.5:
        body["filters"] = {"n": [[rng.choice(["Eq", "Gte", "NotEq"]), rng.randint(-2, 3)]]}
    return Request("POST", f"/v1/namespaces/{OLD}/query", body)


def _recall(rng, world):
    if rng.random() < 0.3:
        return {"num": rng.choice([1, 3]), "top_k": rng.choice([1, 5])}
    body = {"rank_by": [rng.choice("vh"), "ANN", rng.choices([0, 1, 0.5], k=3)], "top_k": 5}
    if rng.random() < 0.5:
        body["filters"] = make_filter(rng, world)
    body["include_ground_truth"] = rng.random() < 0.5
    return body


def make_step(rng, world):
    """One random request."""
    name = rng.choice(NAMESPACES)
    v1, v2 = f"/v1/namespaces/{name}", f"/v2/namespaces/{name}"
    roll = rng.random()
    if roll < 0.40:
        family = rng.choice(list(FAMILIES))
        request = Request("POST", f"{v2}/query", make_request(rng, world, family))
    elif roll < 0.62:
        request = Request("POST", v2, write_body(rng, world))
        if not request.body:
            request = _creation(rng, world, name)
    elif roll < 0.67:
        request = Request("POST", v2, _filter_write(rng, world))
    elif roll < 0.71:
        change = _schema_change(rng, world)
        direct = rng.random() < 0.5
        request = Request(
            "POST", f"{v1}/schema" if direct else v2, change if direct else {"schema": change}
        )
    elif roll < 0.76:
        return _copy(rng, world, name)
    elif roll < 0.775:
        return Request("DELETE", rng.choice([v1, v2]))
    elif roll < 0.83:
        return rng.choice([_creation, _creation, _plain_creation])(rng, world, name)
    elif roll < 0.88:
        request = _old_write(rng) if rng.random() < 0.5 else _old_query(rng)
    elif roll < 0.92:
        name = rng.choice([*NAMESPACES, OLD])
        path = rng.choice(["metadata", "schema", "", "hint_cache_warm"])
        return Request("GET", f"/v1/namespaces/{name}/{path}".rstrip("/"))
    elif roll < 0.94:
        name = rng.choice([*NAMESPACES, OLD, OLD])
        request = Request("POST", f"/v1/namespaces/{name}/_debug/recall", _recall(rng, world))
    elif roll < 0.95:
        family = rng.choice(list(FAMILIES))
        request = Request("POST", f"{v2}/explain_query", make_request(rng, world, family))
    elif roll < 0.975:
        # Mostly undone, or a sequence would soon have nothing left that can be written.
        change = rng.choice(
            [{"read_only": True}, *[{"read_only": False}] * 3, {"pinning": True}, {"pinning": None}]
        )
        request = Request("PATCH", f"{v1}/metadata", change)
    elif roll < 0.98:
        return Request("DELETE", f"{v1}/index")
    elif roll < 0.985:
        return Request("RESTART", "")
    elif roll < 0.99:
        return Request("GET", f"/v1/namespaces?page_size={rng.randint(0, 6)}")
    else:
        return Request("POST", rng.choice([v2, f"{v2}/query"]), rng.choice(BROKEN_BODIES))
    if rng.random() < 0.12:
        body = json.loads(json.dumps(request.body))
        for _ in range(rng.choice([1, 1, 2])):
            body = mutate(rng, body) if body else body
        request = request._replace(body=body)
    if rng.random() < 0.05:
        request = request._replace(headers={"content-encoding": "gzip"})
    return request


def make_sequence(seed, length):
    """The requests of one sequence, beginning with namespaces to work on."""
    rng = random.Random(seed)
    world = World(rng)
    start = [_creation(rng, world, name) for name in NAMESPACES[:3]]
    start.append(Request("POST", "/v2/namespaces/n3", {"branch_from_namespace": "n0"}))
    start.append(_old_write(rng))
    steps = start + [make_step(rng, world) for _ in range(length - len(start))]
    # Through JSON: parts may share objects, and the report has to say what was sent.
    return [Request(*json.loads(json.dumps(step))) for step in steps[:length]]


# --------------------------------------------------------------------------------------------------
# Running and checking.

# The accounts of a query, which differ between paths by design; tests/differential.py checks them.
ACCOUNTS = ("billing", "performance")
DUMPED = ("namespaces", "docs", "branches", "pins", "layouts", *index.TABLES)


class Machine:
    """The application on one database, with the model of what it should hold."""

    def __init__(self, directory):
        self.path = Path(directory) / "sequence.db"
        self.model = {}
        self.tally = Counter()
        self.client = None
        self.open()

    def open(self):
        """Start the server; the background work of a start is over before the first request."""
        self.close()
        app = create_app(self.path, KEY)
        self.store, self.worker = app.state.startup.store, app.state.startup.worker
        self.client = TestClient(app, headers={"Authorization": f"Bearer {KEY}"})
        self.client.__enter__()
        ensure(app.state.startup.wait(30), "startup work does not finish")

    def close(self):
        """Stop the server."""
        if self.client is not None:
            self.client.__exit__(None, None, None)
            self.client = None

    def send(self, request):
        """The response to one request; an exception the application does not handle is raised."""
        data = request.body
        if data is not None:
            data = (data if isinstance(data, str) else json.dumps(data)).encode()
        if request.headers.get("content-encoding") == "gzip":
            data = gzip.compress(data)
        headers = {"content-type": "application/json"} | request.headers
        return self.client.request(request.method, request.path, content=data, headers=headers)

    def ask(self, name, body, scan=False):
        """(status, result without its accounts) of a query."""
        with differential.environment(REEF_INDEX="0" if scan else None):
            response = self.send(Request("POST", f"/v2/namespaces/{name}/query", body))
        result = response.json()
        if response.status_code == 200:
            for part in ACCOUNTS:
                ensure(isinstance(result.pop(part, None), dict), f"no {part} in a query response")
        return response.status_code, result

    def dump(self):
        """{namespace: {table: rows}} of everything stored for each namespace, at rest.

        The background jobs of earlier writes also change tables, so they end first.
        """
        ensure(self.worker.wait_idle(60), "background work does not finish")
        found = {}
        with self.store.transaction() as db:
            for table in DUMPED:
                for name, *row in db.execute(f"SELECT name,* FROM {table}"):
                    found.setdefault(name, {}).setdefault(table, []).append(tuple(row))
            for name, *row in db.execute("SELECT name,key,body FROM docs JOIN payloads USING(pid)"):
                found[name].setdefault("payloads", []).append(tuple(row))
            broken = db.execute("PRAGMA foreign_key_check").fetchall()
            ensure(not broken, "foreign keys broken", [], [tuple(row) for row in broken])
            orphans = db.execute(
                "SELECT count(*) FROM payloads WHERE pid NOT IN (SELECT pid FROM docs)"
            ).fetchone()[0]
            ensure(orphans == 0, "payloads without a document", 0, orphans)
        return found

    def step(self, request):
        """Send one request and check everything that can be known about its outcome."""
        if request.method == "RESTART":
            before = self.dump()
            self.open()
            # A start indexes what is not indexed, for example after DELETE .../index.
            self.unchanged(before, "a restart", but=tuple(index.TABLES))
            for name in self.model:
                self.verify(name)
            return
        _, version, _, name, *tail = [*request.path.split("?")[0].split("/"), None]
        tail = "/".join(part for part in tail if part)
        write = (request.method, tail) in {
            ("POST", ""),
            ("POST", "async"),
            ("POST", "schema"),
            ("PATCH", "metadata"),
            ("DELETE", ""),
            ("DELETE", "index"),
        }
        before = self.dump()
        expected = self.expectation(request, version, name, tail) if write else None
        response = self.send(request)
        status = response.status_code
        self.tally[f"{'write' if write else 'read'} {status}"] += 1
        keyless = status == 503 and "encryption" in json.dumps(request.body)
        ensure(
            status in (200, 202, 400, 404, 422) or keyless,
            f"status {status}",
            "2xx or 4xx",
            response.text,
        )
        answer = response.json() if request.method != "HEAD" else None
        if status >= 400:
            shape = isinstance(answer, dict) and answer.get("status") == "error" and answer.get("error")
            ensure(isinstance(shape, str), "an error without its documented body", None, answer)
        if not write or status >= 400:
            self.unchanged(before, "a refused write" if write else "a read")
            if status < 400:
                self.check_read(request, name, tail, answer)
            elif tail == "query" and version == "v2" and not isinstance(request.body, str):
                self.check_query(name, request.body, (status, answer))
            return
        if tail == "async":
            state = self.send(Request("GET", response.headers["location"])).json()
            ensure(state.get("status") == "finished", "a copy that does not finish", None, state)
            if "error" in state["result"]:
                self.unchanged(before, "a failed copy")
                return
            answer = state["result"]["success"]
        self.unchanged(before, "a write to another namespace", but=name)
        self.commit(request, name, tail, answer, expected)

    def unchanged(self, before, what, but=()):
        """Everything stored is as `before`, except for a namespace or for some tables."""
        after = self.dump()
        skipped = (but,) if isinstance(but, str) else but
        for name in (before.keys() | after.keys()) - set(skipped):
            old, new = before.get(name, {}), after.get(name, {})
            for table in (old.keys() | new.keys()) - set(skipped):
                ensure(
                    old.get(table) == new.get(table),
                    f"{what} changed table {table}",
                    old.get(table),
                    new.get(table),
                )

    def expectation(self, request, version, name, tail):
        """(rows, affected ids or None) if the write is accepted, or None when only the store can say."""
        body = request.body
        rows = self.model.get(name, {})
        try:
            if request.method == "DELETE" and tail == "":
                return None, None
            if request.method in ("PATCH", "DELETE"):
                return rows, None
            if tail == "schema":
                return predict(rows, {"schema": body})[0], None
            source = body.get("copy_from_namespace") or body.get("branch_from_namespace")
            if source is not None:
                source = source["source_namespace"] if isinstance(source, dict) else source
                return self.model[source], None
            if version == "v1":
                body = translated(body)
            try:
                return predict(rows, body)
            except Unknown:
                found = body.get("delete_by_filter") or body["patch_by_filter"]["filters"]
                status, answer = self.ask(name, EVERYTHING | {"filters": found}, scan=True)
                if status != 200:
                    return None
                return predict(rows, body, lambda _: [row["id"] for row in answer["rows"]])
        except (Unknown, KeyError, TypeError, ValueError, AttributeError, IndexError):
            return None  # A mutated body that the model does not understand.

    def commit(self, request, name, tail, answer, expected):
        """Check an accepted write by reading it back both ways, then adopt it."""
        if request.method == "DELETE" and tail == "":
            self.model.pop(name, None)
            ensure(self.ask(name, EVERYTHING)[0] == 404, "a deleted namespace that still answers")
            return
        status, scanned = self.ask(name, EVERYTHING, scan=True)
        ensure(status == 200, "a written namespace that cannot be read", 200, scanned)
        stored = {row["id"]: canonical(row) for row in scanned["rows"]}
        ensure(len(stored) == len(scanned["rows"]), "a document returned twice")
        indexed = self.ask(name, EVERYTHING)[1]
        ensure(indexed == scanned, "index and scan disagree on all documents", scanned, indexed)
        self.tally["predicted" if expected else "adopted"] += 1
        if expected:
            rows, affected = expected
            rows = {key: canonical(row) for key, row in rows.items()}
            if stored != rows:
                wrong = [k for k in {**rows, **stored} if rows.get(k) != stored.get(k)]
                raise Broken(
                    "an accepted write stored something else",
                    {str(key): rows.get(key) for key in wrong[:3]},
                    {str(key): stored.get(key) for key in wrong[:3]},
                )
            if affected:
                self.check_report(request.body, answer, affected)
        self.model[name] = stored
        self.verify(name)

    def verify(self, name):
        """The index of a namespace holds exactly what its documents call for."""
        with self.store.transaction() as db:
            problems = index.verify(self.store, db, name)
        ensure(not problems, "index verifier", [], problems)

    def check_report(self, body, answer, affected):
        """The counts and ids a write response gives for the documents it changed."""
        total = sum(map(len, affected.values()))
        ensure(answer["rows_affected"] == total, "rows_affected", total, answer)
        for action, ids in affected.items():
            count = answer.get(f"rows_{action}", 0)
            ensure(count == len(ids), f"rows_{action}", len(ids), answer)
            if body.get("return_affected_ids"):
                reported = answer.get(f"{action}_ids", [])
                same = len(reported) == len(ids) and set(reported) == ids
                ensure(same, f"{action}_ids", list(ids), answer)

    def check_read(self, request, name, tail, answer):
        """An accepted read agrees with the model."""
        rows = self.model.get(name, {})
        if request.path.startswith("/v1/namespaces?"):
            names = [item["id"] for item in answer["namespaces"]]
            size = int(request.path.partition("=")[2])
            ensure(names == sorted(self.model)[:size], "namespace list", sorted(self.model), names)
        elif tail == "metadata":
            count = answer.get("approx_row_count", answer.get("approx_num_rows"))
            ensure(count == len(rows), "metadata row count", len(rows), answer)
            schema = self.send(Request("GET", f"/v1/namespaces/{name}/schema")).json()
            ensure(answer["schema"].keys() == schema.keys(), "metadata schema", schema, answer)
        elif tail == "schema":
            known = {"id"}.union(*rows.values()) if rows else set()
            ensure(known <= answer.keys(), "schema lacks a stored attribute", sorted(known), answer)
        elif tail == "" and request.method == "GET":
            ensure(answer["ids"] == sorted(rows), "v1 export", sorted(rows), answer["ids"])
        elif tail == "_debug/recall":
            ensure(answer["avg_recall"] == 1.0, "recall with every cluster probed", 1.0, answer)
        elif tail == "explain_query":
            ensure(isinstance(answer.get("plan_text"), str), "explain without a plan", None, answer)
        elif tail == "query" and isinstance(answer, list):
            self.check_old_query(request.body, rows, answer)
        elif tail == "query":
            answer = {key: value for key, value in answer.items() if key not in ACCOUNTS}
            self.check_query(name, request.body, (200, answer))

    def check_old_query(self, body, rows, answer):
        """A v1 answer holds the right number of documents, with their stored values."""
        ids = [item["id"] for item in answer]
        ensure(len(set(ids)) == len(ids) and set(ids) <= rows.keys(), "v1 ids", sorted(rows), ids)
        for item in answer:
            for key, value in (item.get("attributes") or {}).items():
                ensure(rows[item["id"]].get(key) == value, "v1 value", rows[item["id"]], item)

    def check_query(self, name, body, answer):
        """The scan gives the same answer, and related questions have consistent answers."""
        scanned = self.ask(name, body, scan=True)
        ensure(scanned == answer, "index and scan disagree", scanned, answer)
        status, result = answer
        if status != 200 or not isinstance(body, dict):
            return
        if "queries" in body:
            ensure(result.keys() == {"results"}, "shape of a multi-query", "results", result)
            if "rerank_by" not in body:
                shared = {k: body[k] for k in ("vector_encoding", "consistency") if k in body}
                for part, given in zip(body["queries"], result["results"], strict=True):
                    alone = self.ask(name, part | shared)
                    ensure(alone == (200, given), "a subquery alone gives another answer", alone, given)
            return
        if "aggregate_by" in body:
            grouped = "group_by" in body
            shape = {"aggregation_groups" if grouped else "aggregations"}
            ensure(result.keys() == shape, "shape of an aggregation", list(shape), result)
        else:
            self.check_rows(name, body, result)
        if body.get("filters") is not None:
            self.check_complement(name, body["filters"])

    def check_complement(self, name, expr):
        """A filter and its negation split the documents."""
        count = {"aggregate_by": {"n": ["Count"]}}
        counts = [self.ask(name, count | {"filters": e}) for e in (expr, ["Not", expr])]
        if all(status == 200 for status, _ in counts):
            total = sum(result["aggregations"]["n"] for _, result in counts)
            size = len(self.model[name])
            ensure(total == size, "a filter and its negation do not split the rows", size, total)

    def check_rows(self, name, body, result):
        """Stored values, no repeated document, the limits kept, and pages cut from one order."""
        ensure(result.keys() == {"rows"}, "shape of a ranked query", "rows", result)
        rows, stored = result["rows"], self.model[name]
        ids = [row["id"] for row in rows]
        ensure(len(set(ids)) == len(ids), "a document returned twice", None, ids)
        limit = body.get("limit", body.get("top_k"))
        total = limit["total"] if isinstance(limit, dict) else limit
        ensure(len(rows) <= total, "more rows than the limit", total, len(rows))
        computed = {"id", "$dist", *(body.get("compute_attributes") or {})}
        if body.get("vector_encoding") == "base64":
            computed |= {"vector", "late", *differential.VECTORS}
        for row in rows:
            ensure(row["id"] in stored, "an unknown document", None, row)
            values = canonical({key: value for key, value in row.items() if key not in computed})
            actual = {key: stored[row["id"]].get(key) for key in values}
            ensure(values == actual, "a value that is not stored", actual, values)
        if isinstance(limit, dict) and "per" in limit:
            names, most = limit["per"]["attributes"], limit["per"]["limit"]
            groups = Counter(
                json.dumps([stored[key].get(attribute) for attribute in names], sort_keys=True)
                for key in ids
                # The model does not tell an empty array from a missing one, which form two groups.
                if not any(a in differential.ARRAYS and a not in stored[key] for a in names)
            )
            ensure(not groups or max(groups.values()) <= most, "limit.per", most, groups)
        elif re.fullmatch("asc|desc", str(body["rank_by"][-1])):
            count = {"aggregate_by": {"n": ["Count"]}, "filters": body.get("filters")}
            found = self.ask(name, count)[1]["aggregations"]["n"]
            wanted = min(total, max(0, found - body.get("offset", 0)))
            ensure(len(rows) == wanted, "page size against the count", wanted, len(rows))
        if offset := body.get("offset"):
            whole = {k: v for k, v in body.items() if k not in ("offset", "limit", "top_k")}
            whole["limit"] = offset + total
            if isinstance(limit, dict):
                whole["limit"] = limit | {"total": offset + total}
            status, longer = self.ask(name, whole)
            ensure(status == 200, "a page is accepted but not the pages before it", 200, longer)
            ensure(longer["rows"][offset:] == rows, "a page is not part of the longer one", longer, rows)


class Failure(NamedTuple):
    """The first request that broke something: its position, the kind of defect and the text."""

    position: int
    kind: str
    text: str


def _kind(error):
    if isinstance(error, Broken):
        return error.kind
    frames = [f for f in traceback.extract_tb(error.__traceback__) if "/reef/reef/" in f.filename]
    place = f"{Path(frames[-1].filename).name}:{frames[-1].lineno}" if frames else "the test"
    return f"{type(error).__name__} at {place}"


def run(seed, requests, tally=None):
    """The Failure of a sequence on a fresh database, or None."""
    rng = random.Random(f"{seed}/thresholds")
    thresholds = differential.draw_thresholds(rng, rng.choice(differential.PROFILES))
    with TemporaryDirectory(prefix="reef-seq-") as directory:
        keys = Path(directory) / "keys.json"
        keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
        settings = differential.environment(
            REEF_KEYS_FILE=str(keys), REEF_ANN_PROBES="all", REEF_INDEX=None
        )
        with settings, differential.replaced(*thresholds):
            machine = Machine(directory)
            try:
                for position, request in enumerate(requests):
                    try:
                        machine.step(request)
                    except Exception as error:
                        text = "".join(traceback.format_exception(error)[-3:])
                        return Failure(position, _kind(error), text)
            finally:
                machine.close()
                if tally is not None:
                    tally.update(machine.tally)
    return None


def reduce(requests, fails):
    """A shorter list with smaller bodies that still `fails`, by delta debugging within a time limit."""
    stop = time.monotonic() + REDUCTION_SECONDS

    def still(candidate):
        return bool(candidate) and time.monotonic() < stop and fails(candidate)

    requests = _shorter(requests, still)
    for position, request in enumerate(requests):
        for field, part in enumerate(request):
            if isinstance(part, (dict, list)):

                def put(value, position=position, field=field):
                    changed = list(requests)
                    items = list(changed[position])
                    items[field] = value
                    changed[position] = type(request)(*items) if type(request) is Request else items
                    return changed

                requests = put(_smaller(part, lambda value: still(put(value))))
    return requests


def _shorter(items, still):
    """A list without the runs of items that are not needed, long runs tried first."""
    size = len(items)
    while size:
        start = 0
        while start < len(items):
            shorter = items[:start] + items[start + size :]
            if still(shorter):
                items = shorter
            else:
                start += size
        size //= 2
    return items


def _smaller(node, still):
    """A JSON value without the parts that are not needed, at any depth."""
    if isinstance(node, list):
        while len(node) == 2 and node[0] in ("And", "Or", "Not") and isinstance(node[1], list):
            children = [node[1]] if node[0] == "Not" else node[1]
            child = next((c for c in children if isinstance(c, list) and still(c)), None)
            if child is None:
                break
            node = child
        node = _shorter(node, still)
    elif isinstance(node, dict):
        names = _shorter(list(node), lambda names: still({name: node[name] for name in names}))
        node = {name: node[name] for name in names}
    else:
        return node
    for key in range(len(node)) if isinstance(node, list) else list(node):

        def put(value, key=key):
            changed = node.copy()
            changed[key] = value
            return changed

        node = put(_smaller(node[key], lambda value: still(put(value))))
    return node


def check_sequence(seed, requests, tally=None):
    """Fail with the reduced sequence unless every request keeps every invariant."""
    failure = run(seed, requests, tally)
    if failure is None:
        return
    prefix = requests[: failure.position + 1]

    def fails(shorter):
        again = run(seed, shorter)
        return again is not None and again.kind == failure.kind

    smallest = reduce(prefix, fails)
    last = run(seed, smallest) or failure
    report = {"seed": seed, "requests": smallest}
    pytest.fail(
        f"{failure.kind}\nseed={seed} step={failure.position}, reduced from {len(prefix)} requests to "
        f"{len(smallest)}:\n"
        + "\n".join(f"  {json.dumps(request)}" for request in smallest)
        + f"\n{last.text}\n"
        f"REEF_SEQ_REPLAY file: {json.dumps(report)}",
        pytrace=False,
    )


@pytest.mark.skipif(REPLAY is not None, reason="REEF_SEQ_REPLAY is set")
@pytest.mark.parametrize("seed", SEEDS)
def test_sequences(seed):
    tally = Counter()
    for number, start in enumerate(range(0, STEPS, LENGTH)):
        name = f"{seed}/{number}"
        check_sequence(name, make_sequence(name, min(LENGTH, STEPS - start)), tally)
    print(f"seed {seed}: {dict(sorted(tally.items()))}")
    # A run of refused requests would show little; a short one may begin with an unlucky delete.
    accepted = sum(count for name, count in tally.items() if name.endswith(" 200"))
    assert STEPS < 400 or accepted > STEPS * 0.4, tally


@pytest.mark.skipif(REPLAY is None, reason="REEF_SEQ_REPLAY is not set")
def test_replay():
    report = json.loads(Path(REPLAY).read_text())
    failure = run(report["seed"], [Request(*request) for request in report["requests"]])
    assert failure is None, failure.text


def test_a_planted_fault_is_reduced(monkeypatch):
    """A delete that leaves its document in place is found and cut down to a few requests."""
    from reef.store import Store

    real = Store.write

    def forgetful(self, db, name, body, **options):
        kept = {key: value for key, value in body.items() if key != "deletes"}
        return real(self, db, name, kept if len(kept) > 0 else body, **options)

    requests = make_sequence("planted", 40)
    row = {"id": 1, "n": 1}
    clean = [
        Request("POST", "/v2/namespaces/n0", {"upsert_rows": [row, {"id": 2, "n": 2}]}),
        *[request for request in requests if "/n0" not in request.path][:10],
        Request("POST", "/v2/namespaces/n0", {"deletes": [1], "patch_rows": [{"id": 2, "n": 3}]}),
    ]
    monkeypatch.setattr(Store, "write", forgetful)
    with pytest.raises(pytest.fail.Exception) as failure:
        check_sequence("planted", clean)
    assert "stored something else" in str(failure.value)
    assert "requests to 2:" in str(failure.value)
