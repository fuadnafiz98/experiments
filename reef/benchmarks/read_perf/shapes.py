"""Latency of selected query shapes, and ingest throughput, against a real Uvicorn server.

Run from a checkout's ``reef/`` directory so that checkout's ``reef`` package is imported:

    python -m benchmarks.read_perf.shapes seed <db>
    python -m benchmarks.read_perf.shapes measure <db> <out.json> --port <port>
    python -m benchmarks.read_perf.shapes ingest <workdir> <out.json> --port <port>
    python -m benchmarks.read_perf.shapes seed <db> --corpus chat --scale full
    python -m benchmarks.read_perf.shapes measure <db> <out.json> --port <port> --corpus chat
    python -m benchmarks.read_perf.shapes summary <results dir>

``seed`` writes one namespace ``big`` of 50,000 documents (Zipf text over 5,000 terms, five
categories, 500 tags, a 384-dimension f32 vector). ``measure`` starts Uvicorn on ``--port`` over
that database, sends warm-up requests and then sequential timed requests per shape on one
keep-alive connection, and writes client p50/p95 per shape plus a digest of the response body
without its ``performance`` block. A shape stops early once its timed requests took
``--max-seconds`` (never before 5 of them), so ``n`` can be below ``--requests``. ``ingest`` posts 20,000 such documents in batches of 1,000
to an empty database and reports rows per second. Uncompressed responses are requested, except
by the shapes in ``GZIP``; ``wire_bytes`` is the body size as sent, and decompressing is not timed.
``--no-index`` serves with ``REEF_INDEX=0``. ``summary`` prints, from ``shapes/{base,candidate}-N.json``
and ``ingest/{base,candidate}-N.json`` of a results directory, the median over rounds of each
shape's p50 and p95 and of the ingest rate, and whether every round returned the same body.

``--corpus chat`` uses the chat messages of ``benchmarks.generate.ChatCorpus`` instead: ``--scale
full`` is 67,764 messages and ``small`` 6,750, in the namespaces ``chat`` and ``chat-ties``, with
the shapes of ``CHAT_SHAPES``. Those shapes may answer 503 when the query time limit ends them; the
output counts such answers in ``timeouts`` and their latency is included. ``n`` is at least 3 there.
"""

import argparse
import gzip
import hashlib
import http.client
import json
import os
import random
import statistics
import subprocess
import sys
import time
from pathlib import Path

from benchmarks.generate import (
    CHAT_DOCS,
    CHAT_READABLE,
    CHAT_SCHEMA,
    ChatCorpus,
    text_vector,
    word_count_vector,
)

