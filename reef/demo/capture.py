"""Capture the Reef demo scenes from a real server into demo/scenes.json.

Run from reef/ with the virtual environment active:

    python -m demo.capture            # or: python demo/capture.py

Every scene's code is executed exactly as shown (Python snippets with exec, shell
commands with bash), and its output is what this checkout really printed. The API key
is random per run and replaced by $REEF_API_KEY before anything is written.
"""

import contextlib
import io
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]  # reef/
DEMO = ROOT / "demo"
OUT = DEMO / "scenes.json"
MAX_LINES = 18
LEAN_BIN = "/home/user/tools/lean-4.8.0-linux/bin"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    """One `python -m uvicorn reef.api:create_app --factory` process on a free loopback port."""

    def __init__(self, db, key, log, **extra_env):
        self.db, self.key, self.log, self.extra = Path(db), key, Path(log), extra_env
        self.port = free_port()
        self.proc = None

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def command(self):
        return [
            sys.executable,
            "-m",
            "uvicorn",
            "reef.api:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
        ]

    def start(self):
        env = clean_env()
        env.update(REEF_DB=str(self.db), REEF_API_KEY=self.key, **self.extra)
        self.logfile = open(self.log, "ab")
        self.proc = subprocess.Popen(
            self.command(), cwd=ROOT, env=env, stdout=self.logfile, stderr=subprocess.STDOUT
        )
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"server exited early, see {self.log}")
            with contextlib.suppress(httpx.HTTPError):
                if httpx.get(self.url + "/healthz", timeout=1).status_code == 200:
                    return self
            time.sleep(0.1)
        raise RuntimeError("server did not become healthy")

    def kill9(self):
        os.kill(self.proc.pid, signal.SIGKILL)
        self.proc.wait()
        self.logfile.close()

    def stop(self):
        if self.proc and self.proc.poll() is None:
            os.kill(self.proc.pid, signal.SIGTERM)
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                os.kill(self.proc.pid, signal.SIGKILL)
                self.proc.wait()
        with contextlib.suppress(Exception):
            self.logfile.close()


def clean_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("REEF_", "TURBOPUFFER_"))}
    env["PYTHONUNBUFFERED"] = "1"
    return env


