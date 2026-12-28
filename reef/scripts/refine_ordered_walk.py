"""Compare proofs/OrderedWalk.lean with the pages that reef/ordered.py and reef/walk.py choose.

Generated namespaces are written to a real store and queried through IndexedSource. Each page is
compared with the model's sorted list, and each index walk with the model's own run of it.
proofs/README-ordered_walk.md describes the model. REEF_ORDERED_WALK_SEED and
REEF_ORDERED_WALK_QUERIES set the seed and the number of queries.
"""

import contextlib
import json
import os
import random
import subprocess
import sys
import tempfile
import uuid
from collections import Counter
from datetime import datetime, timedelta
from fractions import Fraction
from pathlib import Path
from unittest import mock

from reef import attributes, ordered, plan, query, source, walk
from reef.config import env_int, index_settings
from reef.store import Store

PROOF = Path(__file__).resolve().parent.parent / "proofs" / "OrderedWalk.lean"
QUERIES_PER_NAMESPACE = 20
FIELDS = {"a": 0, "b": 1, "id": 2}
OPERATORS = {"Lt": 0, "Lte": 1, "Gt": 2, "Gte": 3}
KINDS = ("int", "uint", "float", "datetime", "string")
RANGED = ("float", "datetime")
ID_KINDS = ("uint", "string", "uuid")
SIGNED = 2**63
FIRST_DAY, EPOCH, LAST_DAY = datetime(1, 1, 1), datetime(1970, 1, 1), datetime(9999, 12, 31)
MILLISECOND = timedelta(milliseconds=1)
NUMBERS = {
    "int": (-SIGNED, -SIGNED + 1, -(2**53) - 1, -2, -1, 0, 1, 2, 10, 2**53, 2**53 + 1, SIGNED - 1),
    "uint": (0, 1, 2, 9, 10, 2**53 + 1, SIGNED - 1, SIGNED, SIGNED + 1, 10**19, 2**64 - 1),
    "float": (-1.5e308, -2.5, -5e-324, -0.0, 0.0, 5e-324, 0.1, 0.3, 1.0, 2.0**53, 2.0**63, 1.5e308),
    "datetime": (
        (FIRST_DAY - EPOCH) // MILLISECOND,
        *(-1001, -1000, -1, 0, 1, 999, 1000, 1_700_000_000_123),
        (LAST_DAY - EPOCH) // MILLISECOND,
    ),
}
TEXTS = ("", "a", "A", "ab", "ab ", 'ab"', "b", "\u00e9", "\uffff", "\U0001f600", "x" * 256, "x" * 300)
CHARACTERS = ("a", "b", "A", "0", "9", " ", "\u00e9", "\ue000", "\uffff", "\U0001f600")
BRANCHES = {
    "entries of the whole namespace",
    "entries within one range",
    "entries and a set of keys",
    "entries tested by the filter",
    "documents of a selective filter",
    "two attributes",
    "two attributes, filter tested",
    "two attributes, selective filter",
    "scan",
}


def wire(kind, value, rng):
    """Return a value as a request spells it; a datetime has digits that Reef drops."""
    if kind != "datetime":
        return value
    moment = EPOCH + timedelta(milliseconds=value, microseconds=rng.choice((0, 0, 999)))
    return moment.isoformat(timespec="microseconds") + "Z"


