"""Compare Lean models with production writes and query admission."""

import argparse
import itertools
import json
import os
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from reef import attributes, bulk, plan, predicate, query, source
from reef.admission import QueryBusy, QueryGate
from reef.aggregate_expr import compile_expression
from reef.config import index_settings
from reef.filters import compile_filter
from reef.store import Store


def put(key, version, newer=False):
    body = {"upsert_rows": [{"id": key, "version": version}]}
    if newer:
        body["upsert_condition"] = ["version", "Lt", {"$ref_new": "version"}]
    return body


OPS = (
    put(0, 1),
    put(1, 2),
    put(0, 2, True),
    put(0, 1, True),
    {"deletes": [0]},
    {"deletes": [1]},
    put("invalid", 0),
)
ADMISSION_OPS = (
    (0, 1, False),
    (0, 2, False),
    (0, 16, False),
    (0, 17, False),
    (0, 2, True),
    (1, 16, False),
    (0, None, 0),
    (1, None, 0),
    (0, None, 1),
)
AGGREGATE_VALUES = {
    "int": (None, -(2**63), -(2**63) + 1, -3, -2, -1, 0, 1, 2, 3, 2**63 - 2, 2**63 - 1),
    "uint": (None, 0, 1, 2, 3, 2**63, 2**64 - 2, 2**64 - 1),
}
AGGREGATE_OPS = ("Add", "Sub", "Mul", "Div", "Least", "Greatest")

# The states and filters of ReadPaths.lean, in its order.
READ_SCHEMA = {
    "n": "int",
    "text": {
        "type": "string",
        "filterable": True,
        "full_text_search": {"tokenizer": "whitespace", "stemming": False, "remove_stopwords": False},
    },
}
READ_VALUES = (None, *itertools.product((None, 0, 1), ("x", "x y", "y x")))
N_EQ, N_LT = ["n", "Eq", 1], ["n", "Lt", 1]
PHRASE, HAS_Y = ["text", "ContainsTokenSequence", "x y"], ["text", "ContainsAllTokens", "y"]
GLOB = ["text", "Glob", "x*"]
READ_FILTERS = (
    N_EQ,
    N_LT,
    PHRASE,
    HAS_Y,
    GLOB,
    ["And", [N_EQ, GLOB]],
    ["And", [HAS_Y, GLOB]],
    ["And", [N_LT, PHRASE]],
    ["And", [N_EQ, HAS_Y]],
    ["Or", [N_EQ, HAS_Y]],
    ["Or", [N_LT, PHRASE]],
    ["Or", [N_EQ, GLOB]],
    ["Not", N_EQ],
    ["Not", PHRASE],
    ["And", [["Or", [N_EQ, HAS_Y]], GLOB]],
    ["And", [["Or", [N_LT, HAS_Y]], PHRASE]],
    ["And", [["Not", N_EQ], PHRASE]],
    ["Not", ["Or", [N_EQ, HAS_Y]]],
    ["Or", [["And", [N_LT, HAS_Y]], ["And", [N_EQ, GLOB]]]],
    ["And", [["And", [N_LT, GLOB]], ["Not", HAS_Y]]],
)
READ_PAGES = (
    {"rank_by": ["n", "desc"], "limit": 2},
    {"rank_by": ["n", "asc"], "limit": 1},
    {"rank_by": ["id", "asc"], "limit": {"total": 2, "per": {"attributes": ["n"], "limit": 1}}},
)
# (rows per group, limit, offset)
GROUP_SHAPES = [(per, *page) for per in (1, 2) for page in ((1, 0), (2, 0), (2, 1), (3, 0))]


def observe(store, db, ops):
    db.execute("SAVEPOINT batch")
    accepted = True
    for op in ops:
        try:
            store.write(db, "subject", OPS[op])
        except ValueError:
            if op != 6:
                raise
            db.execute("ROLLBACK TO batch")
            accepted = False
            break
        if op == 6:
            raise AssertionError("Rejected operation was accepted")
    rows = {r["id"]: r["version"] for r in store.documents(db, "subject")}
    if rows.keys() - {0, 1}:
        raise AssertionError(rows)
    db.execute("ROLLBACK TO batch")
    db.execute("RELEASE batch")
    return f"{str(accepted).lower()} {rows.get(0, '-')} {rows.get(1, '-')}"


