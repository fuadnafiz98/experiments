"""Compare proofs/Access.lean with the key loader, the access checks and the running server."""

import json
import logging
import os
import random
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import quote

from fastapi.testclient import TestClient
from starlette.routing import compile_path

from reef import access, api

ROOT = Path(__file__).resolve().parent.parent
ADMIN = "admin-key"
ALL_PERMISSIONS = ("list", "read", "write", "admin", "metrics")
PREFIXES = ("", "t", "team-", "team-a", "ops-", "ops-x.Y_1")
BAD_PREFIXES = ("a/b", "é", "n" * 129, "a b")
NAMESPACES = ("team-a", "team-ab", "team-b", "ops-x.Y_1", "ops-z", "other")
KEYS = ("k1", "k2", "two words", "~!@#$%^&*()", "Bearer", "K1", "k" * 40)
BAD_KEYS = ("", " k1", "k1 ", "k\t", "k\n", "ké", "k\x7f", " ")
TAILS = (
    *("query", "explain_query", "_debug/recall", "schema", "async", "metadata", "index"),
    *("hint_cache_warm", "operations/some-token", "operations", "", "Query", "schema/x", "x"),
)
METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "get")
FIELDS = (
    *("upsert_condition", "patch_condition", "delete_condition"),
    *("patch_by_filter", "delete_by_filter", "return_affected_ids"),
)
BLIND = {"key": "write-only", "prefix": "", "permissions": ["write"]}
REGIONS = (None, "local", "eu west", "")
SOURCE_KEY = re.compile(
    "Invalid source API key|Copy source region must match|must name the source namespace"
)


def value(kind):
    """Return the JSON value of a kind that the model tells apart, chosen by the caller for "other"."""
    if kind.startswith("="):
        return kind[1:]
    return {"null": None, "no": False, "zero": 0}[kind]


