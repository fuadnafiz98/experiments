"""Compare tla/WorkerBuilder.tla with the background worker and the index builder.

`successors`, a transcription of the specification, is first checked against every state and
transition that TLC exports for small constants. Then real stores with real background threads run
random histories, in which this program decides which thread may make the next write transaction.
Every transaction has to be a step of the transcription.

REEF_WORKER_BUILDER_SEED and REEF_WORKER_BUILDER_TRACES set the seed and the number of traces.
TLA2TOOLS is the path of tla2tools.jar and JAVA the command that runs it. REEF_WORKER_BUILDER_TLC=0
leaves out the check against TLC.
"""

import json
import logging
import os
import random
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from contextlib import closing, contextmanager
from itertools import combinations, product
from pathlib import Path
from typing import NamedTuple
from unittest import mock

from reef import builder, index, index_meta, maintenance, worker
from reef.config import index_settings
from reef.models import search
from reef.source import IndexedSource
from reef.store import Store

ROOT = Path(__file__).parents[1]
SPECIFICATION = "WorkerBuilder"
NAME = "ns"
WAIT = 30
JUNK = 99
WRONG = -1
EVERY_EVENT = ("foreign", "disabled", "restart", "quiet")


class One(NamedTuple):
    """The record of a set of entries: `sets` in the specification."""

    state: str = "free"
    config: int = 0
    cursor: int = 0


class Db(NamedTuple):
    """The variable `db`; documents and rows are tuples in the order of the keys."""

    docs: tuple
    want: int
    meta: str
    stale: bool
    cursor: int
    sets: tuple
    rows: tuple


class State(NamedTuple):
    """The variables of the specification."""

    db: Db
    up: bool = True
    waiting: bool = False
    running: bool = False
    failures: int = 0
    owed: bool = False
    old: frozenset = frozenset()
    backfill: str = "off"
    quiet: bool = False


class Constants(NamedTuple):
    """The constants of the specification."""

    keys: int
    values: tuple
    blank: int
    options: int
    slots: int
    few: int
    kind: str
    events: tuple = ("foreign", "disabled", "restart")
    attempts: int = 3
    faults: int = 0


def subsets(items):
    """Return every subset of a collection, as sets."""
    items = tuple(items)
    return [set(some) for size in range(len(items) + 1) for some in combinations(items, size)]


def replaced(values, position, value):
    """Return a tuple with another value at one position."""
    return (*values[:position], value, *values[position + 1 :])