ADMIN = "local-shapes-benchmark-admin"
NAMESPACE = "big"
VOCABULARY = [f"t{i}" for i in range(5000)]
WEIGHTS = [1 / (i + 1) for i in range(5000)]
CATEGORIES = ["red", "green", "blue", "black", "white"]
SCHEMA = {
    "text": {"type": "string", "full_text_search": True},
    "vec": {"type": "[384]f32", "ann": True},
}
QUERY_VECTOR = [round(((i * 37) % 200 - 100) / 100, 2) for i in range(384)]
# Shapes named after the r7 read-path report: a = one common term (over the posting budget),
# b = common plus rare term, c = BM25 with a filter, g = ANN, h = ID lookup.
SHAPES = {
    "a_bm25_common": {"rank_by": ["text", "BM25", "t0"], "limit": 10},
    "a_bm25_common_offset": {"rank_by": ["text", "BM25", "t0"], "limit": 10, "offset": 90},
    "a_bm25_common_limit_1000": {"rank_by": ["text", "BM25", "t0"], "limit": 1000},
    "bm25_mid_term": {"rank_by": ["text", "BM25", "t20"], "limit": 10},
    "b_bm25_common_and_rare": {"rank_by": ["text", "BM25", "t0 t3000"], "limit": 10},
    "c_bm25_selective_filter": {
        "rank_by": ["text", "BM25", "t0"],
        "filters": ["tag", "Eq", "tag7"],
        "limit": 10,
    },
    "c_bm25_broad_filter": {
        "rank_by": ["text", "BM25", "t0"],
        "filters": ["cat", "Eq", "red"],
        "limit": 10,
    },
    "g_ann": {"rank_by": ["vec", "ANN", QUERY_VECTOR], "limit": 10},
    "h_id_lookup": {"filters": ["id", "In", [1, 2, 3]], "rank_by": ["id", "asc"], "limit": 10},
}
COUNT = {"aggregate_by": {"n": ["Count"]}}
CAT = ["cat", "Eq", "red"]  # 20% of the documents
# Shapes added in r8: reads that scanned the namespace, multi-term BM25, large pages, a rejection.
SHAPES |= {
    "count_eq": {**COUNT, "filters": CAT},
    "count_range": {**COUNT, "filters": ["price", "Lt", 50000]},
    "count_and": {**COUNT, "filters": ["And", [CAT, ["price", "Lt", 50000]]]},
    "group_all": {**COUNT, "group_by": ["cat"]},
    "group_eq": {**COUNT, "group_by": ["tag"], "filters": CAT},
    "order_asc": {"rank_by": ["price", "asc"], "limit": 10},
    "order_desc": {"rank_by": ["price", "desc"], "limit": 10},
    "order_asc_eq": {"rank_by": ["price", "asc"], "limit": 10, "filters": CAT},
    "order_desc_eq": {"rank_by": ["price", "desc"], "limit": 10, "filters": CAT},
    "bm25_two_common": {"rank_by": ["text", "BM25", "t0 t1"], "limit": 10},
    "bm25_five_terms": {"rank_by": ["text", "BM25", "t0 t1 t2 t3 t4"], "limit": 10},
    "hybrid_rrf": {
        "queries": [
            {"rank_by": ["vec", "ANN", QUERY_VECTOR], "limit": 10},
            {"rank_by": ["text", "BM25", "t0 t3000"], "limit": 10},
        ],
        "rerank_by": ["RRF"],
        "limit": 10,
    },
    "page_1000_vectors": {
        "rank_by": ["vec", "ANN", QUERY_VECTOR],
        "limit": 1000,
        "include_attributes": True,
    },
    "page_1000_plain": {
        "rank_by": ["vec", "ANN", QUERY_VECTOR],
        "limit": 1000,
        "exclude_attributes": ["vec"],
    },
    "invalid_limit": {"rank_by": ["price", "asc"], "limit": -1},
}
# Shapes added in r9: ranges, sorts, groups and sums an ordered index can answer, deep pages, and
# (from count_not) neighbours of those paths that still read documents.
SHAPES |= {
    "count_range_1": {**COUNT, "filters": ["price", "Lt", 1000]},
    "count_range_99": {**COUNT, "filters": ["price", "Gte", 1000]},
    "count_or": {**COUNT, "filters": ["Or", [["price", "Lt", 10000], ["price", "Gt", 90000]]]},
    "sum_range_1": {"aggregate_by": {"s": ["Sum", "price"]}, "filters": ["price", "Lt", 1000]},
    "sum_all": {"aggregate_by": {"s": ["Sum", "price"], "m": ["Max", "price"]}},
    "group_tag": {**COUNT, "group_by": ["tag"]},
    "group_range": {**COUNT, "group_by": ["cat"], "filters": ["price", "Lt", 50000]},
    "group_sum": {"aggregate_by": {"s": ["Sum", "price"]}, "group_by": ["cat"]},
    "group_two": {**COUNT, "group_by": ["cat", "tag"]},
    "order_offset_1000": {"rank_by": ["price", "asc"], "limit": 10, "offset": 1000},
    "order_offset_9000": {"rank_by": ["price", "asc"], "limit": 10, "offset": 9000},
    "order_range": {"rank_by": ["price", "asc"], "limit": 10, "filters": ["price", "Gte", 50000]},
    "order_id_desc": {"rank_by": ["id", "desc"], "limit": 10},
    "order_limit_1000_vectors": {
        "rank_by": ["price", "asc"],
        "limit": 1000,
        "include_attributes": True,
    },
    "bm25_two_offset_5000": {"rank_by": ["text", "BM25", "t0 t1"], "limit": 10, "offset": 5000},
    "bm25_one_offset_5000": {"rank_by": ["text", "BM25", "t0"], "limit": 10, "offset": 5000},
    "bm25_two_limit_1000": {"rank_by": ["text", "BM25", "t0 t1"], "limit": 1000},
    "bm25_two_offset_5000_eq": {
        "rank_by": ["text", "BM25", "t0 t1"],
        "limit": 10,
        "offset": 5000,
        "filters": CAT,
    },
    "count_not": {**COUNT, "filters": ["Not", CAT]},
    "sum_not": {"aggregate_by": {"s": ["Sum", "price"]}, "filters": ["Not", CAT]},
    "order_not": {"rank_by": ["price", "asc"], "limit": 10, "filters": ["Not", CAT]},
    "order_rare": {"rank_by": ["price", "asc"], "limit": 1000, "filters": ["tag", "Eq", "tag7"]},
    "order_per": {
        "rank_by": ["price", "asc"],
        "limit": {"total": 10, "per": {"attributes": ["cat"], "limit": 2}},
    },
    "order_text": {"rank_by": ["tag", "asc"], "limit": 10},
}
SHAPES |= {f"{name}_gzip": SHAPES[name] for name in ("page_1000_vectors", "page_1000_plain")}
GZIP = {"page_1000_vectors_gzip", "page_1000_plain_gzip"}
REJECTED = {"invalid_limit"}
# Shapes of the chat corpus, one per measured row of the improvement plan's findings. IN34 is the
# permission filter an application adds to every request; it keeps about 86% of the messages.
CHAT = "chat"
CHAT_TIES = "chat-ties"
IN34 = ["channel_id", "In", CHAT_READABLE]
SENTENCE = "can you send the photos of the harbor survey to the customer today"
BM25_SENTENCE = ["text", "BM25", SENTENCE]
BM25_WORD = ["text", "BM25", "photos"]
NEWEST = {"rank_by": ["ts", "desc"], "limit": 20}
AUTHOR = ["author_id", "Eq", "p1"]
WORD = ["text", "ContainsAllTokens", "photos"]
WORD_IN34 = ["And", [IN34, WORD]]
FUZZY = ["text", "Fuzzy", "barometar", {"max_edit_distance": [{"min_query_chars": 6, "distance": 1}]}]
PHRASE = ["text", "ContainsTokenSequence", "relay mast"]
NEAREST = {"rank_by": ["vector", "ANN", [round(x, 6) for x in text_vector(SENTENCE).tolist()]]}
# Most texts lack this word, so in the chat-ties namespace they are all equally far from it.
NEAREST_WORD = {"rank_by": ["vector", "ANN", word_count_vector("password").tolist()]}
RECENT = ["Decay", ["Dist", ["Attribute", "ts"], "2026-01-01T00:00:00Z"], {"midpoint": "30d"}]
CHAT_SHAPES = {
    "newest_in34": {**NEWEST, "filters": IN34},
    "bm25_word": {"rank_by": BM25_WORD, "limit": 20},
    "bm25_word_in34": {"rank_by": BM25_WORD, "limit": 20, "filters": IN34},
    # In about one text of 60: few enough postings for a filtered search to load.
    "bm25_selective_word_in34": {"rank_by": ["text", "BM25", "harbor"], "limit": 20, "filters": IN34},
    "bm25_word_all_matches": {"rank_by": BM25_WORD, "limit": 10000},
    "bm25_sentence": {"rank_by": BM25_SENTENCE, "limit": 20},
    "bm25_sentence_in34": {"rank_by": BM25_SENTENCE, "limit": 20, "filters": IN34},
    "bm25_two_common_in34": {
        "rank_by": ["text", "BM25", "photos customer"],
        "limit": 20,
        "filters": IN34,
    },
    "bm25_single_eq": {"rank_by": BM25_SENTENCE, "limit": 20, "filters": AUTHOR},
    "bm25_and_single_eq": {"rank_by": BM25_SENTENCE, "limit": 20, "filters": ["And", [AUTHOR]]},
    "bm25_and_two_eq": {
        "rank_by": BM25_SENTENCE,
        "limit": 20,
        "filters": ["And", [AUTHOR, ["month", "Eq", "2025-06"]]],
    },
    "word_newest_in34": {**NEWEST, "filters": WORD_IN34},
    "word_rare_newest_in34": {
        **NEWEST,
        "filters": ["And", [IN34, ["text", "ContainsAllTokens", "heliograph"]]],
    },
    "phrase_newest_in34": {**NEWEST, "filters": ["And", [IN34, PHRASE]]},
    "word_count_in34": {**COUNT, "filters": WORD_IN34},
    "word_count_per_channel": {**COUNT, "group_by": ["channel_id"], "filters": WORD_IN34},
    "word_count_distinct": {
        "aggregate_by": {"n": ["CountDistinct", "thread_id"]},
        "filters": WORD_IN34,
    },
    "bm25_prefix": {"rank_by": ["text", "BM25", "barome", {"last_as_prefix": True}], "limit": 20},
    "fuzzy_filter": {**NEWEST, "filters": FUZZY},
    # Reads every document for the cheapest filter without an index: the floor of the scanning shapes.
    "scan_floor": {**NEWEST, "filters": ["kind", "Glob", "deci*"]},
    "bm25_highlight": {
        "rank_by": BM25_WORD,
        "limit": 20,
        "compute_attributes": {"snippet": ["Highlight", "text"]},
    },
    "bm25_per_thread": {
        "rank_by": BM25_WORD,
        "limit": {"total": 20, "per": {"attributes": ["thread_id"], "limit": 1}},
    },
    "bm25_decay_in34": {
        "rank_by": ["Sum", [BM25_WORD, ["Product", 2, RECENT]]],
        "limit": 20,
        "filters": IN34,
    },
    "bm25_boost_in34": {
        "rank_by": ["Sum", [BM25_WORD, ["Product", 3, ["kind", "Eq", "decision"]]]],
        "limit": 20,
        "filters": IN34,
    },
    "bm25_phrase_boost_in34": {
        "rank_by": ["Sum", [["text", "BM25", "relay mast"], ["Product", 3, PHRASE]]],
        "limit": 20,
        "filters": IN34,
    },
    "bm25_fuzzy_in34": {
        "rank_by": ["Sum", [["text", "BM25", "barometar"], FUZZY]],
        "limit": 20,
        "filters": IN34,
    },
    "multi_four_counts": {
        "queries": [
            {**COUNT, "group_by": [name], "filters": WORD_IN34}
            for name in ("channel_id", "author_id", "kind", "month")
        ]
    },
    "group_person_in34": {**COUNT, "group_by": ["author_id"], "filters": IN34},
    "group_person_month_in34": {**COUNT, "group_by": ["author_id", "month"], "filters": IN34},
    "group_day_in34": {
        **COUNT,
        "group_by": [{"day": ["DateTrunc", "day", "ts"]}],
        "filters": IN34,
    },
    "count_distinct_in34": {
        "aggregate_by": {"n": ["CountDistinct", "author_id"]},
        "filters": IN34,
    },
    "group_array_in34": {
        **COUNT,
        "group_by": [{"person": ["ForEachUnique", "participants"]}],
        "filters": IN34,
    },
    "newest_notcontains": {
        **NEWEST,
        "filters": ["And", [IN34, ["participants", "NotContains", "p1"]]],
    },
    "order_two_keys": {
        "rank_by": [["reply_count", "desc"], ["ts", "desc"]],
        "limit": 20,
        "filters": IN34,
    },
    "ann_10": {**NEAREST, "limit": 10},
    "ann_10_in34": {**NEAREST, "limit": 10, "filters": IN34},
    "ann_100_in34": {**NEAREST, "limit": 100, "filters": IN34},
    "ann_100_ties": {**NEAREST_WORD, "limit": 100, "filters": IN34},
    "ann_20_one_channel": {**NEAREST, "limit": 20, "filters": ["channel_id", "Eq", "c01"]},
}
CHAT_TIES_SHAPES = {"ann_100_ties"}
# Fewest timed requests of a shape that runs into --max-seconds; its warm-up is cut to 2 requests.
MIN_REQUESTS = 5
MIN_WARMUP = 2
CHAT_MIN_REQUESTS = 3
CHAT_MIN_WARMUP = 1


