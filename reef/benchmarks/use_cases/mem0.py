"""Agent memory in the shape of the Mem0 customer story: one namespace per customer, hybrid search, live edits.

    python benchmarks/use_cases/mem0.py --url http://127.0.0.1:8956 --key KEY --phases load,search,edit,mixed,tenants
    (restart the server)
    python benchmarks/use_cases/mem0.py --url http://127.0.0.1:8956 --key KEY --phases cold,forget,cleanup

One large customer (120,000 memories times --scale) stands for the customers with millions of memories,
and 800 small ones (times --scale, about 25 memories each) for the long tail. A memory has a vector, a short
text, a reference id to the main database and the identity attributes project, user, agent and session.
Vectors are clustered by topic, and each user talks about five topics. Everything follows from --seed, so
a later phase knows what an earlier one wrote.
"""

import argparse
import json
import threading
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import turbopuffer

SCHEMA = {
    "id": "uuid",
    "text": {"type": "string", "full_text_search": True, "filterable": False},
    "ref_id": {"type": "string", "filterable": False},
    "created_at": "datetime",
    "categories": "[]string",
}
CATEGORIES = ["work", "food", "travel", "health", "family", "finance", "music", "sports"]
PROJECT_SHARES = [0.5, 0.3, 0.15, 0.05]
SYLLABLES = [
    "ka",
    "lo",
    "mi",
    "ren",
    "tu",
    "sa",
    "ve",
    "dor",
    "pi",
    "nal",
    "gu",
    "he",
    "bri",
    "zo",
    "fa",
    "wen",
]
START = datetime(2026, 1, 1, tzinfo=UTC)
ATTRIBUTES = ["text", "ref_id", "project_id", "user_id", "agent_id", "created_at", "categories"]


class Customer:
    """The generated memories of one customer, and searches with a known answer."""

    def __init__(self, name, docs, users, args, stream):
        rng = np.random.default_rng([args.seed, stream])
        shared = np.random.default_rng(args.seed)
        topics, dims = 300, args.dims
        spread = (1 + np.arange(dims)) ** -0.5
        centres = shared.standard_normal((topics, dims)) * spread
        words = np.array(["".join(shared.choice(SYLLABLES, 3)) for _ in range(4000)])
        weights = 1 / np.arange(1, users + 1) ** 0.8
        self.name, self.size, self.spread, self.rng = name, docs, spread, rng
        self.user = rng.choice(users, docs, p=weights / weights.sum())
        habits = rng.integers(0, topics, (users, 5))
        self.topic = habits[self.user, rng.integers(0, 5, docs)]
        self.vectors = (centres[self.topic] + 0.7 * rng.standard_normal((docs, dims)) * spread).astype(
            np.float32
        )
        self.project = rng.choice(4, users, p=PROJECT_SHARES)[self.user]
        self.agent = rng.integers(0, 6, docs)
        self.session = rng.integers(0, 40, docs)
        self.day = rng.integers(0, 360, docs)
        self.category = rng.integers(0, len(CATEGORIES), (docs, 2))
        common = np.minimum(rng.zipf(1.3, (docs, 8)), 4000) - 1
        special = (self.topic[:, None] * 13 + rng.integers(0, 40, (docs, 12))) % 4000
        self.words = words[np.concatenate([common, special], axis=1)]
        self.norms = np.linalg.norm(self.vectors, axis=1)

    def key(self, row):
        """The id of a memory."""
        return str(uuid.uuid5(uuid.NAMESPACE_OID, f"{self.name}/{row}"))

    def row(self, i):
        """One memory as an SDK row."""
        return {
            "id": self.key(i),
            "vector": self.vectors[i].tolist(),
            "text": " ".join(self.words[i]),
            "ref_id": f"mem_{i}",
            "project_id": f"p{self.project[i]}",
            "user_id": f"u{self.user[i]}",
            "agent_id": f"a{self.agent[i]}",
            "session_id": f"s{self.session[i]}",
            "created_at": (START + timedelta(days=int(self.day[i]))).isoformat(),
            "categories": sorted({CATEGORIES[c] for c in self.category[i]}),
        }

    def search(self, kind):
        """A query near a random memory, the filter of that kind and the mask of the memories that pass it."""
        i = int(self.rng.integers(self.size))
        vector = self.vectors[i] + 0.4 * self.rng.standard_normal(len(self.spread)) * self.spread
        text = " ".join(self.words[i][self.rng.choice(np.arange(8, 20), 4, replace=False)])
        user, project = (
            ("user_id", "Eq", f"u{self.user[i]}"),
            ("project_id", "Eq", f"p{self.project[i]}"),
        )
        if kind == "none":
            return vector, text, None, np.ones(self.size, bool)
        if kind == "project":
            return vector, text, project, self.project == self.project[i]
        if kind == "user":
            return vector, text, ("And", (project, user)), self.user == self.user[i]
        day, category = max(0, int(self.day[i]) - 120), int(self.category[i, 0])
        recent = ("created_at", "Gte", (START + timedelta(days=day)).isoformat())
        tagged = ("categories", "Contains", CATEGORIES[category])
        mask = (
            (self.project == self.project[i])
            & (self.day >= day)
            & (self.category == category).any(axis=1)
        )
        return vector, text, ("And", (project, recent, tagged)), mask

    def nearest(self, vector, mask, count=10):
        """The ids of the exact nearest memories by cosine distance."""
        rows = np.flatnonzero(mask)
        scores = self.vectors[rows] @ vector / self.norms[rows]
        return {self.key(rows[i]) for i in np.argsort(-scores, kind="stable")[:count]}


