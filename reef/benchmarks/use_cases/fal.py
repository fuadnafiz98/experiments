"""Replay of the fal customer story: search over generated images, videos and 3D models.

The story is https://turbopuffer.com/customers/fal. Every account has a namespace of its own. An
asset has an embedding, a prompt, a caption and metadata, and must be found as soon as it is saved.
Searches are hybrid and carry inclusion lists of up to thousands of asset ids. The video part (one
centroid of the frame vectors per clip, captions with time ranges) and the plans of the story
(search over an organization, new embedding versions) are replayed too. All data is synthetic and
follows from the seed. Run the phases, restart the server, then measure the cold queries:

    python benchmarks/use_cases/fal.py --url http://127.0.0.1:8787 --key KEY
    python benchmarks/use_cases/fal.py --url http://127.0.0.1:8787 --key KEY --phases cold

``--scale 1`` is 400 accounts and about 40,000 assets of 768 dimensions, 20,000 of them in one.
"""

import argparse
import contextlib
import fcntl
import json
import multiprocessing
import sys
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import httpx
import numpy as np
import turbopuffer

DIMS = 768
TOPICS = 64
WORDS = [
    a + b + c
    for a in ("neo", "cin", "sur", "vol", "pas", "hyp")
    for b in ("a", "e", "i", "o", "u")
    for c in ("lit", "mist", "dragon", "city", "face", "robot", "wave", "tone", "cat", "ship")
]
FTS = {
    "type": "string",
    "full_text_search": {"language": "english", "stemming": True},
    "filterable": False,
}
SCHEMA = {
    "id": "uuid",
    "vector": {"type": f"[{DIMS}]f32", "ann": True},
    "prompt": FTS,
    "caption": FTS,
    "media_type": "string",
    "category": "string",
    "model": "string",
    "tags": "[]string",
    "creator": "uuid",
    "url": {"type": "string", "filterable": False},
    "created_at": "datetime",
    "embedding_version": "uint",
}
LISTS = (100, 1_000, 2_000, 5_000, 10_000)


class Corpus:
    """Deterministic accounts, each a dict of write columns."""

    def __init__(self, scale, seed):
        rng = np.random.default_rng(seed)
        self.seed, self.count = seed, max(12, int(400 * scale))
        weight = 1 / np.arange(1, self.count) ** 0.8
        rest = np.maximum(5, weight / weight.sum() * 20_000 * scale).astype(int)
        self.sizes = np.concatenate([[int(20_000 * scale)], rest])
        self.centers = rng.normal(size=(TOPICS, DIMS)).astype(np.float32)

    def vectors(self, rng, topics, noise=1.0):
        """Return unit vectors scattered around the centers of the topics."""
        raw = self.centers[topics] + rng.normal(scale=noise, size=(len(topics), DIMS)).astype(np.float32)
        return raw / np.linalg.norm(raw, axis=1, keepdims=True)

    def text(self, rng, topic, words):
        """Return text whose words mostly belong to the topic."""
        own = rng.integers(0, 12, words) + topic * 5
        picks = np.where(rng.random(words) < 0.6, own, rng.integers(0, len(WORDS), words))
        return " ".join(WORDS[i % len(WORDS)] for i in picks)

    def caption(self, rng, topic, video):
        """Return a scene description, for a video with time-ranged events."""
        scene = self.text(rng, topic, 25)
        events = (
            [f"[{i * 4}s-{i * 4 + 4}s] {self.text(rng, topic, 12)}." for i in range(6)] if video else []
        )
        return " ".join([scene + ".", *events])

    def account(self, number):
        """Return all assets of an account and the topic of each."""
        rng, n = np.random.default_rng([self.seed, number]), int(self.sizes[number])
        topics = rng.integers(0, TOPICS, n)
        media = rng.choice(["image", "video", "3d"], n, p=[0.8, 0.17, 0.03])
        vectors = self.vectors(rng, topics)
        for i in np.flatnonzero(media == "video"):
            centroid = self.vectors(rng, np.full(8, topics[i]), 1.5).mean(axis=0) + vectors[i] * 0.5
            vectors[i] = centroid / np.linalg.norm(centroid)
        ids = [str(uuid.UUID(int=(number << 80) + int(x))) for x in rng.permutation(n)]
        return {
            "id": ids,
            "vector": vectors,
            "prompt": [self.text(rng, t, int(rng.integers(8, 60))) for t in topics],
            "caption": [self.caption(rng, t, m == "video") for t, m in zip(topics, media)],
            "media_type": media.tolist(),
            "category": [f"category-{t % 16}" for t in topics],
            "model": [f"studio/model-{i}" for i in rng.zipf(1.4, n) % 1000],
            "tags": [[f"tag-{j}" for j in rng.integers(0, 200, 3)] for _ in range(n)],
            "creator": [str(uuid.UUID(int=(1 << 90) + int(i))) for i in rng.integers(0, 8, n)],
            "url": [f"https://media.example/{i}" for i in ids],
            "created_at": [
                f"2026-{m:02}-{d:02}T{h:02}:00:00Z"
                for m, d, h in zip(
                    rng.integers(1, 12, n), rng.integers(1, 28, n), rng.integers(0, 24, n)
                )
            ],
            "embedding_version": [1] * n,
        }, topics