class Model:
    """The operators and actions of the specification, by their names there."""

    def __init__(self, constants):
        self.c = constants
        self.empty = (0,) * constants.keys
        self.junk = (JUNK,) * constants.keys
        self.no_sets = (One(),) * (constants.slots + 1)
        self.no_rows = (self.empty,) * (constants.slots + 1)

    def documents(self):
        """Return every value of `docs`."""
        return product((0, *self.c.values), repeat=self.c.keys)

    def entry(self, config, value):
        return 0 if 0 in (config, value) or value == self.c.blank else 10 * config + value

    def index(self, docs, config):
        return tuple(self.entry(config, value) for value in docs)

    def spoiled(self, row):
        return row if row == self.empty else self.junk

    def only(self, docs, config):
        return (self.index(docs, config), *self.no_rows[1:])

    def settle(self, rows, sets):
        return tuple(
            self.spoiled(row)
            if one.state == "leaving" or one.state == "building" and not one.cursor
            else row
            for row, one in zip(rows, sets, strict=True)
        )

    def small(self, docs):
        return sum(value != 0 for value in docs) <= self.c.few

    @staticmethod
    def within(state, sets):
        return [slot for slot, one in enumerate(sets) if one.state == state]

    @staticmethod
    def valid(db):
        return db.meta == "ok" and not db.stale

    def unfinished(self, db):
        return any(one.state in ("building", "leaving") for one in db.sets)

    def view(self, db):
        """Return (slot, config) of the entries that a reader uses, or None."""
        if not db.want or not self.valid(db):
            return None
        if serving := self.within("serving", db.sets):
            return serving[0], db.sets[serving[0]].config
        return None if self.within("building", db.sets) else (0, db.want)

    def rebuilt(self, db):
        return db._replace(
            meta="ok", stale=False, cursor=0, sets=self.no_sets, rows=self.only(db.docs, db.want)
        )

    def restarted(self, db):
        rows = tuple(map(self.spoiled, db.rows))
        return db._replace(meta="building", stale=False, cursor=0, sets=self.no_sets, rows=rows)

    def changed_sets(self, db, option):
        """Return the sets after a change of the options, or None if no slot is left."""
        if self.c.kind == "filters":
            return (One("building", option) if option else One("leaving"),)
        building = self.within("building", db.sets)
        serving = {slot: db.sets[slot].config for slot in self.within("serving", db.sets)}
        if not serving and not building and db.want:
            serving = {0: db.want}
        left = list(db.sets)
        for slot in building:
            left[slot] = One("leaving")
        if not option:
            for slot in serving:
                left[slot] = One("leaving")
            return tuple(left)
        if option in serving.values():
            if 0 in serving:
                left[0] = One()
            return tuple(left)
        used = {slot for slot, one in enumerate(db.sets) if one.state != "free"} | serving.keys()
        free = [slot for slot in range(len(left)) if slot not in used]
        if not free:
            return None
        for slot, config in serving.items():
            left[slot] = One("serving", config)
        left[free[0]] = One("building", option)
        return tuple(left)

    def followed(self, db, docs):
        view = self.view(db)
        rows = []
        for slot, (one, row) in enumerate(zip(db.sets, db.rows, strict=True)):
            if view is not None and view[0] == slot:
                config, last = view[1], self.c.keys
            else:
                config, last = one.config, one.cursor if one.state == "building" else 0
            rows.append(self.touched(db, docs, row, config, last))
        return tuple(rows)

    def touched(self, db, docs, row, config, last):
        """Return a row in which the entries of the changed documents up to the key `last` are right."""
        return tuple(
            self.entry(config, docs[at]) if docs[at] != db.docs[at] and at < last else row[at]
            for at in range(self.c.keys)
        )

    def written(self, db, docs, option):
        new = db._replace(docs=docs, want=option)
        if db.meta == "none":
            return {new}
        if db.meta == "building":
            if db.stale or option != db.want:
                return {self.restarted(new)}
            row = self.touched(db, docs, db.rows[0], option, db.cursor)
            return {new._replace(rows=replaced(db.rows, 0, row))}
        if db.stale or option != db.want and self.small(docs):
            return {self.rebuilt(new)}
        new = new._replace(rows=self.followed(db, docs))
        if option != db.want:
            sets = self.changed_sets(db, option)
            if sets is None:
                return set()
            new = new._replace(sets=sets, rows=self.settle(new.rows, sets))
        return self.emptied(new, [slot for slot, row in enumerate(new.rows) if row == self.junk])

    def emptied(self, db, slots):
        """Return the states in which any of these slots lost its rows."""
        return {
            db._replace(rows=tuple(self.empty if at in gone else row for at, row in enumerate(db.rows)))
            for gone in subsets(slots)
        }

    def rest(self, db, cursor):
        return [at + 1 for at, value in enumerate(db.docs) if value and at >= cursor]

    def extended(self, row, db, config, cursor, last):
        found = list(row)
        for at in range(cursor, last):
            if added := self.entry(config, db.docs[at]):
                found[at] = JUNK if row[at] else added
        return tuple(found)

    def leaving_step(self, db):
        found = set()
        for slot in self.within("leaving", db.sets):
            if db.rows[slot] == self.empty:
                found.add(db._replace(sets=replaced(db.sets, slot, One())))
            else:
                found |= {db, db._replace(rows=replaced(db.rows, slot, self.empty))}
        return found or {db}

    def served(self, db, slot):
        sets = [One("leaving") if one.state == "serving" else one for one in db.sets]
        sets[slot] = One("serving", db.sets[slot].config) if slot else One()
        return db._replace(sets=tuple(sets), rows=self.settle(db.rows, sets))

    def building_step(self, db, slot):
        one = db.sets[slot]
        if not one.cursor and db.rows[slot] != self.empty:
            return {db, db._replace(rows=replaced(db.rows, slot, self.empty))}

        def reached(last):
            row = self.extended(db.rows[slot], db, one.config, one.cursor, last)
            return db._replace(rows=replaced(db.rows, slot, row))

        found = {self.served(reached(self.c.keys), slot)}
        for key in self.rest(db, one.cursor):
            sets = replaced(db.sets, slot, one._replace(cursor=key))
            found.add(reached(key)._replace(sets=sets))
        return found

    def sets_steps(self, db):
        building = self.within("building", db.sets)
        found = self.leaving_step(db)
        if not building:
            return found
        return set().union(*(self.building_step(one, building[0]) for one in found))

    def build_steps(self, db):
        if db.stale or db.meta != "building":
            db = self.restarted(db)
        dirty = [slot for slot, row in enumerate(db.rows) if row != self.empty]
        if not db.cursor and dirty:
            return self.emptied(db, dirty)

        def reached(last):
            row = self.extended(db.rows[0], db, db.want, db.cursor, last)
            return db._replace(rows=replaced(db.rows, 0, row))

        found = {reached(self.c.keys)._replace(meta="ok", cursor=0)} | ({db} if not db.cursor else set())
        return found | {reached(key)._replace(cursor=key) for key in self.rest(db, db.cursor)}

    def initial(self):
        """Yield the initial states."""
        for docs, option in product(self.documents(), range(self.c.options + 1)):
            yield State(Db(docs, option, "ok", False, 0, self.no_sets, self.only(docs, option)))

    def write(self, state, docs, option):
        """Yield the states after one write that leaves these documents and options."""
        if not state.up or state.quiet:
            return
        for db in self.written(state.db, docs, option):
            owed = state.owed or self.valid(db) and self.unfinished(db)
            yield state._replace(db=db, owed=owed)

    def foreign(self, state, docs):
        """Yield the states after a write by a release that does not maintain the index."""
        if state.up or state.quiet or state.db.meta == "none" or docs == state.db.docs:
            return
        rows = tuple(map(self.spoiled, state.db.rows))
        yield state._replace(db=state.db._replace(docs=docs, stale=True, cursor=0, rows=rows))

    def disabled(self, state, docs, option):
        """Yield the states after a write by a server without an index."""
        if not state.up and not state.quiet:
            yield state._replace(db=Db(docs, option, "none", False, 0, self.no_sets, self.no_rows))

    def act(self, action, state):
        """Return the states after an action without parameters."""
        return getattr(self, "_" + action)(state) if state.up else ()

    def _submit(self, state):
        if state.owed:
            yield state._replace(owed=False, waiting=True)

    def _take(self, state):
        if state.waiting and not state.running:
            yield state._replace(waiting=False, running=True)

    def _has_work(self, db):
        return self.valid(db) and self.unfinished(db)

    def _job_step(self, state):
        if state.running and self._has_work(state.db):
            for db in self.sets_steps(state.db):
                yield state._replace(db=db)
                yield state._replace(db=db, running=False, waiting=True, failures=0)

    def _job_done(self, state):
        if state.running and not self._has_work(state.db):
            yield state._replace(running=False, failures=0)

    def _busy(self, state):
        if state.running:
            yield state._replace(running=False, waiting=True)

    def failed(self, state):
        """Yield the state after a job failed with an error that is not about a lock."""
        if state.failures < self.c.faults:
            if state.failures + 1 < self.c.attempts:
                yield state._replace(failures=state.failures + 1, waiting=True)
            else:
                yield state._replace(failures=0)

    def _fail(self, state):
        if state.running:
            yield from self.failed(state._replace(running=False))

    def _backfill_check(self, state):
        if state.backfill != "check":
            return
        if self.valid(state.db):
            owed = state.owed or self.unfinished(state.db)
            yield state._replace(backfill="off", owed=owed)
        elif self.small(state.db.docs):
            yield state._replace(backfill="off", db=self.rebuilt(state.db))
        else:
            yield state._replace(backfill="build")

    def _backfill_step(self, state):
        if state.backfill != "build":
            return
        for db in {state.db} if self.valid(state.db) else self.build_steps(state.db):
            yield state._replace(db=db, backfill="off" if db.meta == "ok" else "build")

    def _old_job(self, state):
        if "job" not in state.old:
            return
        steps = self.sets_steps(state.db) if self._has_work(state.db) else set()
        for db in {state.db} | steps:
            yield state._replace(db=db, old=state.old - {"job"}, waiting=True, failures=0)
        yield from self.failed(state._replace(old=state.old - {"job"}))

    def _old_check(self, state):
        if "check" not in state.old:
            return
        state = state._replace(old=state.old - {"check"})
        yield state
        if self._has_work(state.db):
            yield state._replace(owed=True)
        if not self.valid(state.db) and self.small(state.db.docs):
            yield state._replace(db=self.rebuilt(state.db))

    def _old_build(self, state):
        if "build" not in state.old:
            return
        steps = set() if self.valid(state.db) else self.build_steps(state.db)
        for db in {state.db} | steps:
            yield state._replace(db=db, old=state.old - {"build"})

    def _restart(self, state):
        if state.quiet or "restart" not in self.c.events:
            return
        kinds = ({"job"} if state.running else set()) | {state.backfill} - {"off"}
        for left in subsets(kinds):
            yield state._replace(old=state.old | left, running=False, backfill="check")

    def _crash(self, state):
        if not state.quiet:
            yield State(state.db, up=False)

    def successors(self, state):
        """Return every state that Next allows after a state."""
        found = set()
        for action in ACTIONS:
            found.update(self.act(action, state))
        for docs in self.documents():
            if not state.up and "foreign" in self.c.events:
                found.update(self.foreign(state, docs))
            for option in range(self.c.options + 1):
                found.update(self.write(state, docs, option))
                if "disabled" in self.c.events:
                    found.update(self.disabled(state, docs, option))
        if not state.up:
            found.add(state._replace(up=True, backfill="check"))
        if "quiet" in self.c.events:
            found.add(state._replace(quiet=True))
        return found


