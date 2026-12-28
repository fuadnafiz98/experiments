"""Measure threads and the prototype cell by cell in turn, so that other load hits every variant.

From reef/ of a copy with prototype.patch: python .../paired.py full.db paired.json <rounds>
<seconds>. The memory of every process is written to paired.json.memory.
"""

import json
import os
import sys
import threading
import time
from pathlib import Path

from host import busy_seconds, children, family_seconds

from benchmarks.read_perf import sweep
from benchmarks.read_perf.shapes import CHAT_SHAPES, Server, chat_path, percentile

LIMIT, READERS = "REEF_MAX_CONCURRENT_QUERIES", "REEF_READ_PROCESSES"
ARMS = {
    "threads limit 8": {LIMIT: "8"},
    "threads limit 4": {LIMIT: "4"},
    "2 readers": {LIMIT: "8", READERS: "2"},
    "4 readers": {LIMIT: "8", READERS: "4"},
    "4 readers, vectors in parent": {LIMIT: "8", READERS: "4", "VECTORS_IN_PARENT": "1"},
    "4 readers, own vector cache": {LIMIT: "8", READERS: "4", "READER_CACHE": "1"},
}
MEASURES = ("Rss", "Pss", "Private_Dirty")


def mixed(server, seconds):
    """Send newest_in34 from one client while three others send bm25_sentence_in34."""
    stop, fast, slow = time.perf_counter() + seconds, [], []
    jobs = [("newest_in34", fast)] + [("bm25_sentence_in34", slow)] * 3
    threads = [threading.Thread(target=sweep.client, args=(server, s, stop, into)) for s, into in jobs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    times = [1000 * seconds for status, seconds in fast if status == 200]
    return {
        "shape": "newest beside 3 sentences",
        "clients": 4,
        "answers_per_second": round(len(times) / seconds, 2),
        "p50_ms": round(percentile(times, 0.5), 1),
        "p99_ms": round(percentile(times, 0.99), 1),
        "sentences_per_second": round(len(slow) / seconds, 2),
        "busy_429": 0,
    }


def memory(pid):
    lines = Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines()[1:]
    sizes = dict(line.split(":", 1) for line in lines)
    return {name: round(int(sizes[name].split()[0]) / 1024) for name in MEASURES}


def main():
    database, out, rounds, seconds = sys.argv[1], sys.argv[2], int(sys.argv[3]), float(sys.argv[4])
    sweep.cpu_seconds = family_seconds
    cells, servers = [], {}
    with open(out + ".server.log", "w") as log:
        try:
            for number, (arm, settings) in enumerate(ARMS.items()):
                server = Server(database, 19750 + number, log, settings=settings)
                servers[arm] = server.__enter__()
            for server in servers.values():
                for shape in sweep.SHAPES:
                    for _ in range(24 if shape == "newest_in34" else 8):
                        server.request("POST", chat_path(shape), CHAT_SHAPES[shape])
            for turn in range(rounds):
                for shape, clients in [(s, n) for s in sweep.SHAPES for n in (1, 4, 8)] + [("mixed", 4)]:
                    arms = [arm for arm in ARMS if "vector" not in arm or shape == "ann_10"]
                    for arm in arms[turn % 2 :] + arms[: turn % 2]:
                        server, pid = servers[arm], servers[arm].process.pid
                        sweep.settle(pid)
                        busy, used, start = busy_seconds(), family_seconds(pid), time.time()
                        if shape == "mixed":
                            cell = mixed(server, seconds)
                        else:
                            cell = sweep.overlap(server, shape, clients, seconds)
                        wall = time.time() - start
                        cell |= {
                            "arm": arm,
                            "round": turn,
                            "server_cores": round((family_seconds(pid) - used) / wall, 2),
                            "host_cores": round((busy_seconds() - busy) / wall, 2),
                            "load": os.getloadavg()[0],
                            "at": time.strftime("%H:%M:%S", time.gmtime()),
                        }
                        cells.append(cell)
                        Path(out).write_text(json.dumps(cells, indent=1))
            sizes = {}
            for arm, server in servers.items():
                pid = server.process.pid
                sizes[arm] = [memory(process) for process in [pid, *children(pid)]]
            Path(out + ".memory").write_text(json.dumps(sizes, indent=1))
        finally:
            for server in servers.values():
                server.__exit__()


if __name__ == "__main__":
    main()
