"""Every route with every kind of key: who gets an answer, and what a key can never read or change.

A deliberate difference from https://turbopuffer.com/docs/api-overview: a key that can only write gets
403 for conditional and filter writes, returned ids and copies, whose answers tell what is stored.
REEF_PERMISSION_REQUESTS is the number of random requests for each key with a prefix.
"""

import json
import os
import random
import re

import pytest
from conftest import API_KEY
from fastapi.testclient import TestClient

from reef.api import create_app

REQUESTS = int(os.getenv("REEF_PERMISSION_REQUESTS", "200"))

INSIDE, OUTSIDE = "team-inside", "other-outside"
KEYS = {
    "admin": ("", ["admin"]),
    "reader": ("", ["read"]),
    "writer": ("", ["write"]),
    "lister": ("", ["list"]),
    "monitor": ("", ["metrics"]),
    "editor": ("", ["read", "write"]),
    "team-admin": ("team-", ["admin"]),
    "team-reader": ("team-", ["read"]),
    "team-writer": ("team-", ["write"]),
    "team-lister": ("team-", ["list"]),
    "team-editor": ("team-", ["read", "write", "list"]),
}
SCOPED = [key for key in KEYS if key.startswith("team-")]
V1, V2 = "/v1/namespaces/{name}", "/v2/namespaces/{name}"
QUERY = {"rank_by": ["id", "asc"], "limit": 5, "include_attributes": True}
ROW = {"id": 9, "vector": [1, 0], "note": "new"}
LEGACY_WRITE = {"ids": [9], "vectors": [[1, 0]], "distance_metric": "cosine_distance"}

NAMESPACE_ROUTES = [
    ("POST", V2, {"upsert_rows": [ROW]}, {"write"}, 200),
    ("POST", V2 + "/async", {"copy_from_namespace": "{name}"}, {"read", "write"}, 202),
    ("GET", V1 + "/operations/{token}", None, {"read"}, 404),
    ("DELETE", V1, None, {"write"}, 200),
    ("DELETE", V2, None, {"write"}, 200),
    ("GET", V1 + "/metadata", None, {"read"}, 200),
    ("GET", V2 + "/metadata", None, {"read"}, 200),
    ("DELETE", V1 + "/index", None, {"admin"}, 200),
    ("PATCH", V1 + "/metadata", {"read_only": False}, {"write"}, 200),
    ("GET", V1 + "/schema", None, {"read"}, 200),
    ("POST", V1 + "/schema", {"added": "int"}, {"write"}, 200),
    ("GET", V1 + "/hint_cache_warm", None, "either", 202),
    ("POST", V2 + "/query", QUERY, {"read"}, 200),
    ("POST", V2 + "/explain_query", QUERY, {"read"}, 200),
    ("POST", V1 + "/_debug/recall", {"num": 1}, {"read"}, 200),
    ("GET", V1 + "/_debug/recall", None, {"read"}, 200),
    ("POST", V1, LEGACY_WRITE, {"write"}, 200),
    ("POST", V1 + "/query", {"vector": [1, 0], "top_k": 2}, {"read"}, 200),
    ("GET", V1, None, {"read"}, 200),
    ("HEAD", V1, None, {"read"}, 200),
]
COMMON_ROUTES = [("GET", "/"), ("GET", "/healthz"), ("GET", "/metrics"), ("GET", "/v1/namespaces")]
READING_WRITES = [
    {"upsert_rows": [ROW], "upsert_condition": ["note", "Eq", "x"]},
    {"patch_rows": [{"id": 1, "note": "y"}], "patch_condition": ["note", "Eq", "x"]},
    {"deletes": [1], "delete_condition": ["note", "Eq", "x"]},
    {"patch_by_filter": {"filters": ["note", "Eq", "x"], "patch": {"note": "y"}}},
    {"delete_by_filter": ["note", "Eq", "x"]},
    {"upsert_rows": [ROW], "return_affected_ids": True},
    {"copy_from_namespace": INSIDE},
    {"branch_from_namespace": INSIDE},
]