class Namespace:
    """Generated documents of one namespace, as the generator knows them, and their form in Lean."""

    def __init__(self, rng):
        self.rng = rng
        self.kinds = {field: rng.choice(KINDS) for field in ("a", "b")}
        self.pools = {field: self.pool(kind) for field, kind in self.kinds.items()}
        self.scale = max(
            (
                Fraction(value).denominator
                for pool in self.pools.values()
                for value in pool
                if not isinstance(value, str)
            ),
            default=1,
        )
        self.kinds["id"] = rng.choice(ID_KINDS)
        size = rng.choice((0, 1, 2, 5, 12, 25, 40, 40, 90))
        self.ids = self.identities(self.kinds["id"], size + size // 4)
        self.pools["id"] = self.ids or self.identities(self.kinds["id"], 2)
        self.docs = {}
        self.nulls = rng.choice((0, 0.1, 0.5, 1))

    def pool(self, kind):
        """Return the few values of one attribute, so that many documents tie."""
        if kind == "string":
            return self.rng.sample(TEXTS, self.rng.randint(1, 6))
        near = [self.rng.randrange(5) for _ in range(3)]
        if kind == "float":
            near = [value / 4 for value in near]
        return self.rng.sample(NUMBERS[kind], self.rng.randint(1, 5)) + near[: self.rng.randrange(4)]

    def identities(self, kind, count):
        rng, found = self.rng, set()
        while len(found) < count:
            if kind == "uint":
                near = rng.randrange(10 ** rng.randint(1, 20))
                found.add(min(rng.choice((near, *NUMBERS["uint"])), 2**64 - 1))
            elif kind == "uuid":
                found.add(str(uuid.UUID(int=rng.getrandbits(128) >> rng.choice((0, 100, 120)))))
            else:
                found.add("".join(rng.choices(CHARACTERS, k=rng.randint(1, 5))))
        return rng.sample(sorted(found), count)

    def value(self, field):
        return None if self.rng.random() < self.nulls else self.rng.choice(self.pools[field])

    def row(self, key):
        row = {"id": key, "a": self.value("a"), "b": self.value("b")}
        self.docs[key] = row
        return self.sent(row)

    def sent(self, row):
        return {
            name: value if value is None else wire(self.kinds[name], value, self.rng)
            for name, value in row.items()
        }

    def write(self, store, db):
        """Write upserts, then deletes, patches and replacements, so that the index is maintained too."""
        schema = dict(self.kinds)
        first = self.ids or self.pools["id"][:1]
        rows = [self.row(key) for key in first]
        store.write(db, "subject", {"schema": schema, "upsert_rows": rows})
        gone = set(first) if not self.ids else set(self.rng.sample(first, len(first) // 5))
        if gone:
            store.write(db, "subject", {"deletes": sorted(gone)})
            for key in gone:
                del self.docs[key]
        kept = sorted(self.docs)
        patches = []
        for key in self.rng.sample(kept, len(kept) // 4):
            field = self.rng.choice(("a", "b"))
            self.docs[key] = self.docs[key] | {field: self.value(field)}
            patches.append(self.sent({"id": key, field: self.docs[key][field]}))
        if patches:
            store.write(db, "subject", {"patch_rows": patches})
        if again := self.rng.sample(kept, len(kept) // 6):
            store.write(db, "subject", {"upsert_rows": [self.row(key) for key in again]})
        self.position = {str(key): number for number, key in enumerate(self.docs)}

    def key(self, field, value):
        """Return a value as the model's list of integers; all floats have one common denominator."""
        if isinstance(value, str):
            return [len(value), *map(ord, value)]
        scaled = Fraction(value) * (self.scale if self.kinds[field] == "float" else 1)
        if scaled.denominator != 1:
            raise AssertionError(f"{value} has no exact form")
        return [1, scaled.numerator]

    def nullable(self, field, value):
        return [0] if value is None else [1, *self.key(field, value)]

    def table(self):
        """Return the input line that gives the model the documents."""
        line = [0, len(self.docs)]
        for row in self.docs.values():
            line += self.key("id", row["id"])
            line += self.nullable("a", row["a"]) + self.nullable("b", row["b"])
        return line

    def filter(self, depth=0):
        """Return a random filter as (request, model)."""
        rng = self.rng
        shape = rng.random()
        if depth < 3 and shape < (0.45 if depth else 0.55):
            name = rng.choice(("And", "And", "Or", "Not"))
            if name == "Not":
                sent, model = self.filter(depth + 1)
                return ["Not", sent], [4, *model]
            children = [self.filter(depth + 1) for _ in range(rng.randint(1, 3))]
            tag, model = (5, [0]) if name == "And" else (6, [1])
            for _, child in reversed(children):
                model = [tag, *child, *model]
            return [name, [sent for sent, _ in children]], model
        field = rng.choice(("a", "a", "b", "b", "id"))
        value = rng.choice(self.pools[field])
        spelled = wire(self.kinds[field], value, rng)
        if shape < 0.85 and (field != "id" or self.kinds["id"] != "uint"):
            if self.kinds[field] == "datetime" and rng.random() < 0.3:
                value = spelled = rng.choice((value, -(2**63) - 1, 2**63))
            operator = rng.choice(tuple(OPERATORS))
            operand = self.key(field, value)
            return [field, operator, spelled], [2, FIELDS[field], OPERATORS[operator], *operand]
        ranged = int(self.kinds[field] in RANGED)
        if shape < 0.92:
            options = rng.sample(self.pools[field], min(3, len(self.pools[field])))
            model = [3, FIELDS[field], ranged, len(options)]
            for one in options:
                model += self.nullable(field, one)
            return [field, "In", [wire(self.kinds[field], one, rng) for one in options]], model
        if field != "id" and rng.random() < 0.4:
            value = spelled = None
        equal = [3, FIELDS[field], ranged, 1, *self.nullable(field, value)]
        return rng.choice((([field, "Eq", spelled], equal), ([field, "NotEq", spelled], [4, *equal])))

    def sorts(self):
        """Return a random rank_by as (request, pairs)."""
        rng = self.rng
        ways = [rng.choice(("asc", "desc")) for _ in range(3)]
        first, second = rng.sample(("a", "b"), 2)
        pairs = rng.choice(
            (
                *([[first, ways[0]]],) * 3,
                [[first, ways[0]], ["id", "asc"]],
                [["id", ways[0]]],
                *([[first, ways[0]], [second, ways[1]]],) * 3,
                [[first, ways[0]], [second, ways[1]], ["id", "asc"]],
                [[first, ways[0]], [second, ways[1]], ["id", ways[2]]],
                [[first, ways[0]], ["id", "desc"]],
            )
        )
        return pairs[0] if len(pairs) == 1 and rng.random() < 0.7 else pairs, pairs


class Comparison:
    """Lines for the model, each with what the product did and a text that describes the case."""

    def __init__(self):
        self.lines, self.actual, self.about = [], [], []
        self.branches = Counter()
        self.walks = []

    def add(self, line, actual, about):
        self.lines.append(" ".join(map(str, line)))
        self.actual.append(actual)
        self.about.append(about)

    def recorded(self, original):
        """Run Reader.first_keys and note what SQLite returned to it."""

        def first_keys(reader, order, needed, found, allowed=None):
            page = original(reader, order, needed, found, allowed)
            entries = [key for _, key in reader._walk(found, order.descending)]
            absent = []
            if found.missing and reader.absent(order.field):
                absent = sorted(reader.absent_keys(order.field))
            filtered = isinstance(reader, walk.FilteredReader)
            counted = None if filtered or allowed is not None else reader.count(found)
            if filtered:
                tested = reader.members is None
                branch = "entries tested by the filter" if tested else "documents of a selective filter"
            elif allowed is not None:
                branch = "entries and a set of keys"
            else:
                branch = (
                    "entries within one range" if found.conditions else "entries of the whole namespace"
                )
            self.branches[branch] += 1
            self.walks.append(("one", order, needed, allowed, entries, absent, counted, page))
            return page

        return first_keys

    def recorded_two(self, original):
        def first_by_two(owner, sorts, needed, uint_ids, predicate=None):
            page = original(owner, sorts, needed, uint_ids, predicate)
            branch = "two attributes"
            if predicate is not None:
                few = walk.selective(predicate, owner.count)
                branch += ", selective filter" if few else ", filter tested"
            self.branches[branch] += 1
            self.walks.append(("two", sorts, needed, page))
            return page

        return first_by_two

    def add_walks(self, space, model, about):
        """Add the lines for the walks that the last query made."""

        def places(keys):
            return [space.position[key] for key in keys]

        def shown(page):
            return " ".join(map(str, places(page)))

        for kind, *noted in self.walks:
            if kind == "two":
                sorts, needed, page = noted
                pairs = [part for name, way in sorts for part in (FIELDS[name], int(way == "desc"))]
                self.add([3, *pairs, *model, needed], shown(page), f"first_by_two of {about}")
                continue
            order, needed, allowed, entries, absent, counted, page = noted
            line = [2, FIELDS[order.field], int(order.descending), *model, needed]
            line.append(int(allowed is not None))
            for keys in (sorted(allowed or ()), entries, absent):
                line += [len(keys), *places(keys)]
            count = "*" if counted is None else counted
            self.add(line, f"true {count};{shown(page)}", f"first_keys of {about}")
        self.walks.clear()


def differs(actual, expected):
    if actual.startswith("true *;"):
        return not expected.startswith("true ") or actual.split(";")[1] != expected.split(";")[1]
    return actual != expected


def settings(rng):
    """Return thresholds of the product, or shrunk ones that send small namespaces down every path."""
    patches = contextlib.ExitStack()
    values = (
        (attributes, "CANDIDATE_FRACTION", (1, 1, 4)),
        (walk, "SELECTIVE", (0, 1, 2, 8)),
        (source, "WALKED_PER_READ", (16, 10**6)),
    )
    for module, name, choices in values:
        patches.enter_context(mock.patch.object(module, name, rng.choice(choices)))
    disabled = {
        name for name in ("walk-predicate", "walk-two-keys", "filter-memo") if rng.random() < 0.2
    }
    patches.enter_context(mock.patch.object(index_settings, "disabled", disabled))
    return patches


def observe(store, db, space, comparison, count):
    """Run `count` random queries on a written namespace; return how many pages were read."""
    rng, info, pages = space.rng, store.info(db, "subject"), 0

    def ids(body, note):
        index = source.IndexedSource(store, db, info)
        if not index.covered:
            raise AssertionError("The namespace has no usable index")
        rows = query.query(index, body, info["schema"], info["metric"])["rows"]
        if note and any(record.path == plan.SCAN for record in index.plans):
            comparison.branches["scan"] += 1
        return [space.position[str(row["id"])] for row in rows]

    comparison.add(space.table(), "true", f"documents {json.dumps(list(space.docs.values()))}")
    for _ in range(count):
        rank_by, pairs = space.sorts()
        sent, model = space.filter() if rng.random() < 0.75 else (None, [0])
        body = {
            "rank_by": rank_by,
            "limit": rng.choice((1, 2, 3, 7, 100)),
            "offset": rng.choice((0, 0, 1, 5)),
        }
        if sent is not None:
            body["filters"] = sent
        order = [len(pairs), *(part for f, way in pairs for part in (FIELDS[f], int(way == "desc")))]
        about = f"{json.dumps(body)} on {space.kinds}"
        page = " ".join(map(str, ids(body, True)))
        comparison.add([1, *order, *model, body["offset"], body["limit"]], page, about)
        comparison.add_walks(space, model, about)
        pages += 1
        if rng.random() < 0.15:
            size, joined = rng.choice((1, 3, 8)), []
            for offset in range(0, len(space.docs) + size, size):
                joined += ids(body | {"limit": size, "offset": offset}, False)
                pages += 1
            text = " ".join(map(str, joined))
            line = [1, *order, *model, 0, len(space.docs) + 1]
            comparison.add(line, text, f"all pages of {size} rows of {about}")
            comparison.branches["queries paged to the end"] += 1
            comparison.walks.clear()
    return pages


def add_encodings(comparison, rng):
    """Add lines for ordered.sortable of uints and texts and the clamped operand of ordered.span."""
    values = [*NUMBERS["uint"], *(rng.getrandbits(rng.randint(1, 64)) for _ in range(500))]
    for value in values:
        stored = ordered.sortable(value, "uint")
        kind = "text" if isinstance(stored, str) else "integer"
        comparison.add([4, value], f"{kind} {stored}", f"sortable({value})")
    for _ in range(500):
        value = rng.choice((-1, 1)) * rng.getrandbits(rng.randint(1, 70))
        found = ordered.span(["d", "Lt", value], lambda field: "datetime")
        comparison.add([5, value], str(found.conditions[0][1]), f"span operand {value}")
    for _ in range(200):
        text = "x" * rng.randrange(240, 260) + "".join(rng.choices(CHARACTERS, k=rng.randrange(12)))
        stored = " ".join(str(ord(char)) for char in ordered.sortable(text, "string"))
        limit = attributes.MAX_POSTING_BYTES
        comparison.add([6, limit, len(text), *map(ord, text)], stored, f"sortable({text!r})")


def evaluate(lines):
    """Return the model's answers, after Lean has checked every theorem of the file."""
    lean = os.environ.get("LEAN", "lean")
    result = subprocess.run(
        [lean, "-DwarningAsError=true", "--run", str(PROOF)],
        input="\n".join(lines) + "\n",
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    )
    return result.stdout.split("\n")[:-1]


def main():
    seed = env_int("REEF_ORDERED_WALK_SEED", 1)
    wanted = env_int("REEF_ORDERED_WALK_QUERIES", 5000, 1)
    rng = random.Random(seed)
    comparison, pages, namespaces = Comparison(), 0, 0
    add_encodings(comparison, rng)
    encodings = len(comparison.lines)
    with tempfile.TemporaryDirectory() as work, contextlib.ExitStack() as patches:
        one = comparison.recorded(ordered.Reader.first_keys)
        two = comparison.recorded_two(walk.first_by_two)
        patches.enter_context(mock.patch.object(ordered.Reader, "first_keys", one))
        patches.enter_context(mock.patch.object(walk, "first_by_two", two))
        store = Store(Path(work) / "state.db")
        with store.transaction(write=True) as db:
            for start in range(0, wanted, QUERIES_PER_NAMESPACE):
                space = Namespace(rng)
                db.execute("SAVEPOINT state")
                space.write(store, db)
                count = min(QUERIES_PER_NAMESPACE, wanted - start)
                with settings(rng):
                    pages += observe(store, db, space, comparison, count)
                db.execute("ROLLBACK TO state")
                db.execute("RELEASE state")
                namespaces += 1
    expected = evaluate(comparison.lines)
    if len(expected) != len(comparison.lines):
        raise AssertionError(f"{len(comparison.lines)} lines for the model, {len(expected)} answers")
    wrong = [
        (about, actual, model)
        for about, actual, model in zip(comparison.about, comparison.actual, expected, strict=True)
        if differs(actual, model)
    ]
    for about, actual, model in wrong[:5]:
        print(f"{about}\n  Reef  {actual}\n  model {model}")
    walks = sum(comparison.branches[name] for name in BRANCHES - {"scan"})
    print(
        f"seed {seed}: {namespaces} namespaces, {wanted} queries, {pages} pages, {walks} index walks and "
        f"{encodings} stored values compared with the model, {len(wrong)} different"
    )
    for name, count in sorted(comparison.branches.items()):
        print(f"  {name}: {count}")
    unused = sorted(BRANCHES - comparison.branches.keys()) if wanted >= 2000 else []
    if unused:
        print(f"Never used: {', '.join(unused)}")
    return 1 if wrong or unused else 0


if __name__ == "__main__":
    sys.exit(main())
