"""Compare tla/Durability.tla with the durable writes and operations of the server.

`Model`, a transcription of the specification, is first checked against every state and transition
that TLC exports for small scenarios. Then random histories run on the real application in a forked
process, which is killed with signal 9 at random points and started again on the same database.
After every step the stored rows and operations must be those of the model. Last, a whole Uvicorn
server is killed while clients write, copy and measure recall.

REEF_DURABILITY_REFINE_SEED, REEF_DURABILITY_REFINE_TRACES and REEF_DURABILITY_REFINE_KILLS set the
seed, the number of histories and the number of killed servers. TLA2TOOLS is the path of
tla2tools.jar and JAVA the command that runs it. REEF_DURABILITY_REFINE_TLC=0 leaves out the check
against TLC.
"""

import asyncio
import http.client
import json
import logging
import multiprocessing
import os
import random
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from contextlib import closing
from contextvars import ContextVar
from copy import copy as shallow_copy
from pathlib import Path
from typing import NamedTuple
from unittest import mock

from benchmarks.read_perf.shapes import Server
from reef import maintenance, operations
from reef import store as store_module
from reef.api import create_app
from reef.store import Store

ROOT = Path(__file__).parents[1]
SPECIFICATION = "Durability"
WAIT = 60
KEY = "refinement"
NAMES = ("a", "b")
KEYS = (1, 2)
UNLIMITED = 10**6
CALM = 0.2
ACTIVE = ("start", "begun", "seen", "failing")
WORKERS = ("task", "recovery", "retry")


class Request(NamedTuple):
    """An element of `What` in the specification."""

    kind: str
    name: str
    keys: tuple = ()
    source: str = ""


def put(name, keys):
    return Request("put", name, keys, name)


def clear(name, keys):
    return Request("clear", name, keys, name)


def bad(name, keys):
    return Request("bad", name, keys, name)


def drop(name):
    return Request("drop", name, (), name)


def copy(name, source):
    return Request("copy", name, (), source)


def recall(name):
    return Request("recall", name, (), name)


class Result(NamedTuple):
    code: int
    rows: tuple


class Op(NamedTuple):
    state: str
    pending: bool
    lives: tuple
    result: Result


class Phase(NamedTuple):
    phase: str
    tries: int
    seen: Result


class Disk(NamedTuple):
    """The variable `disk`; tuples in the order of the names, keys and requests."""

    live: tuple
    life: tuple
    rows: tuple
    ops: tuple


class Tx(NamedTuple):
    role: str
    of: int
    goal: str
    db: Disk | int
    left: frozenset
    before: Disk | int = 0
    group: tuple = ()


class State(NamedTuple):
    """The variables of the specification."""

    disk: Disk
    tx: Tx
    client: tuple
    run: tuple
    recovery: str
    up: bool
    crashes: int
    faults: int
    history: tuple


SHARED = "put", "clear", "bad"
NO_TX = Tx("none", 0, "none", 0, frozenset())


def replaced(values, position, value):
    """Return a tuple with another value at one position."""
    return (*values[:position], value, *values[position + 1 :])


