"""Writers and readers on one database at the same time: every answer is some committed state's.

A Recorder keeps the rows each write should leave, inside that write's own transaction, so the order
of the records is the commit order. An answer must equal the exhaustive evaluation of its query over
one of the states between the newest one acknowledged when the request began and the newest one
recorded when it ended. That covers torn reads, stale reads and lost updates at once.

A change of text options is a commit of its own: queries follow the old options until the background
worker has built the new postings. The step that switches is recorded like a write, so an answer under
the old options is refused after it, and one under the new options before it.

The threaded test draws its requests from the seed; the operating system still chooses the
interleaving, so a failure prints the commits around it. The held-snapshot test interleaves old
read transactions with writes in one thread, repeats exactly, and reduces its failures.

REEF_CONC_SEED is a comma-separated list of seeds, REEF_CONC_ROUNDS the rounds per seed, each on a
new database, REEF_CONC_THREADS and REEF_CONC_STEPS the clients and their requests per round.
"""

import gc
import json
import os
import random
import sys
import threading
import time
import traceback
from collections import Counter
from contextlib import contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple

import anyio
import httpx
import pytest
from fastapi.testclient import TestClient

from reef import index, operations
from reef.api import create_app
from reef.models import search
from reef.query import query
from reef.source import IndexedSource
from reef.store import Store
from tests import differential
from tests.test_sequence_fuzz import ACCOUNTS, Broken, ensure, matches, predict, reduce

SEEDS = os.getenv("REEF_CONC_SEED", "1").split(",")
ROUNDS = int(os.getenv("REEF_CONC_ROUNDS", "2"))
THREADS = int(os.getenv("REEF_CONC_THREADS", "6"))
STEPS = int(os.getenv("REEF_CONC_STEPS", "40"))
# A round that takes longer than this has deadlocked; its threads' stacks are printed.
WATCHDOG_SECONDS = float(os.getenv("REEF_CONC_WATCHDOG_SECONDS", "120"))

KEY = "concurrency"
NAMESPACES = ("a", "b", "c")
COUNTER = "counter"
IDS = range(40)
# Written by one request each time, so a reader must never see two values among them.
GROUP = range(100, 108)
WORDS = "reef coral kelp tide wave".split()
ANALYZERS = [True, {"stemming": True}, {"k1": 2.0, "b": 0.0}]
SCHEMA = {
    "id": "uint",
    "n": "int",
    "s": "string",
    "g": "int",
    "title": {"type": "string", "full_text_search": True},
    "v": {"type": "[2]f32", "ann": True},
}
EVERYTHING = {"rank_by": ["id", "asc"], "limit": 9999, "include_attributes": True}


# --------------------------------------------------------------------------------------------------
# Committed states.


class Recorded(NamedTuple):
    """One namespace of a state."""

    rows: dict
    schema: dict  # What queries follow.
    metric: str | None
    asked: object  # The options of `title` that clients asked for last; queries may not follow them yet.


def options_of(schema):
    """The full-text options of `title` in a schema, None without the attribute."""
    return schema["title"]["full_text_search"] if "title" in schema else None


class Abort(Exception):
    """Raised on purpose inside a write transaction that has already applied its write."""


