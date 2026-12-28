"""Compare tla/QueryAdmission.tla with the query slots, the time limit and the disconnects of the server.

A transcription of the specification is first compared with the complete state graphs that TLC
writes for small configurations. Then random queries run in real threads through the `run_query` of
the HTTP application, under a scheduler that picks the next thread and owns the clock. After every
step, what the server holds must be what some step of the specification gives. Last, requests with
disconnecting clients go through the whole ASGI application in free-running threads.

REEF_ADMISSION_SEED, REEF_ADMISSION_TRACES and REEF_ADMISSION_REQUESTS set the seed and the sizes.
TLA2TOOLS is the path of tla2tools.jar and JAVA the command that runs it.
"""

import asyncio
import json
import logging
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from contextlib import ExitStack
from itertools import product
from pathlib import Path
from typing import NamedTuple
from unittest import mock

from reef import api, deadline
from reef.admission import LIMIT, RECENT_SECONDS, QueryBusy, QueryGate, QueryLimit

SPECIFICATION = Path(__file__).parents[1] / "tla" / "QueryAdmission.tla"
TIMEOUT_SECONDS = 600
STOP_SECONDS = 10
KEY = "test-key"
HOLDING_GATE = {"gated", "lined", "admitted", "working", "exec", "gate"}
HOLDING_EXECUTING = {"admitted", "working", "exec"}
ACTIONS = {
    *(
        "TakeTicket",
        "Warn",
        "Arrive",
        "LookAtGate",
        "GiveUpAtGate",
        "LookAtLimit",
        "StartLate",
        "GiveUpAtLimit",
        "Begin",
    ),
    *("Finish", "FreeExecuting", "FreeGate", "FreeTicket", "ClientLeaves", "TimeRunsOut", "Forget"),
}


class Setting(NamedTuple):
    """The constants of the specification; queries are numbered from 0 here and from 1 there."""

    weights: tuple
    names: tuple
    owners: tuple
    pinned: frozenset
    limit: int
    executing: int
    places: int
    patience: str
    may_leave: frozenset
    may_expire: frozenset


class State(NamedTuple):
    """The variables of the specification, with namespaces and owners as positions in the sorted names."""

    phase: tuple
    outcome: tuple
    gone: tuple
    expired: tuple
    queue: tuple
    active: tuple
    running: int
    tickets: int
    asleep: frozenset
    line: tuple
    owners: tuple
    taken_by: tuple
    lately: frozenset


def put(values, position, value):
    return values[:position] + (value,) + values[position + 1 :]


