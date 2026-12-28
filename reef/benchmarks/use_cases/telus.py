"""Many small chatbots in the shape of the TELUS customer story: one namespace per copilot, retrieval on uploaded files.

    python benchmarks/use_cases/telus.py --url http://127.0.0.1:8962 --key KEY --phases load,search,mixed,upkeep,breadth
    (restart the server)
    python benchmarks/use_cases/telus.py --url http://127.0.0.1:8962 --key KEY --phases cold,cleanup

500 copilots (times --scale, about 100 chunks each, a few with thousands) are searched and edited. A further
20,000 (times --scale, two chunks each) show what the number of namespaces alone costs. A copilot belongs to
one of 20 companies, whose number is part of the namespace name. A chunk has a vector, a text and the
file it was cut from. Everything follows from --seed, so a later phase knows what an earlier one wrote.
With --tenant-key, the key of a grant for the prefix `telus-t00-`, the phase `upkeep` also tries to cross companies.
With --lock, each timed section holds that file, so that two benchmarks on one machine take turns.
"""

import argparse
import contextlib
import fcntl
import http.client
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
import turbopuffer

SCHEMA = {
    "text": {"type": "string", "full_text_search": True, "filterable": False},
    "file_id": "string",
    "file_name": {"type": "string", "filterable": False},
    "page": "uint",
    "media": "string",
}
SHOWN = ["text", "file_name", "page"]
SYLLABLES = "ka lo mi ren tu sa ve dor pi nal gu he bri zo fa wen".split()
CHUNKS_PER_FILE = 12
COMPANIES = 20


class Corpus:
    """What all copilots share: topics, words and the shape of the vector space."""

    def __init__(self, args):
        rng = np.random.default_rng(args.seed)
        self.args = args
        self.spread = (1 + np.arange(args.dims)) ** -0.5
        self.centres = rng.standard_normal((300, args.dims)) * self.spread
        self.words = np.array(["".join(rng.choice(SYLLABLES, 3)) for _ in range(4000)])
        sizes = rng.lognormal(3.9, 1.2, max(20, int(500 * args.scale)))
        self.sizes = np.clip(sizes, 3, 4000).astype(int)

    def copilot(self, i, size=None):
        """The copilot with that number; `size` gives the ones of the phase `breadth`."""
        return Copilot(self, i, int(self.sizes[i]) if size is None else size)


class Copilot:
    """The chunks of one copilot, and questions with a known answer."""

    def __init__(self, corpus, i, size):
        self.corpus, self.size = corpus, size
        self.name = f"telus-t{i % COMPANIES:02}-{i:06}"
        self.rng = np.random.default_rng([corpus.args.seed, i])
        files = np.arange(size) // CHUNKS_PER_FILE
        topics = self.rng.integers(0, len(corpus.centres), 4)[self.rng.integers(0, 4, files[-1] + 1)]
        noise = self.rng.standard_normal((size, corpus.args.dims)) * corpus.spread
        self.vectors = (corpus.centres[topics[files]] + 0.7 * noise).astype(np.float32)
        self.norms = np.linalg.norm(self.vectors, axis=1)

    def rows(self, start=0, stop=None):
        """Some chunks as SDK rows."""
        words = self.corpus.words
        for n in range(start, self.size if stop is None else min(stop, self.size)):
            file = n // CHUNKS_PER_FILE
            picks = np.minimum(self.rng.zipf(1.3, 120), len(words)) - 1
            yield {
                "id": n,
                "vector": self.vectors[n].tolist(),
                "text": " ".join(words[picks]),
                "file_id": f"f{file}",
                "file_name": f"{words[file % len(words)]}.pdf",
                "page": n % CHUNKS_PER_FILE,
                "media": "image" if file % 5 == 4 else "document",
            }

    def question(self, rng):
        """A vector near a random chunk."""
        near = self.vectors[rng.integers(self.size)]
        return near + 0.4 * rng.standard_normal(len(near)) * self.corpus.spread

    def nearest(self, vector, count=10):
        """The ids of the exact nearest chunks by cosine distance."""
        return set(np.argsort(-(self.vectors @ vector / self.norms), kind="stable")[:count].tolist())


