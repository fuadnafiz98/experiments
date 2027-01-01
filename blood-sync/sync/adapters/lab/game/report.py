#!/usr/bin/env python3
"""report.py: the tables in README.md, from ../results/game. Each cell is the lowest and highest run."""
import collections, json, pathlib

folder = pathlib.Path(__file__).parent / "../results/game"
def read(name):
    path = folder / name
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
def span(values, digits=1): return f"{min(values):.{digits}f} to {max(values):.{digits}f}"

groups = collections.defaultdict(list)
for row in read("race.jsonl"):
    assert row["bad"] == 0 and row["exit"] == 0, row
    groups[row["scene"], row["players"], row["server"]].append(row)
print("| World | Players | Server | Tick p50, ms | Tick p99, ms | Own CPU per tick, ms | All CPU per tick, ms | Late p50, ms | Late p99, ms | Shutdown, ms | Memory, MiB |\n| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
for (scene, players, server), rows in groups.items():
    f = lambda key, by=1000, digits=1: span([r[key] / by for r in rows], digits)
    print(f"| {scene} | {players:,} | {server} | {f('workP50Us')} | {f('workP99Us')} | {f('userMs', 150, 2)} | {span([(r['userMs'] + r['systemMs']) / 150 for r in rows])} | {f('lateP50Us')} | {f('lateP99Us')} | {f('leavingMs', 1, 0)} | {f('rssMiB', 1)} |")

groups = collections.defaultdict(list)
for row in read("rules.jsonl"): groups[row["grid"], row["code"], row["build"]].append(row["run"])
print("\n| World | Code | Build | Tick p50, µs | Tick p99, µs | Output |\n| --- | --- | --- | ---: | ---: | --- |")
for (grid, code, build), runs in groups.items():
    print(f"| {grid} | {code} | {build} | {span([r['p50Us'] for r in runs], 0)} | {span([r['p99Us'] for r in runs], 0)} | {'/'.join(sorted({r['hash'] for r in runs}))} |")
