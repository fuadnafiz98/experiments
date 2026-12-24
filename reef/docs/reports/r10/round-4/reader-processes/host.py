"""CPU time of the host, of a server and of the processes it started."""

from pathlib import Path

from benchmarks.read_perf.sweep import cpu_seconds


def busy_seconds():
    """CPU seconds all programs of the host have used."""
    fields = [int(field) for field in Path("/proc/stat").read_text().split("\n")[0].split()[1:9]]
    return (sum(fields) - fields[3] - fields[4]) / 100


def children(pid):
    tasks = Path(f"/proc/{pid}/task").iterdir()
    return [int(child) for task in tasks for child in (task / "children").read_text().split()]


def family_seconds(pid):
    return cpu_seconds(pid) + sum(map(cpu_seconds, children(pid)))