class Recorder:
    """Wraps a store: records every committed state and may interrupt statements in between."""

    def __init__(self, store, rng=None, interrupts=0.0):
        self.store, self.rng, self.interrupts = store, rng, interrupts
        # states[i] maps each namespace to its Recorded after i commits.
        self.states = [{}]
        self.commits = [("start", None)]
        self.visible = 0
        # Changes of text options that nobody asked for. Kept here, because the worker logs what its
        # jobs raise and goes on.
        self.faults = []
        self.open = self.peak = self.injected = 0
        self.lock = threading.Lock()
        self.local = threading.local()
        self.real_transaction, self.real_write = store.transaction, store.write
        store.transaction, store.write = self.transaction, self.write

    @contextmanager
    def transaction(self, write=False):
        """Store.transaction, counted, with its record dropped before the lock is if it fails."""
        stack = self.local.__dict__.setdefault("stack", [])
        budget = None
        with self.lock:
            self.open += 1
            self.peak = max(self.peak, self.open)
            if self.rng and self.rng.random() < self.interrupts:
                budget = int(10 ** self.rng.uniform(1.5, 4.5))
        stack.append(len(self.states) if write else None)
        recorded = False
        try:
            with self.real_transaction(write=write) as db:
                first = len(self.states)
                stack[-1] = first
                try:
                    if budget:
                        db.set_progress_handler(self.interrupt, budget)
                    yield db
                    # COMMIT itself is not interrupted: its outcome would be unknown here.
                    db.set_progress_handler(None, 0)
                    if write:
                        self.follow_options(db)
                except BaseException:
                    if write:
                        del self.states[first:], self.commits[first:]
                    raise
                recorded = write and len(self.states) > first
                last = len(self.states) - 1
            if recorded:
                with self.lock:
                    self.visible = max(self.visible, last)
        finally:
            stack.pop()
            with self.lock:
                self.open -= 1

    def interrupt(self):
        """Progress handler that makes SQLite abort the running statement."""
        with self.lock:
            self.injected += 1
        return 1

    def write(self, db, name, body, **options):
        """Store.write, followed by the record of what it should have done."""
        answer = self.real_write(db, name, body, **options)
        state = self.states[-1]
        source = body.get("copy_from_namespace") or body.get("branch_from_namespace")
        before = state.get(source or name)
        asked = before.asked if before else None
        if source:
            rows = before.rows
        else:
            rows, select = before.rows if before else {}, None
            asked = options_of(body.get("schema", {})) or asked
            if snapshot := options.get("snapshot"):
                # Filters read a state before the lock; only what they found there is looked at again.
                found = {key for ids in snapshot.selection.ids.values() for key in ids}

                def select(expr, rows=rows):
                    return [key for key, row in rows.items() if key in found and matches(expr, row)]

            rows, affected = predict(rows, body, select)
            for action, ids in affected.items():
                ensure(answer.get(f"rows_{action}", 0) == len(ids), f"rows_{action}", len(ids), answer)
        info = self.store.info(db, name)
        self.check_options(name, info, before, asked)
        self.record(name, body, state | {name: Recorded(rows, info["schema"], info["metric"], asked)})
        return answer

    def check_options(self, name, info, before, asked):
        """The stored options are the ones asked for; queries follow those or go on with the old ones."""
        stored, followed = options_of(info["wanted_schema"]), options_of(info["schema"])
        allowed = [asked, options_of(before.schema)] if before else [asked]
        if stored != asked or followed not in allowed:
            self.faults.append(f"{name}: {stored=} {asked=} {followed=} {allowed=}")

    def follow_options(self, db):
        """Record it as a commit if the transaction makes queries follow other text options."""
        for name, known in self.states[-1].items():
            info = self.store.info(db, name, optional=True)
            # A namespace that is not there any more is a difference for the reads to find.
            if info and options_of(info["schema"]) != options_of(known.schema):
                self.check_options(name, info, known, known.asked)
                state = self.states[-1] | {name: known._replace(schema=info["schema"])}
                self.record(name, "text options in force", state)

    def record(self, name, body, state):
        """Append a state; only ever called while the caller holds SQLite's write lock."""
        self.commits.append((name, body))
        self.states.append(state)

    def dropped(self, name):
        """Record the deletion of a namespace."""
        state = {key: value for key, value in self.states[-1].items() if key != name}
        self.record(name, "deleted", state)

    def between(self, first, last):
        """The commits from one state to another, for a failure report."""
        return [f"{i}: {self.commits[i]}"[:400] for i in range(max(0, first - 1), last + 1)]


def answer_of(state, name, body):
    """(status, result) of a query over a recorded state, by exhaustive evaluation."""
    if name not in state:
        return 404, None
    rows, schema, metric, _ = state[name]
    ordered = [rows[key] for key in sorted(rows, key=str)]
    try:
        return 200, json.loads(json.dumps(query(ordered, body, schema, metric)))
    except ValueError:
        return 400, None


# --------------------------------------------------------------------------------------------------
# Requests.