def documents(start, stop, rng):
    """Documents ``start`` to ``stop - 1`` drawn from ``rng``."""
    return [
        {
            "id": i,
            "text": " ".join(rng.choices(VOCABULARY, WEIGHTS, k=20)),
            "cat": CATEGORIES[i % 5],
            "tag": f"tag{i % 500}",
            "price": rng.randint(0, 100000),
            "vec": [round(rng.uniform(-1, 1), 4) for _ in range(384)],
        }
        for i in range(start, stop)
    ]


def write_body(rows, first):
    """An upsert request; the first one also sets the schema and the distance metric."""
    body = {"upsert_rows": rows, "distance_metric": "cosine_distance"}
    if first:
        body["schema"] = SCHEMA
    return body


def seed(db, count=50000):
    """Write ``count`` documents to namespace ``big`` of a new database through the store."""
    from reef.store import Store

    store = Store(db)
    rng = random.Random(7)
    for start in range(0, count, 2000):
        store.submit(NAMESPACE, write_body(documents(start, min(start + 2000, count), rng), start == 0))


def seed_chat(db, docs):
    """Write ``docs`` messages of each kind of chat corpus to a new database through the store."""
    from reef.store import Store

    store = Store(db)
    for name, kind in ((CHAT, "distinct"), (CHAT_TIES, "ties")):
        for rows in ChatCorpus(docs, kind=kind).batches():
            store.submit(name, chat_write(rows))


