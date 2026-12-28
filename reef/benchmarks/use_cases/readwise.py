"""Replay of a reading app's "chat with your highlights" against a turbopuffer-compatible server.

Modelled on https://turbopuffer.com/customers/readwise: one namespace per reader, highlights with a
1,536-dimension vector and full text, hybrid search fused by reciprocal rank, a reader who joins with
100,000 highlights at once, and queries embedded by the server (qwen/qwen3-embedding-8b, 4,096
dimensions cut to 1,536). All data is generated from a fixed seed; vectors gather around the topics
of the texts, so neighbours mean something and an exact scan gives the truth.

Phases run in the order given with --phases and print one JSON object. Restart the server before the
phase `cold`. `--embedder PORT` starts the stand-in embedding endpoint instead and serves until it is
stopped; give its address to the server as REEF_EMBED_URL (http://127.0.0.1:PORT/) and
REEF_EMBED_MODELS={"qwen/qwen3-embedding-8b": {}, "qwen/qwen3-embedding-4b": {"alias": "untruncated",
"truncate": true}}. The second model answers with all 4,096 numbers whatever size was asked for, and
"truncate" lets the server cut them; without it, such a query is refused.
"""

import argparse
import fcntl
import json
import re
import time
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event

import numpy as np
import turbopuffer

