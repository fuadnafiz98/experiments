"""Print the tables of README.md from the raw outputs: python docs/reports/r10/baseline/table.py [raw dir]"""

import json
import statistics
import sys
from pathlib import Path

# Milliseconds the application measured at small and at full scale, and the finding's number.
FINDINGS = {
    "newest_in34": (1, 10, 46),
    "bm25_word": (1, None, 17),
    "bm25_word_in34": (None, None, None),
    "bm25_selective_word_in34": (1, 14, 58),
    "bm25_word_all_matches": (4, 10, 72),
    "bm25_sentence": (2, 10, 33),
    "bm25_sentence_in34": (2, 1100, 10500),
    "bm25_two_common_in34": (2, 23, 10800),
    "bm25_single_eq": (3, None, 40),
    "bm25_and_single_eq": (3, None, 10000),
    "bm25_and_two_eq": (3, None, 10000),
    "word_newest_in34": (4, 1000, 9900),
    "word_rare_newest_in34": (4, 1100, 10300),
    "phrase_newest_in34": (4, 1100, 11200),
    "word_count_in34": (4, 1000, 16900),
    "word_count_per_channel": (4, 1000, 9800),
    "word_count_distinct": (4, 1200, 10900),
    "bm25_prefix": (8, 1050, 10400),
    "fuzzy_filter": (8, 170, 1600),
    "scan_floor": (None, None, None),
    "bm25_highlight": (9, 1100, 10200),
    "bm25_per_thread": (10, 1100, 10400),
    "bm25_decay_in34": (11, 1300, 15400),
    "bm25_boost_in34": (11, 1200, 15000),
    "bm25_phrase_boost_in34": (11, 2400, 26300),
    "bm25_fuzzy_in34": (11, 1100, 7800),
    "multi_four_counts": (12, 4200, 30000),
    "group_person_in34": (14, 48, 406),
    "group_person_month_in34": (14, 68, 548),
    "group_day_in34": (14, 111, 830),
    "count_distinct_in34": (14, 54, 510),
    "group_array_in34": (14, 54, 722),
    "newest_notcontains": (14, 57, 614),
    "order_two_keys": (14, 122, 812),
    "ann_10": (6, 76, 773),
    "ann_10_in34": (6, 79, 635),
    "ann_100_in34": (6, 126, None),
    "ann_100_ties": (6, 640, 695),
    "ann_20_one_channel": (6, 38, 970),
}
OVERLAP = {  # Finding 1: answers per second of newest_in34 by number of clients.
    "small": {1: 101, 2: 28, 4: 2.9, 8: 2.9},
    "full": {1: 21, 2: 3.5, 4: 0.4, 8: 0.3},
}
EDITS = {  # Finding 7 and 13: seconds of the edit.
    "delete_channel": (1.5, 12.3),
    "patch_channel": (2.8, 17.0),
    "delete_older": (3.5, 25.0),
    "ascii_folding": (5.6, 44.6),
}
SCALES = ("small", "full")


def load(raw, name):
    """One raw output, or None before it was measured."""
    path = raw / f"{name}.json"
    return json.loads(path.read_text()) if path.exists() else None


def number(value):
    """A short decimal."""
    return "" if value is None else f"{value:.3g}" if value < 100 else f"{value:,.0f}"


def table(headers, rows):
    """Print a Markdown table."""
    for row in (headers, ["---"] * len(headers), *rows):
        print("| " + " | ".join(str(cell) for cell in row) + " |")
    print()


def shapes(raw):
    """Median over rounds of each shape's p50 beside the finding."""
    runs = {
        s: [json.loads(path.read_text()) for path in sorted(raw.glob(f"chat-{s}-*.json"))]
        for s in SCALES
    }
    rows = []
    for name, (finding, *theirs) in FINDINGS.items():
        row = [f"`{name}`", finding or "none"]
        for scale, value in zip(SCALES, theirs):
            ours = statistics.median(run[name]["p50"] for run in runs[scale] if name in run)
            ratio = f"{ours / value:.2f}" if value else ""
            # The request ended at the 30 s time limit, so its true time is unknown.
            stopped = any(run[name]["timeouts"] for run in runs[scale] if name in run)
            row += [number(value), number(ours) + (" (503)" if stopped else ""), ratio]
        rows.append(row)
    heads = ["finding", "today", "ratio"]
    table(
        ["Shape", "Finding", *(f"{s} {h}, ms" if h != "ratio" else h for s in SCALES for h in heads)],
        rows,
    )