def secret_of(name):
    return f"secret of {name}"


def seed(client, name):
    """Give a namespace its first content again."""
    client.delete(f"/v2/namespaces/{name}")
    rows = [{"id": i, "vector": [i, 1], "note": secret_of(name)} for i in (1, 2)]
    body = {"distance_metric": "cosine_distance", "upsert_rows": rows}
    assert client.post(f"/v2/namespaces/{name}", json=body).status_code == 200


def content(client, name):
    """The documents and the metadata of a namespace."""
    rows = client.post(f"/v2/namespaces/{name}/query", json=QUERY).json()["rows"]
    return rows, client.get(f"/v2/namespaces/{name}/metadata").json()


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    """A server with all keys and two namespaces."""
    folder = tmp_path_factory.mktemp("keys")
    grants = [
        {"key": key, "prefix": prefix, "permissions": permissions}
        for key, (prefix, permissions) in KEYS.items()
        if key != "admin"
    ]
    (folder / "access.json").write_text(json.dumps(grants))
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("REEF_ACCESS_FILE", str(folder / "access.json"))
        app = create_app(folder / "keys.db", API_KEY)
        with TestClient(app, headers={"Authorization": f"Bearer {API_KEY}"}) as test_client:
            seed(test_client, INSIDE)
            seed(test_client, OUTSIDE)
            yield test_client


def send(client, key, method, path, body=None, headers=None):
    token = API_KEY if key == "admin" else key
    headers = {"Authorization": f"Bearer {token}", **(headers or {})}
    return client.request(method, path, json=body, headers=headers)


def allowed(key, name, needed):
    """Whether a key may use a route of a namespace that needs the permissions."""
    prefix, permissions = KEYS[key]
    if not name.startswith(prefix):
        return False
    if needed == "either":
        return bool({"read", "write", "admin"} & {*permissions})
    return "admin" in permissions or needed <= {*permissions}


def test_the_tables_name_every_route(client):
    served = {(method, route.path) for route in client.app.routes for method in route.methods}
    listed = {(method, path) for method, path, *_ in NAMESPACE_ROUTES} | {*COMMON_ROUTES}
    assert served == listed


@pytest.mark.parametrize("key", KEYS)
def test_namespace_routes(client, key):
    for method, path, body, needed, success in NAMESPACE_ROUTES:
        for name in (INSIDE, OUTSIDE):
            before = content(client, name)
            sent = json.loads(json.dumps(body).replace("{name}", name))
            target = path.replace("{name}", name).replace("{token}", "none")
            if path.endswith("/async"):
                target = target.replace(name, f"{name}-copy")
            answer = send(client, key, method, target, sent)
            shown = (key, method, target, answer.text)
            if allowed(key, name, needed):
                assert answer.status_code == success, shown
                if "read" not in KEYS[key][1] and "admin" not in KEYS[key][1]:
                    assert secret_of(name) not in answer.text, shown
                seed(client, name)
                client.delete(f"/v2/namespaces/{name}-copy")
            else:
                assert answer.status_code == 403, shown
                assert secret_of(name) not in answer.text, shown
                assert content(client, name) == before, shown


@pytest.mark.parametrize("key", KEYS)
def test_routes_without_a_namespace(client, key):
    prefix, permissions = KEYS[key]
    has = {*permissions}
    everywhere = prefix == ""
    assert send(client, key, "GET", "/healthz").status_code == 200
    assert (send(client, key, "GET", "/").status_code == 200) is bool(has & {"read", "admin"})
    metrics = send(client, key, "GET", "/metrics").status_code
    assert metrics == (200 if everywhere and has & {"read", "metrics", "admin"} else 403)
    listed = send(client, key, "GET", "/v1/namespaces")
    assert listed.status_code == (200 if has & {"list", "admin"} else 403)
    if listed.status_code == 200:
        names = [item["id"] for item in listed.json()["namespaces"]]
        assert names == ([OUTSIDE, INSIDE] if everywhere else [INSIDE])
        for asked in ("other", "team", "team-inside", "x"):
            found = send(client, key, "GET", f"/v1/namespaces?prefix={asked}").json()["namespaces"]
            assert [item["id"] for item in found] == [name for name in names if name.startswith(asked)]


