#!/usr/bin/env python3
"""race.py <folder from build.sh> <rounds>: the servers in turn at 30 ticks a second.
The server has core 2 to itself, the players share cores 4-11. In "frozen" the server is stopped for 100 ms after a second,
to see whether it gets back on schedule. One JSON line per run."""
import json, os, re, signal, subprocess, sys, time

folder, rounds = sys.argv[1], int(sys.argv[2])
SCENES = [("spread", 2000, 64), ("spread", 4000, 90), ("spread", 6000, 110), ("spread", 6600, 116), ("frozen", 6000, 110), ("crowd", 1000, 11), ("crowd", 2000, 16), ("crowd", 4000, 23)]
ORDER = ["blood", "rust"]
TICKS, port = 150, 9400

def spent(pid):
    """Milliseconds of CPU so far: in its own code, in the kernel."""
    stat = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
    return int(stat[11]) * 10, int(stat[12]) * 10

def peaked(pid):
    """The most memory it has used so far, in MiB."""
    return round(int(re.search(r"VmHWM:\s+(\d+)", open(f"/proc/{pid}/status").read())[1]) / 1024, 1)

for turn in range(rounds):
    for name, players, grid in SCENES:
        for which in ORDER[turn % 2:] + ORDER[:turn % 2]:
            port += 1
            server = subprocess.Popen(["taskset", "-c", "2", f"{folder}/arena-{which}", "serve", *map(str, (port, players, grid, 30, TICKS))], stdout=subprocess.PIPE, text=True)
            assert server.stdout.readline() == "ready\n"
            began = time.time()
            load = subprocess.Popen(["taskset", "-c", "4-11", f"{folder}/arena-load", str(port), str(players), "8", str(TICKS)], stdout=subprocess.PIPE, text=True)
            assert server.stdout.readline() == "play\n"
            before = spent(server.pid)
            if name == "frozen":
                time.sleep(1)
                server.send_signal(signal.SIGSTOP)
                time.sleep(0.1)
                server.send_signal(signal.SIGCONT)
            # The peak from the kernel's own count. `ru_maxrss` starts at the size of this script, which hides a smaller server.
            time.sleep(max(0, began + TICKS / 30 - 0.4 - time.time()))
            peak = peaked(server.pid)
            result, after = json.loads(server.stdout.readline()), spent(server.pid)
            _, status, usage = os.wait4(server.pid, 0)
            row = {"server": which, "scene": name, "players": players, "grid": grid, "round": turn, "exit": status, **result, **json.loads(load.communicate(timeout=60)[0]),
                   "userMs": after[0] - before[0], "systemMs": after[1] - before[1], "joiningMs": sum(before), "leavingMs": round((usage.ru_utime + usage.ru_stime) * 1000) - sum(after), "wallMs": round((time.time() - began) * 1000), "rssMiB": peak}
            print(json.dumps(row), flush=True)
