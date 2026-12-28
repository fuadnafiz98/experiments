"""Check that concurrent filter writes of reef/store.py are behaviours of tla/FilterWrites.tla.

Threads send random writes to one store through Store.submit. Each round is recorded as a trace, and
TLC replays all traces through the specification with tla/FilterWritesTrace.tla.
tla/README-filter_writes.md describes the model.

REEF_FILTER_WRITES_SEED and REEF_FILTER_WRITES_TRACES set the seed and the number of traces.
TLA2TOOLS is the path of tla2tools.jar and JAVA the command that runs it.
"""

import contextlib
import json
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
from pathlib import Path
from unittest import mock

from reef import writes
from reef.config import env_int
from reef.store import FILTER_WRITES_LOCKED, FILTER_WRITES_SNAPSHOT, FilterRows, Store, WriteBusy

SPECIFICATION = Path(__file__).resolve().parent.parent / "tla"
MODULES = ("FilterWrites.tla", "FilterWritesTrace.tla")
IDS = range(6)
NUMBERS = range(4)
CLIENTS = 4
REQUESTS_PER_CLIENT = 2
UNLIMITED = 50
GROUPS = (
    (FILTER_WRITES_SNAPSHOT, 2, 0.45),
    (FILTER_WRITES_SNAPSHOT, UNLIMITED, 0.35),
    (FILTER_WRITES_LOCKED, 2, 0.2),
)
SCHEMA = {"id": "uint", "n": "int", "m": "int"}
INVARIANTS = (
    "FilterHeldAtCommit ConditionHeldAtCommit NoLostWrite AnswerIsTrue PlanOnlyIfUnchanged "
    "FilterHeldAtSnapshot SteadyMatchIsChanged OverlapIsPatched OneHolder"
).split()
EXPECTED = (
    "read phase",
    "candidates from the index",
    "plan stored unchanged",
    "applied again",
    "applied again to fewer documents",
    "patched instead of deleted",
    "evaluated under the lock",
    "refused in the read phase",
    "refused under the lock",
    "rolled back",
    "partial",
)
TIMEOUT_SECONDS = 900


class Abort(Exception):
    """Raised on purpose in a write transaction whose write is complete."""


class Turns:
    """Lets one of several threads run at a time, chosen by a seeded generator at every pause."""

    def __init__(self, rng, threads):
        self.rng, self.running = rng, threads
        self.changed = threading.Condition()
        self.paused = {}

    def pause(self):
        """Stop until the generator chooses this thread."""
        me = threading.current_thread().name
        with self.changed:
            self.paused[me] = False
            self.running -= 1
            self._choose()
            self.changed.wait_for(lambda: self.paused[me])
            del self.paused[me]

    def leave(self):
        """End the part of this thread."""
        with self.changed:
            self.running -= 1
            self._choose()

    def _choose(self):
        if not self.running and self.paused:
            self.paused[self.rng.choice(sorted(self.paused))] = True
            self.running = 1
            self.changed.notify_all()


