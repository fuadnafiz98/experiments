"""Compare tla/NamespaceDrop.tla with how the store deletes a namespace in short steps.

The specification is transcribed to Python and compared with every state and step that TLC finds for
small constants. Then random histories run on a real store, its startup work and its worker, whose
clock and pauses belong to this script: between two steps of a removal other clients write, create
the name again, branch or delete, and a crash leaves a copy of the files of an unfinished
transaction. A power failure leaves the files as they were at the last commit or copy of the log that
waited for the disk. After every commit the tables are read and have to be what the specification says.

REEF_NAMESPACE_DROP_SEED (default 1) and REEF_NAMESPACE_DROP_TRACES (default 300) set the seed and the
number of histories. TLA2TOOLS is the path of tla2tools.jar, JAVA the command that runs it, and
REEF_NAMESPACE_DROP_TLC=0 leaves out the comparison with TLC.
"""

import logging
import os
import random
import re
import shutil
import sqlite3
import sys
import tempfile
import time
from collections import Counter
from contextlib import closing, contextmanager
from itertools import chain, combinations
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple
from unittest import mock

from reef import builder, index, maintenance
from reef import store as store_module
from reef.store import StillDropped, Store
from reef.worker import DROP
from scripts.refine_admission_deadline import compare_graphs, explore, tlc_graph

SPECIFICATION = Path(__file__).parents[1] / "tla" / "NamespaceDrop.tla"
NAME, BRANCH = "ns", "branch"
UNOWNED = {"namespaces", "namespace_lifetimes", "operations", "dropped"}
RESTARTED_LOG = "vector_changes"
GROUP = 3
WINDOW = 12
FULL = 2
NOTHING = (False, 0, False, frozenset(), frozenset(), frozenset())
EVENTS = 14
DEPTH = 3
ACTIONS = set(
    "Create FindsOldRows Branch DropBranch Drop CreatorStep CreatorGivesUp Take WorkerStep WorkerFails"
    " Copy Crash PowerFailure Restart Resume".split()
)
EXPECTED = (
    "steps of the worker",
    "steps while a client creates the name",
    "removals finished by the delete",
    "crashes inside a step",
    "crashes between steps",
    "power failures that undo steps",
    "removals resumed by a start",
    "clients told to try again",
    "namespaces created over a removal",
    "removals beside a branch",
    "failed jobs",
    "writes to other namespaces between steps",
)


class State(NamedTuple):
    """The variables of the specification."""

    live: bool = False
    life: int = 0
    dropped: bool = False
    rows: frozenset = frozenset()
    branch: frozenset = frozenset()
    payloads: frozenset = frozenset()
    disk: tuple = NOTHING
    queued: bool = False
    running: bool = False
    creator: str = "idle"
    start: str = "done"
    up: bool = True
    crashes: int = 0
    faults: int = 0


class Constants(NamedTuple):
    """The constants of the specification."""

    keys: tuple
    limit: int
    lives: int
    crashes: int
    faults: int


def subsets(items, most):
    items = sorted(items)
    return map(frozenset, chain.from_iterable(combinations(items, n) for n in range(most + 1)))


def parts(rows, limit):
    """The sets of rows that one step may remove."""
    return [part for part in subsets(rows, limit) if part or not rows]


def synced(s):
    """What is stored is on the disk, too."""
    return s._replace(disk=s[: len(NOTHING)])


def stopped(s):
    idle = {"up": False, "queued": False, "running": False, "creator": "idle", "start": "done"}
    return s._replace(**idle, crashes=s.crashes + 1)


def removed(s, part):
    rows = s.rows - part
    return s._replace(rows=rows, dropped=bool(rows), payloads=s.payloads - (part - s.branch))


def drop(s, part):
    after = removed(s._replace(live=False), part)
    return after._replace(queued=s.queued or after.dropped)


def create(s, rows):
    return s._replace(live=True, life=s.life + 1, rows=s.rows | rows, payloads=s.payloads | rows)


