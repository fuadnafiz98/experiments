"""Workplace search with one namespace per customer, after https://turbopuffer.com/customers/atlassian

    python benchmarks/use_cases/atlassian.py --url http://127.0.0.1:8953 --key KEY --phases load,warm

Tickets, wiki pages and drive files are cut into chunks with a vector, a title, a text and the groups and
users that may read them. One tenant is very large, the others have a few dozen chunks. All data comes from
a fixed seed, so a later run with other phases (after a restart, for example) asks about the same documents.

Phases: load, warm, cold and hinted (both right after a restart), updates, concurrent, noisy, features,
encryption (needs --encryption-key with a name the server knows) and offboard. The result is one JSON object.
"""

import argparse
import base64
import contextlib
import fcntl
import json
import re
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
from turbopuffer import APIStatusError, Turbopuffer

SEED = 20261227
DIMS = 256
PREFIX = "tenant-"
BIG = PREFIX + "enterprise"
MID = PREFIX + "midsize"
BATCH = 1000
VOCABULARY = 20000
SOURCES = ["jira", "confluence", "gdrive"]
SCHEMA = {
    "id": "string",
    "vector": {"type": f"[{DIMS}]f32", "ann": True},
    "doc_id": "string",
    "source": "string",
    "space": "string",
    "status": "string",
    "is_public": "bool",
    "groups": "[]uuid",
    "users": "[]uuid",
    "updated_at": "datetime",
    "title": {"type": "string", "full_text_search": True, "filterable": False},
    "body": {"type": "string", "full_text_search": True, "filterable": False},
}


def principal(kind, number):
    """Return a stable UUID for a group or user number."""
    return f"{kind:08x}-0000-4000-8000-{number:012x}"


def word(number):
    """Return a pronounceable word for a vocabulary number."""
    syllables = ["ka", "ri", "to", "mu", "se", "lo", "pin", "dar", "ven", "sho"]
    return "".join(syllables[int(digit)] for digit in f"{number:05d}")


WORDS = np.array([word(n) for n in range(VOCABULARY)])


def unit(vectors):
    """Scale vectors to length one."""
    return vectors / np.linalg.norm(vectors, axis=-1, keepdims=True)