def observe_admission(initial, trace):
    gate = QueryGate(timeout=0)
    held = ([], [])
    output = []
    try:
        if initial:
            lease = gate.admit(0, weight=initial)
            lease.__enter__()
            held[0].append(lease)
        for name, weight, pinned_or_position in trace:
            if weight is None:
                position = pinned_or_position + 1
                token = held[name].pop(-position) if len(held[name]) >= position else None
                if token is not None:
                    token.__exit__(None, None, None)
                outcome = "released"
            else:
                lease = gate.admit(name, weight=weight, pinned=pinned_or_position)
                try:
                    lease.__enter__()
                except QueryBusy:
                    outcome = "busy"
                except ValueError:
                    outcome = "invalid"
                else:
                    outcome = "ok"
                    held[name].append(lease)
            output.append(f"{outcome} {gate._active.get(0, 0)} {gate._active.get(1, 0)}")
    finally:
        for tokens in held:
            for token in reversed(tokens):
                token.__exit__(None, None, None)
    if gate._active:
        raise AssertionError(f"Gate leaked leases: {gate._active}")
    return ";".join(output)


def evaluate(lean, filename):
    # Lean allows unfinished declarations with warnings. Fail on any diagnostic.
    result = subprocess.run(
        [lean, "-DwarningAsError=true", "--run", str(Path("proofs") / filename)],
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    )
    return result.stdout.splitlines()


def observe_aggregate(kind, op, a, b):
    expr = [op, "a", "b"]
    returned_kind, get = compile_expression(expr, {"a": kind, "b": kind})
    if returned_kind != kind:
        raise AssertionError(f"Unexpected result type {returned_kind} for {kind} {op}")
    try:
        value = get({"a": a, "b": b})
    except ValueError as exc:
        if "overflow" in str(exc):
            return "overflow"
        if "division by zero" in str(exc):
            return "zero"
        raise
    return "null" if value is None else str(value)


def render(ids):
    return ",".join(map(str, ids)) or "."


def store_rows(store, db, state):
    """Make a namespace that has the documents of one state of ReadPaths.lean."""
    rows = [
        {"id": number, "n": value[0], "text": value[1]}
        for number, value in enumerate(state, 1)
        if value is not None
    ]
    # A namespace without documents has had one.
    first = rows or [{"id": 1, "n": 0, "text": "x"}]
    store.write(db, "reads", {"schema": READ_SCHEMA, "upsert_rows": first})
    if not rows:
        store.write(db, "reads", {"deletes": [1]})


def observe_read(store, db, info, scan, expr, paths):
    """One line of ReadPaths.observe, from the index alone; `scan` has every document."""

    def rows_of(keys):
        return [row for row in scan if str(row["id"]) in keys]

    def passing(expr, rows):
        accepts = compile_filter(expr, schema, allow_ref_new=False)
        return [row["id"] for row in rows if accepts(row)]

    schema = info["schema"]
    index = source.IndexedSource(store, db, info)
    if not index.covered:
        raise AssertionError("The namespace has no usable index")
    matches = passing(expr, scan)
    part, line = {"filters": expr, **READ_PAGES[0]}, []
    keys = attributes.candidates(index, part, schema, index_settings.filter_budget, index.ranges)
    if keys is None:
        line.append("-")
    else:
        candidates = rows_of(keys)
        line.append(render(row["id"] for row in candidates))
        if (found := passing(expr, candidates)) != matches:
            raise AssertionError(f"Filtered candidates {found}, scan {matches}")
    compiled = predicate.compile(index, expr, schema)
    if compiled is None:
        line += ["-", "-"]
    else:
        # Also the form that starts from known keys.
        for form in (compiled, predicate.from_keys(index, compiled, expr, schema)):
            members, params = form.members()
            keys = set(bulk.keys(db, f"({members}) AS matching WHERE 1", params))
            test, params = form.probe("docs.key")
            if keys != set(bulk.keys(db, f"docs WHERE name=? AND {test}", ("reads", *params))):
                raise AssertionError("members and probe differ")
            selected = rows_of(keys)
            found = [row["id"] for row in selected]
            if form.residual is not None:
                found = passing(form.residual, selected)
            if found != matches:
                raise AssertionError(f"Keys and residual {found}, scan {matches}")
            shown = [
                render(row["id"] for row in selected),
                "exact" if form.residual is None else "residual",
            ]
            if form is not compiled and shown != line[1:]:
                raise AssertionError(f"from_keys selects {shown}, compile {line[1:]}")
            line[1:] = shown
    line.append(render(matches))
    for page in READ_PAGES:
        body = {"filters": expr, **page}
        indexed = source.IndexedSource(store, db, info)
        pages = [
            [row["id"] for row in query.query(rows, body, schema, info["metric"])["rows"]]
            for rows in (indexed, scan)
        ]
        if pages[0] != pages[1]:
            raise AssertionError(f"{body}: index {pages[0]}, scan {pages[1]}")
        paths.update(record.path for record in indexed.plans)
        line.append(render(pages[0]))
    return " ".join(line)