@pytest.mark.parametrize("key", ["", "unknown", "team"])
def test_an_unknown_key_gets_401(client, key):
    for method, path, body, *_ in NAMESPACE_ROUTES:
        target = path.replace("{name}", INSIDE).replace("{token}", "none")
        assert send(client, key, method, target, body).status_code == 401
    assert send(client, key, "GET", "/v1/namespaces").status_code == 401


@pytest.mark.parametrize("body", READING_WRITES, ids=lambda body: [*body][-1])
def test_a_key_that_only_writes_cannot_use_writes_that_read(client, body):
    before = content(client, INSIDE)
    target = "team-new" if {"copy_from_namespace", "branch_from_namespace"} & {*body} else INSIDE
    for key in ("writer", "team-writer"):
        answer = send(client, key, "POST", f"/v2/namespaces/{target}", body)
        assert answer.status_code == 403, answer.text
        assert "read permission" in answer.text or "Source namespace" in answer.text
    assert content(client, INSIDE) == before
    assert client.get("/v2/namespaces/team-new/metadata").status_code == 404


NAMES = [
    OUTSIDE,
    "team",
    "Team-inside",
    f"team-/../{OUTSIDE}",
    f"team-%2F..%2F{OUTSIDE}",
    f"%2e%2e/namespaces/{OUTSIDE}",
    f"team-inside%00{OUTSIDE}",
    f"{OUTSIDE}?name={INSIDE}",
    f"{OUTSIDE}#{INSIDE}",
    f"/{OUTSIDE}",
    "other%2Doutside",
    "team-new",
    INSIDE,
]


def random_request(rng):
    """A request that aims at the namespace outside the prefix by its path or by its body."""
    method, path, body, *_ = rng.choice(NAMESPACE_ROUTES)
    headers = {"Prefer": "respond-async"} if rng.random() < 0.2 else None
    if method == "POST" and path == V2 and rng.random() < 0.6:
        source = rng.choice([OUTSIDE, {"source_namespace": OUTSIDE}])
        if isinstance(source, dict) and rng.random() < 0.5:
            source["source_api_key"] = rng.choice([*SCOPED, "unknown"])
        body = {rng.choice(["copy_from_namespace", "branch_from_namespace"]): source}
    elif body and "copy_from_namespace" in body:
        body = {"copy_from_namespace": OUTSIDE}
    path = path.replace("{name}", rng.choice(NAMES)).replace("{token}", "none")
    return method, path, body, headers


@pytest.mark.parametrize("key", SCOPED)
def test_a_prefix_is_never_left(client, key):
    rng = random.Random(key)
    before = content(client, OUTSIDE)
    for _ in range(REQUESTS):
        request = random_request(rng)
        answer = send(client, key, *request)
        shown = (request, answer.status_code, answer.text)
        assert answer.status_code < 500, shown
        assert secret_of(OUTSIDE) not in answer.text, shown
        assert content(client, OUTSIDE) == before, shown
        names = [item["id"] for item in client.get("/v1/namespaces").json()["namespaces"]]
        for name in names:
            assert name == OUTSIDE or name.startswith("team-"), shown
            if name != OUTSIDE:
                rows = client.post(f"/v2/namespaces/{name}/query", json=QUERY).json()["rows"]
                assert secret_of(OUTSIDE) not in json.dumps(rows), shown
        client.delete("/v2/namespaces/team-new")
    seed(client, INSIDE)


def test_the_random_requests_reach_the_namespace_when_the_key_may(client):
    rng = random.Random(0)
    seen = set()
    for _ in range(100):
        method, path, body, headers = random_request(rng)
        answer = send(client, "admin", method, path, body, headers)
        if re.search(OUTSIDE, path) and answer.status_code < 300:
            seen.add(method)
        seed(client, OUTSIDE)
        seed(client, INSIDE)
    assert seen >= {"GET", "POST", "DELETE", "PATCH"}
