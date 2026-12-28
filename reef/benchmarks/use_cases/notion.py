"""Replay of the Notion customer story: many workspaces, page chunks, Q&A, research and connector search.

Story: https://turbopuffer.com/customers/notion. It gives 10B+ documents in 10M+ namespaces, which is about
1,000 documents per namespace, and a prewarm query when a search dialog opens. It does not give the layout.
Assumed here: one namespace per workspace, one document per page chunk, permissions as filterable arrays.

Run it with a running Reef. ``--restart`` names a shell command that restarts Reef and returns when it is
healthy, so that cold queries are measured after a restart. ``--pid-file`` adds the memory of the process.
``--lock`` names a file that is locked during every timed section, for machines that others share.
"""

import argparse
import collections
import contextlib
import fcntl
import json
import multiprocessing
import re
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import numpy as np
from turbopuffer import APIError, Turbopuffer

DIMS = 256
GROUPS = 12
USERS = 40
SOURCES = ["notion", "slack", "gdrive", "jira", "github"]
WORDS = [
    a + b
    for a in "ba ke li mo nu pra sti tor vel zan".split()
    for b in "bar dex fin gol hum jat kor lem mip nos pur qua rin sol tav".split()
]
SCHEMA = {
    "id": "uuid",
    "page_id": "uuid",
    "vector": {"type": f"[{DIMS}]f32", "ann": True},
    "text": {"type": "string", "full_text_search": True},
    "title": {"type": "string", "full_text_search": True},
    "user_ids": "[]uuid",
    "groups": "[]uuid",
    "is_public": "bool",
    "source": "string",
    "edited_at": "uint",
}


