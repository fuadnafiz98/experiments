import itertools
import json
import statistics
from pathlib import Path

OUT = Path("<scratch>/r5-perf/out")
OPS = ["count", "ann", "bm25", "metadata", "mixed"]


def load(rev):
    runs = []
    for d in sorted(OUT.glob(f"{rev}-*"), key=lambda p: int(p.name.split("-")[1]) if p.is_dir() else 0):
        if not d.is_dir():
            continue
        for n in range(2):
            f = d / f"run-{n}.json"
            if f.exists():
                runs.append((f"{d.name}/r{n}", json.loads(f.read_text())))
    return runs


allb, allc = load("base"), load("cand")


def ok(r):
    return r["dropped"] == 0 and r["mixed"]["errors"] == 0


base = [x for x in allb if ok(x[1])]
cand = [x for x in allc if ok(x[1])]
print("failed runs excluded from stats:", [n for n, r in allb + allc if not ok(r)])
print("## Per-run results (ms)\n")
print("| run | op | p50 | p95 | p99 | errors | samples | dropped |")
print("|---|---|---:|---:|---:|---:|---:|---:|")
for name, r in allb + allc:
    for op in OPS:
        m = r[op]
        print(
            f"| {name} | {op} | {m['p(50)']:.2f} | {m['p(95)']:.2f} | {m['p(99)']:.2f} | {m['errors']} | {m['count']} | {r['dropped']} |"
        )

print("\n## Min / median / max across runs (ms)\n")
print(
    "| op | stat | base min | base med | base max | cand min | cand med | cand max | change of medians |"
)
print("|---|---|---:|---:|---:|---:|---:|---:|---:|")
for op in OPS:
    for st in ["p(50)", "p(95)", "p(99)"]:
        b = [r[op][st] for _, r in base]
        c = [r[op][st] for _, r in cand]
        bm, cm = statistics.median(b), statistics.median(c)
        print(
            f"| {op} | {st} | {min(b):.2f} | {bm:.2f} | {max(b):.2f} | {min(c):.2f} | {cm:.2f} | {max(c):.2f} | {100 * (cm - bm) / bm:+.1f}% |"
        )


def gate(ref, new):
    fails = []
    for op in OPS:
        if min(x[op]["p(99)"] for x in new) > max(x[op]["p(99)"] for x in ref):
            fails.append(op)
    return fails


def pairs(runs):
    return list(itertools.combinations([r for _, r in runs], 2))


print(f"\nruns: base {len(base)}, cand {len(cand)}")
for label, ref, new in [
    ("base->cand", base, cand),
    ("cand->base (reverse)", cand, base),
    ("base->base (A/A)", base, base),
    ("cand->cand (A/A)", cand, cand),
]:
    rp, np_ = pairs(ref), pairs(new)
    total = fail = 0
    per = {op: 0 for op in OPS}
    for a in rp:
        for b in np_:
            if label.endswith("(A/A)") and (
                a[0] is b[0] or a[0] is b[1] or a[1] is b[0] or a[1] is b[1]
            ):
                continue
            total += 1
            f = gate(a, b)
            fail += bool(f)
            for op in f:
                per[op] += 1
    print(f"all-pairs gate {label}: {fail}/{total} combinations fail; per op {per}")


# within-invocation pairs (exactly what CI would do: run-0/run-1 of one invocation)
def inv(runs):
    d = {}
    for name, r in runs:
        d.setdefault(name.split("/")[0], []).append(r)
    return [v for v in d.values() if len(v) == 2]


bi, ci = inv(base), inv(cand)
total = fail = 0
per = {op: 0 for op in OPS}
for a in bi:
    for b in ci:
        total += 1
        f = gate(a, b)
        fail += bool(f)
        for op in f:
            per[op] += 1
print(f"within-invocation pairs base->cand: {fail}/{total} fail; per op {per}")

# claimed improvements: slower run on each revision, per invocation pairing and over medians
print("\n## Slower-run p99 change (PERF.md method) for each base-inv x cand-inv")
for op in OPS:
    ch = [
        100
        * (max(x[op]["p(99)"] for x in b) - max(x[op]["p(99)"] for x in a))
        / max(x[op]["p(99)"] for x in a)
        for a in bi
        for b in ci
    ]
    print(
        f"{op}: min {min(ch):+.1f}% median {statistics.median(ch):+.1f}% max {max(ch):+.1f}% (n={len(ch)})"
    )
