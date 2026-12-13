"""Run with Python 3 and a local Linux Docker engine."""
import subprocess, time, csv, sys
image = "alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f"
def run(cpu):
    args = ["docker","run","--rm","--network","none","--memory","128m",
            "--memory-swap","128m","--pids-limit","64","--cpus",cpu,image,
            "sh","-ec", """cd /sys/fs/cgroup
cat cpu.max memory.max pids.max
dd if=/dev/zero bs=1M count=256 2>/dev/null | sha256sum"""]
    start = time.monotonic()
    lines = subprocess.check_output(args, text=True, timeout=60).splitlines()
    return [cpu, round(time.monotonic()-start,3), *lines]
writer = csv.writer(sys.stdout,lineterminator="\n")
writer.writerow(["requested_cpu","seconds","cpu_max","memory_max","pids_max","checksum"])
run("1")
for cpu in ["1","0.5","0.5","1","1","0.5"]:
    writer.writerow(run(cpu))
    sys.stdout.flush()
