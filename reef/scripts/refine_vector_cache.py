"""Check that the vector cache of reef/vector_cache.py behaves as tla/VectorCache.tla allows.

Readers, a cache warmer and a writer run in threads on one real Store. A seeded scheduler lets one
of them run at a time and may change between them before every access to the cache, so the recorded
order is the real order. TLC replays every trace through the specification with
tla/VectorCacheTrace.tla and checks the invariants in every state. tla/README-vector_cache.md
describes the model.

REEF_VECTOR_CACHE_SEED and REEF_VECTOR_CACHE_TRACES set the seed and the number of traces. TLA2TOOLS
is the path of tla2tools.jar and JAVA the command that runs it.
"""

import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple
from unittest import mock

from reef import ann, bodies, index, ivf, vector_cache
from reef.config import env_int
from reef.deadline import QueryCancelled
from reef.models import search
from reef.source import IndexedSource
from reef.store import Plan, Store
from reef.warm import Warmer

SPECIFICATION = Path(__file__).resolve().parent.parent / "tla"
MODULES = ("VectorCache.tla", "VectorCacheTrace.tla")
NAMESPACES = ("a", "b")
COLUMNS = ("v", "w")
PLACES = [(name, column) for name in NAMESPACES for column in COLUMNS]
IDS = range(1, 7)
DIMS = 2
READERS = 3
WRITER = READERS + 1
SPARE_BYTES = 50
GROUPS = ((3, 1), (5, 1), (8, 2), (12, 1), (24, 2))
TRACES_PER_REPLAY = 400
SCHEMA = {"id": "uint", "n": "uint", "v": f"[{DIMS}]f32", "w": f"[{DIMS}]f32"}
INVARIANTS = (
    "AnswerIsSnapshot CachedColumnIsWhole CacheLeadsToEverySnapshot RevisionNamesOneState "
    "CachedRevisionIsCommitted MemoryIsBounded OneColumnPerPlace OneProducerPerPlace"
).split()
EXPECTED = (
    "hit",
    "hit with changes",
    "miss",
    "pass",
    "pass over",
    "read store",
    "reserve refused",
    "start after a later column",
    "put merged",
    "put loaded",
    "put evicting others",
    "put behind a later column",
    "fail",
    "roll back",
    "rest",
    "forget",
    "put kept out by columns in use",
    "answer from an old snapshot",
)
PATIENCE_SECONDS = 120
TIMEOUT_SECONDS = 900


class RollBack(Exception):
    """Raised on purpose in a write transaction whose write is complete."""


class Focus(NamedTuple):
    """The place that a trace prefers, and the share of its searches and changes that go there.

    A share of 1 means a trace of small writes to one namespace whose readers all merge changes.
    """

    place: tuple
    share: float

    def choose(self, rng):
        """Return a place for the next search or change."""
        return self.place if rng.random() < self.share else rng.choice(PLACES)


class Turns:
    """Lets one of several threads run at a time, chosen by a seeded generator at every pause.

    With the probability `keep` the thread that ran last goes on, so that others stand still for long.
    """

    def __init__(self, rng, threads, keep):
        self.rng, self.running, self.keep = rng, threads, keep
        self.last = None
        self.changed = threading.Condition()
        self.chosen = {}

    def pause(self, me):
        """Stop until the generator chooses the thread `me`."""
        with self.changed:
            self.chosen[me] = False
            self.running -= 1
            self._choose()
            if not self.changed.wait_for(lambda: self.chosen[me], PATIENCE_SECONDS):
                raise AssertionError("The threads of a trace wait for each other")
            del self.chosen[me]

    def leave(self):
        """End the part of a thread."""
        with self.changed:
            self.running -= 1
            self._choose()

    def _choose(self):
        if not self.running and self.chosen:
            if self.last not in self.chosen or self.rng.random() >= self.keep:
                self.last = self.rng.choice(sorted(self.chosen))
            self.chosen[self.last] = True
            self.running = 1
            self.changed.notify_all()