def _row(rng, key):
    return {
        "id": key,
        "n": rng.randint(0, 9),
        "s": rng.choice("wxyz"),
        "title": " ".join(rng.choices(WORDS, k=rng.randint(1, 6))),
        "v": rng.choices([0.0, 1.0, -1.0, 0.5], k=2),
    }


def _filter(rng):
    return rng.choice(
        [
            ["n", rng.choice(["Eq", "Lt", "Gte"]), rng.randint(0, 9)],
            ["s", "In", rng.choices("wxyz", k=2)],
            ["And", [["s", "Eq", rng.choice("wxyz")], ["n", "Gt", rng.randint(0, 6)]]],
            ["Not", ["s", "Eq", rng.choice("wxyz")]],
        ]
    )


def make_write(rng):
    """A write that is valid whenever the namespace has the schema."""
    created = {"schema": SCHEMA, "distance_metric": "euclidean_squared"}
    keys = rng.sample(IDS, 9)
    roll = rng.random()
    if roll < 0.2:
        value = rng.randrange(1_000_000)
        return created | {"upsert_rows": [_row(rng, key) | {"g": value} for key in GROUP]}
    if roll < 0.45:
        return created | {"upsert_rows": [_row(rng, key) for key in keys[: rng.randint(1, 9)]]}
    if roll < 0.55:
        rows = [_row(rng, key) for key in keys[:4]]
        return created | {"upsert_rows": rows, "upsert_condition": ["n", "Lt", {"$ref_new": "n"}]}
    if roll < 0.7:
        return {"patch_rows": [{"id": key, "n": rng.randint(0, 9), "s": "w"} for key in keys[:3]]}
    if roll < 0.8:
        return {"deletes": keys[:3], "patch_rows": [{"id": keys[4], "title": "reef reef"}]}
    if roll < 0.88:
        # The group is spared, so that it stays whole.
        return {"delete_by_filter": ["And", [["id", "Lt", 100], _filter(rng)]]}
    if roll < 0.95:
        return {"patch_by_filter": {"filters": _filter(rng), "patch": {"n": rng.randint(0, 9)}}}
    analyzer = {"type": "string", "full_text_search": rng.choice(ANALYZERS)}
    return {"schema": {"title": analyzer}}


def _part(rng):
    roll = rng.random()
    if roll < 0.15:
        return dict(EVERYTHING)
    if roll < 0.3:
        body = {"aggregate_by": {"count": ["Count"], "sum": ["Sum", "n"]}}
        return body | rng.choice([{}, {"group_by": ["s"]}, {"group_by": ["g"]}])
    if roll < 0.4:
        return {"aggregate_by": {"count": ["Count"]}, "filters": _filter(rng)}
    body = {
        "limit": rng.choice([1, 5, 100]),
        "include_attributes": rng.choice([True, ["n", "g"], False]),
    }
    if roll < 0.6:
        body["rank_by"] = ["title", "BM25", " ".join(rng.choices(WORDS, k=2))]
    elif roll < 0.8:
        body["rank_by"] = ["v", rng.choice(["ANN", "kNN"]), rng.choices([0.0, 1.0, 0.3], k=2)]
    else:
        body["rank_by"] = [rng.choice("ns"), rng.choice(["asc", "desc"])]
    if rng.random() < 0.5:
        body["filters"] = _filter(rng)
    return body


def make_query(rng):
    """One query, or several that must all see the same state."""
    if rng.random() < 0.3:
        return {"queries": [_part(rng) for _ in range(rng.randint(2, 4))]}
    return _part(rng)


# --------------------------------------------------------------------------------------------------
# Threads over HTTP.


