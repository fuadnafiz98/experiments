"""Simulate the compare.py latency gate from measured run-to-run spread.

Seeded and offline: nothing is timed. RUNS holds the clean per-run k6 results
(p50, p95, p99 in ms for count, ann, bm25, metadata, mixed) from the per-run
table in docs/history/reports/r5/r5-perf.md: 20 candidate runs in 10 invocations and 14
base runs in 8 invocations (the four collapsed base runs are left out).

Model, per revision and in log space: a simulated invocation (one server, as
in CI) draws one invocation offset, then each of its runs adds the residual of a
measured run drawn with replacement (that run minus the revision median). Whole
vectors are drawn, so operations and percentiles keep their correlation and the
skew of the tails. Offsets are the measured invocation means minus the median,
scaled down per metric so their variance excludes the run noise in a two-run
mean (one-way random-effects moments). A residual still contains its own
invocation's offset, so the offset model is conservative; "runs only" drops the
offsets and treats all runs as exchangeable.

Run: python -m benchmarks.read_perf.gate_sim [--runs 5] [--trials 20000]
"""

import argparse
import math
import random
import statistics

from benchmarks.read_perf.compare import MARGINS, OPERATIONS, regressed

STATS = ("p(50)", "p(95)", "p(99)")
RUNS = {
    "base-1": [
        (
            (32.66, 45.23, 78.39),
            (7.71, 13.61, 41.16),
            (10.04, 25.04, 48.7),
            (4.89, 8.19, 10.79),
            (9.37, 37.42, 55.16),
        ),
        (
            (33.62, 59.78, 111.73),
            (8.15, 30.11, 79.9),
            (10.51, 21.85, 48.91),
            (5.13, 7.85, 10.3),
            (9.68, 39.16, 85.64),
        ),
    ],
    "base-2": [
        (
            (30.99, 36.73, 77.57),
            (7.51, 11.17, 39.64),
            (9.32, 13.01, 42.37),
            (4.7, 6.11, 7.68),
            (8.56, 33.83, 45.97),
        ),
    ],
    "base-3": [
        (
            (30.5, 39.32, 66.89),
            (7.01, 9.4, 28.59),
            (9.2, 35.3, 40.83),
            (4.33, 6.06, 11),
            (8.65, 33.15, 46.82),
        ),
        (
            (32.19, 45.58, 81.35),
            (7.65, 16.34, 47.38),
            (10, 23.87, 49.59),
            (4.89, 7.23, 9.29),
            (9.09, 38.68, 65.73),
        ),
    ],
    "base-5": [
        (
            (33.35, 58.48, 87.86),
            (8.3, 27.57, 52.29),
            (10.51, 24.73, 52.64),
            (5.36, 8.99, 13.73),
            (9.48, 39.16, 65.48),
        ),
        (
            (33.21, 43.09, 76.6),
            (7.85, 13.3, 38.57),
            (10.06, 17.27, 48.36),
            (4.92, 7.66, 11.22),
            (9.1, 37.4, 52.98),
        ),
    ],
    "base-6": [
        (
            (31.14, 39.51, 67.78),
            (7.24, 13.45, 39.29),
            (9.37, 15.76, 39.46),
            (4.54, 7.11, 9.68),
            (8.72, 35.25, 47.42),
        ),
        (
            (32.56, 46.54, 143.66),
            (7.7, 14.18, 75.74),
            (9.75, 39.92, 66.08),
            (4.89, 9.13, 13.29),
            (9.35, 39.6, 85.19),
        ),
    ],
    "base-7": [
        (
            (30.61, 37.63, 78.76),
            (6.79, 22.73, 41.62),
            (8.8, 12.91, 34.33),
            (4.3, 6.09, 7.32),
            (8.31, 33.53, 57.48),
        ),
        (
            (31.03, 41.82, 94.24),
            (7.21, 19.55, 61.15),
            (9.3, 35.9, 49.09),
            (4.46, 6.32, 9.95),
            (8.67, 35.39, 73.21),
        ),
    ],
    "base-8": [
        (
            (31.24, 38.9, 49.36),
            (7.16, 11.34, 34.26),
            (9.04, 31.9, 35.74),
            (4.33, 6.37, 8.06),
            (8.52, 34.39, 39.53),
        ),
        (
            (30.92, 37.05, 50.83),
            (6.67, 10.76, 33.89),
            (9, 14.88, 39.13),
            (4.09, 6.52, 7.3),
            (8.36, 34.05, 40.66),
        ),
    ],
    "base-10": [
        (
            (33.14, 53.14, 86.25),
            (7.97, 25.9, 58.25),
            (10.38, 18.31, 54.91),
            (5.04, 7.5, 14.42),
            (9.71, 38.62, 74.28),
        ),
    ],
    "cand-1": [
        (
            (6.56, 9.82, 33),
            (9.24, 13.67, 15.88),
            (9.22, 13.55, 40.28),
            (5.54, 8.06, 9.24),
            (8.15, 12.37, 18.15),
        ),
        (
            (5.57, 8, 11.26),
            (7.85, 9.9, 11.14),
            (7.82, 9.92, 34.77),
            (4.66, 6.37, 8.2),
            (7.19, 9.45, 13.26),
        ),
    ],
    "cand-2": [
        (
            (5.31, 7.39, 15.58),
            (7.65, 9.68, 11.98),
            (8, 11.48, 37.39),
            (4.49, 5.91, 7.84),
            (6.83, 9.59, 12.7),
        ),
        (
            (5.01, 6.79, 15.47),
            (7.13, 8.74, 10.24),
            (7.47, 9.58, 25.69),
            (4.16, 5.24, 7.21),
            (6.65, 8.67, 10.44),
        ),
    ],
    "cand-3": [
        (
            (6.47, 10.95, 16.76),
            (9.18, 14.25, 48.52),
            (9.35, 13, 18.12),
            (5.38, 8.09, 9.05),
            (8.23, 12.58, 18.02),
        ),
        (
            (6.32, 8.67, 23.92),
            (9.26, 12.89, 16.27),
            (9.37, 13.69, 53.71),
            (5.34, 7.94, 14.2),
            (8.22, 12.04, 20.16),
        ),
    ],
    "cand-4": [
        (
            (5.78, 8.66, 13.78),
            (8.38, 11.25, 25.88),
            (8.42, 11.9, 39.94),
            (5.11, 7.49, 8.42),
            (7.67, 10.72, 17.19),
        ),
        (
            (5.73, 8.18, 9.9),
            (8.17, 11.6, 14.11),
            (8.43, 13.26, 41.28),
            (4.96, 6.86, 8.02),
            (7.46, 10.67, 26.72),
        ),
    ],
    "cand-5": [
        (
            (6.41, 10.02, 17.92),
            (9.6, 14.5, 46.06),
            (9.44, 13.23, 27.16),
            (5.6, 8.21, 11.18),
            (8.25, 12.52, 19.27),
        ),
        (
            (5.71, 7.78, 12.84),
            (8.12, 10.6, 23.24),
            (8.13, 10.24, 21.3),
            (4.86, 7.08, 8.46),
            (7.43, 9.66, 13.14),
        ),
    ],
    "cand-6": [
        (
            (5.28, 8.15, 10.21),
            (7.49, 11.91, 15.31),
            (7.36, 10.84, 29.98),
            (4.37, 6.3, 7.68),
            (6.78, 9.95, 14.59),
        ),
        (
            (5.46, 9.08, 13.37),
            (7.72, 11.1, 16.64),
            (7.67, 11.28, 14.72),
            (4.64, 7.39, 8.91),
            (6.93, 10.03, 14.79),
        ),
    ],
    "cand-7": [
        (
            (5.41, 8.43, 14.22),
            (7.81, 11.14, 12.42),
            (7.91, 12.79, 40.8),
            (4.71, 8.01, 11.73),
            (7.13, 10.97, 16.27),
        ),
        (
            (5.59, 8.45, 11.07),
            (8.16, 11.57, 25.64),
            (8.23, 13.14, 36.72),
            (4.86, 6.94, 7.81),
            (7.28, 10.97, 20.62),
        ),
    ],
    "cand-8": [
        (
            (6.53, 9.48, 21.16),
            (9.17, 13.46, 16.47),
            (9.3, 13.33, 50.88),
            (5.52, 8.47, 11.22),
            (8.26, 12.77, 27.55),
        ),
        (
            (4.97, 7.91, 9.47),
            (7.36, 10.78, 12.43),
            (7.73, 11.7, 35.3),
            (4.2, 7.31, 8.41),
            (6.58, 10.32, 13.24),
        ),
    ],
    "cand-9": [
        (
            (5.6, 8.8, 13.32),
            (8.47, 12.02, 20.22),
            (8.5, 12.92, 24.58),
            (5.02, 7.81, 9.22),
            (6.89, 11.31, 16.5),
        ),
        (
            (6.46, 9.23, 11.89),
            (9.12, 12.26, 15.35),
            (9.2, 13, 46.65),
            (5.48, 7.79, 8.9),
            (8.23, 11.79, 24.94),
        ),
    ],
    "cand-10": [
        (
            (5.94, 8.98, 15.43),
            (8.45, 14.68, 32.18),
            (8.23, 16.39, 38.29),
            (4.99, 8.65, 11.16),
            (7.34, 12.39, 29.47),
        ),
        (
            (6.16, 9.5, 11.17),
            (8.95, 11.96, 14.34),
            (8.71, 13.18, 55.48),
            (5.26, 8.43, 15.13),
            (7.34, 11.58, 24.16),
        ),
    ],
}


