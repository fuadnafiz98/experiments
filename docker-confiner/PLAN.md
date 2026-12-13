# Windows experiment plan

Target Docker Desktop running Linux containers on WSL 2. Confirm the engine in Desktop settings first. Hyper-V uses Desktop's VM controls. Windows containers require separate tests.

1. Record Windows build, RAM, logical processors, Desktop version, backend, WSL version (`wsl --version`), running distributions (`wsl -l -v`), free space on the Docker data drive and symptoms. Keep power mode, apps, VPN and workload fixed. Save work before testing. Stop if Windows becomes unstable.
2. With Desktop quit, run `.\Measure-Desktop.ps1 -Trial baseline` from PowerShell in this folder. Open Desktop at the prompt. Leave it idle. Record ready time, symptoms and timestamps. After sampling, check `docker ps`, `docker stats --no-stream` and `docker system df`. A stack with restart policies can start with the engine. If so, label the trial accordingly and compare with those services stopped when safe.
3. Pick one change from REPORT.md based on the symptom. Repeat with `.\Measure-Desktop.ps1 -Trial candidate`. Compare the first minute, launch peak and final two minutes separately. Repeat each condition three times in alternating order with equivalent starting states. Compare median ready time, minimum available memory, sustained CPU, disk queue and symptoms. VM working set includes other VMs and cache. Page reads and queue length alone cannot establish memory pressure.
4. Separately time the same build and test suite with warm caches. Compare equivalent clean checkouts on NTFS and in the WSL home directory if file I/O is suspect. Keep dependency versions and volume contents equivalent. Never benchmark on the only copy of a database.
5. Verify limits using `docker compose run --rm probe` here. On cgroup v2 expect quota/period = 0.5, 134217728 bytes and 64 processes. With Python 3, run `py bench.py > windows.csv` for the CPU comparison. Use the local Desktop context. A remote engine measures another machine.
6. Keep a change only if responsiveness improves consistently, tests pass, no OOM kills occur and median workload time stays within an initial 10% slowdown budget. Otherwise revert before the next trial. Recheck after Desktop or WSL upgrades.

## Toolkit roadmap

First add automatic CSV comparisons and a symptom timestamp button. Next generate a preview of per-service Compose changes and verify effective limits after launch. Keep global WSL changes opt-in with a backup, diff and restore path. Avoid background polling that wakes Desktop. Treat container limits as resource controls, never a security boundary for untrusted workloads.
