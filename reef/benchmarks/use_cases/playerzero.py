"""Replay the workload of https://turbopuffer.com/customers/playerzero against a running server.

One namespace holds the chunks of one branch of one repository. A new branch is made by copying the namespace of its
parent on the server and then writing the files that differ. A debugging session of a language model sends a series of
vector searches to one branch; hybrid search is what the company tries next. Vectors and code are synthetic.

Phases: load, branch, query, load_test, features, namespaces, clean, or all of them. Restart the server after
``query`` and run ``cold`` for the first queries after a start. ``--lock`` names a file locked in timed sections.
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

import numpy as np
import turbopuffer
from turbopuffer import Turbopuffer

SEED, DIMS, TOPICS, PER_FILE = 20260917, 256, 300, 10
LANGUAGES = ("ts", "py", "go", "java", "sql")
VERBS = (
    "get set load save parse merge retry fetch apply reset build flush open close check route".split()
)
NOUNS = "User Order Token Cart Price Queue Session Ticket Invoice Cache Schema Worker Trace Event Policy Ledger".split()
CENTERS = np.random.default_rng(SEED).standard_normal((TOPICS, DIMS))
CENTERS /= np.linalg.norm(CENTERS, axis=1, keepdims=True)
SCHEMA = {
    "vector": {"type": f"[{DIMS}]f32", "ann": True},
    "path": {"type": "string", "glob": True, "filterable": True},
    "language": {"type": "string"},
    "symbol": {"type": "string"},
    "line": {"type": "uint"},
    "commit": {"type": "string"},
    "content": {"type": "string", "full_text_search": {"tokenizer": "word_v3"}},
}
FIELDS = ["path", "line", "symbol", "content"]


def unit(vectors):
    """Return the vectors scaled to length one in 32-bit floats."""
    return (vectors / np.linalg.norm(vectors, axis=-1, keepdims=True)).astype("<f4")


def chunks(seed, ids, commit):
    """Return the vectors and rows of code chunks; chunks of one file share a topic."""
    rng = np.random.default_rng([SEED, *seed])
    files = np.asarray(ids) // PER_FILE
    topics = (files * 7919 + seed[0] * 31) % TOPICS
    vectors, rows = (
        unit(CENTERS[topics] + rng.standard_normal((len(ids), DIMS)) * 1.2 / np.sqrt(DIMS)),
        [],
    )
    for i, file, topic, vector in zip(ids, files, topics, vectors):
        names = [VERBS[a] + NOUNS[b] + NOUNS[topic % 16] for a, b in rng.integers(0, 16, (12, 2))]
        lines = [
            f"  const {n[0]}{k} = await {n}(ctx, {k * topic}) // {NOUNS[k % 16].lower()} step"
            for k, n in enumerate(names)
        ]
        language = LANGUAGES[file % 5]
        rows.append(
            {
                "id": int(i),
                "vector": base64.b64encode(vector.tobytes()).decode(),
                "language": language,
                "path": f"src/module{topic % 40}/file{file}.{language}",
                "symbol": names[0],
                "line": int(i % PER_FILE) * 40,
                "commit": commit,
                "content": f"function handler_{seed[0]}_{i}() {{\n" + "\n".join(lines) + "\n}",
            }
        )
    return vectors, rows


def summary(times):
    """Return the percentiles of durations in seconds as milliseconds."""
    p50, p95, p99 = np.percentile(np.array(times or [0]) * 1000, [50, 95, 99])
    return {"n": len(times), "p50_ms": round(p50, 1), "p95_ms": round(p95, 1), "p99_ms": round(p99, 1)}


class Workload:
    """The workload and its results."""

    def __init__(self, args):
        """Open the clients. ``once`` never repeats a request, ``client`` has the defaults of the SDK."""
        self.args, self.out, self.lock, self.locked = args, {}, None, 0.0
        self.client = Turbopuffer(api_key=args.key, base_url=args.url)
        self.once = Turbopuffer(api_key=args.key, base_url=args.url, max_retries=0, timeout=60)
        self.repos = {0: int(30_000 * args.scale)} | {
            r: max(50, int(300 * args.scale)) for r in range(1, 9)
        }
        self.branches = {r: 2 if r == 0 else max(3, int(24 * args.scale)) for r in self.repos}
        self.changed = {r: max(1, n // PER_FILE // 100) for r, n in self.repos.items()}

    def ns(self, repo, branch="main", client=None):
        """Return the namespace of one branch of one repository."""
        return (client or self.client).namespace(f"pz-repo{repo:03d}-{branch}")

    @contextlib.contextmanager
    def timed(self):
        """Hold the lock file, if one is named, and keep it for the next sections until 45 seconds have passed."""
        if self.args.lock and not self.lock:
            self.lock = open(self.args.lock, "a")
            fcntl.flock(self.lock, fcntl.LOCK_EX)
            self.locked = time.monotonic()
        yield
        if self.lock and time.monotonic() - self.locked > 45:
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

    def http(self, method, path, body=None, key=None):
        """Send a plain request and return the status, the headers and the body."""
        request = urllib.request.Request(
            self.args.url + path,
            None if body is None else json.dumps(body).encode(),
            method=method,
            headers={
                "Authorization": f"Bearer {key or self.args.key}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as answer:
                return answer.status, dict(answer.headers), answer.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, dict(error.headers), error.read().decode()

    def server(self, name):
        """Record the size of the database and the resident memory of the server."""
        found = dict(
            re.findall(
                r"^reef_(database_bytes|wal_bytes|vector_cache_bytes) (\S+)",
                self.http("GET", "/metrics")[2],
                re.M,
            )
        )
        result = {k.replace("bytes", "mb"): round(float(v) / 1e6) for k, v in found.items()}
        if self.args.server_pid:
            with open(f"/proc/{self.args.server_pid}/status") as file:
                status = dict(re.findall(r"^(VmRSS|VmHWM):\s+(\d+)", file.read(), re.M))
            result |= {"rss_mb": int(status["VmRSS"]) // 1000, "peak_mb": int(status["VmHWM"]) // 1000}
        self.out.setdefault("server", {})[name] = result

    def files(self, repo, branch):
        """Return the chunk ids of the files that a branch changes."""
        rng = np.random.default_rng([SEED, repo, branch, 5])
        files = rng.choice(self.repos[repo] // PER_FILE, self.changed[repo], replace=False)
        return np.concatenate([np.arange(f * PER_FILE, (f + 1) * PER_FILE) for f in files])

    def state(self, repo, branch=None):
        """Return the exact vectors of a branch after its changes."""
        vectors = chunks((repo, 0), np.arange(self.repos[repo]), "base")[0]
        if branch is not None:
            ids = self.files(repo, branch)
            vectors[ids] = chunks((repo, 1 + branch), ids, "x")[0]
        return vectors

    def push(self, repo, branch, client=None):
        """Replace the changed files of a branch in one request: delete by path, then upsert."""
        _, rows = chunks((repo, 1 + branch), self.files(repo, branch), f"commit{branch}")
        paths = sorted({row["path"] for row in rows})
        return self.ns(repo, f"b{branch:03d}", client).write(
            delete_by_filter=("path", "In", paths),
            upsert_rows=rows,
            distance_metric="cosine_distance",
            schema=SCHEMA,
        )

    def question(self, repo, i):
        """Return the vector and the words of one search, near a file of the repository."""
        rng = np.random.default_rng([SEED, 9, repo, i])
        topic = int(rng.integers(0, TOPICS))
        words = VERBS[i % 16] + NOUNS[i % 13] + NOUNS[topic % 16]
        return unit(
            CENTERS[topic] + rng.standard_normal(DIMS) / np.sqrt(DIMS)
        ), f"{words} {NOUNS[topic % 16]} step"

    def search(self, repo, branch, i, client=None, **options):
        """Send one code search as the debugging pane would."""
        vector, _ = self.question(repo, i)
        return self.ns(repo, branch, client).query(
            rank_by=("vector", "ANN", vector.tolist()), top_k=10, include_attributes=FIELDS, **options
        )

    def recall(self, repo, branch, count, name, **options):
        """Compare searches with the exact ranking and return the share of the true neighbours found."""
        vectors, hits = self.state(repo, None if branch == "main" else int(branch[1:])), 0
        keep = np.ones(len(vectors), bool)
        if options:
            keep = np.arange(len(vectors)) // PER_FILE % 5 == LANGUAGES.index(options["filters"][2])
        answers = self.measure(name, lambda i: self.search(repo, branch, i, **options), range(count))
        for i, answer in enumerate(answers):
            scores = np.where(keep, vectors @ self.question(repo, i)[0], -9)
            hits += len({r.id for r in answer.rows} & set(np.argsort(-scores)[:10].tolist()))
        self.out[name]["recall_at_10"] = round(hits / count / 10, 4)

    def load(self):
        """Index the main branch of every repository and wait until the indexes are ready."""
        for repo, count in self.repos.items():
            _, rows = chunks((repo, 0), np.arange(count), "base")
            batches = [rows[i : i + 1000] for i in range(0, count, 1000)]
            with self.timed():
                start = time.perf_counter()
                bills = [
                    self.ns(repo)
                    .write(upsert_rows=b, distance_metric="cosine_distance", schema=SCHEMA)
                    .billing
                    for b in batches
                ]
                written = time.perf_counter() - start
                self.search(repo, "main", 0)
                visible = time.perf_counter() - start - written
                while self.ns(repo).metadata().index.status != "up-to-date":
                    time.sleep(0.1)
                ready = time.perf_counter() - start - written
            if repo < 2:
                self.out[f"backfill_{count}"] = {
                    "docs_per_s": round(count / written),
                    "first_search_after_s": round(visible, 2),
                    "index_ready_after_s": round(ready, 2),
                    "billed_mb": round(sum(b.billable_logical_bytes_written for b in bills) / 1e6, 1),
                }
        self.server("loaded")

    def compare(self, repo):
        """Make one branch of a repository in each of the ways that the story and the documentation name."""
        count, source, result = self.repos[repo], f"pz-repo{repo:03d}-main", {}
        _, rows = chunks((repo, 0), np.arange(count), "base")
        calls = {
            "copy_sync_http": lambda: [
                self.http("POST", "/v2/namespaces/pz-way-sync", {"copy_from_namespace": source})
            ],
            "copy_sdk": lambda: [self.client.namespace("pz-way-sdk").copy_from(source_namespace=source)],
            "branch_sdk": lambda: [
                self.client.namespace("pz-way-branch").branch_from(source_namespace=source)
            ],
            "upsert_all": lambda: [
                self.client.namespace("pz-way-upsert").write(
                    upsert_rows=rows[i : i + 1000], distance_metric="cosine_distance", schema=SCHEMA
                )
                for i in range(0, count, 1000)
            ],
            "old_design_patch_branch_list": lambda: [
                self.client.namespace("pz-way-upsert").write(
                    patch_columns={
                        "id": list(range(i, min(i + 1000, count))),
                        "branches": [["main", "feature"]] * (min(i + 1000, count) - i),
                    },
                    schema={"branches": {"type": "[]string"}},
                )
                for i in range(0, count, 1000)
            ],
        }
        for name, call in calls.items():
            stop, waits, failed = threading.Event(), [], []
            size = int(self.size())
            with self.timed():
                thread = threading.Thread(target=self.write_until, args=(stop, waits, failed))
                thread.start()
                start = time.perf_counter()
                answers = call()
                elapsed = time.perf_counter() - start
                stop.set()
                thread.join()
            bills = [json.loads(a[2])["billing"] if isinstance(a, tuple) else a.billing for a in answers]
            billed = sum(
                b["billable_logical_bytes_written"]
                if isinstance(b, dict)
                else b.billable_logical_bytes_written
                for b in bills
            )
            result[name] = {
                "seconds": round(elapsed, 2),
                "billed_mb": round(billed / 1e6, 1),
                "file_growth_mb": round((self.size() - size) / 1e6, 1),
                "longest_write_elsewhere_s": round(max(waits), 2),
                "failed_writes_elsewhere": failed,
            }
            if not name.startswith(("upsert", "old")):
                self.client.namespace(
                    "pz-way-" + name.split("_")[1 if "copy" in name else 0]
                ).delete_all()
        self.client.namespace("pz-way-upsert").delete_all()
        self.out[f"new_branch_of_{count}"] = result

    def size(self):
        """Return the bytes in use of the database and its log."""
        found = dict(
            re.findall(
                r"^reef_(database_bytes|wal_bytes|freelist_bytes) (\S+)",
                self.http("GET", "/metrics")[2],
                re.M,
            )
        )
        return (
            float(found["database_bytes"]) + float(found["wal_bytes"]) - float(found["freelist_bytes"])
        )

    def write_until(self, stop, waits, failed):
        """Write one document at a time to another namespace until told to stop."""
        _, rows = chunks((99, 0), np.arange(1), "base")
        while True:
            start = time.perf_counter()
            try:
                self.once.namespace("pz-other").write(
                    upsert_rows=rows, distance_metric="cosine_distance", schema=SCHEMA
                )
            except turbopuffer.APIError as error:
                failed.append(str(error)[:120])
            waits.append(time.perf_counter() - start)
            if stop.wait(0.02):
                return

    def branch(self):
        """Make the branches: copy on the server, then write the changed files."""
        self.compare(1)
        self.compare(0)
        for kind, repos in {"large": [0], "small": list(self.repos)[1:]}.items():
            work = [(r, b) for r in repos for b in range(self.branches[r])]
            self.measure(
                f"branch_{kind}",
                lambda w: self.ns(w[0], f"b{w[1]:03d}").branch_from(
                    source_namespace=f"pz-repo{w[0]:03d}-main"
                ),
                work,
            )
            self.measure(f"push_changed_files_{kind}", lambda w: self.push(*w), work)
        self.server("branched")

    def query(self):
        """Search branches, measure recall and replay debugging sessions."""
        self.recall(0, "main", 100, "vector_main")
        self.recall(0, "b001", 100, "vector_branch_large")
        self.recall(0, "b001", 50, "vector_branch_language_filter", filters=("language", "Eq", "py"))
        self.recall(3, "b002", 100, "vector_branch_small")
        self.measure(
            "path_glob_filter",
            lambda i: self.search(0, "b001", i, filters=("path", "Glob", f"src/module{i % 40}/**")),
            range(40),
        )
        self.measure(
            "read_file",
            lambda i: self.ns(0, "b001").query(
                rank_by=("line", "asc"),
                filters=("path", "Eq", f"src/module{i * 7919 % TOPICS % 40}/file{i}.{LANGUAGES[i % 5]}"),
                top_k=50,
                include_attributes=FIELDS,
            ),
            range(100),
        )
        self.measure(
            "bm25",
            lambda i: self.ns(0, "b001").query(
                rank_by=("content", "BM25", self.question(0, i)[1]), top_k=10, include_attributes=FIELDS
            ),
            range(50),
        )
        self.measure("hybrid_rrf", lambda i: self.hybrid(0, "b001", i), range(50))
        self.measure(
            "random_branch",
            lambda i: self.search(1 + i % 8, f"b{i // 8 % self.branches[1]:03d}", i),
            range(8 * self.branches[1]),
        )
        self.measure(
            "debug_session_30_searches",
            lambda s: [self.search(0, "b001", s * 30 + i) for i in range(30)],
            range(4),
        )
        found = (
            self.ns(0, "b001")
            .query(rank_by=("content", "BM25", "handler_0_77"), top_k=3, include_attributes=["symbol"])
            .rows
        )
        self.out["identifier_lookup_first_id"] = found[0].id if found else None
        self.server("queried")

    def hybrid(self, repo, branch, i):
        """Send the vector and the text search of one question and let the server fuse the ranks."""
        vector, words = self.question(repo, i)
        return self.ns(repo, branch).multi_query(
            limit=10,
            rerank_by=("RRF",),
            queries=[
                {
                    "rank_by": ("vector", "ANN", vector.tolist()),
                    "top_k": 50,
                    "include_attributes": FIELDS,
                },
                {"rank_by": ("content", "BM25", words), "top_k": 50, "include_attributes": FIELDS},
            ],
        )

    def load_test(self):
        """Run debugging sessions side by side, alone and while branches are made and pushed."""
        for busy in ("quiet", "small_branches", "large_branch"):
            for workers in (4, 16):
                stop, times, errors, made = threading.Event(), [], [], []
                with self.timed(), ThreadPoolExecutor(workers + 1) as pool:
                    jobs = [pool.submit(self.agent, w, stop, times, errors) for w in range(workers)]
                    if busy != "quiet":
                        jobs.append(
                            pool.submit(
                                self.brancher, 0 if busy == "large_branch" else 1, stop, made, errors
                            )
                        )
                    time.sleep(12)
                    stop.set()
                    for job in jobs:
                        job.result()
                self.out[f"agents_{workers}_{busy}"] = summary(times) | {
                    "per_s": round(len(times) / 12, 1),
                    "errors": {e: errors.count(e) for e in set(errors)},
                    "branch_and_push": summary(made),
                }
        self.server("load_test")

    def agent(self, worker, stop, times, errors):
        """Search until told to stop, a third of the time in the large repository."""
        rng = np.random.default_rng([SEED, 11, worker])
        while not stop.is_set():
            repo = 0 if rng.random() < 1 / 3 else int(rng.integers(1, 9))
            branch, start = f"b{rng.integers(0, 24) % self.branches[repo]:03d}", time.perf_counter()
            try:
                self.search(repo, branch, int(rng.integers(0, 10_000)), self.once)
                times.append(time.perf_counter() - start)
            except turbopuffer.APIError as error:
                errors.append(f"search {getattr(error, 'status_code', type(error).__name__)}")
                time.sleep(0.2)

    def brancher(self, repo, stop, made, errors):
        """Make a branch, push its changes and delete it, until told to stop."""
        while not stop.is_set():
            space, start = self.ns(repo, "b900", self.once), time.perf_counter()
            try:
                space.branch_from(source_namespace=f"pz-repo{repo:03d}-main")
                self.push(repo, 900, self.once)
                made.append(time.perf_counter() - start)
                space.delete_all()
            except turbopuffer.APIError as error:
                errors.append(f"branch {getattr(error, 'status_code', type(error).__name__)}")

    def features(self):
        """Try what the story names or needs and record the answers."""
        out = self.out["features"] = {}
        child, parent = self.ns(2, "life"), self.ns(2, "parent")
        parent.copy_from(source_namespace="pz-repo002-main")
        child.branch_from(source_namespace="pz-repo002-parent")
        grand = self.ns(2, "life2")
        grand.branch_from(source_namespace="pz-repo002-life")
        parent.write(deletes=list(range(100)))
        before = child.query(aggregate_by={"n": ("Count",)}).aggregations["n"]
        parent.delete_all()
        out["branches_after_parent_deleted"] = [
            before,
            child.query(aggregate_by={"n": ("Count",)}).aggregations["n"],
            grand.query(aggregate_by={"n": ("Count",)}).aggregations["n"],
            self.repos[2],
        ]
        out["branch_parent_in_metadata"] = (
            "parent" in self.http("GET", "/v2/namespaces/pz-repo002-life2/metadata")[2]
        )
        wrong = [
            r
            for b in range(3)
            for r in self.ns(3, f"b{b:03d}")
            .query(rank_by=("id", "asc"), top_k=10_000, include_attributes=["commit"])
            .rows
            if (r.commit != "base") != (r.id in self.files(3, b))
        ]
        out["rows_wrong_after_push"] = len(wrong)
        out["eventual"] = len(self.search(3, "b001", 1, consistency={"level": "eventual"}).rows)
        out["recall_endpoint"] = self.ns(0, "b001").recall(num=10, top_k=10).to_dict()
        out["explain"] = (
            self.ns(0, "b001")
            .explain_query(rank_by=("vector", "ANN", self.question(0, 1)[0].tolist()), top_k=10)
            .to_dict()
        )
        out["copy_over_existing"] = self.http(
            "POST", "/v2/namespaces/pz-repo002-life", {"copy_from_namespace": "pz-repo003-main"}
        )[::2]
        out["branch_and_push_in_one"] = self.http(
            "POST", "/v2/namespaces/pz-new", {"copy_from_namespace": "pz-repo003-main", "deletes": [1]}
        )[::2]
        out["warm"] = self.ns(0, "b001").hint_cache_warm().to_dict()
        plans = {
            "vector": {"rank_by": ["vector", "ANN", self.question(0, 1)[0].tolist()]},
            "bm25": {"rank_by": ["content", "BM25", "getUserOrder"]},
        }
        plans["vector_glob"] = plans["vector"] | {"filters": ["path", "Glob", "src/module7/**"]}
        plans["vector_eq"] = plans["vector"] | {"filters": ["language", "Eq", "py"]}
        out["plans"] = {
            k: self.http("POST", "/v2/namespaces/pz-repo000-b001/query", v | {"top_k": 10})[1].get(
                "x-reef-plan"
            )
            for k, v in plans.items()
        }
        for space in (child, grand):
            space.delete_all()

    def cold(self):
        """Send the first searches after a start of the server."""
        self.measure(
            "cold_large_branch", lambda b: self.search(0, f"b{b:03d}", 1), range(self.branches[0])
        )
        self.measure("cold_small_branches", lambda r: self.search(r, "b001", 1), range(1, 9))
        self.measure(
            "again_large_branch", lambda b: self.search(0, f"b{b:03d}", 2), range(self.branches[0])
        )
        self.measure("first_hybrid", lambda i: self.hybrid(0, "b001", i), range(1))
        self.server("cold")

    def namespaces(self):
        """List all branches and delete those that were merged."""
        names = self.measure(
            "list_all", lambda _: [n.id for n in self.client.namespaces(prefix="pz-repo")], range(5)
        )[0]
        self.out["list_all"]["namespaces"] = len(names)
        self.measure("metadata", lambda n: self.client.namespace(n).metadata(), names[:100])
        self.measure(
            "delete_branch_small",
            lambda n: self.client.namespace(n).delete_all(),
            [n for n in names if "-b" in n and "repo000" not in n],
        )
        self.measure(
            "delete_branch_large",
            lambda n: self.client.namespace(n).delete_all(),
            [n for n in names if "repo000-b" in n],
        )
        self.server("branches_deleted")

    def clean(self):
        """Delete everything that is left."""
        for space in list(self.client.namespaces(prefix="pz-")):
            self.client.namespace(space.id).delete_all()


def main():
    """Read the options, run the phases and print the results as JSON."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument(
        "--phase",
        nargs="+",
        default=["load", "branch", "query", "load_test", "features", "namespaces", "clean"],
    )
    parser.add_argument("--lock")
    parser.add_argument("--server-pid", type=int)
    workload = Workload(parser.parse_args())
    try:
        for phase in workload.args.phase:
            getattr(workload, phase)()
    finally:
        print(json.dumps(workload.out, indent=1, default=str))


if __name__ == "__main__":
    main()