def model(prefix, offsets=True):
    """Return the median, invocation effects and run residuals of a revision."""
    groups = [
        [[math.log(v) for op in run for v in op] for run in runs]
        for name, runs in RUNS.items()
        if name.startswith(prefix)
    ]
    flat = [run for group in groups for run in group]
    center = [statistics.median(column) for column in zip(*flat, strict=True)]
    effects = [
        [statistics.mean(column) - c for column, c in zip(zip(*g, strict=True), center, strict=True)]
        for g in groups
    ]
    within = [[(a - b) / math.sqrt(2) for a, b in zip(*g, strict=True)] for g in groups if len(g) == 2]
    residuals = [[v - c for v, c in zip(run, center, strict=True)] for run in flat]
    if not offsets:
        return center, [[0.0] * len(center)], residuals
    return center, shrink(effects, within, [len(g) for g in groups]), residuals


def shrink(effects, within, sizes):
    """Scale invocation effects so their variance excludes the run noise in each mean."""
    scales = []
    for column, noise in zip(zip(*effects, strict=True), zip(*within, strict=True), strict=True):
        total = statistics.fmean(e * e for e in column)
        run = statistics.fmean(w * w for w in noise) * statistics.fmean(1 / n for n in sizes)
        scales.append(math.sqrt(max(0.0, 1 - run / total)) if total else 0.0)
    return [[e * s for e, s in zip(effect, scales, strict=True)] for effect in effects]


