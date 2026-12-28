"""Replay an e-mail search workload with one namespace per inbox against a Reef server.

Modelled on https://turbopuffer.com/customers/superhuman: a bulk migration of embedded e-mails,
new e-mails that must be searchable at once, hybrid multi-queries fused by the client, a warm hint
when the search window opens, classification and auto-archive beside the searches, a morning peak
of writes, and inboxes that come and go. Data are synthetic and depend only on the seed, so a later
run with `--phases cold` can query what an earlier run stored, after a restart of the server.
Prints one JSON object. `--lock` names a file that is locked while something is timed.
"""

import argparse
import contextlib
import fcntl
import json
import multiprocessing
import random
import re
import statistics
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import numpy as np
from turbopuffer import Turbopuffer

DIMS = 256
TOPICS = 60
NOW = datetime(2026, 6, 1, tzinfo=UTC)
PHASES = "load,load_large,fresh+query,concurrent,morning,features+tenants"
FIELDS = ["subject", "sender", "timestamp", "body"]
TEXT = {"type": "string", "full_text_search": True, "filterable": False}
SCHEMA = {
    "subject": TEXT,
    "body": TEXT,
    "attachment_names": {"type": "[]string", "full_text_search": True},
    "timestamp": "datetime",
    "hasAttachments": "bool",
    "archived": "bool",
    "sender": "string",
    "label": "string",
    "thread_id": "string",
}
WORDS = np.array(
    [
        f"{a}{b}{c}"
        for a in "bdfgklmnprst"
        for b in ("ar", "el", "in", "or", "um")
        for c in ("bo", "da", "fi", "ga", "ko", "la", "mi", "no", "pe", "ra", "su", "ta", "ve", "zu")
    ]
)


def unit(vectors):
    """Scale vectors to length one."""
    return (vectors / np.linalg.norm(vectors, axis=-1, keepdims=True)).astype(np.float32)


CENTERS = unit(np.random.default_rng(7).normal(size=(TOPICS, DIMS)))


class Inbox:
    """The e-mails of one user, made from the seed: topics, vectors, senders and times."""

    def __init__(self, prefix, number, size, years):
        self.name, self.size = f"{prefix}-{number:05d}", size
        self.rng = rng = np.random.default_rng([11, number])
        self.topics = rng.choice(TOPICS, 12, replace=False)
        self.topic = rng.choice(self.topics, size)
        self.vectors = unit(CENTERS[self.topic] + rng.normal(scale=0.07, size=(size, DIMS)))
        self.age = np.sort(rng.uniform(0, years * 365, size))[::-1]
        self.sender = rng.zipf(1.4, size) % 200
        self.attached = rng.random(size) < 0.2
        self.labelled = rng.random(size) < 0.3

    def row(self, i):
        """The document of e-mail i."""
        rng = random.Random(int(self.age[i] * 1e6) + i)
        topic = int(self.topic[i])
        body = [WORDS[int(len(WORDS) * rng.random() ** 2.5)] for _ in range(rng.randint(30, 120))]
        body += [f"topic{topic}word{rng.randint(0, 40)}" for _ in range(12)]
        rng.shuffle(body)
        return {
            "id": i + 1,
            "vector": self.vectors[i].tolist(),
            "subject": f"topic{topic}word{rng.randint(0, 40)} " + " ".join(rng.sample(body, 5)),
            "body": " ".join(body),
            "attachment_names": [f"report-{rng.randint(0, 999)}.pdf"] if self.attached[i] else [],
            "timestamp": (NOW - timedelta(days=float(self.age[i]))).isoformat(),
            "hasAttachments": bool(self.attached[i]),
            "archived": False,
            "sender": f"sender{self.sender[i]}@example.com",
            "label": f"label{topic}" if self.labelled[i] else None,
            "thread_id": f"thread-{i // 3}",
        }

    def question(self, rng):
        """A query vector near one of the topics of the inbox, with words of that topic."""
        topic = int(rng.choice(self.topics))
        vector = unit(CENTERS[topic] + rng.normal(scale=0.07, size=DIMS))
        words = [f"topic{topic}word{rng.integers(0, 41)}" for _ in range(3)]
        return vector, " ".join([*words, *rng.choice(WORDS[:200], 2)])

    def exact(self, vector, mask, k=10):
        """The ids of the k nearest e-mails among those that the mask keeps."""
        ids = np.flatnonzero(mask)
        return set((ids[np.argsort(-(self.vectors[ids] @ vector), kind="stable")[:k]] + 1).tolist())