class Generator:
    """Random configurations, requests and bodies, with the form that the model reads."""

    def __init__(self, seed):
        self.rng = random.Random(seed)

    def scope(self):
        """Return the scope fields of an entry: one prefix, several, names, or prefixes and names."""
        rng = self.rng
        scope = {}
        form = rng.randrange(6)
        if form < 3:
            scope["prefix"] = rng.choice(PREFIXES)
        if form in (2, 3, 5):
            scope["names"] = rng.sample((*NAMESPACES, "missing"), rng.randrange(1, 4))
        if form > 3:
            scope["prefixes"] = rng.sample(PREFIXES[1:], rng.randrange(1, 4))
        return scope

    def entry(self, valid):
        rng = self.rng
        permissions = rng.choices(ALL_PERMISSIONS, k=rng.choice((1, 1, 2, 3)))
        entry = {"key": rng.choice(KEYS), **self.scope(), "permissions": permissions}
        if not valid:
            fault = rng.randrange(4)
            if fault == 0:
                entry["key"] = rng.choice(BAD_KEYS)
            elif fault == 1:
                bad = rng.choice(BAD_PREFIXES)
                entry |= rng.choice(
                    (
                        {"prefix": bad},
                        {"prefixes": rng.choice(([], ["t", bad]))},
                        {"names": rng.choice(([], ["team-a", bad], [""]))},
                    )
                )
                if rng.random() < 0.2:
                    entry = {field: entry[field] for field in ("key", "permissions")}
            elif fault == 2:
                entry["permissions"] = rng.choice(([], ["Read"], [*permissions, "delete"], [""]))
        return entry

    def configuration(self, valid=None):
        rng = self.rng
        if valid is None:
            valid = rng.random() < 0.7
        entries = [self.entry(valid or rng.random() < 0.6) for _ in range(rng.randrange(1, 7))]
        if valid:
            entries = list({entry["key"]: entry for entry in entries}.values())
        reader = rng.choice(("", "", "reader-key")) if valid else rng.choice(("", "k1", ADMIN, " r"))
        admin = ADMIN if valid or rng.random() < 0.8 else rng.choice(("", "k2", "a ", "é"))
        return {
            "op": "load",
            "admin": admin,
            "reader": reader,
            "file": entries,
            "region": rng.choice(REGIONS),
        }

    def key(self, configuration):
        keys = [configuration["admin"], configuration["reader"] or "none"]
        keys += [entry["key"] for entry in configuration["file"]] * 3
        return self.rng.choice(keys)

    def authorization(self, configuration, plain=False):
        key = self.key(configuration)
        if plain or self.rng.random() < 0.93:
            return f"Bearer {key}"
        return self.rng.choice(
            (key, f"bearer {key}", f"Bearer  {key}", f"Bearer {key} ", "", "Bearer unknown", "Bearer é")
        )

    def inspecting(self):
        """Return the body fields that read documents, and their kinds for the model."""
        rng = self.rng
        fields, kinds = {}, []
        for name in FIELDS:
            kind = "absent"
            if rng.random() < 0.12:
                kind = rng.choice(("null", "no", "zero", "=", "=x", "other", "other"))
            kinds.append(kind)
            if kind == "other":
                fields[name] = rng.choice((True, 1, [], {}, ["id", "Gte", 0], ["tag", "Eq", "x"]))
            elif kind == "zero":
                fields[name] = rng.choice((0, 0.0, -0.0))
            elif kind != "absent":
                fields[name] = value(kind)
        return fields, kinds

    def source(self, configuration):
        """Return a source of a copy or branch and its model form: [], [name] or [key, region, name]."""
        rng = self.rng
        name = rng.choice(["=" + n for n in NAMESPACES] * 3 + ["=", "=missing", "null", "other"])
        spelled = [1] if name == "other" else value(name)
        if rng.random() < 0.4:
            return spelled, [name]
        source, model = {}, ["absent", "absent", name]
        if rng.random() < 0.6:
            model[0] = "=" + self.key(configuration)
            if rng.random() < 0.15:
                model[0] = rng.choice(["=" + k for k in BAD_KEYS] + ["=unknown", "null", "no", "other"])
            source["source_api_key"] = ["k1"] if model[0] == "other" else value(model[0])
        if rng.random() < 0.3:
            model[1] = rng.choice(
                ("=local", "=local", "=eu west", "=", "= ", "=\u2003", "null", "other")
            )
            if rng.random() < 0.6 and configuration["region"] is not None:
                model[1] = "=" + configuration["region"]
            source["source_region"] = ["local"] if model[1] == "other" else value(model[1])
        if rng.random() < 0.05:
            model[2] = "absent"
        else:
            source["source_namespace"] = spelled
        return source, model

    def body(self, configuration):
        body, inspecting = self.inspecting()
        copy = branch = []
        if self.rng.random() < 0.45:
            body["copy_from_namespace"], copy = self.source(configuration)
        if self.rng.random() < 0.2:
            body["branch_from_namespace"], branch = self.source(configuration)
        return body, {"inspecting": inspecting, "copy": copy, "branch": branch}

    def path(self):
        rng = self.rng
        if rng.random() < 0.1:
            return rng.choice(("/", "/healthz", "/metrics", "/v1/namespaces", "/v2/namespaces", "/v1"))
        name = rng.choice((*NAMESPACES, *NAMESPACES, "t", "team", "", "TEAM-a"))
        path = f"/{rng.choice(('v1', 'v2'))}/namespaces/{name}"
        if rng.random() < 0.7:
            path += "/" + rng.choice(TAILS)
        if rng.random() < 0.06:
            at = rng.randrange(1, len(path))
            path = path[:at] + rng.choice(("", "/", "a", "1", ".")) + path[at + rng.randrange(2) :]
        return path


def value_of(kind):
    return [1] if kind == "other" else None if kind == "absent" else value(kind)


def forwarded(checked, sent, field, model):
    """Return the source field of a checked body in the form of the model."""
    if checked.get(field) == sent.get(field):
        return model
    if checked[field] == {"source_namespace": value_of(model[-1])}:
        return ["absent", "absent", model[-1]]
    return ["changed"]


def environment(configuration, directory):
    path = Path(directory) / "access.json"
    path.write_text(json.dumps(configuration["file"]))
    kept = {name: text for name, text in os.environ.items() if not name.startswith("REEF_")}
    kept |= {"REEF_ACCESS_FILE": str(path), "REEF_READ_KEY": configuration["reader"]}
    if configuration["region"] is not None:
        kept["REEF_REGION"] = configuration["region"]
    return mock.patch.dict(os.environ, kept, clear=True)


def load(configuration, directory):
    with environment(configuration, directory):
        try:
            return access.load(configuration["admin"])
        except (RuntimeError, ValueError):
            return None


BODY_ROUTES = [compile_path(route)[0] for route in (api.V1, api.V2, api.V2 + "/async")]


