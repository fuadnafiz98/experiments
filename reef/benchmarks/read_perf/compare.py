"""Fail when both candidate tails exceed the faster reference plus its measured spread."""

import json
import sys
from pathlib import Path


def pair(directory):
    runs = [json.loads((Path(directory) / f"run-{n}.json").read_text()) for n in range(2)]
    for run in runs:
        if run["dropped"] or run["mixed"]["errors"]:
            raise ValueError(f"{directory}: dropped arrivals or changed responses")
    return runs


def compare(reference, candidate):
    failures = []
    for name in ("count", "ann", "bm25", "metadata", "mixed"):
        first, second = sorted(run[name]["p(99)"] for run in reference)
        new = [run[name]["p(99)"] for run in candidate]
        noise = second - first
        print(f"{name}: baseline {first:.2f}–{second:.2f} ms, gap {noise:.2f}, candidate {new}")
        if min(new) > second:
            failures.append(name)
    return failures


if __name__ == "__main__":
    failed = compare(pair(sys.argv[1]), pair(sys.argv[2]))
    if failed:
        sys.exit("p99 regression: " + ", ".join(failed))
