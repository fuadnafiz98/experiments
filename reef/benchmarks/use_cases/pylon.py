"""Replay of the Pylon customer story: one namespace per B2B support customer.

The story is https://turbopuffer.com/customers/pylon. Each tenant holds issues, knowledge-base
articles and feature requests, cut into chunks with an embedding. The phases mimic the features it
names: an agent that searches with strict tenant isolation, knowledge gap detection, clustering of
feature requests, periodic reindexing of all data, embedding upgrades, and the planned full-text
and multi-query searches. All data is synthetic and follows from the seed.

Run every phase, restart the server, then measure the cold queries on the same data:

    python benchmarks/use_cases/pylon.py --url http://127.0.0.1:8787 --key KEY
    python benchmarks/use_cases/pylon.py --url http://127.0.0.1:8787 --key KEY --phases cold

``--scale 1`` is 600 tenants and about 48,000 documents of 384 dimensions.
"""

import argparse
import contextlib
import fcntl
import json
import sys
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import httpx
import numpy as np
import turbopuffer

DIMS = 384
TOPICS = 48
WORDS = [
    a + b + c
    for a in ("bil", "ser", "tok", "web", "log", "syn")
    for b in ("a", "e", "i", "o", "u")
    for c in ("ling", "ver", "ken", "hook", "gin", "cing", "port", "dex", "tra", "mon")
]
CREATED = 1_760_000_000
SCHEMA = {name: "string" for name in ("object_type", "channel", "state", "account", "content_hash")} | {
    "id": "uuid",
    "vector": {"type": f"[{DIMS}]f32", "ann": True},
    "title": {"type": "string", "full_text_search": True, "filterable": False},
    "body": {
        "type": "string",
        "full_text_search": {"language": "english", "stemming": True},
        "filterable": False,
    },
    "source_id": "uuid",
    "tags": "[]string",
    "created_at": "datetime",
    "sync_version": "uint",
}


