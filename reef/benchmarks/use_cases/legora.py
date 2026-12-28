"""Replay of the Legora customer story: one namespace per legal matter, customer keys, hybrid search.

Story: https://turbopuffer.com/customers/legora. It gives 2B+ documents in 10M+ namespaces, one namespace per
matter, firm-wide namespaces, customer-managed keys, vector, BM25 and metadata filters, strong consistency, and
as plans a search across permitted matters, a pinned public corpus and embeddings of images. It gives no
dimensions, chunk sizes or query shapes. Assumed here: 256 dimensions, chunks of 120 words, 40 per document.

Start Reef with ``REEF_KEYS_FILE`` naming keys ``firm-01``, ``firm-03`` and so on to ``firm-09`` and ``rotated``.
``--restart`` names a shell command that restarts Reef and returns when it is healthy, so that cold queries are
measured. ``--pid-file`` adds the memory of the process. ``--lock`` names a file that is locked during every
timed section, for machines that others share.

The phase ``walls`` needs a server with ``REEF_AUDIT_LOG=1`` and an access file with two keys: one that may read
the namespaces of firm 00 and one that may not. ``--wall-keys`` names both, with a comma between them, and
``--audit-log`` the file.
"""

import argparse
import collections
import contextlib
import fcntl
import hashlib
import json
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import numpy as np
from turbopuffer import APIError, Turbopuffer

DIMS, FIRMS, LAWYERS, PER_DOCUMENT = 256, 10, 60, 40
KINDS = ["contract", "pleading", "email", "opinion", "due-diligence"]
WORDS = [
    a + b
    for a in "ba ke li mo nu pra sti tor vel zan".split()
    for b in "bar dex fin gol hum jat kor lem mip nos pur qua rin sol tav".split()
]
SCHEMA = {
    "id": "uint",
    "document_id": "uint",
    "vector": {"type": f"[{DIMS}]f32", "ann": True},
    "text": {"type": "string", "full_text_search": True},
    "kind": "string",
    "page": "uint",
    "language": "string",
    "signed_at": "datetime",
    "parties": "[]string",
    "boxes": {"type": "string", "filterable": False},
    "version": "uint",
}


