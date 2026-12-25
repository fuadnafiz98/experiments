"""Compare tla/QueryWatchdog.tla with the thread of deadline.py that interrupts long statements.

1. The steps of the specification are transcribed below, and compared with the complete state
   graphs that TLC writes for small configurations.
2. Random queries run in real threads under `query_deadline`, `until_client_leaves`, `interruptible`
   and `watch`, next to the real watchdog thread, with the scheduler and the clock of
   refine_admission_deadline.py. Their connections only record that they were interrupted. After
   every step, what the watchdog holds must be what some step of the specification gives.

REEF_WATCHDOG_SEED and REEF_WATCHDOG_TRACES set the seed and the number of traces; TLA2TOOLS is the
path of tla2tools.jar and JAVA the command that runs it.
"""

import math
import os
import random
import sqlite3
import sys
import threading
from collections import Counter
from pathlib import Path
from typing import NamedTuple
from unittest import mock

from reef import deadline

from .refine_admission_deadline import (
    Stage,
    Turns,
    compare_graphs,
    explore,
    frozen,
    items,
    put,
    queries,
    tlc_graph,
    truths,
)

SPECIFICATION = Path(__file__).parents[1] / "tla" / "QueryWatchdog.tla"
INTERVAL = 1 / 128
ACTIONS = {
    *("Watch", "StatementStarts", "StatementEnds", "Remove", "ClientLeaves", "Wake", "Scan", "Tick"),
}


class State(NamedTuple):
    """The variables of the specification; infinity stands for Forever."""

    place: tuple
    left: tuple
    gone: tuple
    waking: frozenset
    interrupted: frozenset
    hit: frozenset
    dog: str
    wake_in: float


def initial(count):
    empty = frozenset()
    return State(
        ("idle",) * count, (math.inf,) * count, (False,) * count, empty, empty, empty, "none", math.inf
    )


def watched(s):
    return [q for q, place in enumerate(s.place) if place in ("between", "statement")]


def due(s, q):
    return s.gone[q] or s.left[q] < 0


def notified(s):
    return "awake" if s.dog == "asleep" else s.dog


def watch(s, q, seconds):
    if s.place[q] == "idle":
        if s.dog == "none":
            dogs = {"awake"}
        elif s.gone[q] or 0 < s.wake_in > seconds:
            dogs = {notified(s)}
        else:
            dogs = {s.dog, notified(s)} if seconds < 0 else {s.dog}
        place, left = put(s.place, q, "between"), put(s.left, q, max(-1, seconds))
        for dog in dogs:
            yield "Watch", s._replace(place=place, left=left, dog=dog)


def move(s, q):
    """The steps of a query between watch() and its end."""
    if s.place[q] == "between":
        yield "StatementStarts", s._replace(place=put(s.place, q, "statement"))
    if s.place[q] == "statement" and q not in s.hit:
        yield "StatementEnds", s._replace(place=put(s.place, q, "between"))
    if s.place[q] == "between" or q in s.hit:
        yield (
            "Remove",
            s._replace(
                place=put(s.place, q, "done"),
                left=put(s.left, q, math.inf),
                interrupted=s.interrupted - {q},
                hit=s.hit - {q},
            ),
        )


def client_leaves(s, q):
    if not s.gone[q]:
        yield "ClientLeaves", s._replace(gone=put(s.gone, q, True), waking=s.waking | {q})


def wake(s, q):
    if q in s.waking:
        yield "Wake", s._replace(waking=s.waking - {q}, dog=notified(s) if watched(s) else s.dog)


def scan(s, interval):
    if s.dog == "awake" or (s.dog == "asleep" and s.wake_in == 0):
        stop = {q for q in watched(s) if due(s, q)}
        yield (
            "Scan",
            s._replace(
                interrupted=s.interrupted | stop,
                hit=s.hit | {q for q in stop if s.place[q] == "statement"},
                wake_in=min([math.inf, *(interval if q in stop else s.left[q] for q in watched(s))]),
                dog="asleep",
            ),
        )


