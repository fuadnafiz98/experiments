# Docker Confiner · experiment report

See [Desktop alternatives and controller trial](ALTERNATIVES.md) for the replacement experiment.

Start by measuring launch with no application workload. If Windows slows before any container starts, per-container limits alone cannot fix the launch problem. The Windows cause remains unknown. No Windows settings were changed.

## What ran

Linux x86-64 cloud runner, Docker CLI 29.9.2, Compose 2.40.3, outer cgroup allowance of two CPUs and 8 GiB. Compose configuration validated. PowerShell and Docker Desktop were unavailable, so the recorder and Windows behavior remain unverified.

One warm-up followed by six disposable Alpine runs hashing 256 MiB of zeros with networking disabled. Times include container creation and removal. All checksums matched. See results.csv and bench.py.

| Requested CPUs | Median seconds | Range | Reported cpu.max |
|---|---:|---:|---|
| 1 | 1.207 | 1.186–1.213 | 200000 100000 |
| 0.5 | 1.175 | 1.163–1.237 | 200000 100000 |

The ranges overlap. Neither setting showed the expected CPU quota in the visible cgroup. All runs reported 8589934592 bytes and unlimited PIDs despite requests for 128 MiB and 64 processes. The visible values match the outer environment. These results cannot establish enforcement or predict Windows performance. No memory exhaustion or process stress was attempted. Verify actual limits before relying on them.

## Which change to try first

- **Slow login only.** Disable automatic Desktop startup and launch on demand. Check for automatically restarting services. Enable Resource Saver for idle CPU use. On WSL 2 it can pause the engine while the shared VM retains memory.
- **Low available RAM and sustained paging.** Check other WSL distributions. On a 16 GiB, eight-logical-processor machine, a trial ceiling of 6 GB and four processors may leave more room for Windows. Test memory first, then CPU only if saturated. Smaller systems or large builds need separate sizing. If memory stays high after builds, check WSL's autoMemoryReclaim setting and version before changing it.
- **High disk activity.** Keep Linux source trees under ~/src in WSL and use named volumes for Linux database data. Check free space and Docker disk usage before any cleanup. Bound logs for noisy services. Avoid blanket pruning, deleting VHDX files or disabling antivirus.
- **One busy service.** Apply Compose limits to that service based on its measured peaks. The included compose.yaml is a tiny probe. Its 128 MiB no-swap limit can kill a real app. CPU limits may slow builds and service limits do not cover the whole build engine.
- **Network loss, freezes or crashes.** Record the exact time, error and VPN state. Check Reliability Monitor and Desktop diagnostics. For network loss compare DNS resolution and routes before and after launch. For crashes stop load testing and collect the Windows stop code.

### Optional WSL trial

Back up %UserProfile%\.wslconfig if present. Merge only the selected line into the existing section. These settings affect all WSL 2 distributions.

```ini
[wsl2]
memory=6GB
# processors=4
```

Save work in all distributions, quit Desktop, then run `wsl --shutdown` only when safe to stop every WSL session. Relaunch Desktop. Restore the original file or remove only the added settings and repeat the shutdown to roll back.

[WSL configuration](https://learn.microsoft.com/windows/wsl/wsl-config) · [Resource Saver](https://docs.docker.com/desktop/use-desktop/resource-saver/) · [Docker WSL guidance](https://docs.docker.com/desktop/features/wsl/best-practices/) · [Resource limits](https://docs.docker.com/engine/containers/resource_constraints/)

## Desktop preview

See [Windows build, setup and test results](desktop/README.md). The desktop build supersedes the Python prototype for interactive use.

## Multi-container tests in preview 0.2

See [load results and comparison](desktop/PERFORMANCE.md) and [installation](desktop/README.md).