ACTIONS = (
    "submit",
    "take",
    "job_step",
    "job_done",
    "busy",
    "fail",
    "backfill_check",
    "backfill_step",
    "old_job",
    "old_check",
    "old_build",
    "restart",
    "crash",
)
TOKEN = re.compile(r'<<|>>|\|->|:>|@@|[\[\](){},]|"[^"]*"|\w+|-\d+')


def parse(text):
    """Return a value as TLC prints it; a function from 1 is a tuple, any other a dict."""
    tokens = TOKEN.findall(text)
    tokens.reverse()

    def several(end):
        found = []
        while tokens[-1] != end:
            found.append(value())
            if tokens[-1] == ",":
                tokens.pop()
        tokens.pop()
        return found

    def value():
        token = tokens.pop()
        if token == "<<":
            return tuple(several(">>"))
        if token == "{":
            return frozenset(several("}"))
        if token == "(":
            return function()
        if token == "[":
            return record()
        if token[0] == '"':
            return token[1:-1]
        return {"TRUE": True, "FALSE": False}[token] if token in ("TRUE", "FALSE") else int(token)

    def function():
        found = {}
        while True:
            key = value()
            tokens.pop()
            found[key] = value()
            if tokens.pop() == ")":
                return found

    def record():
        found = {}
        while True:
            key = tokens.pop()
            tokens.pop()
            found[key] = value()
            if tokens.pop() == "]":
                return found

    return value()


def state_of(label):
    """Return the State in the label of a node that TLC exported."""
    text = label.replace("\\n", "\n").replace('\\"', '"').replace("\\\\", "\\")
    found = {
        name: parse(value)
        for name, value in re.findall(r"/\\ (\w+) = (.*?)(?=\n/\\ |\Z)", text, re.DOTALL)
    }
    db = found.pop("db")
    slots = range(len(db["sets"]))
    sets = tuple(One(**db["sets"][slot]) for slot in slots)
    rows = tuple(db["rows"][slot] for slot in slots)
    return State(db=Db(**{**db, "sets": sets, "rows": rows}), **found)


def configuration(constants):
    """Return the text of a TLC configuration without properties."""

    def shown(items):
        return "{" + ", ".join(json.dumps(item) for item in items) + "}"

    c = constants
    lines = (
        "SPECIFICATION Safe",
        "CONSTANTS",
        f"MaxKey = {c.keys}",
        f"Values = {shown(c.values)}",
        f"Blank = {c.blank}",
        f"MaxOption = {c.options}",
        f"MaxSlot = {c.slots}",
        f"Few = {c.few}",
        f'Kind = "{c.kind}"',
        f"Events = {shown(c.events)}",
        f"Attempts = {c.attempts}",
        f"Faults = {c.faults}",
        "CHECK_DEADLOCK FALSE",
    )
    return "\n".join(lines) + "\n"


def exported(constants, directory):
    """Return (states, transitions) that TLC reaches."""
    jar = Path(os.environ.get("TLA2TOOLS", "tla2tools.jar")).resolve()
    if not jar.is_file():
        raise SystemExit("Set TLA2TOOLS to the path of tla2tools.jar")
    shutil.copy(ROOT / "tla" / f"{SPECIFICATION}.tla", directory)
    (directory / "export.cfg").write_text(configuration(constants))
    command = [os.environ.get("JAVA", "java"), "-XX:+UseParallelGC", "-cp", str(jar), "tlc2.TLC"]
    command += ["-workers", "1", "-config", "export.cfg", "-dump", "dot", "graph", SPECIFICATION]
    result = subprocess.run(command, cwd=directory, text=True, capture_output=True)
    if result.returncode:
        raise SystemExit(f"TLC failed:\n{result.stdout[-3000:]}")
    nodes, edges = {}, set()
    with open(directory / "graph.dot") as graph:
        for line in graph:
            if edge := re.match(r"(-?\d+) -> (-?\d+)", line):
                edges.add(edge.groups())
            elif node := re.match(r'(-?\d+) \[label="(.*?)"(,style = filled)?\];?$', line.strip()):
                nodes[node[1]] = state_of(node[2])
    return set(nodes.values()), {(nodes[a], nodes[b]) for a, b in edges}