class Model:
    """The operators and actions of the specification, by their names there."""

    def __init__(self, what, crashes=UNLIMITED, faults=UNLIMITED, retries=4, together=1, keys=len(KEYS)):
        self.what, self.max_crashes, self.max_faults = tuple(what), crashes, faults
        self.retries, self.together = retries, together
        self.no_rows = (0,) * keys
        self.waiting = Result(0, self.no_rows)
        self.no_op = Op("none", False, (0, 0), self.waiting)
        self.gone = self.no_op._replace(state="gone")
        self.resting = Phase("idle", 0, self.waiting)
        self.requests = range(1, len(self.what) + 1)
        self.tokens = [r for r in self.requests if self.asked(r).kind in ("copy", "recall")]

    def asked(self, r):
        return self.what[r - 1]

    def place(self, r):
        return NAMES.index(self.asked(r).name)

    def origin(self, r):
        return NAMES.index(self.asked(r).source)

    def failure(self, code):
        return Result(code, self.no_rows)

    def initial(self):
        count = len(self.what)
        absent = (False,) * len(NAMES), (0,) * len(NAMES), (self.no_rows,) * len(NAMES)
        disk = Disk(*absent, (self.no_op,) * count)
        run = ((self.resting,) * count,) * len(WORKERS)
        return State(disk, NO_TX, ("new",) * count, run, "listing", True, 0, 0, ())

    def lives(self, db, t):
        return db.life[self.place(t)], db.life[self.origin(t)]

    def create(self, db, n):
        if db.live[n]:
            return db
        return db._replace(live=replaced(db.live, n, True), life=replaced(db.life, n, db.life[n] + 1))

    def drop(self, db, n):
        if not db.live[n]:
            return db
        life, rows = replaced(db.life, n, db.life[n] + 1), replaced(db.rows, n, self.no_rows)
        return db._replace(live=replaced(db.live, n, False), life=life, rows=rows)

    def forget(self, db, n):
        ops = (
            self.gone if op.state != "none" and self.place(r) == n else op
            for r, op in zip(self.requests, db.ops, strict=True)
        )
        return db._replace(ops=tuple(ops))

    @staticmethod
    def with_op(db, t, **changes):
        return db._replace(ops=replaced(db.ops, t - 1, db.ops[t - 1]._replace(**changes)))

    def finished(self, db, t, result):
        return self.with_op(db, t, state="finished", pending=False, result=result)

    @staticmethod
    def runner(state, w, t):
        return state.run[WORKERS.index(w)][t - 1]

    @staticmethod
    def with_runner(state, w, t, one):
        at = WORKERS.index(w)
        return state._replace(run=replaced(state.run, at, replaced(state.run[at], t - 1, one)))

    @staticmethod
    def answered(state, r, how):
        return state._replace(client=replaced(state.client, r - 1, how))

    @staticmethod
    def free(state):
        return state.up and state.tx == NO_TX

    def open_request(self, state, r):
        if not self.free(state) or state.client[r - 1] != "new":
            return
        one, n, disk = self.asked(r), self.place(r), state.disk
        if one.kind in SHARED:
            tx = self.member(r, disk, ())
        elif one.kind == "drop":
            tx = Tx("client", r, "write", self.forget(self.drop(disk, n), n), frozenset())
        else:
            op = Op("queued", True, self.lives(disk, r), self.waiting)
            db = disk._replace(ops=replaced(disk.ops, r - 1, op))
            tx = Tx("client", r, "enqueue", db, frozenset())
        yield self.answered(state, r, "open")._replace(tx=tx)

    def member(self, r, before, group):
        db = self.create(before, self.place(r))
        return Tx("client", r, "write", db, frozenset(self.asked(r).keys), before, group)

    def members(self, state):
        """Return the requests that a commit would store now, or None if it is not possible now."""
        tx = state.tx
        if not state.up or tx.role not in ("client", "group"):
            return None
        if tx.role == "group":
            return tx.group
        return None if tx.left or self.invalid(state, tx.of) else (*tx.group, tx.of)

    def join(self, state, r):
        members = self.members(state)
        if members is None or state.tx.goal != "write" or state.client[r - 1] != "new":
            return
        if len(members) >= self.together or any(self.asked(m).kind not in SHARED for m in (*members, r)):
            return
        yield self.answered(state, r, "open")._replace(tx=self.member(r, state.tx.db, members))

    @staticmethod
    def taken_back(tx):
        return Tx("group", 0, "write", tx.before, frozenset(), 0, tx.group) if tx.group else NO_TX

    def store_row(self, state, k):
        tx = state.tx
        if not state.up or k not in tx.left:
            return
        n = self.place(tx.of)
        value = 0 if self.asked(tx.of).kind == "clear" else tx.of
        if tx.goal == "copy":
            value = state.disk.rows[self.origin(tx.of)][k - 1]
        rows = replaced(tx.db.rows, n, replaced(tx.db.rows[n], k - 1, value))
        yield state._replace(tx=tx._replace(db=tx.db._replace(rows=rows), left=tx.left - {k}))

    def invalid(self, state, r):
        one = self.asked(r)
        needs_namespace = one.kind in ("recall", "clear", "drop")
        db = state.tx.before if one.kind in SHARED else state.disk
        return one.kind == "bad" or needs_namespace and not db.live[self.place(r)]

    def commit_request(self, state):
        members = self.members(state)
        if members is None:
            return
        history = (*state.history, *(r for r in members if r not in self.tokens))
        state = state._replace(disk=state.tx.db, tx=NO_TX, history=history)
        for r in members:
            state = self.answered(state, r, "committed")
        yield state

    def refuse_request(self, state):
        if state.up and state.tx.role == "client" and self.invalid(state, state.tx.of):
            yield self.answered(state, state.tx.of, "refused")._replace(tx=self.taken_back(state.tx))

    def respond(self, state, r):
        if not state.up or state.client[r - 1] != "committed":
            return
        state = self.answered(state, r, "acked")
        if r in self.tokens:
            state = self.with_runner(state, "task", r, Phase("start", 0, self.waiting))
        yield state

    def list_pending(self, state):
        if not state.up or state.recovery != "listing":
            return
        listed = Phase("listed", 0, self.waiting)
        ones = tuple(listed if op.pending else self.resting for op in state.disk.ops)
        yield state._replace(
            recovery="working", run=replaced(state.run, WORKERS.index("recovery"), ones)
        )

    def may_start(self, state, w, t):
        phase = self.runner(state, w, t).phase
        busy = any(self.runner(state, w, other).phase in ACTIVE for other in self.tokens)
        return phase == "start" or w == "recovery" and phase == "listed" and not busy

    def copy_tx(self, state, w, t):
        disk, n, source = state.disk, self.place(t), self.origin(t)
        rows, code = disk.rows[source], 0
        if self.lives(disk, t) != disk.ops[t - 1].lives:
            code = 409
        elif not disk.live[source]:
            code = 404
        elif source == n or any(disk.rows[n]):
            code = 400
        if code:
            return Tx(w, t, "copy", self.finished(disk, t, self.failure(code)), frozenset())
        db = self.finished(self.create(self.drop(disk, n), n), t, Result(200, rows))
        return Tx(w, t, "copy", db, frozenset(k for k, row in enumerate(rows, 1) if row))

    def run_tx(self, state, w, t):
        disk, one = state.disk, self.runner(state, w, t)
        if one.phase in ("start", "listed"):
            return Tx(w, t, "begin", self.with_op(disk, t, state="working"), frozenset())
        if one.phase == "begun":
            return self.copy_tx(state, w, t)
        if one.phase == "seen":
            same = self.lives(disk, t) == disk.ops[t - 1].lives
            result = one.seen if same else self.failure(409)
            return Tx(w, t, "finish", self.finished(disk, t, result), frozenset())
        return Tx(w, t, "mark", self.finished(disk, t, one.seen), frozenset())

    def open_run(self, state, w, t):
        one = self.runner(state, w, t)
        ready = one.phase in ("seen", "failing") or self.may_start(state, w, t)
        ready = ready or one.phase == "begun" and self.asked(t).kind == "copy"
        if not self.free(state) or not ready:
            return
        if not state.disk.ops[t - 1].pending:
            yield self.with_runner(state, w, t, self.resting)
            return
        tx = self.run_tx(state, w, t)
        if one.phase == "listed":
            state = self.with_runner(state, w, t, one._replace(phase="start"))
        yield state._replace(tx=tx)

    def evaluate(self, state, w, t):
        one, op, n = self.runner(state, w, t), state.disk.ops[t - 1], self.place(t)
        if not state.up or self.asked(t).kind != "recall" or one.phase != "begun":
            return
        if op.state in ("gone", "finished"):
            seen = one.seen
        elif self.lives(state.disk, t) != op.lives:
            seen = self.failure(409)
        elif not state.disk.live[n]:
            seen = self.failure(404)
        else:
            seen = Result(200, state.disk.rows[n])
        yield self.with_runner(state, w, t, one._replace(phase="seen", seen=seen))

    def commit_run(self, state):
        tx = state.tx
        if not state.up or tx.role not in WORKERS or tx.left:
            return
        one = self.resting
        if tx.goal == "begin":
            one = self.runner(state, tx.role, tx.of)._replace(phase="begun")
        copied = tx.goal == "copy" and tx.db.ops[tx.of - 1].result.code == 200
        history = (*state.history, tx.of) if copied else state.history
        state = state._replace(disk=tx.db, tx=NO_TX, history=history)
        yield self.with_runner(state, tx.role, tx.of, one)

    def hand_over(self, state, w, t):
        state = self.with_runner(state, w, t, self.resting)
        if self.runner(state, "retry", t).phase == "idle":
            state = self.with_runner(state, "retry", t, Phase("start", 0, self.waiting))
        return state

    def after_fault(self, state, w, t, storage):
        tries = self.runner(state, w, t).tries
        if not storage:
            return self.with_runner(state, w, t, Phase("failing", tries, self.failure(500)))
        if w == "retry":
            return self.with_runner(state, w, t, Phase("start", 0, self.waiting))
        if w == "task" and tries < self.retries:
            return self.with_runner(state, w, t, Phase("start", tries + 1, self.waiting))
        return self.hand_over(state, w, t)

    def fault(self, state, storage):
        if not state.up or state.faults >= self.max_faults:
            return
        tx, state = state.tx, state._replace(faults=state.faults + 1)
        if tx.role == "client":
            yield self.answered(state, tx.of, "refused")._replace(tx=self.taken_back(tx))
        if tx.role in ("client", "group") and tx.group:
            failed = state._replace(tx=NO_TX)
            for r in {*tx.group, tx.of} - {0}:
                failed = self.answered(failed, r, "refused")
            yield failed
        elif tx.role in WORKERS and (storage or tx.goal != "mark"):
            yield self.after_fault(state, tx.role, tx.of, storage)._replace(tx=NO_TX)
        for w in WORKERS:
            for t in self.tokens:
                one = self.runner(state, w, t)
                ready = one.phase in ("begun", "seen") or one.phase == "failing" and storage
                if (ready or self.may_start(state, w, t)) and (tx.role, tx.of) != (w, t):
                    yield self.after_fault(state, w, t, storage)

    def expire(self, state, t):
        if self.free(state) and state.disk.ops[t - 1].state == "finished":
            ops = replaced(state.disk.ops, t - 1, self.gone)
            yield state._replace(disk=state.disk._replace(ops=ops))

    def crash(self, state):
        if not state.up or state.crashes >= self.max_crashes:
            return
        yield state._replace(
            up=False,
            crashes=state.crashes + 1,
            tx=NO_TX,
            client=tuple("lost" if how in ("open", "committed") else how for how in state.client),
            run=((self.resting,) * len(self.what),) * len(WORKERS),
            recovery="off",
        )

    def restart(self, state):
        if not state.up:
            yield state._replace(up=True, recovery="listing")

    def successors(self, state):
        """Return every state that `Next` allows after this one."""
        found = set()
        for r in self.requests:
            found.update(self.open_request(state, r), self.join(state, r))
            found.update(self.respond(state, r))
        found.update(*(self.store_row(state, k) for k in range(1, len(self.no_rows) + 1)))
        found.update(self.commit_request(state), self.refuse_request(state))
        found.update(self.list_pending(state), self.commit_run(state))
        for t in self.tokens:
            found.update(self.expire(state, t))
            for w in WORKERS:
                found.update(self.open_run(state, w, t), self.evaluate(state, w, t))
        found.update(self.fault(state, True), self.fault(state, False))
        found.update(self.crash(state), self.restart(state))
        return found

    def whole(self, state):
        """Return the states after the transaction that is open has stored its rows and ended."""
        for k in sorted(state.tx.left):
            (state,) = self.store_row(state, k)
        return {*self.commit_request(state), *self.refuse_request(state), *self.commit_run(state)}