class Recorder:
    """Records what the phases of each write read, chose and stored, by hooks around the real store."""

    def __init__(self, store):
        self.store = store
        self.local = threading.local()
        self.lock = threading.Lock()
        self.real_evaluate, self.real_plan = store._evaluate_filters, store._plan
        self.real_write = store.write
        store._evaluate_filters, store._plan, store.write = self.evaluate, self.plan, self.write
        with store.transaction(write=True) as db:
            db.execute(
                "CREATE TABLE commit_order(name TEXT, position INTEGER, PRIMARY KEY(name, position))"
            )

    def begin(self, name, between, inside):
        """Start a round on a namespace; `between` runs between two phases, `inside` in a write."""
        self.name, self.between, self.inside = name, between, inside
        self.calls, self.events = [], []

    def recording(self):
        """Whether this thread is a client of a round."""
        return hasattr(self.local, "events")

    def note(self, kind, at, **details):
        """Record an event of the current request, dropped again if its transaction is."""
        with self.lock:
            self.local.events.append((len(self.events), kind, at, details))
            self.events.append(self.local.events[-1])

    def committed(self, db):
        """Return how many recorded commits the open transaction sees."""
        sql = "SELECT count(*) FROM commit_order WHERE name=?"
        return db.execute(sql, (self.name,)).fetchone()[0]

    def documents(self, db):
        """Return the stored documents by id, as the open transaction sees them."""
        return {row["id"]: (row["n"], row["m"]) for row in self.store.documents(db, self.name)}

    def evaluate(self, *args):
        """Run Store._evaluate_filters, the first phase, and record it."""
        if not self.recording():
            return self.real_evaluate(*args)
        self.between()
        self.local.reading, self.local.selection = True, None
        try:
            snapshot = self.real_evaluate(*args)
        finally:
            self.local.reading = False
        self.between()
        return snapshot

    def plan(self, db, *args):
        """Run Store._plan and record it.

        It runs in the first phase, and in the second if the plan is made again.
        """
        if not self.recording():
            return self.real_plan(db, *args)
        local, at = self.local, self.committed(db)
        try:
            plan, selected = self.real_plan(db, *args)
        except ValueError as error:
            if "can modify at most" not in str(error):
                raise
            self.note("refuse read" if local.reading else "refuse", at)
            raise
        local.selection = selected
        local.planned = not local.reading
        if local.reading:
            remaining = plan.response.get("rows_remaining", False)
            self.note("read", at, **chosen(selected, remaining))
        return plan, selected

    def write(self, db, name, body, **options):
        """Run Store.write, then look at what it stored."""
        if not self.recording():
            return self.real_write(db, name, body, **options)
        local = self.local
        at, local.planned = self.committed(db), False
        self.inside()
        answer = self.real_write(db, name, body, **options)
        if local.abort:
            self.note("abort", at)
            raise Abort
        via = "plan" if not local.planned else "again" if options.get("snapshot") else "locked"
        db.execute("INSERT INTO commit_order VALUES(?,?)", (name, at))
        details = chosen(local.selection or {}, answer.get("rows_remaining", False))
        self.note("commit", at, via=via, docs=self.documents(db), reply=reply_of(answer), **details)
        return answer

    def submit(self, writer, body, abort):
        """Send one request as a client does and record its start, its events and its end."""
        self.local.events, self.local.abort, self.local.selection = [], abort, None
        with self.lock:
            self.calls.append(("start", writer))
        outcome = "refused"
        try:
            answer = self.store.submit(self.name, body)
            outcome = reply_of(answer)
        except Abort:
            pass
        except WriteBusy:
            outcome = "busy"
        except ValueError as error:
            if "can modify at most" not in str(error):
                raise
        events = self.local.events
        with self.lock:
            self.calls.append(("finish", writer))
        return events, outcome


def chosen(selected, remaining):
    """Return what the filters selected, as fields of an event."""
    deleted = set(selected.get("delete_by_filter", ()))
    patched = set(selected.get("patch_by_filter", ()))
    return {
        "del": deleted,
        "pat": patched - deleted,
        "both": patched & deleted,
        "remaining": remaining,
    }


def reply_of(answer):
    """Return the documents that an answer names, after a check of its counts."""
    reply = {}
    for action in ("upserted", "patched", "deleted"):
        ids = answer.get(f"{action}_ids", [])
        if len(set(ids)) != len(ids) or answer.get(f"rows_{action}", 0) != len(ids):
            raise AssertionError(f"The counts and ids of an answer differ: {answer}")
        reply[action] = set(ids)
    if answer["rows_affected"] != sum(map(len, reply.values())):
        raise AssertionError(f"The counts of an answer differ: {answer}")
    return reply | {"remaining": answer.get("rows_remaining", False)}


def filter_on(rng, wanted):
    """Return one of several filters that select the numbers in `wanted`."""
    values = sorted(wanted)
    forms = [["n", "In", values], ["Not", ["n", "NotIn", values]]]
    forms.append(["Or", [["n", "Eq", value] for value in values]] if values else ["n", "Lt", 0])
    if values == list(range(len(values))):
        forms.append(["n", "Lt", len(values)])
    if values and values == list(range(values[0], len(NUMBERS))):
        forms.append(["n", "Gte", values[0]])
    return rng.choice(forms)


class Formula(str):
    """Text that goes into the specification as it is."""


def pairs(allowed):
    """Return the pairs of old and new numbers that a condition allows."""
    if allowed is None:
        return Formula("Rising")
    if allowed == set(NUMBERS):
        return Formula("Always")
    return Formula(f"{literal(allowed)} \\X Numbers")