class Round:
    """One application, its clients, and what they found."""

    def __init__(self, seed, directory, uncaptured=nullcontext):
        rng = random.Random(seed)
        # A context in which output passes pytest by, for the stacks of a deadlock.
        self.uncaptured = uncaptured
        self.seed = seed
        # Without interruptions, a 503 is a failure too.
        interrupts = rng.choice([0.0, 0.08])
        self.app = create_app(Path(directory) / "concurrency.db", KEY)
        self.store = self.app.state.startup.store
        self.recorder = Recorder(self.store, random.Random(f"{seed}/interrupts"))
        self.interrupts = interrupts
        self.allowed = {503} if interrupts else set()
        self.tally = Counter()
        self.lock = threading.Lock()
        self.failures = []
        self.stop = threading.Event()
        self.wins = 0

    def run(self):
        """Run every client to its end and check what is left behind."""
        real_forget = operations.forget

        def forget(db, name):
            real_forget(db, name)
            self.recorder.dropped(name)

        operations.forget = forget
        try:
            with TestClient(self.app, headers={"Authorization": f"Bearer {KEY}"}) as self.client:
                ensure(self.app.state.startup.wait(30), "startup work does not finish")
                self.post(COUNTER, "", {"upsert_rows": [{"id": 1, "n": 0}]})
                self.recorder.interrupts = self.interrupts
                self.work()
                self.recorder.interrupts = 0
                # Background jobs hold transactions and connections of their own.
                ensure(self.app.state.startup.worker.wait_idle(60), "background work does not finish")
                if not self.failures:
                    self.settled()
        finally:
            operations.forget = real_forget

    def work(self):
        """Start the clients and wait for them, but not forever."""
        threads = [
            threading.Thread(
                target=self.client_thread, args=(number,), name=f"client-{number}", daemon=True
            )
            for number in range(THREADS)
        ]
        for thread in threads:
            thread.start()
        deadline = time.monotonic() + WATCHDOG_SECONDS
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        if any(thread.is_alive() for thread in threads):
            names = {thread.ident: thread.name for thread in threading.enumerate()}
            with self.uncaptured():
                print(f"seed={self.seed}: no end after {WATCHDOG_SECONDS} s", file=sys.stderr)
                for ident, frame in sys._current_frames().items():
                    print(names.get(ident), "".join(traceback.format_stack(frame)), file=sys.stderr)
                sys.stderr.flush()
            # Leaving the client would wait for the same threads.
            os._exit(86)

    def client_thread(self, number):
        """One client's requests, all drawn from the seed and its number."""
        rng = random.Random(f"{self.seed}/client/{number}")
        for step in range(STEPS):
            if self.stop.is_set():
                return
            try:
                self.act(rng)
            except Exception as error:
                where = f"seed={self.seed} client={number} step={step}\n"
                kind = "" if isinstance(error, Broken) else traceback.format_exc()
                with self.lock:
                    self.failures.append(f"{where}{error}\n{kind}")
                self.stop.set()

    def post(self, name, tail, body, method="POST", version="v2"):
        """The response to one request, with an undocumented status refused."""
        path = f"/{version}/namespaces/{name}{tail}"
        response = self.client.request(method, path, json=body)
        with self.lock:
            self.tally[f"{method} {tail or 'write'} {response.status_code}"] += 1
        accepted = {200, 202, 400, 404, 429} | self.allowed
        ensure(response.status_code in accepted, f"status {response.status_code}", body, response.text)
        return response

    def act(self, rng):
        """One random request."""
        name = rng.choice(NAMESPACES)
        roll = rng.random()
        if roll < 0.45:
            self.read(name, make_query(rng))
        elif roll < 0.7:
            self.post(name, "", make_write(rng))
        elif roll < 0.8:
            self.increment()
        elif roll < 0.83:
            self.post(name, "", None, method="DELETE")
        elif roll < 0.89:
            kind = rng.choice(["copy_from_namespace", "branch_from_namespace"])
            body = {kind: rng.choice([other for other in NAMESPACES if other != name])}
            queued = kind.startswith("copy") and rng.random() < 0.4
            self.post(name, "/async" if queued else "", body)
        elif roll < 0.93:
            pin = rng.choice([None, True, {"replicas": 2}])
            self.post(name, "/metadata", {"pinning": pin}, method="PATCH", version="v1")
        elif roll < 0.96:
            self.count(name)
        else:
            body, tail = (make_write(rng), "") if rng.random() < 0.5 else (make_query(rng), "/query")
            self.client.portal.call(
                self.abandon, f"/v2/namespaces/{name}{tail}", body, rng.uniform(0, 0.01)
            )

    async def abandon(self, path, body, delay):
        """A client that goes away; its write may or may not happen, but only as a whole."""
        transport = httpx.ASGITransport(self.app, raise_app_exceptions=False)
        headers = {"Authorization": f"Bearer {KEY}"}
        async with httpx.AsyncClient(
            transport=transport, base_url="http://reef", headers=headers
        ) as client:
            with anyio.move_on_after(delay):
                await client.post(path, json=body)

    def read(self, name, body):
        """The answer to a query is that of one committed state, no older than the request."""
        first = self.recorder.visible
        response = self.post(name, "/query", body)
        last = len(self.recorder.states) - 1
        if response.status_code in (429, 503):
            return
        actual = response.status_code, None
        if response.status_code == 200:
            result = response.json()
            actual = 200, {key: value for key, value in result.items() if key not in ACCOUNTS}
        self.compare(name, body, first, last, actual)

    def compare(self, name, body, first, last, actual):
        """Raise Broken with the commits in question unless some state gives this answer."""
        states = self.recorder.states[first : last + 1]
        if any(answer_of(state, name, body) == actual for state in states):
            return
        older = [
            i for i, s in enumerate(self.recorder.states[:first]) if answer_of(s, name, body) == actual
        ]
        raise Broken(
            f"an answer of no committed state from {first} to {last}"
            + (f", but of the older states {older[-3:]}" if older else ""),
            {"query": [name, body], "states": [answer_of(state, name, body) for state in states[:3]]},
            {"answer": actual, "commits": self.recorder.between(first, last)},
        )

    def count(self, name):
        """Metadata counts the rows of one committed state."""
        first = self.recorder.visible
        response = self.post(name, "/metadata", None, method="GET")
        states = self.recorder.states[first:]
        if response.status_code == 200:
            counts = {len(state[name][0]) for state in states if name in state}
            ensure(
                response.json()["approx_row_count"] in counts, "row count", list(counts), response.text
            )
        elif response.status_code == 404:
            ensure(any(name not in state for state in states), "a missing namespace", name, None)

    def increment(self):
        """Read the counter, then add one if nobody else has in the meantime."""
        response = self.post(COUNTER, "/query", EVERYTHING)
        if response.status_code != 200:
            return
        value = response.json()["rows"][0]["n"]
        body = {"patch_rows": [{"id": 1, "n": value + 1}], "patch_condition": ["n", "Eq", value]}
        response = self.post(COUNTER, "", body)
        if response.status_code == 200 and response.json()["rows_patched"]:
            with self.lock:
                self.wins += 1

    def settled(self):
        """Nothing is lost and nothing is left running, open or half done."""
        recorder, store = self.recorder, self.store
        ensure(not recorder.faults, "text options that were not asked for", [], recorder.faults)
        # A job that a statement's interruption ended is taken up by the next write or start.
        if not self.interrupts:
            for name, last in recorder.states[-1].items():
                ensure(options_of(last.schema) == last.asked, "text options not in force", name, last)
        ensure(recorder.states[-1][COUNTER][0][1]["n"] == self.wins, "lost updates", self.wins)
        for name in (*NAMESPACES, COUNTER):
            self.read(name, EVERYTHING)
        with store.transaction() as db:
            stored = {row[0] for row in db.execute("SELECT name FROM namespaces")}
            ensure(
                stored == recorder.states[-1].keys(),
                "namespaces",
                list(recorder.states[-1]),
                list(stored),
            )
            for name in stored:
                problems = index.verify(store, db, name)
                ensure(not problems, "index verifier", [], problems)
            for sql in (
                "PRAGMA foreign_key_check",
                "SELECT pid FROM payloads WHERE pid NOT IN (SELECT pid FROM docs)",
                "SELECT token FROM pending",
            ):
                left = [tuple(row) for row in db.execute(sql)]
                ensure(not left, f"left behind: {sql}", [], left)
        ensure(recorder.open == 0, "open transactions at the end", 0, recorder.open)
        # A request may look at the namespace, admit the query and then read it.
        ensure(recorder.peak <= 3 * THREADS, "open transactions", 3 * THREADS, recorder.peak)
        ensure(store.query_limit.stats() == {"tickets": 0, "executing": 0}, "query slots still taken")
        ensure(not store.query_gate._active, "namespace slots still taken")
        gc.collect()
        with recorder.real_transaction() as db:
            db.commit()
            busy = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
        ensure(busy == 0, "a connection still holds a snapshot")
        files = [os.path.realpath(f"/proc/self/fd/{fd}") for fd in os.listdir("/proc/self/fd")]
        ensure(files.count(str(store.path.resolve())) == 0, "database files left open")