def direct(grants, region, method, path, authorization, body, model):
    """Return the decision of the functions of reef/access.py, called as the server calls them."""
    if path == "/healthz":
        return [model["copy"], model["branch"]]
    headers = {"authorization": authorization} if authorization else {}
    request = SimpleNamespace(scope={"path": path}, method=method, headers=headers)
    grant = access.authenticate(request, grants)
    if grant is None:
        return "unauthenticated"
    try:
        grant.authorize(request)
        if method != "POST" or not any(route.match(path) for route in BODY_ROUTES):
            return [model["copy"], model["branch"]]
        checked = grant.check_sources(body, grants, region)
    except access.Forbidden:
        return "forbidden"
    except ValueError:
        return "invalid"
    if {f: checked.get(f) for f in FIELDS} != {f: body.get(f) for f in FIELDS}:
        return "changed"
    return [
        forwarded(checked, body, "copy_from_namespace", model["copy"]),
        forwarded(checked, body, "branch_from_namespace", model["branch"]),
    ]


def direct_cases(generator, configurations, requests, directory, record):
    for _ in range(configurations):
        configuration = generator.configuration()
        grants = load(configuration, directory)
        record("load", configuration, "refused" if grants is None else "loaded")
        if grants is None:
            continue
        for _ in range(requests):
            method = generator.rng.choice((*METHODS, "GET", "POST", "POST", "POST", "POST"))
            path = generator.path()
            if generator.rng.random() < 0.3:
                method, path = "POST", generator.rng.choice(("/v1", "/v2")) + "/namespaces/team-ab"
            authorization = generator.authorization(configuration)
            body, model = generator.body(configuration)
            actual = direct(grants, configuration["region"], method, path, authorization, body, model)
            case = {"op": "decide", "method": method, "path": path, "authorization": authorization}
            record("functions", case | model, actual)
        for key, grant in grants:
            answer = grant.change_answer("stored", {"read_only": True})
            actual = {"stored": "stored"}.get(str(answer), "changed")
            record("answers to a change", {"op": "metadata", "authorization": key.decode()}, actual)


def content(store):
    """Return what every namespace holds, without the state of its index."""
    with store.transaction() as db:
        found = {}
        for row in db.execute("SELECT * FROM namespaces").fetchall():
            row = dict(row)
            name = row["name"]
            row.pop("updated")
            row["documents"] = sorted(map(repr, store.documents(db, name)))
            for table in ("pins", "branches"):
                rows = db.execute(f"SELECT * FROM {table} WHERE name=?", (name,)).fetchall()
                row[table] = [tuple(r) for r in rows]
            found[name] = json.dumps(row, default=str, sort_keys=True)
        return found


def markers(text):
    return set(re.findall(r"secret\d+x\w+?x", text))


