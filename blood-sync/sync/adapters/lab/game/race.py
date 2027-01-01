#!/usr/bin/env python3
"""race.py <folder with arena-blood, arena-rust, arena-load> <rounds>: both servers in turn at 30 ticks a second.
The server has core 2 to itself, the players share cores 4-11. One JSON line per run."""
import json, os, subprocess, sys, time

folder, rounds = sys.argv[1], int(sys.argv[2])
SCENES = [("spread", 2000, 64), ("spread", 4000, 90), ("spread", 6000, 110), ("spread", 8000, 128), ("crowd", 1000, 11), ("crowd", 2000, 16), ("crowd", 4000, 23)]
TICKS, port = 150, 9400

def spent(pid):
    """Milliseconds of CPU so far: in its own code, in the kernel."""
    stat = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
    return int(stat[11]) * 10, int(stat[12]) * 10

for turn in range(rounds):
    for name, players, grid in SCENES:
        for which in ("blood", "rust") if turn % 2 == 0 else ("rust", "blood"):
            port += 1
            server = subprocess.Popen(["taskset", "-c", "2", f"{folder}/arena-{which}", "serve", *map(str, (port, players, grid, 30, TICKS))], stdout=subprocess.PIPE, text=True)
            assert server.stdout.readline() == "ready\n"
            began = time.time()
            load = subprocess.Popen(["taskset", "-c", "4-11", f"{folder}/arena-load", str(port), str(players), "8", str(TICKS)], stdout=subprocess.PIPE, text=True)
            assert server.stdout.readline() == "play\n"
            before = spent(server.pid)
            result, after = json.loads(server.stdout.readline()), spent(server.pid)
            _, status, usage = os.wait4(server.pid, 0)
            row = {"server": which, "scene": name, "players": players, "grid": grid, "round": turn, "exit": status, **result, **json.loads(load.communicate(timeout=60)[0]),
                   "userMs": after[0] - before[0], "systemMs": after[1] - before[1], "joiningMs": sum(before), "leavingMs": round((usage.ru_utime + usage.ru_stime) * 1000) - sum(after), "wallMs": round((time.time() - began) * 1000), "rssMiB": round(usage.ru_maxrss / 1024, 1)}
            print(json.dumps(row), flush=True)