def summary(seconds):
    """Percentiles in milliseconds."""
    values = np.array(seconds) * 1000
    marks = {f"p{p}_ms": round(float(np.percentile(values, p)), 1) for p in (50, 90, 95, 99)}
    return marks | {"max_ms": round(float(values.max()), 1), "n": len(values)}


def hybrid_body(vector, text, filters, server_side=False):
    """The multi-query of a vector and a text ranking, with the same filter in both."""
    common = {"limit": 50, "include_attributes": ATTRIBUTES} | ({"filters": filters} if filters else {})
    queries = [
        {"rank_by": ("vector", "ANN", vector.tolist())} | common,
        {"rank_by": ("text", "BM25", text)} | common,
    ]
    return {"queries": queries} | ({"rerank_by": ("RRF",), "limit": 10} if server_side else {})


def fuse(answer):
    """Ids by a weighted sum of vector similarity and relative BM25 score, as a client-side reranker."""
    scores = {}
    for row in answer.results[0].rows or []:
        scores[row.id] = 0.7 * (1 - row["$dist"])
    texts = answer.results[1].rows or []
    top = texts[0]["$dist"] if texts else 1
    for row in texts:
        scores[row.id] = scores.get(row.id, 0) + 0.3 * row["$dist"] / top
    return sorted(scores, key=scores.get, reverse=True)[:10]