@contextmanager
def _settings(seed, directory):
    """The thresholds of a round; every cluster is probed, because the oracle is exact."""
    rng = random.Random(f"{seed}/thresholds")
    thresholds = differential.draw_thresholds(rng, rng.choice(differential.PROFILES))
    with (
        differential.replaced(*thresholds),
        differential.environment(REEF_ANN_PROBES="all", REEF_INDEX=None, REEF_KEYS_FILE=None),
    ):
        # pytest keeps the exceptions of failed finalizers. One of a generator over a cursor would keep
        # the cursor, and with it the snapshot that a round expects to be gone.
        hook, sys.unraisablehook = sys.unraisablehook, _print_unraisable
        try:
            yield
        finally:
            sys.unraisablehook = hook


def _print_unraisable(failure):
    print(f"ignored in {failure.object!r}: {failure.exc_value!r}")


@pytest.mark.parametrize("seed", SEEDS)
def test_answers_are_of_committed_states(seed, pytestconfig):
    capture = pytestconfig.pluginmanager.getplugin("capturemanager")
    tally = Counter()
    before = sys.getswitchinterval()
    for number in range(ROUNDS):
        name = f"{seed}/{number}"
        with TemporaryDirectory(prefix="reef-conc-") as directory, _settings(name, directory):
            # Threads change places thousands of times more often than usual.
            sys.setswitchinterval(random.Random(name).choice([1e-6, 1e-4, before]))
            try:
                current = Round(name, directory, capture.global_and_fixture_disabled)
                current.run()
            finally:
                sys.setswitchinterval(before)
            tally += current.tally
            tally["interrupted"] += current.recorder.injected
            tally["commits"] += len(current.recorder.states) - 1
            assert not current.failures, "\n\n".join(current.failures)
    print(f"seed {seed}: {dict(sorted(tally.items()))}")
    assert tally["POST /query 200"] > ROUNDS * THREADS * STEPS * 0.2, tally