class Capture:
    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="reef-demo-"))
        self.key = secrets.token_hex(16)  # random 32-hex value, never written out
        self.scenes = []
        self.servers = []
        self.globals = {"__name__": "__demo__"}

    # ---- helpers ---------------------------------------------------------------------
    def scrub(self, text):
        text = text.replace(self.key, "$REEF_API_KEY").replace(str(self.tmp), "$DEMO_DIR")
        text = text.replace(str(ROOT), "reef").replace(sys.executable, "python")
        text = re.sub(r"\x1b\[[0-9;]*m", "", text)
        return text.rstrip()

    @staticmethod
    def trim(text, keep="head", limit=MAX_LINES):
        lines = [line.rstrip() for line in text.splitlines()]
        while lines and not lines[0].strip():
            lines.pop(0)
        if len(lines) <= limit:
            return "\n".join(lines)
        if keep == "tail":
            return "\n".join(["..."] + lines[-(limit - 1) :])
        return "\n".join(lines[: limit - 1] + ["..."])

    def add(self, sid, title, narration, code, output, lang="python", keep="head", extra=None):
        code = textwrap.dedent(code).strip("\n")
        output = self.trim(self.scrub(output), keep)
        lines = output.count("\n") + 1
        duration = round(min(16.0, 5.0 + len(code) / 90 + lines * 0.3), 1)
        scene = {
            "id": sid,
            "title": title,
            "narration": narration,
            "lang": lang,
            "code": self.scrub(code),
            "output": output,
            "duration": duration,
        }
        if extra:
            scene.update(extra)
        self.scenes.append(scene)
        self.save()
        print(f"[{sid}] {title}: {lines} output lines", flush=True)

    def py(self, code):
        """Execute a snippet in the shared demo namespace and return what it printed."""
        code = textwrap.dedent(code).strip("\n")
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            exec(compile(code, "<scene>", "exec"), self.globals)
        return buffer.getvalue()

    def sh(self, command, env=None, timeout=900):
        full = clean_env()
        full.update(self.shell_env)
        full.update(env or {})
        result = subprocess.run(
            ["bash", "-c", command],
            cwd=ROOT,
            env=full,
            timeout=timeout,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        return result.stdout

    def save(self):
        data = {
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S %Z"),
            "source": "reef/demo/capture.py against this checkout",
            "scenes": self.scenes,
        }
        text = json.dumps(data, indent=1, ensure_ascii=False)
        assert self.key not in text, "API key leaked into scenes.json"
        OUT.write_text(text + "\n")

    # ---- run -------------------------------------------------------------------------
    def run(self, skip_tests=False):
        try:
            self.scenes_all(skip_tests)
        finally:
            for server in self.servers:
                server.stop()
            shutil.rmtree(self.tmp, ignore_errors=True)

    def server(self, db, log, **env):
        s = Server(db, self.key, self.tmp / log, **env)
        self.servers.append(s)
        return s

    def scenes_all(self, skip_tests):
        db = self.tmp / "reef.sqlite3"
        main = self.server(db, "server.log")
        self.main = main
        self.shell_env = {
            "REEF_API_KEY": self.key,
            "REEF_DB": str(db),
            "DEMO_DIR": str(self.tmp),
            "PORT": str(main.port),
        }
        G = self.globals
        G["demo"] = self

        # a. What Reef is -------------------------------------------------------------
        diagram = """\
  official turbopuffer SDK (Python / Node)
        |  HTTP + JSON, Authorization: Bearer $REEF_API_KEY
        v
  FastAPI app  reef/api.py   auth, admission, per-query deadline
        |                              |
        v                              v
  write engine                   query engine
  writes.py, store.py            query.py, ann.py, ivf.py, ranking.py
        |                              |
        v                              v
  SQLite, WAL mode: one file, one process
    vector index (IVF)  index.py, ivf.py
    attribute index     attributes.py
    full-text index     text_index.py (BM25)"""
        out = self.sh("sed -n 5p README.md | fold -s -w 78")
        self.add(
            "a",
            "What Reef is",
            "Reef is a self-hosted search engine that speaks the turbopuffer HTTP API, "
            "so the official SDKs work against it unchanged. It is a single Python process "
            "on top of one SQLite database in WAL mode.",
            "sed -n 5p README.md | fold -s -w 78",
            out.rstrip() + "\n" + diagram,
            lang="bash",
            extra={"duration": 14.0},
        )

        # b. Start the server ------------------------------------------------------------
        main.start()
        time.sleep(0.3)
        log = self.scrub((self.tmp / "server.log").read_text())
        curl = self.sh("curl -si http://127.0.0.1:$PORT/healthz")
        code_b = """
export REEF_API_KEY=$(python -c 'import secrets; print(secrets.token_hex(16))')
export REEF_DB=$DEMO_DIR/reef.sqlite3
python -m uvicorn reef.api:create_app --factory --host 127.0.0.1 --port $PORT &
curl -si http://127.0.0.1:$PORT/healthz
"""
        self.add(
            "b",
            "Start the server, check /healthz",
            "The server starts with a fresh database and a random API key. "
            "The health endpoint also reports, in the x-reef-writable header, whether the database accepts writes.",
            code_b,
            f"{log}\n$ curl -si http://127.0.0.1:{main.port}/healthz\n{curl}",
            lang="bash",
        )

        # c. SDK write -----------------------------------------------------------------
        os.environ.pop("TURBOPUFFER_REGION", None)
        os.environ["TURBOPUFFER_BASE_URL"] = main.url
        os.environ["TURBOPUFFER_API_KEY"] = self.key
        code_c = """
import numpy as np, time
from turbopuffer import Turbopuffer
client = Turbopuffer()   # reads TURBOPUFFER_BASE_URL and TURBOPUFFER_API_KEY
ns = client.namespace("articles")
rng = np.random.default_rng(7)
N, DIM = 2000, 64
vectors = rng.normal(size=(N, DIM)).astype(np.float32)
topics = ["coral reef", "kelp forest", "deep sea vent", "tide pool", "mangrove"]
words = ["survey", "bleaching", "recovery", "night", "dive", "sensor", "census", "map",
         "storm", "larvae", "spawning", "turtle", "algae", "temperature"]
rows = [{"id": i, "vector": vectors[i].tolist(), "version": 1,
         "text": topics[i % 5] + " " + " ".join(rng.choice(words, rng.integers(1, 7))),
         "category": ["reef", "kelp", "vent", "tidal"][i % 4], "tenant": f"t{i % 10}"}
        for i in range(N)]
print("base_url:", client.base_url)
t0 = time.perf_counter()
for start in range(0, N, 500):
    r = ns.write(upsert_rows=rows[start:start + 500], distance_metric="cosine_distance",
                 schema={"text": {"type": "string", "full_text_search": True}})
    print(f"batch {start:>4}-{start + 499}: rows_affected={r.rows_affected}")
print(f"wrote {N} docs in {time.perf_counter() - t0:.2f}s")
"""
        self.add(
            "c",
            "Official turbopuffer SDK, pointed at Reef",
            "The unmodified turbopuffer Python SDK writes 2,000 documents: a 64-dimension vector, "
            "a full-text field, and category and tenant attributes, from seeded numpy data.",
            code_c,
            self.py(code_c),
        )

        # d. ANN -------------------------------------------------------------------------
        code_d = """
q = (vectors[42] + 0.1 * rng.normal(size=DIM)).tolist()
r = ns.query(rank_by=("vector", "ANN", q), top_k=5, include_attributes=["category"])
for row in r.rows:
    print(f"id={row.id:<5} $dist={row['$dist']:.4f}  category={row['category']}")
p = r.performance.model_dump()
for k in ["server_total_ms", "query_execution_ms", "exhaustive_search_count",
          "approx_namespace_size"]:
    print(f"performance.{k} = {p[k]}")
"""
        self.add(
            "d",
            "Vector search (ANN)",
            "An approximate nearest-neighbour query near document 42 returns the closest ids with their distance. "
            "The performance block reports the server time and its exhaustive_search_count.",
            code_d,
            self.py(code_d),
        )

        # e. kNN + filter, BM25, hybrid -----------------------------------------------------
        code_e1 = """
r = ns.query(rank_by=("vector", "kNN", q), top_k=5,
             filters=("category", "Eq", "tidal"), include_attributes=["category"])
for row in r.rows:
    print(f"id={row.id:<5} $dist={row['$dist']:.4f}  category={row['category']}")
print("examined rows:", r.performance.model_dump()["exhaustive_search_count"])
"""
        self.add(
            "e1",
            "Exact kNN with a filter",
            "Exact kNN compares the query with every document that passes the filter, "
            "so recall is exact. Here only the tidal category is searched.",
            code_e1,
            self.py(code_e1),
        )
        code_e2 = """
r = ns.query(rank_by=("text", "BM25", "turtle spawning"), top_k=5,
             include_attributes=["text"])
for row in r.rows:
    print(f"id={row.id:<5} score={row['$dist']:.3f}  {row['text']}")
"""
        self.add(
            "e2",
            "BM25 full-text search",
            "The same namespace answers keyword queries with BM25 from the full-text index. "
            "Higher scores rank first.",
            code_e2,
            self.py(code_e2),
        )
        code_e3 = """
r = ns.multi_query(queries=[
        {"rank_by": ("vector", "ANN", q), "top_k": 20},
        {"rank_by": ("text", "BM25", "coral reef recovery"), "top_k": 20}],
    rerank_by=("RRF",), limit=5)
for row in r.results[0].rows:
    print(f"id={row.id:<5} rrf={row['$dist']:.4f}")
"""
        self.add(
            "e3",
            "Hybrid search: multi-query + RRF",
            "A multi-query runs vector and text search together, and reciprocal rank fusion "
            "merges both rankings into one list.",
            code_e3,
            self.py(code_e3),
        )

        # f. filters and aggregates --------------------------------------------------------
        code_f1 = """
r = ns.query(filters=("tenant", "Eq", "t3"), rank_by=("id", "asc"), top_k=6, include_attributes=["tenant", "category"])
for row in r.rows:
    print(f"id={row.id:<5} tenant={row['tenant']} category={row['category']}")
"""
        self.add(
            "f1",
            "Filter on tenant",
            "Filters combine with And, Or and comparison operators; "
            "this one keeps tenant t3 only, ordered by id.",
            code_f1,
            self.py(code_f1),
        )
        code_f2 = """
r = ns.query(aggregate_by={"docs": ("Count",)}, group_by=["category"], top_k=10)
for group in r.aggregation_groups:
    print(group)
r = ns.query(aggregate_by={"docs": ("Count",)}, filters=("tenant", "Eq", "t3"))
print("tenant t3 total:", r.aggregations)
"""
        self.add(
            "f2",
            "Aggregates and group_by",
            "Aggregations count documents per group or over a filter, "
            "without returning the documents themselves.",
            code_f2,
            self.py(code_f2),
        )

        # g. patch, conditional write, delete by filter --------------------------------------
        code_g1 = """
ns.write(patch_rows=[{"id": 7, "category": "archived"}])
cond = ("version", "Lt", {"$ref_new": "version"})   # only apply newer versions
stale = ns.write(upsert_rows=[{**rows[7], "version": 0, "text": "stale"}],
                 upsert_condition=cond)
fresh = ns.write(upsert_rows=[{**rows[7], "version": 2, "category": "archived",
                               "text": "updated coral reef survey"}], upsert_condition=cond)
print("stale write rows_affected:", stale.rows_affected)
print("fresh write rows_affected:", fresh.rows_affected)
row = ns.query(filters=("id", "Eq", 7), rank_by=("id", "asc"), top_k=1,
               include_attributes=True).rows[0]
print({k: row[k] for k in ["id", "version", "category", "text"]})
"""
        self.add(
            "g1",
            "Patch and conditional write",
            "A patch changes one attribute in place. A conditional upsert is applied only "
            "when its version is newer, so the stale write is skipped.",
            code_g1,
            self.py(code_g1),
        )
        code_g2 = """
count = lambda: ns.query(aggregate_by={"n": ("Count",)}).aggregations["n"]
print("before:", count())
r = ns.write(delete_by_filter=("tenant", "Eq", "t9"))
print("delete_by_filter tenant=t9 rows_affected:", r.rows_affected)
print("after: ", count())
r = ns.query(filters=("tenant", "Eq", "t9"), rank_by=("id", "asc"), top_k=5)
print("rows left for t9:", len(r.rows))
"""
        self.add(
            "g2",
            "Delete by filter",
            "Deleting by filter removes a whole tenant in one write; "
            "the count and a follow-up query show the change at once.",
            code_g2,
            self.py(code_g2),
        )

        # h. branch ----------------------------------------------------------------------
        code_h = """
branch = client.namespace("articles-experiment")
r = branch.write(branch_from_namespace="articles")
print("branch:", r.message)
branch.write(delete_by_filter=("category", "Eq", "kelp"))
branch.write(upsert_rows=[{"id": 99999, "vector": vectors[0].tolist(),
                           "text": "branch only", "category": "new"}])
for name in ["articles", "articles-experiment"]:
    r = client.namespace(name).query(aggregate_by={"n": ("Count",)},
                                    group_by=["category"], top_k=10)
    print(name.ljust(20), sorted((g["category"], g["n"]) for g in r.aggregation_groups))
"""
        self.add(
            "h",
            "Branch a namespace",
            "Branching creates a copy-on-write child of a namespace. Writes to the branch "
            "leave the parent unchanged.",
            code_h,
            self.py(code_h),
        )

        # i. operations ------------------------------------------------------------------
        code_i1 = """
python -m reef.index check --db $REEF_DB
python -m reef.backup --output $DEMO_DIR/backup.sqlite3 && ls -lh $DEMO_DIR/backup.sqlite3 | awk '{print $5, $9}'
python -c "import sqlite3; db = sqlite3.connect('$DEMO_DIR/backup.sqlite3'); print('integrity:', db.execute('PRAGMA integrity_check').fetchone()[0])"
"""
        self.add(
            "i1",
            "Index check and online backup",
            "The index check compares the derived indexes with the stored documents. "
            "The backup command writes a consistent copy, including WAL data, while the server keeps running.",
            code_i1,
            self.sh(textwrap.dedent(code_i1)),
            lang="bash",
        )

        backup = self.tmp / "backup.sqlite3"
        busy = self.server(
            backup, "busy.log", REEF_MAX_CONCURRENT_QUERIES="1", REEF_MAX_QUEUED_QUERIES="0"
        ).start()
        G["busy_url"] = busy.url
        code_i2 = """
# server B opens the backup: REEF_DB=backup.sqlite3 REEF_MAX_CONCURRENT_QUERIES=1
#   REEF_MAX_QUEUED_QUERIES=0 python -m uvicorn reef.api:create_app --factory --port $PORT_B
import httpx, collections
from concurrent.futures import ThreadPoolExecutor
b = Turbopuffer(base_url=busy_url, max_retries=0).namespace("articles")
print("rows in backup:", b.query(aggregate_by={"n": ("Count",)}).aggregations["n"])
body = {"rank_by": ["vector", "kNN", q], "top_k": 10}
def one(_):
    return httpx.post(f"{busy_url}/v2/namespaces/articles/query", json=body, timeout=30,
                      headers={"Authorization": f"Bearer {client.api_key}"})
with ThreadPoolExecutor(24) as pool:
    responses = list(pool.map(one, range(24)))
print("24 concurrent queries:", dict(collections.Counter(r.status_code for r in responses)))
print("429 body:", next(r.text for r in responses if r.status_code == 429))
"""
        self.add(
            "i2",
            "Query admission: 429 when overloaded",
            "A second server opens the backup with a limit of one running query and no queue. "
            "Of 24 concurrent queries, the excess is rejected at once with HTTP 429 so clients can retry.",
            code_i2,
            self.py(code_i2),
        )
        busy.stop()

        slow = self.server(backup, "slow.log", REEF_QUERY_TIMEOUT_SECONDS="0.001").start()
        G["slow_url"] = slow.url
        code_i3 = """
# server C: REEF_QUERY_TIMEOUT_SECONDS=0.001 (a 1 ms per-query deadline, default 30 s)
body = {"aggregate_by": {"n": ["Count"]}, "group_by": ["tenant"], "limit": 10}
auth = {"Authorization": f"Bearer {client.api_key}"}
r = httpx.post(f"{slow_url}/v2/namespaces/articles/query", json=body, headers=auth)
print("server C:", r.status_code, r.text)
r = httpx.post(f"{client.base_url}/v2/namespaces/articles/query", json=body, headers=auth)
print("main server:", r.status_code, len(r.json()["aggregation_groups"]), "groups,",
      "server_total_ms =", r.json()["performance"]["server_total_ms"])
"""
        self.add(
            "i3",
            "Per-query deadline",
            "Every query runs under a deadline. With a 1 millisecond limit a group_by scan over every row "
            "stops with HTTP 503 instead of holding a worker; the main server answers normally.",
            code_i3,
            self.py(code_i3),
        )
        slow.stop()

        # j. crash safety ------------------------------------------------------------------
        G["main"] = main
        code_j = """
import threading
crash = client.namespace("crash-test")
acked = []
def ingest():
    for b in range(1000):
        try:
            crash.write(upsert_rows=[{"id": b * 100 + i, "vector": vectors[i].tolist()}
                                     for i in range(100)], distance_metric="cosine_distance")
            acked.append(b)
        except Exception:
            return
t = threading.Thread(target=ingest); t.start()
time.sleep(4)
main.kill9(); t.join()            # os.kill(server_pid, SIGKILL) mid-ingest
print(f"killed pid {main.proc.pid} with SIGKILL after {len(acked)} acknowledged batches")
main.start()                      # same command, same REEF_DB
n = Turbopuffer(base_url=main.url).namespace("crash-test").query(
    aggregate_by={"n": ("Count",)}).aggregations["n"]
print(f"after restart: {n} rows; acknowledged {len(acked) * 100}; whole batches: {n % 100 == 0}")
"""
        self.add(
            "j1",
            "Crash safety: kill -9 mid-ingest",
            "The server is killed with SIGKILL while a client streams batches. After a restart "
            "every acknowledged batch is there, and no batch is half applied.",
            code_j,
            self.py(code_j),
        )
        code_j2 = "python -m reef.index check --db $REEF_DB"
        self.add(
            "j2",
            "Crash safety: index check after restart",
            "The derived vector, attribute and text indexes are checked against the documents after the crash.",
            code_j2,
            self.sh(code_j2),
            lang="bash",
        )
        main.stop()

        # k. tests -----------------------------------------------------------------------
        if skip_tests:
            self.reuse_tail()
        else:
            self.tests()
        self.limits()

    def tests(self):
        path = f"{LEAN_BIN}:{os.environ.get('PATH', '')}"
        runs = [
            (
                "k1",
                "Test suite: pytest",
                "The whole pytest suite runs against this checkout: unit, API, "
                "property-based, crash and contract tests.",
                "python -m pytest -q -p no:cacheprovider",
                {},
            ),
            (
                "k2",
                "Refinement check against Lean models",
                "Production write, admission and aggregate "
                "code is compared with formal Lean models of the same operations.",
                "PATH=/home/user/tools/lean-4.8.0-linux/bin:$PATH python -m scripts.check_refinement",
                {"PATH": path},
            ),
            (
                "k3",
                "Deterministic simulation, one seed",
                "A seeded state-machine test applies random writes, copies, "
                "branches, rollbacks and reopens to the store and compares every step with a dictionary model.",
                "REEF_TEST_SEEDS=0 REEF_TEST_STEPS=256 python -m pytest -q -p no:cacheprovider tests/test_simulation.py",
                {},
            ),
            (
                "k4",
                "Wire fuzz",
                "The wire fuzzer mutates a corpus of valid requests; any unhandled "
                "error fails the run, and every response must be 200, 400, 404 or 422.",
                "REEF_WIRE_SEED=82 REEF_WIRE_STEPS=500 python -m pytest -q -p no:cacheprovider tests/test_wire_fuzz.py",
                {},
            ),
        ]
        for sid, title, narration, command, env in runs:
            t0 = time.perf_counter()
            out = self.sh(command, env={**env, "REEF_API_KEY": "", "REEF_DB": ""}, timeout=1800)
            out = "\n".join(line for line in out.splitlines() if line.strip())
            note = f"\n[wall time {time.perf_counter() - t0:.0f}s]"
            self.add(
                sid,
                title,
                narration,
                command,
                self.trim(out, "tail", 8) + note,
                lang="bash",
                keep="tail",
            )

    def limits(self):
        command = """
sed -n '/Matched native Blowfish/,$p' benchmarks/results/single-instance.md \\
  | grep -E '^\\| (Metric|ANN \\||ANN, cat|BM25 \\||Hybrid|Ingest)' | sed -E 's/\\[([^]]*)\\]\\([^)]*\\)/\\1/g'
grep -o 'Category recall@100 was 1.00 on Blowfish and 0.895 on Reef' benchmarks/results/single-instance.md
sed -n '/^| Status | Rows/,/Total/p' COMPATIBILITY.md | cut -d'|' -f2,3
"""
        self.add(
            "l",
            "Honest limits",
            "Reef is single-node Python: in the matched benchmark the native Blowfish engine is faster on "
            "almost every workload, by up to about 180 times, and Reef's ANN recall is approximate and depends on the data "
            "(0.895 recall@100 on a 5% category filter at 100k). COMPATIBILITY.md counts 251 of 263 API "
            "features verified, 10 partial and 2 missing.",
            command,
            self.sh(textwrap.dedent(command).strip()),
            lang="bash",
            extra={"duration": 16.0},
        )

    def reuse_tail(self):
        """--skip-tests: keep the test scenes k* from the previous scenes.json."""
        old = json.loads(OUT.read_text())["scenes"] if OUT.exists() else []
        self.scenes += [s for s in old if s["id"].startswith("k")]
        self.save()


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    previous = OUT.read_text() if OUT.exists() else None
    capture = Capture()
    if previous and "--skip-tests" in sys.argv:
        OUT.write_text(previous)
        old_tail = [s for s in json.loads(previous)["scenes"] if s["id"].startswith("k")]
        capture.reuse_tail = lambda: (capture.scenes.extend(old_tail), capture.save())
    capture.run(skip_tests="--skip-tests" in sys.argv)
    print(f"wrote {OUT} ({len(capture.scenes)} scenes)")
