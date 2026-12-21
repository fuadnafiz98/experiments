"""Measure Python allocations during indexed recall sampling. See HANDOFF.md."""

import random
import sqlite3
import struct
import tracemalloc
from contextlib import closing

from reef import ivf, recall


def measure(count, seed=123, draws=25):
    """Populate an in-memory sidecar, then measure only the sampler."""
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(ivf.DDL)
        db.execute("INSERT INTO ivf_state VALUES ('x','vector',?)", (count,))
        db.executemany(
            "INSERT INTO vectors VALUES ('x','vector',?,?)",
            ((str(i), struct.pack("<f", i)) for i in range(count)),
        )
        db.execute("INSERT INTO ivf SELECT name,col,0,0,key FROM vectors")
        random.seed(seed)
        tracemalloc.start()
        try:
            actual = recall._sidecar_sample(db, "x", draws)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    # String keys sort lexically. Compare every draw with the original list-based algorithm.
    expected = random.Random(seed).choices(sorted(map(str, range(count))), k=draws)
    assert actual == [[float(key)] for key in expected]
    print(f"{count:,} vectors, {draws} matching draws, {peak:,} peak bytes")


if __name__ == "__main__":
    for size in (1_000, 100_000):
        measure(size)