def write_body(rows):
    """The arguments of the write that adds chunks and creates the namespace if needed."""
    return {"upsert_rows": rows, "distance_metric": "cosine_distance", "schema": SCHEMA}


def query_body(vector):
    """The arguments of the search that a chat message starts."""
    return {"rank_by": ("vector", "ANN", vector.tolist()), "limit": 10, "include_attributes": SHOWN}


def summary(seconds):
    """Percentiles in milliseconds."""
    values = np.array(seconds) * 1000
    marks = {f"p{p}_ms": round(float(np.percentile(values, p)), 1) for p in (50, 95, 99)}
    return marks | {"max_ms": round(float(values.max()), 1), "n": len(values)}


def clock(call, *args, **kwargs):
    """The seconds that a call took, and its result."""
    start = time.perf_counter()
    answer = call(*args, **kwargs)
    return time.perf_counter() - start, answer


class Wire:
    """One connection for prepared bodies, so that the client costs little beside the server."""

    def __init__(self, args):
        self.headers = {"Authorization": f"Bearer {args.key}", "Content-Type": "application/json"}
        self.connection = http.client.HTTPConnection(urlsplit(args.url).netloc, timeout=60)

    def send(self, path, body=None):
        """Status, answer and plan of one request."""
        method = "GET" if body is None else "POST"
        self.connection.request(method, path, body, self.headers)
        answer = self.connection.getresponse()
        return answer.status, answer.read(), answer.getheader("x-reef-plan")


