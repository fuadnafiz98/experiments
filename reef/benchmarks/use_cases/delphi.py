"""Replay of the Delphi customer story: https://turbopuffer.com/customers/delphi

Two shapes share one server: three large, always hot meta-indexes (content, people, work) and a long
tail of small namespaces, one per digital mind, most with fewer than 10 documents. One question runs
three hybrid legs on the meta-indexes, fuses them in the client (RRF), picks minds and asks their
namespaces in parallel. Vectors come from native embedding with `baai/bge-m3` (1,024 dimensions).

No model is called. `--phase provider` serves a deterministic stand-in for the embedding endpoint:
a text's vector is the normalized sum of fixed random word vectors, so texts of one topic are near
each other. Start Reef with REEF_EMBED_URL=http://127.0.0.1:PORT/embed, REEF_EMBED_MODEL=unused and
REEF_EMBED_MODELS={"baai/bge-m3":{"alias":"standin"}}. Then run the phases in this order: load,
warm, mixed, (restart Reef) cold, manage, cleanup. Each prints one JSON object. With `--lock FILE`
every timed section holds an exclusive lock on that file.
"""

import argparse
import contextlib
import fcntl
import json
import statistics
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import turbopuffer

SEED, DIMS, MODEL, WORDS, TOPICS = 20260401, 1024, "baai/bge-m3", 8000, 300
META = {"content": 105_000, "people": 15_000, "work": 15_000}
MINDS, TINY = 1000, 5000
SCHEMA = {
    "text": {
        "type": "string",
        "full_text_search": True,
        "embed": {"model": MODEL, "attribute": "vector"},
    },
    "mind_id": {"type": "string", "filterable": True},
    "created_at": {"type": "uint", "filterable": True},
}