def spread(samples):
    """Return count, p50, p95, p99 and maximum of times in seconds, as milliseconds."""
    ms = np.array(samples or [0]) * 1000
    marks = {f"p{p}": round(float(np.percentile(ms, p)), 1) for p in (50, 95, 99)}
    return {"count": len(samples), **marks, "max": round(float(ms.max()), 1)}


def clock(call, *args, **options):
    """Return the seconds a call took and its answer."""
    started = time.perf_counter()
    answer = call(*args, **options)
    return time.perf_counter() - started, answer


def hybrid(vector, words, filters=None, limit=20):
    """Return the hybrid search of the story: vectors, and BM25 over prompt and caption, fused."""
    common = {"limit": 50, "include_attributes": ["prompt", "url", "media_type"]}
    common |= {"filters": filters} if filters else {}
    text = ("Sum", [("prompt", "BM25", words), ("caption", "BM25", words)])
    return {
        "queries": [{"rank_by": ("vector", "ANN", vector), **common}, {"rank_by": text, **common}],
        "rerank_by": ("RRF",),
        "limit": limit,
    }


def send(namespace, body):
    """Send one search, return its seconds and the raw response."""
    raw = namespace.with_raw_response
    return clock(raw.multi_query if "queries" in body else raw.query, **body)


def client_process(url, key, work, retries):
    """Act as one client in a process of its own for at most 12 seconds, return times and refusals."""
    client = turbopuffer.Turbopuffer(api_key=key, base_url=url, timeout=60, max_retries=retries)
    times, refused, end = [], Counter(), time.monotonic() + 12
    for name, body in work:
        if time.monotonic() > end:
            break
        try:
            times.append(send(client.namespace(name), body)[0])
        except turbopuffer.APIError as error:
            refused[str(getattr(error, "status_code", type(error).__name__))] += 1
    return times, refused


