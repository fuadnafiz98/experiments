"""Print the figures of ../reader-processes.md from raw/: python .../table.py [cells|free|paired|cpu|pool]"""

import json
import statistics
import sys
from pathlib import Path

RAW = Path(__file__).parent / "raw"
AGREE = 0.15
median = statistics.median


def load(name):
    return json.loads((RAW / f"{name}.json").read_text())


def spread(values, places=1):
    """Format the median, with the range where the values differ by more than 15 percent."""
    text = f"{median(values):.{places}f}"
    if max(values) - min(values) > AGREE * median(values):
        text += f" ({min(values):.{places}f} to {max(values):.{places}f})"
    return text


def by(cells, *names):
    groups = {}
    for cell in cells:
        groups.setdefault(tuple(cell[name] for name in names), []).append(cell)
    return groups


def rates(cells):
    return [cell["answers_per_second"] for cell in cells]


def print_cells():
    groups = by(
        [cell for turn in (1, 2, 3) for cell in load(f"sweep-{turn}")], "shape", "limit", "clients"
    )
    agree = 0
    for (shape, limit, clients), cells in groups.items():
        text, busy = spread(rates(cells)), sum(cell["busy_429"] for cell in cells)
        agree += "(" not in text
        print(shape, "limit", limit, "clients", clients, "|", text, f"[{busy}]" if busy else "")
    print(f"{agree} of {len(groups)} cells agree")


def print_free():
    """Print four clients against one, for pairs that left at least 0.7 of a core unused."""
    found = {}
    for path in sorted(RAW.glob("sweep-*.json")):
        cells = {(c["shape"], c["limit"], c["clients"]): c for c in load(path.stem)}
        for (shape, limit, clients), four in cells.items():
            one = cells.get((shape, limit, 1))
            if clients == 4 and one and 4 - four["host_busy_cores"] >= 0.7:
                ratio = four["answers_per_second"] / one["answers_per_second"]
                found.setdefault(shape, []).append((limit, round(ratio, 2), four["server_cores"]))
    for shape, pairs in found.items():
        print(shape, len(pairs), "pairs (limit, ratio, cores of the server):", pairs)


def print_paired():
    """Print ratios taken within a round; `one` is one client of the same variant."""
    groups = by(load("paired"), "shape", "clients", "arm")
    for (shape, clients, arm), cells in groups.items():
        line = [shape, clients, arm, "|", spread(rates(cells))]
        for label, base in (
            ("against threads", (shape, clients, "threads limit 8")),
            ("against one", (shape, 1, arm)),
        ):
            if base in groups:
                ratios = [a / b for a, b in zip(rates(cells), rates(groups[base]), strict=True)]
                line += ["|", label, f"{median(ratios):.2f} ({min(ratios):.2f} to {max(ratios):.2f})"]
        others = median(cell["host_cores"] - cell["server_cores"] for cell in cells)
        line += ["| p50", median(cell["p50_ms"] for cell in cells), f"| other cores {others:.1f}"]
        if "sentences_per_second" in cells[0]:
            line += ["| sentences", median(cell["sentences_per_second"] for cell in cells)]
        print(*line)


def print_cpu():
    """Print the CPU time per answer, and what four cores give at that cost if they do nothing else.

    The ceiling is where parent, readers and clients use up four cores, or the parent uses up one.
    The last figure compares it with one client of the threads in the same runs, taken as one core
    in full use. It takes no account of cores that slow each other down.
    """
    cells = load("cpu-3") + load("cpu-4")
    print("load", min(cell["load"] for cell in cells), "to", max(cell["load"] for cell in cells))
    groups = by(cells, "shape", "arm", "clients")
    for (shape, arm, clients), found in groups.items():
        parts = [
            spread([cell[f"{who}_ms"] for cell in found]) for who in ("parent", "readers", "clients")
        ]
        others = median(cell["other_cores"] for cell in found)
        print(
            shape, arm, clients, "| ms", *parts, f"| {spread(rates(found))}/s | other cores {others:.1f}"
        )
        if arm == "4 readers" and clients == 4:
            most = min(4000 / total_ms(found), 1000 / median(cell["parent_ms"] for cell in found))
            one = 1000 / total_ms(groups[shape, "threads", 1])
            print(f"    at most {most:.0f}/s, {most / one:.1f} times one client of the threads")


def total_ms(cells):
    return median(cell["parent_ms"] + cell["readers_ms"] + cell["clients_ms"] for cell in cells)


def print_pool():
    """Print four clients of a pool against one client of the threads, in the same round.

    The first lines are cpu-3 and cpu-4, during which other programs used about one core. The others
    are pairs of any run in which they used at most half a core.
    """
    print_pairs(("cpu-3", "cpu-4"), 4)
    print("other programs used at most half a core:")
    print_pairs(("cpu-1", "cpu-2", "cpu-3", "cpu-4"), 0.5)


def print_pairs(names, most_others):
    found = {}
    for name in names:
        cells = [cell for cell in load(name) if cell["other_cores"] <= most_others]
        alone = {(c["shape"], c["round"]): c for c in cells if c["arm"] == "threads"}
        for cell in cells:
            one = alone.get((cell["shape"], cell["round"]))
            if one and cell["clients"] == 4:
                found.setdefault((cell["shape"], cell["arm"]), []).append((cell, one))
    for (shape, arm), pairs in found.items():
        ratios = [cell["answers_per_second"] / one["answers_per_second"] for cell, one in pairs]
        print(shape, arm, len(pairs), "pairs |", spread(rates(cell for cell, _ in pairs)), end="/s | ")
        print(f"{median(ratios):.2f} ({min(ratios):.2f} to {max(ratios):.2f})")


TABLES = {
    "cells": print_cells,
    "free": print_free,
    "paired": print_paired,
    "cpu": print_cpu,
    "pool": print_pool,
}
for name in sys.argv[1:] or TABLES:
    print(f"\n== {name}")
    TABLES[name]()