class Recorder:
    """Records what the threads of a trace do to a store and its cache, by hooks around the real code.

    A hook does nothing in a thread that takes no part in a trace.
    """

    def __init__(self, path):
        self.local = threading.local()
        self.identities, self.history = {}, {}
        self.clock = 0.0
        self.store = Store(path)
        self.real_lock = self.store._write_lock
        self.store._write_lock = self.write_lock
        self.real = {
            "view": vector_cache.view,
            "loading": vector_cache.loading,
            "View": vector_cache.View,
            "get": vector_cache._Cache.get,
            "put": vector_cache._Cache.put,
            "alone": vector_cache._Cache.alone,
            "forget": vector_cache._Cache.forget,
            "add": vector_cache._Loading.add,
        }

    @contextmanager
    def installed(self):
        """Put the hooks in place."""
        hooks = [
            mock.patch.object(vector_cache, "view", self.view),
            mock.patch.object(vector_cache, "loading", self.loading),
            mock.patch.object(vector_cache, "View", self.make_view),
            mock.patch.object(vector_cache._Cache, "get", lambda *args: self.get(*args)),
            mock.patch.object(vector_cache._Cache, "put", lambda *args: self.put(*args)),
            mock.patch.object(vector_cache._Cache, "alone", lambda *args: self.alone(*args)),
            mock.patch.object(vector_cache._Cache, "forget", lambda *args: self.forget(*args)),
            mock.patch.object(vector_cache, "monotonic", lambda: self.clock),
            mock.patch.object(vector_cache._Loading, "add", lambda *args: self.add(*args)),
        ]
        for hook in hooks:
            hook.start()
        try:
            yield
        finally:
            for hook in hooks:
                hook.stop()

    def begin(self, rng, turns):
        """Start a trace from the present state of the store and its cache."""
        self.rng, self.turns, self.events = rng, turns, []
        self.known = self.stored()
        return {"db": self.known, "cache": self.cached(), "events": self.events}

    def join(self, number):
        """Make this thread the reader `number` of the trace."""
        self.local.me, self.local.db, self.local.failing = number, None, False
        self.local.missed = False
        self.local.phase = self.local.again = self.local.opened = None

    @property
    def taking_part(self):
        """Whether this thread belongs to a trace."""
        return getattr(self.local, "me", None) is not None

    def pause(self):
        """Let another thread run."""
        self.turns.pause(self.local.me)

    def note(self, kind, **details):
        """Record an event of this thread."""
        self.events.append({"kind": kind, "r": self.local.me} | details)

    def state(self, db, place):
        """Return (identity, revision, floor, vectors, log) of a column, as a connection sees it."""
        identity, revision = db.execute(
            "SELECT identity,rev FROM index_meta JOIN namespace_sizes USING(name) WHERE name=?",
            place[:1],
        ).fetchone()
        floor = db.execute(
            "SELECT rev FROM vector_change_floor WHERE name=? AND col=?", place
        ).fetchone()
        log = db.execute("SELECT rev,key FROM vector_changes WHERE name=? AND col=?", place)
        entries = {(rev, int(key)) for rev, key in log}
        rows = db.execute(bodies.resolved(db, ivf.SCAN), place).fetchall()
        vectors = contents([key for key, _ in rows], [bodies.vector(blob, DIMS) for _, blob in rows])
        number = self.identities.setdefault(identity, len(self.identities) + 1)
        return number, revision, floor[0] if floor else 0, vectors, entries

    def stored(self):
        """Return the committed state of every place."""
        with self.store.transaction() as db:
            states = [self.state(db, place) for place in PLACES]
        for place, (identity, revision, _, vectors, _) in enumerate(states, 1):
            self.history[place, identity, revision] = vectors
        return states

    def cached(self):
        """Return (place, identity, revision, vectors, whether it is in use, committed vectors)."""
        found, cache = [], vector_cache._of(self.store)
        for key, column in cache._columns.items():
            place = PLACES.index(key) + 1
            identity = self.identities[column.identity]
            committed = self.history.get((place, identity, column.revision))
            if committed is None:
                raise AssertionError(f"Revision {column.revision} of {key} is cached but not committed")
            vectors = contents(column.keys, column.matrix)
            used = cache._last_use[key] > self.clock - vector_cache.IN_USE_SECONDS
            found.append((place, identity, column.revision, vectors, used, committed))
        return found

    def busy(self):
        """Return {(place, documents)} of the columns that are being produced."""
        producing = vector_cache._of(self.store)._busy.items()
        return {(PLACES.index(key) + 1, size // vector_cache._size(1, DIMS)) for key, size in producing}

    @contextmanager
    def write_lock(self, db):
        """Record a write transaction of Store._write_lock from its lock to its commit."""
        if not self.taking_part:
            with self.real_lock(db):
                yield
            return
        try:
            with self.real_lock(db):
                yield
        except RollBack:
            self.local.opened = None
            self.note("roll back", db=self.stored())
            raise
        self.commit()

    def commit(self):
        """Record what the last transaction, or another Store, left in the database."""
        states = self.stored()
        if self.local.opened:
            self.note("commit", db=states)
        elif states != self.known:
            self.note("store", db=states)
        self.local.opened, self.known = None, states
        self.pause()

    def opened(self, db):
        """Record what the open transaction of this thread has written."""
        self.local.opened = True
        self.note("open", db=[self.state(db, place) for place in PLACES])
        self.pause()

    def snapshot(self, db, place):
        """Record that this thread reads a place in the snapshot of a connection."""
        self.finish()
        self.local.db, self.local.again = db, False
        inside = bool(self.local.opened)
        number = PLACES.index(place) + 1
        self.note("begin", p=number, snap=self.state(db, place), inside=inside)

    def finish(self):
        """Record that this thread has done with its snapshot."""
        self.leave()
        if self.local.db is not None:
            self.note("end")
        self.local.db = None

    def leave(self):
        """Record that this thread did nothing about a lookup that found no column."""
        if self.local.missed:
            self.note("leave")
        self.local.missed = False

    def view(self, source, name):
        """Record vector_cache.view: the lookup, with the merge of many changes."""
        if not self.taking_part:
            return self.real["view"](source, name)
        if source.db is not self.local.db:
            self.snapshot(source.db, (source.name, name))
        if self.local.again:
            self.leave()
            self.note("again")
        self.local.phase, self.local.again = "view", True
        self.local.looked = self.local.reserved = False
        found = self.real["view"](source, name)
        if found is None:
            if self.local.looked:
                self.note("miss", cache=self.cached())
            else:
                self.note("pass")
            self.local.missed = True
        elif not self.local.reserved:
            self.note("enough")
        return found

    def make_view(self, column, changed):
        """Record vector_cache.View, a lookup that found a usable column."""
        found = self.real["View"](column, changed)
        if self.taking_part:
            vectors = found.vectors(found.keys)
            vec = contents([*vectors], [*vectors.values()])
            self.note("hit", vec=vec, cache=self.cached(), changes=len(changed))
        return found

    @contextmanager
    def loading(self, source, name, dims):
        """Record vector_cache.loading: the reservation, the batches and the store of a column."""
        if not self.taking_part:
            with self.real["loading"](source, name, dims) as collected:
                yield collected
            return
        self.local.phase, self.local.reserved = "load", False
        self.local.missed = False
        with self.real["loading"](source, name, dims) as collected:
            if not self.local.reserved:
                self.note("read store")
            yield collected

    def get(self, cache, place):
        """Record _Cache.get, in a lookup or behind a reservation."""
        if not self.taking_part:
            return self.real["get"](cache, place)
        self.pause()
        column = self.real["get"](cache, place)
        self.local.looked = True
        if self.local.phase == "load":
            self.note("start" if self.local.free else "pass over", cache=self.cached())
        return column

    def put(self, cache, place, column, budget):
        """Record _Cache.put."""
        if not self.taking_part:
            return self.real["put"](cache, place, column, budget)
        self.pause()
        before = {key for key in cache._columns if key != place}
        self.real["put"](cache, place, column, budget)
        evicted = len(before - set(cache._columns))
        merged = self.local.phase == "view"
        late = cache._columns.get(place, column).revision > column.revision
        kept_out = cache._columns.get(place) is not column and not late
        self.note(
            "put", cache=self.cached(), evicted=evicted, merged=merged, late=late, kept_out=kept_out
        )

    def forget(self, cache, name):
        """Record _Cache.forget."""
        self.pause()
        self.real["forget"](cache, name)
        self.note("forget", cache=self.cached())

    def rest(self):
        """Let so much time pass that no cached column counts as in use."""
        self.pause()
        self.clock += vector_cache.IN_USE_SECONDS
        self.note("rest", cache=self.cached())

    @contextmanager
    def alone(self, cache, place, size, budget):
        """Record _Cache.alone."""
        if not self.taking_part:
            with self.real["alone"](cache, place, size, budget) as free:
                yield free
            return
        self.pause()
        self.local.reserved, merge = True, self.local.phase == "view"
        try:
            with self.real["alone"](cache, place, size, budget) as free:
                self.local.free = free
                self.note("reserve", merge=merge, free=free, busy=self.busy())
                try:
                    yield free
                finally:
                    if free:
                        self.pause()
        finally:
            if self.local.free:
                self.note("release", busy=self.busy())

    def add(self, load, keys, matrix):
        """Record _Loading.add: one batch of a load, or the end of a query that is out of time."""
        if self.taking_part:
            self.pause()
            if self.local.failing:
                self.note("fail")
                raise QueryCancelled("The client of a trace left")
        self.real["add"](load, keys, matrix)
        if self.taking_part:
            end = len(load.keys)
            read = load.matrix[end - len(keys) : end]
            self.note("batch", batch=set(map(int, keys)), vec=contents(keys, read))

    def query(self, db, place):
        """Answer a search of a column in a snapshot, and record which vectors it saw."""
        name, column = place
        info = self.store.info(db, name)
        source = IndexedSource(self.store, db, info)
        body = {"rank_by": [column, "kNN", [0, 1]], "top_k": 100, "include_attributes": [column]}
        rows = search(source, body, info["schema"], info["metric"])[0]["rows"]
        scores = [round(math.sqrt(row["$dist"])) for row in rows]
        if [row.get(column) for row in rows] != [[score, 1] for score in scores]:
            raise AssertionError(f"The distances and vectors of an answer differ: {rows}")
        self.note("answer", vec=contents([row["id"] for row in rows], [[one, 1] for one in scores]))


def contents(keys, vectors):
    """Return the first component of the vector of every document in IDS, 0 without one."""
    if len(keys) != len(vectors):
        raise AssertionError(f"{len(keys)} keys belong to {len(vectors)} vectors")
    if [*map(int, keys)] != sorted(set(map(int, keys))) and not isinstance(vectors, list):
        raise AssertionError(f"The keys are out of order: {keys}")
    found = {int(key): vector for key, vector in zip(keys, vectors)}
    if found.keys() - set(IDS):
        raise AssertionError(f"Unknown keys: {keys}")
    return tuple(number(found[key]) if key in found else 0 for key in IDS)


def number(vector):
    """Return the first component of a vector that a trace wrote; 99 for one that no trace writes."""
    first, second = map(float, vector)
    return int(first) if first in (1, 2, 3, 4) and second == 1 else 99


def rows(rng, keys):
    """Return documents with random vectors."""
    return [
        {"id": key, "n": rng.randrange(9)} | {name: [rng.randint(1, 4), 1] for name in COLUMNS}
        for key in keys
    ]


def lose(recorder, db, name, keys, column):
    """Store documents without one of their vectors, which no request can do."""
    store = recorder.store
    info = store.info(db, name)
    layout = info["schema"], info["metric"]
    changed = {row["id"]: row | {column: None} for row in store.documents(db, name) if row["id"] in keys}
    store._persist(db, name, info, Plan(layout, *layout, changed, [], {}, True))


def create(recorder, db, rng, name):
    """Write a namespace anew."""
    body = {"schema": SCHEMA, "distance_metric": "euclidean_squared"}
    keys = rng.sample(IDS, rng.randint(1, len(IDS)))
    recorder.store.write(db, name, body | {"upsert_rows": rows(rng, sorted(keys))})


def write(recorder, rng, focus):
    """Make one change of the store: a write, a rebuild, or another Store that opens the database.

    Most changes concern the place of the Focus, which most searches of the trace read.
    """
    store, name = recorder.store, focus.choose(rng)[0]
    keys = sorted(rng.sample(IDS, rng.choice((1, 1, 2, 3))))
    step = (
        "upsert"
        if focus.share == 1
        else rng.choice(
            ["upsert"] * 5
            + ["forget"]
            + ["delete"] * 3
            + ["lose", "lose", "patch", "inside", "inside", "rebuild", "recreate", "branch", "reopen"]
        )
    )
    if step == "reopen":
        Store(store.path)
        recorder.commit()
        return
    if step == "forget":
        vector_cache.forget(store, name)
        return
    with store.transaction(write=True) as db:
        if step == "upsert":
            store.write(db, name, {"upsert_rows": rows(rng, keys)})
        elif step == "delete":
            store.write(db, name, {"deletes": keys})
        elif step == "patch":
            store.write(db, name, {"patch_rows": [{"id": key, "n": 5} for key in keys]})
        elif step == "lose":
            lose(recorder, db, name, keys, rng.choice(COLUMNS))
        elif step == "rebuild":
            index.rebuild(store, db, name)
        elif step == "recreate":
            db.execute("DELETE FROM namespaces WHERE name=?", (name,))
            create(recorder, db, rng, name)
        elif step == "branch":
            other = NAMESPACES[1 - NAMESPACES.index(name)]
            if full(recorder, db, other):
                db.execute("DELETE FROM namespaces WHERE name=?", (name,))
                store.write(db, name, {"branch_from_namespace": other})
        else:
            write_and_read(recorder, db, rng, name, keys)


def full(recorder, db, name):
    """Whether every column of a namespace has a vector."""
    return all(any(recorder.state(db, (name, column))[3]) for column in COLUMNS)


def write_and_read(recorder, db, rng, name, keys):
    """Search in a write transaction, before and after its write, and maybe take it back."""
    place = name, rng.choice(COLUMNS)
    if rng.random() < 0.5:
        recorder.snapshot(db, place)
        recorder.query(db, place)
        recorder.finish()
    recorder.store.write(db, name, {"upsert_rows": rows(rng, keys)})
    recorder.opened(db)
    recorder.snapshot(db, place)
    recorder.query(db, place)
    recorder.finish()
    recorder.pause()
    if rng.random() < 0.6:
        raise RollBack


def read(recorder, rng, warmer, focus):
    """Use the cache once: searches in one snapshot, or a run of the warmer."""
    local = recorder.local
    if rng.random() < 0.4:
        recorder.rest()
    local.failing = rng.random() < (0.05 if focus.share == 1 else 0.15)
    try:
        if rng.random() < 0.2:
            warmer._warm(rng.choice(NAMESPACES))
        else:
            place = focus.choose(rng)
            with recorder.store.transaction() as db:
                recorder.snapshot(db, place)
                for _ in range(rng.choice((1, 1, 2))):
                    recorder.pause()
                    recorder.query(db, place)
    except QueryCancelled:
        if not local.failing:
            raise
    recorder.finish()


def run_trace(recorder, warmer, rng):
    """Let readers and a writer work at once; return what happened."""
    turns = Turns(rng, READERS + 1, rng.choice((0, 0.5, 0.85)))
    if rng.random() < 0.3:
        vector_cache._caches.pop(recorder.store, None)
    trace = recorder.begin(rng, turns)
    focus = Focus(rng.choice(PLACES), rng.choice((0.6, 1)))
    narrow = focus.share == 1
    seeds, faults = [rng.random() for _ in range(READERS + 1)], []

    def work(me):
        own = random.Random(seeds[me - 1])
        recorder.join(me)
        try:
            recorder.pause()
            for _ in range(own.randint(*((2, 4) if narrow else (1, 3)))):
                if me != WRITER:
                    read(recorder, own, warmer, focus)
                    continue
                try:
                    write(recorder, own, focus)
                except RollBack:
                    recorder.pause()
        except BaseException as error:
            faults.append(error)
        finally:
            turns.leave()

    threads = [threading.Thread(target=work, args=(me,)) for me in range(1, READERS + 2)]
    thresholds = [
        mock.patch.object(vector_cache, "CHANGED_SHARE", 0 if narrow else rng.choice((0, 0, 0.3, 1))),
        mock.patch.object(vector_cache, "RELOAD_SHARE", 10 if narrow else rng.choice((0.25, 1, 10))),
        mock.patch.object(ivf, "LOG_ROWS", 50 if narrow else rng.choice((2, 5, 50))),
    ]
    for one in thresholds:
        one.start()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    for one in thresholds:
        one.stop()
    if faults:
        raise AssertionError(f"A thread of a trace failed: {faults[0]!r}") from faults[0]
    return trace


def tuples(value):
    """Return a sequence as a tuple in TLA+."""
    return "<<" + ",".join(map(str, value)) + ">>"


def state_literal(state):
    """Return a stored state in TLA+."""
    identity, revision, floor, vectors, log = state
    entries = "{" + ",".join(tuples(entry) for entry in sorted(log)) + "}"
    return f"S({identity},{revision},{floor},{tuples(vectors)},{entries})"


def field_literal(name, value):
    """Return one field of an event in TLA+."""
    if name == "snap":
        return state_literal(value)
    if name == "db":
        return tuples(map(state_literal, value))
    if name == "cache":
        return tuples(tuples((*one[:3], f"V({tuples(one[3])})", str(one[4]).upper())) for one in value)
    if name == "vec":
        return f"V({tuples(value)})"
    if name == "busy":
        return "{" + ",".join(tuples(one) for one in sorted(value)) + "}"
    if name == "batch":
        return "{" + ",".join(map(str, sorted(value))) + "}"
    if isinstance(value, bool):
        return str(value).upper()
    return f'"{value}"' if isinstance(value, str) else str(value)


def trace_literal(trace):
    """Return a trace in TLA+."""
    columns = (
        f"C({place},{identity},{revision},{tuples(vectors)},{str(used).upper()},{tuples(committed)})"
        for place, identity, revision, vectors, used, committed in trace["cache"]
    )
    unused = {"changes", "evicted", "merged", "late", "kept_out"}
    events = (
        "["
        + ",".join(f"{key}|->{field_literal(key, event[key])}" for key in event if key not in unused)
        + "]"
        for event in trace["events"]
    )
    return (
        f"[db|->{field_literal('db', trace['db'])},cache|->{tuples(columns)},events|->{tuples(events)}]"
    )


def replay(traces, budget):
    """Let TLC replay the traces; return the number of states, or raise with the refused event."""
    jar = Path(os.environ.get("TLA2TOOLS", "tla2tools.jar")).resolve()
    if not jar.is_file():
        raise SystemExit("Set TLA2TOOLS to the path of tla2tools.jar")
    names = [f"Trace{number}" for number in range(1, len(traces) + 1)]
    module = [
        "---- MODULE VectorCacheTraceData ----",
        "EXTENDS VectorCache",
        "V(numbers) == [k \\in Keys |-> IF numbers[k] = 0 THEN None ELSE numbers[k]]",
        "S(i, r, f, v, l) == [identity |-> i, revision |-> r, floor |-> f, vec |-> V(v), log |-> l]",
        "C(p, i, r, v, u, t) == "
        "[place |-> p, identity |-> i, revision |-> r, vec |-> V(v), truth |-> V(t), used |-> u]",
        *(f"{name} == {trace_literal(trace)}" for name, trace in zip(names, traces)),
        f"Traces == {tuples(names)}",
        "====",
    ]
    config = [
        "SPECIFICATION TraceSpec",
        "CONSTANTS",
        f"Places = {{{','.join(str(place) for place in range(1, len(PLACES) + 1))}}}",
        f"Keys = {{{','.join(map(str, IDS))}}}",
        f"Readers = {{{','.join(str(one) for one in range(1, READERS + 2))}}}",
        "Values = {}",
        "None = None",
        f"Budget = {budget}",
        "MaxRevision = 0",
        "MaxIdentity = 0",
        "WithTransactions = TRUE",
        "MayDecline = TRUE",
        "MayFail = TRUE",
        'Fault = "none"',
        "INVARIANTS",
        *INVARIANTS,
        "PROPERTIES",
        "NeverReplacedByOlder",
        "InUseStays",
    ]
    with tempfile.TemporaryDirectory() as work:
        for name in MODULES:
            shutil.copy(SPECIFICATION / name, work)
        Path(work, "VectorCacheTraceData.tla").write_text("\n".join(module) + "\n")
        Path(work, "VectorCacheTrace.cfg").write_text("\n".join(config) + "\n")
        options = ["-noGenerateSpecTE", "-workers", "2", "-metadir", str(Path(work, "states"))]
        command = [os.environ.get("JAVA", "java"), "-XX:+UseParallelGC", "-Xss64m", "-cp", str(jar)]
        done = subprocess.run(
            [*command, "tlc2.TLC", *options, "VectorCacheTrace.tla"],
            cwd=work,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
        )
    if done.returncode:
        raise AssertionError(explain(traces, done.stdout + done.stderr))
    states = int(re.search(r"(\d+) distinct states found, 0 states left", done.stdout)[1])
    expected = sum(len(trace["events"]) + 1 for trace in traces)
    if states != expected:
        raise AssertionError(f"TLC visited {states} states of the traces instead of {expected}")
    return states


def explain(traces, output):
    """Return what TLC refused: the reason, the trace and its last events."""
    reason = next((line for line in output.splitlines() if line.startswith("Error:")), "")
    places = [re.findall(rf"^/\\ {name} = (\d+)$", output, re.M) for name in ("trace", "step")]
    if not all(places):
        return output[-4000:]
    trace, step = (int(found[-1]) for found in places)
    events = [*enumerate(traces[trace - 1]["events"], 1)][:step]
    lines = [f"  {number}: {event}" for number, event in events[-25:]]
    return "\n".join([f"{reason} Trace {trace}, event {step}:", *lines])


def tally(traces, counts):
    """Count what the traces exercise."""
    for trace in traces:
        newest, begun = trace["db"], {}
        for event in trace["events"]:
            kind = event["kind"]
            counts["events"] += 1
            if kind in ("store", "commit"):
                newest = event["db"]
            if kind == "begin":
                begun[event["r"]] = event
            if kind in EXPECTED or kind in ("answer", "store", "commit"):
                counts[kind] += 1
            counts["hit with changes"] += bool(event.get("changes"))
            counts["reserve refused"] += event.get("free") is False
            counts["put evicting others"] += bool(event.get("evicted"))
            counts["put kept out by columns in use"] += bool(event.get("kept_out"))
            counts["put behind a later column"] += bool(event.get("late"))
            if kind == "put":
                counts["put merged" if event["merged"] else "put loaded"] += 1
            if kind == "answer":
                old = begun[event["r"]]
                stale = not old["inside"] and old["snap"] != newest[old["p"] - 1]
                counts["answer from an old snapshot"] += stale
            if kind == "start":
                old = begun[event["r"]]
                identity, revision = old["snap"][:2]
                counts["start after a later column"] += any(
                    one[0] == old["p"] and one[1] == identity and one[2] > revision
                    for one in event["cache"]
                )


def record(rng, documents, body_format, count):
    """Record traces under a budget of so many cached documents."""
    budget = documents * vector_cache._size(1, DIMS) + SPARE_BYTES
    settings = {vector_cache.BYTES_VARIABLE: str(budget), bodies.FORMAT_VARIABLE: str(body_format)}
    with (
        tempfile.TemporaryDirectory() as work,
        mock.patch.dict(os.environ, settings),
        mock.patch.object(ann, "SCAN_BATCH_ROWS", 2),
        mock.patch.object(vector_cache, "LOAD_ROWS", 2),
        mock.patch.object(ivf, "DRAIN_ROWS", 2),
        mock.patch.object(ivf, "MIN_DRAIN_ROWS", 1),
        mock.patch.object(index.settings, "drain_pause", 0),
    ):
        recorder = Recorder(Path(work) / "traces.db")
        for name in NAMESPACES:
            with recorder.store.transaction(write=True) as db:
                create(recorder, db, rng, name)
        warmer = Warmer(recorder.store)
        with recorder.installed():
            return [run_trace(recorder, warmer, rng) for _ in range(count)]


def main():
    """Record and replay the traces; return the exit status."""
    seed = os.environ.get("REEF_VECTOR_CACHE_SEED", "1")
    total = env_int("REEF_VECTOR_CACHE_TRACES", 3000, minimum=len(GROUPS))
    counts, states, replayed = Counter(), 0, 0
    for documents, body_format in GROUPS:
        rng = random.Random(f"{seed}/{documents}/{body_format}")
        setting = f"budget {documents} documents, body format {body_format}, seed {seed}"
        try:
            traces = record(rng, documents, body_format, total // len(GROUPS))
            for start in range(0, len(traces), TRACES_PER_REPLAY):
                states += replay(traces[start : start + TRACES_PER_REPLAY], documents)
        except AssertionError as error:
            print(f"Not a behaviour of VectorCache.tla ({setting}): {error}")
            return 1
        tally(traces, counts)
        replayed += len(traces)
    for name, count in sorted(counts.items()):
        print(f"{count:7} {name}")
    if total >= 1000 and (missing := [name for name in EXPECTED if not counts[name]]):
        print(f"The traces never reached: {missing}")
        return 1
    print(f"TLC replayed {replayed} traces of the vector cache in {states} states")
    return 0


if __name__ == "__main__":
    sys.exit(main())
