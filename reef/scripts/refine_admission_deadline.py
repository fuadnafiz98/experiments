"""Compare tla/QueryAdmission.tla with the query slots, the time limit and the disconnects of the server.

1. The steps of the specification are transcribed below, and compared with the complete state
   graphs that TLC writes for small configurations: same states, same steps with the same names.
2. Random queries run in real threads through the `run_query` of the HTTP application, which takes
   the ticket, the slots of the namespace and the executing slot. A scheduler lets one thread run at
   a time between two operations on a lock, chooses the next at random, and owns the clock. Clients
   leave and time passes at random moments. After every step, what the server holds must be what
   some step of the specification gives.
3. Requests with disconnecting clients go through the whole ASGI application in free-running threads.

REEF_ADMISSION_SEED, REEF_ADMISSION_TRACES and REEF_ADMISSION_REQUESTS set the seed and the sizes;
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
from reef.admission import LIMIT, QueryBusy, QueryGate, QueryLimit

SPECIFICATION = Path(__file__).parents[1] / "tla" / "QueryAdmission.tla"
TIMEOUT_SECONDS = 600
STOP_SECONDS = 10
KEY = "test-key"
HOLDING_GATE = {"gated", "lined", "admitted", "working", "exec", "gate"}
HOLDING_EXECUTING = {"admitted", "working", "exec"}
ACTIONS = {
    *("TakeTicket", "Arrive", "LookAtGate", "GiveUpAtGate", "LookAtLimit", "GiveUpAtLimit", "Begin"),
    *("Finish", "FreeExecuting", "FreeGate", "FreeTicket", "ClientLeaves", "TimeRunsOut"),
}


class Setting(NamedTuple):
    """The constants of the specification; queries are numbered from 0 here and from 1 there."""

    weights: tuple
    names: tuple
    pinned: frozenset
    limit: int
    executing: int
    places: int
    patience: str
    may_leave: frozenset
    may_expire: frozenset


class State(NamedTuple):
    """The variables of the specification, with namespaces as positions in the sorted names."""

    phase: tuple
    outcome: tuple
    gone: tuple
    expired: tuple
    queue: tuple
    active: tuple
    running: int
    tickets: int
    asleep: frozenset


def put(values, position, value):
    return values[:position] + (value,) + values[position + 1 :]


class Model:
    """The Init and Next of QueryAdmission.tla."""

    def __init__(self, setting):
        self.setting = setting
        self.names = sorted(set(setting.names))
        self.place = [self.names.index(name) for name in setting.names]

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
        )

    def fits(self, s, q):
        return s.active[self.place[q]] + self.setting.weights[q] <= self.setting.limit

    def turn(self, s, q):
        line = s.queue[self.place[q]]
        return bool(line) and line[0] == q and self.fits(s, q)

    def awake(self, s, phase):
        """The sleepers left after everyone in this phase was notified."""
        return frozenset(p for p in s.asleep if s.phase[p] != phase)

    def leave_queue(self, s, q):
        n = self.place[q]
        rest = tuple(p for p in s.queue[n] if p != q)
        asleep = self.awake(s, "queued") if rest else s.asleep - {q}
        return {"queue": put(s.queue, n, rest), "asleep": asleep}

    def charge(self, s, q, sign):
        n = self.place[q]
        return {"active": put(s.active, n, s.active[n] + sign * self.setting.weights[q])}

    def steps(self, s, q):
        """The steps that the thread of a query can take: pairs of an action and the next state."""
        c, phase = self.setting, s.phase[q]
        after_gate = "ticket" if q in c.pinned else "gate"

        def to(action, phase, outcome=None, **changes):
            if outcome is not None:
                changes["outcome"] = put(s.outcome, q, outcome)
            return action, s._replace(phase=put(s.phase, q, phase), **changes)

        stopped = "cancelled" if s.gone[q] else "expired" if s.expired[q] else None
        if phase == "new":
            if s.tickets < c.executing + c.places:
                yield to("TakeTicket", "ticketed", tickets=s.tickets + 1)
            else:
                yield to("TakeTicket", "done", "refused")
        elif phase == "ticketed":
            n = self.place[q]
            if not 1 <= c.weights[q] <= c.limit:
                yield to("Arrive", "ticket", "failed")
            elif q in c.pinned:
                yield to("Arrive", "gated")
            elif not s.queue[n] and self.fits(s, q):
                yield to("Arrive", "gated", **self.charge(s, q, 1))
            elif c.patience == "none":
                yield to("Arrive", "ticket", "refused")
            else:
                queue = put(s.queue, n, (*s.queue[n], q))
                yield to("Arrive", "queued", queue=queue, asleep=s.asleep | {q})
        elif phase == "queued":
            turn = self.turn(s, q)
            if q not in s.asleep:
                if turn:
                    yield to("LookAtGate", "gated", **self.charge(s, q, 1), **self.leave_queue(s, q))
                else:
                    yield "LookAtGate", s._replace(asleep=s.asleep | {q})
            if c.patience == "limited" and not turn:
                yield to("GiveUpAtGate", "ticket", "refused", **self.leave_queue(s, q))
        elif phase in ("gated", "lined"):
            if phase == "gated" or q not in s.asleep:
                if s.running < c.executing:
                    yield to("LookAtLimit", "admitted", running=s.running + 1)
                else:
                    yield to("LookAtLimit", "lined", asleep=s.asleep | {q})
            if phase == "lined" and c.patience != "unlimited" and s.running >= c.executing:
                yield to("GiveUpAtLimit", after_gate, "refused", asleep=s.asleep - {q})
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
            yield to("FreeTicket", "done", tickets=s.tickets - 1)

    def client_leaves(self, s, q):
        if s.phase[q] != "done" and not s.gone[q]:
            yield "ClientLeaves", s._replace(gone=put(s.gone, q, True))

    def time_runs_out(self, s, q):
        if s.phase[q] != "done" and not s.expired[q]:
            yield "TimeRunsOut", s._replace(expired=put(s.expired, q, True))

    def every_step(self, s):
        for q in range(len(self.setting.weights)):
            yield from self.steps(s, q)
            if q in self.setting.may_leave:
                yield from self.client_leaves(s, q)
            if q in self.setting.may_expire:
                yield from self.time_runs_out(s, q)

    def broken(self, s):
        """The names of the invariants that a state violates."""
        c, everyone = self.setting, range(len(self.setting.weights))
        charged = [0] * len(self.names)
        for q in everyone:
            if s.phase[q] in HOLDING_GATE and q not in c.pinned:
                charged[self.place[q]] += c.weights[q]
        running = sum(phase in HOLDING_EXECUTING for phase in s.phase)
        tickets = sum(phase not in ("new", "done") for phase in s.phase)
        if max(charged) > c.limit:
            yield "WeightsWithinLimit"
        if running > c.executing:
            yield "ExecutingWithinLimit"
        if tickets > c.executing + c.places:
            yield "TicketsWithinLimit"
        if (tuple(charged), running, tickets) != (s.active, s.running, s.tickets):
            yield "EverySlotAccountedFor"
        for q in s.asleep:
            if self.turn(s, q) if s.phase[q] == "queued" else s.running < c.executing:
                yield "NoLostWakeUp"


def small_settings():
    """Configurations that reach every action and small enough to write out their state graphs."""
    everyone = frozenset(range(3))
    for patience, pinned in product(("none", "limited", "unlimited"), (frozenset(), frozenset({1}))):
        yield Setting(
            (2, 3, 1), ("a", "a", "a"), pinned, 3, 1, 2, patience, frozenset({1}), frozenset({1})
        )
    yield Setting((3, 4, 1), ("b", "a", "b"), frozenset(), 3, 2, 0, "limited", everyone, frozenset({0}))
    yield Setting((3, 2, 2), ("a", "a", "a"), frozenset(), 3, 2, 1, "limited", frozenset({0}), everyone)


def configuration(setting):
    """The module and the configuration of TLC for a setting."""

    def members(queries):
        return "{" + ", ".join(str(q + 1) for q in sorted(queries)) + "}"

    names = ", ".join(json.dumps(name) for name in setting.names)
    module = [
        "---- MODULE Small ----",
        "EXTENDS QueryAdmission",
        f"SmallWeights == <<{', '.join(map(str, setting.weights))}>>",
        f"SmallNames == <<{names}>>",
        "====",
    ]
    config = [
        "SPECIFICATION Spec",
        "CHECK_DEADLOCK FALSE",
        "CONSTANTS",
        f"Queries = {members(range(len(setting.weights)))}",
        "Weight <- SmallWeights",
        "Namespace <- SmallNames",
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
    """The members of a set or tuple of plain values in TLA+."""
    return [item.strip('"') for item in re.split(r"[,\s]+", value.strip("<>{} \n")) if item]


def queries(value):
    return [int(item) - 1 for item in items(value)]


def truths(value):
    return tuple(item == "TRUE" for item in items(value))


def parse_state(found, names):
    """The State of a node in the graph that TLC writes."""
    by_name = dict(re.findall(r"(\w+) \|-> (<<[^>]*>>)", found["queue"]))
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
    )


def tlc_graph(specification, module, config, parse):
    """The states and the steps that TLC finds: a set, and a set of (state, action, state).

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
    """The states and the steps that a transcription of a specification reaches."""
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

        def parse(found, names=model.names):
            return parse_state(found, names)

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
    """Give the server the clock of a stage."""
    stack = ExitStack()
    stack.enter_context(mock.patch.object(time, "monotonic", clock))
    stack.enter_context(mock.patch.object(deadline, "monotonic", clock))
    stack.enter_context(mock.patch.object(threading, "_time", clock))
    return stack