def tick(s, amount=1, least=-1):
    left = tuple(max(least, seconds - amount) for seconds in s.left)
    yield "Tick", s._replace(left=left, wake_in=max(0, s.wake_in - amount))


def oversleeps(s, interval):
    """Whether a state violates NeverSleepsPastAStop."""
    if s.dog != "asleep":
        return False
    for q in watched(s):
        soon = s.wake_in <= interval
        if s.left[q] >= 0 and not (s.wake_in <= s.left[q] or (s.gone[q] and soon)):
            return True
        if (s.left[q] < 0 and not soon) or (s.gone[q] and not soon and q not in s.waking):
            return True
    return False


def compare_with_tlc(counts):
    actions = set()
    for count, seconds, longest, leaving in (
        (1, (-1, 0, 3), 2, {0}),
        (2, (1, 3), 2, {0}),
        (2, (0, 2), 2, {0, 1}),
        (3, (1,), 1, {0}),
    ):
        forever = longest + 1

        def lasting(text, forever=forever):
            return math.inf if int(text) == forever else int(text)

        def parse(found, lasting=lasting):
            return State(
                tuple(items(found["place"])),
                tuple(map(lasting, items(found["left"]))),
                truths(found["gone"]),
                *(frozenset(queries(found[name])) for name in ("waking", "interrupted", "hit")),
                found["dog"].strip().strip('"'),
                lasting(found["wakeIn"]),
            )

        def every_step(s, seconds=seconds, leaving=leaving, lasting=lasting):
            for q in range(len(s.place)):
                for choice in seconds:
                    yield from watch(s, q, lasting(choice))
                yield from move(s, q)
                yield from wake(s, q)
                if q in leaving:
                    yield from client_leaves(s, q)
            yield from scan(s, 1)
            yield from tick(s)

        config = [
            "SPECIFICATION Spec",
            "CHECK_DEADLOCK FALSE",
            "CONSTANTS",
            f"Queries = {{{', '.join(str(q + 1) for q in range(count))}}}",
            "Seconds <- SmallSeconds",
            f"Longest = {longest}",
            "Interval = 1",
            f"MayLeave = {{{', '.join(str(q + 1) for q in leaving)}}}",
        ]
        module = [
            "---- MODULE Small ----",
            "EXTENDS QueryWatchdog",
            f"SmallSeconds == {{{', '.join(map(str, seconds))}}}",
            "====",
        ]
        texts = "\n".join(module) + "\n", "\n".join(config) + "\n"
        ours = explore(initial(count), every_step)
        theirs = tlc_graph(SPECIFICATION, *texts, parse)
        actions |= compare_graphs((count, seconds, longest, leaving), ours, theirs, counts)
    if actions != ACTIONS:
        raise AssertionError(f"Actions without a compared step: {sorted(ACTIONS - actions)}")


class Connection:
    """Stands for a connection to SQLite: a statement ends by itself or when it is interrupted."""

    def __init__(self, stage):
        self.stage = stage
        self.executing = self.stopped = self.closed = False

    def interrupt(self):
        if self.closed:
            raise AssertionError("A connection was interrupted after its query had ended")
        if self.executing:
            self.stopped = True

    def execute(self, pauses):
        self.executing = True
        self.stage.pause()
        while pauses > 0 and not self.stopped:
            pauses -= 1
            self.stage.pause()
        if self.stopped:
            error = sqlite3.OperationalError("interrupted")
            error.sqlite_errorcode = sqlite3.SQLITE_INTERRUPT
            raise error
        self.executing = False


class Task:
    """A thread of a trace: a query, a client that leaves, or the watchdog."""

    def __init__(self, number, body, kind):
        self.number, self.body, self.kind = number, body, kind
        self.go = threading.Semaphore(0)
        self.started = self.finished = self.blocked = self.abandoned = False
        self.wake_at = self.error = self.outcome = None
        self.ran = []


