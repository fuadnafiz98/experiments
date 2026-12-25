"""CPU time per answer in the parent, the readers and the clients.

From reef/ of a copy with prototype.patch: python .../cpu.py full.db cpu-3.json <rounds>
"""

import json
import os
import sys
import time
from pathlib import Path

from host import busy_seconds, children

from benchmarks.read_perf import sweep
from benchmarks.read_perf.shapes import CHAT_SHAPES, Server, chat_path

SHAPES = [*sweep.SHAPES, "bm25_word_all_matches"]
SECONDS = 4
database, out, rounds = sys.argv[1], sys.argv[2], int(sys.argv[3])


def pool_of(readers):
    return {"REEF_READ_PROCESSES": str(readers), "READER_CACHE": "1"}


cells = []
with (
    open(out + ".server.log", "w") as log,
    Server(database, 19746, log) as threads,
    Server(database, 19747, log, settings=pool_of(2)) as two,
    Server(database, 19748, log, settings=pool_of(4)) as four,
):
    runs = [
        ("threads", threads, 1),
        ("2 readers", two, 4),
        ("4 readers", four, 4),
        ("4 readers", four, 1),
    ]
    for server in (threads, two, four):
        for shape in SHAPES:
            for _ in range(24):
                server.request("POST", chat_path(shape), CHAT_SHAPES[shape])
    for turn in range(rounds):
        for shape in SHAPES:
            for arm, server, clients in runs:
                pid = server.process.pid
                sweep.settle(pid)

                def used():
                    readers = sum(map(sweep.cpu_seconds, children(pid)))
                    return sweep.cpu_seconds(pid), readers, sum(os.times()[:2])

                before, busy, start = used(), busy_seconds(), time.time()
                cell = sweep.overlap(server, shape, clients, SECONDS)
                wall = time.time() - start
                spent = [after - earlier for after, earlier in zip(used(), before, strict=True)]
                cells.append(
                    {
                        "arm": arm,
                        "shape": shape,
                        "clients": clients,
                        "round": turn,
                        "answers": cell["answers"],
                        "answers_per_second": cell["answers_per_second"],
                        **{
                            f"{who}_ms": round(1000 * seconds / cell["answers"], 2)
                            for who, seconds in zip(("parent", "readers", "clients"), spent, strict=True)
                        },
                        "other_cores": round((busy_seconds() - busy - sum(spent)) / wall, 2),
                        "load": round(os.getloadavg()[0], 2),
                        "at": time.strftime("%H:%M:%S", time.gmtime()),
                    }
                )
                Path(out).write_text(json.dumps(cells, indent=1))
