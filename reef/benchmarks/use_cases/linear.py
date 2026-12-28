"""Replay the workload of https://turbopuffer.com/customers/linear against a running server.

Six namespaces per workspace (issues, documents, projects, comments, attachments, initiatives) hold text and
vectors. A search asks all six in parallel, vector and BM25 each, and fuses the ranks. One namespace per
workspace holds its history of sync actions for delta sync. Vectors and texts are synthetic, with a fixed seed.

Phases: load, warm, load_test, features, namespaces, clean; the default is all of them. Restart the server after ``load`` and
run ``cold`` for the first queries after a start. ``--lock`` names a file that is locked during each timed section.
"""

import argparse
import base64
import contextlib
import fcntl
import itertools
import json
import re
import sys
import threading
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import turbopuffer
from turbopuffer import Turbopuffer

SEED = 20260801
DIMS = 256
TOPICS = 200
TABLES = ("issues", "documents", "projects", "comments", "attachments", "initiatives")
SYNC_SIZES = {"small": 10_000, "medium": 50_000, "large": 200_000}
SYLLABLES = (
    "ba ko ri su te mo la fi ne du pa vo",
    "ran lit mos ker dun vel pix tor gam sho nib cur",
    "a en ix or um ey is ot al ud ap ig ex om",
)
WORDS = np.array(["".join(parts) for parts in itertools.product(*map(str.split, SYLLABLES))])
CENTERS = np.random.default_rng(SEED).standard_normal((TOPICS, DIMS))
CENTERS /= np.linalg.norm(CENTERS, axis=1, keepdims=True)
SCHEMA = {
    "vector": {"type": f"[{DIMS}]f32", "ann": True},
    "title": {"type": "string", "full_text_search": True},
    "body": {"type": "string", "full_text_search": True},
    "teams": {"type": "[]string"},
    "assignee": {"type": "string"},
    "project": {"type": "string"},
    "state": {"type": "string"},
    "version": {"type": "uint"},
}
SYNC_SCHEMA = {
    "id": "uint",
    "sync_groups": {"type": "[]uuid"},
    "model": {"type": "string"},
    "model_id": {"type": "string", "filterable": False},
    "data": {"type": "string", "filterable": False},
}


def text(rng, topic, count):
    """Return words, half of them from the vocabulary of the topic."""
    own = WORDS[(topic * 37 + rng.integers(0, 40, count)) % len(WORDS)]
    common = WORDS[(rng.zipf(1.3, count) - 1) % len(WORDS)]
    return " ".join(np.where(rng.random(count) < 0.5, own, common))


def corpus(org, table, count):
    """Return the vectors and the rows of one table of one workspace."""
    rng = np.random.default_rng([SEED, org, TABLES.index(table)])
    topics = rng.integers(0, TOPICS, count)
    vectors = CENTERS[topics] + rng.standard_normal((count, DIMS)) / np.sqrt(DIMS)
    vectors = (vectors / np.linalg.norm(vectors, axis=1, keepdims=True)).astype("<f4")
    rows = [
        {
            "id": i,
            "vector": base64.b64encode(vectors[i].tobytes()).decode(),
            "title": text(rng, t, 8),
            "body": text(rng, t, 60),
            "teams": [f"team-{t % 40}"],
            "assignee": f"user-{t % 60}-{rng.integers(0, 3)}",
            "project": f"project-{t % 80}",
            "state": ("todo", "started", "done")[rng.integers(0, 3)],
            "version": 1,
        }
        for i, t in enumerate(topics)
    ]
    return vectors, rows