class Matter:
    """The chunks of one matter, generated from the seed alone."""

    centres = np.random.default_rng(1).normal(size=(300, DIMS)).astype(np.float32)

    def __init__(self, number, size, name, firm):
        self.number, self.size, self.name, self.firm = number, size, name, firm
        rng = np.random.default_rng([7, number])
        topics = rng.choice(300, 25, replace=False)
        self.topic = np.repeat(topics[rng.integers(0, 25, size // 8 + 1)], 8)[:size]
        self.vectors = self.centres[self.topic] + 0.9 * rng.normal(size=(size, DIMS)).astype(np.float32)
        documents = size // PER_DOCUMENT + 1
        self.kind, self.year = rng.integers(0, 5, documents), rng.integers(2005, 2026, documents)
        self.staff = sorted(int(x) for x in rng.choice(LAWYERS, 6, replace=False))

    @property
    def encryption(self):
        """The setting of the matter's first write: the firms with odd numbers bring a key."""
        return (
            {"mode": "customer-managed", "key_name": f"firm-{self.firm:02d}"}
            if self.firm % 2
            else {"mode": "default"}
        )

    def words(self, i, count=120):
        """Text of a chunk: half of the words belong to its topic."""
        rng = np.random.default_rng([self.number, int(i)])
        common = (rng.zipf(1.4, count) - 1) % len(WORDS)
        own = (self.topic[i] * 7 + rng.integers(0, 8, count)) % len(WORDS)
        return " ".join(WORDS[own[j] if j % 2 else common[j]] for j in range(count))

    def row(self, i, version=1, marker=""):
        """One chunk as the SDK sends it, with the boxes for highlighting a citation in the source."""
        d = i // PER_DOCUMENT
        return {
            "id": i,
            "document_id": d,
            "vector": self.vectors[i].tolist(),
            "text": f"{self.words(i)} {marker}",
            "kind": KINDS[self.kind[d]],
            "page": i % PER_DOCUMENT // 3,
            "language": "en" if d % 4 else "sv",
            "signed_at": f"{self.year[d]}-03-01T00:00:00Z",
            "parties": [f"party-{d % 17}", f"party-{d % 5}"],
            "boxes": json.dumps([[72, 90 + 14 * k, 520, 103 + 14 * k] for k in range(6)]),
            "version": version,
        }

    def question(self, rng):
        """A query vector near a stored chunk, and some of its words."""
        i = int(rng.integers(self.size))
        vector = self.vectors[i] + 0.5 * rng.normal(size=DIMS).astype(np.float32)
        return vector.tolist(), " ".join(self.words(i).split()[:6])

    def scope(self, rng):
        """A filter on the metadata of documents, and the same rule as a mask."""
        kinds, year = rng.choice(5, 2, replace=False), int(rng.integers(2006, 2018))
        rule = (
            "And",
            (("kind", "In", [KINDS[k] for k in kinds]), ("signed_at", "Gte", f"{year}-01-01T00:00:00Z")),
        )
        d = np.arange(self.size) // PER_DOCUMENT
        return rule, np.isin(self.kind[d], kinds) & (self.year[d] >= year)


class Run:
    """State of one replay: clients, the lock of timed sections and the results."""

    def __init__(self, args):
        self.args, self.result, self.errors = args, {}, collections.Counter()
        self.client = Turbopuffer(base_url=args.url, api_key=args.key, max_retries=0, timeout=90)
        self.http = httpx.Client(
            base_url=args.url, headers={"Authorization": f"Bearer {args.key}"}, timeout=90
        )
        rng, big, p = np.random.default_rng(3), max(800, int(10_000 * args.scale)), args.prefix
        sizes = np.clip(rng.lognormal(3.1, 0.9, max(40, int(400 * args.scale))), 5, 400).astype(int)
        self.matters = [
            Matter(n, int(s), f"{p}firm{n % FIRMS:02d}-matter{n:05d}", n % FIRMS)
            for n, s in enumerate(sizes)
        ]
        self.shared = [Matter(90_000 + f, 120, f"{p}firm{f:02d}-knowledge", f) for f in range(FIRMS)]
        self.largest = Matter(80_000, big, f"{p}firm00-matter80000", 0)
        self.twin = Matter(80_000, big, f"{p}firm01-matter80000", 1)
        self.public = Matter(70_000, big, f"{p}public-case-law", 0)
        self.catalog = self.client.namespace(f"{p}catalog")

    @contextlib.contextmanager
    def exclusive(self):
        """Hold the lock of the shared machine during a timed section."""
        with open(self.args.lock or "/dev/null", "a") as handle:
            if self.args.lock:
                fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def namespace(self, matter):
        """The SDK object of a matter."""
        return self.client.namespace(matter.name)

    def timed(self, call):
        """Run a call and return its milliseconds and answer; count an error by its status."""
        start = time.perf_counter()
        try:
            answer = call()
        except APIError as error:
            self.errors[
                f"{getattr(error, 'status_code', None) or type(error).__name__}: {str(error)[:140]}"
            ] += 1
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


def hybrid(run, matter, rng, question=None, rule=None):
    """The search of an agent: vector and BM25 under metadata filters, fused by the server, with citations."""
    vector, text = question or matter.question(rng)
    shared = {
        "filters": rule or matter.scope(rng)[0],
        "limit": 50,
        "include_attributes": ["text", "document_id", "page", "boxes"],
    }
    return run.namespace(matter).with_raw_response.multi_query(
        queries=[
            {"rank_by": ("vector", "ANN", vector), **shared},
            {"rank_by": ("text", "BM25", text), **shared},
        ],
        rerank_by=("RRF",),
        limit=10,
    )


def load(run):
    """Backfill all matters, a catalog of the matters, and a second encrypted copy of the largest one."""
    jobs = [
        (m, i)
        for m in [*run.matters, *run.shared, run.largest, run.public]
        for i in range(0, m.size, 500)
    ]
    np.random.default_rng(5).shuffle(jobs)

    def send(job):
        return run.timed(
            lambda: run.namespace(job[0]).write(
                upsert_rows=job[1],
                schema=SCHEMA,
                distance_metric="cosine_distance",
                encryption=job[0].encryption,
            )
        )[0]

    times, seconds, done = {False: [], True: []}, 0.0, 0
    for at in range(0, len(jobs), 240):
        batch = [(m, [m.row(k) for k in range(i, min(i + 500, m.size))]) for m, i in jobs[at : at + 240]]
        with run.exclusive(), ThreadPoolExecutor(4) as pool:
            start = time.perf_counter()
            for (matter, _), took in zip(batch, pool.map(send, batch)):
                if matter.size <= 400:
                    times[bool(matter.firm % 2)].append(took)
            seconds += time.perf_counter() - start
        done += sum(len(rows) for _, rows in batch)
    run.catalog.write(
        distance_metric="cosine_distance",
        schema={"id": "string", "firm": "uint", "staff": "[]uint", "practice": "string"},
        upsert_rows=[
            {"id": m.name, "firm": m.firm, "staff": m.staff, "practice": KINDS[m.number % 5]}
            for m in run.matters
        ],
    )
    run.result["load"] = {
        "namespaces": len(run.matters) + len(run.shared) + 3,
        "chunks": done,
        "seconds": round(seconds, 1),
        "chunks_per_second": round(done / seconds),
        "matter_ms": spread(times[False]),
        "matter_with_key_ms": spread(times[True]),
    }
    with run.exclusive():
        took, _ = run.timed(
            lambda: run.namespace(run.twin).copy_from(
                source_namespace=run.largest.name, dest_encryption=run.twin.encryption
            )
        )
        run.result["load"]["copy largest to customer key ms"] = took and round(took)
        run.result["load"]["pin public ms"] = round(
            run.timed(lambda: run.namespace(run.public).update_metadata(pinning={"replicas": 2}))[0], 1
        )
    run.resources("after load")


def cold(run):
    """First search of a matter after a restart, against later ones, with and without a customer key."""
    rng, out = np.random.default_rng(11), {}
    order = [run.matters[n] for n in rng.permutation(len(run.matters))]
    with run.exclusive():
        for label, odd in (("plain", 0), ("customer key", 1)):
            some = [m for m in order if m.firm % 2 == odd][:100]
            out[f"small, {label}, first"] = spread(
                [run.timed(lambda: hybrid(run, m, rng))[0] for m in some]
            )
            out[f"small, {label}, later"] = spread(
                [run.timed(lambda: hybrid(run, m, rng))[0] for m in some for _ in range(3)]
            )
        for label, m in (
            ("largest", run.largest),
            ("largest, customer key", run.twin),
            ("public, pinned", run.public),
        ):
            out[f"{label}, first"] = round(run.timed(lambda: hybrid(run, m, rng))[0] or 0, 1)
    run.result["cold"] = out


def queries(run):
    """Warm latency of each search on the largest matter and its encrypted copy, and whether both answer the same."""
    out = run.result["warm"] = {}
    for label, m in (
        ("largest", run.largest),
        ("largest, customer key", run.twin),
        ("public, pinned", run.public),
    ):
        rng, ns = np.random.default_rng(13), run.namespace(m).with_raw_response
        shapes = {
            "hybrid + filter": lambda: hybrid(run, m, rng),
            "vector": lambda: ns.query(rank_by=("vector", "ANN", m.question(rng)[0]), limit=10),
            "vector + filter": lambda: ns.query(
                rank_by=("vector", "ANN", m.question(rng)[0]), limit=10, filters=m.scope(rng)[0]
            ),
            "bm25 + filter": lambda: ns.query(
                rank_by=("text", "BM25", m.question(rng)[1]), limit=10, filters=m.scope(rng)[0]
            ),
            "phrase": lambda: ns.query(
                rank_by=("id", "asc"),
                limit=10,
                filters=("text", "ContainsTokenSequence", " ".join(m.question(rng)[1].split()[:3])),
            ),
            "one document in order": lambda: ns.query(
                rank_by=("id", "asc"),
                limit=40,
                filters=("document_id", "Eq", int(rng.integers(m.size // PER_DOCUMENT))),
            ),
            "facets by kind": lambda: ns.query(
                aggregate_by={"n": ("Count",)},
                group_by=["kind"],
                limit=10,
                filters=("parties", "Contains", "party-3"),
            ),
        }
        with run.exclusive():
            for shape, call in shapes.items():
                call()
                answers = [run.timed(call) for _ in range(6 if m is run.twin else 40)]
                good = next((a for _, a in answers if a is not None), None)
                out[f"{label}: {shape}"] = {
                    **spread([t for t, _ in answers]),
                    "plan": good and good.headers.get("x-reef-plan"),
                }
    rng, same = np.random.default_rng(29), 0
    for _ in range(5):
        question, rule = run.largest.question(rng), run.largest.scope(rng)[0]
        one, two = (
            [r.id for r in hybrid(run, m, rng, question, rule).parse().results[0].rows]
            for m in (run.largest, run.twin)
        )
        same += one == two
    out["encrypted copy answers the same"] = f"{same} of 5"


def recall(run):
    """Recall@10 against an exact scan by the client, with and without filters, and the recall endpoint."""
    rng, out = np.random.default_rng(17), {}
    sample = [m for m in run.matters if m.size >= 20][:60]
    for label, matters in (("60 matters", sample), ("largest", [run.largest] * 60)):
        for filtered in (False, True):
            scores, wrong = [], 0
            for m in matters:
                rule, mask = m.scope(rng)
                vector, _ = m.question(rng)
                similarity = (
                    m.vectors @ np.asarray(vector, np.float32) / np.linalg.norm(m.vectors, axis=1)
                )
                allowed = np.flatnonzero(mask) if filtered else np.arange(m.size)
                best = set(allowed[np.argsort(-similarity[allowed])[:10]].tolist())
                rows = (
                    run.namespace(m)
                    .query(
                        rank_by=("vector", "ANN", vector),
                        limit=10,
                        **({"filters": rule} if filtered else {}),
                    )
                    .rows
                )
                scores += [len(best & {r.id for r in rows}) / len(best)] if best else []
                wrong += len({r.id for r in rows} - set(allowed.tolist()))
            out[f"{label}{' + filter' if filtered else ''}"] = {
                "recall_at_10": round(float(np.mean(scores)), 4),
                "rows_outside_filter": wrong,
            }
    out["endpoint avg_recall"] = run.namespace(run.largest).recall(num=20, top_k=10).avg_recall
    run.result["recall"] = out


def across(run):
    """The planned ethical search: find the matters of a lawyer in the catalog, then search each, 8 at once."""
    rng, total, count, outside = np.random.default_rng(31), [], [], 0
    by_name = {m.name: m for m in run.matters}
    with run.exclusive(), ThreadPoolExecutor(8) as pool:
        for _ in range(30):
            lawyer, firm = int(rng.integers(LAWYERS)), int(rng.integers(FIRMS))
            question = run.matters[int(rng.integers(len(run.matters)))].question(rng)
            start = time.perf_counter()
            rows = run.catalog.query(
                rank_by=("id", "asc"),
                limit=20,
                filters=("And", (("firm", "Eq", firm), ("staff", "Contains", lawyer))),
            ).rows
            answers = list(
                pool.map(
                    lambda r: run.timed(
                        lambda: hybrid(run, by_name[r.id], None, question, ("kind", "NotEq", "email"))
                    )[1],
                    rows,
                )
            )
            total.append((time.perf_counter() - start) * 1000)
            count.append(sum(a is not None for a in answers))
            outside += sum(lawyer not in by_name[r.id].staff or by_name[r.id].firm != firm for r in rows)
    run.result["across matters"] = {
        "whole_search_ms": spread(total),
        "matters_per_search": round(float(np.mean(count)), 1),
        "matters_not_permitted": outside,
    }


def walls(run):
    """Read a matter with a key inside the ethical wall and one outside; what does the audit log say?"""
    if not run.args.wall_keys or not run.args.audit_log:
        run.result["ethical wall"] = "skipped, needs --wall-keys and --audit-log"
        return
    names, statuses = {}, {}
    for side, key in zip(("inside", "outside"), run.args.wall_keys.split(","), strict=True):
        names[hashlib.sha256(key.encode()).hexdigest()[:16]] = side
        answer = httpx.post(
            f"{run.args.url}/v2/namespaces/{run.largest.name}/query",
            headers={"Authorization": f"Bearer {key}"},
            json={"rank_by": ["id", "asc"], "limit": 1},
        )
        statuses[side] = answer.status_code
    lines = [json.loads(line) for line in Path(run.args.audit_log).read_text().splitlines()]
    logged = {
        names[line["key"]]: line["status"]
        for line in lines
        if line.get("key") in names and line["namespace"] == run.largest.name
    }
    run.result["ethical wall"] = {"answered": statuses, "logged": logged, "equal": statuses == logged}


def clients(run, readers, writers, seconds, only=None):
    """Closed-loop agents that search, beside an ingest that uploads a document and searches for it at once."""
    reads, writes, fresh, lost, before = [], [], [], [], run.errors.copy()

    def pick(rng):
        return only or run.matters[int(len(run.matters) * rng.random() ** 2)]

    def read(number):
        rng = np.random.default_rng([19, number])
        while time.monotonic() < stop:
            m = pick(rng) if rng.random() < 0.8 or only else run.largest
            reads.append(run.timed(lambda: hybrid(run, m, rng))[0])

    def write(number):
        rng = np.random.default_rng([23, number])
        while time.monotonic() < stop:
            m, marker, base = (
                pick(rng),
                f"new{rng.integers(1 << 40):x}",
                int(rng.integers(1 << 40)) << 10,
            )
            rows = [
                {**m.row(k % m.size, marker=marker), "id": base + k, "document_id": base}
                for k in range(20)
            ]
            start = time.perf_counter()
            took, answer = run.timed(lambda: run.namespace(m).write(upsert_rows=rows))
            writes.append(took)
            if answer:
                _, seen = run.timed(
                    lambda: run.namespace(m).query(rank_by=("text", "BM25", marker), limit=20)
                )
                fresh.append((time.perf_counter() - start) * 1000)
                lost.extend([marker] if seen is not None and len(seen.rows) != 20 else [])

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
    return {
        "searches_per_second": round(sum(r is not None for r in reads) / took, 1),
        "search_ms": spread(reads),
        "uploads_per_second": round(sum(w is not None for w in writes) / took, 1),
        "upload_ms": spread(writes),
        "upload_then_found_ms": spread(fresh),
        "uploads_not_found": len(lost),
        "errors": dict(run.errors - before),
    }


def mixed(run):
    """The same traffic with more clients, then many agents on one hot matter, without and with a customer key."""
    out = run.result["mixed"] = {}
    for label, readers, writers, only in (
        ("4 agents", 4, 0, None),
        ("4 agents, 2 uploads", 4, 2, None),
        ("16 agents, 2 uploads", 16, 2, None),
        ("8 agents, one hot matter", 8, 0, run.largest),
        ("8 agents, one hot matter, customer key", 8, 0, run.twin),
    ):
        with run.exclusive():
            out[label] = clients(run, readers, writers, 12, only)
        run.resources(f"after {label}")


def upkeep(run):
    """New versions, retention, key rotation by copy, listing, and closing of matters."""
    out, ns, twin = {}, run.namespace(run.largest), run.namespace(run.twin)
    with run.exclusive():
        for label, space in (("", ns), (", customer key", twin)):
            out[f"replace a document{label}"] = spread(
                [
                    run.timed(
                        lambda: space.write(
                            delete_by_filter=("document_id", "Eq", d),
                            upsert_rows=[
                                run.largest.row(d * PER_DOCUMENT + k, 2) for k in range(PER_DOCUMENT)
                            ],
                        )
                    )[0]
                    for d in range(8)
                ]
            )
            out[f"delete a document{label}"] = spread(
                [
                    run.timed(lambda: space.write(delete_by_filter=("document_id", "Eq", d)))[0]
                    for d in range(8, 16)
                ]
            )
        rotated = run.client.namespace(f"{run.twin.name}-rotated")
        took, _ = run.timed(
            lambda: rotated.copy_from(
                source_namespace=run.twin.name,
                dest_encryption={"mode": "customer-managed", "key_name": "rotated"},
            )
        )
        out["rotate key by copy ms"] = took and round(took)
        out["metadata after rotation"] = took and rotated.metadata().encryption.to_dict()
        start = time.perf_counter()
        out["list one firm"] = {
            "namespaces": len(list(run.client.namespaces(prefix=f"{run.args.prefix}firm03-"))),
            "ms": round((time.perf_counter() - start) * 1000, 1),
        }
        out["close a matter"] = spread(
            [run.timed(lambda: run.namespace(m).delete_all())[0] for m in run.matters[-40:]]
        )
        out["delete the rotated copy ms"] = round(run.timed(rotated.delete_all)[0] or 0)
    images = run.client.namespace(f"{run.args.prefix}images")
    m, turn = run.largest, lambda v: np.roll(v, 1).tolist()
    images.write(
        distance_metric="cosine_distance",
        schema={**SCHEMA, "image": {"type": f"[{DIMS}]f32", "ann": True}},
        upsert_rows=[{**m.row(i), "image": turn(m.vectors[i])} for i in range(300)],
    )
    out["second vector column finds its own"] = (
        images.query(rank_by=("image", "ANN", turn(m.vectors[7])), limit=1).rows[0].id == 7
    )
    run.result["upkeep"] = out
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
        help="1.0 is 400 matters and three namespaces of 10,000 chunks",
    )
    parser.add_argument("--prefix", default="legora-")
    parser.add_argument("--restart", help="shell command that restarts Reef")
    parser.add_argument("--pid-file")
    parser.add_argument("--lock")
    parser.add_argument("--wall-keys")
    parser.add_argument("--audit-log")
    steps = {
        "load": load,
        "cold": cold,
        "queries": queries,
        "recall": recall,
        "across": across,
        "walls": walls,
        "mixed": mixed,
        "upkeep": upkeep,
        "clean": clean,
    }
    parser.add_argument("--phases", default=",".join(steps))
    run = Run(parser.parse_args())
    for phase in run.args.phases.split(","):
        if phase == "cold" and run.args.restart:
            subprocess.run(run.args.restart, shell=True, check=True, stdout=subprocess.DEVNULL)
            run.resources("after restart")
        steps[phase](run)
        print(f"{phase} done", flush=True, file=sys.stderr)
    print(json.dumps({**run.result, "errors": dict(run.errors)}, indent=1))


if __name__ == "__main__":
    main()