class Tenant:
    """The chunks of one customer: spaces are topics, and a space decides who may read it."""

    def __init__(self, name, chunks, number):
        self.name, self.size = name, chunks
        rng = self.rng = np.random.default_rng([SEED, number])
        docs = max(1, chunks // 4)
        spaces = max(2, round(docs**0.5))
        self.group_count = max(4, spaces)
        spread = (1 + np.arange(DIMS)) ** -0.3
        centres = rng.standard_normal((spaces, DIMS)) * spread
        self.doc_space = rng.integers(0, spaces, docs)
        doc_vectors = centres[self.doc_space] + 0.8 * rng.standard_normal((docs, DIMS)) * spread
        self.doc = np.arange(chunks) % docs
        self.space = self.doc_space[self.doc]
        vectors = doc_vectors[self.doc] + 0.5 * rng.standard_normal((chunks, DIMS)) * spread
        self.vectors = unit(vectors).astype(np.float32)
        self.spread = spread
        self.space_groups = rng.integers(0, self.group_count, (spaces, 2))
        self.space_public = rng.random(spaces) < 0.1
        self.doc_user = rng.integers(0, 50, docs)
        self.age = rng.integers(0, 700 * 24 * 60, chunks)
        self.words = np.minimum(rng.zipf(1.25, (chunks, 40)) - 1, VOCABULARY - 1)
        self.title_words = 100 + (self.space[:, None] * 37 + rng.integers(0, 60, (chunks, 5))) % (
            VOCABULARY - 100
        )

    def row(self, i, **changes):
        """Return chunk number i as an upsert row."""
        space = int(self.space[i])
        source = SOURCES[space % 3]
        return {
            "id": f"{source}:{self.doc[i]}:{i}",
            "vector": base64.b64encode(self.vectors[i].tobytes()).decode(),
            "doc_id": f"{source}:{self.doc[i]}",
            "source": source,
            "space": f"space-{space}",
            "status": ["open", "in progress", "done"][i % 3],
            "is_public": bool(self.space_public[space]),
            "groups": [principal(1, int(g)) for g in self.space_groups[space]],
            "users": [principal(2, int(self.doc_user[self.doc[i]]))],
            "updated_at": (
                datetime(2026, 12, 1, tzinfo=UTC) - timedelta(minutes=int(self.age[i]))
            ).isoformat(),
            "title": " ".join(WORDS[self.title_words[i]]),
            "body": " ".join(WORDS[np.concatenate([self.title_words[i][:3], self.words[i]])]),
        } | changes

    def question(self, rng):
        """Return a search of a random member: vector, words, filter and the mask of readable chunks."""
        target = int(rng.integers(self.size))
        vector = unit(self.vectors[target] + 0.03 * rng.standard_normal(DIMS) * self.spread).astype(
            np.float32
        )
        user = int(rng.integers(50))
        own = rng.choice(self.group_count, min(self.group_count, 6), replace=False)
        groups = np.unique(np.append(own, self.space_groups[self.space[target]][0]))
        allowed = [
            "Or",
            [
                ["is_public", "Eq", True],
                ["groups", "ContainsAny", [principal(1, int(g)) for g in groups]],
                ["users", "Contains", principal(2, user)],
            ],
        ]
        mask = self.space_public[self.space] | np.isin(self.space_groups, groups).any(axis=1)[self.space]
        mask |= self.doc_user[self.doc] == user
        text = " ".join(WORDS[np.append(self.title_words[target][:2], self.words[target][:2])])
        return vector, text, allowed, mask

    def truth(self, vector, mask=None, k=10):
        """Return the positions of the k nearest chunks by a scan of all vectors."""
        distance = 1 - self.vectors @ vector
        if mask is not None:
            distance = np.where(mask, distance, np.inf)
        order = np.argsort(distance, kind="stable")[:k]
        return {int(i) for i in order if np.isfinite(distance[i])}


def summary(seconds):
    """Return the count and percentiles of latencies in milliseconds."""
    if not len(seconds):
        return {"n": 0}
    ms = np.array(seconds) * 1000
    return {"n": len(ms)} | {f"p{p}_ms": round(float(np.percentile(ms, p)), 1) for p in (50, 90, 95, 99)}


class Bench:
    """The client, the tenants and the measurements."""

    def __init__(self, args):
        self.args = args
        self.client = Turbopuffer(
            api_key=args.key, base_url=args.url, max_retries=args.retries, timeout=120
        )
        rng = np.random.default_rng(SEED)
        count = max(20, round(1000 * args.scale))
        sizes = np.clip(np.exp(rng.normal(3.2, 1.2, count)), 5, 3000).astype(int)
        self.names = [(f"{PREFIX}{n:06d}", int(size), n + 10) for n, size in enumerate(sizes)]
        self.big_size, self.mid_size = round(120000 * args.scale), round(8000 * args.scale)
        self.plans, self.tenants, self.lock, self.held = {}, {}, threading.Lock(), False

    def tenant(self, name):
        """Return the generated data of a namespace, kept after the first use."""
        if name not in self.tenants:
            fixed = {BIG: (BIG, self.big_size, 1), MID: (MID, self.mid_size, 2)}
            self.tenants[name] = Tenant(*(fixed.get(name) or self.names[int(name.removeprefix(PREFIX))]))
        return self.tenants[name]

    @contextlib.contextmanager
    def alone(self):
        """Hold the lock that keeps timed sections of several benchmarks apart; nested uses take it once."""
        outer = bool(self.args.lock) and not self.held
        with open(self.args.lock if outer else "/dev/null", "a") as handle:
            if outer:
                fcntl.flock(handle, fcntl.LOCK_EX)
            self.held = True
            yield
            self.held = not outer

    def ask(self, name, label=None, **body):
        """Run a query or multi-query, record its plan and return the parsed answer and the time."""
        raw = self.client.namespace(name).with_raw_response
        call = raw.multi_query if "queries" in body else raw.query
        start = time.perf_counter()
        response = call(**body)
        answer = response.parse()
        taken = time.perf_counter() - start
        if label:
            with self.lock:
                plans = self.plans.setdefault(label, {})
                plan = response.headers.get("x-reef-plan", "?")
                plans[plan] = plans.get(plan, 0) + 1
        return answer, taken

    def shapes(self, vector, text, allowed):
        """Return the searches of the story: search box, chat agent, type-ahead, facets, recent changes."""
        shown = ["doc_id", "title", "source"]
        semantic = {
            "rank_by": ["vector", "ANN", vector.tolist()],
            "top_k": 10,
            "include_attributes": shown,
        }
        words = ["Sum", [["Product", 2, ["title", "BM25", text]], ["body", "BM25", text]]]
        lexical = {"rank_by": words, "top_k": 10, "include_attributes": shown, "filters": allowed}
        legs = [semantic | {"top_k": 50, "filters": allowed}, lexical | {"top_k": 50}]
        typed = text.split()[0] + " " + text.split()[1][:3]
        only = ["And", [["source", "Eq", "jira"], ["status", "NotEq", "done"], allowed]]
        return {
            "semantic": semantic,
            "semantic_acl": semantic | {"filters": allowed},
            "semantic_acl_jira_open": semantic | {"filters": only},
            "bm25_acl": lexical,
            "hybrid_rrf_acl": {"queries": legs, "rerank_by": ["RRF"], "limit": 10},
            "typeahead_acl": lexical | {"rank_by": ["title", "BM25", typed, {"last_as_prefix": True}]},
            "facets_acl": {
                "aggregate_by": {"n": ["Count"]},
                "group_by": ["source"],
                "filters": allowed,
                "top_k": 10,
            },
            "recent_acl": {
                "rank_by": ["updated_at", "desc"],
                "filters": allowed,
                "top_k": 20,
                "include_attributes": shown,
            },
        }

    def metrics(self):
        """Return the gauges of the server and, with --pid, the memory of its process."""
        request = urllib.request.Request(
            self.args.url + "/metrics", headers={"Authorization": f"Bearer {self.args.key}"}
        )
        text = urllib.request.urlopen(request, timeout=30).read().decode()
        wanted = "database_bytes|wal_bytes|vector_cache_bytes|worker_jobs_waiting|worker_jobs_running"
        found = {key: round(float(v)) for key, v in re.findall(rf"^reef_({wanted}) (\S+)", text, re.M)}
        if self.args.pid:
            status = Path(f"/proc/{self.args.pid}/status").read_text()
            found |= {
                f"{key}_mb": int(v) // 1024 for key, v in re.findall(r"(VmRSS|VmHWM):\s+(\d+)", status)
            }
        return found

    def settle(self, limit=300):
        """Wait until background index work is done and return the seconds it took."""
        start = time.perf_counter()
        while time.perf_counter() - start < limit:
            now = self.metrics()
            if not now["worker_jobs_waiting"] and not now["worker_jobs_running"]:
                break
            time.sleep(0.5)
        return round(time.perf_counter() - start, 1)

    def write(self, name, **body):
        """Write to a namespace and return the answer and the time."""
        start = time.perf_counter()
        answer = self.client.namespace(name).write(**body)
        return answer, time.perf_counter() - start

    def load(self):
        """Backfill every tenant: the small ones four at a time, the large ones in batches."""
        first = {"schema": SCHEMA, "distance_metric": "cosine_distance"}
        result, jobs = {}, []
        for name in (MID, BIG):
            tenant = self.tenant(name)
            bodies = (
                [tenant.row(i) for i in range(at, min(at + BATCH, tenant.size))]
                for at in range(0, tenant.size, BATCH)
            )
            result[name] = self.pour(((name, rows) for rows in bodies), 1, first)
        for name, size, _ in self.names:
            tenant = self.tenant(name)
            jobs.append((name, [tenant.row(i) for i in range(size)]))
        result["small_tenants"] = self.pour(iter(jobs), 4, first) | {"namespaces": len(jobs)}
        result["index_settle_s"] = self.settle()
        return result | {"documents": sum(result[k]["documents"] for k in (MID, BIG, "small_tenants"))}

    def pour(self, jobs, clients, first):
        """Send prepared writes in locked slices of about 45 seconds; preparing them is not timed."""
        times, busy, documents = [], 0.0, 0
        while batch := [job for _, job in zip(range(40 if clients == 1 else 1000), jobs)]:
            with self.alone(), ThreadPoolExecutor(clients) as pool:
                start = time.perf_counter()
                times += list(
                    pool.map(lambda job: self.write(job[0], upsert_rows=job[1], **first)[1], batch)
                )
                busy += time.perf_counter() - start
            documents += sum(len(rows) for _, rows in batch)
        return {
            "documents": documents,
            "documents_per_s": round(documents / busy),
            "write": summary(times),
        }

    def sample(self, name, count, label, keep=None):
        """Time every search shape against one tenant and compare vector answers with an exact scan."""
        tenant, rng = self.tenant(name), np.random.default_rng([SEED, 7])
        times, recall = {}, {}
        with self.alone():
            for _ in range(count):
                vector, text, allowed, mask = tenant.question(rng)
                for shape, body in self.shapes(vector, text, allowed).items():
                    if keep and shape not in keep:
                        continue
                    answer, taken = self.ask(name, label and f"{label}/{shape}", **body)
                    times.setdefault(shape, []).append(taken)
                    if shape in ("semantic", "semantic_acl"):
                        truth = tenant.truth(vector, mask if shape == "semantic_acl" else None)
                        got = {int(row.id.rsplit(":", 1)[1]) for row in answer.rows}
                        recall.setdefault(shape, []).append(len(got & truth) / max(1, len(truth)))
        return {
            s: summary(t)
            | ({"recall_at_10": round(float(np.mean(recall[s])), 4)} if s in recall else {})
            for s, t in times.items()
        }

    def many(self, chosen, label):
        """Ask one semantic and one hybrid question of each chosen small tenant, in that order."""
        rng, first, second = np.random.default_rng([SEED, 8]), [], []
        questions = [(name, *self.tenant(name).question(rng)) for name in chosen]
        with self.alone():
            for name, vector, text, allowed, _ in questions:
                shapes = self.shapes(vector, text, allowed)
                first.append(self.ask(name, label, **shapes["semantic_acl"])[1])
                second.append(self.ask(name, label, **shapes["hybrid_rrf_acl"])[1])
        return {"first_semantic": summary(first), "then_hybrid": summary(second)}

    def pick(self, count, seed):
        """Choose random small tenants."""
        return [
            self.names[i][0]
            for i in np.random.default_rng([SEED, seed]).integers(0, len(self.names), count)
        ]

    def warm(self):
        """Search with everything in memory."""
        with self.alone():
            self.many(self.pick(100, 1), None)
            self.sample(BIG, 2, None)
            return {
                BIG: self.sample(BIG, 40, BIG),
                MID: self.sample(MID, 40, MID),
                "small_tenants": self.many(self.pick(300, 1), "small"),
            }

    def cold(self, hint=False):
        """Search right after a restart of the server, each small tenant for the first time."""
        chosen = list(dict.fromkeys(self.pick(300, 2)))
        with self.alone():
            for name in [BIG, *chosen] if hint else ():
                self.client.namespace(name).hint_cache_warm()
            time.sleep(2 if hint else 0)
            return {
                "large_first": self.sample(BIG, 1, "cold", ("semantic_acl", "bm25_acl")),
                "small_tenants": self.many(chosen, "cold small"),
            }

    def updates(self):
        """Steady changes: new chunks, late and repeated events, status and permission changes, removals."""
        tenant, rng, seen, result = self.tenant(BIG), np.random.default_rng([SEED, 9]), {}, {}
        times = {
            "upsert_to_vector_search": [],
            "upsert_to_text_search": [],
            "patch_status": [],
            "delete": [],
        }
        old = [tenant.row(i, updated_at="2020-01-01T00:00:00Z") for i in range(200)]
        newer = ["updated_at", "Lt", {"$ref_new": "updated_at"}]
        group = principal(1, int(tenant.space_groups[0][0]))
        with self.alone():
            for n in range(40):
                vector = unit(rng.standard_normal(DIMS)).astype(np.float32)
                row = tenant.row(
                    int(rng.integers(tenant.size)),
                    id=f"new:{n}",
                    title=f"fresh{n}x update",
                    vector=base64.b64encode(vector.tobytes()).decode(),
                )
                ranks = {
                    "vector": ["vector", "ANN", vector.tolist()],
                    "text": ["title", "BM25", f"fresh{n}x"],
                }
                for key, rank in ranks.items():
                    start = time.perf_counter()
                    self.write(BIG, upsert_rows=[row | {"id": f"new:{key}:{n}"}])
                    answer = self.ask(BIG, None, rank_by=rank, top_k=2)[0]
                    times[f"upsert_to_{key}_search"].append(time.perf_counter() - start)
                    seen[key] = seen.get(key, 0) + (f"new:{key}:{n}" in [r.id for r in answer.rows])
                changed = {"id": tenant.row(int(rng.integers(tenant.size)))["id"], "status": "done"}
                times["patch_status"].append(self.write(BIG, patch_rows=[changed])[1])
                times["delete"].append(self.write(BIG, deletes=[f"new:text:{n}"])[1])
            result["found_at_once"] = seen
            answer, taken = self.write(BIG, upsert_rows=old, upsert_condition=newer)
            result["late_events"] = {
                "sent": 200,
                "applied": answer.rows_upserted or 0,
                "ms": round(taken * 1000),
            }
            answer, taken = self.write(
                BIG,
                patch_by_filter={
                    "filters": ["space", "Eq", "space-0"],
                    "patch": {"groups": [group], "is_public": False},
                },
            )
            result["permission_change_of_a_space"] = {
                "rows": answer.rows_patched,
                "ms": round(taken * 1000),
            }
            answer, taken = self.write(BIG, delete_by_filter=["space", "Eq", "space-1"])
            result["deletion_of_a_space"] = {"rows": answer.rows_deleted, "ms": round(taken * 1000)}
        return result | {k: summary(v) for k, v in times.items()} | {"index_settle_s": self.settle()}

    def crowd(self, name_of, clients, seconds, shape):
        """Let several clients search without a pause, without repeats of refused requests."""
        times, errors, until = [], {}, time.perf_counter() + seconds
        plain = self.client.with_options(max_retries=0)

        def run(number):
            rng = np.random.default_rng([SEED, 11, number])
            while time.perf_counter() < until:
                name = name_of(rng)
                vector, text, allowed, _ = self.tenant(name).question(rng)
                body = self.shapes(vector, text, allowed)[shape]
                space = plain.namespace(name)
                start = time.perf_counter()
                try:
                    (space.multi_query if "queries" in body else space.query)(**body)
                    times.append(time.perf_counter() - start)
                except APIStatusError as error:
                    errors[error.status_code] = errors.get(error.status_code, 0) + 1
                    time.sleep(0.05)

        with ThreadPoolExecutor(clients) as pool:
            list(pool.map(run, range(clients)))
        return summary(times) | {"per_second": round(len(times) / seconds, 1), "refused": errors}

    def writer(self, stop):
        """Write up to 20 changed chunks to random small tenants, without repeats, until told to stop."""
        rng, times, errors = np.random.default_rng([SEED, 12]), [], {}
        while not stop.wait(0.05):
            tenant = self.tenant(self.names[int(rng.integers(len(self.names)))][0])
            rows = [tenant.row(int(i)) for i in set(rng.integers(0, tenant.size, 20).tolist())]
            space, start = (
                self.client.with_options(max_retries=0).namespace(tenant.name),
                time.perf_counter(),
            )
            try:
                space.write(upsert_rows=rows, distance_metric="cosine_distance", schema=SCHEMA)
                times.append(time.perf_counter() - start)
            except APIStatusError as error:
                errors[error.status_code] = errors.get(error.status_code, 0) + 1
        return summary(times) | {"longest_ms": round(max(times, default=0) * 1000), "refused": errors}

    def concurrent(self):
        """Hybrid searches of random tenants by more and more clients, then with a writer beside them."""
        for name, _, _ in self.names:
            self.tenant(name)
        result, small = {}, lambda rng: self.names[int(rng.integers(len(self.names)))][0]
        stop = threading.Event()
        with self.alone(), ThreadPoolExecutor(1) as pool:
            for clients in (1, 4, 8, 16, 32):
                result[f"{clients}_clients"] = self.crowd(small, clients, 8, "hybrid_rrf_acl")
            job = pool.submit(self.writer, stop)
            result["8_clients_and_writer"] = self.crowd(small, 8, 15, "hybrid_rrf_acl")
            stop.set()
            return result | {"writer": job.result()}

    def noisy(self):
        """Search small tenants while the large tenant sends as much as it can."""
        result, small = {}, lambda rng: self.names[int(rng.integers(len(self.names)))][0]
        with self.alone(), ThreadPoolExecutor(2) as pool:
            self.sample(BIG, 1, None)
            for loud in (0, 4, 16):
                job = pool.submit(self.crowd, lambda _: BIG, loud, 12, "semantic_acl") if loud else None
                quiet = self.crowd(small, 2, 12, "semantic_acl")
                result[f"{loud}_large_clients"] = {
                    "small": quiet,
                    "large": job.result() if job else None,
                }
        return result

    def attempt(self, call):
        """Run one feature check and return its time and outcome, or the error a customer would see."""
        start = time.perf_counter()
        try:
            outcome = call()
        except Exception as error:
            outcome = f"{type(error).__name__}: {str(error)[:300]}"
        return {"ms": round((time.perf_counter() - start) * 1000), "outcome": outcome}

    def features(self):
        """Try the operations that surround the searches."""
        client, tenant = self.client, self.tenant(MID)
        middle, copy, branch = (
            client.namespace(MID),
            client.namespace(MID + "-copy"),
            client.namespace(MID + "-branch"),
        )
        vector, text, allowed, _ = tenant.question(np.random.default_rng([SEED, 13]))
        shapes = self.shapes(vector, text, allowed)
        per_document = {"total": 10, "per": {"attributes": ["doc_id"], "limit": 1}}

        def one_chunk(body):
            body = {k: v for k, v in body.items() if k != "top_k"} | {"limit": per_document}
            return len({row.doc_id for row in self.ask(MID, None, **body)[0].rows})

        def export(seen=0, last=""):
            page = {"rank_by": ["id", "asc"], "top_k": 1000, "include_attributes": True}
            while rows := middle.query(**page, filters=["id", "Gt", last]).rows:
                seen, last = seen + len(rows), rows[-1].id
            return seen

        checks = {
            "list_all": lambda: sum(1 for _ in client.namespaces(prefix=PREFIX)),
            "metadata": lambda: middle.metadata().approx_row_count,
            "recall_endpoint_large": lambda: client.namespace(BIG).recall(num=10, top_k=10).avg_recall,
            "one_chunk_per_document_vector": lambda: one_chunk(shapes["semantic_acl"]),
            "one_chunk_per_document_text": lambda: one_chunk(shapes["bm25_acl"]),
            "export_by_id": export,
            "copy": lambda: copy.copy_from(source_namespace=MID).rows_affected,
            "branch": lambda: branch.branch_from(source_namespace=MID).rows_affected,
            "pin_copy": lambda: copy.update_metadata(pinning={"replicas": 1}).pinning.to_dict(),
            "delete_copies": lambda: [copy.delete_all().status, branch.delete_all().status],
        }
        with self.alone():
            return {name: self.attempt(call) for name, call in checks.items()}

    def encryption(self):
        """Compare the midsize tenant with a copy under a customer-managed key."""
        key = {"mode": "customer-managed", "key_name": self.args.encryption_key}
        name = MID + "-cmek"
        space, tenant = self.client.namespace(name), self.tenant(MID)
        with self.alone():
            made = self.attempt(
                lambda: space.copy_from(source_namespace=MID, dest_encryption=key).rows_affected
            )
            changed = self.attempt(lambda: space.write(upsert_rows=[tenant.row(0)]).rows_affected)
            self.tenants[name] = tenant
            return {"copy": made, "write": changed, "searches": self.sample(name, 5, name)}

    def offboard(self):
        """Delete tenants, the largest last, while other tenants are searched and written to.

        The writes go on until the background work of the server is done, which removes the rows.
        """
        result, times = {"before": self.metrics()}, []
        with self.alone():
            for name in dict.fromkeys(self.pick(100, 4)):
                start = time.perf_counter()
                self.client.namespace(name).delete_all()
                times.append(time.perf_counter() - start)
            result["small"] = summary(times)
            stop, patient = threading.Event(), self.client.with_options(timeout=300, max_retries=0)
            with ThreadPoolExecutor(2) as pool:
                search = pool.submit(self.crowd, lambda _: MID, 1, 20, "semantic_acl")
                write = pool.submit(self.writer, stop)
                result["large"] = self.attempt(lambda: patient.namespace(BIG).delete_all().status)
                result["removed_after_s"] = self.settle()
                stop.set()
                result |= {
                    "searches_meanwhile": search.result(),
                    "writes_of_other_tenants_meanwhile": write.result(),
                }
        result["settle_s"] = self.settle()
        time.sleep(20)
        return result | {"after": self.metrics()}


def main():
    """Run the chosen phases and print one JSON object."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--url", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument(
        "--scale", type=float, default=1.0, help="1 is 1,000 small tenants and one of 120,000 chunks"
    )
    parser.add_argument("--phases", default="load,warm,updates,concurrent,noisy,features,offboard")
    parser.add_argument("--retries", type=int, default=4)
    parser.add_argument("--lock", help="file to lock during timed sections")
    parser.add_argument("--pid", type=int, help="process of the server, to report its memory")
    parser.add_argument("--encryption-key", help="name of a key in the keyring of the server")
    args = parser.parse_args()
    bench, result = Bench(args), {"scale": args.scale, "dimensions": DIMS}
    for phase in args.phases.split(","):
        start = time.perf_counter()
        result[phase] = bench.cold(hint=True) if phase == "hinted" else getattr(bench, phase)()
        result[phase] |= {"phase_s": round(time.perf_counter() - start, 1), "server": bench.metrics()}
    print(json.dumps(result | {"plans": bench.plans}, indent=1))


if __name__ == "__main__":
    main()