class Replay:
    """Runs the phases against one server."""

    def __init__(self, options):
        self.o, self.corpus = options, Corpus(options.scale, options.seed)
        self.client = turbopuffer.Turbopuffer(api_key=options.key, base_url=options.url, timeout=120)
        self.http = httpx.Client(
            base_url=options.url,
            timeout=60,
            trust_env=False,
            headers={"authorization": f"Bearer {options.key}"},
        )
        self.rng = np.random.default_rng(options.seed + 1)
        self.lock, self.held = open(options.lock, "a") if options.lock else None, 0
        self.accounts = [self.corpus.account(a) for a in range(self.corpus.count)]

    @contextlib.contextmanager
    def timed(self):
        """Hold the optional lock file, over several sections but for about a minute at most."""
        if self.lock and not self.held:
            fcntl.flock(self.lock, fcntl.LOCK_EX)
            self.held = time.monotonic()
        yield
        if self.held and time.monotonic() - self.held > 45:
            fcntl.flock(self.lock, fcntl.LOCK_UN)
            self.held = 0

    def name(self, account):
        """Return the namespace of an account."""
        return f"fal-user-{account:06d}"

    def ns(self, account):
        """Return the SDK resource of an account's namespace."""
        return self.client.namespace(self.name(account))

    def pick(self):
        """Return an account, those with more assets more often."""
        return int(
            self.rng.choice(self.corpus.count, p=self.corpus.sizes**0.5 / (self.corpus.sizes**0.5).sum())
        )

    def question(self, topic=None):
        """Return the query vector and query words of one user."""
        topic = int(self.rng.integers(0, TOPICS)) if topic is None else topic
        return self.corpus.vectors(self.rng, [topic], 1.3)[0].tolist(), self.corpus.text(
            self.rng, topic, 5
        )

    def write(self, account, columns, **extra):
        """Upsert columns in batches of 500."""
        for start in range(0, len(columns["id"]), 500):
            batch = {k: v[start : start + 500] for k, v in columns.items()}
            self.ns(account).write(
                upsert_columns=batch, distance_metric="cosine_distance", schema=SCHEMA, **extra
            )

    def phase_load(self):
        """Backfill every account from four threads, in sections of about 10,000 assets."""
        seconds, part = 0.0, np.cumsum(self.corpus.sizes) // 10_000
        for p in np.unique(part):
            group = np.flatnonzero(part == p).tolist()
            with self.timed(), ThreadPoolExecutor(4) as pool:
                seconds += clock(
                    lambda g=group, w=pool: list(w.map(lambda a: self.write(a, self.accounts[a][0]), g))
                )[0]
        return {
            "seconds": round(seconds, 1),
            "assets_per_second": round(self.corpus.sizes.sum() / seconds),
        }

    def phase_fresh(self):
        """Save one asset, search for it at once, add its caption by a patch, search the caption at once."""
        out, missed = (
            {k: [] for k in ("save", "saved_to_found", "patch", "patched_to_found", "delete")},
            Counter(),
        )
        with self.timed():
            for i in range(150):
                account, new = self.pick(), str(uuid.UUID(int=(1 << 100) + i))
                vector, words = self.question()
                row = {k: v[0] for k, v in self.accounts[account][0].items() if k != "caption"}
                ns = self.ns(account)
                save = clock(
                    ns.write,
                    upsert_rows=[row | {"id": new, "vector": vector, "prompt": f"fresh{i} {words}"}],
                    distance_metric="cosine_distance",
                )[0]
                found = send(ns, hybrid(vector, f"fresh{i}"))
                missed["save"] += found[1].parse().results[0].rows[0].id != new
                patch = clock(
                    ns.write, patch_rows=[{"id": new, "caption": f"scene{i} [0s-4s] {words}"}]
                )[0]
                body = {"rank_by": ("caption", "BM25", f"scene{i}"), "limit": 1}
                again = send(ns, body)
                missed["patch"] += [r.id for r in again[1].parse().rows] != [new]
                gone = clock(ns.write, deletes=[new])[0]
                missed["delete"] += len(ns.query(**body).rows)
                for k, v in zip(out, (save, save + found[0], patch, patch + again[0], gone)):
                    out[k].append(v)
        return {k: spread(v) for k, v in out.items()} | {"wrong": dict(missed)}

    def shape(self, kind, account):
        """Return one search of a named shape."""
        vector, words = self.question()
        page = {"limit": 20, "include_attributes": ["prompt", "url", "media_type"]}
        return {
            "hybrid": hybrid(vector, words),
            "hybrid_facets": hybrid(
                vector,
                words,
                (
                    "And",
                    [
                        ("media_type", "In", ["image", "3d"]),
                        ("tags", "ContainsAny", [f"tag-{i}" for i in range(40)]),
                    ],
                ),
            ),
            "by_image": {"rank_by": ("vector", "ANN", vector), **page},
            "by_text": {"rank_by": ("prompt", "BM25", words), **page},
            "browse_newest": {
                "rank_by": ("created_at", "desc"),
                "filters": ("media_type", "Eq", "video"),
                **page,
            },
            "facet_counts": {"aggregate_by": {"n": ("Count",)}, "group_by": ["category"], "limit": 100},
        }[kind]

    def phase_warm(self):
        """Measure each search shape over the accounts and on the largest account."""
        out = {}
        for kind in ("hybrid", "hybrid_facets", "by_image", "by_text", "browse_newest", "facet_counts"):
            for label, count in (("", 240), ("_largest", 60)):
                work = [(a := 0 if label else self.pick(), self.shape(kind, a)) for _ in range(count)]
                with self.timed():
                    answers = [send(self.ns(a), body) for a, body in work][10:]
                plans = Counter(raw.headers.get("x-reef-plan") for _, raw in answers)
                out[kind + label] = spread([s for s, _ in answers]) | {"plans": dict(plans)}
        return out

    def phase_inclusion(self):
        """Search the largest account within lists of asset ids; compare vectors with an exact scan."""
        (data, topics), out, ns = self.accounts[0], {}, self.ns(0)
        for size in (0, *[s for s in LISTS if s <= len(topics) * 0.7]):
            for spot in ("random", "far") if size else ("none",):
                times, recall, foreign, plans, sizes = [], [], 0, Counter(), 0
                for _ in range(25):
                    topic = int(self.rng.integers(0, TOPICS))
                    vector, words = self.question(topic)
                    pool = (
                        np.flatnonzero((topics - topic) % TOPICS >= 8)
                        if spot == "far"
                        else np.arange(len(topics))
                    )
                    allowed = self.rng.choice(pool, size, replace=False) if size else pool
                    chosen = [data["id"][i] for i in allowed]
                    body = hybrid(vector, words, ("id", "In", chosen) if size else None)
                    with self.timed():
                        took, raw = send(ns, body)
                        answer = ns.query(
                            rank_by=("vector", "ANN", vector),
                            limit=10,
                            **({"filters": ("id", "In", chosen)} if size else {}),
                        )
                    order = allowed[
                        np.argsort(-(data["vector"][allowed] @ np.array(vector, np.float32)))[:10]
                    ]
                    recall.append(len({r.id for r in answer.rows} & {data["id"][i] for i in order}) / 10)
                    foreign += (
                        len({r.id for r in raw.parse().results[0].rows} - set(chosen)) if size else 0
                    )
                    times.append(took)
                    plans[raw.headers.get("x-reef-plan")] += 1
                    sizes = len(json.dumps(body))
                out[f"{size}_{spot}"] = spread(times) | {
                    "recall_at_10": round(float(np.mean(recall)), 4),
                    "worst_recall": min(recall),
                    "outside_list": foreign,
                    "body_bytes": sizes,
                    "plans": dict(plans),
                }
        return out

    def phase_mix(self):
        """Search from clients in processes of their own while one writer saves assets."""
        out, (data, _) = {}, self.accounts[0]
        cases = [
            (1, False, 4),
            (2, False, 4),
            (4, False, 4),
            (8, False, 4),
            (8, True, 4),
            (32, True, 4),
            (32, True, 0),
        ]
        for clients, writing, retries in cases:
            work = []
            for _ in range(clients * max(20, 200 // clients)):
                account, (vector, words) = self.pick(), self.question()
                ids = self.accounts[account][0]["id"][:1000]
                work.append((self.name(account), hybrid(vector, words, ("id", "In", ids))))
            context, written, stop = multiprocessing.get_context("fork"), [], threading.Event()
            with self.timed(), ProcessPoolExecutor(clients, mp_context=context) as pool:
                jobs = [(self.o.url, self.o.key, work[i::clients], retries) for i in range(clients)]
                started = time.perf_counter()
                futures = [pool.submit(client_process, *job) for job in jobs]

                def writer(stop=stop, written=written):
                    while not stop.is_set():
                        start = len(written) * 20 % 1000
                        batch = {k: v[start : start + 20] for k, v in data.items()}
                        written.append(clock(self.write, 0, batch)[0])

                thread = threading.Thread(target=writer if writing else dict)
                thread.start()
                results = [f.result() for f in futures]
                seconds = time.perf_counter() - started
                stop.set()
                thread.join()
            times, refused = [t for r in results for t in r[0]], sum((r[1] for r in results), Counter())
            label = f"{clients}_clients" + "_writer" * writing + "_no_retries" * (not retries)
            out[label] = spread(times) | {
                "answers_per_second": round(len(times) / seconds, 1),
                "refused": dict(refused),
                "write_20_ms": spread(written),
            }
        return out

    def phase_organization(self):
        """Search 5, 20 and 50 accounts of one organization by one request each and merge the vector hits."""
        out = {}
        for members in (5, 20, 50):
            times, wrong = [], 0
            accounts = list(range(1, min(self.corpus.count, members + 1)))
            for _ in range(15):
                vector, _ = self.question()
                body = {"rank_by": ("vector", "ANN", vector), "limit": 10}
                with self.timed(), ThreadPoolExecutor(8) as pool:
                    took, pages = clock(
                        lambda b=body, p=pool: list(
                            p.map(lambda a: self.ns(a).query(**b).rows, accounts)
                        )
                    )
                times.append(took)
                best = sorted((r.model_extra["$dist"], r.id) for page in pages for r in page)[:10]
                exact = sorted(
                    (1 - float(s), i)
                    for a in accounts
                    for s, i in zip(
                        self.accounts[a][0]["vector"] @ np.array(vector, np.float32),
                        self.accounts[a][0]["id"],
                    )
                )[:10]
                wrong += len({i for _, i in best} - {i for _, i in exact})
            out[f"{len(accounts)}_accounts"] = spread(times) | {"wrong_of_150": wrong}
        return out

    def phase_reembed(self):
        """Move an account to a new embedding version in a new namespace, and try single requests."""
        account, out, exported = 1, {}, []
        topics = self.accounts[account][1]
        source, target = self.ns(account), self.client.namespace("fal-reembed-v2")
        branch = self.client.namespace("fal-reembed-branch")
        columns = [name for name in SCHEMA if name not in ("id", "vector")]
        schema = SCHEMA | {"vector": {"type": "[512]f16", "ann": True}}

        def export():
            while not len(exported) % 1000:
                after = {"filters": ("id", "Gt", exported[-1].id)} if exported else {}
                page = source.query(
                    rank_by=("id", "asc"), limit=1000, include_attributes=columns, **after
                ).rows
                exported.extend(page)
                if not page:
                    break
            return len(exported)

        def rewrite():
            new = self.corpus.vectors(self.rng, topics)[:, :512]
            for i in range(0, len(exported), 500):
                rows = exported[i : i + 500]
                batch = {k: [r.model_extra.get(k) for r in rows] for k in columns}
                batch |= {
                    "id": [r.id for r in rows],
                    "vector": new[i : i + 500],
                    "embedding_version": [2] * len(rows),
                }
                target.write(upsert_columns=batch, distance_metric="cosine_distance", schema=schema)
            return target.query(aggregate_by={"n": ("Count",)}).aggregations["n"]

        mark = {"filters": ("embedding_version", "Lt", 2), "patch": {"embedding_version": 2}}
        steps = {
            "export": export,
            "write_new_version": rewrite,
            "delete_old_version": lambda: target.delete_all().status,
            "branch": lambda: branch.write(branch_from_namespace=self.name(account)).status,
            "patch_by_filter": lambda: branch.write(patch_by_filter=mark).rows_affected,
            "delete_by_filter": lambda: (
                branch.write(delete_by_filter=("media_type", "Eq", "3d")).rows_affected
            ),
            "delete_branch": lambda: branch.delete_all().status,
            "add_vector_column": lambda: (
                source.write(schema={"vector_v2": {"type": "[512]f32", "ann": True}}).status
            ),
            "recall_endpoint": lambda: self.ns(0).recall(num=10, top_k=10).avg_recall,
        }
        for name, call in steps.items():
            try:
                with self.timed():
                    seconds, detail = clock(call)
                out[name] = {"ok": True, "detail": detail, "ms": round(seconds * 1000, 1)}
            except turbopuffer.APIError as error:
                out[name] = {"ok": False, "detail": str(error)[:300]}
        return out | {"assets": len(topics)}

    def phase_idle(self):
        """Create thousands of tiny accounts, list them, search one at random, delete some."""
        count, before = int(3_000 * self.o.scale), self.gauges()
        row = {k: v[:2] for k, v in self.accounts[0][0].items()}

        def create(name):
            self.client.namespace(name).write(
                upsert_columns=row, schema=SCHEMA, distance_metric="cosine_distance"
            )

        names = [f"fal-idle-{i:06d}" for i in range(count)]
        with self.timed(), ThreadPoolExecutor(4) as pool:
            created = clock(lambda: list(pool.map(create, names)))[0]
        used = self.used(self.gauges())
        with self.timed():
            listing, listed = clock(
                lambda: sum(1 for _ in self.client.namespaces(prefix="fal-idle-", page_size=1000))
            )
            times = [
                send(self.client.namespace(names[i]), self.shape("hybrid", 0))[0]
                for i in self.rng.integers(0, count, 200)
            ]
            deletes = [clock(self.client.namespace(name).delete_all)[0] for name in names[::50]]
        return {
            "namespaces": count,
            "created_per_second": round(count / created),
            "listed": listed,
            "list_seconds": round(listing, 2),
            "hybrid_random_account": spread(times),
            "delete": spread(deletes),
            "bytes_each": round((used - self.used(before)) / count),
        }

    def phase_cold(self):
        """Search accounts once after a restart, half of them after the warm hint of the API."""
        work = [
            (int(a), self.shape("hybrid", 0)) for a in self.rng.permutation(self.corpus.count)[:300] if a
        ]
        plain, hinted = work[: len(work) // 2], work[len(work) // 2 :]
        with self.timed():
            largest = [round(send(self.ns(0), self.shape("hybrid", 0))[0] * 1000, 1) for _ in range(3)]
            first, second = ([send(self.ns(a), b)[0] for a, b in plain] for _ in range(2))
            hints = [clock(self.ns(a).hint_cache_warm)[0] for a, _ in hinted]
            time.sleep(2)
            after = [send(self.ns(a), b)[0] for a, b in hinted]
        return {
            "largest_account_ms": largest,
            "first": spread(first),
            "second": spread(second),
            "hint": spread(hints),
            "first_after_hint": spread(after),
        }

    def used(self, gauges):
        """Return the bytes of the database file and its log that hold data."""
        return gauges["reef_database_bytes"] + gauges["reef_wal_bytes"] - gauges["reef_freelist_bytes"]

    def gauges(self):
        """Return size figures of the server, and its memory if --pid names a local process."""
        lines = [
            line.split()
            for line in self.http.get("/metrics").text.splitlines()
            if not line.startswith("#")
        ]
        found = {line[0]: float(line[-1]) for line in lines if line[0].endswith("_bytes")}
        if self.o.pid:
            with open(f"/proc/{self.o.pid}/status") as status:
                found |= {
                    p[0][:-1] + "_kB": int(p[1])
                    for p in map(str.split, status)
                    if p[0] in ("VmRSS:", "VmHWM:")
                }
        return found


def main():
    """Run the chosen phases and print one JSON object."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--lock", help="file to lock while a timed section runs")
    parser.add_argument("--pid", type=int, help="process id of the server, to report its memory")
    parser.add_argument("--phases", default="load,fresh,warm,inclusion,mix,organization,reembed,idle")
    replay = Replay(parser.parse_args())
    sizes = replay.corpus.sizes
    result = {
        "scale": replay.o.scale,
        "dims": DIMS,
        "accounts": len(sizes),
        "assets": int(sizes.sum()),
        "largest": int(sizes.max()),
        "median": int(np.median(sizes)),
    }
    for phase in replay.o.phases.split(","):
        result[phase] = getattr(replay, f"phase_{phase}")() | {"server": replay.gauges()}
        print(phase, time.strftime("%H:%M:%S"), json.dumps(result[phase]), file=sys.stderr, flush=True)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