def check_transcription(constants):
    """Return problems with the transcription for some constants, and how much was compared."""
    with tempfile.TemporaryDirectory() as directory:
        states, transitions = exported(constants, Path(directory))
    model = Model(constants)
    reached = set(model.initial())
    pending, steps = list(reached), set()
    while pending:
        state = pending.pop()
        for after in model.successors(state):
            if after != state:
                steps.add((state, after))
            if after not in reached:
                reached.add(after)
                pending.append(after)
    transitions = {(before, after) for before, after in transitions if before != after}
    problems = [
        f"{len(found)} {label}, e.g. {min(found, key=repr)}"
        for label, found in (
            ("states only in TLC", states - reached),
            ("states only in the transcription", reached - states),
            ("transitions only in TLC", transitions - steps),
            ("transitions only in the transcription", steps - transitions),
        )
        if found
    ]
    return problems, len(states), len(transitions)


class Mismatch(Exception):
    """The real code did something that the specification does not allow."""


class Crashed(BaseException):
    """The simulated end of the process."""


TEXTS = {1: "Reefs reef", 2: "Running run Reefs"}
OPTIONS = {
    0: False,
    1: True,
    2: {"stemming": True},
    3: {"case_sensitive": True},
}
WORDS = {
    (1, 1): {"reefs": 1, "reef": 1},
    (1, 2): {"running": 1, "run": 1, "reefs": 1},
    (2, 1): {"reef": 2},
    (2, 2): {"run": 2, "reef": 1},
    (3, 1): {"Reefs": 1, "reef": 1},
    (3, 2): {"Running": 1, "run": 1, "Reefs": 1},
}
QUERIES = {
    "reef": {1: (1,), 2: (1, 2), 3: (1,)},
    "reefs": {1: (1, 2), 2: (1, 2), 3: ()},
    "Running": {1: (2,), 2: (2,), 3: (2,)},
    "running": {1: (2,), 2: (2,), 3: ()},
}
BY_ID = ["id", "asc"]
NUMBERS = {1: 7, 2: 3000}
BLANK = 3
TEXT_TABLES = ("postings", "text_lengths", "text_totals")
FILTER_TABLES = ("attrs", "ordered")


class Kind:
    """How documents, options and entries of one kind of set look in the database."""

    def __init__(self, kind):
        self.text = kind == "text"
        self.field = "body" if self.text else "n"
        self.values = TEXTS if self.text else NUMBERS
        self.tables = TEXT_TABLES if self.text else FILTER_TABLES
        self.set_kind = index_meta.TEXT if self.text else index_meta.FILTERS

    def schema(self, option):
        """Return the schema of a write that asks for an option."""
        if self.text:
            return {"body": {"type": "string", "full_text_search": OPTIONS[option]}}
        return {"n": {"type": "int", "filterable": bool(option)}}

    def option(self, spec):
        """Return the option that a stored schema asks for."""
        if not self.text:
            return int(not isinstance(spec, dict) or spec.get("filterable") is not False)
        config = spec.get("full_text_search") if isinstance(spec, dict) else None
        return next(number for number, one in OPTIONS.items() if one == (config or False))

    def row(self, key, value):
        """Return a document."""
        return {"id": key} | ({} if value == BLANK else {self.field: self.values[value]})

    def value(self, row):
        """Return the number of the value of a stored document."""
        found = row.get(self.field)
        return BLANK if found is None else next(n for n, one in self.values.items() if one == found)

    def entries(self, db, stored, keys):
        """Return {key: entry} of the rows under one stored name; WRONG where they fit no entry."""
        if self.text:
            return self._words(db, stored, keys)
        found = {}
        wanted = {n: json.dumps(value) for n, value in self.values.items()}
        posted, sorted_ = Counter(), Counter()
        for key, value in db.execute("SELECT key,value FROM attrs WHERE field=?", (stored,)):
            posted[int(key), value] += 1
        for key, value in db.execute("SELECT key,value FROM ordered WHERE field=?", (stored,)):
            sorted_[int(key), json.dumps(value)] += 1
        for key, value in posted.keys() | sorted_.keys():
            number = next((n for n, one in wanted.items() if one == value), None)
            right = number and posted[key, value] == sorted_[key, value] == 1 and key not in found
            found[key] = 10 + number if right else WRONG
        return found

    def _words(self, db, stored, keys):
        words, lengths, found = {}, {}, {}
        query = "SELECT key,term,tf,len FROM postings WHERE field=?"
        for key, term, frequency, length in db.execute(query, (stored,)):
            words.setdefault(int(key), {})[term] = frequency
            lengths.setdefault(int(key), set()).add(length)
        measured = dict(db.execute("SELECT key,len FROM text_lengths WHERE field=?", (stored,)))
        measured = {int(key): length for key, length in measured.items()}
        for key in words.keys() | measured.keys():
            total = sum(words.get(key, {}).values())
            pair = next((pair for pair, one in WORDS.items() if one == words.get(key)), None)
            right = pair and lengths[key] == {total} and measured.get(key) == total
            found[key] = 10 * pair[0] + pair[1] if right else WRONG
        [total] = db.execute("SELECT coalesce(sum(len),0) FROM text_totals WHERE field=?", (stored,))
        return found if total[0] == sum(measured.values()) else dict.fromkeys(keys, WRONG)