class Corpus:
    """Deterministic tenants, each a dict of columns that can be generated on its own."""

    def __init__(self, scale, seed):
        rng = np.random.default_rng(seed)
        self.seed, self.count = seed, max(20, int(600 * scale))
        weight = 1 / np.arange(1, self.count + 1) ** 0.9
        self.sizes = np.maximum(12, weight / weight.sum() * 48_000 * scale).astype(int)
        self.centers = rng.normal(size=(TOPICS, DIMS)).astype(np.float32)

    def name(self, tenant, version=1):
        """Return the namespace of a tenant for one embedding version."""
        return f"pylon-org{tenant:05d}-v{version}"

    def vectors(self, rng, topics):
        """Return unit vectors scattered around the centers of the topics."""
        raw = self.centers[topics] + rng.normal(scale=0.9, size=(len(topics), DIMS)).astype(np.float32)
        return raw / np.linalg.norm(raw, axis=1, keepdims=True)

    def text(self, rng, topic, words):
        """Return text whose words mostly belong to the topic."""
        own = rng.integers(0, 12, words) + topic * 6
        picks = np.where(rng.random(words) < 0.6, own, rng.integers(0, len(WORDS), words))
        return " ".join(WORDS[i % len(WORDS)] for i in picks)

    def tenant(self, tenant):
        """Return all documents of a tenant as write columns."""
        rng, n = np.random.default_rng([self.seed, tenant]), int(self.sizes[tenant])
        topics = rng.integers(0, TOPICS, n)
        kinds = rng.choice(["issue", "article", "feature_request"], n, p=[0.8, 0.12, 0.08])
        body = [self.text(rng, t, int(rng.integers(40, 120))) for t in topics]
        return {
            "id": [str(uuid.UUID(int=(tenant << 64) + i)) for i in range(n)],
            "vector": self.vectors(rng, topics),
            "title": [self.text(rng, t, 7) for t in topics],
            "body": body,
            "object_type": kinds.tolist(),
            "source_id": [str(uuid.UUID(int=(tenant << 64) + (1 << 60) + i // 3)) for i in range(n)],
            "channel": rng.choice(["slack", "email", "chat", "teams"], n).tolist(),
            "state": rng.choice(["new", "waiting", "closed"], n, p=[0.05, 0.15, 0.8]).tolist(),
            "account": [f"account-{i}" for i in rng.integers(0, 40, n)],
            "tags": [[f"tag{j}" for j in rng.integers(0, 20, 2)] for _ in range(n)],
            "created_at": [
                time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(CREATED + int(s)))
                for s in rng.integers(0, 10_000_000, n)
            ],
            "content_hash": [uuid.uuid5(uuid.NAMESPACE_URL, b).hex for b in body],
            "sync_version": [1] * n,
        }


def spread(samples, digits=1):
    """Return count, p50, p90, p95, p99 and maximum of times in seconds, as milliseconds."""
    if not samples:
        return {"count": 0}
    ms = np.array(samples) * 1000
    marks = {f"p{p}": round(float(np.percentile(ms, p)), digits) for p in (50, 90, 95, 99)}
    return {"count": len(ms), **marks, "max": round(float(ms.max()), digits)}


def clock(call, *args, **options):
    """Return the seconds a call took and its answer."""
    started = time.perf_counter()
    answer = call(*args, **options)
    return time.perf_counter() - started, answer


class Replay:
    """Runs the phases against one server."""

    def __init__(self, options):
        self.o, self.corpus = options, Corpus(options.scale, options.seed)
        self.client = turbopuffer.Turbopuffer(api_key=options.key, base_url=options.url, timeout=120)
        self.strict = self.client.with_options(max_retries=0)
        self.http = httpx.Client(
            base_url=options.url,
            headers={"authorization": f"Bearer {options.key}"},
            timeout=120,
            trust_env=False,
        )
        self.rng = np.random.default_rng(options.seed + 1)
        self.lock, self.held = open(options.lock, "a") if options.lock else None, 0
        self.tenants = [self.corpus.tenant(t) for t in range(self.corpus.count)]

    @contextlib.contextmanager
    def timed(self):
        """Hold the optional lock file, over several sections but for about a minute at most."""
        if self.lock and not self.held:
            fcntl.flock(self.lock, fcntl.LOCK_EX)
            self.held = time.monotonic()
        yield
        if self.held and time.monotonic() - self.held > 55:
            self.release()

    def release(self):
        """Give the lock file to the next program."""
        if self.held:
            fcntl.flock(self.lock, fcntl.LOCK_UN)
            self.held = 0

    def pick(self):
        """Return a tenant, the large ones more often, as only some tenants are active at a time."""
        return int(self.rng.choice(self.corpus.count, p=self.corpus.sizes / self.corpus.sizes.sum()))

    def question(self, tenant, kind="agent"):
        """Return the request body of one search of a tenant."""
        topic = self.rng.integers(0, TOPICS, 1)
        vector = self.corpus.vectors(self.rng, topic)[0].tolist()
        words = self.corpus.text(self.rng, int(topic[0]), 5)
        found = {"limit": 20, "include_attributes": ["title", "source_id", "object_type"]}
        docs = {"filters": ("object_type", "In", ["issue", "article"])}
        ann, text = (
            {"rank_by": ("vector", "ANN", vector), **found},
            {"rank_by": ("body", "BM25", words), **found},
        )
        return {
            "agent": {**ann, **docs},
            "ann": ann,
            "bm25": {**text, **docs},
            "bm25_prefix": {**text, "rank_by": ("title", "BM25", words[:-3], {"last_as_prefix": True})},
            "phrase": {
                **text,
                "filters": ("body", "ContainsTokenSequence", " ".join(words.split()[:2])),
            },
            "hybrid": {
                "queries": [{**ann, **docs}, {**text, **docs}],
                "rerank_by": ("RRF",),
                "limit": 20,
            },
            "newest": {
                "rank_by": ("created_at", "desc"),
                "filters": ("state", "NotEq", "closed"),
                **found,
            },
            "facets": {"aggregate_by": {"n": ("Count",)}, "group_by": ["state", "channel"]},
        }[kind]

    def ns(self, tenant, version=1, client=None):
        """Return the SDK resource of a tenant's namespace."""
        return (client or self.client).namespace(self.corpus.name(tenant, version))

    def ask(self, tenant, body, client=None):
        """Send one search, return its seconds and the raw response."""
        ns = self.ns(tenant, client=client).with_raw_response
        return clock(ns.multi_query if "queries" in body else ns.query, **body)

    def write(self, tenant, columns, version=1, size=500, **extra):
        """Upsert columns in batches."""
        ns, affected = self.ns(tenant, version), 0
        for start in range(0, len(columns["id"]), size):
            batch = {k: v[start : start + size] for k, v in columns.items()}
            affected += ns.write(
                upsert_columns=batch, distance_metric="cosine_distance", **extra
            ).rows_affected
        return affected

    def bulk(self, job, tenants, rows=6_000):
        """Run a write job for each tenant from four threads, in timed sections of a bounded size."""
        affected, seconds, sizes = 0, 0.0, self.corpus.sizes[list(tenants)]
        part = np.cumsum(sizes) // rows
        for group in (np.array(tenants)[part == p].tolist() for p in np.unique(part)):
            with self.timed(), ThreadPoolExecutor(4) as pool:
                took, done = clock(lambda group=group, pool=pool: sum(pool.map(job, group)))
            seconds, affected = seconds + took, affected + done
        return {
            "documents": int(sizes.sum()),
            "rows_affected": int(affected),
            "seconds": round(seconds, 1),
            "documents_per_second": round(sizes.sum() / seconds),
        }

    def phase_load(self):
        """Backfill all tenants."""
        return self.bulk(
            lambda t: self.write(t, self.tenants[t], schema=SCHEMA), range(self.corpus.count)
        )

    def phase_fresh(self):
        """Write one new issue and search for it at once."""
        writes, visible, missed = [], [], 0
        with self.timed():
            for i in range(100):
                tenant, new = self.pick(), str(uuid.UUID(int=(1 << 100) + i))
                vector = self.corpus.vectors(self.rng, [i % TOPICS])[0].tolist()
                row = {k: v[0] for k, v in self.tenants[tenant].items()} | {"id": new, "vector": vector}
                ns = self.ns(tenant)
                writes.append(clock(ns.write, upsert_rows=[row], distance_metric="cosine_distance")[0])
                took, answer = clock(ns.query, rank_by=("vector", "ANN", vector), limit=1)
                visible.append(writes[-1] + took)
                missed += [r.id for r in answer.rows] != [new]
                ns.write(deletes=[new])
        return {"write_ms": spread(writes), "write_then_found_ms": spread(visible), "not_found": missed}

    def phase_warm(self):
        """Measure each search shape for tenants of the active set, one request at a time."""
        out = {}
        for kind in ("agent", "ann", "bm25", "bm25_prefix", "phrase", "hybrid", "newest", "facets"):
            work = [(t := self.pick(), self.question(t, kind)) for _ in range(240)]
            with self.timed():
                answers = [self.ask(*w) for w in work][40:]
            plans = Counter(raw.headers.get("x-reef-plan") for _, raw in answers)
            out[kind] = {**spread([s for s, _ in answers]), "plans": dict(plans)}
        return out

    def phase_cold(self):
        """Query each tenant once, for use after a restart, half of them after a warm hint."""
        work = [(int(t), self.question(int(t))) for t in self.rng.permutation(self.corpus.count)[:300]]
        plain, hinted = work[: len(work) // 2], work[len(work) // 2 :]
        with self.timed():
            largest = self.ask(0, self.question(0))[0]
            first, second = ([self.ask(*w)[0] for w in plain] for _ in range(2))
            for tenant, _ in hinted:
                self.ns(tenant).hint_cache_warm()
            time.sleep(2)
            after = [self.ask(*w)[0] for w in hinted]
        return {
            "largest_tenant_first_ms": round(largest * 1000, 1),
            "first_query_ms": spread(first),
            "second_query_ms": spread(second),
            "first_query_after_hint_ms": spread(after),
        }

    def phase_recall(self):
        """Compare the agent search with an exact scan made here."""
        scores, foreign = [], 0
        for _ in range(100):
            tenant = self.pick()
            data, body = self.tenants[tenant], self.question(tenant) | {"limit": 10}
            allowed = [i for i, kind in enumerate(data["object_type"]) if kind != "feature_request"]
            order = np.argsort(-(data["vector"][allowed] @ np.array(body["rank_by"][2])), kind="stable")[
                :10
            ]
            rows = self.ask(tenant, body)[1].parse().rows
            scores.append(
                len({r.id for r in rows} & {data["id"][allowed[i]] for i in order}) / max(1, len(order))
            )
            foreign += sum(uuid.UUID(r.id).int >> 64 != tenant for r in rows)
        return {
            "recall_at_10": round(float(np.mean(scores)), 4),
            "worst": min(scores),
            "rows_of_other_tenants": foreign,
            "recall_endpoint": self.ns(0).recall(num=10, top_k=10).avg_recall,
        }

    def phase_load_mix(self):
        """Search from several clients, without and with a writer beside them, and once without SDK retries."""
        out, low = {}, self.corpus.count // 2
        cases = [(n, w, self.client) for n in (1, 4, 8, 16, 32) for w in (False, True)] + [
            (32, True, self.strict)
        ]
        for clients, writing, client in cases:
            work = [(t := self.pick(), self.question(t)) for _ in range(max(100, clients * 40))]
            times, refused, written, stop = [], Counter(), [], threading.Event()

            def one(item, client=client, times=times, refused=refused):
                try:
                    times.append(self.ask(*item, client)[0])
                except turbopuffer.APIError as error:
                    refused[str(getattr(error, "status_code", type(error).__name__))] += 1

            def writer(stop=stop, written=written):
                while not stop.is_set():
                    tenant = low + len(written) % (self.corpus.count - low)
                    columns = {k: v[:50] for k, v in self.tenants[tenant].items()}
                    written.append(clock(self.write, tenant, columns)[0])

            with self.timed(), ThreadPoolExecutor(clients + 1) as pool:
                background = pool.submit(writer if writing else dict)
                seconds = clock(lambda pool=pool, work=work: list(pool.map(one, work)))[0]
                stop.set()
                background.result()
            suffix = ("_writer" if writing else "") + ("_no_retries" if client is self.strict else "")
            out[f"{clients}_clients{suffix}"] = {
                "answers_per_second": round(len(times) / seconds, 1),
                **spread(times),
                "refused": dict(refused),
                "write_ms": spread(written),
            }
        return out

    def export(self, ns, kinds):
        """Read the vectors of some kinds of documents page by page in the order of the ids."""
        rows, chosen = [], ("object_type", "In", kinds)
        while not len(rows) % 1000:
            after = ("And", [chosen, ("id", "Gt", rows[-1].id)]) if rows else chosen
            page = ns.query(
                rank_by=("id", "asc"),
                limit=1000,
                filters=after,
                vector_encoding="base64",
                include_attributes=["vector", "object_type"],
            ).rows
            rows += page
            if not page:
                break
        return rows

    def phase_insights(self):
        """Find issues without a near article, and neighbours of feature requests, for the largest tenant."""
        ns = self.ns(0)

        def neighbours(rows, kind, method, limit, size):
            queries = [
                {
                    "rank_by": ("vector", method, r.vector),
                    "limit": limit,
                    "filters": ("object_type", "Eq", kind),
                }
                for r in rows
            ]
            return [
                r.rows
                for i in range(0, len(rows), size)
                for r in ns.multi_query(queries=queries[i : i + size]).results
            ]

        with self.timed():
            exported, rows = clock(self.export, ns, ["issue", "feature_request"])
            issues = [r for r in rows if r.object_type == "issue"][:1600]
            wanted = [r for r in rows if r.object_type != "issue"][:480]
            gap_time, near = clock(neighbours, issues, "article", "ANN", 1, 16)
            link_time, links = clock(neighbours, wanted, "feature_request", "kNN", 20, 8)
        return {
            "exported_vectors": len(rows),
            "export_seconds": round(exported, 2),
            "issues_checked": len(issues),
            "gaps": sum(r[0].model_extra["$dist"] > 0.5 for r in near),
            "links": sum(map(len, links)),
            "gap_searches_per_second": round(len(issues) / gap_time, 1),
            "cluster_searches_per_second": round(len(wanted) / link_time, 1),
        }

    def phase_reindex(self):
        """Repeat the periodic reindex of a third of the tenants, in full, then only where content changed."""
        tenants, stale = range(0, self.corpus.count, 3), []

        def full(tenant):
            data = self.tenants[tenant]
            return self.write(tenant, data | {"sync_version": [2] * len(data["id"])})

        def changed(tenant):
            condition = ("content_hash", "NotEq", {"$ref_new": "content_hash"})
            return self.write(tenant, self.tenants[tenant], upsert_condition=condition)

        def sweep(tenant):
            stale.append(clock(self.ns(tenant).write, delete_by_filter=("sync_version", "Lt", 2))[0])
            return 0

        out = {"full": self.bulk(full, tenants), "unchanged_skipped": self.bulk(changed, tenants)}
        self.bulk(sweep, tenants)
        return out | {"delete_stale_ms": spread(stale)}

    def phase_upgrade(self):
        """Move tenants to a new embedding in new namespaces, then delete these again."""
        tenants, half = range(1, self.corpus.count, 6), DIMS // 2
        schema = SCHEMA | {"vector": {"type": f"[{half}]f16", "ann": True}}

        def move(tenant):
            data = self.tenants[tenant]
            return self.write(tenant, data | {"vector": data["vector"][:, :half]}, 2, schema=schema)

        moved = self.bulk(move, tenants)
        with self.timed():
            deletes = [clock(self.ns(tenant, 2).delete_all)[0] for tenant in tenants]
        return {"move": moved, "delete_namespace_ms": spread(deletes)}

    def phase_features(self):
        """Try the remaining requests that the story or its plans need."""
        ns, probe, words = self.ns(5), self.client.namespace("pylon-probe"), "bilaling server"
        vector, bm25 = self.tenants[5]["vector"][0].tolist(), ("body", "BM25", words)
        by_text = {"rank_by": bm25, "limit": 50, "include_attributes": ["body"]}
        tries = {
            "list_by_prefix": lambda: sum(
                1 for _ in self.client.namespaces(prefix="pylon-org", page_size=1000)
            ),
            "metadata": lambda: ns.metadata().approx_row_count,
            "branch": lambda: probe.write(branch_from_namespace=self.corpus.name(5)).status,
            "patch_by_filter": lambda: (
                probe.write(
                    patch_by_filter={"filters": ("state", "Eq", "waiting"), "patch": {"state": "closed"}}
                ).rows_affected
            ),
            "delete_by_filter": lambda: (
                probe.write(delete_by_filter=("account", "Eq", "account-1")).rows_affected
            ),
            "new_vector_column": lambda: (
                probe.write(schema={"vector_v2": {"type": "[64]f32", "ann": True}}).status
            ),
            "delete_probe": lambda: probe.delete_all().status,
            "scores_of_both_searches": lambda: [
                len(r.rows)
                for r in ns.multi_query(
                    queries=[
                        {
                            "rank_by": ("vector", "ANN", vector),
                            "limit": 50,
                            "compute_attributes": {"bm25": bm25},
                        },
                        {
                            **by_text,
                            "compute_attributes": {"distance": ("vector", "VectorDist", vector)},
                        },
                    ]
                ).results
            ],
            "model_rerank": lambda: len(
                ns.query(
                    **by_text,
                    rerank_by={"model": "zeroentropy/zerank-2", "attribute": "body", "query": words},
                ).rows
            ),
            "field_weights": lambda: len(
                ns.query(
                    limit=10, rank_by=("Sum", [("Product", 3, ("title", "BM25", words)), bm25])
                ).rows
            ),
            "best_chunk_per_source": lambda: len(
                ns.query(
                    rank_by=("vector", "ANN", vector),
                    limit={"total": 10, "per": {"attributes": ["source_id"], "limit": 1}},
                ).rows
            ),
        }
        out = {}
        for name, call in tries.items():
            try:
                seconds, detail = clock(call)
                out[name] = {"ok": True, "detail": detail, "ms": round(seconds * 1000, 1)}
            except turbopuffer.APIError as error:
                out[name] = {"ok": False, "detail": str(error)}
        return out

    def phase_idle(self):
        """Create many tiny tenants to show the cost of a namespace that nobody queries."""
        count, before = int(5_000 * self.o.scale), self.gauges()["reef_database_bytes"]
        rows = {k: v[:3] for k, v in self.tenants[0].items()}
        names = [f"pylon-idle{i:05d}" for i in range(count)]

        def create(name):
            self.client.namespace(name).write(
                upsert_columns=rows, schema=SCHEMA, distance_metric="cosine_distance"
            )

        with self.timed(), ThreadPoolExecutor(4) as pool:
            created = clock(lambda: list(pool.map(create, names)))[0]
            listing, listed = clock(
                lambda: sum(1 for _ in self.client.namespaces(prefix="pylon-idle", page_size=1000))
            )
            times = [self.ask(t := self.pick(), self.question(t))[0] for _ in range(200)]
        return {
            "namespaces": count,
            "created_per_second": round(count / created, 1),
            "listed": listed,
            "list_seconds": round(listing, 2),
            "agent_ms_beside_them": spread(times),
            "bytes_per_namespace": round((self.gauges()["reef_database_bytes"] - before) / count),
        }

    def gauges(self):
        """Return the size and memory figures of the server that /metrics shows."""
        lines = [
            line.split()
            for line in self.http.get("/metrics").text.splitlines()
            if not line.startswith("#")
        ]
        return {k: float(v) for k, v in lines if k.endswith("_bytes") or k.endswith("jobs_waiting")}


def main():
    """Run the chosen phases and print one JSON object."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--lock", help="file to lock while a timed section runs")
    parser.add_argument(
        "--phases", default="load,fresh,warm,recall,load_mix,insights,reindex,upgrade,features,idle"
    )
    options = parser.parse_args()
    replay, result = Replay(options), {"scale": options.scale, "seed": options.seed, "dims": DIMS}
    result |= {
        "tenants": replay.corpus.count,
        "documents": int(replay.corpus.sizes.sum()),
        "largest_tenant": int(replay.corpus.sizes.max()),
    }
    for phase in options.phases.split(","):
        result[phase] = getattr(replay, f"phase_{phase}")()
        result[phase]["server"] = replay.gauges()
        print(phase, time.strftime("%H:%M:%S"), json.dumps(result[phase]), file=sys.stderr, flush=True)
    replay.release()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