def invocation(rng, fitted, runs, shift):
    """Draw one simulated invocation of k6 summaries."""
    center, effects, residuals = fitted
    effect = rng.choice(effects)
    out = []
    for _ in range(runs):
        noise = rng.choice(residuals)
        values = [math.exp(c + e + r) for c, e, r in zip(center, effect, noise, strict=True)]
        out.append(
            {
                name: {
                    stat: values[3 * i + j] * shift.get((name, stat), 1) for j, stat in enumerate(STATS)
                }
                for i, name in enumerate(OPERATIONS)
            }
        )
    return out


def failures(base, new):
    """Return the checks the gate would fail."""
    return {
        (name, stat)
        for name in OPERATIONS
        for stat in STATS
        if regressed(
            statistics.median(r[name][stat] for r in base),
            statistics.median(r[name][stat] for r in new),
            stat,
        )
    }


def rate(rng, fitted, args, shift=None, check=None):
    """Fraction of simulated jobs that fail, or that fail on one operation."""
    hits = 0
    for _ in range(args.trials):
        failed = failures(
            invocation(rng, fitted, args.runs, {}), invocation(rng, fitted, args.runs, shift or {})
        )
        hits += bool(failed) if check is None else any(name == check for name, _ in failed)
    return hits / args.trials


def old_rule(rng, fitted, trials=20000):
    """Job failure rate of the previous rule: both candidate p99 above both baseline p99."""
    hits = 0
    for _ in range(trials):
        base, new = invocation(rng, fitted, 2, {}), invocation(rng, fitted, 2, {})
        hits += any(
            min(r[name]["p(99)"] for r in new) > max(r[name]["p(99)"] for r in base)
            for name in OPERATIONS
        )
    return hits / trials


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--trials", type=int, default=20000)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    cand, base = model("cand"), model("base")
    print(f"{args.runs} runs per side, {args.trials} trials, margins {MARGINS}")
    for label, fitted in [
        ("candidate spread with invocation offsets", cand),
        ("candidate spread, runs only", model("cand", offsets=False)),
        ("base spread with invocation offsets", base),
    ]:
        print(f"identical code, {label}: job fails {rate(rng, fitted, args):.2%}")
    print(f"old two-run rule, identical code, candidate spread: job fails {old_rule(rng, cand):.2%}")
    for factor, label, stats in [
        (1.25, "p99", ("p(99)",)),
        (1.5, "p99", ("p(99)",)),
        (2.0, "p99", ("p(99)",)),
        (3.0, "p99", ("p(99)",)),
        (1.25, "p50, p95 and p99", STATS),
        (1.5, "p50, p95 and p99", STATS),
    ]:
        found = [
            f"{name} {rate(rng, cand, args, {(name, s): factor for s in stats}, name):.0%}"
            for name in OPERATIONS
        ]
        print(f"{label} x{factor} on one operation, caught: " + ", ".join(found))


if __name__ == "__main__":
    main()
