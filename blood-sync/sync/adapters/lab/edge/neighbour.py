import os
import sys
import time

core, share = int(sys.argv[1]), float(sys.argv[2])
os.sched_setaffinity(0, {core})
parent = os.getppid()
while os.getppid() == parent:
    start = time.perf_counter()
    while time.perf_counter() - start < 0.01 * share:
        pass
    if share < 1:
        time.sleep(0.01 * (1 - share))
