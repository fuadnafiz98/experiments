"""Replay of the Kepler customer story: verifiable answers from public filings and private documents.

Story: https://turbopuffer.com/customers/kepler. It gives 100M+ documents, 14k+ companies, one shared namespace
of 100M+ public documents, namespaces of organizations and users (often a few dozen documents), hybrid search fused
with RRF, an external reranker that keeps 20, a verifier that reads the chunks around a hit, 85 ms p90, 940 ms p99
and 1.2 s at most; pinning and customer keys are plans. It gives no dimensions, chunk sizes or query rates. Assumed
here: 256 dimensions, chunks of about 110 words, 40 chunks per filing, and six parallel searches per question.

Start Reef with ``REEF_KEYS_FILE`` naming the key ``org-key``. ``--restart`` is a shell command that restarts Reef
and returns when it is healthy, for cold queries. ``--pid-file`` adds the memory of the process. ``--lock`` names a
file that is locked during every timed section, for machines that others share.
"""

import argparse
import contextlib
import fcntl
import json
import re
import subprocess
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import numpy as np
from turbopuffer import APIError, Turbopuffer

DIMS, PER_FILING, PER_COMPANY = 256, 40, 15
FORMS = ["10-K", "10-Q", "8-K", "transcript", "ir-presentation"]
ITEMS = [
    "revenue",
    "operating income",
    "net income",
    "free cash flow",
    "gross margin",
    "capital expenditure",
]
WORDS = [
    a + b
    for a in "ba ke li mo nu pra sti tor vel zan".split()
    for b in "bar dex fin gol hum jat kor lem mip nos pur qua rin sol tav".split()
]
HIDDEN = {"type": "string", "filterable": False}
TEXT = {"type": "string", "full_text_search": True, "filterable": False}
SCHEMA = {
    "id": "uint",
    "vector": {"type": f"[{DIMS}]f32", "ann": True},
    "text": TEXT,
    "title": TEXT,
    "ticker": "string",
    "form": "string",
    "year": "uint",
    "creator": "string",
    "filing": "uint",
    "chunk": "uint",
    "filed_at": "datetime",
    "url": HIDDEN,
}