class Run:
    """The phases of the benchmark, which fill `result`."""

    def __init__(self, args):
        self.args = args
        self.client = turbopuffer.Turbopuffer(api_key=args.key, base_url=args.url, timeout=120)
        self.big = Customer(
            f"{args.prefix}-big", int(120_000 * args.scale), int(2000 * args.scale) + 1, args, 1
        )
        sizes = (
            np.random.default_rng(args.seed).lognormal(2.6, 1.0, int(800 * args.scale)).astype(int) + 2
        )
        self.small = [
            Customer(f"{args.prefix}-c{i:05}", int(n), 3, args, i + 2) for i, n in enumerate(sizes)
        ]
        self.result = {"docs_big": self.big.size, "tenants": len(sizes), "docs_small": int(sizes.sum())}

    def space(self, customer):
        """The SDK handle of a customer's namespace."""
        return self.client.namespace(customer.name)

    def metric(self, name):
        """The sum of one metric over its labels."""
        request = urllib.request.Request(
            self.args.url + "/metrics", headers={"authorization": f"Bearer {self.args.key}"}
        )
        with urllib.request.urlopen(request, timeout=30) as answer:
            lines = answer.read().decode().splitlines()
        return sum(float(line.split()[-1]) for line in lines if line.split("{")[0].split(" ")[0] == name)

    def write(self, customer, rows):
        """Upsert memories of a customer."""
        rows = [customer.row(i) for i in rows]
        self.space(customer).write(upsert_rows=rows, distance_metric="cosine_distance", schema=SCHEMA)

    def clock(self, call, *args, **options):
        """Seconds and answer of one call."""
        start = time.perf_counter()
        answer = call(*args, **options)
        return time.perf_counter() - start, answer

    def load(self):
        """Migrate the large customer in batches of 500, then create all small ones from four threads."""
        rates, batches, visible, wall = [], [], [], 0
        for first in range(0, self.big.size, 20_000):
            end = min(first + 20_000, self.big.size)
            start = time.perf_counter()
            for at in range(first, end, 500):
                batches.append(self.clock(self.write, self.big, range(at, min(at + 500, end)))[0])
            rates.append((end - first) / (time.perf_counter() - start))
            wall += time.perf_counter() - start
            body = {"rank_by": ("vector", "ANN", self.big.vectors[end - 1].tolist()), "limit": 1}
            took, answer = self.clock(self.space(self.big).query, **body)
            visible.append((took, answer.rows[0].id == self.big.key(end - 1)))
        start = time.perf_counter()
        while self.metric("reef_worker_jobs_waiting") + self.metric("reef_worker_jobs_running"):
            time.sleep(0.5)
            if time.perf_counter() - start > 600:
                break
        settled = time.perf_counter() - start
        with ThreadPoolExecutor(4) as pool:
            start = time.perf_counter()
            create = [
                t for t, _ in pool.map(lambda c: self.clock(self.write, c, range(c.size)), self.small)
            ]
            tenants = time.perf_counter() - start
        self.result["load"] = {
            "big_docs_per_s": round(self.big.size / wall),
            "docs_per_s_by_20k": [round(r) for r in rates],
            "batch_500": summary(batches),
            "last_batch_doc_found_first": [ok for _, ok in visible],
            "first_query_after_batch_ms": [round(t * 1000) for t, _ in visible],
            "background_index_after_load_s": round(settled, 1),
            "create_tenants_per_s": round(len(self.small) / tenants, 1),
            "create_tenant": summary(create),
        }

    def probe(self, customer, kind, count, server_side=False):
        """Hybrid searches of one filter kind with client-side fusion, or fused by the server."""
        times, plans, rows = [], {}, 0
        for _ in range(count):
            vector, text, filters, _ = customer.search(kind)
            body = hybrid_body(vector, text, filters, server_side)
            start = time.perf_counter()
            raw = self.space(customer).with_raw_response.multi_query(**body)
            answer = raw.parse()
            rows += len(answer.results[0].rows) if server_side else len(fuse(answer))
            times.append(time.perf_counter() - start)
            plan = raw.headers.get("x-reef-plan")
            plans[plan] = plans.get(plan, 0) + 1
        return summary(times) | {"plans": plans, "mean_rows": rows / count}

    def search(self):
        """Warm hybrid, vector and text searches, and recall against an exact scan in NumPy."""
        out = self.result["search"] = {}
        for kind in ("none", "project", "user", "rich"):
            out[f"hybrid_{kind}"] = self.probe(self.big, kind, self.args.searches)
            times, recalls, texts, leaks = [], [], [], 0
            for _ in range(self.args.searches):
                vector, text, filters, mask = self.big.search(kind)
                options = {"limit": 10, "include_attributes": ["ref_id"]} | (
                    {"filters": filters} if filters else {}
                )
                took, answer = self.clock(
                    self.space(self.big).query, rank_by=("vector", "ANN", vector.tolist()), **options
                )
                truth, found = self.big.nearest(vector, mask), {r.id for r in answer.rows}
                recalls.append(len(truth & found) / len(truth))
                leaks += sum(not mask[int(r.ref_id[4:])] for r in answer.rows)
                times.append(took)
                texts.append(
                    self.clock(self.space(self.big).query, rank_by=("text", "BM25", text), **options)[0]
                )
            worst = {"recall_at_10": round(float(np.mean(recalls)), 4), "recall_worst": min(recalls)}
            out[f"vector_{kind}"] = summary(times) | worst | {"rows_outside_filter": leaks}
            out[f"bm25_{kind}"] = summary(texts)
        out["hybrid_rrf_project"] = self.probe(self.big, "project", self.args.searches, True)
        took, recall = self.clock(self.space(self.big).recall, num=20, top_k=10)
        out["recall_endpoint"] = {"seconds": round(took, 2), "avg_recall": recall.avg_recall}

    def edit(self):
        """Add, find, correct and forget single memories; each step is checked by the next search."""
        for label, customer in (("big", self.big), ("small", self.small[0])):
            space, times, stale = (
                self.space(customer),
                {k: [] for k in ("insert", "update", "delete", "find")},
                0,
            )
            for n in range(100):
                row = customer.row(n % customer.size) | {
                    "id": str(uuid.uuid4()),
                    "text": f"fresh{n}x memory",
                    "user_id": "fresh",
                }
                took, _ = self.clock(
                    space.write, upsert_rows=[row], distance_metric="cosine_distance", schema=SCHEMA
                )
                times["insert"].append(took)
                body = {"rank_by": ("text", "BM25", f"fresh{n}x"), "limit": 1}
                took, answer = self.clock(space.query, **body)
                times["find"].append(took)
                stale += [r.id for r in answer.rows] != [row["id"]]
                patch = {"id": row["id"], "text": f"corrected{n}x memory", "agent_id": "fixed"}
                times["update"].append(self.clock(space.write, patch_rows=[patch])[0])
                stale += len(space.query(**body).rows) != 0
                stale += len(space.query(rank_by=("text", "BM25", f"corrected{n}x"), limit=1).rows) != 1
                times["delete"].append(self.clock(space.write, deletes=[row["id"]])[0])
                near = space.query(
                    rank_by=("vector", "ANN", row["vector"]), filters=("user_id", "Eq", "fresh"), limit=1
                )
                stale += len(near.rows) != 0
            self.result[f"edit_{label}"] = {k: summary(v) for k, v in times.items()} | {
                "stale_reads": stale
            }

    def mixed(self):
        """Hybrid searches from a growing number of clients while two clients add memories."""
        for clients in map(int, self.args.clients.split(",")):
            stop, times, writes, errors = threading.Event(), [], [], {}
            refused = self.metric("reef_queries_rejected_total")

            def guarded(call, sink, errors=errors, stop=stop):
                while not stop.is_set():
                    try:
                        sink.append(self.clock(call)[0])
                    except turbopuffer.APIError as error:
                        name = str(getattr(error, "status_code", type(error).__name__))
                        errors[name] = errors.get(name, 0) + 1

            def ask():
                rng = np.random.default_rng()
                many = rng.random() >= self.args.big_share
                customer = self.small[int(rng.integers(len(self.small)))] if many else self.big
                self.space(customer).multi_query(**hybrid_body(*customer.search("user")[:3]))

            def add():
                customer = self.small[int(np.random.default_rng().integers(len(self.small)))]
                row = customer.row(0) | {"id": str(uuid.uuid4()), "user_id": "mixed"}
                self.space(customer).write(
                    upsert_rows=[row], distance_metric="cosine_distance", schema=SCHEMA
                )

            jobs = [(ask, times)] * clients + [(add, writes)] * 2
            threads = [threading.Thread(target=guarded, args=job) for job in jobs]
            start = time.perf_counter()
            for thread in threads:
                thread.start()
            time.sleep(self.args.seconds)
            stop.set()
            for thread in threads:
                thread.join()
            wall = time.perf_counter() - start
            self.result[f"mixed_{clients}"] = {
                "queries": summary(times) | {"per_s": round(len(times) / wall, 1)},
                "writes": summary(writes) | {"per_s": round(len(writes) / wall, 1)},
                "errors_after_sdk_retries": errors,
                "refused_429_by_server": self.metric("reef_queries_rejected_total") - refused,
            }

    def tenants(self):
        """List every customer, then search random small ones."""
        took, names = self.clock(
            lambda: [n.id for n in self.client.namespaces(prefix=self.args.prefix + "-c")]
        )
        picks = np.random.default_rng(self.args.seed).integers(0, len(self.small), 200)
        times = [self.probe(self.small[p], "user", 1)["p50_ms"] / 1000 for p in picks]
        meta = [self.clock(self.space(self.small[p]).metadata)[0] for p in picks[:50]]
        self.result["tenants_warm"] = {
            "listed": len(names),
            "list_s": round(took, 3),
            "hybrid": summary(times),
            "metadata": summary(meta),
        }

    def cold(self):
        """First searches after a restart of the server."""
        first = [self.probe(self.big, "project", 1)["max_ms"] for _ in range(5)]
        times = [self.probe(c, "user", 1)["p50_ms"] / 1000 for c in self.small[:200]]
        self.result["cold"] = {"big_first_five_ms": first, "small_first_query": summary(times)}

    def keys(self):
        """One customer's key among all grants of --access-file, then a key that comes and goes there."""
        path = Path(self.args.access_file)
        grants = json.loads(path.read_text())
        owner, new = grants[-1], {"key": f"new-{uuid.uuid4()}", "permissions": ["read", "write"]}
        space = f"{owner['prefix']}keys" if "prefix" in owner else owner["names"][0]
        body = {"rank_by": ("id", "asc"), "limit": 1}

        def handle(key):
            client = turbopuffer.Turbopuffer(api_key=key, base_url=self.args.url, max_retries=0)
            return client.namespace(space)

        def until(answers):
            """Seconds until the new key is accepted, or refused, or None after 15 s."""
            start = time.perf_counter()
            while time.perf_counter() - start < 15:
                try:
                    handle(new["key"]).query(**body)
                    seen = True
                except turbopuffer.AuthenticationError:
                    seen = False
                if seen == answers:
                    return round(time.perf_counter() - start, 2)
                time.sleep(0.05)
            return None

        def put(entries):
            path.with_suffix(".new").write_text(json.dumps(entries))
            path.with_suffix(".new").replace(path)

        handle(owner["key"]).write(upsert_rows=[{"id": 1}])
        one = handle(owner["key"])
        times = [self.clock(one.query, **body)[0] for _ in range(300)]
        put([*grants, new | {"names": [space]}])
        added = until(True)
        put(grants)
        self.result["keys"] = {
            "grants": len(grants),
            "search": summary(times),
            "new_key_works_after_s": added,
            "removed_key_stops_after_s": until(False),
        }

    def forget(self):
        """Erase one user of the large customer and close half of the small customers."""
        space, users = self.space(self.big), [int(u) for u in np.unique(self.big.user)[-10:]]
        erased = [self.clock(space.write, delete_by_filter=("user_id", "Eq", f"u{u}")) for u in users]
        gone = [self.clock(self.space(c).delete_all)[0] for c in self.small[::2]]
        rows = [answer.rows_affected for _, answer in erased]
        expected = [int((self.big.user == u).sum()) for u in users]
        self.result["forget"] = {
            "delete_by_filter": summary([t for t, _ in erased]) | {"rows": rows, "expected": expected},
            "delete_tenant": summary(gone),
        }

    def cleanup(self):
        """Delete every namespace of the run."""
        start = time.perf_counter()
        for name in [n.id for n in self.client.namespaces(prefix=self.args.prefix + "-")]:
            self.client.namespace(name).delete_all()
        self.result["cleanup_s"] = round(time.perf_counter() - start, 1)


def main():
    """Run the chosen phases and print the result."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--dims", type=int, default=512)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--clients", default="1,8,32", help="numbers of clients in the mixed phase")
    parser.add_argument("--seconds", type=float, default=20, help="length of each mixed run")
    parser.add_argument(
        "--big-share", type=float, default=0.5, help="share of the mixed searches on the large customer"
    )
    parser.add_argument("--prefix", default="mem0")
    parser.add_argument("--searches", type=int, default=60, help="searches per kind")
    parser.add_argument("--phases", default="load,search,edit,mixed,tenants,forget,cleanup")
    parser.add_argument("--access-file", help="REEF_ACCESS_FILE of the server, for the phase keys")
    args = parser.parse_args()
    run = Run(args)
    try:
        for phase in args.phases.split(","):
            getattr(run, phase)()
    finally:
        print(json.dumps(run.result, indent=1))


if __name__ == "__main__":
    main()
