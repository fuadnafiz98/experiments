"""Render one or more benchmark result JSON files as Markdown comparison tables."""

import argparse
import json
from pathlib import Path

HOST = ("git_commit", "cpu", "cores", "ram_gb", "python", "numpy", "sqlite", "platform")
CONFIG = ("docs", "dims", "queries", "counts", "seed", "batch", "threads", "duration", "writer_batch")


def flatten(metrics, prefix=""):
    for key, value in metrics.items():
        if isinstance(value, dict):
            yield from flatten(value, f"{prefix}{key}.")
        elif not isinstance(value, list):
            yield prefix + key, value


def cell(value):
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:,.4f}".rstrip("0").rstrip(".") if abs(value) < 10 else f"{value:,.1f}"
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{value:,}"
    return str(value).replace("|", "\\|")


def table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return lines


def render(paths):
    reports = [json.loads(Path(p).read_text()) for p in paths]
    names = [Path(p).stem for p in paths]
    compare = len(reports) == 2
    lines = ["# Reef benchmark results", ""]
    rows = [[f"host.{k}", *(cell(r["host"].get(k)) for r in reports)] for k in HOST]
    rows += [[f"config.{k}", *(cell(r["config"].get(k)) for r in reports)] for k in CONFIG]
    rows += [["total_s", *(cell(r.get("total_s")) for r in reports)]]
    lines += table(["", *names], rows) + [""]
    workloads = list(dict.fromkeys(name for r in reports for name in r["results"]))
    for workload in workloads:
        flat = [dict(flatten(r["results"].get(workload, {}))) for r in reports]
        keys = list(dict.fromkeys(k for f in flat for k in f))
        rows = []
        for key in keys:
            values = [f.get(key) for f in flat]
            row = [key, *map(cell, values)]
            if compare:
                a, b = values
                numeric = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values)
                row.append(f"{b / a:.2f}x" if numeric and a else "-")
            rows.append(row)
        lines += [f"## {workload}", ""]
        lines += table(["metric", *names, *(["B/A"] if compare else [])], rows) + [""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m benchmarks.report", description=__doc__)
    parser.add_argument("results", nargs="+", help="result JSON files, one column each")
    parser.add_argument("--out", help="write Markdown here instead of stdout")
    args = parser.parse_args(argv)
    text = render(args.results)
    if args.out:
        Path(args.out).write_text(text + "\n")
    else:
        print(text)


if __name__ == "__main__":
    main()