def identity(*parts):
    """A stable UUID for a workspace, page, user or group."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "/".join(map(str, parts))))


class Workspace:
    """The pages of one workspace, generated from the seed alone."""

    centres = np.random.default_rng(1).normal(size=(200, DIMS)).astype(np.float32)

    def __init__(self, number, size, prefix):
        self.number, self.size, self.name = number, size, f"{prefix}{number:06d}"
        rng = np.random.default_rng([7, number])
        self.topics = rng.choice(200, 20, replace=False)
        self.topic = np.repeat(self.topics[rng.integers(0, 20, size // 5 + 1)], 5)[:size]
        noise = rng.normal(size=(size, DIMS)).astype(np.float32)
        self.vectors = self.centres[self.topic] + 0.9 * noise
        self.public = np.repeat(rng.random(size // 5 + 1) < 0.3, 5)[:size]
        self.group = np.repeat(rng.integers(0, GROUPS, size // 5 + 1), 5)[:size]
        self.user = np.repeat(rng.integers(0, USERS, size // 5 + 1), 5)[:size]
        self.source = np.repeat(rng.choice(5, size // 5 + 1, p=[0.6, 0.2, 0.1, 0.06, 0.04]), 5)[:size]
        self.ids = [identity(number, i // 5, i % 5) for i in range(size)]
        self.seed = int(rng.integers(1 << 30))

    def words(self, i, count=60):
        """Text of a chunk: half of the words belong to its topic."""
        rng = np.random.default_rng([self.seed, int(i)])
        common = (rng.zipf(1.4, count) - 1) % len(WORDS)
        return " ".join(
            WORDS[(self.topic[i] * 3 + rng.integers(6)) % len(WORDS)] if j % 2 else WORDS[w]
            for j, w in enumerate(common)
        )

    def row(self, i, edited=None, marker=""):
        """One chunk as the SDK sends it."""
        page = i // 5
        return {
            "id": self.ids[i],
            "page_id": identity(self.number, page),
            "vector": self.vectors[i].tolist(),
            "text": f"{self.words(i)} {marker}",
            "title": f"{WORDS[page % 150]} {WORDS[page * 7 % 150]} {page}",
            "user_ids": [identity("user", self.user[i])],
            "groups": [identity("group", self.group[i])],
            "is_public": bool(self.public[i]),
            "source": SOURCES[self.source[i]],
            "edited_at": edited or 1_700_000_000 + page * 60,
        }

    def person(self, rng):
        """A user with two groups, the filter for what they may read, and the same rule as a mask."""
        user, groups = int(rng.integers(USERS)), rng.choice(GROUPS, 2, replace=False)
        rule = (
            "Or",
            (
                ("is_public", "Eq", True),
                ("user_ids", "Contains", identity("user", user)),
                ("groups", "ContainsAny", [identity("group", g) for g in groups]),
            ),
        )
        return rule, self.public | (self.user == user) | np.isin(self.group, groups)

    def question(self, rng):
        """A query vector near a stored chunk, and some of its words."""
        i = int(rng.integers(self.size))
        vector = self.vectors[i] + 0.5 * rng.normal(size=DIMS).astype(np.float32)
        return vector.tolist(), " ".join(self.words(i).split()[:5])


class Run:
    """State of one replay: clients, the lock of timed sections and the results."""

    def __init__(self, args):
        self.args, self.result, self.errors = args, {}, collections.Counter()
        self.client = Turbopuffer(base_url=args.url, api_key=args.key, max_retries=0, timeout=60)
        self.http = httpx.Client(
            base_url=args.url, headers={"Authorization": f"Bearer {args.key}"}, timeout=60
        )
        rng = np.random.default_rng(3)
        count = max(20, int(1000 * args.scale))
        sizes = np.clip(rng.lognormal(2.9, 0.9, count), 10, 400).astype(int)
        sizes[:10] = int(1500 * args.scale) + 5
        sizes[0] = int(20000 * args.scale) + 5
        self.spaces = [Workspace(n, int(s), args.prefix) for n, s in enumerate(sizes)]

    @contextlib.contextmanager
    def exclusive(self):
        """Hold the lock of the shared machine during a timed section."""
        with open(self.args.lock or "/dev/null", "a") as handle:
            if self.args.lock:
                fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def namespace(self, space):
        """The SDK object of a workspace."""
        return self.client.namespace(space.name)

    def timed(self, call):
        """Run a call and return its milliseconds and answer; count an error by its status."""
        start = time.perf_counter()
        try:
            answer = call()
        except APIError as error:
            self.errors[f"{getattr(error, 'status_code', None) or type(error).__name__}"] += 1
            return None, None
        return (time.perf_counter() - start) * 1000, answer

    def resources(self, label):
        """Memory of Reef and size of its database."""
        text = self.http.get("/metrics").text
        found = {
            k: float(v)
            for k, v in re.findall(r"^(reef_(?:database|wal|vector_cache)_bytes) (\S+)", text, re.M)
        }
        entry = {k[5:-6] + "_mb": round(v / 1e6, 1) for k, v in found.items()}
        if self.args.pid_file:
            status = Path("/proc", Path(self.args.pid_file).read_text().strip(), "status").read_text()
            entry["rss_mb"] = round(int(re.search(r"VmRSS:\s+(\d+)", status)[1]) / 1024, 1)
            entry["rss_peak_mb"] = round(int(re.search(r"VmHWM:\s+(\d+)", status)[1]) / 1024, 1)
        self.result.setdefault("resources", {})[label] = entry


def spread(values):
    """Percentiles in milliseconds."""
    values = [v for v in values if v is not None]
    marks = zip(("p50", "p95", "p99", "max"), np.percentile(values, [50, 95, 99, 100])) if values else ()
    return {"n": len(values), **{name: round(float(value), 1) for name, value in marks}}


def qa(run, space, rng, limit=10):
    """The Q&A search: vector and BM25 over what the person may read, fused by the server."""
    rule, _ = space.person(rng)
    vector, text = space.question(rng)
    shared = {
        "filters": rule,
        "limit": 50,
        "include_attributes": ["page_id", "title", "is_public", "user_ids", "groups"],
    }
    return run.namespace(space).with_raw_response.multi_query(
        queries=[
            {"rank_by": ("vector", "ANN", vector), **shared},
            {"rank_by": ("text", "BM25", text), **shared},
        ],
        rerank_by=("RRF",),
        limit=limit,
    )


def load(run):
    """Backfill every workspace: the large ones in batches of 500, the others with one request each."""
    jobs = [(s, i) for s in run.spaces for i in range(0, s.size, 500)]
    np.random.default_rng(5).shuffle(jobs)
    done, seconds, size, times = 0, 0.0, 0, []

    def send(job):
        """Write one prepared batch."""
        return run.timed(
            lambda: run.namespace(job[0]).write(
                upsert_rows=job[1], schema=SCHEMA, distance_metric="cosine_distance"
            )
        )[0]

    for at in range(0, len(jobs), 400):
        batch = [(s, [s.row(k) for k in range(i, min(i + 500, s.size))]) for s, i in jobs[at : at + 400]]
        size += sum(len(json.dumps(rows)) for _, rows in batch)
        with run.exclusive(), ThreadPoolExecutor(4) as pool:
            start = time.perf_counter()
            times += pool.map(send, batch)
            seconds += time.perf_counter() - start
        done += sum(len(rows) for _, rows in batch)
    run.result["load"] = {
        "namespaces": len(run.spaces),
        "documents": done,
        "seconds": round(seconds, 1),
        "documents_per_second": round(done / seconds),
        "json_mb_per_second": round(size / 1e6 / seconds, 2),
        "request_ms": spread(times),
    }
    run.resources("after load")


def cold(run):
    """First Q&A search of a workspace after a restart: without a hint, and 300 ms after the prewarm hint."""
    rng = np.random.default_rng(11)
    order = rng.permutation(np.arange(10, len(run.spaces)))
    half = min(100, len(order) // 2)
    groups = {"small": (order[:half], order[half : 2 * half]), "1500": (range(2, 6), range(6, 10))}
    out = run.result["cold"] = {}
    with run.exclusive():
        for label, (plain, hinted) in groups.items():
            out[f"{label} no hint"] = spread(
                [run.timed(lambda: qa(run, run.spaces[n], rng))[0] for n in plain]
            )
            hints, after = [], []
            for n in hinted:
                hints.append(run.timed(lambda: run.namespace(run.spaces[n]).hint_cache_warm())[0])
                time.sleep(0.3)
                after.append(run.timed(lambda: qa(run, run.spaces[n], rng))[0])
            out[f"{label} hinted"], out[f"{label} hint call"] = spread(after), spread(hints)
            out[f"{label} warm"] = spread(
                [run.timed(lambda: qa(run, run.spaces[n], rng))[0] for n in plain for _ in range(3)]
            )
        out["largest first"] = spread([run.timed(lambda: qa(run, run.spaces[0], rng))[0]])


def queries(run):
    """Warm latency of each search the product needs, on the largest workspace, with the plan Reef names."""
    space, rng = run.spaces[0], np.random.default_rng(13)
    ns = run.namespace(space).with_raw_response

    def connector():
        """The filter of a connector search by one person."""
        return ("And", (space.person(rng)[0], ("source", "In", ["slack", "gdrive", "jira"])))

    shapes = {
        "qa hybrid + permissions": lambda: qa(run, space, rng),
        "prewarm query": lambda: ns.query(rank_by=("id", "asc"), limit=1),
        "vector + permissions": lambda: ns.query(
            rank_by=("vector", "ANN", space.question(rng)[0]), limit=10, filters=space.person(rng)[0]
        ),
        "bm25 + permissions": lambda: ns.query(
            rank_by=("text", "BM25", space.question(rng)[1]), limit=10, filters=space.person(rng)[0]
        ),
        "research: 100 chunks, 4 subqueries": lambda: ns.multi_query(
            queries=[
                {
                    "rank_by": ("vector", "ANN", space.question(rng)[0]),
                    "limit": 100,
                    "filters": space.person(rng)[0],
                    "include_attributes": ["text", "page_id"],
                }
                for _ in range(4)
            ]
        ),
        "one chunk per page": lambda: ns.query(
            rank_by=("vector", "ANN", space.question(rng)[0]),
            filters=space.person(rng)[0],
            limit={"total": 10, "per": {"attributes": ["page_id"], "limit": 1}},
        ),
        "title prefix": lambda: ns.query(
            rank_by=("title", "BM25", WORDS[int(rng.integers(150))][:4], {"last_as_prefix": True}),
            limit=10,
            filters=space.person(rng)[0],
        ),
        "connector: newest": lambda: ns.query(
            rank_by=("edited_at", "desc"), limit=20, filters=connector()
        ),
        "connector: count per source": lambda: ns.query(
            aggregate_by={"n": ("Count",)}, group_by=["source"], limit=10, filters=connector()
        ),
        "eventual consistency": lambda: ns.query(
            rank_by=("text", "BM25", space.question(rng)[1]), limit=10, consistency={"level": "eventual"}
        ),
    }
    out = run.result["warm largest"] = {}
    with run.exclusive():
        for label, call in shapes.items():
            call()
            answers = [run.timed(call) for _ in range(40)]
            good = next((a for _, a in answers if a is not None), None)
            out[label] = {
                **spread([t for t, _ in answers]),
                "plan": good and good.headers.get("x-reef-plan"),
            }


def recall(run):
    """Recall@10 against an exact scan by the client, with and without permissions, and the recall endpoint."""
    rng, out = np.random.default_rng(17), {}
    for label, space in (("largest", run.spaces[0]), ("1500", run.spaces[1])):
        unit = space.vectors / np.linalg.norm(space.vectors, axis=1, keepdims=True)
        for filtered in (False, True):
            scores, forbidden = [], 0
            for _ in range(50):
                rule, mask = space.person(rng)
                vector, _ = space.question(rng)
                similarity = unit @ np.asarray(vector, np.float32)
                if filtered:
                    similarity[~mask] = -np.inf
                best = {space.ids[i] for i in np.argsort(-similarity)[:10]}
                rows = (
                    run.namespace(space)
                    .query(
                        rank_by=("vector", "ANN", vector),
                        limit=10,
                        **({"filters": rule} if filtered else {}),
                    )
                    .rows
                )
                scores.append(len(best & {str(r.id) for r in rows}) / 10)
                allowed = {space.ids[i] for i in np.flatnonzero(mask)} if filtered else None
                forbidden += filtered and sum(str(r.id) not in allowed for r in rows)
            out[f"{label}{' + permissions' if filtered else ''}"] = {
                "recall_at_10": round(float(np.mean(scores)), 4),
                "forbidden_rows": int(forbidden),
            }
    out["endpoint avg_recall"] = run.namespace(run.spaces[0]).recall(num=20, top_k=10).avg_recall
    run.result["recall"] = out


def clients(run, readers, writers, seconds):
    """Closed-loop Q&A clients on random workspaces, beside writers that upsert edited pages, each its own pages."""
    reads, writes, fresh, lost = [], [], [], []
    before = run.errors.copy()

    def read(number):
        rng = np.random.default_rng([19, number])
        while time.monotonic() < stop:
            space = run.spaces[int(len(run.spaces) * rng.random() ** 2)]
            reads.append(run.timed(lambda: qa(run, space, rng))[0])

    def write(number):
        rng = np.random.default_rng([23, number])
        while time.monotonic() < stop:
            space = run.spaces[int(len(run.spaces) * rng.random() ** 2)]
            page = int(rng.integers(space.size // 5 // writers)) * writers + number
            edited, marker = time.time_ns() // 1000, f"edit{rng.integers(1 << 40):x}"
            rows = [space.row(page * 5 + k, edited, marker) for k in range(5)]
            start = time.perf_counter()
            elapsed, answer = run.timed(
                lambda: run.namespace(space).write(
                    upsert_rows=rows, upsert_condition=("edited_at", "Lt", {"$ref_new": "edited_at"})
                )
            )
            writes.append(elapsed)
            if answer and answer.rows_affected == 5:
                _, seen = run.timed(
                    lambda: run.namespace(space).query(rank_by=("text", "BM25", marker), limit=10)
                )
                fresh.append((time.perf_counter() - start) * 1000)
                if seen is not None and len(seen.rows) != 5:
                    lost.append(marker)

    begin = time.monotonic()
    stop = begin + seconds
    threads = [
        threading.Thread(target=f, args=(n,))
        for f, k in ((read, readers), (write, writers))
        for n in range(k)
    ]
    [t.start() for t in threads]
    [t.join() for t in threads]
    took = time.monotonic() - begin
    good = len([r for r in reads if r is not None])
    return {
        "answers_per_second": round(good / took, 1),
        "qa_ms": spread(reads),
        "page_edits_per_second": round(len(writes) / took, 1),
        "edit_ms": spread(writes),
        "write_then_found_ms": spread(fresh),
        "edits_not_found": len(lost),
        "errors": dict(run.errors - before),
    }


def mixed(run):
    """The same traffic with more and more clients."""
    with run.exclusive():
        run.result["mixed"] = {
            f"{r} readers, {w} writers": clients(run, r, w, 15)
            for r, w in ((1, 0), (4, 0), (4, 2), (16, 2), (40, 2))
        }
    run.resources("after mixed")


def crowd(args, number, clients, seconds, ready):
    """Closed-loop Q&A clients on one workspace, in a process of their own; a refused client waits 50 ms."""
    run, rngs = Run(args), [np.random.default_rng([29, n]) for n in range(clients)]
    space, answered = run.spaces[number], []

    def ask(rng, until):
        while time.monotonic() < until:
            took, _ = run.timed(lambda: qa(run, space, rng))
            if took is None:
                time.sleep(0.05)
            else:
                answered.append(took)

    ready.wait()
    with ThreadPoolExecutor(clients) as pool:
        list(pool.map(ask, rngs, [time.monotonic() + seconds] * clients))


def noisy(run, seconds=8):
    """One person in a small workspace while more and more clients search the largest one without a pause."""
    space, context, out = run.spaces[10], multiprocessing.get_context("fork"), {}
    names = ("reef_queries_rejected_total", "reef_queries_admitted_total")

    def counters():
        text = run.http.get("/metrics").text
        return [int(re.search(rf"^{name} (\d+)", text, re.M)[1]) for name in names]

    with run.exclusive():
        for loud in (0, 1, 2, 4, 7, 16, 32):
            before, errors, ready = counters(), run.errors.copy(), context.Barrier(2)
            beside = context.Process(target=crowd, args=(run.args, 0, loud, seconds, ready))
            if loud:
                beside.start()
                ready.wait()
                time.sleep(0.5)
            rng, times, until = np.random.default_rng(31), [], time.monotonic() + seconds - 1
            while time.monotonic() < until:
                times.append(run.timed(lambda: qa(run, space, rng))[0])
                time.sleep(0.02)
            if loud:
                beside.join()
            refused, admitted = (after - old for after, old in zip(counters(), before))
            own = sum((run.errors - errors).values())
            out[f"{loud} loud clients"] = {
                "small_ms": spread(times),
                "small_refused": own,
                "loud_per_second": round((admitted - len(times) + own) / seconds, 1),
                "loud_refused": refused - own,
            }
    run.result["noisy"] = out


def clean(run):
    """Delete everything the replay made."""
    for item in run.client.namespaces(prefix=run.args.prefix):
        run.client.namespace(item.id).delete_all()


def upkeep(run):
    """Page moves, deletes, stale edits, and workspaces that come and go."""
    space, ns, out = run.spaces[0], run.namespace(run.spaces[0]), {}
    pages = [identity(0, p) for p in range(20)]
    with run.exclusive():
        out["share a page (patch_by_filter)"] = spread(
            [
                run.timed(
                    lambda: ns.write(
                        patch_by_filter={"filters": ("page_id", "Eq", p), "patch": {"is_public": True}}
                    )
                )[0]
                for p in pages
            ]
        )
        out["same by id (patch_rows)"] = spread(
            [
                run.timed(
                    lambda: ns.write(
                        patch_rows=[{"id": i, "is_public": True} for i in space.ids[p * 5 : p * 5 + 5]]
                    )
                )[0]
                for p in range(20, 40)
            ]
        )
        out["delete a page (delete_by_filter)"] = spread(
            [run.timed(lambda: ns.write(delete_by_filter=("page_id", "Eq", p)))[0] for p in pages]
        )
        stale = ns.write(
            upsert_rows=[space.row(200, 1)],
            upsert_condition=("edited_at", "Lt", {"$ref_new": "edited_at"}),
        )
        out["stale edit refused"] = stale.rows_affected == 0
        start = time.perf_counter()
        names = [n.id for n in run.client.namespaces(prefix=run.args.prefix)]
        out["list all"] = {
            "namespaces": len(names),
            "ms": round((time.perf_counter() - start) * 1000, 1),
        }
        out["metadata"] = spread(
            [run.timed(lambda: run.namespace(s).metadata())[0] for s in run.spaces[10:60]]
        )
        out["delete a workspace"] = spread(
            [run.timed(lambda: run.namespace(s).delete_all())[0] for s in run.spaces[-20:]]
        )
        out["delete the largest"] = spread([run.timed(lambda: ns.delete_all())[0]])
    run.result["upkeep"] = out


def growth(run):
    """Many small namespaces: does creating, listing or querying slow down as their number grows?"""
    out, body = [], [run.spaces[10].row(i) for i in range(3)]
    with run.exclusive():
        for step in range(max(1, int(5 * run.args.scale))):
            names = [f"{run.args.prefix}tiny{step:02d}{n:04d}" for n in range(1000)]
            make = [
                run.timed(
                    lambda: run.client.namespace(n).write(
                        upsert_rows=body, schema=SCHEMA, distance_metric="cosine_distance"
                    )
                )[0]
                for n in names
            ]
            ask = [
                run.timed(
                    lambda: run.client.namespace(n).query(rank_by=("text", "BM25", WORDS[0]), limit=3)
                )[0]
                for n in names[::10]
            ]
            page = run.timed(lambda: run.client.namespaces(prefix=run.args.prefix, page_size=1000))[0]
            out.append(
                {
                    "tiny namespaces": (step + 1) * 1000,
                    "create_ms": spread(make),
                    "query_ms": spread(ask),
                    "list_page_ms": round(page, 1),
                }
            )
    run.result["growth"] = [out[0], out[-1]]
    run.resources("after growth")


def main():
    """Run the phases in order and print the results as JSON."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    for name in ("--url", "--key"):
        parser.add_argument(name, required=True)
    for name in ("--restart", "--pid-file", "--lock"):
        parser.add_argument(name)
    parser.add_argument(
        "--scale", type=float, default=1.0, help="1.0 is 1,000 workspaces with about 60,000 chunks"
    )
    parser.add_argument("--prefix", default="notion-ws-")
    parser.add_argument("--phases", default="load,cold,queries,recall,mixed,noisy,upkeep,growth,clean")
    run = Run(parser.parse_args())
    steps = {f.__name__: f for f in (load, cold, queries, recall, mixed, noisy, upkeep, growth, clean)}
    for phase in run.args.phases.split(","):
        if phase == "cold" and run.args.restart:
            subprocess.run(run.args.restart, shell=True, check=True, stdout=subprocess.DEVNULL)
            run.resources("after restart")
        steps[phase](run)
        print(f"{phase} done", flush=True, file=sys.stderr)
    run.result["errors"] = dict(run.errors)
    print(json.dumps(run.result, indent=1))


if __name__ == "__main__":
    main()