def chat_write(rows):
    """An upsert request for the chat corpus."""
    return {"upsert_rows": rows, "distance_metric": "cosine_distance", "schema": CHAT_SCHEMA}


def percentile(values, fraction):
    """Linear-interpolated percentile of ``values``."""
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


class Server:
    """A Uvicorn process serving ``db`` on ``port``, stopped on exit."""

    def __init__(self, db, port, log, no_index=False, settings=None, app="reef.api:create_app"):
        """``settings`` are extra environment variables; ``app`` is the application factory."""
        self.port = port
        env = {key: value for key, value in os.environ.items() if not key.startswith("REEF_")}
        env.update(REEF_DB=str(db), REEF_API_KEY=ADMIN)
        if no_index:
            env["REEF_INDEX"] = "0"
        env.update(settings or {})
        command = [sys.executable, "-m", "uvicorn", app, "--factory"]
        command += ["--host", "127.0.0.1", "--port", str(port), "--no-access-log"]
        self.process = subprocess.Popen(command, env=env, stderr=log)

    def __enter__(self):
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            try:
                status, headers, _ = self.request("GET", "/healthz")
                if status == 200 and headers.get("x-reef-startup") == "done":
                    return self
            except OSError:
                pass
            time.sleep(0.1)
        raise RuntimeError("server did not become ready")

    def __exit__(self, *exc):
        self.process.terminate()
        self.process.wait(timeout=60)

    @staticmethod
    def headers(encoding="identity"):
        """Headers of an authorized JSON request."""
        return {
            "Authorization": f"Bearer {ADMIN}",
            "Accept-Encoding": encoding,
            "Content-Type": "application/json",
        }

    def request(self, method, path, body=None, connection=None, encoding="identity"):
        """(status, headers, body bytes as sent) of one request, on ``connection`` when given."""
        own = connection is None
        connection = connection or http.client.HTTPConnection("127.0.0.1", self.port, timeout=600)
        headers = self.headers(encoding)
        payload = None
        if body is not None:
            payload = json.dumps(body).encode()
        # http.client sends headers and body in one send(), avoiding a Nagle/delayed-ACK stall.
        connection.request(method, path, body=payload, headers=headers)
        response = connection.getresponse()
        data = response.read()
        if own:
            connection.close()
        return response.status, dict(response.getheaders()), data