def slot_of(kind, stored):
    """Return the number of a stored name: the attribute is 0, `$n:attribute` is n."""
    if stored == kind.field:
        return 0
    found = re.fullmatch(rf"\$(\d+):{kind.field}", stored)
    if found is None:
        raise Mismatch(f"unknown stored name {stored}")
    return int(found[1])


def stored_name(kind, slot):
    """Return the value of the column `field` in the rows of a slot."""
    return f"${slot}:{kind.field}" if slot else kind.field


def observe(db, kind, constants, model):
    """Return the value of the variable `db` that a database stands for."""
    docs = [0] * constants.keys
    query = "SELECT key,body FROM docs JOIN payloads USING(pid) WHERE name=?"
    for key, body in db.execute(query, (NAME,)):
        docs[int(key) - 1] = kind.value(json.loads(body))
    [schema] = db.execute("SELECT schema_json FROM namespaces WHERE name=?", (NAME,)).fetchone()
    want = kind.option(json.loads(schema)[kind.field])
    row = db.execute("SELECT version,docs,signature,changes FROM index_meta").fetchone()
    builds = db.execute("SELECT kind,cursor,docs,changes,target FROM index_builds").fetchall()
    sets, meta, stale, cursor = list(model.no_sets), "none", False, 0
    for one in index_meta.field_sets(db, NAME):
        if one.kind != kind.set_kind:
            raise Mismatch(f"a set of another kind: {one}")
        building = one.state == index_meta.BUILDING_SET
        config = kind.option({"full_text_search": one.config}) if kind.text else int(building)
        sets[slot_of(kind, one.stored)] = One(
            one.state, 0 if one.state == index_meta.LEAVING else config, int(one.cursor or 0)
        )
    if row is not None:
        version, counted, signature, changes = row
        meta = {index_meta.FORMAT: "ok", index_meta.BUILDING: "building"}[version]
        stale = changes != 0 or any(build[3] for build in builds)
        effective = index_meta.effective(json.loads(schema), index_meta.field_sets(db, NAME))
        unread = meta == "building" and builds and builds[0][1] is None
        if signature != index_meta.signature(effective, None) and not unread:
            raise Mismatch("the signature is not that of the effective schema")
        if (meta == "building") != (len(builds) == 1):
            raise Mismatch(f"{len(builds)} builds of an index in state {meta}")
        present = sum(value != 0 for value in docs)
        if meta == "ok" and not stale and counted != present:
            raise Mismatch(f"index_meta counts {counted} of {present} documents")
        if meta == "building" and not stale:
            cursor = int(builds[0][1] or 0)
            passed = sum(value != 0 for value in docs[:cursor])
            if builds[0][2] != passed:
                raise Mismatch(f"the build counts {builds[0][2]} of {passed} documents")
    names = {
        name for table in kind.tables for [name] in db.execute(f"SELECT DISTINCT field FROM {table}")
    }
    occupied = {slot_of(kind, name) for name in names if name in others(kind, names)}
    rows = []
    for slot, one in enumerate(sets):
        dead = one.state == index_meta.LEAVING or one.state == index_meta.BUILDING_SET and not one.cursor
        if slot not in occupied:
            rows.append(model.empty)
        elif dead or stale or meta == "building" and not cursor:
            rows.append(model.junk)
        else:
            found = kind.entries(db, stored_name(kind, slot), range(1, constants.keys + 1))
            rows.append(tuple(found.get(key, 0) for key in range(1, constants.keys + 1)))
    return Db(tuple(docs), want, meta, stale, cursor, tuple(sets), tuple(rows))


def others(kind, names):
    """Return the stored names of the attribute under test; the ID has entries of its own."""
    return {name for name in names if name != "id"}


PHASES = {"run_sets": "job", "run": "build", "_backfill_one": "check"}


def phase():
    """Return what the calling background thread is doing: a kind in `old`, or "other"."""
    frame = sys._getframe(1)
    while frame is not None:
        found = PHASES.get(frame.f_code.co_name)
        if found and frame.f_globals["__name__"] in ("reef.builder", "reef.index"):
            return found
        frame = frame.f_back
    return "other"


class Stepped(Store):
    """A store whose background threads wait for permission before each write transaction.

    `crash` is None, "inside" for a crash before the commit, or "after" for one between the commit
    and what follows it. The files are copied at that moment, and the thread ends. It is "fault" for
    an error at the end of the transaction, after which the thread goes on.
    """

    def __init__(self, path):
        self.arrived = {}
        self.main = threading.current_thread()
        self.gate = threading.Condition()
        self.permitted = None
        self.crash = self.copied = None
        self.instructions = 0
        self.dead = False
        super().__init__(path)

    @contextmanager
    def transaction(self, write=False):
        thread = threading.current_thread()
        if write and thread is not self.main:
            with self.gate:
                self.arrived[thread] = phase()
                self.gate.notify_all()
                self.gate.wait_for(lambda: self.dead or self.permitted is thread)
                if self.dead:
                    raise Crashed
                self.permitted = None
                del self.arrived[thread]
        with super().transaction(write) as db:
            if write and self.crash == "inside":
                db.set_progress_handler(self._interrupted, self.instructions)
            yield db
            if write and self.crash == "inside":
                self._copy()
                raise Crashed
            if write and self.crash == "fault":
                self.crash = None
                raise OSError("a planted fault")

    def _interrupted(self):
        if self.copied is None:
            self._copy()
        return 0

    def _copy(self):
        if self.copied is None:
            self.copied = self.path.with_name(f"{self.path.stem}+.db")
            for suffix in ("", "-wal"):
                if (source := Path(f"{self.path}{suffix}")).exists():
                    shutil.copy(source, f"{self.copied}{suffix}")

    def checkpoint_wal(self):
        """Crash here if asked, because this is the first thing after a commit."""
        if self.crash == "after":
            self._copy()
            raise Crashed
        super().checkpoint_wal()

    def end(self):
        """Copy the files unless a crash has, and end every waiting thread; return the copy."""
        self._copy()
        with self.gate:
            self.dead = True
            self.gate.notify_all()
        return self.copied