def parse(text):
    """Return a TLA+ value as Python: records and functions as dict, sequences as tuple."""
    tokens = re.findall(r'"[^"]*"|\|->|:>|@@|<<|>>|[\[\](){},]|\w+', text)[::-1]

    def value():
        token = tokens.pop()
        if token == "[":
            return pairs("]")
        if token == "(":
            return pairs(")")
        if token in ("<<", "{"):
            end, items = {"<<": ">>", "{": "}"}[token], []
            while tokens[-1] != end:
                items.append(value())
                if tokens[-1] == ",":
                    tokens.pop()
            tokens.pop()
            return tuple(items) if end == ">>" else frozenset(items)
        if token in ("TRUE", "FALSE"):
            return token == "TRUE"
        return int(token) if token.isdigit() else token.strip('"')

    def pairs(end):
        found = {}
        while True:
            key = value()
            tokens.pop()
            found[key] = value()
            if tokens.pop() == end:
                return found

    return value()


def state_of(label):
    """Return the State in the label of a node that TLC exported."""
    text = label.replace("\\n", "\n").replace('\\"', '"').replace("\\\\", "\\")
    found = {
        name: parse(value)
        for name, value in re.findall(r"/\\ (\w+) = (.*?)(?=\n/\\ |\Z)", text, re.DOTALL)
    }

    def disk(raw):
        if raw == 0:
            return 0
        named = ([raw[field][name] for name in NAMES] for field in ("live", "life", "rows"))
        ops = tuple(Op(**{**op, "result": Result(**op["result"])}) for op in raw["ops"])
        return Disk(*map(tuple, named), ops)

    run = tuple(
        tuple(Phase(one["phase"], one["tries"], Result(**one["seen"])) for one in found["run"][w])
        for w in WORKERS
    )
    copies = {field: disk(found["tx"][field]) for field in ("db", "before")}
    tx = Tx(**{**found["tx"], **copies})
    return State(**{**found, "disk": disk(found["disk"]), "tx": tx, "run": run})


def configuration(what, limits):
    """Return the text of a module and of its configuration for one scenario."""
    shown = ", ".join(
        f'[kind |-> "{one.kind}", name |-> "{one.name}", keys |-> {{{", ".join(map(str, one.keys))}}}, '
        f'source |-> "{one.source}"]'
        for one in what
    )
    module = f"---- MODULE Export ----\nEXTENDS {SPECIFICATION}\nScenario == <<{shown}>>\n====\n"
    names = ", ".join(f'"{name}"' for name in NAMES)
    crashes, faults, retries, together = limits
    lines = (
        "SPECIFICATION Spec",
        "CONSTANTS",
        f"Names = {{{names}}}",
        f"Keys = {{{', '.join(map(str, KEYS))}}}",
        "What <- Scenario",
        f"MaxCrashes = {crashes}",
        f"MaxFaults = {faults}",
        f"Retries = {retries}",
        f"Together = {together}",
        "CHECK_DEADLOCK FALSE",
    )
    return module, "\n".join(lines) + "\n"


def exported(what, limits, directory):
    """Return the states and the transitions that TLC reaches."""
    jar = Path(os.environ.get("TLA2TOOLS", "tla2tools.jar")).resolve()
    if not jar.is_file():
        raise SystemExit("Set TLA2TOOLS to the path of tla2tools.jar")
    shutil.copy(ROOT / "tla" / f"{SPECIFICATION}.tla", directory)
    module, config = configuration(what, limits)
    (directory / "Export.tla").write_text(module)
    (directory / "Export.cfg").write_text(config)
    command = [os.environ.get("JAVA", "java"), "-XX:+UseParallelGC", "-cp", str(jar), "tlc2.TLC"]
    command += ["-workers", "1", "-dump", "dot", "graph", "Export"]
    result = subprocess.run(command, cwd=directory, text=True, capture_output=True, check=False)
    if result.returncode:
        raise SystemExit(f"TLC failed:\n{result.stdout[-3000:]}")
    nodes, edges = {}, set()
    with open(directory / "graph.dot") as graph:
        for line in graph:
            if edge := re.match(r"(-?\d+) -> (-?\d+)", line):
                edges.add(edge.groups())
            elif node := re.match(r'(-?\d+) \[label="(.*?)"(,style = filled)?\];?$', line.strip()):
                nodes[node[1]] = state_of(node[2])
    return set(nodes.values()), {(nodes[a], nodes[b]) for a, b in edges if a != b}