def digest(text):
    """Hash of a response body without its ``performance`` block (wall-clock timers)."""
    body = json.loads(text)
    if isinstance(body, dict):
        body.pop("performance", None)
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]


def timed(send, count, max_seconds, minimum):
    """Latencies in ms of up to ``count`` calls, stopping after ``max_seconds`` and ``minimum`` calls."""
    latencies = []
    began = time.perf_counter()
    while len(latencies) < count:
        if len(latencies) >= minimum and time.perf_counter() - began >= max_seconds:
            break
        started = time.perf_counter()
        send()
        latencies.append((time.perf_counter() - started) * 1000)
    return latencies


def chat_path(name):
    """The query route of a chat shape."""
    return f"/v2/namespaces/{CHAT_TIES if name in CHAT_TIES_SHAPES else CHAT}/query"


def measure(server, requests, warmup, only, max_seconds, chat=False):
    """Client latency summary per shape."""
    result = {}
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=600)
    least_requests = CHAT_MIN_REQUESTS if chat else MIN_REQUESTS
    least_warmup = CHAT_MIN_WARMUP if chat else MIN_WARMUP
    for name, body in (CHAT_SHAPES if chat else SHAPES).items():
        if only and name not in only:
            continue
        path = chat_path(name) if chat else f"/v2/namespaces/{NAMESPACE}/query"
        statuses = []
        encoding = "gzip" if name in GZIP else "identity"
        wanted = 400 if name in REJECTED else 200

        def send(name=name, body=body, encoding=encoding, wanted=wanted, path=path, statuses=statuses):
            status, headers, data = server.request("POST", path, body, connection, encoding)
            statuses.append(status)
            if chat and status == 503:
                return data
            if status != wanted or headers.get("content-encoding", "identity") != encoding:
                raise RuntimeError(f"{name}: {status} {headers} {data[:300]}")
            return data

        timed(send, warmup, max_seconds / 5, min(warmup, least_warmup))
        statuses.clear()
        latencies = timed(send, requests, max_seconds, min(requests, least_requests))
        timeouts = statuses.count(503)
        data = send()
        result[name] = {
            "p50": round(percentile(latencies, 0.5), 2),
            "p95": round(percentile(latencies, 0.95), 2),
            "mean": round(statistics.mean(latencies), 2),
            "n": len(latencies),
            "digest": digest(gzip.decompress(data) if name in GZIP else data),
            "wire_bytes": len(data),
        }
        if chat:
            result[name]["timeouts"] = timeouts
        print(name, result[name], flush=True)
    connection.close()
    return result