class Rig:
    """One namespace in a real store with its background threads, beside a state of the model."""

    def __init__(self, directory, rng, kind):
        self.rng, self.kind = rng, Kind(kind)
        few = rng.choice((1, 2))
        options, slots = (3, 11) if kind == "text" else (1, 0)
        self.c = Constants(6, (1, 2, BLANK), BLANK, options, slots, few, kind, faults=2)
        self.model = Model(self.c)
        work = rng.choice((0, 0, 1000))
        self.patches = [
            mock.patch.multiple(
                builder,
                GROUP_ROWS=few,
                CLEAR_ROWS=rng.choice((1, 3, 500)),
                FIRST_WORK_MS=work,
                MIN_WORK_MS=work,
                MAX_WORK_MS=work,
            ),
            mock.patch.object(worker, "TURN_SECONDS", rng.choice((0, 1000))),
            mock.patch.object(worker, "RETRY_SECONDS", 0),
            mock.patch.dict(worker.ATTEMPTS, {builder.BUILD: self.c.attempts}),
            mock.patch.object(index_settings, "drain_pause", 0),
        ]
        self.path = Path(directory) / "x.db"
        self.counts, self.history, self.readers = Counter(), [], []
        self.store = self.startup = None
        self.old_threads = set()

    def open(self):
        """Open the database as a new process does, without its background work."""
        self.store = Stepped(self.path)
        self.startup = maintenance.Startup(self.store)

    def first_write(self):
        """Create the namespace; the model starts from what is stored then."""
        rng = self.rng
        docs = tuple(rng.choice((0, 1, 2, BLANK)) for _ in range(self.c.keys))
        docs = docs if any(docs) else (1, *docs[1:])
        option = rng.randint(0, self.c.options)
        self.open()
        rows = [self.kind.row(key, value) for key, value in enumerate(docs, 1) if value]
        body = {"schema": {"id": "uint", **self.kind.schema(option)}, "upsert_rows": rows}
        with self.store.transaction(write=True) as db:
            self.store.write(db, NAME, body)
        rows = self.model.only(docs, option)
        self.state = State(Db(docs, option, "ok", False, 0, self.model.no_sets, rows), up=False)
        self.compare("create", {self.state})

    def threads(self):
        """Return (current worker thread, current startup thread)."""
        return self.startup.worker._thread, self.startup._thread

    def settle(self):
        """Wait until every background thread waits for permission, for a job, or has ended."""
        limit = time.monotonic() + WAIT
        while not self._settled():
            if time.monotonic() > limit:
                raise Mismatch("the background threads do not settle")
            time.sleep(0.0002)

    def _settled(self):
        jobs = self.startup.worker
        current, starting = self.threads()
        with self.store.gate:
            arrived = dict(self.store.arrived)
            if self.store.permitted is not None:
                return False
        for thread in (starting, *self.old_threads):
            if thread is not None and thread.is_alive() and thread not in arrived:
                return False
        if current is None or current in arrived:
            return True
        with jobs._changed:
            others = sum(thread.name == current.name for thread in self.old_threads & arrived.keys())
            return not jobs._waiting and len(jobs._running) == others

    def observed(self):
        """Return the State that the store and its threads stand for."""
        with closing(sqlite3.connect(self.path)) as db:
            found = observe(db, self.kind, self.c, self.model)
        if not self.state.up:
            return self.state._replace(db=found)
        current, starting = self.threads()
        arrived = self.store.arrived
        old = frozenset(arrived[t] for t in self.old_threads if t in arrived) - {"other"}
        backfill = arrived.get(starting, "off")
        waiting = (builder.BUILD, NAME) in self.startup.worker._waiting
        running = arrived.get(current) == "job"
        failures = self.startup.worker._failures.get((builder.BUILD, NAME), 0)
        return State(found, True, waiting, running, failures, False, old, backfill)

    def compare(self, action, allowed):
        """Check that the observed state is one of the allowed ones, or follows from one of them."""
        seen = self.observed()
        reached = pending = set(allowed)
        while pending:
            pending = {
                after
                for one in pending
                for quiet in ("submit", "take")
                for after in self.model.act(quiet, one)
            } - reached
            reached |= pending
        self.history.append((action, seen))
        self.counts[action] += 1
        self.counts["compared"] += 1
        if seen not in reached:
            nearest = sorted(reached, key=lambda one: distance(one, seen))[:2]
            raise Mismatch(
                f"{action} led to\n  {seen}\nallowed are {len(reached)} states, e.g.\n  {nearest}"
            )
        self._count(seen.db)
        self.state = seen

    def _count(self, db):
        before, after = self.model.view(self.state.db), self.model.view(db)
        if after is not None and after != before:
            self.counts["publications"] += 1
        if self.model.valid(db):
            with self.store_transaction() as reading:
                if problems := index.verify(self.store, reading, NAME):
                    raise Mismatch(f"index.verify reports {problems}")

    @contextmanager
    def store_transaction(self):
        """Open a read transaction of the store."""
        with self.store.transaction() as db:
            yield db

    def write_body(self):
        """Return (body, documents and option after it) of a random write."""
        rng, docs = self.rng, list(self.state.db.docs)
        option = self.state.db.want
        body = {}
        used = max(
            (slot for slot, one in enumerate(self.state.db.sets) if one.state != "free"), default=0
        )
        if rng.random() < 0.35 and used < self.c.slots:
            option = rng.randint(0, self.c.options)
            body["schema"] = self.kind.schema(option)
        elif rng.random() < 0.35 and self.c.kind == "filters":
            option = rng.randint(0, self.c.options)
            body["schema"] = self.kind.schema(option)
        keys = rng.sample(range(1, self.c.keys + 1), rng.choice((0, 1, 1, 2, self.c.keys)))
        rows, patches, deletes = [], [], []
        for key in keys:
            choice = rng.random()
            if choice < 0.25:
                deletes.append(key)
                docs[key - 1] = 0
            elif choice < 0.5 and docs[key - 1]:
                value = rng.choice((1, 2, BLANK))
                patches.append({"id": key, self.kind.field: self.kind.values.get(value)})
                docs[key - 1] = value
            else:
                value = rng.choice((1, 2, BLANK))
                rows.append(self.kind.row(key, value))
                docs[key - 1] = value
        for name, items in (("deletes", deletes), ("upsert_rows", rows), ("patch_rows", patches)):
            if items:
                body[name] = items
        if not body:
            body["upsert_rows"] = [self.kind.row(1, 1)]
            docs[0] = 1
        return body, tuple(docs), option

    def write(self, crash=None):
        """Make one write in the thread of a client."""
        body, docs, option = self.write_body()
        allowed = set(self.model.write(self.state, docs, option))
        self._crash_at(crash)
        try:
            with self.store.transaction(write=True) as db:
                self.store.write(db, NAME, body)
        except Crashed:
            self._crashed("write", allowed, crash)
            return
        if crash:
            raise Mismatch("the planned crash did not happen")
        self.settle()
        self.compare("write with options" if option != self.state.db.want else "write", allowed)

    def _crash_at(self, crash):
        self.store.instructions = self.rng.choice((1, 20, 100, 400, 2000))
        self.store.crash = crash

    def _crashed(self, action, allowed, crash):
        """Open what a crash left; without the commit, that is the state before the action."""
        before = {self.state} if crash == "inside" else allowed
        self._die(f"crash {crash} {action}", before)

    def _die(self, action, before):
        self.readers.clear()
        threads = {*self.threads(), *self.old_threads} - {None}
        self.path = self.store.end()
        self.startup._stop.set()
        self.startup.worker.cancel()
        for thread in threads:
            thread.join(WAIT)
        self.old_threads = set()
        allowed = {after for one in before for after in self.model.act("crash", one)}
        self.state = State(self.state.db, up=False)
        self.store = Stepped(self.path)
        self.compare(action, allowed)

    def step(self, thread, crash=None):
        """Let one background thread make its transaction and go on to the next."""
        what = self.store.arrived[thread]
        current, starting = self.threads()
        old = thread in self.old_threads
        names = {
            "job": ("job_step", "job_done"),
            "check": ("backfill_check",),
            "build": ("backfill_step",),
        }
        actions = (f"old_{what}",) if old else names[what]
        fault = crash is None and what == "job" and self.state.failures < self.c.faults
        fault = fault and self.rng.random() < 0.1
        if fault:
            crash = "fault"
            before = self.state._replace(old=self.state.old - {"job"}) if old else self.state
            allowed = set(self.model.failed(before) if old else self.model.act("fail", before))
        else:
            allowed = {after for one in actions for after in self.model.act(one, self.state)}
        self._crash_at(crash)
        with self.store.gate:
            self.store.permitted = thread
            self.store.gate.notify_all()
        action = ("failed " if fault else "") + (f"old {what}" if old else what)
        if crash and not fault:
            thread.join(WAIT)
            if thread.is_alive():
                raise Mismatch("a crashed thread goes on")
            self._crashed(action, allowed, crash)
            return
        self.settle()
        self.compare(action, allowed)

    def restart(self):
        """Stop the background work without waiting for its threads, and start it again."""
        self.old_threads = {thread for thread in self.threads() if thread in self.store.arrived}
        before = self.state
        self.startup.stop(0)
        self.startup.start()
        self.settle()
        self.compare("restart", self.model.act("restart", before))

    def start(self):
        """Start the background work of a store that was just opened."""
        self.startup = maintenance.Startup(self.store)
        self.state = self.state._replace(up=True, backfill="check")
        self.startup.start()
        self.settle()
        self.compare("start", {self.state})

    def away(self):
        """Make the changes that other programs do to the documents while the server is down."""
        choice = self.rng.random()
        if choice > 0.45:
            return
        body, docs, option = self.write_body()
        if choice < 0.25:
            body.pop("schema", None)
            if docs == self.state.db.docs or not body:
                return
            allowed = set(self.model.foreign(self.state, docs)) or {
                self.state._replace(db=self.state.db._replace(docs=docs))
            }
            with mock.patch.object(index, "update"), self.store.transaction(write=True) as db:
                self.store.write(db, NAME, body)
            self.compare("foreign write", allowed)
            return
        with mock.patch.dict(os.environ, REEF_INDEX="0"), self.store.transaction(write=True) as db:
            self.store.write(db, NAME, body)
        self.compare("write without an index", self.model.disabled(self.state, docs, option))

    def begin_read(self):
        """Open a read transaction and remember the state that it sees."""
        reader = self.store.transaction()
        db = reader.__enter__()
        db.execute("SELECT 1 FROM docs LIMIT 1").fetchone()
        self.readers.append((reader, db, self.state.db, len(self.history)))

    def end_read(self):
        """Query in the oldest open read transaction and expect the answer of the state it began in."""
        reader, db, state, began = self.readers.pop(0)
        try:
            self._ask(db, state)
        finally:
            reader.__exit__(None, None, None)
        self.counts["reads"] += 1
        self.counts["reads across other steps"] += len(self.history) > began
        self.counts["compared"] += 1

    def _ask(self, db, state):
        view = self.model.view(state)
        serving = self.model.within("serving", state.sets)
        config = state.sets[serving[0]].config if serving else state.want
        info = self.store.info(db, NAME)
        for body, wanted in self.questions(state.docs, config):
            source = IndexedSource(self.store, db, info)
            try:
                result = search(source, body, info["schema"], None)[0]
                found = result["aggregations"]["n"] if "aggregate_by" in body else ids(result)
            except ValueError:
                found = None
            if found != wanted:
                raise Mismatch(f"{body} answered {found}, not {wanted}, in\n  {state}")
            scanned = any(record.path == "scan" for record in source.plans)
            if scanned and view is not None and wanted is not None and body.get("rank_by") != BY_ID:
                raise Mismatch(f"{body} read the documents in\n  {state}")
            self.counts["index answers" if view else "other answers"] += 1

    def questions(self, docs, config):
        """Yield (query, IDs of the answer or None for an error) for the entries of a configuration."""
        for word, matching in QUERIES.items() if self.kind.text else ():
            values = matching.get(config, ())
            wanted = [key for key, value in enumerate(docs, 1) if value in values]
            yield {"rank_by": ["body", "BM25", word], "limit": 50}, wanted if config else None
        for number, value in () if self.kind.text else self.kind.values.items():
            wanted = [key for key, one in enumerate(docs, 1) if one == number]
            query = {"rank_by": BY_ID, "limit": 50, "filters": ["n", "Eq", value]}
            yield query, wanted if config else None
            query = {"aggregate_by": {"n": ["Count"]}, "filters": ["n", "Eq", value]}
            yield query, len(wanted) if config else None

    def act(self):
        """Do one random event."""
        rng = self.rng
        if not self.state.up:
            self.away()
            self.start()
            return
        blocked = sorted(self.store.arrived, key=lambda thread: thread.name + str(thread.ident))
        choice = rng.random()
        crash = rng.choice(("inside", "after")) if rng.random() < 0.06 else None
        if self.readers and rng.random() < 0.3:
            self.end_read()
        elif len(self.readers) < 2 and choice < 0.15:
            self.begin_read()
        elif blocked and choice < 0.68:
            self.step(rng.choice(blocked), crash)
        elif choice < 0.93:
            self.write(crash)
        elif choice < 0.96 and not self.old_threads & self.store.arrived.keys():
            self.restart()
        elif choice > 0.98:
            self._die("crash between steps", {self.state})

    def finish(self):
        """Check that without further writes every build ends and the wanted index is complete."""
        while self.readers:
            self.end_read()
        if not self.state.up:
            self.start()
        for _ in range(500):
            blocked = sorted(self.store.arrived, key=lambda thread: str(thread.ident))
            if not blocked:
                break
            self.step(self.rng.choice(blocked))
        db = self.state.db
        wanted = self.model.rebuilt(db)
        slot = (self.model.view(db) or (0, 0))[0]
        moved = {**dict(enumerate(self.model.no_rows)), slot: wanted.rows[0]}
        if not self.model.valid(db) or self.model.unfinished(db) or dict(enumerate(db.rows)) != moved:
            raise Mismatch(f"the builds ended in\n  {db}")
        self.counts["ends"] += 1

    def run(self, steps):
        """Run one random history; raise Mismatch with the seed and the history in its notes."""
        for patch in self.patches:
            patch.start()
        try:
            self.first_write()
            self.start()
            for _ in range(steps):
                self.act()
            self.finish()
        finally:
            for reader, *_ in self.readers:
                reader.__exit__(None, None, None)
            self.store.end()
            self.startup._stop.set()
            self.startup.worker.cancel()
            for thread in {*self.threads(), *self.old_threads} - {None}:
                thread.join(WAIT)
            for patch in self.patches:
                patch.stop()
        return self.counts