SEED, DIMS, FULL_DIMS, TOPICS, CHUNK = 20250101, 1536, 4096, 200, 1000
MODEL = "qwen/qwen3-embedding-8b"
PREFIX, WHALE = "reader-", "reader-whale"
SYLLABLES = "ba re mi lo tu ka ne si vo da pe ri go lu ma te no sa vi du".split()
WORDS = [a + b + c for a in SYLLABLES for b in SYLLABLES for c in SYLLABLES]
COMMON, TOPICAL = 2000, 30
CENTRES = np.random.default_rng(SEED).normal(size=(TOPICS, FULL_DIMS)).astype(np.float32)
PLACES = {word: i // TOPICAL for i, word in enumerate(WORDS[COMMON : COMMON + TOPICS * TOPICAL])}
SCHEMA = {
    "text": {"type": "string", "full_text_search": {"stemming": True, "remove_stopwords": True}},
    "highlighted_at": "datetime",
    "tags": "[]string",
}


def topic_word(topic, i):
    return WORDS[COMMON + topic * TOPICAL + i]


def highlights(reader, chunk, count=CHUNK):
    """`count` rows of one reader: a book has one topic, and its highlights lie around that topic."""
    rng = np.random.default_rng([SEED, reader, chunk])
    books = rng.integers(0, max(2, count // 20), count) + chunk * 1000
    noise = rng.normal(size=(count, DIMS)).astype(np.float32)
    lengths = rng.integers(20, 60, count)
    rows = []
    for i, (book, length) in enumerate(zip(books.tolist(), lengths.tolist(), strict=True)):
        topic = zlib.crc32(f"{reader}/{book}".encode()) % TOPICS
        vector = CENTRES[topic, :DIMS] + 1.2 * noise[i]
        common = np.minimum(rng.zipf(1.3, length), COMMON) - 1
        words = [WORDS[k] for k in common]
        for place in range(0, length, 4):
            words[place] = topic_word(topic, int(rng.integers(TOPICAL)))
        rows.append({
            "id": chunk * CHUNK + i,
            "vector": vector / np.linalg.norm(vector),
            "text": " ".join(words),
            "book_id": f"book-{book}",
            "author": f"author-{book % 300}",
            "tags": [f"tag-{k}" for k in rng.integers(0, 40, i % 4)],
            "highlighted_at": f"20{15 + i % 10}-0{1 + i % 9}-15T08:00:00Z",
        })  # fmt: skip
    return rows


def embed(text, dims):
    """The stand-in model: the centre of the topic whose words occur most, plus noise from the text."""
    found = [PLACES[word] for word in text.split() if word in PLACES]
    noise = np.random.default_rng(zlib.crc32(text.encode())).normal(size=FULL_DIMS)
    vector = (CENTRES[max(found, key=found.count)] if found else 0) + 0.6 * noise
    return vector[:dims] / np.linalg.norm(vector[:dims])


class Embedder(BaseHTTPRequestHandler):
    """OpenAI-style embeddings for `embed`; the model `untruncated` ignores `dimensions`."""

    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        dims = FULL_DIMS if body["model"] == "untruncated" else body["dimensions"]
        data = [
            {"index": i, "embedding": np.round(embed(text, dims), 7).tolist()}
            for i, text in enumerate(body["input"])
        ]
        answer = json.dumps({"data": data}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, *_):
        """Keep the output to the JSON result."""


def spread(timings):
    """Percentiles in milliseconds of the (seconds, answer) pairs that succeeded, and the errors."""
    good = [seconds * 1000 for seconds, answer in timings if not isinstance(answer, str)]
    bad = [answer for _, answer in timings if isinstance(answer, str)]
    out = {"n": len(good)}
    if good:
        out |= zip(("p50_ms", "p95_ms", "p99_ms"), np.percentile(good, [50, 95, 99]).round(1).tolist())
    return out | ({"failed": len(bad), "errors": sorted(set(bad))[:2]} if bad else {})


class Replay:
    def __init__(self, args):
        self.args = args
        self.readers = max(4, round(400 * args.scale))
        self.whale_chunks = max(2, round(100 * args.scale))
        self.client = turbopuffer.Turbopuffer(api_key=args.key, base_url=args.url, max_retries=0)
        self.plans, self.locked = {}, False

    @contextmanager
    def quiet(self):
        """Hold the lock that benchmarks on one machine share, if one is named; may be nested."""
        if self.locked or not self.args.lock:
            yield
            return
        with open(self.args.lock, "a") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            self.locked = True
            try:
                yield
            finally:
                self.locked = False

    def size(self, reader):
        """Highlights of a reader: most have some dozens to hundreds, a few have thousands."""
        draw = np.random.default_rng([SEED, reader]).pareto(1.1)
        return int(min(2000, 30 + 40 * draw))

    def ns(self, reader):
        return self.client.namespace(f"{PREFIX}{reader}")

    def write(self, ns, rows, **extra):
        schema = {"vector": {"type": f"[{DIMS}]{self.args.dtype}", "ann": True}} | SCHEMA
        return ns.write(upsert_rows=rows, distance_metric="cosine_distance", schema=schema, **extra)

    def server(self):
        """Memory of the server process and what /metrics says about its files."""
        request = urllib.request.Request(
            f"{self.args.url}/metrics", headers={"Authorization": f"Bearer {self.args.key}"}
        )
        with urllib.request.urlopen(request) as answer:
            text = answer.read().decode()
        names = "reef_database_bytes|reef_wal_bytes|reef_vector_cache_bytes|reef_queries_rejected_total"
        found = {k: float(v) for k, v in re.findall(rf"^({names}) (\S+)$", text, re.M)}
        if self.args.pid:
            status = Path(f"/proc/{self.args.pid}/status").read_text()
            for name in ("VmRSS", "VmHWM"):
                found[name + "_mb"] = int(re.search(rf"{name}:\s+(\d+)", status)[1]) // 1024
        return found

    def timed(self, call):
        """Run one SDK call and return (seconds, answer or the text of its error)."""
        start = time.perf_counter()
        try:
            answer = call()
        except turbopuffer.APIError as exc:
            answer = f"{type(exc).__name__}: {exc}"[:200]
        return time.perf_counter() - start, answer

    def question(self, seed):
        """A chat question about one topic: (text for BM25, its vector)."""
        rng = np.random.default_rng([SEED, 77, seed])
        topic = int(rng.integers(TOPICS))
        text = " ".join(topic_word(topic, int(i)) for i in rng.integers(0, TOPICAL, 3))
        text += " " + WORDS[int(rng.integers(300))]
        return text, embed(text, DIMS)

    def hybrid(self, ns, seed, filters=None, embedded=False):
        """Vector and full-text search in one request, fused by the server."""
        text, vector = self.question(seed)
        rank = ("Embed", text, {"model": MODEL}) if embedded else vector.tolist()
        shared = {"limit": 20, "include_attributes": ["text", "book_id"]}
        shared |= {"filters": filters} if filters else {}
        ranks = [("vector", "ANN", rank), ("text", "BM25", text)]
        queries = [{"rank_by": one, **shared} for one in ranks]
        return ns.multi_query(queries=queries, rerank_by=("RRF",), limit=10)

    def measure(self, make, count, label=None):
        """Time `make(i)` for i below `count`, one after another; a label also records the plan."""
        with self.quiet():
            timings = [self.timed(lambda i=i: make(i)) for i in range(count)]
        if label and hasattr(timings[-1][1], "headers"):
            self.plans[label] = timings[-1][1].headers.get("x-reef-plan")
        return spread(timings)

    def load(self):
        """Backfill the ordinary readers, eight at a time, one write each."""
        data = [(self.ns(r), highlights(r, 0, self.size(r))) for r in range(self.readers)]
        timings, seconds = [], 0.0
        for begin in range(0, len(data), 100):
            part = data[begin : begin + 100]
            with self.quiet(), ThreadPoolExecutor(8) as pool:
                start = time.perf_counter()
                timings += pool.map(lambda one: self.timed(lambda: self.write(*one)), part)
                seconds += time.perf_counter() - start
        return self.speed(sum(len(rows) for _, rows in data), seconds) | {"write": spread(timings)}

    def speed(self, documents, seconds):
        rate = round(documents / seconds)
        return {"documents": documents, "seconds": round(seconds, 1), "documents_per_s": rate}

    def grow(self, first, last):
        """Write chunks of the large reader with four writers while two others go on chatting."""
        ns, writes, reads, seconds = self.client.namespace(WHALE), [], [], 0.0
        for begin in range(first, last, 34):
            with ThreadPoolExecutor(4) as pool:
                numbers = range(begin, min(last, begin + 34))
                data = list(pool.map(lambda chunk: highlights(10**6, chunk), numbers))
            done = Event()
            with self.quiet(), ThreadPoolExecutor(6) as pool:
                chats = self.busy(2, pool, self.client, lambda: not done.is_set())
                start = time.perf_counter()
                writes += pool.map(lambda rows: self.timed(lambda: self.write(ns, rows)), data)
                seconds += time.perf_counter() - start
                done.set()
                reads += [one for part in chats for one in part.result()]
        marker = highlights(10**6, last)[0] | {"text": "zanzibarquux marker"}
        start = time.perf_counter()
        self.write(ns, [marker])
        written = time.perf_counter()
        found = ns.query(rank_by=("text", "BM25", "zanzibarquux"), limit=1).rows
        visible = time.perf_counter()
        ns.write(deletes=[marker["id"]])
        return self.speed((last - first) * CHUNK, seconds) | {
            "write": spread(writes),
            "chats_meanwhile": spread(reads),
            "marker_write_ms": round((written - start) * 1000, 1),
            "marker_found_ms": round((visible - written) * 1000, 1) if found else None,
            "server": self.server(),
        }

    def onboard(self):
        """A reader with 100,000 highlights joins."""
        return self.grow(0, self.whale_chunks)

    def more(self):
        """The same reader passes 100,000 vectors, where approximate search begins; recall after it."""
        result = self.grow(self.whale_chunks, self.whale_chunks + max(1, self.whale_chunks // 5))
        self.whale_chunks += max(1, self.whale_chunks // 5)
        return result | {"recall": self.recall(), "search": self.warm_whale()}

    def cold(self):
        """First chat of 100 readers after a restart, then of the large reader."""
        whale = self.client.namespace(WHALE)
        order = np.random.default_rng(1).permutation(max(1, self.readers - 20)).tolist()
        result = {
            "readers": self.measure(lambda i: self.hybrid(self.ns(order[i]), i), min(100, len(order)))
        }
        if self.args.warm_hint:
            whale.hint_cache_warm()
            time.sleep(15)
        whales = [self.measure(lambda _, i=i: self.hybrid(whale, i), 1)["p50_ms"] for i in range(3)]
        return result | {"whale_ms": whales, "server": self.server()}

    def recall(self, count=30):
        """recall@10 of the large reader's vector search against an exact scan of the generated data."""
        questions = np.array([self.question(5000 + i)[1] for i in range(count)], np.float32)
        best = [[] for _ in range(count)]
        for chunk in range(self.whale_chunks):
            rows = highlights(10**6, chunk)
            matrix = np.array([row["vector"] for row in rows])
            matrix = matrix.astype(np.float16).astype(np.float32) if self.args.dtype == "f16" else matrix
            scores = questions @ (matrix / np.linalg.norm(matrix, axis=1, keepdims=True)).T
            for i, top in enumerate(np.argsort(-scores, axis=1)[:, :10]):
                best[i] += [(float(scores[i, k]), rows[k]["id"]) for k in top]
        whale, hits = self.client.namespace(WHALE), 0
        for i, candidates in enumerate(best):
            rows = whale.query(rank_by=("vector", "ANN", questions[i].tolist()), limit=10).rows
            hits += len({row.id for row in rows} & {key for _, key in sorted(candidates)[-10:]})
        return round(hits / (10 * count), 3)

    def warm_whale(self):
        """The searches of the large reader one after another."""
        ns = self.client.namespace(WHALE).with_raw_response
        self.hybrid(ns, 0)
        books = [row["book_id"] for row in highlights(10**6, 1)[:20]]
        since = ("highlighted_at", "Gte", "2020-01-01T00:00:00Z")
        ids = {"include_attributes": ["text"], "limit": 10}
        count = {"aggregate_by": {"n": ("Count",)}, "group_by": ["book_id"], "limit": 100}

        def tagged(i):
            return "And", (("tags", "Contains", f"tag-{i % 40}"), since)

        calls = {
            "hybrid": lambda i: self.hybrid(ns, i),
            "hybrid_in_one_book": lambda i: self.hybrid(ns, i, ("book_id", "Eq", books[i % 20])),
            "hybrid_tag_and_date": lambda i: self.hybrid(ns, i, tagged(i)),
            "vector": lambda i: ns.query(rank_by=("vector", "ANN", self.question(i)[1].tolist()), **ids),
            "full_text": lambda i: ns.query(rank_by=("text", "BM25", self.question(i)[0]), **ids),
            "latest": lambda i: ns.query(rank_by=("highlighted_at", "desc"), **ids),
            "highlights_per_book": lambda i: ns.query(**count),
        }
        with self.quiet():
            return {name: self.measure(call, 30, f"whale {name}") for name, call in calls.items()}

    def warm(self):
        """Searches with everything in memory: ordinary readers, then the large one."""
        names = [self.ns(i % self.readers) for i in range(50)]
        [self.hybrid(ns, 0) for ns in names]
        with self.quiet():
            chat = self.measure(lambda i: self.hybrid(names[i % 50].with_raw_response, i), 200, "reader")
            whale = self.warm_whale()
        return {
            "readers": chat,
            "whale": whale,
            "whale_recall_at_10": self.recall(),
            "server": self.server(),
        }

    def embedding(self):
        """Queries embedded by the server, writes embedded by the server, and a model that is not cut."""
        ns = self.ns(1)
        same = 0
        for i in range(20):
            rows = [self.hybrid(ns, 900 + i, embedded=flag).results[0].rows for flag in (False, True)]
            same += [r.id for r in rows[0]] == [r.id for r in rows[1]]
        own = self.measure(lambda i: self.hybrid(ns, 2000 + i), 50)
        embedded = self.measure(lambda i: self.hybrid(ns, 3000 + i, embedded=True), 50)
        text = f"{topic_word(5, 1)} {topic_word(5, 2)} native"
        other = ("Embed", text, {"model": "qwen/qwen3-embedding-4b"})
        source = SCHEMA["text"] | {"embed": {"model": MODEL, "attribute": "vector"}}
        steps = {
            "model_that_ignores_dimensions": lambda: ns.query(rank_by=("vector", "ANN", other), limit=1),
            "writes_moved_to_native": lambda: ns.write(schema={"text": source}),
            "native_write": lambda: ns.write(upsert_rows=[{"id": 10**7, "text": text}]),
            "native_row_found": lambda: ns.query(rank_by=("text", "ANN", ("Embed", text)), limit=1),
        }
        results = {name: self.timed(step)[1] for name, step in steps.items()}
        results["native_row_found"] = results["native_row_found"].rows[0].id == 10**7
        answers = {k: getattr(v, "status", None) or str(v)[:200] for k, v in results.items()}
        return {"same_rows": f"{same}/20", "own_vector": own, "embedded_by_server": embedded} | answers

    def sync(self):
        """What a day brings: new and edited highlights, tags, a removed book, export, a lost account."""
        ns, rows = self.ns(2), highlights(2, 0, self.size(2))
        fresh = [self.ns(i) for i in range(self.readers)]
        small = [highlights(9, 900 + i, 5) for i in range(100)]
        cosine = {"distance_metric": "cosine_distance"}
        reread = [[{"id": rows[i % 30]["id"], "tags": ["reread"]}] for i in range(50)]
        out = {
            "upsert_5": self.measure(
                lambda i: fresh[i % len(fresh)].write(upsert_rows=small[i], **cosine), 100
            ),
            "patch_tags": self.measure(lambda i: ns.write(patch_rows=reread[i]), 50),
        }
        edit = rows[0] | {"highlighted_at": "2010-01-01T00:00:00Z"}
        newer = ("highlighted_at", "Lt", {"$ref_new": "highlighted_at"})
        out["older_edit_ignored"] = (
            ns.write(upsert_rows=[edit], upsert_condition=newer).rows_affected == 0
        )
        removed = ns.write(delete_by_filter=("book_id", "Eq", rows[1]["book_id"])).rows_affected
        out["removed_book"] = removed == sum(r["book_id"] == rows[1]["book_id"] for r in rows)
        whale, last, exported = self.client.namespace(WHALE), None, 0
        start = time.perf_counter()
        for _ in range(10):
            after = {"filters": ("id", "Gt", last)} if last is not None else {}
            page = whale.query(rank_by=("id", "asc"), limit=1000, include_attributes=True, **after).rows
            if not page:
                break
            exported, last = exported + len(page), page[-1].id
        out["export"] = self.speed(exported, time.perf_counter() - start)
        listed = self.timed(lambda: list(self.client.namespaces(prefix=PREFIX)))
        out["list"] = {"namespaces": len(listed[1]), "ms": round(listed[0] * 1000, 1)}
        check = self.timed(lambda: whale.recall(num=10, top_k=10))[1]
        out["recall_endpoint"] = check if isinstance(check, str) else check.avg_recall
        leavers = fresh[-20:]
        out["delete_account"] = self.measure(lambda i: leavers[i].delete_all(), len(leavers))
        return out

    def busy(self, clients, pool, client, running):
        """Start `clients` threads that chat with one reader after another; returns their futures."""

        def chat(seat):
            timings, turn = [], 0
            while running():
                turn += 1
                reader = client.namespace(f"{PREFIX}{(seat * 13 + turn) % max(1, self.readers - 20)}")
                timings.append(self.timed(lambda: self.hybrid(reader, seat * 1000 + turn)))
            return timings

        return [pool.submit(chat, seat) for seat in range(clients)]

    def neighbour(self):
        """One reader imports with 16 batches of 1,000 at once; another saves one highlight at a time."""
        loud, quiet = self.client.namespace(f"{PREFIX}import"), self.client.namespace(f"{PREFIX}quiet")
        batches = [highlights(8, chunk) for chunk in range(16)]
        singles = highlights(7, 0, 200)
        self.write(quiet, singles[:1])
        saved = []
        with self.quiet(), ThreadPoolExecutor(16) as pool:
            start = time.perf_counter()
            imports = [pool.submit(self.timed, lambda b=b: self.write(loud, b)) for b in batches]
            time.sleep(1)
            while not all(one.done() for one in imports):
                row = singles[len(saved) % len(singles)]
                saved.append(self.timed(lambda row=row: self.write(quiet, [row])))
                time.sleep(0.2)
            seconds = time.perf_counter() - start
        longest = round(max((took for took, _ in saved), default=0) * 1000)
        return {
            "import_s": round(seconds, 1),
            "batches": spread([one.result() for one in imports]),
            "saves": spread(saved) | {"longest_ms": longest},
        }

    def crowd(self):
        """Many readers chat for 10 s at once, while new highlights arrive.

        The client repeats refused queries as often as the SDK does by default.
        """
        out, patient = {}, self.client.with_options(max_retries=turbopuffer.DEFAULT_MAX_RETRIES)
        fresh = [highlights(9, 5000 + turn, 5) for turn in range(50)]
        for clients in (1, 4, 8, 16, 32):
            writes, refused = [], self.server()["reef_queries_rejected_total"]
            with self.quiet(), ThreadPoolExecutor(clients) as pool:
                stop = time.perf_counter() + 10
                chats = self.busy(clients, pool, patient, lambda: time.perf_counter() < stop)
                while time.perf_counter() < stop:
                    k = len(writes) % 50
                    writes.append(self.timed(lambda: self.write(self.ns(k), fresh[k])))
                    time.sleep(0.05)
                result = spread([one for part in chats for one in part.result()])
            refused = self.server()["reef_queries_rejected_total"] - refused
            result |= {"per_s": result["n"] / 10, "refused_once": refused, "sync": spread(writes)}
            out[f"{clients} readers"] = result
        return out | {"server": self.server()}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--url", default="http://127.0.0.1:8787")
    parser.add_argument("--key", default="")
    parser.add_argument("--scale", type=float, default=1.0, help="1: 400 readers and one with 100,000")
    parser.add_argument("--phases", default="load,onboard,warm,embedding,sync,crowd,more")
    parser.add_argument("--dtype", choices=["f16", "f32"], default="f16")
    parser.add_argument("--lock", help="file to lock around every timed section")
    parser.add_argument("--pid", type=int, help="process whose memory to report")
    parser.add_argument("--warm-hint", action="store_true", help="send the warm hint in phase cold")
    parser.add_argument("--embedder", type=int, metavar="PORT", help="serve the stand-in model only")
    args = parser.parse_args()
    if args.embedder:
        ThreadingHTTPServer(("127.0.0.1", args.embedder), Embedder).serve_forever()
    replay = Replay(args)
    result = {}
    for name in args.phases.split(","):
        held = replay.quiet() if name in ("cold", "embedding", "sync", "crowd") else nullcontext()
        with held:
            result[name] = getattr(replay, name)()
    print(json.dumps(result | {"plans": replay.plans}, indent=1))


if __name__ == "__main__":
    main()