class InlineThreads:
    """Stands for anyio.to_thread: every query already has a thread of its own."""

    @staticmethod
    async def run_sync(function, *args, limiter=None):
        return function(*args)


class Trace:
    """One random schedule of random queries, compared with the specification after every step."""

    def __init__(self, rng, store, run_query, counts):
        self.rng, self.store, self.run_query, self.counts = rng, store, run_query, counts
        self.stage = Stage()
        self.timeout = rng.choice((0, 0.8, 0.8, 0.8, 0.8))
        executing, waiting = rng.randint(1, 3), rng.randint(0, 8)
        self.gate = store.query_gate = QueryGate(self.timeout)
        self.limit = store.query_limit = QueryLimit(executing, waiting)
        self.gate._changed = Turns(self.stage)
        self.limit._changed = Turns(self.stage)
        heavy = rng.random() < 0.7
        self.tasks = [
            Task(
                number,
                rng.choices(("a", "b", "pinned"), (8, 2, 1))[0],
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
        self.queued_at, self.gate_wait, self.refused = {}, {}, set()
        self.events = []

    def body(self, task):
        """What the route of the server does for a query without a model provider."""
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
        """The search of a query: rows with a check before each."""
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
        """Follow one observed step: no step of the specification that shows, or one."""
        self.events.append(f"{event} {q} at {self.stage.now:.3f}")
        self.counts["steps of the server"] += 1
        for line in self.gate._waiting.values():
            for place in line:
                if place not in self.places:
                    self.places[place] = q
                    self.queued_at[q] = self.stage.now
        possible = set()
        for state in self.possible:
            after = [following for _, following in take(state, q)]
            if event == "run" or not after:
                after.append(state)
            possible.update(filter(self.matches, after))
        if not possible:
            self.fail("No step of the specification explains the last step of the server:")
        self.possible = possible
        for state in possible:
            if broken := set(self.model.broken(state)):
                self.fail(f"The server violates {sorted(broken)}:")
        if event == "run":
            self.check_patience(q)

    def check_patience(self, q):
        """A query that waited was refused no earlier than its time to wait, which grows at the gate."""
        phases = {state.phase[q] for state in self.possible}
        if q in self.queued_at and q not in self.gate_wait and phases <= HOLDING_GATE:
            self.gate_wait[q] = self.stage.now - self.queued_at[q]
        if q in self.refused or {state.outcome[q] for state in self.possible} != {"refused"}:
            return
        self.refused.add(q)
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
        passing = rng.choice((0.02, 0.2))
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
            or self.limit.stats() != {"tickets": 0, "executing": 0}
        ):
            self.fail("Something is held after every query has ended:")
        self.counts["queries that waited at the gate"] += len(self.queued_at)
        self.counts["queries admitted after waiting at the gate"] += len(self.gate_wait)
        for task in self.tasks:
            self.counts[f"outcome {task.outcome}"] += 1


def application(stack):
    """A server over a new database with one pinned namespace; returns it, its store and run_query."""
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