class Server:
    """One application with documents that carry a mark of their namespace."""

    def __init__(self, generator, configuration, directory, database):
        self.generator = generator
        self.configuration = configuration
        self.count = 0
        with environment(configuration, directory):
            self.app = api.create_app(Path(directory) / database, configuration["admin"])
        self.store = self.app.state.startup.store

    def send(self, method, path, authorization, body=None):
        headers = {"Authorization": authorization} if authorization else {}
        options = {} if body is None else {"json": body}
        return self.client.request(
            method, quote(path, safe="/"), headers=headers, follow_redirects=False, **options
        )

    def seed(self):
        admin = f"Bearer {self.configuration['admin']}"
        with self.store.transaction() as db:
            names = [row[0] for row in db.execute("SELECT name FROM namespaces")]
        for name in names:
            assert self.send("DELETE", f"/v2/namespaces/{name}", admin).is_success
        for number, name in enumerate(NAMESPACES):
            mark = f"secret{number}x{re.sub('[^a-zA-Z]', '', name)}x"
            body = {"upsert_rows": [{"id": 1, "tag": mark, mark: 1}, {"id": 2, "tag": "x"}]}
            assert self.send("POST", f"/v2/namespaces/{name}", admin, body).is_success

    def request(self, endpoints):
        """Return a request to an endpoint, sometimes damaged, with a body that often succeeds."""
        generator, rng = self.generator, self.generator.rng
        method, template = rng.choice(endpoints)
        if rng.random() < 0.4:
            method, template = "POST", rng.choice((api.V1, api.V2, api.V2, api.V2 + "/async"))
        path = template.replace("{name}", rng.choice(NAMESPACES)).replace("{token}", "none")
        damaged = rng.random() < 0.12
        if damaged:
            method, path = rng.choice(METHODS[:6]), generator.path()
        body, model = None, {"inspecting": [], "copy": [], "branch": []}
        if method in ("POST", "PATCH"):
            body = {}
            if template in (api.V1, api.V2, api.V2 + "/async") or damaged:
                body, model = generator.body(self.configuration)
                if not model["copy"] and rng.random() < 0.8 or rng.random() < 0.1:
                    new = {"id": rng.randrange(5), "tag": "new"}
                    body |= rng.choice(({"upsert_rows": [new]}, {"patch_rows": [new]}, {"deletes": [1]}))
            elif template.endswith("/schema"):
                body = rng.choice(({}, {"tag": "string"}, {"tag": "int"}, {"added": "string"}))
            elif template.endswith("/metadata"):
                body = {"read_only": rng.random() < 0.2}
            elif template.endswith("/recall"):
                body = {"num": 1, "top_k": 1}
            else:
                body = {"rank_by": ["id", "asc"], "limit": 5, "top_k": 5, "include_attributes": True}
                if "/v1/" in path:
                    body.pop("limit")
        return method, path, body, model

    def run(self, endpoints, requests, record):
        with TestClient(self.app) as self.client:
            for number in range(requests):
                if number % 25 == 0:
                    self.seed()
                authorization = self.generator.authorization(self.configuration).replace("é", "e")
                self.step(authorization, *self.request(endpoints), record)
            self.seed()
            authorization = f"Bearer {BLIND['key']}"
            model = {"inspecting": [], "copy": [], "branch": []}
            for method, tail, body in (
                ("POST", "schema", {}),
                ("PATCH", "metadata", {"read_only": True}),
            ):
                path = f"/v1/namespaces/{NAMESPACES[0]}/{tail}"
                self.step(authorization, method, path, body, model, record)

    def step(self, authorization, method, path, body, model, record):
        """Send one request and record the decision and what it changed and showed."""
        before = content(self.store)
        response = self.send(method, path, authorization, body)
        after = content(self.store)
        if response.status_code >= 500:
            raise AssertionError(f"{method} {path} {body}: {response.status_code} {response.text}")
        actual = {401: "unauthenticated", 403: "forbidden"}.get(response.status_code)
        if actual is None:
            actual = "invalid" if SOURCE_KEY.search(response.text) else "allowed"
        parts = path.split("/")
        target = parts[3] if len(parts) > 3 else None
        changed = {n for n in before.keys() | after.keys() if before.get(n) != after.get(n)}
        sources = {kinds[-1][1:] for kinds in (model["copy"], model["branch"]) if kinds}
        known = markers(json.dumps(body)) | markers(before.get(target, ""))
        known = known.union(*(markers(before.get(name, "")) for name in sources))
        case = {"op": "decide", "method": method, "path": path, "authorization": authorization}
        effect = {
            "method": method,
            "path": path,
            "status": response.status_code,
            "changed": changed,
            "target": target,
            "gained": markers(after.get(target, "")) - known,
            "shown": markers(response.text),
            "stored": markers(before.get(target, "")),
        }
        record("requests", case | model, actual, effect)
        if self.generator.rng.random() < 0.1:
            self.list(after, record)

    def list(self, stored, record):
        authorization = self.generator.authorization(self.configuration, plain=True)
        asked = self.generator.rng.choice(("", "t", "team-a", "team-ab", "ops", "z", "team-abc"))
        response = self.client.get(
            "/v1/namespaces",
            params={"prefix": asked, "page_size": 1000},
            headers={"Authorization": authorization},
        )
        if response.status_code == 200:
            case = {"op": "list", "authorization": authorization, "asked": asked}
            names = [row["id"] for row in response.json()["namespaces"]]
            record("listings", case | {"names": sorted(stored)}, names)


def routes(app):
    found = set()

    def visit(items):
        for route in items:
            nested = getattr(getattr(route, "original_router", None), "routes", None)
            if nested is not None:
                visit(nested)
            else:
                found.update((method, route.path) for method in route.methods)

    visit(app.routes)
    return found


def evaluate(lean, cases):
    """Return the answers of the model; Lean checks every theorem before it answers."""
    result = subprocess.run(
        [lean, "-DwarningAsError=true", "--run", str(ROOT / "proofs" / "Access.lean")],
        input="".join(json.dumps(case) + "\n" for case in cases),
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    )
    return [json.loads(line) for line in result.stdout.splitlines()]