def spread(values):
    """Percentiles of durations in seconds, as milliseconds."""
    if not values:
        return None
    p50, p90, p95, p99 = np.percentile(np.array(values) * 1000, [50, 90, 95, 99]).round(1).tolist()
    return {
        "n": len(values),
        "p50": p50,
        "p90": p90,
        "p95": p95,
        "p99": p99,
        "max": round(max(values) * 1000, 1),
    }


class Replay:
    """The phases of the replay; each adds its measurements to `out`."""

    def __init__(self, args):
        self.args = args
        self.client = Turbopuffer(api_key=args.key, base_url=args.url, timeout=60)
        self.out = {}
        scale, prefix = args.scale, args.prefix
        sizes = np.random.default_rng(3).lognormal(4.3, 0.9, int(200 * scale)).clip(10, 1500).astype(int)
        self.small = [Inbox(prefix, n, int(size), 5) for n, size in enumerate(sizes)]
        self.year = Inbox(prefix, 90001, int(4800 * scale), 1)
        self.five = Inbox(prefix, 90005, int(24000 * scale), 5)
        self.idle = [f"{prefix}-idle-{n:05d}" for n in range(int(1500 * scale))]
        self.rng = np.random.default_rng(5)

    @contextlib.contextmanager
    def timed(self):
        """Hold the lock file, so that no other benchmark that uses it is timed meanwhile."""
        if not self.args.lock:
            yield
            return
        with open(self.args.lock, "a") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            yield

    def metrics(self):
        """The unlabelled values of /metrics and the memory of the server if --pid is given."""
        request = urllib.request.Request(
            f"{self.args.url}/metrics", headers={"Authorization": f"Bearer {self.args.key}"}
        )
        text = urllib.request.urlopen(request).read().decode()
        values = {k: float(v) for k, v in re.findall(r"^(reef_\w+) (\S+)$", text, re.M)}
        if self.args.pid:
            with open(f"/proc/{self.args.pid}/status") as file:
                status = file.read()
            values |= {
                k: int(re.search(rf"{k}:\s+(\d+)", status)[1]) // 1024 for k in ("VmRSS", "VmHWM")
            }
        return values

    def state(self):
        """Memory and disk use of the server in megabytes."""
        got = self.metrics()
        sizes = {
            k[5:-6] + "_mb": round(got[k] / 1e6)
            for k in ("reef_database_bytes", "reef_wal_bytes", "reef_vector_cache_bytes")
        }
        return sizes | {k: got.get(k) for k in ("VmRSS", "VmHWM")}

    def ask(self, inbox, rng=None, days=None, client=None, seen=None):
        """One Ask AI search: vector and text ranking in one request; returns seconds and rows."""
        vector, words = inbox.question(rng or self.rng)
        common = {"limit": 50, "include_attributes": FIELDS}
        if days:
            since = (NOW - timedelta(days=days)).isoformat()
            common["filters"] = ["And", [["timestamp", "Gte", since], ["hasAttachments", "Eq", True]]]
        text = ["Sum", [["Product", 2, ["subject", "BM25", words]], ["body", "BM25", words]]]
        start = time.perf_counter()
        raw = (
            (client or self.client)
            .namespace(inbox.name)
            .with_raw_response.multi_query(
                queries=[
                    {"rank_by": ["vector", "ANN", vector.tolist()], **common},
                    {"rank_by": text, **common},
                ]
            )
        )
        answer = raw.parse()
        seconds = time.perf_counter() - start
        if seen is not None:
            seen.append((raw.headers.get("x-reef-plan"), answer.performance.server_total_ms))
        fused = {}
        for part in answer.results:
            for rank, row in enumerate(part.rows):
                fused[row.id] = fused.get(row.id, 0) + 1 / (60 + rank)
        return seconds, vector, answer, sorted(fused, key=fused.get, reverse=True)

    def write(self, name, rows, **options):
        """Upsert rows as a client of the SDK; returns the seconds it took."""
        start = time.perf_counter()
        self.client.namespace(name).write(
            upsert_rows=rows, distance_metric="cosine_distance", schema=SCHEMA, **options
        )
        return time.perf_counter() - start

    def backfill(self, inboxes, workers, **options):
        """Write whole inboxes in batches of at most 1,000."""
        ready = [
            (box.name, [box.row(i) for i in range(first, min(first + 1000, box.size))])
            for box in inboxes
            for first in range(0, box.size, 1000)
        ]
        with ThreadPoolExecutor(workers) as pool:
            start = time.perf_counter()
            taken = list(pool.map(lambda one: self.write(*one, **options), ready))
            total = time.perf_counter() - start
        documents = sum(box.size for box in inboxes)
        return {
            "documents": documents,
            "seconds": round(total, 1),
            "documents_per_second": round(documents / total),
            "request_ms": spread(taken),
        }

    def load(self):
        """The migration of many small inboxes at once, and of one with 1 year of e-mail."""
        self.out["load_small"] = {"namespaces": len(self.small)} | self.backfill(self.small, 8)
        self.out["load_year"] = self.backfill([self.year], 2)

    def load_large(self):
        """The migration of an inbox of 5 years, and sign-up of users with a single e-mail."""
        self.out["load_five_years"] = self.backfill([self.five], 2)
        first = [self.small[0].row(0)]
        with ThreadPoolExecutor(8) as pool:
            start = time.perf_counter()
            taken = list(pool.map(lambda name: self.write(name, first), self.idle))
            seconds = time.perf_counter() - start
        self.out["create_idle"] = {
            "namespaces": len(taken),
            "request_ms": spread(taken),
            "per_second": round(len(taken) / seconds),
        }
        self.out["state_after_load"] = self.state()

    def fresh(self):
        """Time from sending a new e-mail until a search shows it, and whether the first one does."""
        seconds, found = {}, 0
        for box in (self.small[1], self.five):
            for n in range(25):
                row = box.row(n % box.size) | {"id": 10_000_000 + n, "subject": f"fresh{n}mail"}
                row["vector"] = box.question(self.rng)[0].tolist()
                start = time.perf_counter()
                self.write(box.name, [row])
                answer = self.client.namespace(box.name).multi_query(
                    queries=[
                        {"rank_by": ["vector", "ANN", row["vector"]], "limit": 2},
                        {"rank_by": ["subject", "BM25", f"fresh{n}mail"], "limit": 1},
                    ]
                )
                seconds.setdefault(box.size, []).append(time.perf_counter() - start)
                found += all(row["id"] in [r.id for r in part.rows] for part in answer.results)
            self.client.namespace(box.name).write(deletes=[10_000_000 + n for n in range(25)])
        self.out["fresh"] = {
            "visible_at_once": f"{found} of 50",
            "write_then_search_ms": {k: spread(v) for k, v in seconds.items()},
        }

    def query(self):
        """Warm searches by size of the inbox, plans, and recall against an exact scan."""
        for title, boxes, days in (
            ("small", self.small, None),
            ("year", [self.year], None),
            ("five_years", [self.five], None),
            ("five_years_filtered", [self.five], 180),
        ):
            taken, seen, recalls = [], [], []
            self.ask(boxes[0])
            for n in range(200):
                box = boxes[n % len(boxes)]
                seconds, vector, answer, _ = self.ask(box, days=days, seen=seen)
                taken.append(seconds)
                mask = (box.age <= days) & box.attached if days else np.ones(box.size, bool)
                truth = box.exact(vector, mask)
                got = {row.id for row in answer.results[0].rows[:10]}
                recalls.append(len(got & truth) / max(1, len(truth)))
            self.out[f"ask_{title}"] = {
                "client_ms": spread(taken),
                "server_p50_ms": statistics.median(s for _, s in seen),
                "recall_at_10": round(statistics.mean(recalls), 4),
                "plans": sorted({str(p) for p, _ in seen}),
            }
        got = self.client.namespace(self.five.name).recall(num=20, top_k=10)
        self.out["recall_endpoint"] = {"avg_recall": got.avg_recall}
        self.out["state_after_queries"] = self.state()

    def read(self, number, box, stop, answers):
        """Search without a pause until `stop` is set; runs in a process of its own."""
        rng, taken, failed = np.random.default_rng(number), [], []
        client = Turbopuffer(api_key=self.args.key, base_url=self.args.url, max_retries=0)
        while not stop.is_set():
            try:
                taken.append(
                    self.ask(box or self.small[rng.integers(len(self.small))], rng, client=client)[0]
                )
            except Exception as error:
                failed.append(f"query {getattr(error, 'status_code', type(error).__name__)}")
                time.sleep(0.05)
        answers.put((taken, failed))

    def storm(self, seconds, readers, rate, box=None):
        """Searches of `readers` processes beside `rate` single e-mails per second (None: no writes)."""
        writes, late, failed = [], [], []
        before, stop, answers = self.metrics(), multiprocessing.Event(), multiprocessing.Queue()

        def send(slot):
            target = self.small[slot % len(self.small)]
            due = start + slot / rate
            time.sleep(max(0, due - time.perf_counter()))
            if time.perf_counter() > start + seconds + 1:
                failed.append("write not sent in time")
                return
            try:
                writes.append(self.write(target.name, [target.row(slot % target.size)]))
                late.append(time.perf_counter() - due)
            except Exception as error:
                failed.append(f"write {getattr(error, 'status_code', type(error).__name__)}")

        workers = [
            multiprocessing.Process(target=self.read, args=(n, box, stop, answers))
            for n in range(readers)
        ]
        for worker in workers:
            worker.start()
        start = time.perf_counter()
        if rate:
            with ThreadPoolExecutor(32) as pool:
                list(pool.map(send, range(int(rate * seconds))))
        else:
            time.sleep(seconds)
        took = time.perf_counter() - start
        stop.set()
        got = [answers.get() for _ in workers]
        for worker in workers:
            worker.join()
        reads = [value for part, _ in got for value in part]
        failed += [value for _, part in got for value in part]
        after = self.metrics()
        return {
            "readers": readers,
            "offered_writes_per_second": rate,
            "query_ms": spread(reads),
            "queries_per_second": round(len(reads) / took, 1),
            "write_ms": spread(writes),
            "writes_per_second": round(len(writes) / took, 1),
            "send_to_stored_ms": spread(late),
            "failed": {kind: failed.count(kind) for kind in set(failed)},
            "rejected": sum(
                after.get(k, 0) - before.get(k, 0)
                for k in ("reef_queries_rejected_total", "reef_queries_timed_out_total")
            ),
        }

    def concurrent(self):
        """How many searches at once the server takes, across inboxes and on the largest one."""
        for title, readers, box in (
            ("small_1", 1, None),
            ("small_8", 8, None),
            ("small_32", 32, None),
            ("five_years_8", 8, self.five),
            ("five_years_32", 32, self.five),
        ):
            self.out[f"concurrent_{title}"] = self.storm(12, readers, None, box)

    def morning(self):
        """The morning peak: searches beside more and more new e-mails."""
        for rate, readers in ((50, 4), (150, 4), (400, 4), (400, 0)):
            self.out[f"morning_{rate}_{readers}"] = self.storm(15, readers, rate)

    def features(self):
        """Classification, auto-archive, conditional writes, deletes and facets on the largest inbox."""
        box, ns, done = self.five, self.client.namespace(self.five.name), {}

        def step(title, times, call):
            taken, plans = [], set()
            for n in range(times):
                start = time.perf_counter()
                raw = call(n)
                taken.append(time.perf_counter() - start)
                plans.add(str(raw.headers.get("x-reef-plan")))
            done[title] = {"ms": spread(taken), "plans": sorted(plans)}
            return raw.parse()

        def count(filters):
            return ns.query(aggregate_by={"n": ["Count"]}, filters=filters).aggregations["n"]

        near = step(
            "classify",
            30,
            lambda n: ns.with_raw_response.query(
                rank_by=["vector", "ANN", box.vectors[n].tolist()],
                limit=15,
                include_attributes=["label"],
                filters=["label", "NotEq", None],
            ),
        )
        done["classify"]["right"] = {r.label for r in near.rows} == {f"label{box.topic[29]}"}
        step(
            "label_one",
            30,
            lambda n: ns.with_raw_response.write(
                patch_rows=[{"id": n + 1, "label": f"label{box.topic[n]}"}]
            ),
        )
        for sender in (150, 1):
            rule = ["And", [["sender", "Eq", f"sender{sender}@example.com"], ["archived", "Eq", False]]]
            wanted = count(rule)
            got = step(
                f"archive_sender{sender}",
                1,
                lambda _, rule=rule: ns.with_raw_response.write(
                    patch_by_filter={"filters": rule, "patch": {"archived": True}}
                ),
            )
            done[f"archive_sender{sender}"] |= {
                "wanted": wanted,
                "patched": got.rows_affected,
                "left": count(rule),
            }
        old = box.row(0) | {"timestamp": "2001-01-01T00:00:00Z"}
        got = step(
            "stale_upsert_refused",
            10,
            lambda _: ns.with_raw_response.write(
                upsert_rows=[old],
                distance_metric="cosine_distance",
                schema=SCHEMA,
                upsert_condition=["timestamp", "Lt", {"$ref_new": "timestamp"}],
            ),
        )
        done["stale_upsert_refused"]["rows_affected"] = got.rows_affected
        got = step(
            "facets",
            20,
            lambda _: ns.with_raw_response.query(
                aggregate_by={"n": ["Count"]}, group_by=["label"], limit=20
            ),
        )
        done["facets"]["groups"] = len(got.aggregation_groups)
        got = step(
            "newest_first",
            20,
            lambda _: ns.with_raw_response.query(
                rank_by=["timestamp", "desc"],
                limit=50,
                include_attributes=FIELDS,
                filters=["hasAttachments", "Eq", True],
            ),
        )
        done["newest_first"]["rows"] = len(got.rows)
        step(
            "attachment_name",
            20,
            lambda n: ns.with_raw_response.query(
                rank_by=["attachment_names", "BM25", f"report-{n}.pdf"], limit=10
            ),
        )
        cutoff = (NOW - timedelta(days=4.75 * 365)).isoformat()
        wanted = count(["timestamp", "Lt", cutoff])
        got = step(
            "retention_delete",
            1,
            lambda _: ns.with_raw_response.write(delete_by_filter=["timestamp", "Lt", cutoff]),
        )
        done["retention_delete"] |= {"wanted": wanted, "deleted": got.rows_affected}
        self.out["features"] = done

    def tenants(self):
        """List all inboxes, describe random ones, and delete some, the largest included."""
        start = time.perf_counter()
        names = [entry.id for entry in self.client.namespaces(prefix=self.args.prefix, page_size=1000)]
        listed = time.perf_counter() - start
        described, deleted = [], []
        for name in self.idle[:100]:
            start = time.perf_counter()
            self.client.namespace(name).metadata()
            described.append(time.perf_counter() - start)
        for name in [box.name for box in self.small[-50:]] + [self.five.name]:
            start = time.perf_counter()
            self.client.namespace(name).delete_all()
            deleted.append(time.perf_counter() - start)
        self.out["tenants"] = {
            "listed": len(names),
            "list_all_ms": round(listed * 1000),
            "metadata_ms": spread(described),
            "delete_small_ms": spread(deleted[:-1]),
            "delete_five_years_ms": round(deleted[-1] * 1000),
            "state": self.state(),
        }

    def cold(self):
        """First searches after a restart: without a hint, and `--think` seconds after one."""
        half = len(self.small) // 2
        self.client.namespaces(prefix=self.args.prefix, page_size=1)
        for title, box in (("year", self.year), ("five_years", self.five)):
            self.out[f"cold_{title}"] = self.first(box, self.args.hint_large)
        taken = [self.ask(box)[0] for box in self.small[:half]]
        self.out["cold_small"] = spread(taken)
        taken = [self.first(box, True, 0.1)["first_ms"] / 1000 for box in self.small[half:]]
        self.out["cold_small_hinted"] = spread(taken)
        self.out["cold_state"] = self.state()

    def first(self, box, hint, think=None):
        """Milliseconds of the first and of the second search of an inbox."""
        if hint:
            self.client.namespace(box.name).hint_cache_warm()
            time.sleep(self.args.think if think is None else think)
        return {key: round(self.ask(box)[0] * 1000, 1) for key in ("first_ms", "second_ms")}

    def encrypted(self):
        """The inbox of one year again, under a customer-managed key (AES-256)."""
        self.year.name = f"{self.args.prefix}-encrypted"
        lock = {"mode": "customer-managed", "key_name": self.args.encryption_key_name}
        self.out["encrypted_load"] = self.backfill([self.year], 2, encryption=lock)
        seen = []
        taken = [self.ask(self.year, seen=seen)[0] for _ in range(20)]
        self.out["encrypted_ask"] = {
            "client_ms": spread(taken),
            "plans": sorted({str(p) for p, _ in seen}),
        }


def main():
    """Run the chosen phases and print what they measured."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--scale", type=float, default=1.0, help="1 is 54,000 e-mails in 1,702 inboxes")
    parser.add_argument(
        "--phases",
        default=PHASES,
        help=f"any of {PHASES},cold,encrypted; the lock is held for phases joined by + together",
    )
    parser.add_argument("--prefix", default="inbox")
    parser.add_argument("--lock", help="file to lock while something is timed")
    parser.add_argument("--pid", type=int, help="process id of the server, to report its memory")
    parser.add_argument("--think", type=float, default=2.0, help="seconds between hint and first search")
    parser.add_argument(
        "--hint-large", action="store_true", help="cold: send a warm hint for the two large inboxes, too"
    )
    parser.add_argument("--encryption-key-name", default="inbox-key")
    replay = Replay(parser.parse_args())
    for group in replay.args.phases.split(","):
        with replay.timed():
            for phase in group.split("+"):
                start = time.time()
                getattr(replay, phase)()
                replay.out[f"{phase}_phase_seconds"] = round(time.time() - start)
    print(json.dumps(replay.out, indent=1))


if __name__ == "__main__":
    main()