def observe_deepening(depth, growth, most, ranked, shape):
    """IndexedSource._deepened and query._page over a ranking given as the group of each row."""
    per, limit, offset = shape
    rows = [{"id": number, "group": group} for number, group in enumerate(ranked)]
    limits = {"total": limit, "per": {"attributes": ["group"], "limit": per}}
    part = {"rank_by": ["id", "asc"], "limit": limits, "offset": offset}
    owner = SimpleNamespace(covered=True, _with_attributes=lambda rows, names, schema: rows)
    asked = []

    def leading(count):
        asked.append(count)
        return rows[:count]

    with (
        mock.patch.multiple(source, PER_DEPTH=depth, PER_GROWTH=growth),
        mock.patch.object(index_settings, "filter_budget", most),
    ):
        found = source.IndexedSource._deepened(owner, part, {"group": "int"}, leading)
    shown = "-" if found is None else render(row["id"] for row in found[1])
    whole = query._page([(row, None) for row in rows], limit, offset, (["group"], per))
    return f"{shown} {render(row['id'] for row, _ in whole)}", len(asked)


def compare_reads(expected):
    """Compare ReadPaths.lean with the read paths; return the numbers of filter and page traces."""
    expected, filters = iter(expected), 0
    paths, rounds = Counter(), Counter()
    with tempfile.TemporaryDirectory() as work:
        store = Store(Path(work) / "state.db")
        with store.transaction(write=True) as db:
            for state in itertools.product(READ_VALUES, repeat=3):
                db.execute("SAVEPOINT state")
                store_rows(store, db, state)
                info, scan = store.info(db, "reads"), list(store.documents(db, "reads"))
                for expr in READ_FILTERS:
                    spec, actual = next(expected), observe_read(store, db, info, scan, expr, paths)
                    if actual != spec:
                        raise AssertionError(f"{state=} {expr=} Lean={spec} Python={actual}")
                    filters += 1
                db.execute("ROLLBACK TO state")
                db.execute("RELEASE state")
    if not paths.keys() - {plan.SCAN}:
        raise AssertionError("No page came from the index")
    words = [groups for size in range(8) for groups in itertools.product((0, 1), repeat=size)]
    # Rankings that need several rounds with the steps of the production code.
    long = [(0,) * leading + groups for leading in (4, 8, 16, 33) for groups in words if len(groups) < 4]
    settings = [(1, 2, 100, words), (1, 2, 3, words), (source.PER_DEPTH, source.PER_GROWTH, 100, long)]
    pages = 0
    for depth, growth, most, rankings in settings:
        for ranked, shape in itertools.product(rankings, GROUP_SHAPES):
            actual, asked = observe_deepening(depth, growth, most, ranked, shape)
            if actual != (spec := next(expected)):
                raise AssertionError(
                    f"{depth=} {growth=} {most=} {ranked=} {shape=} Lean={spec} Python={actual}"
                )
            rounds[asked] += 1
            pages += 1
    if max(rounds) < 3:
        raise AssertionError("No page needed a third round")
    if next(expected, None) is not None:
        raise AssertionError("Lean has more traces")
    return filters, pages


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, help="write versioned replay fixtures as JSON Lines")
    args = parser.parse_args(argv)
    exported = []

    def record(model, inputs, outcome):
        if args.export is not None:
            exported.append(
                json.dumps({"version": 1, "model": model, "input": inputs, "expected": outcome})
            )

    lean = os.environ.get("LEAN", "lean")
    version = subprocess.check_output([lean, "--version"], text=True)
    if "version 4.8.0," not in version:
        raise SystemExit(f"Use lean-toolchain, got {version}")
    expected = evaluate(lean, "Reef.lean")
    if len(expected) != 3 * len(OPS) ** 4:
        raise AssertionError(f"Unexpected evaluator output: {len(expected)} lines")
    count = 0
    with tempfile.TemporaryDirectory() as work:
        store = Store(Path(work) / "state.db")
        store.byte_limit = 0
        with store.transaction(write=True) as db:
            for initial in (None, 0, 2):
                db.execute("DELETE FROM namespaces")
                store.write(db, "subject", put(1, 1))
                if initial is not None:
                    store.write(db, "subject", put(0, initial))
                for trace in itertools.product(range(len(OPS)), repeat=4):
                    actual = observe(store, db, trace)
                    spec = expected[count]
                    if actual != spec:
                        raise AssertionError(
                            f"{initial=} {trace=} Lean={expected[count]} SQLite={actual}"
                        )
                    accepted, a, b = spec.split()
                    record(
                        "writes",
                        {"initial": [initial, 1], "operations": [OPS[letter] for letter in trace]},
                        {
                            "accepted": accepted == "true",
                            "versions": [None if v == "-" else int(v) for v in (a, b)],
                        },
                    )
                    count += 1
            if (
                db.execute("PRAGMA integrity_check").fetchall()[0][0] != "ok"
                or db.execute("PRAGMA foreign_key_check").fetchall()
            ):
                raise AssertionError("SQLite integrity check failed")
    print(f"Lean and SQLite agree on {count} traces")
    expected = evaluate(lean, "Admission.lean")
    traces = (
        (initial, ops) for initial in (0, 14, 16) for ops in itertools.product(ADMISSION_OPS, repeat=3)
    )
    count = 0
    for (initial, ops), spec in zip(traces, expected, strict=True):
        actual = observe_admission(initial, ops)
        if actual != spec:
            raise AssertionError(f"{initial=} {ops=} Lean={spec} Python={actual}")
        if args.export is not None:
            operations = [
                {"op": "release", "namespace": name, "position": pinned_or_position}
                if weight is None
                else {"op": "acquire", "namespace": name, "weight": weight, "pinned": pinned_or_position}
                for name, weight, pinned_or_position in ops
            ]
            outcomes = [step.split() for step in spec.split(";")]
            record(
                "admission",
                {"initial_weight": initial, "operations": operations},
                [{"decision": decision, "active": [int(a), int(b)]} for decision, a, b in outcomes],
            )
        count += 1
    print(f"Lean and the Python query gate agree on {count} traces")
    expected = evaluate(lean, "AggregateInt.lean")
    cases = (
        (kind, op, a, b)
        for kind, values in AGGREGATE_VALUES.items()
        for op in AGGREGATE_OPS
        for a, b in itertools.product(values, repeat=2)
    )
    count = 0
    for (kind, op, a, b), spec in zip(cases, expected, strict=True):
        actual = observe_aggregate(kind, op, a, b)
        if actual != spec:
            raise AssertionError(f"{kind=} {op=} {a=} {b=} Lean={spec} Python={actual}")
        if spec in ("overflow", "zero"):
            outcome = {"error": spec}
        else:
            outcome = {"value": None if spec == "null" else int(spec)}
        record("aggregate_int", {"type": kind, "op": op, "operands": [a, b]}, outcome)
        count += 1
    print(f"Lean and the Python aggregate evaluator agree on {count} cases")
    filters, pages = compare_reads(evaluate(lean, "ReadPaths.lean"))
    print(f"Lean and the index read paths agree on {filters} filter traces")
    print(f"Lean and the deepening of limit.per agree on {pages} traces")
    for proofs in ("WorkerStep.lean", "ArrivalOrder.lean"):
        if evaluate(lean, proofs):
            raise AssertionError(f"{proofs} has no comparison")
        print(f"Lean checked the theorems of {proofs}")
    if args.export is not None:
        args.export.write_text("\n".join(exported) + "\n")


if __name__ == "__main__":
    main()