def effect_faults(effect, verdict, table):
    """Yield what a request did or showed that the endpoint table of the model does not permit."""
    endpoints = (
        flags
        for (method, template), flags in table.items()
        if method == effect["method"] and compile_path(template)[0].match(effect["path"])
    )
    mutates, reveals, answers_change = next(endpoints, (False, False, False))
    if effect["changed"] and not (
        verdict == "allowed" and mutates and effect["changed"] == {effect["target"]}
    ):
        yield f"changed {sorted(effect['changed'])}"
    if effect["gained"]:
        yield f"copied {sorted(effect['gained'])} from a namespace that the request does not name"
    shows = reveals or answers_change and effect["may_read"]
    readable = effect["stored"] if verdict == "allowed" and shows else set()
    if effect["shown"] - readable:
        yield f"showed {sorted(effect['shown'] - readable)}"


def main():
    seed = int(os.environ.get("REEF_ACCESS_SEED", "1"))
    configurations = int(os.environ.get("REEF_ACCESS_CONFIGURATIONS", "400"))
    servers = int(os.environ.get("REEF_ACCESS_SERVERS", "12"))
    logging.disable(logging.WARNING)
    generator = Generator(seed)
    cases = []

    def record(kind, case, actual, effect=None):
        cases.append((kind, case, actual, effect))

    record("endpoints", {"op": "endpoints"}, None)
    with tempfile.TemporaryDirectory() as directory:
        direct_cases(generator, configurations, 60, directory, record)
        for number in range(servers):
            configuration = generator.configuration(valid=True)
            configuration["file"].append(BLIND)
            server = Server(generator, configuration, directory, f"{number}.db")
            record("load", configuration, "loaded")
            served = routes(server.app)
            server.run(sorted(served), 250, record)
    expected = evaluate(os.environ.get("LEAN", "lean"), [case for _, case, _, _ in cases])
    if len(expected) != len(cases):
        raise SystemExit(f"Lean answered {len(expected)} of {len(cases)} cases")
    table = {(method, path): tuple(flags) for method, path, *flags in expected[0]}
    failures = []
    if table.keys() != served:
        failures.append(f"routes: only one side has {sorted(table.keys() ^ served)}")
    counts, verdicts, reached = Counter(), Counter(), Counter()
    grants = {}
    for (kind, case, actual, effect), spec in zip(cases[1:], expected[1:], strict=True):
        counts[kind] += 1
        if kind == "load" and spec == "loaded":
            grants = {f"Bearer {case['admin']}": ["admin"], f"Bearer {case['reader']}": ["read"]}
            grants |= {f"Bearer {entry['key']}": entry["permissions"] for entry in case["file"]}
        verdict = spec if isinstance(spec, str) else "allowed"
        if actual != (verdict if kind == "requests" else spec):
            failures.append(f"{kind}: {case} Lean={spec} Python={actual} {effect or ''}")
        if kind in ("functions", "requests", "load"):
            verdicts[kind, verdict] += 1
        if kind == "requests":
            permissions = grants.get(case["authorization"], [])
            effect["may_read"] = bool({"read", "admin"} & set(permissions))
            faults = effect_faults(effect, verdict, table)
            failures += [f"requests: {case} {fault} ({effect['status']})" for fault in faults]
            reached["changed a namespace"] += bool(effect["changed"])
            reached["showed stored content"] += bool(effect["shown"])
            succeeded = verdict == "allowed" and effect["status"] < 300
            reached["succeeded"] += succeeded
            reached["passed the access checks and failed for another reason"] += (
                verdict == "allowed" and not succeeded
            )
            for tail in ("schema", "metadata"):
                reached[f"changed the {tail} without read"] += (
                    succeeded
                    and not effect["may_read"]
                    and case["method"] in ("POST", "PATCH")
                    and case["path"].endswith(f"/{tail}")
                )
    for kind in ("load", "functions", "requests", "answers to a change", "listings"):
        print(f"Lean and Python compared on {counts[kind]} cases: {kind}")
    print("; ".join(f"{kind} {name} {n}" for (kind, name), n in sorted(verdicts.items())))
    print("Requests that " + ", ".join(f"{name}: {n}" for name, n in sorted(reached.items())))
    outcomes = [(k, v) for k in ("functions", "requests") for v in ("unauthenticated", "forbidden")]
    outcomes += [(k, v) for k in ("functions", "requests") for v in ("invalid", "allowed")]
    outcomes += [("load", "loaded"), ("load", "refused")]
    failures += [f"no case of {outcome}" for outcome in outcomes if not verdicts[outcome]]
    failures += [f"no request that {name}" for name, number in reached.items() if not number]
    for failure in failures[:20]:
        print(failure, file=sys.stderr)
    print(f"{len(failures)} differences with seed {seed}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
