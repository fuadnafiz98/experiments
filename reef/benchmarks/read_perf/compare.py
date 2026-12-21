"""Compare baseline and candidate read latency over several k6 runs of each.

Usage: python -m benchmarks.read_perf.compare BASELINE_DIR CANDIDATE_DIR

Each directory holds the run-N.json files that run.py writes. A run with dropped
arrivals or response errors (for example HTTP 429 from admission during a stall)
is an invalid run: it is listed and left out. For every operation and for p50,
p95 and p99 the statistic is the median, over the valid runs, of each run's
percentile. A check fails only when the candidate's statistic exceeds the
baseline's by both the relative margin and the absolute floor of its percentile.

Exit status: 0 no regression; 1 a regression, or the candidate has fewer than
MIN_RUNS valid runs; 3 the baseline has fewer than MIN_RUNS valid runs, so
latency was not judged (run.py has already retried one invalid run).

Margins come from benchmarks/read_perf/gate_sim.py, which resamples the 34 clean
per-run results of the r5 review (20 candidate runs, 14 base runs) with a shared
offset per invocation. With 5 valid runs per side (seed 1, 20000 trials):
- identical code fails the job (any of 15 checks) 1.0% of the time with the
  candidate's spread (0.5% if runs are exchangeable). The previous two-run rule
  fails 52% under the same model; the review measured 49%. With the old base's
  spread (bimodal ann and bm25 p95 from queueing behind 35 ms counts) it is 22%.
- one operation slower by 1.5x at p50, p95 and p99 is caught 92-95% of the
  time; by 1.25x, 31-35%.
- a shift of p99 alone is caught 0-4% at 1.5x (0-2% at 1.25x) and about 50% at
  3x. A run's p99 is the second or third slowest of about 162 samples and moves
  up to 4.7x between runs of identical code, so the 2% false-failure target and
  sensitive p99 checks cannot both be met in an 8 minute budget; the margins
  take the low false-failure side and p99 only catches a tail that triples.
"""

import json
import statistics
import sys
from pathlib import Path

OPERATIONS = ("count", "ann", "bm25", "metadata", "mixed")
# (relative margin, absolute floor in ms); a check fails only above both. Ranges
# are max/min over the 20 clean candidate runs of the r5 review. p50 moves up to
# 1.35x between runs and with the whole machine, so 30% and 1 ms. p95 moves up
# to 1.7x, so 60% and 2 ms. p99 moves up to 4.7x, so 200% and 5 ms. The floors
# keep a sub-millisecond move on a 5-9 ms metadata latency from failing.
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