def check_transcription(what, limits):
    """Return the differences from TLC and the numbers of states and transitions for one scenario."""
    model = Model(what, *limits)
    with tempfile.TemporaryDirectory() as directory:
        states, transitions = exported(what, limits, Path(directory))
    reached, frontier, steps = {model.initial()}, [model.initial()], set()
    while frontier:
        state = frontier.pop()
        for after in model.successors(state) - {state}:
            steps.add((state, after))
            if after not in reached:
                reached.add(after)
                frontier.append(after)
    problems = [
        f"{len(found)} {text}, for example {next(iter(found))}"
        for text, found in (
            ("states only in TLC", states - reached),
            ("states only in the transcription", reached - states),
            ("transitions only in TLC", transitions - steps),
            ("transitions only in the transcription", steps - transitions),
        )
        if found
    ]
    return problems, len(states), len(transitions)


SMALL = (
    ((put("a", (1, 2)), copy("b", "a")), (1, 1, 1, 1)),
    ((put("a", (1,)), recall("a"), drop("a")), (1, 1, 0, 1)),
    ((bad("b", (1,)), copy("b", "a"), copy("b", "b")), (1, 0, 0, 2)),
    ((put("a", (1,)), clear("a", (1, 2)), recall("a"), copy("a", "a")), (0, 0, 0, 1)),
    ((put("a", (1, 2)), clear("a", (1,)), bad("a", (2,)), put("b", (1,))), (1, 1, 0, 3)),
    ((put("a", (1,)), clear("a", (1,)), drop("a")), (1, 1, 0, 2)),
)


class Mismatch(Exception):
    """The real code did something that the specification does not allow."""


def row_of(name, key, value):
    """Return the stored form of one row of the specification; the vector shows it to a recall."""
    return {"id": key, "from": name, "vector": [float(key), float(value)]}


def value_of(row):
    """Return the request that wrote a row, or -1 if the row is not as any request sent it."""
    key, value = row.get("vector", (0, -1))
    whole = row["id"] == key and row.keys() == {"id", "from", "vector"}
    return int(value) if whole else -1


def rows_of(rows):
    """Return rows as in the specification; a key that nobody sent makes the tuple too long."""
    found = {row["id"]: row for row in rows}
    extra = (-1,) * len(found.keys() - set(KEYS))
    return tuple(value_of(found[key]) if key in found else 0 for key in KEYS) + extra


def result_of(state):
    """Return what an operation shows: running, or the code with the copied or seen rows."""
    result = state.get("result")
    if state["status"] != "finished" or result is None:
        return None if state["status"] == "running" and result is None else ("mixed",)
    if error := result.get("error"):
        return error["status_code"], 0
    answer = result["success"]
    if "rows_affected" in answer:
        return 200, answer["rows_affected"]
    rows = answer["ground_truth"][0]["nearest_neighbors"]
    return 200, tuple(
        next((int(row["vector"][1]) for row in rows if row["id"] == row["vector"][0] == key), 0)
        for key in KEYS
    )


def seen_disk(path, names=NAMES):
    """Return what a new connection reads: live, life and rows by name, and the operations by token."""
    store = Store(path, read_only=True)
    with store.transaction() as db:
        lives = dict(db.execute("SELECT name,generation FROM namespace_lifetimes"))
        infos = [store.info(db, name, optional=True) for name in names]
        rows = tuple(rows_of(store.documents(db, name)) for name in names)
        sql = "SELECT token,result,lifetimes FROM operations LEFT JOIN pending USING(token)"
        ops = {}
        for token, raw, expected in db.execute(sql):
            state = json.loads(raw)
            pending = expected and tuple(sorted((n, v or 0) for n, v in json.loads(expected).items()))
            queued = state.get("progress", "").endswith("queued")
            ops[token] = queued, pending, result_of(state)
        orphans = db.execute(
            "SELECT count(*) FROM pending WHERE token NOT IN (SELECT token FROM operations)"
        )
        if orphans.fetchone()[0]:
            ops["orphans"] = ()
    return tuple(info is not None for info in infos), tuple(lives.get(n, 0) for n in names), rows, ops


def shown_result(model, t, result):
    """Return a result of the specification as `result_of` gives it."""
    if not result.code:
        return None
    if result.code != 200:
        return result.code, 0
    if model.asked(t).kind == "copy":
        return 200, sum(row != 0 for row in result.rows)
    return 200, result.rows


def shown_disk(model, state, tokens, names=NAMES):
    """Return the variable `disk` as `seen_disk` gives it, with the tokens of the requests."""
    disk, ops = state.disk, {}
    for t in model.tokens:
        op = disk.ops[t - 1]
        if op.state in ("none", "gone"):
            continue
        lives = {names[model.place(t)]: op.lives[0], names[model.origin(t)]: op.lives[1]}
        pending = tuple(sorted(lives.items())) if op.pending else None
        ops[tokens(t)] = op.state == "queued", pending, shown_result(model, t, op.result)
    return disk.live, disk.life, disk.rows, ops


def request_of(r, one, names=NAMES):
    """Return (method, path, body, headers) of a request of the specification."""
    name, source = names[NAMES.index(one.name)], names[NAMES.index(one.source)]
    asynchronous = {"Prefer": "respond-async"}
    if one.kind == "drop":
        return "DELETE", f"/v2/namespaces/{name}", None, {}
    if one.kind == "copy":
        return "POST", f"/v2/namespaces/{name}", {"copy_from_namespace": source}, asynchronous
    if one.kind == "recall":
        body = {"rank_by": ["vector", "ANN", [0.0, 0.0]], "include_ground_truth": True}
        return "POST", f"/v1/namespaces/{name}/_debug/recall", body, asynchronous
    if one.kind == "clear":
        return "POST", f"/v2/namespaces/{name}", {"deletes": list(one.keys)}, {}
    rows = [row_of(name, key, r) for key in one.keys]
    if one.kind == "bad":
        rows[-1]["vector"] = [0.0]
        rows.insert(0, row_of(name, 1 if rows[0]["id"] != 1 else 2, r))
    return (
        "POST",
        f"/v2/namespaces/{name}",
        {"upsert_rows": rows, "distance_metric": "cosine_distance"},
        {},
    )


RECOVERY = 0
READER = -1
RETRIER = 1000
acting = ContextVar("acting", default=None)


class Watched(store_module._Connection):
    """The connection of the store, which reports its statements and commits to the rig."""

    rig = None

    def execute(self, *args):
        self.rig.statement()
        return super().execute(*args)

    def executemany(self, *args):
        self.rig.statement()
        return super().executemany(*args)

    def __exit__(self, kind, value, traceback):
        if kind is None:
            try:
                self.rig.statement(last=True)
            except BaseException as exc:
                super().__exit__(type(exc), exc, None)
                raise
        ended = super().__exit__(kind, value, traceback)
        if kind is None:
            self.rig.committed()
        return ended