def ids(result):
    """Return the IDs of the rows of an answer, in order."""
    return sorted(row["id"] for row in result["rows"])


def distance(one, other):
    """Return how many parts of two states differ."""
    pairs = (*zip(one.db, other.db, strict=True), *zip(one[1:], other[1:], strict=True))
    return sum(a != b for a, b in pairs)


SMALL = (
    Constants(2, (1,), 0, 2, 1, 0, "text", ()),
    Constants(1, (1, 2), 2, 2, 2, 0, "text", ()),
    Constants(2, (1,), 0, 1, 1, 1, "text", ("foreign", "disabled")),
    Constants(1, (1,), 0, 1, 1, 0, "text", EVERY_EVENT, 2, 2),
    Constants(2, (1,), 0, 1, 0, 1, "filters", EVERY_EVENT, 3, 2),
)
EXPECTED = (
    "publications",
    "job",
    "failed job",
    "failed old job",
    "check",
    "build",
    "restart",
    "old job",
    "old check",
    "old build",
    "foreign write",
    "write without an index",
    "crash between steps",
    "crash inside write",
    "crash after write",
    "crash inside job",
    "crash after job",
    "crash inside build",
    "crash after build",
    "reads across other steps",
)


def quiet_end(args):
    """Leave out the traceback of a thread that a simulated crash ended."""
    if not issubclass(args.exc_type, Crashed):
        threading.__excepthook__(args)


