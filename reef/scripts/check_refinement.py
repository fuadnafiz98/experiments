"""Compare Lean models with production writes and query admission."""

import itertools
import os
import subprocess
import tempfile
from pathlib import Path

from reef.admission import QueryBusy, QueryGate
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


def main():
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
                    if actual != expected[count]:
                        raise AssertionError(
                            f"{initial=} {trace=} Lean={expected[count]} SQLite={actual}"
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
        count += 1
    print(f"Lean and the Python query gate agree on {count} traces")


if __name__ == "__main__":
    main()