def creator_step(s, part):
    after = removed(s, part) if s.dropped else s
    return after._replace(creator="removing" if after.dropped else "idle")


def worker_step(s, part, makes_way):
    after = removed(s, part) if s.dropped else s
    again = after.dropped and makes_way
    return after._replace(running=after.dropped and not makes_way, queued=s.queued or again)


def every_step(s, c):
    """Yield (action, state after it) for every action that the specification allows."""
    if not s.up:
        yield "Restart", s._replace(up=True, start="listing")
        return
    if not s.live and s.life < c.lives and s.creator == "idle":
        if s.dropped:
            yield "FindsOldRows", s._replace(creator="removing")
        else:
            for keys in subsets(c.keys, len(c.keys)):
                yield "Create", synced(create(s, frozenset((s.life + 1, key) for key in keys)))
    if s.live:
        if not s.branch:
            yield "Branch", synced(s._replace(branch=s.rows))
        for part in parts(s.rows, c.limit):
            yield "Drop", synced(drop(s, part))
    if s.branch:
        left = s.payloads - (s.branch - s.rows)
        yield "DropBranch", synced(s._replace(branch=frozenset(), payloads=left))
    if s.disk != synced(s).disk:
        yield "Copy", synced(s)
    removable = parts(s.rows, c.limit) if s.dropped else [frozenset()]
    if s.creator == "removing":
        yield "CreatorGivesUp", s._replace(creator="idle")
        for part in removable:
            yield "CreatorStep", creator_step(s, part)
    if s.queued and not s.running:
        yield "Take", s._replace(queued=False, running=True)
    if s.running:
        for part in removable:
            for makes_way in (False, True):
                yield "WorkerStep", worker_step(s, part, makes_way)
        if s.faults < c.faults:
            yield "WorkerFails", s._replace(faults=s.faults + 1, running=False, queued=True)
    if s.crashes < c.crashes:
        yield "Crash", stopped(s)
        if s.disk != synced(s).disk:
            yield "PowerFailure", stopped(State(*s.disk, *s[len(NOTHING) :]))
    if s.start == "listing":
        yield "Resume", s._replace(start="done", queued=s.queued or s.dropped)


def parse(found):
    """Return the State of a node in the graph that TLC writes."""

    def rows(text):
        numbers = [
            int(word)
            for word in text.replace("<<", " ")
            .replace(">>", " ")
            .replace(",", " ")
            .strip(" {}\n")
            .split()
        ]
        return frozenset(zip(numbers[::2], numbers[1::2], strict=True))

    def disk(text):
        live, life, dropped, sets = text.strip()[2:-2].split(",", 3)
        parts = re.findall(r"\{(.*?)\}", sets, re.DOTALL)
        return live.strip() == "TRUE", int(life), dropped.strip() == "TRUE", *map(rows, parts)

    def value(name, kind):
        text = found[name].strip()
        if kind is tuple:
            return disk(text)
        if kind is frozenset:
            return rows(text)
        return text == "TRUE" if kind is bool else int(text) if kind is int else text.strip('"')

    return State(*(value(name, kind) for name, kind in State.__annotations__.items()))


def compare_with_tlc(counts):
    """Compare the graphs without the names of the actions, which TLC omits for some of them."""
    actions = set()
    for c in (
        Constants((1, 2), 1, 2, 1, 1),
        Constants((1, 2, 3), 2, 1, 2, 1),
        Constants((1,), 1, 3, 1, 0),
    ):
        config = [
            "SPECIFICATION Spec",
            "CHECK_DEADLOCK FALSE",
            "CONSTANTS",
            f"Keys = {{{', '.join(map(str, c.keys))}}}",
            f"Limit = {c.limit}",
            f"MaxLives = {c.lives}",
            f"MaxCrashes = {c.crashes}",
            f"MaxFaults = {c.faults}",
        ]
        module = "---- MODULE Small ----\nEXTENDS NamespaceDrop\n====\n"
        states, steps = explore(State(), lambda s, c=c: every_step(s, c))
        actions |= {action for _, action, _ in steps}
        ours = states, {(before, "", after) for before, _, after in steps}
        states, steps = tlc_graph(SPECIFICATION, module, "\n".join(config) + "\n", parse)
        theirs = states, {(before, "", after) for before, _, after in steps}
        compare_graphs(c, ours, theirs, counts)
    if actions != ACTIONS:
        raise AssertionError(f"Actions without a compared step: {sorted(ACTIONS - actions)}")