class Requests:
    """Generates requests, each as its body for the store and as its record in the specification."""

    def __init__(self, rng):
        self.rng = rng
        self.marks = iter(range(1, 1_000_000))

    def numbers(self):
        """Return a random set of numbers, sometimes empty."""
        return {n for n in NUMBERS if self.rng.random() < 0.45}

    def patch(self):
        """Return a change of one attribute or both; every value of m is new."""
        fields = self.rng.choice(("n", "n", "m", "nm"))
        values = {"n": self.rng.choice(NUMBERS), "m": next(self.marks)}
        return {field: values[field] for field in fields}

    def row(self):
        """Return the attributes of a new document."""
        return {"n": self.rng.choice(NUMBERS), "m": next(self.marks)}

    def condition(self, rising):
        """Return a condition or None, and the old numbers it allows, None if the number must rise."""
        roll = self.rng.random()
        if roll < 0.5:
            return None, set(NUMBERS)
        if roll < 0.75 and rising:
            return ["n", "Lt", {"$ref_new": "n"}], None
        allowed = self.numbers()
        return filter_on(self.rng, allowed), allowed

    def make(self):
        """Return (body, record) of one request."""
        rng = self.rng
        body = {"return_affected_ids": True}
        record = {
            "filtered": rng.random() < 0.65,
            "partial": rng.random() < 0.5,
            "deleteIf": set(),
            "patchIf": set(),
            "patchTo": {},
        }
        if record["filtered"]:
            kinds = rng.choice(("d", "p", "p", "dp"))
            if "d" in kinds:
                record["deleteIf"] = self.numbers()
                body["delete_by_filter"] = filter_on(rng, record["deleteIf"])
            if "p" in kinds:
                record["patchIf"], record["patchTo"] = self.numbers(), self.patch()
                filters = filter_on(rng, record["patchIf"])
                body["patch_by_filter"] = {"filters": filters, "patch": record["patchTo"]}
        if record["partial"]:
            body["delete_by_filter_allow_partial"] = body["patch_by_filter_allow_partial"] = True
        share = 0.25 if record["filtered"] else 0.7
        free = rng.sample(IDS, len(IDS))
        parts = {
            kind: [free.pop() for _ in range(rng.randint(1, 2))]
            for kind in ("upserts", "patches", "deletes")
            if rng.random() < share
        }
        if not parts and not record["filtered"]:
            parts["upserts"] = [free.pop()]
        record["upserts"] = {key: self.row() for key in parts.get("upserts", ())}
        record["patches"] = {key: self.patch() for key in parts.get("patches", ())}
        record["deletes"] = set(parts.get("deletes", ()))
        for kind in ("upserts", "patches"):
            if record[kind]:
                rows = [{"id": key} | row for key, row in record[kind].items()]
                body["upsert_rows" if kind == "upserts" else "patch_rows"] = rows
        if record["deletes"]:
            body["deletes"] = sorted(record["deletes"])
        rising = all("n" in patch for patch in record["patches"].values())
        conditions = {
            "upsert_condition": ("upsertIf", self.condition(True)),
            "patch_condition": ("rowPatchIf", self.condition(rising)),
            "delete_condition": ("idDeleteIf", self.condition(False)),
        }
        for name, (field, (condition, allowed)) in conditions.items():
            record[field] = allowed if name == "delete_condition" else pairs(allowed)
            if condition is not None:
                body[name] = condition
        return body, record