def main():
    """Check the transcription and the real code; return 1 on any difference."""
    logging.disable(logging.CRITICAL)
    threading.excepthook = quiet_end
    if os.environ.get("REEF_WORKER_BUILDER_TLC", "1") != "0":
        for constants in SMALL:
            problems, states, transitions = check_transcription(constants)
            if problems:
                print(*problems, sep="\n")
                return 1
            print(
                f"transcription of {constants.kind}: {states} states, {transitions} transitions of TLC"
            )
    seed = int(os.environ.get("REEF_WORKER_BUILDER_SEED", "1"))
    traces = int(os.environ.get("REEF_WORKER_BUILDER_TRACES", "200"))
    counts = Counter()
    for number in range(traces):
        rng = random.Random(f"{seed}:{number}")
        kind = "filters" if number % 4 == 3 else "text"
        with tempfile.TemporaryDirectory() as directory:
            rig = Rig(directory, rng, kind)
            try:
                counts += rig.run(40)
            except Mismatch as error:
                print(f"seed {seed}, trace {number} ({kind}), event {len(rig.history)}: {error}")
                print(
                    "before:",
                    *(f"{action}: {state}" for action, state in rig.history[-4:-1]),
                    sep="\n  ",
                )
                return 1
    print(f"{traces} traces, {counts.pop('compared', 0)} comparisons:")
    for name, count in sorted(counts.items()):
        print(f"  {name}: {count}")
    if traces >= 200 and (missing := [name for name in EXPECTED if not counts[name]]):
        print("never happened:", *missing, sep="\n  ")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
