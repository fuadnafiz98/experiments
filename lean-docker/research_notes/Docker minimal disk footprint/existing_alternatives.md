# Existing Docker Desktop alternatives on macOS and Windows: disk footprint and reclaim behaviour (as of 22 Dec 2026)

Reading guide: "VENDOR" = claim from the product's own docs; "MEASURED" = a number a user or maintainer actually reported from `du`/`fsutil`/Finder; "UNVERIFIED" = seen only in a search snippet or third-party blog, not opened at the primary source. Nothing in these notes was measured by me; this sandbox has no macOS or Windows host.

## 1. macOS: how does each product store data, what is the baseline, and is space returned to the host automatically?

### Takeaway
Every macOS option except Apple's `container` keeps all images and containers inside one Linux-formatted sparse disk file on APFS; they differ only in whether freed blocks are punched back out automatically (OrbStack: yes by design; Docker Desktop: only on image delete or a manual command; Colima: on VM restart or manual `fstrim`; Finch/Rancher/Podman: effectively manual or not at all). Apple's `container` (one micro-VM per container) removes the shared VM disk but replaces it with one sparse ext4 block file per image snapshot, per container and per volume, and until a Dec 2026 merge it never returned freed blocks on its own.

### Cited Findings

**OrbStack (closed source, macOS only)**
- VENDOR: data lives in a single `data.img` with an 8 TB apparent size; "it's a special type of file known as a sparse file, meaning that it only takes as much space as you use, and automatically shrinks when you delete data." Default location `~/Library/Group Containers/HUAQ24HBR6.dev.orbstack/data`. — [OrbStack FAQ](https://docs.orbstack.dev/faq)
- VENDOR: true size is read with `du -h …/data/data.img`; Time Machine handles the sparse file, Migration Assistant does not (delete or tar it before migrating). — [OrbStack FAQ](https://docs.orbstack.dev/faq)
- VENDOR: architecture is one lightweight Linux VM with a shared kernel ("similar to WSL 2"); a real Docker engine runs inside it next to the Linux machines. — [OrbStack architecture](https://docs.orbstack.dev/architecture)
- VENDOR: ships a Docker engine plus Compose and buildx, creates `/var/run/docker.sock` symlink, "should be compatible with all third-party tools, such as Dev Containers". — [OrbStack Docker docs](https://docs.orbstack.dev/docker/)
- Founder statement that the intended behaviour is zero slack: "This is a bug: OrbStack isn't supposed to reserve any more disk space than what you're actually using." (kdrag0n, Jul 2024). — [orbstack#1331](https://github.com/orbstack/orbstack/issues/1331)
- MEASURED (failure cases): one user had "247GB reserved" with only 2.1 GB images + 155 MB volumes + 777 MB build cache reported by Docker; another had ~15 GB of images but 47 GB used. A `docker system prune` non-reclaim bug was reported fixed in Oct 2024; the issue was closed 10 Dec 2026 as "Fixed for the next version", released in Canary v2.3.0 on 17 Dec 2026. — [orbstack#1331](https://github.com/orbstack/orbstack/issues/1331)
- MEASURED (failure case, still open): OrbStack 1.11.3 on an M4 Pro, host volume 437 GiB used while `du` of the VM's `/var` showed 113.1 MB; maintainer's only remedy was to quit OrbStack and delete the `data/*.img` files. No maintainer explanation of the reclaim mechanism in the thread. — [orbstack#2030](https://github.com/orbstack/orbstack/issues/2030)
- OrbStack's published benchmarks (Aug 2023, v0.17.0 vs Docker Desktop 4.22.0, M1 Max) cover build time and power only; no disk-usage benchmark is published. — [OrbStack benchmarks](https://docs.orbstack.dev/benchmarks)

**Docker Desktop for Mac (incl. Docker VMM)**
- VENDOR: "Docker Desktop stores Linux containers and images in a single, large 'disk image' file in the Mac filesystem." — [Docker Mac FAQ source](https://github.com/docker/docs/blob/main/content/manuals/desktop/troubleshoot-and-support/faqs/macfaqs.md)
- VENDOR: "Space is only freed when images are deleted. Space is not freed automatically when files are deleted inside running containers. To trigger a space reclamation at any point, run `docker run --privileged --pid=host docker/desktop-reclaim-space`"; "It might take a few minutes to reclaim space on the host." — [Docker Mac FAQ source](https://github.com/docker/docs/blob/main/content/manuals/desktop/troubleshoot-and-support/faqs/macfaqs.md)
- VENDOR example in the same FAQ: `Docker.raw` listed as 64G apparent with 2,333,548 KB (≈2.2 GB) actually allocated, at `~/Library/Containers/com.docker.docker/Data/vms/0/data`. — [Docker Mac FAQ source](https://github.com/docker/docs/blob/main/content/manuals/desktop/troubleshoot-and-support/faqs/macfaqs.md)
- VENDOR: Docker VMM used libkrun in Desktop 4.35–4.85 and Docker's own VMM from 4.86; needs ≥4 GB VM memory; claims are about memory return, file I/O and start-up time, not disk. "Your images, containers, and volumes don't move between VMMs." Available on Apple-silicon Mac, Windows x86_64 (as an alternative to WSL 2, needs Windows Hypervisor Platform) and Linux from 4.98. — [Docker VMM docs](https://docs.docker.com/desktop/features/vmm/)
- UNVERIFIED (search snippet of release notes): a 2026 release "reduced host disk space usage by skipping unnecessary inode table zeroing on sparse and pre-zeroed storage". — [Docker Desktop release notes](https://docs.docker.com/desktop/release-notes/)

**Colima (on Lima)**
- Defaults in the shipped template: `disk: 100` GiB for container data, `rootDisk: 20` GiB for the VM root filesystem, `runtime: docker`, template `vmType: qemu` with `vz` and experimental `krunkit` as options. — [colima.yaml defaults](https://github.com/abiosoft/colima/blob/main/embedded/defaults/colima.yaml)
- "Disk space can be freed in the VM by removing containers or running `docker system prune`. However, it will not reflect on the host on Colima versions v0.4.x or lower." For v0.5.0+: "unused disk space in the VM is released on startup. A restart would suffice", or manually `colima ssh -- sudo fstrim -a`. — [Colima FAQ](https://github.com/abiosoft/colima/blob/main/docs/FAQ.md)
- "From v0.9.0, Colima utilises a different disk for the container runtime data"; `colima delete --data` is needed to remove it. — [Colima FAQ](https://github.com/abiosoft/colima/blob/main/docs/FAQ.md)
- Minimal start example from the README: `colima start --cpu 1 --memory 2 --disk 10`; disk can be grown later but not shrunk. — [Colima README](https://github.com/abiosoft/colima/blob/main/README.md)

**Lima (the VM layer under Colima, Finch, Rancher Desktop)**
- Built-in default disk is "100GiB"; with `vmType: vz` the primary disk format is "raw" (default) or "asif" (Apple Sparse Image Format, needs macOS 26+, cannot be converted back). — [Lima default.yaml](https://github.com/lima-vm/lima/blob/master/templates/default.yaml)
- Discard support landed via PR #1102 (Oct 2022, `discard=on` on the QEMU drive). Before that, the guest reported "105074479104 bytes trimmed" while the host file did not shrink. MEASURED by a maintainer (Sep 2025): a diffdisk with 100G apparent size occupied 3.3G on disk. An offline `virt-sparsify`/`qemu-img convert` took one user's diffdisk from 31 GB to 6.7 GB. — [lima#356](https://github.com/lima-vm/lima/issues/356)
- Additional disks default to qcow2, `raw` optional; primary disk can be grown with `limactl edit --disk`, "shrinking disks is not recommended". — [Lima disk docs](https://lima-vm.io/docs/config/disk/)

**Finch (AWS; Lima + nerdctl/containerd, Finch daemon for Docker API)**
- MEASURED (M1 Pro, macOS 14.3): fresh VM disk 1.0G on disk; 4.7G after building a ~1.9 GiB image; still 4.7G after `finch rmi` and prune. Disk is a sparse raw file at `~/.finch/.disks/<id>` with a 50 GB allocation. A contributor's proof of concept running `fstrim` at boot shrank the disk directory from 1.0G to 13M, but the issue is still open in "Backlog". — [finch#826](https://github.com/runfinch/finch/issues/826)
- On Windows Finch runs as a WSL2 distro (`vmType: "wsl2"`, `wsl -d lima-finch`), AMD64 only. — [Finch README](https://github.com/runfinch/finch/blob/main/README.md)

**Rancher Desktop**
- No automatic reclaim documented; the long-standing issue "Document how to cleanup images to free disk space" (opened Jun 2022, 23 comments) is still open, and the FAQ's remedy is Troubleshooting > Factory Reset. — [rancher-desktop#2398](https://github.com/rancher-sandbox/rancher-desktop/issues/2398); [Rancher Desktop FAQ](https://docs.rancherdesktop.io/faq)
- MEASURED (failure case, 2022, macOS M1): Lima `diffdisk` at 102 GB and a vmnet stderr log at 264 GB. — [rancher-desktop#1942](https://github.com/rancher-sandbox/rancher-desktop/issues/1942)

**Podman machine / Podman Desktop**
- Providers: macOS `libkrun` (default) and `applehv`; Windows `wsl` (default) and `hyperv`; Linux `qemu`. Guest is a custom Fedora CoreOS (a custom Fedora image on WSL). — [podman-machine docs](https://docs.podman.io/en/latest/markdown/podman-machine.1.html); [podman-machine-init docs](https://docs.podman.io/en/latest/markdown/podman-machine-init.1.html)
- Default machine: disk 100 GiB, memory 2048 MB, CPUs = half the host cores; `--disk-size` in GiB. — [containers common default.go](https://github.com/containers/container-libs/blob/main/common/pkg/config/default.go)

**Apple `container` CLI + Containerization framework**
- Architecture: "it runs a lightweight VM for each container that you create"; images are standard OCI; a launch agent `container-apiserver` plus XPC helpers (`container-core-images` for the content store, `container-runtime-linux` per container, `container-network-vmnet`). Current main also has `machine-apiserver` (persistent "container machines") and `container-core-clusters` (local Kubernetes). — [apple/container technical overview](https://github.com/apple/container/blob/main/docs/technical-overview.md)
- Targets macOS 26; macOS 15 runs with network limitations and no fixes planned. — [apple/container technical overview](https://github.com/apple/container/blob/main/docs/technical-overview.md)
- VENDOR storage model: "Each container gets a macOS sparse disk image for its writable filesystem. Named volumes get their own sparse disk image too… when a container process deletes a file, the freed blocks aren't automatically returned to the host filesystem, so image size doesn't shrink on its own." Named volumes can grow to 512 GiB by default (`container volume create -s 10g` to cap). — [apple/container resource-usage doc](https://github.com/apple/container/blob/main/docs/resource-usage.md)
- Reclaim tools: `container system df`, `container prune`, `container image prune [--all]`, `container volume prune [--all]`, and `container clean <id>` which returns freed blocks of a *running* container's rootfs and named volumes to the host. — [apple/container resource-usage doc](https://github.com/apple/container/blob/main/docs/resource-usage.md); [command reference](https://github.com/apple/container/blob/main/docs/command-reference.md)
- Periodic automatic clean: PR #2380 (opened 12 Oct 2026, merged 7 Dec 2026) adds an hourly guest trim of `/` and every read-write block-backed mount, because "deallocated filesystem blocks in the Linux guest are never automatically trimmed". No measurements in the PR; release version not stated. — [apple/container PR #2380](https://github.com/apple/container/pull/2380)
- Follow-up still open (10 Dec 2026): with a fixed 60-minute first clean, containers that live under an hour mean "the host disk usage will grow and never shrink". — [apple/container#2629](https://github.com/apple/container/issues/2629)
- MEASURED: 14 unpacked image snapshots under `~/Library/Application Support/com.apple.container/snapshots/*/snapshot`, each 512G apparent (two were 512M), used 75M–987M each, 5.8G in total. Maintainers confirm they are sparse files. A June 2026 comment says snapshots remain after all containers are gone and asks for a cleanup tool, unanswered. — [apple/container#784](https://github.com/apple/container/issues/784)
- Sparse files of ~1.1 TB apparent size break Time Machine to HFS+ targets ("HFS+ doesn't support sparse files"); newer builds mark snapshot and container-rootfs directories as backup-excluded. — [apple/container#497](https://github.com/apple/container/issues/497); [resource-usage doc](https://github.com/apple/container/blob/main/docs/resource-usage.md)
- Open requests show what is still missing in late 2026: per-resource disk usage (#2449), a host storage ceiling (#2319), default container disk capacity config (#887), healthchecks (#1918), restart policy (#2142), `network connect` (#2539), Compose-compatible log semantics (#1752). — [apple/container issue search](https://github.com/apple/container/issues?q=is%3Aissue+disk+usage)

**socktainer (Docker API shim for Apple `container`)**
- Exposes a Docker-compatible REST API on `$HOME/.socktainer/container.sock`, tracks Docker Engine API v1.51, compatibility "partial, focused on commonly used endpoints". — [socktainer README](https://github.com/socktainer/socktainer/blob/main/README.md)
- Documented gaps: no `docker pause/unpause`; `network connect/disconnect` are no-ops (no NIC hotplug); `docker rename` only for never-started containers; `docker save` fails for registry-pulled images because Apple's pull stores the multi-platform index but only the local platform's blobs; Compose recreation of a started container fails (needs `down && up`); scaled services resolve to replica 1 only. — [socktainer README](https://github.com/socktainer/socktainer/blob/main/README.md)
- UNVERIFIED (search snippet): Homebrew formula at 1.2.1; Podman Desktop's Apple Container extension uses socktainer. — [Homebrew formula](https://formulae.brew.sh/formula/socktainer)

### Inferences
- OrbStack is the only shared-VM product whose documented contract is "size on disk = data in use, shrinks automatically"; the two long-running GitHub issues show that contract has been broken in practice for some users for over two years, with a fix only reaching Canary in Dec 2026. Treat "automatic" as the design, not a guarantee.
- Apple `container` stores each image twice in principle: compressed OCI blobs in the content store plus an unpacked ext4 snapshot file. The #784 reporter said `content/blobs/` "does not take much space", which fits a small compressed copy next to a larger unpacked one, but no source states the ratio.
- Per-container sparse ext4 files plus per-image snapshot files mean Apple's design has no single fixed VM disk, but its floor is "compressed blobs + unpacked snapshot + per-container writable image", not "size of the pulled image".
- For the Lima family the host file can only shrink when the guest issues discard and the VM passes it through; Colima automates this at start-up, Finch and Rancher Desktop do not.

### Gaps
- No primary source found for baseline on-disk footprint with zero images for OrbStack, Docker Desktop, Colima, Rancher Desktop, Podman machine or Apple `container` (app bundle + empty VM disk). The only measured empty-VM figure is Finch's 1.0G. Needs measuring on a real Mac.
- OrbStack's guest filesystem and reclaim mechanism (often said to be btrfs with online discard) is not stated in the docs pages I read; unconfirmed.
- Whether Apple `container` creates a container rootfs as an APFS clone of the image snapshot (which would make the first container nearly free) is not stated in any doc or issue I opened; needs reading `apple/containerization` source.
- Podman machine reclaim behaviour on applehv/libkrun raw disks: no source found; GitHub issue search for the podman repository was refused in this session.
- No independent benchmark comparing disk usage across these tools was found; the 2026 comparison articles surfaced by search cover start-up time and memory only, and I could not open them.
- Tart-based setups, standalone krunkit/vfkit use, and "container-compose" were not researched beyond the socktainer and Colima-krunkit references above.

## 2. Windows: how does each option store data, and does the VHDX shrink?

### Takeaway
On Windows every Linux-container option stores data in a dynamically expanding VHDX that grows on demand and does not shrink by itself; the only automatic-reclaim switch is WSL's sparse VHD mode, which is still off by default and in December 2026 has fresh maintainer advice against using it on NTFS. Microsoft's new built-in WSL containers (`wslc.exe`, GA in WSL 3.0.1, 29 Sep 2026) add a first-party runtime but its `storage.vhdx` is created non-sparse and users measure multi-GB slack after pruning.

### Cited Findings

**WSL2 base behaviour (applies to dockerd-in-a-distro, Docker Desktop WSL backend, Podman `wsl`, Rancher Desktop, Finch)**
- Each distro is an ext4 filesystem in an `ext4.vhdx`; "WSL 2 automatically resizes these VHD files to meet storage needs", default maximum 1 TB. — [Microsoft WSL disk-space doc](https://learn.microsoft.com/en-us/windows/wsl/disk-space)
- `.wslconfig`: `sparseVhd` (bool, default `false`): "When set to `true`, any newly created VHD will be set to sparse automatically"; `defaultVhdSize` default 1 TB. — [Microsoft WSL config doc source](https://github.com/MicrosoftDocs/WSL/blob/main/WSL/wsl-config.md)
- The request "WSL 2 should automatically release disk space back to the host OS" has been open since Nov 2019 with 382 comments. — [WSL#4699](https://github.com/microsoft/WSL/issues/4699)
- MEASURED (20 Dec 2026, WSL 3.0.5.0, sparse VHD on NTFS, 5 weeks of container/git/venv churn): `ext4.vhdx` reached 1,071,101 NTFS extents and NTFS refused further writes with 528 GB free on the host; 965 GiB allocated against 869 GB used in the guest; daily `fstrim` returned 44–128 GiB/day. After a forced reboot the VHDX would not attach until two block-allocation-table entries were hand-edited, and about 170 files read back as zeros. A WSL contributor replied "it's best to disable sparse mode when backing with NTFS" or use a ReFS volume. — [WSL#42581](https://github.com/microsoft/WSL/issues/42581)
- Other open sparse-VHD problems: "Sparse disk corrupted due to lack of storage space" (Oct 2026) and VHDX corruption reports since 2.0.4 (55 comments). — [WSL#41837](https://github.com/microsoft/WSL/issues/41837); [WSL#10609](https://github.com/microsoft/WSL/issues/10609)
- UNVERIFIED (search snippets): sparse mode is set per distro with `wsl --manage <distro> --set-sparse true` (WSL ≥ 2.0.0); once sparse, `Optimize-VHD`/diskpart `compact vdisk` refuse to run; Docker Desktop's own distro blocks `--set-sparse` without an "unsafe" flag. — [Microsoft Q&A thread](https://learn.microsoft.com/en-us/answers/questions/1526083/in-wsl2-with-sparse-vhd-the-storage-usage-does-not); [Docker forum script thread](https://forums.docker.com/t/one-click-script-to-shrink-docker-data-vhdx-on-windows-prune-fstrim-diskpart-compact/152616)
- UNVERIFIED (search snippet): a Docker forum report that Docker Desktop's WSL2 VHDX "grows by ~1.5GB after every update, no way to reclaim space". — [Docker forum](https://forums.docker.com/t/docker-desktop-wsl2-vhdx-grows-by-1-5gb-after-every-update-no-way-to-reclaim-space/151729)

**WSL containers (`wslc.exe`, new in 2026)**
- Two parts: "a CLI called wslc.exe to build, run and interact with Linux containers and a WSL container API" (NuGet `Microsoft.WSL.Containers`, C/C#/C++). Requires WSL 2.9.3+. — [Microsoft WSL container doc](https://learn.microsoft.com/en-us/windows/wsl/wsl-container)
- Release line: 3.0.1 (29 Sep) "WSLc is generally available"; 3.0.5 (3 Nov) is latest stable; 3.1.0 (11 Dec) pre-release. Release notes describe matching Docker CLI semantics (prune, `-v` parsing) and mention compose only as preparatory work; 3.0.2 added "Enable experimental sparse VHD creation". — [microsoft/WSL releases](https://github.com/microsoft/WSL/releases)
- Storage: one VHDX per session at `<storagePath>\wslc\sessions\<session>\storage.vhdx` holding images and containers; `session.maxStorageSize`, `session.storagePath`, `session.memorySize` (default 50% of host RAM), `session.idleTimeout` in `%LOCALAPPDATA%\wslc\settings.yaml`. "`.wslconfig` settings don't apply to WSL containers." — [Microsoft WSL container settings](https://learn.microsoft.com/en-us/windows/wsl/wsl-container-settings)
- MEASURED (Dec 2026, WSL 3.0.5.0): after deleting all images, containers and volumes, `storage.vhdx` was 4,652,531,712 bytes (≈4.33 GiB) with about 2.6 MB used inside; the file is not sparse and the source creates it with `sparse=false`; `sparseVhd=true` in `.wslconfig` has no effect on it. Issue auto-closed without a Microsoft answer. — [WSL#42454](https://github.com/microsoft/WSL/issues/42454)
- MEASURED (Sep 2026): "the vhdx dedicated for wslc has grown to 39GB" with under 10 GB of images; pruning and diskpart compaction did not shrink it; unanswered by Microsoft. — [WSL discussion #41518](https://github.com/microsoft/WSL/discussions/41518)
- UNVERIFIED (news snippets): `wslc.exe` has a `container.exe` alias, VS Code Dev Containers can use it, and a `wsl compose up` command is planned but was not available at GA. — [BleepingComputer](https://www.bleepingcomputer.com/news/microsoft/microsoft-is-rolling-out-linux-container-support-to-wsl/); [It's FOSS](https://itsfoss.com/news/wslc-general-availability/)

**Docker Desktop on Windows**
- Backends are WSL 2, Hyper-V (all-users installs) or Docker VMM (x86_64 only, needs Windows Hypervisor Platform); images and containers do not move between them. — [Docker VMM docs](https://docs.docker.com/desktop/features/vmm/)

**Podman on Windows**
- Providers `wsl` (default) and `hyperv`; the WSL machine is a custom Fedora image updated with `dnf` inside. — [podman-machine docs](https://docs.podman.io/en/latest/markdown/podman-machine.1.html); [podman-machine-init docs](https://docs.podman.io/en/latest/markdown/podman-machine-init.1.html)

**Rancher Desktop / Finch on Windows**
- Rancher Desktop keeps data in WSL distros (`\\wsl$\rancher-desktop-data\…`). — [Rancher Desktop FAQ](https://docs.rancherdesktop.io/faq)
- Finch on Windows is a WSL2 distro named `lima-finch`; its config has no resource limits "due to limitations in WSL". — [Finch README](https://github.com/runfinch/finch/blob/main/README.md)

### Inferences
- Because all WSL-based tools share the same VHDX mechanics, the choice of tool on Windows changes the fixed overhead (size of the distro root filesystem) but not the reclaim story; reclaim is decided by sparse mode versus offline compaction.
- The safest reclaim path on NTFS today is non-sparse VHDX plus scheduled `fstrim` and offline compaction after `wsl --shutdown`; sparse mode gives online reclaim but carries a documented fragmentation and corruption risk under container churn.
- `wslc` is a Docker-style CLI and a Windows API, not a documented Docker Engine socket; existing tools that speak the Docker API would need a shim, as socktainer provides on macOS.

### Gaps
- Measured size of a minimal Alpine WSL2 distro with `dockerd` installed: no source found. Needs measuring.
- Whether `wslc` runs containerd, Moby or its own runtime inside the session VM is not stated in the docs or release notes I read (release notes mention a `DockerEventTracker` and "a docker stop call", which hints at Moby but does not confirm it).
- Baseline footprint of Docker Desktop, Podman machine and Rancher Desktop on Windows with zero images: no numbers found.
- WSL1 and native Windows containers: I found no source in this session. Background knowledge only, unverified here: WSL1 translates Linux syscalls on the NT kernel and has no real Linux kernel, so the namespaces, cgroups and netfilter features `dockerd` needs are absent; native Windows containers (process or Hyper-V isolation) run Windows images only and are irrelevant to Linux images.
- Minimal Hyper-V/HCS-based third-party tools: none researched.

## 3. Docker API, CLI and Compose compatibility by product

### Takeaway
Products that run a real `dockerd` in the VM (OrbStack, Docker Desktop, Colima with the docker runtime, Rancher Desktop with moby, dockerd inside a WSL distro) are fully compatible by construction; Apple `container` and `wslc` are Docker-like CLIs without a native Docker socket, and the socktainer shim for Apple's runtime is explicitly partial.

### Cited Findings
- OrbStack: real Docker engine, bundled Compose and buildx, Docker socket and context. — [OrbStack Docker docs](https://docs.orbstack.dev/docker/)
- Colima: `runtime: docker` by default (needs the `docker` client from Homebrew); `containerd` (via `colima nerdctl`) and `incus` are alternatives. — [Colima README](https://github.com/abiosoft/colima/blob/main/README.md)
- Apple `container`: consumes and produces standard OCI images, own CLI and XPC API; compose, healthcheck, restart-policy and network-connect requests remain open. — [apple/container technical overview](https://github.com/apple/container/blob/main/docs/technical-overview.md); [apple/container#2217](https://github.com/apple/container/issues/2217)
- socktainer: Docker Engine API v1.51 target, partial, with the gaps listed in section 1. — [socktainer README](https://github.com/socktainer/socktainer/blob/main/README.md)
- `wslc`: Docker-style commands and flag parsing; compose not shipped as of 3.1.0 pre-release. — [microsoft/WSL releases](https://github.com/microsoft/WSL/releases)
- Rancher Desktop offers both moby and containerd/nerdctl engines (volume paths documented for each). — [Rancher Desktop FAQ](https://docs.rancherdesktop.io/faq)

### Inferences
- "Keep Docker working as it is" is only satisfied today by options that run unmodified `dockerd`; any architecture that drops the shared VM (Apple-style micro-VMs) currently pays for it in API coverage.

### Gaps
- Podman's Docker-API compatibility level and Finch's daemon coverage were not checked against primary docs in this session.

## 4. Which option is closest to "disk used ≈ pulled images, with automatic reclaim", and what is the smallest fixed overhead?

### Takeaway
On macOS, OrbStack is the closest off-the-shelf match by design (single sparse file, documented automatic shrink, full Docker compatibility), with Colima on `vz` the closest open-source option if a restart or cron `fstrim` is acceptable. On Windows nothing meets the goal automatically without risk; the nearest is plain `dockerd` in a small WSL2 distro with trim plus compaction, and I found no measured fixed-overhead figure for any product except Finch's 1.0G empty VM disk.

### Cited Findings
- OrbStack's documented contract: the data file "only takes as much space as you use, and automatically shrinks when you delete data". — [OrbStack FAQ](https://docs.orbstack.dev/faq)
- Colima returns space on VM start or on demand with `fstrim -a`. — [Colima FAQ](https://github.com/abiosoft/colima/blob/main/docs/FAQ.md)
- Docker Desktop for Mac frees space on image delete and via `docker/desktop-reclaim-space`, not for files deleted in running containers. — [Docker Mac FAQ source](https://github.com/docker/docs/blob/main/content/manuals/desktop/troubleshoot-and-support/faqs/macfaqs.md)
- Apple `container`: hourly automatic trim merged 7 Dec 2026; manual `container clean` before that. — [apple/container PR #2380](https://github.com/apple/container/pull/2380)
- Finch: empty VM disk measured at 1.0G; `fstrim` proof of concept brought the disk directory to 13M. — [finch#826](https://github.com/runfinch/finch/issues/826)
- Windows: sparse VHD is opt-in and maintainers advise against it on NTFS; `wslc` storage is non-sparse with ≈4.33 GiB left after deleting everything. — [WSL#42581](https://github.com/microsoft/WSL/issues/42581); [WSL#42454](https://github.com/microsoft/WSL/issues/42454)

### Inferences
- None of the existing products reaches "1 GB image = 1 GB on disk": shared-VM designs add a guest OS plus filesystem metadata and slack, and Apple's design adds an unpacked copy per image and a writable block file per container. A compressed 1 GB image unpacks to more than 1 GB in every product, since all of them store layers unpacked.
- The Finch 13M figure suggests the irreducible cost of an empty, trimmed Lima data disk is tens of MB; the remaining fixed cost is the guest OS image, which I could not size from sources.

### Gaps
- Smallest realistic fixed overhead in MB for any product: not established from sources. This needs direct measurement (`du` on macOS, `fsutil`/`Get-Item` on Windows) of a fresh install with zero images.

## 5. Configuration recipes to minimise disk with off-the-shelf tools

### Takeaway
The recipes below are assembled from the options the sources document; none was run in this session, so treat each as untested until measured.

### Cited Findings
- Colima: start small and cap the disks (`colima start --cpu 1 --memory 2 --disk 10`, `rootDisk` in `colima.yaml`), use `--vm-type=vz`, and reclaim with a restart or `colima ssh -- sudo fstrim -a`. — [Colima README](https://github.com/abiosoft/colima/blob/main/README.md); [Colima FAQ](https://github.com/abiosoft/colima/blob/main/docs/FAQ.md)
- Lima: set `disk:` below the 100GiB default; on macOS 26+ `vmOpts.vz.diskImageFormat: asif` is available (one-way conversion). — [Lima default.yaml](https://github.com/lima-vm/lima/blob/master/templates/default.yaml)
- Docker Desktop for Mac: lower the maximum disk image size in Settings > VM resources and run `docker run --privileged --pid=host docker/desktop-reclaim-space` after deletions. — [Docker Mac FAQ source](https://github.com/docker/docs/blob/main/content/manuals/desktop/troubleshoot-and-support/faqs/macfaqs.md)
- Apple `container`: cap volumes (`container volume create -s 10g`), prune images/containers/volumes, and run `container clean <id>` on long-running containers. — [apple/container resource-usage doc](https://github.com/apple/container/blob/main/docs/resource-usage.md)
- Podman: `podman machine init --disk-size <GiB>` instead of the 100 GiB default. — [podman-machine-init docs](https://docs.podman.io/en/latest/markdown/podman-machine-init.1.html)
- WSL2: `[wsl2] defaultVhdSize=` to cap growth; `[experimental] sparseVhd=true` for online reclaim, against maintainer advice on NTFS. — [Microsoft WSL config doc source](https://github.com/MicrosoftDocs/WSL/blob/main/WSL/wsl-config.md); [WSL#42581](https://github.com/microsoft/WSL/issues/42581)
- `wslc`: set `session.maxStorageSize` and `session.storagePath` in `%LOCALAPPDATA%\wslc\settings.yaml`. — [Microsoft WSL container settings](https://learn.microsoft.com/en-us/windows/wsl/wsl-container-settings)

### Inferences
- A Windows minimal setup would be: import an Alpine root filesystem as a WSL2 distro, install `docker` there, keep the VHDX non-sparse, schedule `docker system prune` plus `fstrim`, and compact offline (`wsl --shutdown`, then `Optimize-VHD` or diskpart `compact vdisk`). Each step is standard, but I have no source that measures the result.
- On macOS the lowest-effort route to near-goal behaviour is OrbStack with periodic `docker system prune`; the open-source route is Colima `vz` with a small `--disk` and a scheduled `fstrim`.

### Gaps
- containerd snapshotter options that cut the unpacked-copy cost (lazy-pulling snapshotters such as SOCI, which Finch's README lists, or EROFS/overlaybd) were not researched here; another researcher may cover them.
- No sourced recipe for automating prune plus trim on a schedule for any product.

## Blocked hosts

- `docs.orbstack.dev` was refused by the proxy at first and worked after the coordinator's network update.
- After that update, the WebFetch tool still could not resolve `docs.orbstack.dev`, `docs.docker.com` or `learn.microsoft.com` (ENOTFOUND); the same hosts worked through `curl` in the shell, so those pages were read that way.
- `api.github.com` refused per-repository issue and comment endpoints for repositories not attached to the session (apple/container, orbstack/orbstack, microsoft/WSL); issue *search* worked, and issue pages were read through github.com instead. Issue search for the podman repository failed outright.
- Hosts I wanted but did not attempt because they were outside the allowed list: `forums.docker.com`, `itsfoss.com`, `www.bleepingcomputer.com`, `computingforgeeks.com`, `eclecticlight.co` (APFS sparse-file behaviour), `socktainer.github.io`, `formulae.brew.sh`.