class Rig:
    """One life of the server: the real application, and threads that run one transaction at a time.

    The retry thread gets a copy of the store for each operation, so that it is one actor for each.
    """

    def __init__(self, path, what, sent, pipe, rng, plan):
        self.path, self.what, self.unsent, self.pipe, self.rng = path, what, sent, pipe, rng
        self.plan = plan
        self.turn = threading.Condition()
        self.blocked, self.ended, self.granted = {}, set(), None
        self.mode, self.left, self.fired, self.answers = "run", 0, False, {}
        self.recovering, self.pace = False, {}
        self.retriers, self.stores = set(), {}
        Watched.rig = self
        store_module._Connection = Watched
        connect = Store._connect

        def gated(store, write):
            caller = sys._getframe(3).f_code.co_name
            self.gate(f"{caller}:{'w' if write else 'r'}")
            self.statement()
            return connect(store, write)

        Store._connect = gated
        operations.secrets = mock.Mock(token_urlsafe=lambda _: f"token-{acting.get()}")
        operations.run.__defaults__ = lambda _: None, operations.run.__defaults__[1]
        maintenance.RETRY_SECONDS = 0
        recover = operations.recover

        def recovery(store, stop):
            self.recovering = True
            try:
                recover(store, stop)
            finally:
                self.recovering = False
            self.end(RECOVERY)

        operations.recover = recovery
        retry, retry_later = operations._retry, operations._retry_later

        def retrying(store):
            with operations._unfinished_lock:
                (token,) = operations._unfinished[store]
            who = RETRIER + int(token.removeprefix("token-"))
            acting.set(who)
            retry(store, sleep=lambda _: None)
            self.end(who)

        def retrying_later(store, token):
            who = RETRIER + int(token.removeprefix("token-"))
            with self.turn:
                self.retriers.add(who)
                self.ended.discard(who)
            retry_later(self.stores.setdefault(token, shallow_copy(store)), token)

        operations._retry, operations._retry_later = retrying, retrying_later
        self.app = create_app(path, KEY)
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()

    def actor(self):
        """Return the request, or RECOVERY, that this thread works for; None for all others."""
        who = acting.get()
        if who is None and self.recovering and threading.current_thread().name == "reef-startup":
            return RECOVERY
        return None if who == READER else who

    def gate(self, label):
        """Wait for the turn of this thread's actor."""
        who = self.actor()
        if who is None:
            return
        with self.turn:
            self.blocked[who] = label
            self.turn.notify_all()
            self.turn.wait_for(lambda: self.granted == who)
            self.granted = None

    def end(self, who):
        with self.turn:
            self.ended.add(who)
            self.turn.notify_all()

    def wait_for(self, who):
        """Wait until an actor is at its next gate or has ended."""
        with self.turn:
            if not self.turn.wait_for(lambda: who in self.blocked or who in self.ended, WAIT):
                raise TimeoutError(f"actor {who} hangs")

    def grant(self, who):
        with self.turn:
            del self.blocked[who]
            self.granted = who
            self.turn.notify_all()
        self.wait_for(who)

    def disk(self):
        token = acting.set(READER)
        try:
            return seen_disk(self.path)
        finally:
            acting.reset(token)

    def die(self, where):
        self.pipe.send(("dying", where))
        os.kill(os.getpid(), signal.SIGKILL)
        time.sleep(WAIT)

    def statement(self, last=False):
        """Fail, look or die here if the plan of the current step says so."""
        if self.actor() is None or self.fired or self.mode in ("run", "kill after commit"):
            return
        self.left -= 1
        if self.left > 0 and not last:
            return
        self.fired = True
        if self.mode == "kill":
            self.die("inside")
        if self.mode == "look":
            self.pipe.send(("look", self.disk()))
        if self.mode == "storage":
            raise sqlite3.OperationalError("disk I/O error")
        if self.mode == "other":
            raise RuntimeError("planted")

    def committed(self):
        if self.actor() is not None and self.mode == "kill after commit":
            self.die("committed")

    async def call(self, who, method, path, body, headers):
        """Send one request to the application; return (status, body)."""
        raw = b"" if body is None else json.dumps(body).encode()
        headers = {"authorization": f"Bearer {KEY}", "content-type": "application/json", **headers}
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "root_path": "",
            "query_string": b"",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            "client": ("127.0.0.1", 1),
            "server": ("127.0.0.1", 1),
        }
        status, answer, sent = 0, b"", False
        done = asyncio.Event()

        async def receive():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": raw, "more_body": False}
            await done.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            nonlocal status, answer
            if message["type"] == "http.response.start":
                status = message["status"]
                await asyncio.to_thread(self.gate, "send")
                return
            answer += message.get("body", b"")
            if not message.get("more_body", False):
                self.answers[who] = status, answer
                done.set()

        acting.set(who)
        try:
            await self.app(scope, receive, send)
        except RuntimeError:
            pass
        finally:
            self.end(who)
        return status, answer

    def begin(self, r):
        request = request_of(r, self.what[r - 1])
        asyncio.run_coroutine_threadsafe(self.call(r, *request), self.loop)
        self.wait_for(r)

    def read(self, t):
        path = f"/v1/namespaces/{self.what[t - 1].name}/operations/token-{t}"
        call = self.call(READER, "GET", path, None, {})
        status, body = asyncio.run_coroutine_threadsafe(call, self.loop).result(WAIT)
        self.ended.discard(READER)
        return status, json.loads(body)

    def report(self, *event, who=None):
        """Send an event with the state that it left."""
        label = self.blocked.get(who) if who is not None else None
        answer = self.answers.get(who, (None, b""))[0]
        self.pipe.send((*event, label, answer, self.disk()))

    def expire(self):
        """Let every operation become older than its time to live, and clean up."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "UPDATE operations SET created=created-?", (2 * operations.OPERATION_TTL_SECONDS,)
            )
        token = acting.set(READER)
        operations.cleanup(self.app.state.startup.store)
        acting.reset(token)

    def choose(self, label):
        """Choose how the next step goes, which is mostly undisturbed."""
        kills, faults = self.plan
        write = label.endswith(":w")
        kinds = {"run": 80, "look": 5 if write else 0, "kill": 5 * kills}
        kinds["kill after commit"] = 5 * kills if write else 0
        if label != "send":
            kinds["storage"] = min(faults, 20) if label.startswith("recover") else faults
            kinds["other"] = (
                faults / 4 if label.split(":")[0] in ("complete", "_copy", "_copy_size") else 0
            )
        (kind,) = self.rng.choices(list(kinds), list(kinds.values()))
        return kind

    def step(self, who):
        label = self.blocked[who]
        self.mode, self.fired = self.choose(label), False
        self.left = int(60 ** self.rng.random())
        self.pipe.send(("step", who, label, self.mode))
        if label == "send" and self.mode == "kill":
            self.die("inside")
        self.grant(who)
        for retrier in self.retriers:
            self.wait_for(retrier)
        disturbed = self.fired and self.mode in ("storage", "other")
        self.mode = "run"
        self.report("ran", self.fired and disturbed, who=who)

    def next_actor(self):
        """Return any waiting actor, but some are slow for their whole life."""
        actors = sorted(self.blocked)
        for who in actors:
            self.pace.setdefault(who, 30 ** self.rng.random())
        return self.rng.choices(actors, [self.pace[who] for who in actors])[0]

    def live(self):
        """Run until every request is answered and every thread has ended, or until the kill."""
        self.app.state.startup.start()
        self.wait_for(RECOVERY)
        self.report("up", who=RECOVERY)
        kills, _ = self.plan
        tokens = [r for r, one in enumerate(self.what, 1) if one.kind in ("copy", "recall")]
        while self.blocked or self.unsent:
            events = {"step": 12 if self.blocked else 0, "crash": 0.3 * kills, "poll": 1, "expire": 0.3}
            events["begin"] = 4 if self.unsent and len(self.blocked) < 4 else 0
            (event,) = self.rng.choices(list(events), list(events.values()))
            if event == "step":
                self.step(self.next_actor())
            elif event == "begin":
                self.begin(r := self.unsent.pop(0))
                self.report("begin", r, who=r)
            elif event == "crash":
                self.die("between steps")
            elif event == "poll" and tokens:
                t = self.rng.choice(tokens)
                self.pipe.send(("poll", t, *self.read(t)))
            elif event == "expire":
                self.expire()
                self.report("expire")
        self.pipe.send(("end",))
        os.kill(os.getpid(), signal.SIGKILL)


def serve(*args):
    """Run the forked process."""
    logging.disable(logging.CRITICAL)
    pipe = args[3]
    try:
        Rig(*args).live()
    except BaseException as exc:
        pipe.send(("broken", f"{type(exc).__name__}: {exc}"))
        os._exit(1)


class Follower:
    """The states in which the specification can be after what the rig has reported."""

    def __init__(self, what, calm, rng, path):
        self.model, self.calm, self.rng, self.path = Model(what), calm, rng, path
        self.states = {self.model.initial()}
        self.sent, self.answered, self.history, self.counts = set(), set(), [], Counter()
        self.noticed = set()

    def fail(self, text):
        states = "\n  ".join(map(str, sorted(self.states, key=str)[:3]))
        raise Mismatch(f"{text}\nallowed before:\n  {states}")

    def keep(self, states, disk, label=None, who=None):
        """Go on with those states that show the observed disk and expect the actor at this gate."""
        seen = [s for s in states if self.shown(s) == disk]
        if not seen:
            wanted = "\n  ".join(str(self.shown(s)) for s in states)
            self.fail(f"the database shows\n  {disk}\ninstead of\n  {wanted or 'nothing allowed'}")
        if who is not None:
            seen = [s for s in seen if self.expects(s, who, label)]
            if not seen:
                self.fail(f"actor {who} is at {label}")
        self.states = set(seen)
        self.counts["states compared"] += 1
        self.notice(seen[0])

    def notice(self, state):
        """Count, once for each operation, the situations that a history should reach."""
        for t in self.model.tokens:
            tasks = [self.model.runner(state, w, t).phase for w in WORKERS]
            code, kind = state.disk.ops[t - 1].result.code, self.model.asked(t).kind
            situations = {
                f"{kind} finished with {code}": code,
                "handed to the retry thread": tasks[2] != "idle",
                "two threads on one operation": sum(phase in ACTIVE for phase in tasks) > 1,
            }
            for text, found in situations.items():
                if found and (t, text) not in self.noticed:
                    self.noticed.add((t, text))
                    self.counts[text] += 1

    def shown(self, state):
        return shown_disk(self.model, state, lambda t: f"token-{t}")

    def at_work(self, state):
        """Return the tokens that the recovery may work on now."""
        phases = {t: self.model.runner(state, "recovery", t).phase for t in self.model.tokens}
        active = [t for t, phase in phases.items() if phase in ACTIVE]
        return active or [t for t, phase in phases.items() if phase == "listed"]

    def gates(self, state, w, t):
        """Return where the thread that runs an operation can wait for its turn."""
        phase = self.model.runner(state, w, t).phase
        copying = self.model.asked(t).kind == "copy"
        return {
            "idle": (None,),
            "failing": ("_mark_failed:w",),
            "begun": ("_copy_size:r", "_copy:w") if copying else ("complete:r",),
        }.get(phase, ("complete:w",))

    def expects(self, state, who, label):
        if who == RECOVERY:
            if state.recovery == "listing":
                return label == "recover:r"
            left = self.at_work(state)
            if not left:
                return label is None
            return any(label in self.gates(state, "recovery", t) for t in left)
        if who > RETRIER:
            return label in self.gates(state, "retry", who - RETRIER)
        how = state.client[who - 1]
        if how == "refused" and who in self.answered:
            return label is None
        if how in ("committed", "refused"):
            return label == "send"
        if how == "acked" and who in self.model.tokens:
            return label in self.gates(state, "task", who)
        return how == "new" or label is None

    def client_step(self, state, r, label, fault):
        """Return the states after a step of the thread of a request, before its answer is out."""
        model, how = self.model, state.client[r - 1]
        if label == "send":
            if how == "committed":
                return set(model.respond(state, r))
            if how == "new" and model.invalid(state, r):
                return {s for one in model.open_request(state, r) for s in model.refuse_request(one)}
            return {state} if how == "refused" else set()
        if how != "new":
            return {state} if not fault and label.endswith(":r") else set()
        (opened,) = model.open_request(state, r)
        if fault:
            return set(model.fault(opened, True))
        return {state} if label.endswith(":r") else model.whole(opened)

    def runner_step(self, state, w, t, label, fault):
        """Return the states after a step of the thread that runs an operation."""
        model, phase = self.model, self.model.runner(state, w, t).phase
        if label not in self.gates(state, w, t):
            return set()
        if fault:
            opened = set(model.open_run(state, w, t)) if label.endswith(":w") else set()
            opened = {s for s in opened if s.tx != NO_TX} or {state}
            return {
                after
                for one in opened
                for after in model.fault(one, fault == "storage")
                if after.run == model.after_fault(one, w, t, fault == "storage").run
                and after.tx == NO_TX
            }
        if label == "_copy_size:r":
            return {state}
        if phase == "begun" and label == "complete:r":
            return set(model.evaluate(state, w, t))
        opened = set(model.open_run(state, w, t))
        return {s for one in opened for s in ({one} if one.tx == NO_TX else model.whole(one))}

    def after(self, state, who, label, fault):
        if who == RECOVERY:
            if label == "recover:r":
                return {state} if fault else set(self.model.list_pending(state))
            steps = (self.runner_step(state, "recovery", t, label, fault) for t in self.at_work(state))
            return set().union(*steps)
        if who > RETRIER:
            return self.runner_step(state, "retry", who - RETRIER, label, fault)
        if state.client[who - 1] == "acked":
            return self.runner_step(state, "task", who, label, fault)
        return self.client_step(state, who, label, fault)

    def advance(self, who, label, fault):
        return set().union(*(self.after(state, who, label, fault) for state in self.states))

    def answer(self, who, label, status):
        """Check the status of an answer that has just left."""
        for state in self.states:
            if label == "send" and (status < 300) != (state.client[who - 1] == "acked"):
                self.fail(f"request {who} was answered {status}")
        self.counts["acknowledged" if status < 300 else "refused"] += label == "send"

    def poll(self, t, status, body):
        found = {self.shown(state)[3].get(f"token-{t}") for state in self.states}
        seen = result_of(body) if status == 200 else None
        if not any(
            one is None if status == 404 else one is not None and one[2] == seen for one in found
        ):
            self.fail(f"operation {t} is shown as {status} {body}, not as {found}")
        self.counts["polls"] += 1

    def crash(self):
        self.states = {after for state in self.states for after in self.model.crash(state)}

    def life(self, plan):
        """Run one process until it dies; return whether it had finished its work."""
        mine, theirs = multiprocessing.get_context("fork").Pipe()
        left = [r for r in self.model.requests if r not in self.sent]
        rng = random.Random(self.rng.random())
        args = (self.path, self.model.what, left, theirs, rng, plan)
        process = multiprocessing.get_context("fork").Process(target=serve, args=args)
        process.start()
        theirs.close()
        step = None
        try:
            while True:
                if not mine.poll(2 * WAIT):
                    self.fail("the process hangs")
                try:
                    event, *values = mine.recv()
                except EOFError:
                    self.fail("the process ended without a report")
                self.history.append((event, *values))
                if event == "broken":
                    self.fail(values[0])
                elif event == "step":
                    step = values
                elif event == "ran":
                    who, label, mode = step
                    disturbed, gate, status, disk = values
                    if label == "send":
                        self.answered.add(who)
                    self.counts[f"{mode} at {label}" if disturbed else f"steps at {label}"] += 1
                    self.keep(self.advance(who, label, mode if disturbed else None), disk, gate, who)
                    if label == "send":
                        self.answer(who, label, status)
                elif event == "begin":
                    self.sent.add(values[0])
                    self.keep(self.states, values[3], values[1], values[0])
                elif event == "up":
                    self.keep(self.states, values[2], values[0], RECOVERY)
                elif event == "look":
                    self.keep(self.states, values[0])
                    self.counts["looks inside a transaction"] += 1
                elif event == "poll":
                    self.poll(*values)
                elif event == "expire":
                    self.states = {self.expired(state) for state in self.states}
                    self.keep(self.states, values[2])
                elif event == "dying":
                    where = values[0]
                    self.counts[
                        f"kills {where}" + (f" at {step[1]}" if where != "between steps" else "")
                    ] += 1
                    if where == "committed":
                        self.states = self.advance(*step[:2], None)
                    return False
                elif event == "end":
                    return True
        finally:
            process.join(WAIT)
            mine.close()

    def expired(self, state):
        for t in self.model.tokens:
            for after in self.model.expire(state, t):
                state = after
        return state

    def run(self):
        """Run one history: lives that end in a kill, then one without kills that finishes everything."""
        for number in range(4):
            last = self.calm or number == 3
            faults = 0 if last else self.rng.choice((0, 4, 60, 900))
            finished = self.life((0 if last else 1, faults))
            self.crash()
            self.keep(self.states, seen_disk(self.path))
            self.states = {after for state in self.states for after in self.model.restart(state)}
            self.counts["lives"] += 1
            if finished and any(op.pending for state in self.states for op in state.disk.ops):
                self.fail("an operation is still pending although the server had finished its work")
            if finished and faults == 0:
                break
        return self.counts


def scenario(rng):
    """Return the requests of a random history, and whether it runs without kills and errors.

    Only an undisturbed history is likely to replace a namespace while a recall reads it.
    """
    what, (name, other) = [put(rng.choice(NAMES), KEYS)], rng.sample(NAMES, 2)
    if rng.random() < CALM:
        return [
            put(other, (1,)),
            put(name, (1,)),
            clear(name, KEYS),
            recall(name),
            copy(name, other),
        ], True
    for _ in range(rng.randrange(3, 8)):
        name, other = rng.sample(NAMES, 2)
        keys = tuple(sorted(rng.sample(KEYS, rng.choice((1, 2)))))
        writes = put(name, keys), clear(name, KEYS), bad(name, keys), drop(name)
        what += rng.choices((*writes, copy(name, other), recall(name)), (4, 2, 1, 2, 6, 3))
    return what, False


def histories(seed, count):
    """Run the first part; return what happened how often."""
    counts = Counter()
    parent = "/dev/shm" if os.access("/dev/shm", os.W_OK) else None
    for number in range(count):
        rng = random.Random(f"{seed}:{number}")
        with tempfile.TemporaryDirectory(dir=parent) as directory:
            follower = Follower(*scenario(rng), rng, Path(directory) / "reef.sqlite")
            Store(follower.path)
            try:
                counts += follower.run()
            except Mismatch as error:
                events = "\n  ".join(map(str, follower.history[-6:]))
                raise Mismatch(
                    f"seed {seed}, history {number}: {error}\n"
                    f"requests: {follower.model.what}\nlast events:\n  {events}"
                ) from None
    return counts


class Client:
    """One client of a real server, with two namespaces of its own; it notes what it saw.

    It has at most two operations that it has not seen finished, so that `check` stays fast.
    """

    def __init__(self, number, seed):
        self.rng = random.Random(f"{seed}-{number}")
        self.names = (f"a{number}", f"b{number}")
        self.what, self.seen, self.tokens = [], [], {}
        self.waiting, self.unfinished = None, set()

    def next_request(self):
        name, other = self.rng.sample(NAMES, 2)
        keys = tuple(sorted(self.rng.sample(KEYS, self.rng.choice((1, 2)))))
        choices = put(name, keys), clear(name, KEYS), drop(name), copy(name, other), recall(name)
        count = len(choices) if len(self.unfinished) < 2 else 3
        return self.rng.choices(choices[:count], (5, 1, 2, 3, 1)[:count])[0]

    def run(self, server):
        """Send requests over one connection until the server dies."""
        connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=WAIT)
        try:
            while True:
                if self.tokens and self.rng.random() < 0.4:
                    self.poll(server, connection)
                    continue
                one = self.next_request()
                self.what.append(one)
                r = self.waiting = len(self.what)
                self.seen.append(("send", r))
                method, path, body, headers = request_of(r, one, self.names)
                status, answer = self.exchange(server, connection, method, path, body, headers)
                if status == 202:
                    self.tokens[json.loads(answer)["token"]] = r
                    self.unfinished.add(r)
                self.waiting = None
                self.seen.append(("answer", r, status))
        except (OSError, http.client.HTTPException):
            pass
        finally:
            connection.close()

    @staticmethod
    def exchange(server, connection, method, path, body, headers):
        """Send one request over the connection; return (status, body)."""
        raw = None if body is None else json.dumps(body).encode()
        connection.request(method, path, body=raw, headers={**server.headers(), **headers})
        response = connection.getresponse()
        return response.status, response.read()

    def poll(self, server, connection):
        token = self.rng.choice(list(self.tokens)[-3:])
        t = self.tokens[token]
        path = f"/v1/namespaces/{self.names[NAMES.index(self.what[t - 1].name)]}/operations/{token}"
        status, answer = self.exchange(server, connection, "GET", path, None, {})
        shows = result_of(json.loads(answer)) if status == 200 else "absent"
        self.seen.append(("poll", t, shows))
        if shows is not None:
            self.unfinished.discard(t)

    def restarted(self, path):
        """Note what a new process shows after its recovery, and that the old one was killed."""
        live, life, rows, ops = seen_disk(path, self.names)
        with closing(sqlite3.connect(path)) as db:
            mine = {
                token
                for token, name in db.execute("SELECT token,name FROM operations")
                if name in self.names
            }
        unknown = mine - self.tokens.keys()
        if len(unknown) > (self.waiting is not None):
            raise Mismatch(f"operations that nobody asked for: {unknown}")
        for token in unknown:
            self.tokens[token] = self.waiting
        self.waiting, self.unfinished = None, set()
        found = {token: op for token, op in ops.items() if token in mine or not op}
        self.seen.append(("killed", (live, life, rows, found)))

    def check(self):
        """Fail unless everything this client saw is a behaviour of the specification."""
        model, asked, waiting = Model(self.what), {t: token for token, t in self.tokens.items()}, 0
        states, looked = {model.initial()}, 0

        def shown(state):
            return shown_disk(model, state, lambda t: asked.get(t, t), self.names)

        def reduced(state):
            """Return the state after steps that no client can see and that no other step depends on."""
            for t in model.tokens:
                phase = model.runner(state, "task", t).phase
                if phase == "start" or phase in ("begun", "seen") and not state.disk.ops[t - 1].pending:
                    if phase == "begun" and model.asked(t).kind == "recall":
                        (state,) = model.evaluate(state, "task", t)
                    (state,) = model.open_run(state, "task", t)
                    if state.tx != NO_TX:
                        (state,) = model.commit_run(state)
            return state._replace(history=())

        def settle(found):
            """Return every reduced state that the server reaches between two transactions."""
            found = {reduced(state) for state in found}
            frontier = list(found)
            while frontier:
                state = frontier.pop()
                steps, opened = set(model.list_pending(state)), []
                if waiting:
                    opened += model.open_request(state, waiting)
                for w in WORKERS:
                    for t in model.tokens:
                        if model.runner(state, w, t) != model.resting:
                            opened += model.open_run(state, w, t)
                            steps.update(model.evaluate(state, w, t))
                for one in opened:
                    steps |= {one} if one.tx == NO_TX else model.whole(one)
                steps = {reduced(after) for after in steps} - found
                frontier += steps
                found |= steps
            return found

        for event, *values in self.seen:
            looked += 1
            before = states
            if event == "send":
                (waiting,) = values
                continue
            states = settle(states)
            if event == "answer":
                r, status = values
                if status >= 300:
                    states = {state for state in states if state.client[r - 1] == "refused"}
                else:
                    states = {after for state in states for after in model.respond(state, r)}
                waiting = 0
            elif event == "poll":
                t, result = values
                states = {
                    state
                    for state in states
                    if result == shown(state)[3].get(asked[t], (0, 0, "absent"))[2]
                }
            else:
                waiting = 0
                states = {
                    ready
                    for state in states
                    for dead in model.crash(state)
                    for up in model.restart(dead)
                    for ready in settle({up})
                    if ready.recovery == "working"
                    and all(one == model.resting for one in ready.run[1])
                    and shown(ready) == values[0]
                }
            if not states:
                shows = "\n  ".join(sorted({str(shown(state)) for state in before})[:5])
                raise Mismatch(
                    f"client {self.names}, event {looked}: {event} {values}; before:\n  {shows}"
                )
        return looked


def killed_servers(seed, kills):
    """Run the second part; return what happened how often."""
    rng = random.Random(f"{seed}:kills")
    clients = [Client(number, seed) for number in range(4)]
    with tempfile.TemporaryDirectory() as directory, open(Path(directory) / "log", "w") as log:
        path = Path(directory) / "reef.sqlite"
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        server = Server(path, port, log)
        try:
            server.__enter__()
            for _ in range(kills):
                threads = [threading.Thread(target=client.run, args=(server,)) for client in clients]
                for thread in threads:
                    thread.start()
                time.sleep(rng.uniform(0.2, 1.5))
                server.process.kill()
                server.process.wait()
                for thread in threads:
                    thread.join()
                server = Server(path, port, log)
                server.__enter__()
                for client in clients:
                    client.restarted(path)
        finally:
            server.process.kill()
            server.process.wait()
    looked = sum(client.check() for client in clients)
    answers = [event for client in clients for event in client.seen if event[0] == "answer"]
    return Counter(
        {
            "servers killed": kills,
            "observations explained": looked,
            "acknowledged by a server": sum(status < 300 for _, _, status in answers),
            "refused by a server": sum(status >= 300 for _, _, status in answers),
        }
    )


EXPECTED = (
    "copy finished with 200",
    "copy finished with 400",
    "copy finished with 404",
    "copy finished with 409",
    "copy finished with 500",
    "recall finished with 200",
    "recall finished with 409",
    "handed to the retry thread",
    "two threads on one operation",
    "looks inside a transaction",
    "kills between steps",
    "kills committed at submit:w",
    "kills committed at _schedule:w",
    "kills committed at complete:w",
    "kills committed at _copy:w",
    "kills inside at submit:w",
    "kills inside at _schedule:w",
    "kills inside at complete:w",
    "kills inside at _copy:w",
    "kills inside at complete:r",
    "kills inside at send",
)


def main():
    """Check the transcription and the real code; return 1 on any difference."""
    if os.environ.get("REEF_DURABILITY_REFINE_TLC", "1") != "0":
        for what, limits in SMALL:
            problems, states, transitions = check_transcription(what, limits)
            if problems:
                print(*problems, sep="\n")
                return 1
            print(f"transcription: {states} states, {transitions} transitions of TLC", flush=True)
    seed = os.environ.get("REEF_DURABILITY_REFINE_SEED", "1")
    count = int(os.environ.get("REEF_DURABILITY_REFINE_TRACES", "300"))
    kills = int(os.environ.get("REEF_DURABILITY_REFINE_KILLS", "5"))
    try:
        counts = histories(seed, count)
        counts += killed_servers(seed, kills) if kills else Counter()
    except Mismatch as error:
        print(error)
        return 1
    print(f"{count} histories, {kills} killed servers:")
    for name, number in sorted(counts.items()):
        print(f"  {name}: {number}")
    missing = [name for name in EXPECTED if not counts[name]]
    if missing:
        print("never happened:", *missing, sep="\n  ")
    return int(count >= 300 and len(missing) > (2 if count < 1000 else 0))


if __name__ == "__main__":
    sys.exit(main())