# --------------------------------------------------------------------------------------------------
# Old snapshots in one thread.


def make_schedule(seed, length):
    """Steps that hold up to four read transactions open across writes."""
    rng = random.Random(seed)
    steps = []
    for _ in range(length):
        name = rng.choice(NAMESPACES)
        roll = rng.random()
        if roll < 0.12:
            steps.append(["open", rng.randrange(4)])
        elif roll < 0.55:
            steps.append(["ask", rng.randrange(4), name, make_query(rng)])
        elif roll < 0.88:
            steps.append(["write", name, make_write(rng), rng.random() < 0.15])
        elif roll < 0.92:
            source = rng.choice([other for other in NAMESPACES if other != name])
            kind = rng.choice(["copy_from_namespace", "branch_from_namespace"])
            steps.append(["write", name, {kind: source}, False])
        else:
            steps.append([rng.choice(["drop", "unindex", "index"]), name])
    return json.loads(json.dumps(steps))


class Snapshots:
    """A store with several read transactions open, each expected to stay at its own state."""

    def __init__(self, directory):
        self.store = Store(Path(directory) / "snapshots.db")
        self.recorder = Recorder(self.store)
        self.held = {}

    def close(self, slot=None):
        """End one held transaction, or all of them."""
        for key in list(self.held) if slot is None else [slot]:
            if key in self.held:
                self.held.pop(key)[0].__exit__(None, None, None)

    def step(self, action, *args):
        """Take one step of a schedule."""
        if action == "open":
            self.close(args[0])
            transaction = self.store.transaction()
            db = transaction.__enter__()
            db.execute("SELECT count(*) FROM namespaces").fetchone()  # The snapshot starts here.
            self.held[args[0]] = transaction, db, self.recorder.states[-1]
        elif action == "ask":
            self.ask(*args)
        elif action == "write":
            name, body, abort = args
            before = self.recorder.states[-1]
            try:
                with self.store.transaction(write=True) as db:
                    self.store.write(db, name, body)
                    if abort:
                        raise Abort
            except (Abort, ValueError):
                ensure(self.recorder.states[-1] is before, "a refused write was recorded")
        else:
            with self.store.transaction(write=True) as db:
                if action == "drop":
                    db.execute("DELETE FROM namespaces WHERE name=?", args)
                    self.recorder.dropped(*args)
                elif action == "unindex":
                    index.drop(db, *args)
                elif self.store.info(db, *args, optional=True):
                    index.rebuild(self.store, db, *args)

    def ask(self, slot, name, body):
        """A query inside a held transaction, or in a new one when the slot is empty."""
        if slot not in self.held:
            with self.store.transaction() as db:
                return self.check(db, self.recorder.states[-1], name, body)
        _, db, state = self.held[slot]
        return self.check(db, state, name, body)

    def check(self, db, state, name, body):
        """The indexed answer in this transaction equals the evaluation over its state."""
        info = self.store.info(db, name, optional=True)
        actual = 404, None
        if info:
            try:
                source = IndexedSource(self.store, db, info)
                result, _ = search(source, body, info["schema"], info["metric"])
                actual = 200, json.loads(json.dumps(result))
            except ValueError:
                actual = 400, None
        expected = answer_of(state, name, body)
        ensure(actual == expected, "a snapshot answers from another state", expected, actual)
        problems = index.verify(self.store, db, name) if info else []
        ensure(not problems, "index verifier inside a snapshot", [], problems)


