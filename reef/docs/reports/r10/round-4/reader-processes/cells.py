"""The sweep, with the use of the host by other programs beside each cell.

From reef/: python docs/reports/r10/round-4/reader-processes/cells.py full.db sweep-1.json
"""

import json
import os
import sys
import time
from pathlib import Path

from host import busy_seconds

from benchmarks.read_perf import sweep
from benchmarks.read_perf.shapes import CHAT_SHAPES, Server, chat_path

COUNTS = (1, 2, 4, 8)
database, out = sys.argv[1:3]
cells = []
with open(out + ".server.log", "w") as log:
    for limit in COUNTS:
        settings = {"REEF_MAX_CONCURRENT_QUERIES": str(limit)}
        with Server(database, 19745, log, settings=settings) as server:
            for shape in sweep.SHAPES:
                for _ in range(3):
                    server.request("POST", chat_path(shape), CHAT_SHAPES[shape])
                for clients in COUNTS:
                    sweep.settle(server.process.pid)
                    own, busy, start = sum(os.times()[:2]), busy_seconds(), time.time()
                    cell = sweep.overlap(server, shape, clients, 5)
                    wall = time.time() - start
                    cell |= {
                        "readers": "none",
                        "limit": str(limit),
                        "at": time.strftime("%H:%M:%S", time.gmtime()),
                        "load": os.getloadavg()[0],
                        "host_busy_cores": round((busy_seconds() - busy) / wall, 2),
                        "client_cores": round((sum(os.times()[:2]) - own) / wall, 2),
                        "server_cores": round(cell["cpu_seconds"] / wall, 2),
                    }
                    cells.append(cell)
                    Path(out).write_text(json.dumps(cells, indent=1))