def overlap(raw):
    """The sweep, one table per scale."""
    for scale in SCALES:
        cells = load(raw, f"sweep-{scale}") or []
        found = {(c["shape"], c["clients"], c["max_concurrent_queries"]): c for c in cells}
        print(f"{scale}: answers per second (429 answers, other errors in brackets)\n")
        rows = []
        for shape in dict.fromkeys(c["shape"] for c in cells):
            for clients in (1, 2, 4, 8):
                row = [f"`{shape}`", clients]
                for limit in (1, 2, 4, 8):
                    c = found[shape, clients, limit]
                    failed = c["busy_429"] or c["other_errors"]
                    row.append(
                        number(c["answers_per_second"])
                        + (f" ({c['busy_429']}, {c['other_errors']})" if failed else "")
                    )
                c = found[shape, clients, 8]
                row += [number(c["p50_ms"]), number(c["voluntary_switches_per_40_answers"])]
                row.append(number(OVERLAP[scale][clients]) if shape == "newest_in34" else "")
                rows.append(row)
        limits = [f"limit {n}" for n in (1, 2, 4, 8)]
        extra = ["p50 ms at 8", "voluntary switches per 40 answers at 8", "finding, per second"]
        table(["Shape", "Clients", *limits, *extra], rows)


def intervals(raw):
    """Answers per second with four clients (and one) by interpreter switch interval."""
    for scale in SCALES:
        rows = {}
        names = ["0.005", "0.001", "0.0001", "0.00001"]
        for name in names:
            for c in load(raw, f"interval-{scale}-{name}") or []:
                rows.setdefault((c["shape"], c["clients"]), []).append(number(c["answers_per_second"]))
        print(f"{scale}: answers per second by switch interval in seconds\n")
        table(["Shape", "Clients", *names], [[f"`{s}`", n, *cells] for (s, n), cells in rows.items()])


def abandoned(raw):
    """One-word BM25 after requests whose clients left."""
    rows = []
    for scale in SCALES:
        for count in (1, 5):
            if r := load(raw, f"abandon-{scale}-{count}"):
                busy = statistics.median(item["busy_seconds_after"] for item in r["after"])
                rows.append([scale, count, r["alone_p50_ms"], r["after_p50_ms"], number(busy)])
    table(["Scale", "Abandoned", "Alone, ms", "After, ms", "Server busy afterwards, s"], rows)


def writes(raw):
    """Medians over repeats of the write probes."""
    for scale in SCALES:
        runs = load(raw, f"write-{scale}") or []
        groups = {}
        for run in runs:
            groups.setdefault((run["probe"], run["searching"]), []).append(run)

        def middle(group, read):
            return number(statistics.median(read(run) for run in group))

        rows = []
        for (name, searching), group in groups.items():
            if name == "batches":
                continue
            row = [f"`{name}`", group[0]["rows"], "yes" if searching else "no"]
            row.append(number(EDITS[name][SCALES.index(scale)]))
            row.append(middle(group, lambda run: run["seconds"]))
            for phase in ("locked", "scan", "index", "index_text", "commit"):
                row.append(middle(group, lambda run, phase=phase: run["phases"].get(phase, 0)))
            row.append(middle(group, lambda run: run["posts_during"]["slowest_ms"] / 1000))
            row.append(sum(len(run["posts_during"]["failed"]) for run in group))
            rows.append(row)
        print(f"{scale}: seconds, median of {len(next(iter(groups.values()), []))}\n")
        heads = "Edit,Rows,Searching,Finding,Request,Lock held,Scan,Index,of it text,Commit"
        table([*heads.split(","), "Slowest post", "Failed posts, all repeats"], rows)
        for (name, searching), group in groups.items():
            if name == "batches":
                rate = middle(group, lambda run: run["rows_per_second"])
                print(f"batches, {'with' if searching else 'without'} a search: {rate} rows per second")
        print()
    for run in load(raw, "write-full-interval-0.00001") or []:
        print(
            "batches, interval 0.00001, searching",
            run["searching"],
            run["rows_per_second"],
            "rows per second",
        )
    print()


def questions(raw):
    """The remaining probes."""
    if found := load(raw, "connections"):
        table(
            ["Operation, p50 ms", *found],
            [[f"`{op}`", *(found[v][op]["p50_ms"] for v in found)] for op in found["today"]],
        )
    rows = [
        [r["vectors"], r["dims"], r["first_ms"], r["p50_ms"], r["microseconds_per_vector"]]
        for dims in (384, 512)
        for r in load(raw, f"vectors-{dims}") or []
    ]
    table(["Vectors", "Dimensions", "First, ms", "p50, ms", "Microseconds per vector"], rows)
    if found := load(raw, "interpreter"):
        keys = ["read", "threads", "reads_per_second", "voluntary_switches_per_read"]
        table(keys, [[r[k] for k in keys] for r in found[1:]])
    if found := load(raw, "memory"):
        table(["Step", "VmRSS, MiB", "RssAnon, MiB"], [[k, *v.values()] for k, v in found.items()])


if __name__ == "__main__":
    directory = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "raw"
    for part in (shapes, overlap, intervals, abandoned, writes, questions):
        print(f"## {part.__name__}\n")
        part(directory)