class Difference(BaseException):
    """The store did what the specification does not allow; no handler of the product catches it."""


class Crashed(BaseException):
    """The process of a history was killed."""


class History:
    """One random history of a store, compared with the specification after every commit."""

    def __init__(self, rng, counts, directory):
        self.rng, self.counts, self.directory = rng, counts, Path(directory)
        self.files = self.depth = self.bodies = 0
        self.lives = {}
        self.log, self.stepping, self.calls, self.now = [], None, 0, 0.0
        self.crash_inside = False
        self.path = self.directory / "0.db"
        self.open()
        self.state = self.stored()
        self.sync()

    def sync(self):
        """Keep the files as they are on the disk now, and what they hold."""
        self.disk = {
            suffix: Path(f"{self.path}{suffix}").read_bytes()
            for suffix in ("", "-wal")
            if Path(f"{self.path}{suffix}").exists()
        }
        self.disk_state = self.state

    def open(self):
        """Start a process on the file."""
        self.store = Store(self.path)
        self.startup = maintenance.Startup(self.store)
        self.worker = self.startup.worker
        self.worker.make_way = lambda kinds=(): self.rng.random() < 0.3
        self.store.worker = self.worker
        self.running, self.starting = False, False
        real = self.store.transaction

        @contextmanager
        def transaction(write=False, **options):
            kind = options.get("kind", "write")
            before, self.calls = self.state if write else None, 0
            outer, self.stepping = self.stepping, kind if write else None
            try:
                with real(write, **options) as db:
                    durable = db.execute("PRAGMA synchronous").fetchone()[0] == FULL
                    yield db
                    if write and self.crash_inside:
                        self.crash_inside = False
                        self.crash("crashes inside a step" if kind == DROP else "crashes inside a write")
            finally:
                self.stepping = outer
            if write:
                name = options.get("name")
                self.committed(before, kind, name)
                removing = kind == DROP and before.live == self.state.live
                self.require(durable or removing, f"a {kind} of {name} may be lost")
                if durable:
                    self.sync()

        self.store.transaction = transaction

    def monotonic(self):
        """The clock of the steps: it goes on with every look at it, so a step takes a few groups."""
        self.calls += 1
        self.now += self.rng.choice((0.001, 0.02, 0.1))
        return self.now

    def sleep(self, seconds):
        """Between two steps of a removal, let others run."""
        if self.depth < DEPTH and self.rng.random() < 0.6:
            self.depth += 1
            try:
                self.event()
            finally:
                self.depth -= 1

    def crash(self, counted):
        """Copy the files as a killed process or a power failure leaves them and give up what runs."""
        self.counts[counted] += 1
        self.files += 1
        after = self.directory / f"{self.files}.db"
        if self.rng.random() < 0.4:
            self.lose_power(after)
        for suffix in ("", "-wal"):
            if Path(f"{self.path}{suffix}").exists():
                shutil.copy(f"{self.path}{suffix}", f"{after}{suffix}")
        self.path = after
        raise Crashed

    def copy_log(self, store, log):
        """The removal copies the log, which waits for the disk."""
        self.copies(store, log)
        self.sync()

    def lose_power(self, after):
        """Leave only what was on the disk, which has to lack no more than steps of a removal."""
        was, now = self.disk_state, self.state
        self.require((was.live, was.life) == (now.live, now.life), "a power failure undid an answer")
        self.require(was.rows >= now.rows, "a power failure lost rows")
        self.require(was.rows == now.rows or was.dropped, "a power failure brought back rows of nobody")
        self.counts["power failures"] += 1
        self.counts["power failures that undo steps"] += was.rows != now.rows
        for suffix, content in self.disk.items():
            Path(f"{after}{suffix}").write_bytes(content)
        self.path, self.state = after, was
        raise Crashed

    def stored(self):
        """The State that the tables show, with (life, table, key) for each row of the namespace.

        A document ID begins with the number of the request that wrote it. The life of its rows is the
        one in which they are first seen, which is right after that commit.
        """
        with closing(sqlite3.connect(self.path)) as db:
            life = db.execute(
                "SELECT generation FROM namespace_lifetimes WHERE name=?", (NAME,)
            ).fetchone()
            live = db.execute("SELECT 1 FROM namespaces WHERE name=?", (NAME,)).fetchone() is not None
            marked = db.execute("SELECT 1 FROM dropped WHERE name=?", (NAME,)).fetchone() is not None
            tables = [
                name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            ]
            present = (life[0] + 1) // 2 if life else 0

            def born(key):
                return self.lives.setdefault(key.split("-")[0], present)

            rows, others = set(), set()
            for table in tables:
                columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
                if table in UNOWNED or "name" not in columns:
                    continue
                if "key" in columns:
                    found = db.execute(f"SELECT DISTINCT key FROM {table} WHERE name=?", (NAME,))
                    rows |= {(born(key), table, key) for (key,) in found}
                elif db.execute(f"SELECT 1 FROM {table} WHERE name=? LIMIT 1", (NAME,)).fetchone():
                    others.add(table)
            branch = db.execute("SELECT key FROM docs WHERE name=?", (BRANCH,)).fetchall()
            alive = db.execute(
                "SELECT key,pid FROM docs WHERE name IN (?,?) AND pid IN (SELECT pid FROM payloads)",
                (NAME, BRANCH),
            ).fetchall()
            stored = db.execute(
                "SELECT count(*) FROM payloads WHERE pid NOT IN (SELECT pid FROM docs WHERE name='other')"
            ).fetchone()[0]

        def documents(keys):
            return frozenset((born(key), "docs", key) for (key,) in keys)

        payloads = documents({(key,) for key, _ in alive})
        self.require(stored == len({pid for _, pid in alive}), "a payload has no document")
        self.require(live or marked or not rows | others, f"rows left without a mark: {others or rows}")
        return State(
            live=live,
            life=present,
            dropped=marked,
            rows=frozenset(rows),
            branch=documents(branch),
            payloads=payloads,
        )

    def require(self, condition, reason):
        if not condition:
            raise Difference("\n".join([reason, "The history was:", *self.log]))

    def committed(self, before, kind, name):
        """Compare what a commit left with what the specification says of it."""
        after = self.stored()
        part = before.rows - after.rows
        if kind == DROP and name == NAME:
            self.counts["steps compared"] += 1
            limit = GROUP * (self.calls + 1)
            shared = {row for row in part if row[1] != "docs"}
            if before.live and not after.live:
                expected = drop(before, part)
            else:
                expected = removed(before, part) if before.dropped else before
            expected = expected._replace(payloads=before.payloads - ((part - shared) - before.branch))
            expected = expected._replace(queued=False, dropped=after.dropped)
            self.require(len(part) <= limit * 2, f"a step removed {len(part)} rows, not {limit * 2}")
            self.require(after.live or after.dropped or not after.rows, "a removal ended with rows left")
            self.require(after == expected, f"a removal left\n{after}\nand not\n{expected}")
            if before.live and not after.live and not after.dropped:
                self.counts["removals finished by the delete"] += 1
            if before.branch & before.rows and part:
                self.counts["removals beside a branch"] += 1
        elif after.live and not before.live:
            self.require(not before.dropped and not before.rows, "a namespace was created over old rows")
            self.require(after.life == before.life + 1, "a namespace was created twice")
        else:
            self.require(
                (after.life, after.dropped) == (before.life, before.dropped)
                and (after.live or after.rows == before.rows),
                f"a write of kind {kind} to {name} changed a deleted namespace",
            )
        self.state = after
        self.owned()
        self.read()

    def owned(self):
        """NewNamespaceIsClean and RemovalIsNeverForgotten."""
        s = self.state
        if s.live:
            self.require(not s.dropped, "a namespace exists and is being removed")
            self.require(
                all(row[0] == s.life for row in s.rows), "a namespace holds rows of an older one"
            )
        self.unowned = s.dropped and not (
            self.running or self.starting or (DROP, NAME) in self.worker._waiting
        )

    def read(self):
        """What a reader sees: nothing of a deleted namespace, all of a live one."""
        with self.store.transaction() as db:
            info = self.store.info(db, NAME, optional=True)
            self.require((info is not None) == self.state.live, "a reader sees a deleted namespace")
            if info is not None:
                seen = {str(row["id"]) for row in self.store.documents(db, NAME)}
                self.require(
                    seen == {row[2] for row in self.state.rows if row[1] == "docs"}, "wrong rows"
                )
                problems = index.verify(self.store, db, NAME)
                self.require(not problems, f"the index is wrong: {problems}")
            if self.state.branch:
                self.require(
                    len(list(self.store.documents(db, BRANCH))) == len(self.state.branch),
                    "a branch lost documents of its parent",
                )

    def note(self, text):
        self.log.append(f"{'  ' * self.depth}{text}")

    def event(self):
        """One action of a client, the worker or the machine, in the middle of what already runs."""
        s, choices = self.state, [self.other]
        choices += [self.create] * 3 if not s.live else [self.write, self.delete, self.delete]
        if s.live and not s.branch:
            choices.append(self.branch)
        if s.branch:
            choices.append(self.delete_branch)
        if self.worker._waiting and not self.running:
            choices += [self.work] * 3
        if self.rng.random() < 0.15:
            choices = [self.kill]
        self.rng.choice(choices)()

    def body(self):
        self.bodies += 1
        documents = [
            {
                "id": f"{self.bodies}-{number}",
                "vector": [1.0, float(number)],
                "text": f"word{number % 3} request{self.bodies}",
                "number": number,
                "flag": True,
            }
            for number in range(self.rng.randint(1, 12))
        ]
        schema = {"text": {"type": "string", "full_text_search": True, "glob": True}}
        return {"upsert_rows": documents, "distance_metric": "euclidean_squared", "schema": schema}

    def other(self):
        self.note("write to another namespace")
        self.store.submit("other", {"upsert_rows": [{"id": self.rng.randint(1, 3), "n": 1}]})
        if self.depth:
            self.counts["writes to other namespaces between steps"] += 1

    def create(self):
        """Create the name again; if old rows are left, the client removes them or runs out of time."""
        over = self.state.dropped
        self.note(f"create{' over a removal' if over else ''}")
        self.store.write_queue.wait = self.rng.choice((0, 1000)) if over else 1000
        steps = self.counts["steps compared"]
        try:
            self.store.submit(NAME, self.body())
            self.counts["namespaces created over a removal"] += over
        except StillDropped:
            self.note("told to try again")
            self.counts["clients told to try again"] += 1
        except ValueError:
            self.note("another client was first")
        if over:
            self.counts["steps while a client creates the name"] += self.counts["steps compared"] - steps

    def write(self):
        self.note("write")
        self.store.submit(NAME, self.body())

    def branch(self):
        self.note("branch")
        self.store.submit(BRANCH, {"branch_from_namespace": NAME})

    def delete_branch(self):
        self.note("delete the branch")
        self.store.drop(BRANCH)
        while (DROP, BRANCH) in self.worker._waiting:
            del self.worker._waiting[DROP, BRANCH]
            builder.finish_drop(self.store, BRANCH)
        self.state = self.stored()

    def delete(self):
        self.note("delete")
        self.crash_inside = self.rng.random() < 0.1
        self.require(self.store.drop(NAME) or self.depth, "a delete found no namespace")
        self.owned()
        self.require(not self.unowned, "nobody goes on with a removal")

    def work(self):
        """Take a job of the worker and run it, sometimes with an error or a crash in it."""
        for job in [job for job in self.worker._waiting if job[0] != DROP]:
            del self.worker._waiting[job]
        if job := next(iter(self.worker._waiting), None):
            del self.worker._waiting[job]
            self.note(f"the worker removes rows of {job[1]}")
            self.worker._running.append(job)
            self.running, steps = True, self.counts["steps compared"]
            self.crash_inside = self.rng.random() < 0.15
            failing = not self.crash_inside and self.rng.random() < 0.15
            fault = mock.patch.object(
                builder, "_remove_dropped", side_effect=sqlite3.DatabaseError("planted")
            )
            try:
                if failing:
                    self.counts["failed jobs"] += 1
                    with fault:
                        self.worker._run_job(job, self.startup._stop)
                else:
                    self.worker._run_job(job, self.startup._stop)
            finally:
                self.running = False
            self.counts["steps of the worker"] += self.counts["steps compared"] - steps
            self.owned()
            self.require(not self.unowned, "a removal is not finished and not queued")

    def kill(self):
        self.note("crash")
        self.crash("crashes between steps")

    def restart(self):
        """Open the files that a crash left and start again."""
        self.note("start")
        self.open()
        before, self.state = self.state, self.stored()
        lost = {row for row in before.rows - self.state.rows if row[1] != RESTARTED_LOG}
        before = before._replace(rows=self.state.rows)
        self.require(before == self.state and not lost, f"a crash changed what was committed: {lost}")
        self.sync()
        self.starting = True
        self.startup._resume_drops()
        self.starting = False
        self.counts["removals resumed by a start"] += self.state.dropped
        self.owned()
        self.require(not self.unowned, "a start forgot a removal")

    def run(self):
        """Some events, and then the worker alone until nothing is left."""
        clock = SimpleNamespace(monotonic=self.monotonic, sleep=self.sleep, time=time.time)
        self.copies = builder._copy_log
        with (
            mock.patch.object(builder, "time", clock),
            mock.patch.object(builder, "_copy_log", self.copy_log),
            mock.patch.object(store_module, "FIRST_DROP_SECONDS", self.rng.choice((0.05, 0.05, 5))),
            mock.patch.object(store_module.time, "monotonic", self.monotonic),
        ):
            for _ in range(EVENTS):
                try:
                    self.event()
                except Crashed:
                    self.depth, self.crash_inside = 0, False
                    self.restart()
            self.depth = DEPTH
            for _ in range(1000):
                if not self.worker._waiting:
                    break
                self.crash_inside = False
                with mock.patch.object(self.rng, "random", return_value=0.99):
                    self.work()
        self.require(not self.state.dropped, "a removal did not end")
        self.stored()


def main():
    logging.disable(logging.CRITICAL)
    counts = Counter()
    if os.environ.get("REEF_NAMESPACE_DROP_TLC") != "0":
        compare_with_tlc(counts)
    seed = int(os.environ.get("REEF_NAMESPACE_DROP_SEED", "1"))
    traces = int(os.environ.get("REEF_NAMESPACE_DROP_TRACES", "300"))
    sizes = mock.patch.multiple(builder, CLEAR_ROWS=GROUP, DROPPED_DOCUMENTS=GROUP, WINDOW_ROWS=WINDOW)
    with sizes, mock.patch.object(index.settings, "drain_pause", 0):
        for number in range(traces):
            with tempfile.TemporaryDirectory() as directory:
                try:
                    History(random.Random(f"{seed}-{number}"), counts, directory).run()
                except Difference as error:
                    print(f"History {number} of seed {seed}: {error}")
                    return 1
    print(f"traces: {traces}")
    for name, count in sorted(counts.items()):
        print(f"{name}: {count}")
    if missing := [name for name in EXPECTED if traces >= 300 and not counts[name]]:
        print(f"Never happened: {missing}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