class Trace:
    """One random schedule, compared with the specification after every step."""

    def __init__(self, rng, counts):
        self.rng, self.counts = rng, counts
        self.stage = Stage()
        self.count = rng.randint(1, 5)
        self.dog = deadline._Watchdog()
        self.dog._changed = Turns(self.stage)
        self.connections = [Connection(self.stage) for _ in range(self.count)]
        self.clients = [threading.Event() for _ in range(self.count)]
        self.tokens, self.stops = {}, {}
        self.plans = [self.plan() for _ in range(self.count)]
        self.tasks = [Task(q, self.query, "query") for q in range(self.count)]
        for q, (seconds, statements) in enumerate(self.plans):
            if rng.random() < 0.5 or (seconds == 0 and math.inf in statements):
                self.tasks.append(Task(q, self.client, "client"))
        self.possible = {initial(self.count)}
        self.events = []

    def plan(self):
        """The time limit of a query, 0 for none, and the lengths of its statements in pauses."""
        lengths = (0, 1, 3, 10, math.inf)
        seconds = self.rng.choice((0, 0, 1 / 64, 1 / 4, 1, 5))
        return seconds, [self.rng.choice(lengths) for _ in range(self.rng.randint(0, 4))]

    def query(self, task):
        q = task.number
        seconds, statements = self.plans[q]
        connection = self.connections[q]
        deadline.client_event.set(self.clients[q])
        try:
            with (
                deadline.query_deadline(seconds),
                deadline.until_client_leaves(),
                deadline.interruptible(),
            ):
                self.stage.pause()
                self.stops[q] = deadline._deadline.get()
                try:
                    with deadline.watch(connection):
                        for length in statements:
                            connection.execute(length)
                            self.stage.pause()
                finally:
                    connection.closed = True
            task.outcome = "answered"
        except deadline.QueryCancelled:
            task.outcome = "cancelled"
        except deadline.QueryTimeout:
            task.outcome = "expired"

    def client(self, task):
        deadline.client_left(self.clients[task.number])

    def thread(self, *, target, name, daemon):
        """Stands for threading.Thread, so that the watchdog runs as a task of this trace."""
        task = Task(None, lambda task: target(), "watchdog")
        thread = mock.Mock(is_alive=lambda: True, start=lambda: self.tasks.append(task))
        return thread

    def matches(self, s):
        """Whether the watchdog and the connections hold what a state of the specification says."""
        now, held = self.stage.now, self.dog._watched
        dogs = [task for task in self.tasks if task.kind == "watchdog"]
        dog = "none" if not dogs else "asleep" if dogs[0].blocked else "awake"
        told = {task.number for task in self.tasks if task.kind == "client" and task.finished}
        token_of = {self.connections.index(entry[0]): token for token, entry in held.items()}
        return (
            sorted(token_of) == watched(s)
            and all(max(-1, held[token][1] - now) == s.left[q] for q, token in token_of.items())
            and s.gone == tuple(client.is_set() for client in self.clients)
            and {q for q, token in token_of.items() if token in self.dog._interrupted} == s.interrupted
            and len(self.dog._interrupted) == len(s.interrupted)
            and s.hit == {q for q in token_of if self.connections[q].stopped}
            and all((s.place[q] == "statement") == self.connections[q].executing for q in token_of)
            and not s.waking & told
            and dog == s.dog
            and max(0, self.dog._wakes_at - now) == s.wake_in
        )

    def fail(self, reason):
        now = self.stage.now
        held = [
            f"  watched: query {self.connections.index(db)}, stops in {stops_at - now}"
            for db, stops_at, _ in self.dog._watched.values()
        ]
        held.append(f"  the watchdog wakes in {self.dog._wakes_at - now}")
        plans = [f"  query {q}: {plan}" for q, plan in enumerate(self.plans)]
        before = [f"  possible before: {state}" for state in sorted(self.possible, key=str)[:3]]
        events = [f"  {number}: {event}" for number, event in enumerate(self.events, 1)]
        raise AssertionError("\n".join([reason, *plans, *held, *before, *events[-25:]]))

    def observe(self, event, take, may_be_idle=True):
        self.events.append(f"{event} at {self.stage.now}")
        self.counts["steps of the server"] += 1
        possible = set()
        for state in self.possible:
            after = [following for _, following in take(state)]
            if may_be_idle:
                after.append(state)
            possible.update(filter(self.matches, after))
        if not possible:
            self.fail("No step of the specification explains the last step of the server:")
        self.possible = possible
        if any(oversleeps(state, INTERVAL) for state in possible):
            self.fail("The watchdog sleeps past the stop of a query:")

    def steps(self, task):
        """The steps of the specification that a thread may take."""

        def of_query(s):
            stops_at = self.stops.get(task.number)
            yield from watch(s, task.number, math.inf if stops_at is None else stops_at - self.stage.now)
            yield from move(s, task.number)

        def of_client(s):
            for _, after in client_leaves(s, task.number):
                yield "ClientLeaves", after
                yield from wake(after, task.number)
            yield from wake(s, task.number)

        return {"query": of_query, "client": of_client, "watchdog": lambda s: scan(s, INTERVAL)}[
            task.kind
        ]

    def pass_time(self, amount):
        self.stage.now += amount
        self.observe("time passes", lambda s: tick(s, amount), may_be_idle=False)

    def follow(self):
        rng = self.rng
        passing = rng.choice((0.05, 0.3))
        while [task for task in self.tasks if not task.finished and task.kind != "watchdog"]:
            ready = [
                task
                for task in self.tasks
                if not task.finished
                and not (task.blocked and (task.wake_at is None or task.wake_at > self.stage.now))
            ]
            if rng.random() < passing:
                self.pass_time(rng.choice((1, 1, 2, 8, 64)) / 512)
                continue
            task = rng.choice(ready)
            self.stage.run(task, task.body)
            if task.error is not None:
                self.fail(f"{task.kind} {task.number} raised {task.error!r}:")
            self.observe(f"run {task.kind} {task.number}", self.steps(task))
            if len(self.events) > 20000:
                self.fail("A query that must stop does not end:")
        for task in self.tasks:
            if task.kind == "watchdog":
                self.stage.abandon(task)
            if task.kind == "query":
                self.finish(task)
        if self.dog._watched or self.dog._interrupted:
            self.fail("Something is watched after every query has ended:")

    def finish(self, task):
        """A query whose statement was interrupted says why, and never answers."""
        self.counts[f"outcome {task.outcome}"] += 1
        if self.connections[task.number].stopped:
            self.counts["statements interrupted"] += 1
            allowed = {"cancelled"} if self.clients[task.number].is_set() else set()
            if self.stops[task.number] is not None and self.stage.now > self.stops[task.number]:
                allowed.add("expired")
            if task.outcome not in allowed:
                self.fail(f"Query {task.number} was interrupted and ended as {task.outcome}:")


def compare_traces(rng, amount, counts):
    for number in range(amount):
        trace = Trace(rng, counts)
        with (
            frozen(trace.stage.clock),
            mock.patch.object(deadline, "_watchdog", trace.dog),
            mock.patch.object(deadline, "INTERRUPT_INTERVAL_SECONDS", INTERVAL),
            mock.patch.object(deadline, "threading", mock.Mock(wraps=threading, Thread=trace.thread)),
        ):
            deadline.threading.TIMEOUT_MAX = threading.TIMEOUT_MAX
            try:
                trace.follow()
            except AssertionError as exc:
                raise AssertionError(f"Trace {number}: {exc}") from None
        counts["traces"] += 1
        counts["queries"] += trace.count


def main():
    seed = int(os.environ.get("REEF_WATCHDOG_SEED", "20261225"))
    traces = int(os.environ.get("REEF_WATCHDOG_TRACES", "4000"))
    counts = Counter()
    try:
        compare_with_tlc(counts)
        compare_traces(random.Random(seed), traces, counts)
    except AssertionError as exc:
        print(f"Seed {seed}: {exc}", file=sys.stderr)
        return 1
    for name, count in sorted(counts.items()):
        print(f"{name}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