def run_round(recorder, name, rng):
    """Let several clients write to a new namespace; return the trace of what happened."""
    store, requests = recorder.store, Requests(rng)
    initial = {key: requests.row() for key in IDS if rng.random() < 0.8} or {0: requests.row()}
    rows = [{"id": key} | row for key, row in initial.items()]
    store.submit(name, {"upsert_rows": rows, "schema": SCHEMA})
    plans = [
        [
            (client * REQUESTS_PER_CLIENT + number, *requests.make(), rng.random() < 0.05)
            for number in range(1, REQUESTS_PER_CLIENT + 1)
        ]
        for client in range(CLIENTS)
    ]
    chosen_turns = rng.random() < 0.6
    impatient = not chosen_turns and rng.random() < 0.2
    turns = Turns(rng, CLIENTS)
    delays = [rng.choice((0, 0, 0.0005, 0.002)) for _ in range(CLIENTS)]
    gate = threading.Barrier(CLIENTS)

    def between():
        if chosen_turns:
            turns.pause()
        else:
            time.sleep(delays[int(threading.current_thread().name)])

    def inside():
        if impatient:
            time.sleep(0.004)

    results, faults = {}, []

    def client(plan):
        try:
            gate.wait()
            for writer, body, _, abort in plan:
                between()
                results[writer] = recorder.submit(writer, body, abort)
        except BaseException as error:
            faults.append(error)
        finally:
            turns.leave()

    recorder.begin(name, between, inside)
    patience = 0.002 if impatient else 60
    with mock.patch.object(store.write_queue, "wait", patience):
        threads = [
            threading.Thread(target=client, args=(plan,), name=str(number))
            for number, plan in enumerate(plans)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    if faults:
        raise faults[0]
    with store.transaction() as db:
        final = recorder.documents(db)
    records = {writer: record for plan in plans for writer, _, record, _ in plan}
    start = {key: (row["n"], row["m"]) for key, row in initial.items()}
    return {"docs": start, "events": weave(recorder.calls, results, records, final)}


def weave(calls, results, records, final):
    """Return one order of all events that keeps the order of the commits and of the clients' calls.

    A read goes behind the commits that it saw, and the events of a request go between its start and
    its answer. An event that cannot keep these rules is put late, where the replay refuses it.
    """
    trace, started = [], set()
    pending = sorted(
        (event[2], event[1] == "commit", event[0], writer, event)
        for writer, (events, _) in results.items()
        for event in events
    )

    def emit(limit):
        for item in list(pending):
            if limit is not None and item > limit:
                break
            if item[3] in started:
                pending.remove(item)
                _, kind, at, details = item[4]
                if not kind.endswith("read"):
                    trace.append({"kind": "enqueue", "w": item[3]})
                    trace.append({"kind": "acquire", "w": item[3]})
                trace.append({"kind": kind, "w": item[3], "at": at} | details)

    for call, writer in calls:
        if call == "start":
            started.add(writer)
            trace.append({"kind": "start", "w": writer, "r": records[writer]})
            continue
        outcome = results[writer][1]
        if own := [item for item in pending if item[3] == writer]:
            emit(own[-1])
        if outcome == "busy":
            trace.append({"kind": "enqueue", "w": writer})
            trace.append({"kind": "give up", "w": writer})
        elif outcome != "refused":
            trace.append({"kind": "acknowledge", "w": writer, "reply": outcome})
    emit(None)
    trace.append({"kind": "end", "docs": final})
    return trace


def literal(value):
    """Return a value in TLA+: sets, tuples, functions of numbers, and records."""
    if isinstance(value, Formula):
        return value
    if isinstance(value, bool):
        return str(value).upper()
    if isinstance(value, (int, str)):
        return json.dumps(value)
    if isinstance(value, set):
        return "{" + ",".join(map(literal, sorted(value))) + "}"
    if isinstance(value, (list, tuple)):
        return "<<" + ",".join(map(literal, value)) + ">>"
    if not value:
        return "<<>>"
    if all(isinstance(key, int) for key in value):
        return "(" + "@@".join(f"{key}:>{literal(item)}" for key, item in value.items()) + ")"
    return "[" + ",".join(f"{key}|->{literal(item)}" for key, item in value.items()) + "]"


def with_documents(event):
    """Return the TLA+ form of an event or a trace; documents are rows in the order of the ids."""
    fields = []
    for key, value in event.items():
        if key == "docs":
            rows = (f"Row({value[i][0]},{value[i][1]})" if i in value else "None" for i in IDS)
            fields.append(f"docs|->Documents(<<{','.join(rows)}>>)")
        elif key == "events":
            fields.append(f"events|-><<{','.join(map(with_documents, value))}>>")
        else:
            fields.append(f"{key}|->{literal(value)}")
    return "[" + ",".join(fields) + "]"


def replay(traces, mode, limit):
    """Let TLC replay the traces; return the number of states, or raise with the refused event."""
    jar = Path(os.environ.get("TLA2TOOLS", "tla2tools.jar")).resolve()
    if not jar.is_file():
        raise SystemExit("Set TLA2TOOLS to the path of tla2tools.jar")
    names = [f"Trace{number}" for number in range(1, len(traces) + 1)]
    definitions = [f"{name} == {with_documents(trace)}" for name, trace in zip(names, traces)]
    module = [
        "---- MODULE FilterWritesTraceData ----",
        "EXTENDS FilterWrites",
        "Documents(rows) == [i \\in Ids |-> rows[i + 1]]",
        *definitions,
        f"Traces == <<{', '.join(names)}>>",
        "====",
    ]
    invariants = INVARIANTS + (["SerialInCommitOrder"] if mode == FILTER_WRITES_LOCKED else [])
    config = [
        "SPECIFICATION TraceSpec",
        "CONSTANTS",
        f"Writers = {literal(set(range(1, CLIENTS * REQUESTS_PER_CLIENT + 1)))}",
        f"Ids = {literal(set(IDS))}",
        f"Numbers = {literal(set(NUMBERS))}",
        f"Limit = {limit}",
        f"Mode = {literal(mode)}",
        "None = None",
        "Requests = {}",
        "InitialDocs = {}",
        "INVARIANTS",
        *invariants,
    ]
    with tempfile.TemporaryDirectory() as work:
        for name in MODULES:
            shutil.copy(SPECIFICATION / name, work)
        Path(work, "FilterWritesTraceData.tla").write_text("\n".join(module) + "\n")
        Path(work, "FilterWritesTrace.cfg").write_text("\n".join(config) + "\n")
        options = ["-noGenerateSpecTE", "-workers", "2", "-metadir", str(Path(work, "states"))]
        command = [os.environ.get("JAVA", "java"), "-XX:+UseParallelGC", "-Xss64m", "-cp", str(jar)]
        done = subprocess.run(
            [*command, "tlc2.TLC", *options, "FilterWritesTrace.tla"],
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
    """Return what TLC refused: the reason, the trace and its event."""
    reason = next((line for line in output.splitlines() if line.startswith("Error:")), "")
    places = [re.findall(rf"^/\\ {name} = (\d+)$", output, re.M) for name in ("trace", "step")]
    if not all(places):
        return output[-4000:]
    trace, step = (int(found[-1]) for found in places)
    events = traces[trace - 1]["events"][:step]
    lines = [f"  {number}: {event}" for number, event in enumerate(events, 1)]
    return "\n".join(
        [f"{reason} Trace {trace}, event {step}:", f"  {traces[trace - 1]['docs']}", *lines]
    )


def counted_candidates(counts):
    """Patch FilterRows so that `counts` tells how often the index named the documents to read."""
    possible_keys, lock = FilterRows._possible_keys, threading.Lock()

    def counted(self, expr):
        keys = possible_keys(self, expr)
        with lock:
            counts["candidates from the index"] += keys is not None
        return keys

    return mock.patch.object(FilterRows, "_possible_keys", counted)


def tally(traces, counts):
    """Count what the traces exercise."""
    kinds = {
        "read": "read phase",
        "refuse read": "refused in the read phase",
        "refuse": "refused under the lock",
        "abort": "rolled back",
        "give up": "gave up waiting",
    }
    ways = {
        "plan": "plan stored unchanged",
        "again": "applied again",
        "locked": "evaluated under the lock",
    }
    for trace in traces:
        found = {}
        for event in trace["events"]:
            kind = event["kind"]
            counts["requests"] += kind == "start"
            if kind in kinds:
                counts[kinds[kind]] += 1
            counts["refused when applied again"] += kind == "refuse" and event["w"] in found
            if kind == "read":
                found[event["w"]] = event
            if kind == "commit":
                counts["commits"] += 1
                counts[ways[event["via"]]] += 1
                counts["partial"] += event["remaining"]
                before = found.get(event["w"], event)
                fewer = (event["del"], event["pat"]) != (before["del"], before["pat"])
                counts["applied again to fewer documents"] += fewer
                counts["patched instead of deleted"] += bool(event["pat"] & before["del"])


def main():
    """Record and replay the traces; return the exit status."""
    seed = os.environ.get("REEF_FILTER_WRITES_SEED", "1")
    total = env_int("REEF_FILTER_WRITES_TRACES", 2000, minimum=1)
    counts, states = Counter(), 0
    for mode, limit, share in GROUPS:
        rng = random.Random(f"{seed}/{mode}/{limit}")
        with (
            tempfile.TemporaryDirectory() as work,
            mock.patch.dict(os.environ, {"REEF_FILTER_WRITES": mode}),
            mock.patch.object(writes, "FILTER_LIMITS", dict.fromkeys(writes.FILTER_LIMITS, limit)),
            counted_candidates(counts),
        ):
            recorder = Recorder(Store(Path(work) / "traces.db"))
            traces = [
                run_round(recorder, f"round-{number}", rng)
                for number in range(max(1, round(total * share)))
            ]
        try:
            states += replay(traces, mode, limit)
        except AssertionError as error:
            print(f"Not a behaviour of FilterWrites.tla ({mode=}, {limit=}, {seed=}): {error}")
            return 1
        tally(traces, counts)
        counts["traces"] += len(traces)
    for name, count in counts.items():
        print(f"{count:7} {name}")
    if total >= 1000 and (missing := [name for name in EXPECTED if not counts[name]]):
        print(f"The traces never reached: {missing}")
        return 1
    print(f"TLC replayed {counts['traces']} traces of the store in {states} states")
    return 0


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        sys.exit(main())