class Corpus:
    """Deterministic words, topics, texts and vectors."""

    def __init__(self):
        """Draw the vocabulary, its vectors and the words of each topic."""
        rng = np.random.default_rng(SEED)
        first, last = "b d f g k l m n p r s t v z".split(), "ab ek il om ur an ox".split()
        syllables = [a + b for a in first for b in last]
        self.words = [syllables[i % 98] + syllables[i // 98] + "ko" for i in range(WORDS)]
        self.index = {word: i for i, word in enumerate(self.words)}
        self.vectors = rng.standard_normal((WORDS, DIMS), dtype=np.float32)
        self.topics = rng.integers(500, WORDS, (TOPICS, 30))
        common = 1 / np.arange(1, WORDS + 1)
        self.common = np.cumsum(common / common.sum())

    def text(self, kind, number, topic, length=40):
        """Return a text of which about 60% of the words belong to `topic`."""
        rng = np.random.default_rng([SEED, sum(map(ord, kind)), number])
        general = np.searchsorted(self.common, rng.random(length))
        special = self.topics[topic][rng.integers(0, 30, length)]
        picked = np.where(rng.random(length) < 0.6, special, np.minimum(general, WORDS - 1))
        return " ".join(self.words[i] for i in picked)

    def embed(self, texts):
        """Return one unit vector per text."""
        out = np.empty((len(texts), DIMS), np.float32)
        for row, text in enumerate(texts):
            known = [self.index[word] for word in text.split() if word in self.index] or [0]
            out[row] = self.vectors[known].sum(0)
        return out / np.linalg.norm(out, axis=1, keepdims=True)


CORPUS = Corpus()


def mind_size(number):
    """Documents of a mind, following the histogram of the story."""
    rng = np.random.default_rng([SEED, 7, number])
    low, high = [(1, 10), (11, 100), (101, 1000), (1001, 3000)][
        rng.choice(4, p=[0.76, 0.18, 0.05, 0.01])
    ]
    return int(np.exp(rng.uniform(np.log(low), np.log(high + 1))))


def meta_row(leg, number, minds):
    """One document of a meta-index; it points at the mind it describes, which shares its topic."""
    mind = number % minds
    return {
        "id": number,
        "text": CORPUS.text(leg, number, mind % TOPICS),
        "mind_id": f"mind-{mind}",
        "created_at": 1_700_000_000 + number,
    }


def mind_rows(mind, count):
    """The documents of one mind."""
    return [
        {
            "id": i,
            "text": CORPUS.text(f"m{mind}", i, mind % TOPICS),
            "mind_id": f"mind-{mind}",
            "created_at": 1_700_000_000 + i,
        }
        for i in range(count)
    ]


def question(number):
    """A question about one topic."""
    return CORPUS.text("question", number, number % TOPICS, 9)


def spread(seconds):
    """Latency percentiles in milliseconds."""
    seconds = [value for value in seconds if value is not None]
    if not seconds:
        return None
    p50, p95, p99 = np.percentile(np.array(seconds) * 1000, [50, 95, 99])
    return {"p50": round(p50, 1), "p95": round(p95, 1), "p99": round(p99, 1), "n": len(seconds)}


class Run:
    """One client of the replay with its settings and error counts."""

    def __init__(self, args):
        """Open the SDK client."""
        self.args, self.errors, self.lock = args, {}, threading.Lock()
        self.client = turbopuffer.Turbopuffer(
            api_key=args.key, base_url=args.url, max_retries=args.retries, timeout=60
        )
        self.minds = max(20, int(MINDS * args.scale))
        self.sizes = {leg: max(500, int(count * args.scale)) for leg, count in META.items()}

    def ns(self, name):
        """A namespace of this replay."""
        return self.client.namespace(f"delphi-{name}")

    @contextlib.contextmanager
    def timed(self, wanted=True):
        """Hold the shared timing lock, if one was given and this section's time is reported."""
        if not self.args.lock or not wanted:
            yield
            return
        with open(self.args.lock, "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def raw(self, path, method="GET"):
        """A plain HTTP request for what the SDK does not offer."""
        request = urllib.request.Request(
            self.args.url + path, method=method, headers={"Authorization": f"Bearer {self.args.key}"}
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read().decode()

    def attempt(self, call):
        """Run `call`; return (seconds, result), or (None, None) after counting its error."""
        start = time.perf_counter()
        try:
            result = call()
            return time.perf_counter() - start, result
        except turbopuffer.APIError as error:
            kind = str(getattr(error, "status_code", type(error).__name__))
            with self.lock:
                self.errors[kind] = self.errors.get(kind, 0) + 1
            return None, None

    def hybrid(self, name, text, limit=20, **more):
        """One hybrid query: native embedding ANN and BM25, fused in the server."""
        keep = ["mind_id", "text"]
        return self.ns(name).multi_query(
            queries=[
                {"rank_by": ("text", "ANN", ("Embed", text)), "limit": 50, "include_attributes": keep},
                {"rank_by": ("text", "BM25", text), "limit": 50, "include_attributes": keep},
            ],
            rerank_by=("RRF",),
            limit=limit,
            **more,
        )

    def ask(self, pool, text, fan_out=8):
        """The whole path of one question; returns the seconds of each stage and what was found."""
        start = time.perf_counter()
        legs = list(pool.map(lambda leg: self.attempt(lambda: self.hybrid(leg, text)), META))
        scores = {}
        for _, answer in legs:
            for rank, row in enumerate(answer.results[0].rows if answer else []):
                scores[row.mind_id] = scores.get(row.mind_id, 0) + 1 / (60 + rank)
        first = time.perf_counter() - start
        chosen = sorted(scores, key=scores.get, reverse=True)[:fan_out]
        parts = list(pool.map(lambda mind: self.attempt(lambda: self.hybrid(mind, text, 5)), chosen))
        return {
            "stage1": first,
            "fan_out": time.perf_counter() - start - first,
            "total": time.perf_counter() - start,
            "legs": [s for s, _ in legs if s],
            "parts": [s for s, _ in parts if s],
            "failed": sum(s is None for s, _ in legs + parts),
            "minds": chosen,
        }


def load(run):
    """Bulk backfill of the meta-indexes with vectors, then all minds with native embedding.

    Rates are those of the last rows of `content`, the first 300 mind writes and the last 1,000 tiny
    namespaces, so that the lock is not needed in between.
    """
    out = {}
    for leg, count in run.sizes.items():
        for first in range(0, count, 10_000):
            rows = [meta_row(leg, i, run.minds) for i in range(first, min(first + 10_000, count))]
            for row, vector in zip(rows, CORPUS.embed([row["text"] for row in rows])):
                row["vector"] = vector.tolist()
            report = leg == "content" and first + 10_000 >= count
            with run.timed(report):
                start = time.perf_counter()
                for at in range(0, len(rows), 1000):
                    run.ns(leg).write(
                        upsert_rows=rows[at : at + 1000],
                        schema=SCHEMA,
                        distance_metric="cosine_distance",
                    )
                if report:
                    out["content_docs_per_s"] = round(len(rows) / (time.perf_counter() - start))
    sizes = [mind_size(mind) for mind in range(run.minds)]
    jobs = [
        (mind, at, rows[at : at + 256])
        for mind, size in enumerate(sizes)
        for rows in [mind_rows(mind, size)]
        for at in range(0, size, 256)
    ]
    writes = []

    def write(job):
        return run.attempt(
            lambda: run.ns(f"mind-{job[0]}").write(
                upsert_rows=job[2], schema=SCHEMA, distance_metric="cosine_distance"
            )
        )[0]

    for at in range(0, len(jobs), 300):
        with run.timed(at == 0), ThreadPoolExecutor(4) as pool:
            start = time.perf_counter()
            batch = list(pool.map(write, jobs[at : at + 300]))
            if at == 0:
                writes, spent = batch, time.perf_counter() - start
    small = [size for size in sizes if size <= 10]
    out |= {
        "minds": len(sizes),
        "median_docs": statistics.median(sizes),
        "share_up_to_10": round(len(small) / len(sizes), 2),
        "mind_docs": sum(sizes),
        "native_docs_per_s": round(sum(len(job[2]) for job in jobs[:300]) / spent),
        "mind_write_ms": spread(writes),
    }
    tiny, rates = max(50, int(TINY * run.args.scale)), []
    for at in range(0, tiny, 1000):
        batch = range(at, min(at + 1000, tiny))
        with run.timed(at + 1000 >= tiny), ThreadPoolExecutor(4) as pool:
            start = time.perf_counter()
            list(
                pool.map(
                    lambda i: run.attempt(
                        lambda: run.ns(f"tiny-{i:06}").write(
                            upsert_rows=mind_rows(i, 2), schema=SCHEMA, distance_metric="cosine_distance"
                        )
                    ),
                    batch,
                )
            )
            rates.append(round(len(batch) / (time.perf_counter() - start)))
    out["tiny_namespaces_per_s"] = rates[-1]
    return out


def warm(run):
    """Latency of legs and whole questions, recall, plans, and features next to the main path."""
    out, pool = {"plans": {}}, ThreadPoolExecutor(8)
    for name in (*META, "mind-0"):
        answer = run.ns(name).with_raw_response.multi_query(
            queries=[
                {"rank_by": ("text", "ANN", ("Embed", question(0))), "limit": 50},
                {"rank_by": ("text", "BM25", question(0)), "limit": 50},
            ],
            rerank_by=("RRF",),
        )
        out["plans"][name] = answer.headers.get("x-reef-plan")
    with run.timed():
        for k, leg in enumerate(META):
            out[leg] = spread(
                [
                    run.attempt(lambda i=i: run.hybrid(leg, question(1000 + 100 * k + i)))[0]
                    for i in range(60)
                ]
            )
        asked = [run.ask(pool, question(i)) for i in range(100)]
    for key in ("stage1", "fan_out", "total"):
        out[f"ask_{key}"] = spread([a[key] for a in asked])
    out |= {
        "mind_part": spread([s for a in asked for s in a["parts"]]),
        "ask_failed_parts": sum(a["failed"] for a in asked),
    }
    out["right_topic_share"] = round(
        np.mean(
            [
                int(m.split("-")[1]) % TOPICS == i % TOPICS
                for i, a in enumerate(asked)
                for m in a["minds"]
            ]
        ),
        3,
    )
    numbers = range(run.sizes["content"])
    base = np.concatenate(
        [
            CORPUS.embed([meta_row("content", i, run.minds)["text"] for i in numbers[a : a + 5000]])
            for a in range(0, len(numbers), 5000)
        ]
    )
    queries = CORPUS.embed([question(i) for i in range(50)])
    truth = np.argsort(-(queries @ base.T), axis=1)[:, :10]
    hits = []
    for vector, best in zip(queries, truth):
        rows = run.ns("content").query(rank_by=("vector", "ANN", vector.tolist()), limit=10).rows
        hits.append(len({row.id for row in rows} & set(best.tolist())) / 10)
    out["content_recall_at_10"] = round(float(np.mean(hits)), 4)
    return out


def mixed(run):
    """Concurrent hybrid queries on the meta-indexes with steady writes to one of them."""
    out, names = {}, list(META)
    with run.timed():
        for clients in run.args.clients:
            stop, written, visible = threading.Event(), [], []

            def writer(stop=stop, written=written, visible=visible):
                number = 10_000_000 + clients * 10_000
                while not stop.wait(0.2):
                    number += 1
                    rows = [
                        meta_row("content", number, run.minds)
                        | {"text": f"fresh{number} " + question(number)}
                    ]
                    start = time.perf_counter()
                    if run.attempt(
                        lambda rows=rows: run.ns("content").write(
                            upsert_rows=rows, schema=SCHEMA, distance_metric="cosine_distance"
                        )
                    )[0]:
                        written.append(time.perf_counter() - start)
                        found = run.attempt(
                            lambda number=number: run.ns("content").query(
                                rank_by=("text", "BM25", f"fresh{number}"), limit=1
                            )
                        )[1]
                        if found:
                            visible.append(bool(found.rows))

            def client(index, until):
                seconds, number = [], index * 100_000
                while time.perf_counter() < until:
                    number += 1
                    took = run.attempt(lambda: run.hybrid(names[number % 3], question(number)))[0]
                    if took:
                        seconds.append(took)
                return seconds

            run.errors = {}
            with ThreadPoolExecutor(clients) as pool:
                thread = threading.Thread(target=writer)
                thread.start()
                until = time.perf_counter() + 15
                seconds = sum(pool.map(client, range(clients), [until] * clients), [])
                stop.set()
                thread.join()
            out[f"clients_{clients}"] = {
                "qps": round(len(seconds) / 15, 1),
                "latency": spread(seconds),
                "errors": run.errors,
                "write": spread(written),
                "found_at_once": f"{sum(visible)}/{len(visible)}",
            }
    return out


def cold(run):
    """First queries after a restart: minds, minds after a cache hint, and the meta-indexes."""
    out, rng = {}, np.random.default_rng(SEED + 1)
    picked = [f"mind-{i}" for i in rng.permutation(run.minds)[:200]]
    with run.timed():
        run.client.namespace("delphi-tiny-000000").metadata()
        out["minds_cold"] = spread(
            [
                run.attempt(lambda: run.hybrid(name, question(5000 + i)))[0]
                for i, name in enumerate(picked[:100])
            ]
        )
        for name in picked[100:]:
            run.ns(name).hint_cache_warm()
        time.sleep(2)
        out["minds_hinted"] = spread(
            [
                run.attempt(lambda: run.hybrid(name, question(6000 + i)))[0]
                for i, name in enumerate(picked[100:])
            ]
        )
        for leg in META:
            out[f"{leg}_first_ms"] = [
                round(1000 * run.attempt(lambda i=i: run.hybrid(leg, question(7000 + i)))[0], 1)
                for i in range(3)
            ]
    return out


def manage(run):
    """Namespace listing, metadata, a mind that is updated, and a mind that leaves the network."""
    out = {}
    with run.timed():
        start = time.perf_counter()
        out["namespaces"] = sum(1 for _ in run.client.namespaces(prefix="delphi-", page_size=1000))
        out["list_all_ms"] = round(1000 * (time.perf_counter() - start), 1)
        out["metadata"] = spread(
            [run.attempt(run.ns(f"mind-{i}").metadata)[0] for i in range(min(100, run.minds))]
        )
        doc = mind_rows(3, 1)[0]
        out["patch"] = spread(
            [
                run.attempt(
                    lambda i=i: run.ns("mind-3").write(patch_rows=[{"id": doc["id"], "created_at": i}])
                )[0]
                for i in range(50)
            ]
        )
        gone = [f"mind-{i}" for i in range(run.minds - 10, run.minds)]
        out["forget_mind_in_content"] = spread(
            [
                run.attempt(
                    lambda name=name: run.ns("content").write(delete_by_filter=("mind_id", "Eq", name))
                )[0]
                for name in gone
            ]
        )
        out["delete_mind"] = spread([run.attempt(run.ns(name).delete_all)[0] for name in gone])
    return out


def cleanup(run):
    """Delete every namespace of the replay."""
    names = [item.id for item in run.client.namespaces(prefix="delphi-")]
    with run.timed():
        start = time.perf_counter()
        for name in names:
            run.client.namespace(name).delete_all()
        seconds = time.perf_counter() - start
    return {"deleted": len(names), "per_s": round(len(names) / seconds)}


def provider(run):
    """Serve the stand-in embedding endpoint until interrupted; GET answers its request count."""
    seen = {"requests": 0, "texts": 0}

    class Handler(BaseHTTPRequestHandler):
        """An OpenAI-compatible embedding endpoint without a model."""

        protocol_version, wbufsize, disable_nagle_algorithm = "HTTP/1.1", 1 << 20, True

        def answer(self, body):
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.answer(seen)

        def do_POST(self):
            texts = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["input"]
            texts = [texts] if isinstance(texts, str) else texts
            seen["requests"] += 1
            seen["texts"] += len(texts)
            time.sleep(run.args.embed_ms / 1000)
            vectors = CORPUS.embed(texts)
            self.answer(
                {
                    "data": [
                        {"index": i, "embedding": v}
                        for i, v in enumerate(vectors.round(6).astype(float).tolist())
                    ],
                    "usage": {"prompt_tokens": sum(map(len, texts)) // 4},
                }
            )

        def log_message(self, *_):
            pass

    ThreadingHTTPServer(("127.0.0.1", run.args.embed_port), Handler).serve_forever()


def main():
    """Run one phase and print its result."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    phases = {f.__name__: f for f in (provider, load, warm, mixed, cold, manage, cleanup)}
    parser.add_argument("--phase", choices=phases, required=True)
    parser.add_argument("--url", default="http://127.0.0.1:8787")
    parser.add_argument("--key", default="")
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--lock")
    parser.add_argument(
        "--retries", type=int, default=0, help="retries of the SDK; its own default is 4"
    )
    parser.add_argument("--clients", type=int, nargs="+", default=[1, 4, 8, 16])
    parser.add_argument("--embed-port", type=int, default=8951)
    parser.add_argument("--embed-ms", type=float, default=0, help="pretended time of the model")
    run = Run(parser.parse_args())
    result = phases[run.args.phase](run)
    metrics = [
        line
        for line in run.raw("/metrics").splitlines()
        if line.startswith(("reef_database_bytes", "reef_wal_bytes", "reef_vector_cache_bytes"))
    ]
    print(
        json.dumps(
            {
                "phase": run.args.phase,
                "scale": run.args.scale,
                **result,
                "errors": run.errors,
                "server": metrics,
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