def run_schedule(seed, steps):
    """(position, error) of the first step that fails, or None."""
    with TemporaryDirectory(prefix="reef-snap-") as directory, _settings(seed, directory):
        snapshots = Snapshots(directory)
        try:
            for position, step in enumerate(steps):
                try:
                    snapshots.step(*step)
                    faults = snapshots.recorder.faults
                    ensure(not faults, "text options that were not asked for", [], faults)
                except Exception as error:
                    return position, error
        finally:
            snapshots.close()
    return None


@pytest.mark.parametrize("seed", SEEDS)
def test_held_snapshots_do_not_move(seed):
    for number in range(ROUNDS):
        name = f"{seed}/{number}"
        steps = make_schedule(name, STEPS * THREADS)
        failure = run_schedule(name, steps)
        if failure is None:
            continue
        kind = getattr(failure[1], "kind", type(failure[1]))

        def fails(shorter, name=name, kind=kind):
            again = run_schedule(name, shorter)
            return again is not None and getattr(again[1], "kind", type(again[1])) == kind

        smallest = reduce(steps[: failure[0] + 1], fails)
        last = run_schedule(name, smallest) or failure
        lines = "\n".join(f"  {json.dumps(step)}" for step in smallest)
        pytest.fail(f"seed={name} step={failure[0]}\n{lines}\n{last[1]!r}", pytrace=False)


def test_a_planted_stale_read_is_found(monkeypatch):
    """Answers taken from a cache that a write does not empty are noticed."""
    monkeypatch.setattr(sys.modules[__name__], "THREADS", 3)
    cache = {}
    real = Round.post

    def stale(self, name, tail, body, **options):
        if tail != "/query" or name == COUNTER:
            return real(self, name, tail, body, **options)
        return cache.setdefault((name, json.dumps(body)), real(self, name, tail, body, **options))

    monkeypatch.setattr(Round, "post", stale)
    monkeypatch.setattr(sys.modules[__name__], "make_query", lambda rng: dict(EVERYTHING))
    with TemporaryDirectory(prefix="reef-conc-") as directory, _settings("stale", directory):
        current = Round("stale", directory)
        current.run()
    assert "of the older states" in "".join(current.failures)