class Model:
    """The Init and Next of QueryAdmission.tla."""

    def __init__(self, setting):
        self.setting = setting
        self.names = sorted(set(setting.names))
        self.place = [self.names.index(name) for name in setting.names]
        self.owner_names = sorted(set(setting.owners))
        self.owner = [self.owner_names.index(name) for name in setting.owners]

    def initial(self):
        count, names = len(self.setting.weights), len(self.names)
        never = (False,) * count
        return State(
            ("new",) * count,
            ("none",) * count,
            never,
            never,
            ((),) * names,
            (0,) * names,
            0,
            0,
            frozenset(),
            ((),) * len(self.owner_names),
            (),
            (None,) * count,
            frozenset(),
        )

    def fits(self, s, q):
        return s.active[self.place[q]] + self.setting.weights[q] <= self.setting.limit

    def turn(self, s, q):
        line = s.queue[self.place[q]]
        return bool(line) and line[0] == q and self.fits(s, q)

    def awake(self, s, phase):
        """Return the sleepers left after everyone in this phase was notified."""
        return frozenset(p for p in s.asleep if s.phase[p] != phase)

    def leave_queue(self, s, q):
        n = self.place[q]
        rest = tuple(p for p in s.queue[n] if p != q)
        asleep = self.awake(s, "queued") if rest else s.asleep - {q}
        return {"queue": put(s.queue, n, rest), "asleep": asleep}

    def charge(self, s, q, sign):
        n = self.place[q]
        return {"active": put(s.active, n, s.active[n] + sign * self.setting.weights[q])}

    def not_running(self, s, q):
        """Whether a query holds a ticket that another owner may take."""
        phase = s.phase[q]
        return s.taken_by[q] is None and phase not in HOLDING_EXECUTING and phase not in ("new", "done")

    def held(self, s):
        """Return the number of tickets of each owner."""
        held = [0] * len(self.owner_names)
        for q, phase in enumerate(s.phase):
            held[self.owner[q]] += phase not in ("new", "done") and s.taken_by[q] is None
        return held

    def runs(self, s):
        """Return the number of running queries of each owner."""
        runs = [0] * len(self.owner_names)
        for q, phase in enumerate(s.phase):
            runs[self.owner[q]] += phase in HOLDING_EXECUTING
        return runs

    def losers(self, s, q):
        """Return the queries whose ticket a query may take when all tickets are taken."""
        held = self.held(s)
        able = [p for p in range(len(s.phase)) if self.not_running(s, p)]
        most = max((held[self.owner[p]] for p in able), default=0)
        if most <= held[self.owner[q]] + 1:
            return []
        return [p for p in able if held[self.owner[p]] == most]

    def next_of(self, line, owners, runs, lately):
        """Return the query in line that may start now, or None."""
        executing = self.setting.executing
        if sum(runs) >= executing:
            return None

        def most(o):
            return executing if len(owners) == 1 and lately <= {o} else max(1, executing // 4)

        ready = [o for o in owners if line[o] and runs[o] < most(o)]
        return line[min(ready, key=lambda o: runs[o])][0] if ready else None

    def is_next(self, s, q):
        return self.next_of(s.line, s.owners, self.runs(s), s.lately) == q

    def out_of_line(self, s, q):
        o = self.owner[q]
        return put(s.line, o, tuple(p for p in s.line[o] if p != q))

    def steps(self, s, q):
        """Yield the steps that the thread of a query can take: pairs of an action and the next state."""
        c, phase = self.setting, s.phase[q]
        after_gate = "ticket" if q in c.pinned else "gate"

        def to(action, phase, outcome=None, **changes):
            if outcome is not None:
                changes["outcome"] = put(s.outcome, q, outcome)
            return action, s._replace(phase=put(s.phase, q, phase), **changes)

        stopped = "cancelled" if s.gone[q] else "expired" if s.expired[q] else None
        lost, o = s.taken_by[q] is not None, self.owner[q]
        if phase == "new":
            owners = s.owners if o in s.owners else (*s.owners, o)
            if s.tickets < c.executing + c.places:
                yield to("TakeTicket", "ticketed", tickets=s.tickets + 1, owners=owners)
            elif losers := self.losers(s, q):
                for p in losers:
                    yield to(
                        "TakeTicket",
                        "warning",
                        owners=owners,
                        line=self.out_of_line(s, p),
                        taken_by=put(s.taken_by, p, q),
                        asleep=self.awake(s, "lined"),
                    )
            else:
                yield to("TakeTicket", "done", "refused")
        elif phase == "warning":
            yield to("Warn", "ticketed", asleep=self.awake(s, "queued"))
            if not any(s.phase[p] == "queued" and by == q for p, by in enumerate(s.taken_by)):
                yield to("Warn", "ticketed")
        elif phase == "ticketed":
            n = self.place[q]
            if not 1 <= c.weights[q] <= c.limit:
                yield to("Arrive", "ticket", "failed")
            elif q in c.pinned:
                yield to("Arrive", "gated")
            elif not s.queue[n] and self.fits(s, q):
                yield to("Arrive", "gated", **self.charge(s, q, 1))
            elif c.patience == "none" or lost:
                yield to("Arrive", "ticket", "refused")
            else:
                queue = put(s.queue, n, (*s.queue[n], q))
                yield to("Arrive", "queued", queue=queue, asleep=s.asleep | {q})
        elif phase == "queued":
            turn = self.turn(s, q)
            if q not in s.asleep:
                if lost:
                    yield to("LookAtGate", "ticket", "refused", **self.leave_queue(s, q))
                elif turn:
                    yield to("LookAtGate", "gated", **self.charge(s, q, 1), **self.leave_queue(s, q))
                else:
                    yield "LookAtGate", s._replace(asleep=s.asleep | {q})
            if c.patience == "limited" and (lost or not turn):
                yield to("GiveUpAtGate", "ticket", "refused", **self.leave_queue(s, q))
        elif phase in ("gated", "lined"):
            joined = put(s.line, o, (*s.line[o], q)) if phase == "gated" and not lost else s.line
            runs, limited = self.runs(s), c.patience != "unlimited"
            following = self.next_of(joined, s.owners, runs, s.lately)
            by_clock = following == q and (limited or runs[o] >= max(1, c.executing // 4))

            def admitted(action):
                line = put(joined, o, tuple(p for p in joined[o] if p != q))
                owners = (*(p for p in s.owners if p != o), o)
                more = self.next_of(line, owners, put(tuple(runs), o, runs[o] + 1), s.lately) is not None
                asleep = self.awake(s, "lined") if more else s.asleep - {q}
                changes = {"running": s.running + 1, "line": line, "owners": owners, "asleep": asleep}
                return to(action, "admitted", **changes)

            if phase == "gated" or q not in s.asleep or by_clock:
                if lost:
                    yield to("LookAtLimit", after_gate, "refused")
                elif following == q:
                    yield admitted("LookAtLimit")
                else:
                    yield to("LookAtLimit", "lined", line=joined, asleep=s.asleep | {q})
            if limited and not lost and following != q:
                if s.running + (following is not None) < c.executing:
                    yield admitted("StartLate")
                else:
                    line = self.out_of_line(s, q)
                    yield to("GiveUpAtLimit", after_gate, "refused", line=line, asleep=s.asleep - {q})
        elif phase == "admitted":
            yield to("Begin", "exec", stopped) if stopped else to("Begin", "working")
        elif phase == "working":
            yield to("Finish", "exec", "failed")
            yield to("Finish", "exec", stopped or "answered")
        elif phase == "exec":
            yield to("FreeExecuting", after_gate, running=s.running - 1, asleep=self.awake(s, "lined"))
        elif phase == "gate":
            yield to("FreeGate", "ticket", **self.charge(s, q, -1), asleep=self.awake(s, "queued"))
        elif phase == "ticket":
            if lost:
                yield to("FreeTicket", "done")
            elif self.held(s)[o] > 1:
                yield to("FreeTicket", "done", tickets=s.tickets - 1)
            else:
                owners = tuple(p for p in s.owners if p != o)
                lately = s.lately | {o}
                yield to("FreeTicket", "done", tickets=s.tickets - 1, owners=owners, lately=lately)

    def client_leaves(self, s, q):
        if s.phase[q] != "done" and not s.gone[q]:
            yield "ClientLeaves", s._replace(gone=put(s.gone, q, True))

    def time_runs_out(self, s, q):
        if s.phase[q] != "done" and not s.expired[q]:
            yield "TimeRunsOut", s._replace(expired=put(s.expired, q, True))

    def forget(self, s, o):
        """Yield the step after which an owner without a query no longer counts as present."""
        if o in s.lately:
            yield "Forget", s._replace(lately=s.lately - {o})

    def every_step(self, s):
        for o in range(len(self.owner_names)):
            yield from self.forget(s, o)
        for q in range(len(self.setting.weights)):
            yield from self.steps(s, q)
            if q in self.setting.may_leave:
                yield from self.client_leaves(s, q)
            if q in self.setting.may_expire:
                yield from self.time_runs_out(s, q)

    def broken(self, s):
        """Yield the names of the invariants that a state violates."""
        c, everyone = self.setting, range(len(self.setting.weights))
        charged = [0] * len(self.names)
        for q in everyone:
            if s.phase[q] in HOLDING_GATE and q not in c.pinned:
                charged[self.place[q]] += c.weights[q]
        running = sum(phase in HOLDING_EXECUTING for phase in s.phase)
        tickets = sum(self.held(s))
        if max(charged) > c.limit:
            yield "WeightsWithinLimit"
        if running > c.executing:
            yield "ExecutingWithinLimit"
        if tickets > c.executing + c.places:
            yield "TicketsWithinLimit"
        if (tuple(charged), running, tickets) != (s.active, s.running, s.tickets):
            yield "EverySlotAccountedFor"
        for q in s.asleep:
            if s.taken_by[q] is not None:
                missed = s.phase[q] == "lined" or s.phase[s.taken_by[q]] != "warning"
            elif s.phase[q] == "queued":
                missed = self.turn(s, q)
            else:
                share = max(1, c.executing // 4)
                missed = self.is_next(s, q) and self.runs(s)[self.owner[q]] < share
            if missed:
                yield "NoLostWakeUp"


def small_settings():
    """Yield configurations that reach every action and whose state graphs are small."""
    everyone, nobody, second = frozenset(range(3)), frozenset(), frozenset({1})
    alone, mixed, loud = ("a", "a", "a"), ("b", "a", "b"), ("a", "a", "b")
    for patience, pinned in product(("none", "limited", "unlimited"), (nobody, second)):
        yield Setting((2, 3, 1), alone, alone, pinned, 3, 1, 2, patience, second, second)
    yield Setting((3, 4, 1), mixed, mixed, nobody, 3, 2, 0, "limited", everyone, frozenset({0}))
    yield Setting((3, 2, 2), alone, alone, nobody, 3, 2, 1, "limited", frozenset({0}), everyone)
    for weights, owners in product(((3, 3, 1), (1, 1, 1)), (loud, mixed)):
        yield Setting(weights, loud, owners, nobody, 3, 1, 1, "limited", second, nobody)
    yield Setting((1, 1, 1), loud, loud, nobody, 3, 2, 0, "limited", nobody, second)


def configuration(setting):
    """Return the module and the configuration of TLC for a setting."""

    def members(queries):
        return "{" + ", ".join(str(q + 1) for q in sorted(queries)) + "}"

    names = ", ".join(json.dumps(name) for name in setting.names)
    owners = ", ".join(json.dumps(name) for name in setting.owners)
    module = [
        "---- MODULE Small ----",
        "EXTENDS QueryAdmission",
        f"SmallWeights == <<{', '.join(map(str, setting.weights))}>>",
        f"SmallNames == <<{names}>>",
        f"SmallOwners == <<{owners}>>",
        "====",
    ]
    config = [
        "SPECIFICATION Spec",
        "CHECK_DEADLOCK FALSE",
        "CONSTANTS",
        f"Queries = {members(range(len(setting.weights)))}",
        "Weight <- SmallWeights",
        "Namespace <- SmallNames",
        "Owner <- SmallOwners",
        f"Pinned = {members(setting.pinned)}",
        f"Limit = {setting.limit}",
        f"Executing = {setting.executing}",
        f"Places = {setting.places}",
        f'Patience = "{setting.patience}"',
        f"MayLeave = {members(setting.may_leave)}",
        f"MayExpire = {members(setting.may_expire)}",
    ]
    return "\n".join(module) + "\n", "\n".join(config) + "\n"


def items(value):
    """Return the members of a set or tuple of plain values in TLA+."""
    return [item.strip('"') for item in re.split(r"[,\s]+", value.strip("<>{} \n")) if item]


def queries(value):
    return [int(item) - 1 for item in items(value)]


def truths(value):
    return tuple(item == "TRUE" for item in items(value))


def parse_state(found, names, owners):
    """Return the State of a node in the graph that TLC writes."""
    by_name = dict(re.findall(r"(\w+) \|-> (<<[^>]*>>)", found["queue"]))
    lines = dict(re.findall(r"(\w+) \|-> (<<[^>]*>>)", found["line"]))
    active = dict(re.findall(r"(\w+) \|-> (\d+)", found["active"]))
    return State(
        tuple(items(found["phase"])),
        tuple(items(found["outcome"])),
        truths(found["gone"]),
        truths(found["expired"]),
        tuple(tuple(queries(by_name[name])) for name in names),
        tuple(int(active[name]) for name in names),
        int(found["running"]),
        int(found["tickets"]),
        frozenset(queries(found["asleep"])),
        tuple(tuple(queries(lines[name])) for name in owners),
        tuple(owners.index(name) for name in items(found["owners"])),
        tuple(q if q >= 0 else None for q in queries(found["takenBy"])),
        frozenset(owners.index(name) for name in items(found["lately"])),
    )


def tlc_graph(specification, module, config, parse):
    """Return the states and the steps that TLC finds: a set, and a set of (state, action, state).

    `module` is the text of the module Small, which extends the specification, and `parse` makes a
    state from a dictionary of the variables, as text.
    """
    jar = Path(os.environ.get("TLA2TOOLS", "tla2tools.jar")).resolve()
    if not jar.is_file():
        raise SystemExit("Set TLA2TOOLS to the path of tla2tools.jar")
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(specification, work)
        Path(work, "Small.tla").write_text(module)
        Path(work, "Small.cfg").write_text(config)
        command = [os.environ.get("JAVA", "java"), "-XX:+UseParallelGC", "-cp", str(jar), "tlc2.TLC"]
        options = ["-noGenerateSpecTE", "-workers", "1", "-dump", "dot,actionlabels", "graph.dot"]
        done = subprocess.run(
            [*command, *options, "Small.tla"],
            cwd=work,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
        )
        if done.returncode:
            raise AssertionError(done.stdout[-4000:] + done.stderr[-1000:])
        graph = Path(work, "graph.dot").read_text()

    def variables(label):
        text = label.replace('\\"', '"').replace("\\\\", "\\").replace("\\n", "\n")
        return dict(re.findall(r"^/\\ (\w+) = (.*(?:\n(?!/\\).*)*)", text, re.M))

    nodes = {
        node: parse(variables(label))
        for node, label in re.findall(r'^(-?\d+) \[label="((?:[^"\\]|\\.)*)"', graph, re.M)
    }
    steps = {
        (nodes[before], action, nodes[after])
        for before, after, action in re.findall(r'^(-?\d+) -> (-?\d+) \[label="(\w+)', graph, re.M)
    }
    return set(nodes.values()), steps


def explore(initial, every_step):
    """Return the states and the steps that a transcription of a specification reaches."""
    states, steps, fresh = {initial}, set(), [initial]
    while fresh:
        state = fresh.pop()
        for action, after in every_step(state):
            steps.add((state, action, after))
            if after not in states:
                states.add(after)
                fresh.append(after)
    return states, steps


def compare_graphs(setting, ours, theirs, counts):
    (states, steps), (their_states, their_steps) = ours, theirs
    if states != their_states or steps != their_steps:
        raise AssertionError(
            f"The transcription and TLC differ for {setting}: "
            f"{len(states)} and {len(their_states)} states, {len(steps)} and {len(their_steps)} steps; "
            f"for example {next(iter(steps ^ their_steps), None)}"
        )
    counts["configurations compared with TLC"] += 1
    counts["states equal to TLC"] += len(states)
    counts["steps equal to TLC"] += len(steps)
    return {action for _, action, _ in steps}


def compare_with_tlc(counts):
    actions = set()
    for setting in small_settings():
        model = Model(setting)

        def parse(found, model=model):
            return parse_state(found, model.names, model.owner_names)

        ours = explore(model.initial(), model.every_step)
        theirs = tlc_graph(SPECIFICATION, *configuration(setting), parse)
        actions |= compare_graphs(setting, ours, theirs, counts)
    if actions != ACTIONS:
        raise AssertionError(f"Actions without a compared step: {sorted(ACTIONS - actions)}")


class Task:
    """One query and the thread that runs it."""

    def __init__(self, number, name, weight, seconds, work, fails):
        self.number, self.name, self.weight = number, name, weight
        self.seconds, self.work, self.fails = seconds, work, fails
        self.go = threading.Semaphore(0)
        self.client = threading.Event()
        self.started = self.finished = self.working = self.expired = False
        self.wake_at = None
        self.blocked = self.abandoned = False
        self.stops_at = None
        self.outcome = None
        self.error = None
        self.ran = []


class Stage:
    """Runs the threads of one trace one at a time, and is their clock."""

    def __init__(self):
        self.now = 1000.0
        self.back = threading.Semaphore(0)
        self.local = threading.local()

    def clock(self):
        return self.now

    def pause(self):
        """Let the scheduler choose who runs next; does nothing outside the threads of the trace."""
        task = getattr(self.local, "task", None)
        if task is not None:
            self.back.release()
            task.go.acquire()
            if task.abandoned:
                raise SystemExit

    def abandon(self, task):
        """End a thread that would wait forever."""
        task.abandoned = True
        task.go.release()

    def run(self, task, body):
        """Run a thread up to its next pause."""
        task.ran.append(self.now)
        if not task.started:
            task.started = True

            def main():
                self.local.task = task
                try:
                    body(task)
                except BaseException as exc:
                    task.error = exc
                task.finished = True
                self.back.release()

            threading.Thread(target=main, daemon=True).start()
        else:
            task.go.release()
        if not self.back.acquire(timeout=60):
            raise AssertionError(f"Query {task.number} blocks outside the locks of the admission")


class Turns(threading.Condition):
    """A condition whose lock and waits are pauses of a Stage; its `wait_for` is that of Python."""

    def __init__(self, stage):
        super().__init__(threading.Lock())
        self.stage = stage
        self.holder = None
        self.sleepers = []

    def _take(self):
        if self.holder is not None:
            raise AssertionError("Two threads hold one lock")
        self.holder = threading.get_ident()

    def __enter__(self):
        self.stage.pause()
        self._take()
        return True

    def __exit__(self, *exc):
        self.holder = None
        self.stage.pause()

    def wait(self, timeout=None):
        if self.holder != threading.get_ident():
            raise RuntimeError("cannot wait on un-acquired lock")
        task = self.stage.local.task
        task.wake_at = None if timeout is None else self.stage.now + timeout
        task.blocked = True
        self.sleepers.append(task)
        self.holder = None
        self.stage.pause()
        self._take()
        notified = not task.blocked
        if not notified:
            self.sleepers.remove(task)
            task.blocked = False
        return notified

    def notify(self, n=1):
        if self.holder != threading.get_ident():
            raise RuntimeError("cannot notify on un-acquired lock")
        for task in self.sleepers[:n]:
            task.blocked = False
        del self.sleepers[:n]

    def notify_all(self):
        self.notify(len(self.sleepers))


def frozen(clock):
    """Give the server the clock of a stage while the block runs."""
    stack = ExitStack()
    stack.enter_context(mock.patch.object(time, "monotonic", clock))
    stack.enter_context(mock.patch.object(deadline, "monotonic", clock))
    stack.enter_context(mock.patch.object(threading, "_time", clock))
    return stack


class InlineThreads:
    """Stand-in for anyio.to_thread, because every query already has a thread of its own."""

    @staticmethod
    async def run_sync(function, *args, limiter=None):
        return function(*args)


class Trace:
    """One random schedule of random queries, compared with the specification after every step."""

    def __init__(self, rng, store, run_query, counts):
        self.rng, self.store, self.run_query, self.counts = rng, store, run_query, counts
        self.stage = Stage()
        self.timeout = rng.choice((0, 0.8, 0.8, 0.8, 0.8))
        executing, waiting = rng.choice((1, 2, 3, 4, 8)), rng.randint(0, 8)
        share = rng.choice(("namespace", "namespace", "off"))
        self.gate = store.query_gate = QueryGate(self.timeout)
        self.limit = store.query_limit = QueryLimit(executing, waiting, share)
        self.gate._changed = Turns(self.stage)
        self.limit._changed = Turns(self.stage)
        heavy = rng.random() < 0.7
        self.tasks = [
            Task(
                number,
                rng.choices(("a", "b", "pinned"), (8, 3, 1))[0],
                rng.choice((9, 12, 15, 16, 1, 1, 2, 5, 17) if heavy else (1, 2, 5)),
                rng.choice((0.3, 1.0, 5.0, 5.0)),
                rng.randint(0, 3),
                rng.random() < 0.15,
            )
            for number in range(rng.randint(3, 8))
        ]
        self.model = Model(
            Setting(
                tuple(task.weight for task in self.tasks),
                tuple(task.name for task in self.tasks),
                tuple(task.name if share == "namespace" else "all" for task in self.tasks),
                frozenset(task.number for task in self.tasks if task.name == "pinned"),
                LIMIT,
                executing,
                waiting,
                "limited" if self.timeout else "none",
                frozenset(range(len(self.tasks))),
                frozenset(range(len(self.tasks))),
            )
        )
        self.possible = {self.model.initial()}
        self.places = {}
        self.tickets = {}
        self.present, self.left = set(), {}
        self.queued_at, self.gate_wait, self.refused = {}, {}, set()
        self.events = []

    def body(self, task):
        """Run what the route of the server does for a query without a model provider."""
        deadline.client_event.set(task.client)
        try:
            with deadline.query_deadline(task.seconds):
                task.stops_at = deadline._deadline.get()
                query = self.run_query(self.work, task.name, {}, task, weight=task.weight)
                try:
                    query.send(None)
                except StopIteration:
                    task.outcome = "answered"
                except QueryBusy:
                    task.outcome = "refused"
                except deadline.QueryCancelled:
                    task.outcome = "cancelled"
                except deadline.QueryTimeout:
                    task.outcome = "expired"
                except ValueError:
                    task.outcome = "failed"
                else:
                    raise AssertionError("The query waits for the event loop")
        except deadline.QueryTimeout:
            pass

    def work(self, name, task):
        """Stand in for the search of a query: rows with a check before each."""
        task.working = True
        try:
            self.stage.pause()
            for _ in deadline.checked(range(task.work), 1):
                self.stage.pause()
            if task.fails:
                raise ValueError("The search fails")
        finally:
            task.working = False

    def conditions(self):
        return self.gate._changed, self.limit._changed

    def lines(self):
        """Return the tickets that wait for an executing slot, by owner."""
        return {name or "all": owner.line for name, owner in self.limit._owners.items()}

    def lost(self):
        return {q for ticket, q in self.tickets.items() if ticket.lost}

    def matches(self, state):
        """Whether the server holds what a state of the specification says."""
        names = self.model.names
        asleep = {task.number for turns in self.conditions() for task in turns.sleepers}
        return (
            state.tickets == self.limit._tickets
            and state.running == self.limit._running
            and state.active == tuple(self.gate._active.get(name, 0) for name in names)
            and state.queue
            == tuple(tuple(self.places[p] for p in self.gate._waiting.get(name, ())) for name in names)
            and state.asleep == asleep
            and tuple(self.model.owner_names[o] for o in state.owners)
            == tuple(name or "all" for name in self.limit._owners)
            and all(
                line == tuple(self.tickets[one] for one in self.lines().get(name, ()))
                for name, line in zip(self.model.owner_names, state.line, strict=True)
            )
            and {q for q, by in enumerate(state.taken_by) if by is not None} == self.lost()
            and all((state.phase[task.number] == "working") == task.working for task in self.tasks)
            and all(
                (state.phase[task.number], state.outcome[task.number]) == ("done", task.outcome)
                for task in self.tasks
                if task.finished
            )
        )

    def fail(self, reason):
        queries = [
            f"  query {t.number}: namespace {t.name}, {t.weight} slots, {t.seconds} s, outcome {t.outcome}"
            for t in self.tasks
        ]
        held = (
            f"  server: {self.limit._tickets} tickets, {self.limit._running} executing, "
            f"slots {self.gate._active}, waiting "
            f"{ {name: [self.places.get(p) for p in line] for name, line in self.gate._waiting.items()} }"
        )
        asleep = [task.number for turns in self.conditions() for task in turns.sleepers]
        working = [task.number for task in self.tasks if task.working]
        held += f", asleep {asleep}, working {working}"
        before = [f"  possible before: {state}" for state in sorted(self.possible, key=str)[:3]]
        events = [f"  {number}: {event}" for number, event in enumerate(self.events, 1)]
        raise AssertionError("\n".join([reason, *queries, held, *before, *events[-25:]]))

    def observe(self, event, q, take):
        """Follow one observed step, which is one step of the specification or none that shows.

        A query that has nobody to warn goes on without a pause, so it may take two at once.
        """
        self.events.append(f"{event} {q} at {self.stage.now:.3f}")
        self.counts["steps of the server"] += 1
        for line in self.gate._waiting.values():
            for place in line:
                if place not in self.places:
                    self.places[place] = q
                    self.queued_at[q] = self.stage.now
        for owner in self.limit._owners.values():
            for ticket in owner.tickets:
                self.tickets.setdefault(ticket, q)
        present = {name or "all" for name in self.limit._owners}
        self.left |= dict.fromkeys(self.present - present, self.stage.now)
        self.present = present
        possible, late = set(), set()
        for state in self.possible:
            taken = [*take(state, q)]
            after = [following for _, following in taken]
            late |= {following for action, following in taken if action == "StartLate"}
            if after and state.phase[q] == "warning":
                after += [later for one in [*after] for _, later in take(one, q)]
            if event == "run" or not after:
                after.append(state)
            possible.update(filter(self.matches, after))
        if not possible:
            self.fail("No step of the specification explains the last step of the server:")
        self.possible = possible
        self.counts["queries that started late in a spare place"] += possible <= late
        for state in possible:
            if broken := set(self.model.broken(state)):
                self.fail(f"The server violates {sorted(broken)}:")
        if event == "run":
            self.check_patience(q)

    def check_patience(self, q):
        """Check that a query that waited was refused no earlier than its time to wait allows.

        That time grows while the query waits at the gate.
        """
        phases = {state.phase[q] for state in self.possible}
        if q in self.queued_at and q not in self.gate_wait and phases <= HOLDING_GATE:
            self.gate_wait[q] = self.stage.now - self.queued_at[q]
        if q in self.refused or {state.outcome[q] for state in self.possible} != {"refused"}:
            return
        self.refused.add(q)
        if q in self.lost():
            self.counts["refused because another namespace took the ticket"] += 1
            return
        if len(self.tasks[q].ran) < 4:
            return
        if q in self.queued_at and q not in self.gate_wait:
            earliest = self.queued_at[q] + self.timeout
            self.counts["refused at the gate after waiting"] += 1
        elif phases <= {"gate"} or "pinned" == self.tasks[q].name:
            earliest = self.tasks[q].ran[2] + self.timeout + self.gate_wait.get(q, 0.0)
            self.counts["refused an executing slot"] += 1
        else:
            return
        if self.stage.now < earliest - 1e-6:
            self.fail(f"Query {q} was refused at {self.stage.now:.3f}, before {earliest:.3f}:")

    def pass_time(self, until):
        self.stage.now = until
        for task in self.tasks:
            if task.stops_at is not None and not task.expired and until > task.stops_at:
                task.expired = True
                self.observe("time runs out for", task.number, self.model.time_runs_out)
        for name, since in [*self.left.items()]:
            if until >= since + RECENT_SECONDS:
                del self.left[name]
                self.observe("forget", self.model.owner_names.index(name), self.model.forget)
        self.check_alarms()

    def check_alarms(self):
        """Check that a query that may start because another owner counts as gone does not sleep on."""
        for task in self.limit._changed.sleepers:
            if all(self.model.is_next(state, task.number) for state in self.possible):
                self.counts["queries that start as another owner counts as gone"] += 1
                if task.wake_at > self.stage.now + 1e-6:
                    self.fail(f"Query {task.number} may start and sleeps until {task.wake_at:.3f}:")

    def leave(self, task):
        waiting = {state.phase[task.number] for state in self.possible}
        if waiting <= {"queued", "lined"}:
            self.counts["clients that left while waiting"] += 1
        if waiting <= {"working"}:
            self.counts["clients that left a running query"] += 1
        deadline.client_left(task.client)
        self.observe("client leaves", task.number, self.model.client_leaves)

    def follow(self):
        """Run the trace to its end."""
        rng = self.rng
        leaving = rng.choice((0, 0.03, 0.1))
        passing = rng.choice((0.02, 0.2, 0.7))
        while unfinished := [task for task in self.tasks if not task.finished]:
            present = [task for task in unfinished if task.started and not task.client.is_set()]
            if present and rng.random() < leaving:
                self.leave(rng.choice(present))
            ready = [
                task
                for task in unfinished
                if not task.blocked or (task.wake_at is not None and task.wake_at <= self.stage.now)
            ]
            if not ready:
                times = [task.wake_at for task in unfinished if task.wake_at is not None]
                if not times:
                    self.fail("Every query waits and nothing will wake one:")
                self.pass_time(min(times) + rng.choice((0.0, 0.0, 0.3)))
                continue
            if rng.random() < passing:
                self.pass_time(self.stage.now + rng.uniform(0, 0.4))
            task = rng.choice(ready)
            self.stage.run(task, self.body)
            if task.error is not None:
                self.fail(f"Query {task.number} raised {task.error!r}:")
            self.observe("run", task.number, self.model.steps)
        if (
            self.gate._active
            or self.gate._waiting
            or self.limit._owners
            or self.limit.stats() != {"tickets": 0, "executing": 0}
        ):
            self.fail("Something is held after every query has ended:")
        self.counts["queries that waited at the gate"] += len(self.queued_at)
        self.counts["queries admitted after waiting at the gate"] += len(self.gate_wait)
        for task in self.tasks:
            self.counts[f"outcome {task.outcome}"] += 1


def application(stack):
    """Return a server over a new database with one pinned namespace, its store and run_query."""
    work = stack.enter_context(tempfile.TemporaryDirectory())
    logging.getLogger("reef.access").setLevel(logging.WARNING)
    app = api.create_app(Path(work, "admission.db"), KEY)
    store = app.state.startup.store
    with store.transaction(write=True) as db:
        for name in ("a", "b", "pinned"):
            rows = [{"id": 0, "vector": [1, 0]}]
            store.write(db, name, {"upsert_rows": rows, "distance_metric": "cosine_distance"})
        db.execute("INSERT INTO pins(name,workers) VALUES('pinned',1)")
    endpoints = {route.path: route.endpoint for route in app.routes if hasattr(route, "endpoint")}
    search = endpoints["/v2/namespaces/{name}/query"]
    cells = dict(zip(search.__code__.co_freevars, search.__closure__))
    return app, store, cells["run_query"].cell_contents


def compare_traces(rng, amount, store, run_query, counts):
    for number in range(amount):
        trace = Trace(rng, store, run_query, counts)
        with frozen(trace.stage.clock), mock.patch.object(api, "to_thread", InlineThreads):
            try:
                trace.follow()
            except AssertionError as exc:
                raise AssertionError(f"Trace {number}: {exc}") from None
        counts["traces"] += 1
        counts["queries"] += len(trace.tasks)


ENDLESS = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n) SELECT count(*) FROM n"


async def request(app, name, body, leaves_after):
    """Post one query to the application; the client leaves after some seconds unless it is answered."""
    sent, answered = [], asyncio.Event()
    messages = [{"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}]

    async def receive():
        if messages:
            return messages.pop()
        if leaves_after is None:
            await answered.wait()
        else:
            await asyncio.sleep(leaves_after)
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)
        if message["type"] == "http.response.body" and not message.get("more_body"):
            answered.set()

    path = f"/v2/namespaces/{name}/query"
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [
            (b"authorization", f"Bearer {KEY}".encode()),
            (b"content-type", b"application/json"),
        ],
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 80),
    }
    await app(scope, receive, send)
    return sent[0]["status"] if sent else None


def run_requests(rng, amount, app, store, counts):
    """Send overlapping requests; those that would never end have a client that leaves."""
    gate, limit = store.query_gate, store.query_limit
    search = api.run_search
    problems = []

    def slow(source, body, *args):
        kind = body.get("top_k")
        if store.query_limit.stats()["executing"] > limit.executing or gate._active.get("a", 0) > LIMIT:
            problems.append("over the limit of slots")
        if kind == 2:
            source.db.execute(ENDLESS).fetchone()
        while kind == 3:
            deadline.check()
            time.sleep(0.001)
        time.sleep(0.002)
        return search(source, body, *args)

    async def client():
        part = {"rank_by": ["vector", "kNN", [1, 0]]}
        kind = rng.choice((1, 1, 1, 2, 3))
        parts = rng.choice((1, 1, 2, 4, 8))
        body = {"queries": [part | {"top_k": kind}] * parts} if parts > 1 else part | {"top_k": kind}
        leaves = rng.uniform(0.01, 0.15) if kind > 1 or rng.random() < 0.2 else None
        begun = time.monotonic()
        status = await request(app, "a", body, leaves)
        if leaves is not None and time.monotonic() - begun - leaves > STOP_SECONDS:
            problems.append(f"over {STOP_SECONDS} seconds after the client had left")
        counts[f"HTTP status {status}"] += 1

    async def clients():
        async def one_after_another(share):
            for _ in range(share):
                await client()

        async with asyncio.timeout(TIMEOUT_SECONDS):
            await asyncio.gather(*(one_after_another(amount // 20) for _ in range(20)))

    with mock.patch.object(api, "run_search", slow):
        asyncio.run(clients())
    if problems:
        raise AssertionError(f"Requests ran {problems[0]} {len(problems)} times")
    if gate._active or gate._waiting or limit.stats() != {"tickets": 0, "executing": 0}:
        raise AssertionError(f"Requests left {gate._active}, {gate._waiting} and {limit.stats()}")
    if deadline._watchdog._watched:
        raise AssertionError("Requests left connections with the watchdog")


def main():
    seed = int(os.environ.get("REEF_ADMISSION_SEED", "20261225"))
    traces = int(os.environ.get("REEF_ADMISSION_TRACES", "4000"))
    requests = int(os.environ.get("REEF_ADMISSION_REQUESTS", "400"))
    counts = Counter()
    rng = random.Random(seed)
    with ExitStack() as stack:
        try:
            compare_with_tlc(counts)
            app, store, run_query = application(stack)
            run_requests(rng, requests, app, store, counts)
            compare_traces(rng, traces, store, run_query, counts)
        except AssertionError as exc:
            print(f"Seed {seed}: {exc}", file=sys.stderr)
            return 1
    for name, count in sorted(counts.items()):
        print(f"{name}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