class Corpus:
    """The chunks of one namespace, made from the seed alone: neighbouring chunks of a filing share a topic."""

    centres = np.random.default_rng(1).normal(size=(2000, DIMS)).astype(np.float32)

    def __init__(self, number, size, name, encryption=None):
        self.number, self.size, self.name, self.encryption = number, size, name, encryption
        rng = np.random.default_rng([7, number])
        self.filings = (size + PER_FILING - 1) // PER_FILING
        self.companies = max(1, self.filings // PER_COMPANY)
        self.topic = np.repeat(rng.integers(0, 2000, size // 5 + 1), 5)[:size]
        self.vectors = self.centres[self.topic] + 0.8 * rng.normal(size=(size, DIMS)).astype(np.float32)
        self.figure = rng.integers(10_000, 10_000_000, size) / 10
        self.company = np.arange(self.filings) % self.companies
        self.year, self.form = (
            2016 + np.arange(self.filings) // self.companies % 10,
            rng.integers(0, 5, self.filings),
        )

    def ticker(self, i):
        """The company of a chunk."""
        return f"T{self.company[i // PER_FILING]:04d}"

    def fact(self, i):
        """The line item that only this chunk states."""
        return f"{ITEMS[i % 6]} of ${self.figure[i]:,.1f} million"

    def text(self, i):
        """Prose of the topic with the line item in its middle."""
        rng = np.random.default_rng([self.number, i])
        common, own = (
            (rng.zipf(1.4, 100) - 1) % len(WORDS),
            (self.topic[i] * 7 + rng.integers(0, 8, 100)) % len(WORDS),
        )
        words = [WORDS[own[j] if j % 2 else common[j]] for j in range(100)]
        year = self.year[i // PER_FILING]
        return " ".join(
            [*words[:50], f"{self.ticker(i)} reported {self.fact(i)} in fiscal {year}.", *words[50:]]
        )

    def row(self, i, note=""):
        """One chunk as the SDK sends it."""
        f = i // PER_FILING
        return {
            "id": i,
            "vector": self.vectors[i],
            "text": self.text(i) + note,
            "ticker": self.ticker(i),
            "form": FORMS[self.form[f]],
            "title": f"{self.ticker(i)} {FORMS[self.form[f]]} {self.year[f]}",
            "year": int(self.year[f]),
            "creator": f"analyst-{f % 7}",
            "filing": f,
            "chunk": i % PER_FILING,
            "filed_at": f"{self.year[f]}-{f % 12 + 1:02d}-15T00:00:00Z",
            "url": f"https://example.com/filings/{f}",
        }

    def question(self, rng):
        """A chunk that holds the answer, a query vector near it, and the words an analyst would type."""
        i = int(rng.integers(self.size))
        vector = self.vectors[i] + 0.5 * rng.normal(size=DIMS).astype(np.float32)
        words = self.text(i).split()
        return i, vector, f"{ITEMS[i % 6]} {self.year[i // PER_FILING]} {words[1]} {words[3]} {words[5]}"

    def filters(self, i):
        """Filters of growing width that all admit chunk i, as query filters and as masks."""
        f = np.arange(self.size) // PER_FILING
        ticker, year, form = (
            self.ticker(i),
            int(self.year[i // PER_FILING]),
            FORMS[self.form[i // PER_FILING]],
        )
        return {
            "company": (("ticker", "Eq", ticker), self.company[f] == self.company[i // PER_FILING]),
            "form and years": (
                ("And", (("form", "Eq", form), ("year", "Gte", year - 1), ("year", "Lte", year + 1))),
                (self.form[f] == self.form[i // PER_FILING]) & (abs(self.year[f] - year) <= 1),
            ),
        }


def spread(values):
    """Percentiles in milliseconds."""
    values = [v for v in values if v is not None]
    if not values:
        return {"n": 0}
    p50, p90, p95, p99 = (round(float(x), 1) for x in np.percentile(values, [50, 90, 95, 99]))
    return {
        "n": len(values),
        "p50": p50,
        "p90": p90,
        "p95": p95,
        "p99": p99,
        "max": round(max(values), 1),
    }


class Run:
    """State of one replay: clients, the namespaces, the lock of timed sections and the results."""

    def __init__(self, args):
        self.args, self.result, self.errors, s, p = args, {}, Counter(), args.scale, args.prefix
        self.client = Turbopuffer(base_url=args.url, api_key=args.key, timeout=90)
        self.http = httpx.Client(
            base_url=args.url, headers={"Authorization": f"Bearer {args.key}"}, timeout=90
        )
        self.public = Corpus(1, int(120_000 * s), f"{p}sec-filings")
        self.calls = Corpus(2, int(20_000 * s), f"{p}transcripts")
        key = {"mode": "customer-managed", "key_name": "org-key"}
        self.orgs = [
            Corpus(100 + n, 400, f"{p}org-{n:03d}", key if n % 4 == 0 else None)
            for n in range(max(8, int(40 * s)))
        ]
        self.users = [
            Corpus(10_000 + n, 12 + n * 7 % 49, f"{p}user-{n:05d}") for n in range(max(20, int(600 * s)))
        ]

    @contextlib.contextmanager
    def exclusive(self):
        """Hold the lock of the shared machine during a timed section."""
        with open(self.args.lock or "/dev/null", "a") as handle:
            if self.args.lock:
                fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def ns(self, corpus):
        """The SDK object of a namespace."""
        return self.client.namespace(corpus.name)

    def timed(self, call):
        """Milliseconds and answer of a call; an error is counted by its status."""
        start = time.perf_counter()
        try:
            answer = call()
        except APIError as error:
            self.errors[
                f"{getattr(error, 'status_code', None) or type(error).__name__}: {str(error)[:140]}"
            ] += 1
            return None, None
        return (time.perf_counter() - start) * 1000, answer

    def metric(self, name):
        """One gauge or counter of Reef."""
        found = re.search(rf"^{name} (\S+)", self.http.get("/metrics").text, re.M)
        return float(found[1]) if found else None

    def resources(self, label):
        """Memory of Reef and size of its database."""
        entry = {
            k: round((self.metric(f"reef_{k}_bytes") or 0) / 1e6, 1)
            for k in ("database", "wal", "vector_cache")
        }
        if self.args.pid_file:
            status = Path("/proc", Path(self.args.pid_file).read_text().strip(), "status").read_text()
            entry |= {
                k: round(int(re.search(rf"{v}:\s+(\d+)", status)[1]) / 1000, 1)
                for k, v in (("rss", "VmRSS"), ("rss_peak", "VmHWM"))
            }
        self.result.setdefault("resources_mb", {})[label] = entry


def hybrid(run, corpus, vector, text, rule=None, candidates=50, limit=50):
    """The search tool of an agent: vector and BM25 over the same filter, fused by the server."""
    shared = {
        "limit": candidates,
        "include_attributes": ["text", "title", "filing", "chunk", "url"],
        **({"filters": rule} if rule else {}),
    }
    fields = ("Sum", (("Product", 2, ("title", "BM25", text)), ("text", "BM25", text)))
    return run.ns(corpus).with_raw_response.multi_query(
        queries=[{"rank_by": ("vector", "ANN", vector), **shared}, {"rank_by": fields, **shared}],
        rerank_by=("RRF",),
        limit=limit,
    )


def load(run):
    """Backfill every namespace with four uploaders; the lock is given back after at most 70 seconds."""
    corpora = [run.public, run.calls, *run.orgs, *run.users]
    jobs = [(c, i) for c in corpora for i in range(0, c.size, 500)]
    np.random.default_rng(5).shuffle(jobs)
    big, small = [], []
    busy, rows, rates = 0.0, 0, []

    def send(batch):
        """Write one prepared batch."""
        corpus, data = batch
        extra = {"encryption": corpus.encryption} if corpus.encryption else {}
        return run.timed(
            lambda: run.ns(corpus).write(
                upsert_rows=data, schema=SCHEMA, distance_metric="cosine_distance", **extra
            )
        )[0]

    while jobs:
        ready = [(c, [c.row(k) for k in range(i, min(i + 500, c.size))]) for c, i in jobs[:110]]
        jobs = jobs[110:]
        with run.exclusive(), ThreadPoolExecutor(4) as pool:
            start = time.perf_counter()
            for (corpus, data), took in zip(ready, pool.map(send, ready)):
                (big if corpus.size > 5000 else small).append(took)
            seconds = time.perf_counter() - start
        busy, rows = busy + seconds, rows + sum(len(d) for _, d in ready)
        rates.append(round(sum(len(d) for _, d in ready) / seconds))
    run.result["load"] = {
        "namespaces": len(corpora),
        "chunks": rows,
        "seconds": round(busy, 1),
        "chunks_per_second": round(rows / busy),
        "rate_by_slice": rates,
        "batch_of_500_ms": spread(big),
        "private_namespace_ms": spread(small),
    }
    run.resources("after load")


def cold(run):
    """First searches after a restart, without and with a warm hint, against later ones."""
    out = run.result["cold"] = {}
    with run.exclusive():
        for hint in (False, True):
            if run.args.restart:
                subprocess.run(run.args.restart, shell=True, check=True, stdout=subprocess.DEVNULL)
            rng, plain, first = np.random.default_rng(11), [o for o in run.orgs if not o.encryption], []
            if hint:
                out["hint for the shared namespace ms"] = round(
                    run.timed(lambda: run.ns(run.public).hint_cache_warm())[0], 1
                )
                time.sleep(8)
            for _ in range(6):
                i, vector, text = run.public.question(rng)
                first.append(
                    run.timed(
                        lambda: hybrid(
                            run, run.public, vector, text, run.public.filters(i)["form and years"][0]
                        )
                    )[0]
                )
            out[f"shared, first six{', hinted' if hint else ''}"] = [round(x or -1, 1) for x in first]
            for label, group in (("users", run.users[:120]), ("organizations", plain[:25])):
                for turn in ("first", "second") if not hint else ():
                    asked = [(c, *c.question(rng)[1:]) for c in group]
                    out[f"{label}, {turn}"] = spread(
                        [run.timed(lambda: hybrid(run, c, v, t))[0] for c, v, t in asked]
                    )
            run.resources(f"after cold{', hinted' if hint else ''}")


def shapes(run, corpus, rng):
    """Every kind of search the story names, on one namespace."""

    def ask(rule=None, **options):
        i, vector, text = corpus.question(rng)
        return hybrid(run, corpus, vector, text, rule and corpus.filters(i)[rule][0], **options)

    ns, pick = run.ns(corpus).with_raw_response, lambda: int(rng.integers(corpus.size))
    return {
        "hybrid": ask,
        "hybrid, one company": lambda: ask("company"),
        "hybrid, form and years": lambda: ask("form and years"),
        "vector": lambda: ns.query(rank_by=("vector", "ANN", corpus.question(rng)[1]), limit=20),
        "bm25": lambda: ns.query(rank_by=("text", "BM25", corpus.question(rng)[2]), limit=20),
        "at most 3 per filing": lambda: ns.query(
            rank_by=("text", "BM25", corpus.question(rng)[2]),
            limit={"total": 20, "per": {"attributes": ["filing"], "limit": 3}},
        ),
        "exact phrase of a figure": lambda: ns.query(
            rank_by=("id", "asc"),
            limit=20,
            filters=("text", "ContainsTokenSequence", corpus.fact(pick())),
        ),
        "verifier: chunks around a hit": lambda: around(run, corpus, pick()),
        "newest of a company": lambda: ns.query(
            rank_by=("filed_at", "desc"), limit=20, filters=("ticker", "Eq", corpus.ticker(pick()))
        ),
        "coverage by form and year": lambda: ns.query(
            aggregate_by={"n": ("Count",), "filings": ("CountDistinct", "filing")},
            group_by=["form", "year"],
            limit=100,
        ),
    }


def around(run, corpus, i, width=2):
    """The chunks next to a hit, in reading order."""
    rule = (
        "And",
        (
            ("filing", "Eq", i // PER_FILING),
            ("chunk", "Gte", i % PER_FILING - width if i % PER_FILING >= width else 0),
            ("chunk", "Lte", i % PER_FILING + width),
        ),
    )
    return run.ns(corpus).with_raw_response.query(
        rank_by=("chunk", "asc"), limit=5, filters=rule, include_attributes=["text", "chunk"]
    )


def warm(run):
    """Latency of each search, one at a time, on the shared, a plain and an encrypted private namespace, then pinned."""
    out = run.result["warm_ms"] = {}

    def measure(label, corpus, only=""):
        """Time every shape whose name holds the given words, for at most five seconds each."""
        for name, call in shapes(run, corpus, np.random.default_rng(13)).items():
            if only in name:
                run.timed(call)
                answers, stop = [], time.monotonic() + 5
                while len(answers) < 30 and time.monotonic() < stop:
                    answers.append(run.timed(call))
                plan = next((a.headers.get("x-reef-plan") for _, a in answers if a is not None), None)
                out[f"{label}: {name}"] = {**spread([t for t, _ in answers]), "plan": plan}

    pin = run.ns(run.public).update_metadata
    with run.exclusive():
        measure("shared", run.public)
    with run.exclusive():
        measure("organization", run.orgs[1])
        measure("organization with key", run.orgs[0])
        pin(pinning={"replicas": 2})
        measure("pinned", run.public, "hybrid")
        out["pinning status"] = str(run.ns(run.public).metadata().pinning)
        pin(pinning=None)
    run.resources("after warm")


def accuracy(run):
    """Recall@10 against an exact scan by the client, and how often the source of a figure is found."""
    out = run.result["accuracy"] = {}
    rng = np.random.default_rng(17)
    for corpus, label in ((run.public, "shared"), (run.calls, "transcripts")):
        unit = corpus.vectors / np.linalg.norm(corpus.vectors, axis=1, keepdims=True)
        for rule in (None, "company", "form and years"):
            scores, outside = [], 0
            for _ in range(40):
                i, vector, _ = corpus.question(rng)
                clause, mask = corpus.filters(i)[rule] if rule else (None, np.ones(corpus.size, bool))
                allowed = np.flatnonzero(mask)
                best = set(allowed[np.argsort(-(unit[allowed] @ vector))[:10]].tolist())
                rows = (
                    run.ns(corpus)
                    .query(
                        rank_by=("vector", "ANN", vector),
                        limit=10,
                        **({"filters": clause} if rule else {}),
                    )
                    .rows
                )
                scores.append(len(best & {r.id for r in rows}) / len(best))
                outside += sum(not mask[r.id] for r in rows)
            out[f"{label}{', ' + rule if rule else ''}"] = {
                "recall_at_10": round(float(np.mean(scores)), 4),
                "rows_outside_filter": outside,
            }
    out["recall endpoint"] = run.ns(run.public).recall(num=10, top_k=10).avg_recall
    found = Counter()
    for _ in range(40):
        i, vector, text = run.public.question(rng)
        rule = run.public.filters(i)["company"][0]
        number = f"{run.public.figure[i]:,.1f}"
        found["figure is first by BM25"] += [
            r.id
            for r in run.ns(run.public)
            .query(rank_by=("text", "BM25", number), limit=1, filters=rule)
            .rows
        ] == [i]
        found["source in the fused 20"] += i in {
            r.id for r in hybrid(run, run.public, vector, text, rule, limit=20).parse().results[0].rows
        }
        found["figure by phrase, whole corpus"] += [
            r.id
            for r in run.ns(run.public)
            .query(
                rank_by=("id", "asc"),
                limit=5,
                filters=("text", "ContainsTokenSequence", run.public.fact(i)),
            )
            .rows
        ] == [i]
        found["neighbours complete"] += [r.chunk for r in around(run, run.public, i).parse().rows] == [
            c for c in range(i % PER_FILING - 2, i % PER_FILING + 3) if 0 <= c < PER_FILING
        ]
    out["of 40"] = dict(found)


def answer(run, pool, rng, times):
    """One question: six searches at once, a merge to 20 as the external reranker does, and five verifier reads."""
    org, user = run.orgs[int(rng.integers(len(run.orgs)))], run.users[int(rng.integers(len(run.users)))]
    i, vector, text = run.public.question(rng)
    rules = run.public.filters(i)
    plan = [
        (run.public, vector, rules["company"][0]),
        (run.public, vector, rules["form and years"][0]),
        (run.public, vector + 0.3 * rng.normal(size=DIMS).astype(np.float32), None),
        (run.calls, vector, None),
        (org, vector, None),
        (user, vector, None),
    ]
    start = time.perf_counter()
    answers = list(
        pool.map(lambda p: (p[0], run.timed(lambda: hybrid(run, p[0], p[1], text, p[2]).parse())), plan)
    )
    times.extend(took for _, (took, _) in answers)
    merged = sorted(
        ((r["$dist"], c, r.id) for c, (_, a) in answers if a for r in a.results[0].rows),
        key=lambda x: -x[0],
    )[:20]
    times.extend(
        t
        for t, _ in pool.map(
            lambda hit: run.timed(lambda: around(run, hit[1], hit[2]).parse()), merged[:5]
        )
    )
    return (time.perf_counter() - start) * 1000


def traffic(run):
    """Questions of 1, 2, 4 and 8 analysts at once, the last two again beside a stream of new filings."""
    out = run.result["traffic"] = {}

    def level(analysts, feeds):
        """Fourteen seconds of questions, and of new filings if asked for."""
        whole, single, writes, fresh, lost, before = [], [], [], [], [], run.errors.copy()
        refused, corpus = run.metric("reef_queries_rejected_total") or 0, run.public

        def ask(n):
            """An analyst who asks without a pause."""
            rng = np.random.default_rng([19, analysts, n])
            with ThreadPoolExecutor(6) as pool:
                while time.monotonic() < stop:
                    whole.append(answer(run, pool, rng, single))

        def feed():
            """New filings of 40 chunks, each searched for right after its write."""
            rng = np.random.default_rng([23, analysts])
            while time.monotonic() < stop:
                base, mark = int(rng.integers(1 << 30)) * 1000 + 10**9, f"mark{rng.integers(1 << 40):x}"
                rows = [
                    {**corpus.row(k), "id": base + k, "filing": base, "text": f"{corpus.text(k)} {mark}"}
                    for k in range(PER_FILING)
                ]
                start = time.perf_counter()
                writes.append(run.timed(lambda: run.ns(corpus).write(upsert_rows=rows))[0])
                seen = run.timed(
                    lambda: run.ns(corpus).query(rank_by=("text", "BM25", mark), limit=PER_FILING)
                )[1]
                fresh.append((time.perf_counter() - start) * 1000)
                lost.extend([mark] if seen is not None and len(seen.rows) != PER_FILING else [])

        begin = time.monotonic()
        stop = begin + 14
        threads = [threading.Thread(target=ask, args=(n,)) for n in range(analysts)] + [
            threading.Thread(target=feed) for _ in range(feeds)
        ]
        [t.start() for t in threads]
        [t.join() for t in threads]
        took = time.monotonic() - begin
        out[f"{analysts} analysts{', new filings' if feeds else ''}"] = {
            "searches_per_second": round(sum(t is not None for t in single) / took, 1),
            "search_ms": spread(single),
            "question_ms": spread(whole),
            "refused_by_server_429": (run.metric("reef_queries_rejected_total") or 0) - refused,
            "errors_after_sdk_retries": dict(run.errors - before),
            **(
                {
                    "filing_write_ms": spread(writes),
                    "written_then_found_ms": spread(fresh),
                    "not_found": len(lost),
                }
                if feeds
                else {}
            ),
        }

    for group in (((1, 0), (2, 0), (4, 0)), ((8, 0), (1, 1), (4, 1))):
        with run.exclusive():
            [level(*pair) for pair in group]
    run.resources("after traffic")


def upkeep(run):
    """Amended filings, tenants that come and go, listing, a customer key added by copy, and export."""
    out, ns, corpus = run.result.setdefault("upkeep", {}), run.ns(run.public), run.public

    def amend(f):
        """Milliseconds to replace the chunks of one filing by filter."""
        rows = [corpus.row(f * PER_FILING + k, " restated") for k in range(PER_FILING)]
        return run.timed(lambda: ns.write(delete_by_filter=("filing", "Eq", f), upsert_rows=rows))[0]

    def newer(f):
        """Milliseconds to patch the chunks of one filing by filter."""
        patch = {"filters": ("filing", "Eq", f), "patch": {"creator": "restated"}}
        return run.timed(lambda: ns.write(patch_by_filter=patch))[0]

    org, prefix = run.orgs[1], run.args.prefix
    with run.exclusive():
        out["replace an amended filing by filter ms"] = spread([amend(f) for f in range(6)])
        out["patch a filing by filter ms"] = spread([newer(f) for f in range(6, 12)])
        out["delete a filing by ids ms"] = spread(
            [
                run.timed(lambda: ns.write(deletes=list(range(f * PER_FILING, (f + 1) * PER_FILING))))[0]
                for f in range(12, 18)
            ]
        )
        keyed = run.client.namespace(f"{org.name}-keyed")
        out["organization moves to its key by copy ms"] = round(
            run.timed(
                lambda: keyed.copy_from(
                    source_namespace=org.name,
                    dest_encryption={"mode": "customer-managed", "key_name": "org-key"},
                )
            )[0]
            or -1,
            1,
        )
        took, names = run.timed(lambda: [n.id for n in run.client.namespaces(prefix=f"{prefix}user-")])
        out["list users"] = {"namespaces": len(names), "ms": round(took, 1)}
        out["delete a user ms"] = spread([run.timed(run.ns(u).delete_all)[0] for u in run.users[-20:]])
        start, last, count = time.perf_counter(), None, 0
        while (
            page := run.ns(run.calls)
            .query(
                rank_by=("id", "asc"),
                limit=2000,
                include_attributes=True,
                **({"filters": ("id", "Gt", last)} if last is not None else {}),
            )
            .rows
        ):
            last, count = page[-1].id, count + len(page)
        out["export"] = {"chunks": count, "per_second": round(count / (time.perf_counter() - start))}
    run.resources("after upkeep")


def clean(run):
    """Delete everything the replay made."""
    for item in run.client.namespaces(prefix=run.args.prefix):
        run.client.namespace(item.id).delete_all()


def main():
    """Run the phases in order and print the results as JSON."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--url", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument(
        "--scale",
        type=float,
        default=1.0,
        help="1.0 is 120,000 public chunks, 40 organizations and 600 users",
    )
    parser.add_argument("--prefix", default="kepler-")
    parser.add_argument("--restart", help="shell command that restarts Reef")
    parser.add_argument("--pid-file")
    parser.add_argument("--lock")
    steps = {
        "load": load,
        "cold": cold,
        "warm": warm,
        "accuracy": accuracy,
        "traffic": traffic,
        "upkeep": upkeep,
        "clean": clean,
    }
    parser.add_argument("--phases", default=",".join(steps))
    run = Run(parser.parse_args())
    for phase in run.args.phases.split(","):
        steps[phase](run)
        print(json.dumps({phase: "done", **run.result}), flush=True, file=sys.stderr)
    print(json.dumps({**run.result, "errors": dict(run.errors)}, indent=1))


if __name__ == "__main__":
    main()