def ingest(server, count, batch):
    """Rows per second for ``count`` documents posted in batches of ``batch``."""
    rng = random.Random(11)
    bodies = [
        write_body(documents(start, min(start + batch, count), rng), start == 0)
        for start in range(0, count, batch)
    ]
    path = f"/v2/namespaces/{NAMESPACE}"
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=600)
    started = time.perf_counter()
    for body in bodies:
        status, _, text = server.request("POST", path, body, connection)
        if status != 200:
            raise RuntimeError(f"ingest: {status} {text[:300]}")
    elapsed = time.perf_counter() - started
    connection.close()
    return {
        "docs": count,
        "batch": batch,
        "seconds": round(elapsed, 3),
        "rows_per_second": round(count / elapsed, 1),
    }


def _rounds(directory, revision):
    """The JSON outputs of one revision, in round order."""
    return [json.loads(path.read_text()) for path in sorted(directory.glob(f"{revision}-*.json"))]


def summary(results):
    """Lines comparing base and candidate medians over rounds."""
    base, candidate = _rounds(results / "shapes", "base"), _rounds(results / "shapes", "candidate")
    lines = ["shape | base p50 | cand p50 | base p95 | cand p95 | same body | requests | wire bytes"]
    for name in base[0]:
        cells = []
        for stat in ("p50", "p95"):
            for runs in (base, candidate):
                cells.append(f"{statistics.median(run[name][stat] for run in runs):.1f}")
        digests = {run[name]["digest"] for run in base + candidate}
        cells.append(str(len(digests) == 1))
        for field in ("n", "wire_bytes"):  # Absent or constant in results from before r8.
            cells.append(
                " vs ".join(
                    "/".join(str(value) for value in dict.fromkeys(run[name].get(field) for run in runs))
                    for runs in (base, candidate)
                )
            )
        lines.append(" | ".join([name, *cells]))
    for revision in ("base", "candidate"):
        rates = [run["rows_per_second"] for run in _rounds(results / "ingest", revision)]
        if not rates:
            continue
        lines.append(f"ingest {revision}: median {statistics.median(rates):.1f} rows/s of {rates}")
    return lines


def main():
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["seed", "measure", "ingest", "summary"])
    parser.add_argument(
        "path",
        type=Path,
        help="database (seed, measure), empty work directory (ingest) or results directory (summary)",
    )
    parser.add_argument("out", type=Path, nargs="?")
    parser.add_argument("--port", type=int, default=19580)
    parser.add_argument("--requests", type=int, default=30)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--docs", type=int, default=20000)
    parser.add_argument("--max-seconds", type=float, default=600, help="cap per shape (measure)")
    parser.add_argument("--no-index", action="store_true", help="serve with REEF_INDEX=0 (measure)")
    parser.add_argument("--only", default="", help="comma-separated shape names")
    parser.add_argument("--corpus", choices=["big", "chat"], default="big", help="seed and measure")
    parser.add_argument("--scale", choices=list(CHAT_DOCS), default="full", help="size of --corpus chat")
    args = parser.parse_args()
    chat = args.corpus == "chat"
    if args.command == "seed":
        if chat:
            seed_chat(args.path, CHAT_DOCS[args.scale])
        else:
            seed(args.path)
        return
    if args.command == "summary":
        print("\n".join(summary(args.path)))
        return
    if args.out is None:
        parser.error("out is required")
    log_path = args.out.with_suffix(".server.log")
    with log_path.open("w") as log:
        if args.command == "measure":
            with Server(args.path, args.port, log, args.no_index) as server:
                only = set(filter(None, args.only.split(",")))
                result = measure(server, args.requests, args.warmup, only, args.max_seconds, chat)
        else:
            args.path.mkdir(parents=True, exist_ok=True)
            with Server(args.path / "ingest.db", args.port, log) as server:
                result = ingest(server, args.docs, 1000)
            print(result, flush=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
