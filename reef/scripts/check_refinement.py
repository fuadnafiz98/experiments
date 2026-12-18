"""Compare Lean models with production writes and query admission."""

import argparse
import itertools
import json
import os
import subprocess
import tempfile
from pathlib import Path

from reef.admission import QueryBusy, QueryGate
from reef.aggregate_expr import compile_expression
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
    if args.export is not None:
        args.export.write_text("\n".join(exported) + "\n")


if __name__ == "__main__":
    main()