class Run:
    """The phases of the benchmark, which fill `result`."""

    def __init__(self, args):
        self.args, self.corpus, self.result = args, Corpus(args), {}
        self.client = turbopuffer.Turbopuffer(api_key=args.key, base_url=args.url, timeout=120)
        self.rng = np.random.default_rng([args.seed, 10**9])
        self.shares = 1 / np.arange(1, len(self.corpus.sizes) + 1) ** 0.8
        self.shares /= self.shares.sum()
        self.first_extra = 100_000
        self.extras = int(20_000 * args.scale)

    @contextlib.contextmanager
    def alone(self):
        """Hold the lock file, if there is one."""
        if not self.args.lock:
            yield
            return
        with Path(self.args.lock).open("a") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            yield

    def space(self):
        """Memory of the server and bytes of its database."""
        lines = Wire(self.args).send("/metrics")[1].decode().splitlines()
        wanted = ("reef_database_bytes ", "reef_wal_bytes ", "reef_vector_cache_bytes ")
        found = {
            n.split()[0][5:-6] + "_mb": round(float(n.split()[1]) / 1e6, 1)
            for n in lines
            if n.startswith(wanted)
        }
        if self.args.pid:
            status = Path(f"/proc/{self.args.pid}/status").read_text().splitlines()
            found["rss_mb"] = next(
                round(int(n.split()[1]) / 1000, 1) for n in status if n.startswith("VmRSS")
            )
        return found

    def load(self):
        """Move the copilots over with the SDK, eight at a time, 500 chunks a request."""

        def move(copilot, batches):
            space = self.client.namespace(copilot.name)
            return [clock(space.write, **write_body(batch))[0] for batch in batches]

        times, wall = [], 0
        for start in range(0, len(self.corpus.sizes), 100):
            jobs = []
            for i in range(start, min(start + 100, len(self.corpus.sizes))):
                one = self.corpus.copilot(i)
                jobs.append((one, [list(one.rows(n, n + 500)) for n in range(0, one.size, 500)]))
            with self.alone(), ThreadPoolExecutor(8) as pool:
                took, answers = clock(lambda jobs=jobs: list(pool.map(lambda job: move(*job), jobs)))
            wall += took
            times += [t for answer in answers for t in answer]
        docs, count = int(self.corpus.sizes.sum()), len(self.corpus.sizes)
        rates = {"chunks_per_s": round(docs / wall), "copilots_per_s": round(count / wall, 1)}
        return {
            "copilots": count,
            "chunks": docs,
            "seconds": round(wall, 1),
            "write": summary(times),
        } | rates

    def pick(self, count):
        """Copilots by popularity, a few being used far more than the rest."""
        return [
            self.corpus.copilot(int(i)) for i in self.rng.choice(len(self.shares), count, p=self.shares)
        ]

    def ask(self, copilots):
        """Questions one after another through the SDK, checked against an exact scan."""
        times, found, asked = [], 0, 0
        for one in copilots:
            vector = one.question(self.rng)
            took, answer = clock(self.client.namespace(one.name).query, **query_body(vector))
            best = one.nearest(vector)
            times.append(took)
            found, asked = found + len(best & {row.id for row in answer.rows}), asked + len(best)
        return summary(times) | {"recall_at_10": round(found / asked, 4)}

    def crowd(self, clients, seconds, copilots):
        """Chat messages from many employees at once, and how many were refused."""
        bodies = []
        for one in copilots:
            query = json.dumps(query_body(one.question(self.rng))).encode()
            bodies.append((f"/v2/namespaces/{one.name}/query", query))
        times, codes, plans = [], {}, {}
        end = time.perf_counter() + seconds

        def employee(number):
            wire, turn = Wire(self.args), number * 17
            while time.perf_counter() < end:
                took, (code, _, plan) = clock(wire.send, *bodies[turn % len(bodies)])
                codes[code] = codes.get(code, 0) + 1
                plans[plan] = plans.get(plan, 0) + 1
                turn += 1
                if code == 200:
                    times.append(took)

        with ThreadPoolExecutor(clients) as pool:
            list(pool.map(employee, range(clients)))
        return summary(times) | {"per_s": round(len(times) / seconds, 1), "codes": codes, "plans": plans}

    def search(self):
        """Warm searches: one at a time through the SDK, then more and more employees."""
        copilots = self.pick(300)
        with self.alone():
            self.ask(copilots)
            result = {"one_by_one": self.ask(copilots)}
            for clients in (1, 4, 8, 16, 32, 64):
                result[f"clients_{clients}"] = self.crowd(clients, 8, copilots)
        return result

    def mixed(self):
        """Eight employees chat while files are dropped into other copilots and searched at once."""
        copilots, targets, waits, uploads, late = self.pick(200), self.pick(400), [], [], 0
        files = [(one, [row | {"id": 10**6 + row["id"]} for row in one.rows(0, 12)]) for one in targets]
        done = threading.Event()

        def drop():
            nonlocal late
            for one, rows in files:
                if done.is_set():
                    return
                space = self.client.namespace(one.name)
                start = time.perf_counter()
                space.write(**write_body(rows))
                uploads.append(time.perf_counter() - start)
                answer = space.query(
                    rank_by=("id", "asc"), limit=1, filters=("id", "Eq", rows[-1]["id"])
                )
                late += not answer.rows
                waits.append(time.perf_counter() - start)
                time.sleep(0.05)

        with self.alone():
            writer = threading.Thread(target=drop)
            writer.start()
            chats = self.crowd(8, 25, copilots)
            done.set()
            writer.join()
        for one in {one.name for one, _ in files[: len(uploads)]}:
            self.client.namespace(one).write(deletes=list(range(10**6, 10**6 + 12)))
        return {
            "chats": chats,
            "upload": summary(uploads),
            "searchable": summary(waits),
            "not_found_at_once": late,
        }

    def upkeep(self):
        """Replace and remove files, ask for recall, delete a copilot, and try to reach another company."""
        copilots = [self.corpus.copilot(i) for i in np.argsort(self.corpus.sizes)[-40:]]
        kinds = ("replace_file", "remove_file", "one_file", "metadata", "hint", "delete")
        times = {kind: [] for kind in kinds}
        checks = {}
        with self.alone():
            for one in copilots:
                space, vector = self.client.namespace(one.name), one.question(self.rng)
                file = {"delete_by_filter": ("file_id", "Eq", "f1")}
                fresh = write_body(list(one.rows(12, 24)))
                times["replace_file"].append(clock(space.write, **file, **fresh)[0])
                chosen = query_body(vector) | {"filters": ("file_id", "In", ["f0", "f1"])}
                times["one_file"].append(clock(space.query, **chosen)[0])
                times["remove_file"].append(clock(space.write, **file)[0])
                space.write(**fresh)
                times["metadata"].append(clock(space.metadata)[0])
                times["hint"].append(clock(space.hint_cache_warm)[0])
            recall = self.client.namespace(copilots[-1].name).recall(num=20, top_k=10)
            checks["recall_endpoint"] = recall.avg_recall
            victim = self.corpus.copilot(99_999, 60)
            for _ in range(20):
                space = self.client.namespace(victim.name)
                space.write(**write_body(list(victim.rows())))
                times["delete"].append(clock(space.delete_all)[0])
        try:
            space.query(**query_body(victim.vectors[0]))
            checks["query_after_delete"] = "answered"
        except turbopuffer.NotFoundError:
            checks["query_after_delete"] = "NotFoundError"
        if self.args.tenant_key:
            checks["isolation"] = self.isolation()
        return {name: summary(values) for name, values in times.items()} | checks

    def isolation(self):
        """What a key for the first company can do with its own copilots and with those of the second."""
        tenant = self.client.with_options(api_key=self.args.tenant_key)
        own, other = self.corpus.copilot(0), self.corpus.copilot(1)
        listed = [space.id for space in tenant.namespaces(prefix="telus-t00-")]
        body = query_body(own.vectors[0])
        calls = {
            "own": lambda: tenant.namespace(own.name).query(**body),
            "query": lambda: tenant.namespace(other.name).query(**body),
            "write": lambda: tenant.namespace(other.name).write(deletes=[1]),
            "copy": lambda: tenant.namespace("telus-t00-copy").write(copy_from_namespace=other.name),
            "list": lambda: list(tenant.namespaces(prefix="telus-t01-")),
            "list_without_prefix": lambda: list(tenant.namespaces()),
        }
        outcome = {"listed": len(listed)}
        for name, call in calls.items():
            try:
                answer = call()
                outcome[name] = len(answer) if isinstance(answer, list) else "allowed"
            except turbopuffer.APIStatusError as error:
                outcome[name] = error.status_code
        return outcome

    def breadth(self):
        """Create very many small copilots, and see what their number does to every request."""
        blocks, start = [], 0
        while start < self.extras:
            numbers = range(start, min(start + 4000, self.extras))
            bodies = []
            for i in numbers:
                one = self.corpus.copilot(self.first_extra + i, 2)
                bodies.append(
                    (f"/v2/namespaces/{one.name}", json.dumps(write_body(list(one.rows()))).encode())
                )
            with self.alone():
                blocks.append(self.create(bodies, start) | self.space())
            start += 4000
        strangers = [
            self.corpus.copilot(self.first_extra + i, 2) for i in self.rng.integers(0, self.extras, 300)
        ]
        doomed = [f"{self.corpus.copilot(self.first_extra + i, 2).name}" for i in range(200)]
        with self.alone():
            result = {
                "created": blocks,
                "query_small": self.ask(strangers),
                "query_popular": self.ask(self.pick(300)),
            }
            took, names = clock(lambda: list(self.client.namespaces(page_size=1000)))
            result["list_all"] = {"ms": round(took * 1000, 1), "names": len(names)}
            for place, prefix in (("first", "telus-t00-"), ("last", "telus-t19-")):
                pages = [
                    clock(self.client.namespaces, prefix=prefix, page_size=20)[0] for _ in range(30)
                ]
                result[f"list_first_page_of_{place}_company"] = summary(pages)
            result["metrics"] = summary([clock(self.space)[0] for _ in range(10)])
            result["delete"] = summary(
                [clock(self.client.namespace(name).delete_all)[0] for name in doomed]
            )
        return result

    def scrape(self):
        """Read /metrics on whatever the server holds, then search small namespaces beside a scraper."""
        wire, scraper = Wire(self.args), Wire(self.args)
        names = json.loads(wire.send("/v1/namespaces?page_size=1000")[1])["namespaces"]
        body = json.dumps({"rank_by": ["id", "asc"], "limit": 1})

        def searches():
            paths = [f"/v2/namespaces/{names[i % len(names)]['id']}/query" for i in range(1000)]
            return summary([clock(wire.send, path, body)[0] for path in paths])

        def scrapes(stop):
            while not stop.wait(0.2):
                scraper.send("/metrics")

        with self.alone():
            searches()
            times = [clock(wire.send, "/metrics")[0] for _ in range(20)]
            result = {"scrape": summary(times), "search": searches()}
            stop = threading.Event()
            thread = threading.Thread(target=scrapes, args=(stop,))
            thread.start()
            result["search_beside_5_scrapes_a_second"] = searches()
            stop.set()
            thread.join()
        return result

    def create(self, bodies, before):
        """Write prepared namespaces over eight connections."""
        local, codes = threading.local(), {}

        def one(body):
            if not hasattr(local, "wire"):
                local.wire = Wire(self.args)
            took, (code, _, _) = clock(local.wire.send, *body)
            codes[code] = codes.get(code, 0) + 1
            return took

        with ThreadPoolExecutor(8) as pool:
            took, times = clock(lambda: list(pool.map(one, bodies)))
        return {"existing": before, "per_s": round(len(bodies) / took, 1), "codes": codes} | summary(
            times
        )

    def cold(self):
        """The first question to a copilot after a restart, with and without a hint two seconds before."""
        order = np.argsort(self.corpus.sizes)[::-1][:120]
        first = [self.corpus.copilot(int(i)) for i in order[::2]]
        hinted = [self.corpus.copilot(int(i)) for i in order[1::2]]
        with self.alone():
            before = self.space()
            result = {"first": self.ask(first), "second": self.ask(first)}
            for one in hinted:
                self.client.namespace(one.name).hint_cache_warm()
            time.sleep(2)
            result["after_hint"] = self.ask(hinted)
        return result | {"space_at_start": before}

    def cleanup(self):
        """Delete every namespace of this benchmark."""
        names = [space.id for space in self.client.namespaces(prefix="telus-", page_size=1000)]
        wall = 0
        for start in range(0, len(names), 4000):
            block = [self.client.namespace(name) for name in names[start : start + 4000]]
            with self.alone(), ThreadPoolExecutor(8) as pool:
                wall += clock(
                    lambda block=block: list(pool.map(lambda space: space.delete_all(), block))
                )[0]
        return {"deleted": len(names), "per_s": round(len(names) / max(wall, 0.001), 1)}


def main():
    """Run the phases and print the result as JSON."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--url", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--tenant-key", default="")
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--dims", type=int, default=768)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--phases", default="load,search,mixed,upkeep,breadth")
    parser.add_argument("--pid", type=int, default=0, help="process of the server, to report its memory")
    parser.add_argument("--lock", default="", help="file to lock during timed sections")
    args = parser.parse_args()
    run = Run(args)
    for phase in args.phases.split(","):
        run.result[phase] = getattr(run, phase)() | {"space": run.space()}
    print(json.dumps(run.result, indent=1))


if __name__ == "__main__":
    main()
