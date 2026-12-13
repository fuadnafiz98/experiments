# Confiner as a Docker Desktop replacement

**Decision:** Test Rancher Desktop first. Build Confiner as an on-demand Windows controller for an existing Linux engine if the packaged options still interfere with foreground work. Target Linux containers on Windows. Native Windows containers need a separate design.

| Candidate | Why test it | Main trade-off |
|---|---|---|
| Docker Desktop with startup disabled | Baseline with existing integrations | A running stack or the WSL VM may still cause pressure |
| [Rancher Desktop with Moby](https://docs.rancherdesktop.io/ui/preferences/container-engine/general/) | Docker API and CLI, [disable Kubernetes](https://docs.rancherdesktop.io/ui/preferences/kubernetes/) for the trial | Still uses WSL on Windows. Check Compose, contexts and IDE integration |
| [Podman Desktop](https://podman-desktop.io/docs/installation/windows-install) | Compare WSL and Hyper-V providers where supported, especially if WSL itself appears implicated | [Compose uses an external provider](https://docs.podman.io/en/latest/markdown/podman-compose.1.html). Test actual projects and socket-dependent tools |
| Confiner with Docker Engine in WSL 2 | Keep Docker and Compose inside Linux, start the daemon explicitly, avoid a persistent Windows UI | Own upgrades, credentials, networking and lifecycle. WSL resource limits remain shared |
| [Remote Docker over SSH](https://docs.docker.com/engine/security/protect-access/) | Move build and runtime load off Windows entirely | Requires a trusted host, network access and remote source paths for bind mounts |

These are architectural comparisons. No option has measured Windows performance results yet. A desktop replacement will not necessarily resolve a shared WSL, disk or workload problem.

## Prototype trial

Use a disposable Windows test environment with WSL 2, a dedicated Ubuntu distribution named ConfinerLab, [systemd](https://learn.microsoft.com/en-us/windows/wsl/systemd), [Docker Engine and Compose](https://docs.docker.com/engine/install/ubuntu/) installed inside it, and Python 3 on Windows. The controller does not install these prerequisites. [Docker warns about conflicts](https://docs.docker.com/desktop/features/wsl/) between Desktop and directly installed engines. Use separate test environments. Back up application data and verify restores before migrating. Images, volumes and credentials do not move automatically.

For manual startup, inside the dedicated test distro disable automatic startup with `sudo systemctl disable docker.service docker.socket` before a fresh boot. Restore with `sudo systemctl enable docker.service docker.socket`. Use a trusted account with socket access for read commands. Docker group membership grants root-equivalent control. Avoid exposing a TCP daemon.

Run from PowerShell in this folder, adjusting the distro name to match `wsl -l -v`.

~~~powershell
py confiner.py ConfinerLab start --dry-run
py confiner.py ConfinerLab start
py confiner.py ConfinerLab status
py confiner.py ConfinerLab version
py confiner.py ConfinerLab ps
py confiner.py ConfinerLab stats
# Only after checking that workloads can be interrupted
py confiner.py ConfinerLab stop --confirm-stop
~~~

Run project Compose commands inside that distro from the Linux project directory. There is no Windows Docker socket bridge. Status wakes the distro and Docker client commands can activate a listening socket. Stop targets Docker and its socket only. It can interrupt workloads and does not guarantee WSL, containerd or live-restored workloads exit. Verify with `wsl -l -v` and Windows counters. Never shut down unrelated distributions automatically.

## Comparison protocol

Repeat PLAN.md per candidate on equivalent clean Windows installations or restored snapshots. For the controller, launch with the start command at the recorder prompt. Label CSV files with the engine and trial. Use identical project commits, cached images and test data. Record launch to successful server response, first successful localhost request, build time, file watcher behavior, VPN/DNS, IDE connections, idle RAM and CPU, and memory five minutes after stopping. Include foreground responsiveness during the original symptom. Test restore of disposable volume data.

Reject candidates with broken project workflows or recurring instability. Among passing options prefer the simplest one that meets the responsiveness and throughput targets. If Confiner wins, next implement readiness checks, per-project Compose controls, measured resource presets, safe idle detection and an optional tray UI. Require explicit permission before interrupting active work.
