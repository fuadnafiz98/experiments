"""Compare baseline and candidate read latency over several k6 runs of each.

Usage: python -m benchmarks.read_perf.compare BASELINE_DIR CANDIDATE_DIR

Each directory holds the run-N.json files that run.py writes. Runs with dropped arrivals or response
errors are listed and left out. Per operation, the medians over the valid runs of p50, p95 and p99
are compared, and a check fails only above both the relative margin and the absolute floor in ms of
MARGINS. The exit status is 0 for no regression, 1 for a regression or too few valid candidate runs,
and 3 for too few valid baseline runs.

The margins come from gate_sim.py. With five runs per side, identical code fails about 1% of the
time and an operation that is 1.5 times slower is caught more than 90% of the time. The p99 of a run
varies so much between runs of the same code that its check only catches a tail that triples.
"""

import json
import statistics
import sys
from pathlib import Path

OPERATIONS = ("count", "ann", "bm25", "metadata", "mixed")
MARGINS = {"p(50)": (0.30, 1.0), "p(95)": (0.60, 2.0), "p(99)": (2.00, 5.0)}
MIN_RUNS = 1
SIZED_FOR_RUNS = 5
INVALID_BASELINE = 3


def invalid(run):
    """Return why a k6 summary cannot be used for latency, or None."""
    errors = run.get("mixed", {}).get("errors", 0)
    if run.get("dropped") or errors:
        return f"{run.get('dropped', 0)} dropped arrivals, {errors} errors"
    missing = [name for name in OPERATIONS if "p(99)" not in run.get(name, {})]
    return "missing " + ", ".join(missing) if missing else None


def load(directory):
    """Return the valid runs of a directory, printing every invalid run."""
    files = sorted(Path(directory).glob("run-*.json"), key=lambda p: int(p.stem[4:]))
    valid = []
    for path in files:
        run = json.loads(path.read_text())
        reason = invalid(run)
        if reason:
            print(f"invalid run: {path} ({reason})")
        else:
            valid.append(run)
    return valid


def summary(runs):
    """Median over runs of each run's percentile, per operation and percentile."""
    return {
        (name, stat): statistics.median(run[name][stat] for run in runs)
        for name in OPERATIONS
        for stat in MARGINS
    }


def regressed(base, new, stat):
    """True when new exceeds base by both the relative margin and the floor."""
    relative, floor = MARGINS[stat]
    return new > base * (1 + relative) and new - base > floor


def compare(reference, candidate):
    """Print a table and return the failing (operation, percentile) checks."""
    base, new = summary(reference), summary(candidate)
    print(f"{'operation':<9} {'stat':<5} {'base ms':>8} {'cand ms':>8} {'change':>7}  limit")
    failures = []
    for name, stat in base:
        before, after = base[name, stat], new[name, stat]
        relative, floor = MARGINS[stat]
        bad = regressed(before, after, stat)
        failures += [(name, stat)] if bad else []
        change = after / before - 1 if before else 0
        print(
            f"{name:<9} {stat:<5} {before:8.2f} {after:8.2f} {change:+7.1%}"
            f"  +{relative:.0%} and +{floor:g} ms{'  FAIL' if bad else ''}"
        )
    return failures


def main(reference_dir, candidate_dir):
    """Return the process exit status for one comparison."""
    reference, candidate = load(reference_dir), load(candidate_dir)
    print(f"valid runs: baseline {len(reference)}, candidate {len(candidate)}")
    if len(candidate) < MIN_RUNS:
        print(f"candidate has fewer than {MIN_RUNS} valid runs")
        return 1
    if len(reference) < MIN_RUNS:
        print(f"baseline has fewer than {MIN_RUNS} valid runs; latency not compared")
        return INVALID_BASELINE
    if min(len(reference), len(candidate)) < SIZED_FOR_RUNS:
        print(f"note: margins were sized for {SIZED_FOR_RUNS} valid runs per side")
    failed = compare(reference, candidate)
    if failed:
        print("latency regression: " + ", ".join(f"{n} {s}" for n, s in failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