def sync_actions(name, count):
    """Return the sync groups of each action and the ids of the groups of a workspace."""
    rng = np.random.default_rng([SEED, count])
    size = max(20, count // 1000)
    groups = [str(uuid.uuid5(uuid.NAMESPACE_URL, f"{name}/{i}")) for i in range(size)]
    return rng.integers(0, size, (count, 2)), groups


def summary(times):
    """Return the percentiles of durations in seconds as milliseconds."""
    if not times:
        return {"n": 0}
    p50, p95, p99 = np.percentile(np.array(times) * 1000, [50, 95, 99])
    return {"n": len(times), "p50_ms": round(p50, 1), "p95_ms": round(p95, 1), "p99_ms": round(p99, 1)}


class Workload:
    """The workload and its results."""

    def __init__(self, args):
        """Open the clients. ``once`` never repeats a request, ``client`` has the defaults of the SDK."""
        self.args, self.prefix, self.pool = args, "linear-", ThreadPoolExecutor(96)
        self.out, self.plans, self.lock, self.locked = {}, {}, None, 0.0
        self.client = Turbopuffer(api_key=args.key, base_url=args.url)
        self.once = Turbopuffer(api_key=args.key, base_url=args.url, max_retries=0)
        self.big = {t: max(200, int((20_000 if t == "issues" else 4_000) * args.scale)) for t in TABLES}
        self.orgs = max(4, int(100 * args.scale))
        self.sync = {k: max(2_000, int(v * args.scale)) for k, v in SYNC_SIZES.items()}

    def ns(self, org, table, client=None):
        """Return the namespace of one table of one workspace."""
        return (client or self.client).namespace(f"{self.prefix}org{org:05d}-{table}")

    @contextlib.contextmanager
    def timed(self):
        """Hold the lock file during a section, and keep it for the next ones until 55 seconds have passed."""
        if self.args.lock and not self.lock:
            self.lock, self.locked = open(self.args.lock, "a"), 0.0
            fcntl.flock(self.lock, fcntl.LOCK_EX)
            self.locked = time.monotonic()
        yield
        if time.monotonic() - self.locked > 55:
            self.release()

    def release(self):
        """Give the lock file back, before work that is not timed."""
        if self.lock:
            self.lock.close()
        self.lock = None

    def measure(self, name, call, inputs):
        """Time one call per input, one after the other, and record the percentiles."""
        times, results = [], []
        with self.timed():
            for item in inputs:
                start = time.perf_counter()
                results.append(call(item))
                times.append(time.perf_counter() - start)
        self.out[name] = {**summary(times), "first_ms": round(times[0] * 1000, 1)}
        return results

    def server(self):
        """Return the size of the database and the resident memory of the server."""
        request = urllib.request.Request(
            self.args.url + "/metrics", headers={"Authorization": f"Bearer {self.args.key}"}
        )
        metrics = urllib.request.urlopen(request, timeout=30).read().decode()
        found = {
            k: float(v) for k, v in re.findall(r"^reef_(database_bytes|wal_bytes) (\S+)", metrics, re.M)
        }
        result = {k.replace("bytes", "mb"): round(v / 1e6) for k, v in found.items()}
        if self.args.server_pid:
            with open(f"/proc/{self.args.server_pid}/status") as file:
                status = dict(re.findall(r"^(VmRSS|VmHWM):\s+(\d+)", file.read(), re.M))
            result |= {"rss_mb": int(status["VmRSS"]) // 1000, "peak_mb": int(status["VmHWM"]) // 1000}
        return result

    def question(self, i):
        """Return the vector and the words of one search."""
        rng = np.random.default_rng([SEED, 7, i])
        topic = int(rng.integers(0, TOPICS))
        vector = CENTERS[topic] + rng.standard_normal(DIMS) / np.sqrt(DIMS)
        return (vector / np.linalg.norm(vector)).tolist(), text(rng, topic, 4)

    def hybrid(self, ns, i, filters=None, **options):
        """Send the vector and the text query of one search to one namespace."""
        vector, words = self.question(i)
        common = {"limit": 20, "include_attributes": ["title", "state"]} | (
            {"filters": filters} if filters else {}
        )
        fts = ("Sum", (("Product", 2, ("title", "BM25", words)), ("body", "BM25", words)))
        return ns.multi_query(
            queries=[{"rank_by": ("vector", "ANN", vector), **common}, {"rank_by": fts, **common}],
            **options,
        )

    def search(self, org, i, client=None, filters=None):
        """Search the six tables of a workspace in parallel and fuse the ranks in the client."""
        jobs = [self.pool.submit(self.hybrid, self.ns(org, t, client), i, filters) for t in TABLES]
        scores = {}
        for table, job in zip(TABLES, jobs):
            for result in job.result().results:
                for rank, row in enumerate(result.rows, 1):
                    scores[table, row.id] = scores.get((table, row.id), 0) + 1 / (60 + rank)
        return sorted(scores, key=scores.get, reverse=True)[:20]

    def plan(self, name, ns, **query):
        """Record the plan header of one query."""
        self.plans[name] = ns.with_raw_response.query(**query).headers.get("x-reef-plan")

    def backfill(self, name, batches, writers=4):
        """Write batches in parallel, with the lock held for at most about 40 seconds at a time."""
        self.release()
        times, busy, rows, queue = [], 0.0, 0, iter(list(batches))

        def send(batch):
            start = time.perf_counter()
            batch[0].write(**batch[1])
            times.append(time.perf_counter() - start)
            return batch[2]

        while ready := list(itertools.islice(queue, 24)):
            with self.timed(), ThreadPoolExecutor(writers) as pool:
                start = time.perf_counter()
                rows += sum(pool.map(send, ready))
                busy += time.perf_counter() - start
        self.out[name] = {
            "rows": rows,
            "seconds": round(busy, 1),
            "rows_per_s": round(rows / busy),
            **summary(times),
        }

    def load(self):
        """Fill the large workspace, the small workspaces and the histories of sync actions."""
        options = {"distance_metric": "cosine_distance", "schema": SCHEMA}

        def large():
            for table, count in self.big.items():
                _, rows = corpus(0, table, count)
                for at in range(0, count, 1000):
                    yield (
                        self.ns(0, table),
                        {"upsert_rows": rows[at : at + 1000], **options},
                        len(rows[at : at + 1000]),
                    )

        def small():
            for org in range(1, self.orgs + 1):
                for table in TABLES:
                    count = int(
                        np.clip(np.random.default_rng([SEED, org, 9]).lognormal(3.5, 0.8), 3, 400)
                    )
                    yield (
                        self.ns(org, table),
                        {"upsert_rows": corpus(org, table, count)[1], **options},
                        count,
                    )

        def history():
            for name, count in self.sync.items():
                members, groups = sync_actions(name, count)
                for at in range(0, count, 5000):
                    ids = range(at + 1, min(at + 5000, count) + 1)
                    yield (
                        self.client.namespace(f"{self.prefix}sync-{name}"),
                        {
                            "upsert_columns": {
                                "id": list(ids),
                                "sync_groups": [
                                    sorted({groups[g] for g in members[i - 1]}) for i in ids
                                ],
                                "model": [("Issue", "Comment", "Project")[i % 3] for i in ids],
                                "model_id": [str(uuid.UUID(int=i * 7919)) for i in ids],
                                "data": ['{"title":"' + "x" * 180 + '"}'] * len(ids),
                            },
                            "schema": SYNC_SCHEMA,
                        },
                        len(ids),
                    )

        self.backfill("backfill_large_workspace", large())
        self.backfill("backfill_small_workspaces", small())
        self.backfill("backfill_sync_actions", history())
        self.out["after_load"] = self.server()

    def catch_up(self, name, behind, share=0.1, rounds=12):
        """Fetch what a returning client may see since its last sync id, and compare it with the truth."""
        count = self.sync[name]
        members, groups = sync_actions(name, count)
        mine, last = list(range(max(1, int(len(groups) * share)))), max(0, count - behind)
        truth = (np.flatnonzero(np.isin(members[last:], mine).any(axis=1)) + last + 1).tolist()
        ns, wanted = self.client.namespace(f"{self.prefix}sync-{name}"), [groups[g] for g in mine]
        query = {
            "rank_by": ("id", "asc"),
            "limit": 10_000,
            "include_attributes": ["model", "model_id", "data", "sync_groups"],
        }

        def fetch(_):
            found, at = [], last
            while True:
                rows = (
                    ns.query(
                        filters=("And", (("id", "Gt", at), ("sync_groups", "ContainsAny", wanted))),
                        **query,
                    ).rows
                    or []
                )
                found += [row.id for row in rows]
                if len(rows) < 10_000:
                    return found
                at = rows[-1].id

        key = f"delta_sync_{name}_behind_{min(behind, count)}_groups_{len(mine)}"
        results = self.measure(key, fetch, range(rounds))
        self.out[key] |= {"visible_rows": len(truth), "correct": all(r == truth for r in results)}
        self.plan(
            key,
            ns,
            filters=("And", (("id", "Gt", last), ("sync_groups", "ContainsAny", wanted))),
            **query,
        )

    def recall(self, name, count=60):
        """Compare the nearest ten issues with an exact comparison in the client."""
        self.release()
        vectors, _ = corpus(0, "issues", self.big["issues"])
        ns, asked = self.ns(0, "issues"), [self.question(i)[0] for i in range(count)]
        found = self.measure(
            name, lambda v: [r.id for r in ns.query(rank_by=("vector", "ANN", v), limit=10).rows], asked
        )
        best = np.argsort(-(np.array(asked) @ vectors.T), axis=1)[:, :10]
        self.out[name]["recall_at_10"] = round(
            float(np.mean([len(set(f) & set(b.tolist())) / 10 for f, b in zip(found, best)])), 3
        )
        self.plan(name, ns, rank_by=("vector", "ANN", asked[0]), limit=10)

    def cold(self):
        """Measure the first queries. Run this phase right after a restart of the server."""
        self.measure("cold_search_large_workspace", lambda i: self.search(0, i), range(1))
        self.measure(
            "cold_search_small_workspaces", lambda o: self.search(o, o), range(1, min(self.orgs, 60) + 1)
        )
        self.catch_up("large", int(45_000 * min(1, self.args.scale)), rounds=1)
        self.out["after_cold"] = self.server()

    def warm(self):
        """Measure each kind of query of the story, one at a time."""
        issues, team = self.ns(0, "issues"), [f"team-{t}" for t in range(8)]
        allowed = ("teams", "ContainsAny", team)
        self.search(0, 999)
        self.measure("search_large_workspace", lambda i: self.search(0, i), range(100))
        self.measure(
            "search_large_workspace_permissions", lambda i: self.search(0, i, None, allowed), range(60)
        )
        self.measure("search_small_workspaces", lambda i: self.search(1 + i % self.orgs, i), range(150))
        self.measure("hybrid_issues_client_fusion", lambda i: self.hybrid(issues, i), range(80))
        self.measure(
            "hybrid_issues_server_rrf",
            lambda i: self.hybrid(issues, i, rerank_by=("RRF",), limit=20),
            range(80),
        )
        self.recall("similar_issues")
        groups = {
            "filters": allowed,
            "group_by": ["assignee"],
            "aggregate_by": {"n": ("Count",)},
            "limit": 100,
        }
        self.measure("suggest_assignee_groups", lambda i: issues.query(**groups), range(40))
        self.plan("suggest_assignee_groups", issues, **groups)
        for table in ("issues", "documents"):
            self.plan(
                f"permissions_{table}",
                self.ns(0, table),
                rank_by=("vector", "ANN", self.question(1)[0]),
                filters=allowed,
                limit=20,
            )
        for name, behind, share in (
            ("small", 2_000, 0.1),
            ("medium", 2_000, 0.1),
            ("large", 2_000, 0.1),
            ("medium", 45_000, 0.1),
            ("large", 45_000, 0.1),
            ("large", 200_000, 0.1),
            ("large", 45_000, 1),
            ("large", 45_000, 0.01),
        ):
            self.catch_up(name, int(behind * min(1, self.args.scale)), share)
        self.out["after_warm"] = self.server()

    def load_test(self, seconds=12):
        """Search with several users at once while issues change, without and with the repeats of the SDK."""
        for label, client in (("no_retry", self.once), ("sdk_retry", self.client)):
            for users in (1, 2, 4, 8):
                stop, times, failed, writes = threading.Event(), [], {}, []

                def user(number):
                    i = number * 1000
                    while not stop.is_set():
                        start = time.perf_counter()
                        try:
                            self.search(0 if i % 4 == 0 else 1 + i % self.orgs, i, client)
                            times.append(time.perf_counter() - start)
                        except turbopuffer.APIError as error:
                            code = str(getattr(error, "status_code", type(error).__name__))
                            failed[code] = failed.get(code, 0) + 1
                        i += 1

                def writer():
                    i = 0
                    while not stop.wait(0.05):
                        start = time.perf_counter()
                        self.ns(0, "issues").write(
                            patch_rows=[
                                {"id": i % self.big["issues"], "state": "started", "version": i + 2}
                            ]
                        )
                        writes.append(time.perf_counter() - start)
                        i += 1

                with self.timed():
                    threads = [threading.Thread(target=user, args=(n,)) for n in range(users)] + [
                        threading.Thread(target=writer)
                    ]
                    [t.start() for t in threads]
                    stop.wait(seconds)
                    stop.set()
                    [t.join() for t in threads]
                self.out[f"users_{users}_{label}"] = {
                    **summary(times),
                    "searches_per_s": round(len(times) / seconds, 1),
                    "failed_searches": failed,
                    "patches": summary(writes),
                }
        self.out["after_load_test"] = self.server()

    def features(self):
        """Try the writes of a steady stream, and each feature the story names."""
        issues, count = self.ns(0, "issues"), self.big["issues"]
        _, rows = corpus(1, "issues", 200)
        fresh = [{**r, "id": count + i} for i, r in enumerate(rows)]

        def visible(row):
            issues.write(upsert_rows=[row])
            return bool(
                issues.query(rank_by=("id", "asc"), filters=("id", "Eq", row["id"]), limit=1).rows
            )

        self.out["read_after_write"] = {
            "always": all(self.measure("write_then_read", visible, fresh[:50]))
        }
        self.measure("upsert_one", lambda r: issues.write(upsert_rows=[r]), fresh[50:150])
        self.measure(
            "patch_one", lambda i: issues.write(patch_rows=[{"id": i, "state": "done"}]), range(100)
        )
        newer = {"upsert_condition": ("version", "Lt", {"$ref_new": "version"})}
        stale = self.measure(
            "conditional_upsert",
            lambda r: issues.write(upsert_rows=[r], **newer).rows_affected,
            fresh[:50],
        )
        self.out["conditional_upsert"]["stale_writes_applied"] = sum(stale)
        self.measure("delete_one", lambda r: issues.write(deletes=[r["id"]]), fresh[:100])
        self.measure(
            "patch_by_filter_project",
            lambda p: issues.write(
                patch_by_filter={
                    "filters": ("project", "Eq", f"project-{p}"),
                    "patch": {"state": "done"},
                }
            ),
            range(5),
        )
        self.measure(
            "delete_by_filter_project",
            lambda p: issues.write(delete_by_filter=("project", "Eq", f"project-{p}")),
            (5, 6, 7),
        )
        reranker = {"model": "local/lexical-v1", "attribute": "title"}
        self.measure(
            "hybrid_model_rerank_local",
            lambda i: self.hybrid(
                issues, i, rerank_by={**reranker, "query": self.question(i)[1]}, limit=20
            ),
            range(30),
        )
        embedded = self.client.namespace(f"{self.prefix}native-embedding")
        schema = {"text": {"type": "string", "full_text_search": True, "embed": "local/hash-v1"}}
        batches = [
            [{"id": b * 200 + i, "text": r["body"]} for i, r in enumerate(rows)] for b in range(5)
        ]
        self.measure(
            "native_embedding_write_200",
            lambda b: embedded.write(upsert_rows=b, schema=schema, distance_metric="cosine_distance"),
            batches,
        )
        self.measure(
            "native_embedding_query",
            lambda i: embedded.query(rank_by=("text", "ANN", ("Embed", self.question(i)[1])), limit=10),
            range(30),
        )
        if self.args.encryption_key:
            secret = self.client.namespace(f"{self.prefix}cmek-issues")
            _, some = corpus(0, "issues", min(count, 10_000))
            mode = {"mode": "customer-managed", "key_name": self.args.encryption_key}
            self.backfill(
                "backfill_encrypted",
                (
                    (
                        secret,
                        {
                            "upsert_rows": some[at : at + 1000],
                            "schema": SCHEMA,
                            "encryption": mode,
                            "distance_metric": "cosine_distance",
                        },
                        len(some[at : at + 1000]),
                    )
                    for at in range(0, len(some), 1000)
                ),
            )
            self.measure("hybrid_encrypted", lambda i: self.hybrid(secret, i), range(8))
            self.plan(
                "encrypted_vector", secret, rank_by=("vector", "ANN", self.question(1)[0]), limit=10
            )

    def namespaces(self):
        """Create, list, query and delete many small workspaces."""
        count = int(1500 * self.args.scale)
        names = [f"{self.prefix}many-{i:06d}" for i in range(count)]
        _, rows = corpus(2, "projects", 3)
        batch = {"upsert_rows": rows, "schema": SCHEMA, "distance_metric": "cosine_distance"}
        self.backfill("create_namespaces", ((self.client.namespace(n), batch, 1) for n in names))
        listed = self.measure(
            "list_all_namespaces",
            lambda _: sum(1 for _ in self.client.namespaces(prefix=self.prefix)),
            range(3),
        )
        self.out["list_all_namespaces"]["found"] = listed[0]
        picks = [names[i] for i in np.random.default_rng(SEED).integers(0, count, 200)]
        self.measure("query_random_namespace", lambda n: self.hybrid(self.client.namespace(n), 1), picks)
        self.measure("metadata", lambda n: self.client.namespace(n).metadata(), picks[:100])
        self.measure("warm_hint", lambda n: self.client.namespace(n).hint_cache_warm(), picks[:50])
        self.measure("delete_namespace", lambda n: self.client.namespace(n).delete_all(), names[:300])
        self.measure("delete_large_namespace", lambda t: self.ns(0, t).delete_all(), ("documents",))
        self.out["after_namespaces"] = self.server()

    def clean(self):
        """Delete every namespace of the workload."""
        names = [n.id for n in self.client.namespaces(prefix=self.prefix)]
        self.measure("clean", lambda n: self.client.namespace(n).delete_all(), names)


def main():
    """Run the phases and print one JSON object."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    for name, options in {
        "--url": {"default": "http://127.0.0.1:8787"},
        "--key": {"required": True},
        "--scale": {"type": float, "default": 1.0},
        "--phase": {
            "default": "load,warm,load_test,features,namespaces,clean",
            "help": "phases separated by commas",
        },
        "--lock": {"help": "file to lock during timed sections"},
        "--server-pid": {"type": int, "help": "process whose memory is reported"},
        "--encryption-key": {"help": "name of a key of the server, for an encrypted namespace"},
    }.items():
        parser.add_argument(name, **options)
    args = parser.parse_args()
    work = Workload(args)
    try:
        for phase in args.phase.split(","):
            getattr(work, phase)()
            work.release()
            print(json.dumps({phase: work.out}), file=sys.stderr, flush=True)
    finally:
        print(json.dumps({"scale": args.scale, "results": work.out, "plans": work.plans}, indent=1))


if __name__ == "__main__":
    main()
