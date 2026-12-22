# From-scratch, Docker-API-compatible runtime on a diskless micro-VM (macOS + Windows) — building blocks and prior art (as of Dec 2026)

Reading notes for the report writer:
- **[P]** = primary page read in full this session (GitHub source/README, developer.apple.com, docs.docker.com, docker.com, devblogs.microsoft.com, learn.microsoft.com, orbstack.dev, erofs.docs.kernel.org, fly.io).
- **[S]** = search-result snippet only; the page itself was not read (host blocked or not fetched). Medium confidence.
- "Inferences" are my reasoning. Items tagged "(background knowledge, unverified here)" are things I believe from prior knowledge but did not confirm with a source this session.

---

## 1. macOS hypervisor APIs (Virtualization.framework, Hypervisor.framework, Apple `containerization`)

### Takeaway
Virtualization.framework (VZ) provides every device a diskless guest needs — direct kernel+initrd boot, virtio-blk from raw/ASIF files or an NBD server, runtime USB-storage hot-plug (macOS 15+), virtiofs, vsock, balloon, Rosetta. Its weak points are exactly this design's exposure: guest memory is not reliably returned to the host, and the device model is closed. Docker, containerd (nerdbox) and Podman all moved to Hypervisor.framework-based VMMs on Apple silicon.

### Cited Findings
**Virtualization.framework storage (Apple docs) [P]**
- Disk image attachment (macOS 11+) supports two formats: RAW ("1-to-1 mapping between the offsets in the file and the offsets in the VM disk") and ASIF, Apple Sparse Image Format ("The size the ASIF file takes on the file system is proportional to the actual data stored in the disk image"). Apple's own sample creates a RAW image with `open()` + `ftruncate()` (i.e. a sparse file). — [VZDiskImageStorageDeviceAttachment](https://developer.apple.com/documentation/virtualization/vzdiskimagestoragedeviceattachment.md)
- Caching modes (macOS 12+): `automatic`, `cached`, `uncached`. — [VZDiskImageCachingMode](https://developer.apple.com/documentation/virtualization/vzdiskimagecachingmode.md)
- Synchronization modes (macOS 12+): `full` ("Synchronizes data to the permanent storage"), `fsync` ("best-effort synchronization mode"), `none` ("Disables data synchronization"). — [VZDiskImageSynchronizationMode](https://developer.apple.com/documentation/virtualization/vzdiskimagesynchronizationmode.md)
- NBD attachment (macOS 14+): VZ ships an NBD *client*; "The NBD server runs outside of and isn't controlled by the Virtualization framework. The NBD client forwards the guest's I/O operations to the NBD server". Connects at VM `start()`, auto-reconnects on recoverable errors, URL form `nbd://localhost:10809/myDisk`, has timeout / forced-read-only / sync mode, works "with any subclass of VZStorageDeviceConfiguration", needs the `com.apple.security.network.client` entitlement. — [VZNetworkBlockDeviceStorageDeviceAttachment](https://developer.apple.com/documentation/virtualization/vznetworkblockdevicestoragedeviceattachment.md)
- USB hot-plug (macOS 15+): `VZUSBController` (concrete `VZXHCIController`) exposes `attach(device:)` / `detach(device:)` on a running VM. — [VZUSBController](https://developer.apple.com/documentation/virtualization/vzusbcontroller.md)
- Balloon (macOS 11+): setting `targetVirtualMachineMemorySize` lower means "the guest system *may* return a list of unused memory pages… If it does, the virtual machine releases those pages back to the host computer. If it doesn't return any memory pages, the virtual machine leaves the guest's memory size unchanged." The VM "has no insight into the amount of memory its guest operating system uses." — [VZVirtioTraditionalMemoryBalloonDevice](https://developer.apple.com/documentation/virtualization/vzvirtiotraditionalmemoryballoondevice.md)

**VZ as exposed by vfkit [P]**
- Linux boot loader takes `kernel`, `initrd`, `cmdline`; on Apple silicon "The kernel *must* be uncompressed or the VM will hang when trying to start." — [vfkit usage.md](https://raw.githubusercontent.com/crc-org/vfkit/main/doc/usage.md)
- virtio-blk: raw/ISO only, no qcow2; can also pass a host block device. Also NVMe, USB mass storage (`readonly` option), NBD (`sync=full|none`, `timeout`), virtio-fs, Rosetta share (Apple CPUs only), virtio-balloon, vsock (no host `AF_VSOCK` on macOS → Unix-socket proxying), virtio-net (only NAT built in). — [vfkit usage.md](https://raw.githubusercontent.com/crc-org/vfkit/main/doc/usage.md)

**Reported VZ problems**
- Apple's own `container` docs: VZ provides only "partial support for memory ballooning"; freed pages "are not relinquished to the host", so heavy memory use may require container restarts. [P] — [apple/container technical-overview.md](https://raw.githubusercontent.com/apple/container/main/docs/technical-overview.md)
- UTM maintainers report Linux-guest filesystem corruption with VZ virtio-blk default caching; workaround NVMe or `.cached` (anecdotal) [S]. — [UTM PR #5919](https://www.github.com/utmapp/UTM/pull/5919)
- Nested virtualization requires macOS 15 and M3 or later [S]. — [UTM issue #6700](https://github.com/utmapp/UTM/issues/6700)

**Apple `containerization` / `container` [P]**
- One lightweight VM per container; `vminitd` is "a small init system" exposing a gRPC API over vsock; "Containers achieve sub-second start times" (unquantified); in-repo minimal kernel config tested from Linux 6.14.9, virtio drivers must be built in; Kata's `vmlinux.container` suggested as prebuilt kernel; `ContainerizationEXT4` "creates and populates ext4 file systems" host-side; Rosetta 2 for linux/amd64; requires Apple silicon + macOS 26. — [apple/containerization README](https://github.com/apple/containerization)
- `container` = `container-apiserver` launch agent + XPC helpers (`container-core-images`, `container-network-vmnet`, per-container `container-runtime-linux`); macOS 15 "supported but not recommended" (no inter-container networking); "Many common containerization features are still unimplemented." — [apple/container technical-overview.md](https://raw.githubusercontent.com/apple/container/main/docs/technical-overview.md)
- Third-party analysis (not verified against source): images stored as ext4 block files `snapshots/<digest>/snapshot`; each volume is a raw `block.ext4` [S]. — [instagit write-up](https://instagit.com/apple/container/how-apple-container-manages-storage.md)

**Hypervisor.framework custom VMMs**
- libkrun [P]: embeddable Rust VMM; macOS Apple-silicon via HVF; boots kernel+initramfs directly or "run a command in a guest filesystem" (virtio-fs root); virtio-blk/fs/net/vsock/GPU and "free-page reporting through virtio-balloon"; TSI = guest sockets proxied over vsock without a NIC; guest arch must equal host arch; 2.0 broke 1.x API/ABI; "The VM boundary does not restrict host resources exposed through devices." — [containers/libkrun](https://github.com/containers/libkrun)
- Docker VMM [P]: "Starting with Docker Desktop 4.86, it uses Docker's own VMM implementation instead of libkrun, which was used in versions 4.35 through 4.85 on Mac." Mac requirement: Apple silicon; min 4 GB VM memory. Known Mac issues: "does not currently support Rosetta, so emulation of amd64 architectures is slow"; "Certain databases, such as MongoDB and Cassandra, may fail when using virtiofs with Docker VMM." — [Docker docs: VMM](https://docs.docker.com/desktop/features/vmm/)
- Docker VMM GA (1 Dec 2026, Desktop 4.101, macOS + Windows x86 + Linux) [P]: "built by us from the ground up"; "memory is automatically reclaimed when your containers finish"; vs Apple Virtualization framework on an M5 Max: first codebase search 2.6×, `git worktree add` 2.2×, many-small-files 2.3×, container-disk random read 1.4× / random write 1.5×. Still has "the VM's disk" where writable layers and image layers live. — [Announcing Docker VMM GA](https://www.docker.com/blog/announcing-docker-vmm-ga/)
- OrbStack [P]: "a lightweight Linux virtual machine with a shared kernel… similar to WSL 2"; "All important services have been purpose-built from scratch" in Swift/Go/Rust/C; file sharing "builds on top of… VirtioFS with custom dynamic caching"; Rosetta for x86; Docker engine runs inside the VM and "the engine's server socket is forwarded to macOS"; custom network stack, DNS forwarded to macOS, "event-based port forwarding". The page does not name the hypervisor API. — [OrbStack architecture](https://docs.orbstack.dev/architecture)
- OrbStack dynamic memory (v1.7.0, Aug 2024) [P]: VM RAM is a lazily-allocated "giant array"; the new system "track[s] which parts of the virtual RAM are actually in use, and which parts are likely no longer needed and can be released"; filesystem claimed "up to 95% of native". Mechanism (balloon vs free-page reporting vs custom) is not disclosed. — [OrbStack blog](https://orbstack.dev/blog/dynamic-memory)
- OrbStack's author on HN (2023, before the v1.6 stack rewrite): "I use Virtualization.framework for OrbStack… but only because I have no choice" [S]. — [HN thread archive](https://brianlovin.com/hn/36184400)
- OrbStack data lives in a sparse "8 TB data.img" that shrinks automatically on delete [S]. — [OrbStack FAQ](https://docs.orbstack.dev/faq)
- OpenVMM lists an `hvf` (macOS) backend. [P] — [OpenVMM CLI reference](https://raw.githubusercontent.com/microsoft/openvmm/main/Guide/src/reference/openvmm/management/cli.md)

### Inferences
- VZ alone is enough for a macOS MVP: `VZLinuxBootLoader` (uncompressed arm64 `Image` + initrd) + virtiofs + vsock + storage. The dynamic-layer problem (new image pulled while the VM runs) has three VZ-native answers, none needing a VM restart: **(a) NBD** — configure a fixed pool of NBD-backed virtio-blk devices at boot and let a host NBD server map them to layer files on demand (VZ's client auto-reconnects; whether a device can change size/export after boot is untested); **(b) USB mass-storage hot-plug** (macOS 15+; slower than virtio-blk); **(c) no block devices at all** — share the layer directory over virtiofs and use EROFS file-backed mounts (Linux ≥ 6.12) in the guest.
- ASIF is a second route to "disk ∝ data" without relying on APFS sparse files, but per-layer immutable EROFS files do not need it.
- The uncompressed-kernel requirement on arm64 VZ sets the kernel-file floor (an arm64 `Image` is roughly 2–3× its gzip size).
- Custom HVF VMM (libkrun) buys: free-page reporting, own virtiofs server (DAX, caching policy), hot-pluggable virtio devices, discard handling. Cost: Rosetta integration is not automatic (Docker VMM lacks it).

### Gaps
- Whether VZ virtio-blk passes guest discard/TRIM through as hole-punches in the RAW file is not documented on the pages read. Max storage devices per VM also undocumented.
- VZ virtiofs: no primary statement found on DAX or cache tunables (background knowledge, unverified: no DAX, no tunables).
- No measured Apple containerization boot time; no kernel/initrd MB figures.
- Whether OrbStack ≥1.6 uses its own HVF VMM is not stated officially.
- Whether libkrun's free-page reporting returns memory on macOS/HVF specifically: not confirmed.
- Intel Macs: not researched; Docker VMM, libkrun, Rosetta and Apple container are all Apple-silicon-only, so Intel = VZ or QEMU/HVF (Docker still lists deprecated HyperKit there [P] — [Docker VMM docs](https://docs.docker.com/desktop/features/vmm/)).

---

## 2. Windows hypervisor APIs (HCS/LCOW, WHP, OpenVMM, WSL2/WSLC)

### Takeaway
Windows contains a near-exact template for the target design: LCOW boots a Linux utility VM from `kernel` + `initrd.img` with no persistent disk and attaches every image layer as a read-only VHD (VPMem or SCSI hot-add). Two production stacks validate the two possible routes in 2026: WSLC (HCS utility VM + virtiofs) and Docker VMM (custom VMM on Windows Hypervisor Platform, works on Home, no admin). Both still keep images in one disk image, which is the gap this project would fill.

### Cited Findings
**LCOW / hcsshim [P]**
- Boot files: `kernel`, `initrd.img`, optional `rootfs.vhd` (preferred when present), `vmlinux` for KernelDirect. — [hcsshim constants.go](https://raw.githubusercontent.com/microsoft/hcsshim/main/internal/vm/vmutils/constants.go)
- KernelDirect (HCS `LinuxKernelDirect`: kernel path, initrd path, cmdline) is default on Windows build ≥ 18286 and forced **off on arm64** (UEFI boot instead). — [hcsshim create_lcow.go](https://github.com/microsoft/hcsshim/blob/main/internal/uvm/create_lcow.go)
- `DefaultVPMEMCount = 64`, `MaxVPMEMCount = 128`, `DefaultVPMemSizeBytes = 4 GiB`; VPMem count 0 on arm64; without VPMem the UVM gets 4 SCSI controllers; VPMem images are `Vhd1`/`Vhdx`; root may be `/dev/pmem0`. — [constants.go](https://raw.githubusercontent.com/microsoft/hcsshim/main/internal/vm/vmutils/constants.go), [create_lcow.go](https://github.com/microsoft/hcsshim/blob/main/internal/uvm/create_lcow.go)
- Guest agent `/bin/gcs` over hv_sock (cmdline `initcall_blacklist=virtio_vsock_init`), Plan 9 share (port 564), memory knobs `AllowOvercommit`, `EnableDeferredCommit`, `EnableColdDiscardHint`; dm-verity rootfs VHD for the confidential path. — [create_lcow.go](https://github.com/microsoft/hcsshim/blob/main/internal/uvm/create_lcow.go)

**WSL2 [P]**
- "WSL 2 is available on all Desktop SKUs where WSL is available, including Windows 10 Home and Windows 11 Home." WSL 2 "uses a subset of Hyper-V architecture… provided as an optional component named 'Virtual Machine Platform,' available on all Desktop SKUs." WSL supports x64 and Arm64. — [WSL FAQ](https://learn.microsoft.com/en-us/windows/wsl/faq)
- "we expose a set of APIs called Hypervisor Platform that third-party virtualization providers can use to make their software compatible with Hyper-V" (used by Android Emulator, VirtualBox 6+). — [WSL FAQ](https://learn.microsoft.com/en-us/windows/wsl/faq)
- WSL is open source since May 2025 (`microsoft/WSL`): `wslservice.exe`, Linux-side `init`, `gns`, `localhost` port relay, `plan9` server; `lxcore.sys`, `P9rdr.sys`, `p9np.dll` remain closed [S]. — [Windows Developer Blog](https://blogs.windows.com/windowsdeveloper/2025/05/19/the-windows-subsystem-for-linux-is-now-open-source/)
- WSL kernel cmdline includes `initrd=\initrd.img WSL_ROOT_INIT=1` [S]. — [microsoft/WSL #12764](https://github.com/microsoft/WSL/issues/12764)
- `.wslconfig` experimental `autoMemoryReclaim` (gradual/dropcache) and `sparseVhd` [S]. — [WSL Sept 2023 update](https://devblogs.microsoft.com/commandline/windows-subsystem-for-linux-september-2023-update/)

**WSLC (WSL containers, GA 29 Sep 2026) [P]**
- `wslservice.exe` (privileged) "has the capability to create virtual machines (via HCS)" but "does not retain ownership of the virtual machine. Instead, it creates a child process, wslcsession.exe, which runs on behalf of the calling user". — [WSLC architecture deep dive](https://devblogs.microsoft.com/commandline/wslc-architecture-deep-dive/)
- "Each WSLC session has its own storage VHD… used to store the state of sessions (available images, containers, networks, volumes, etc)", under `%AppData%\Local\wslc\sessions`. — [same](https://devblogs.microsoft.com/commandline/wslc-architecture-deep-dive/)
- Windows-path volumes "are implemented by mounting virtiofs shares inside the Linux virtual machine" under `/mnt`, then bind-mounted; "Compared to plan9, virtiofs is about twice as fast." — [same](https://devblogs.microsoft.com/commandline/wslc-architecture-deep-dive/)
- "VHD volumes" (`wslc volume create --driver vhd -o SizeBytes=…`) show up in-guest as a hot-added SCSI disk (`/dev/sdf ext4`). — [same](https://devblogs.microsoft.com/commandline/wslc-architecture-deep-dive/)
- Networking "Consommé": all VM traffic goes as ethernet frames over a virtio queue to a per-user Windows process that does DNS, TCP/UDP routing and port mapping, so traffic "flows as it was emitted by a regular Windows process" (VPN/firewall friendly). Compose not yet supported (top request). — [same](https://devblogs.microsoft.com/commandline/wslc-architecture-deep-dive/)

**Docker VMM on Windows [P]**
- Requirements: "x86_64 (Arm isn't supported), with the Windows Hypervisor Platform and Virtual Machine Platform features turned on"; runs the VM with "Windows Hypervisor Platform"; "doesn't need administrator privileges, the privileged helper service, or docker-users group membership… available on Windows Home and in per-user installations" (an admin must enable the `HypervisorPlatform` feature once). — [Docker docs: VMM](https://docs.docker.com/desktop/features/vmm/)
- Limits: no `--gpus`; cannot bind-mount `\\wsl.localhost\` paths; only directories listed under File sharing (added to the running VM without restart); Unix socket creation in a bind mount fails if the Windows path > 107 bytes; "Each VMM stores its data in a separate disk image" (`%LOCALAPPDATA%\Docker\vm-data`). — [Docker docs: VMM](https://docs.docker.com/desktop/features/vmm/)
- Docker's numbers (i9-13900H, project on C:): first codebase search 19.5× vs WSL 2 / 7.0× vs Hyper-V; worktree 6.8× / 3.7×; small files 4.6× / 6.4×. "Hyper-V backend reserves the VM's full memory allocation up front and holds it"; "The WSL 2 backend already reclaims memory." — [Docker VMM GA](https://www.docker.com/blog/announcing-docker-vmm-ga/)

**OpenVMM / libkrun on Windows**
- OpenVMM [P]: Rust, cross-platform, "currently focused on its role in the OpenHCL paravisor"; backends `whp`, `kvm`, `mshv`, `hvf`; CLI devices `--virtio-fs <tag>,<path>`, `--virtio-fs-shmem`, `--virtio-9p`, `--virtio-blk file:`, `--virtio-pmem`, NVMe, VMBus SCSI with raw/VHD1/VHDX, physical disks on Windows; `--memory` default 1G; vhost-user is Linux-only. — [openvmm README](https://github.com/microsoft/openvmm), [CLI reference](https://raw.githubusercontent.com/microsoft/openvmm/main/Guide/src/reference/openvmm/management/cli.md)
- OpenVMM on the host "is not yet ready to run end-user workloads" (2024) [S]. — [The Register](https://www.theregister.com/2024/10/17/microsoft_preps_rust_hypervisor_for/)
- libkrun: Windows x86_64 via WHP "(in development)". [P] — [containers/libkrun](https://github.com/containers/libkrun)

### Inferences
- **Route A — HCS utility VM (LCOW/WSLC style):** works on Home (Virtual Machine Platform); kernel-direct + initrd; SCSI hot-add of VHD/VHDX at runtime (WSLC VHD volumes prove it); VPMem read-only layers; virtiofs for host paths. Layer files must be VHD-wrapped — a fixed VHD is raw data + a 512-byte footer (background knowledge), so EROFS-in-VHD costs ~nothing. Drawback: HCS VM creation is done by a privileged service in WSL/WSLC; a third-party app probably needs its own elevated service or admin group membership (unverified).
- **Route B — own VMM on WHP:** proven by Docker VMM (Home, per-user, no admin after feature enablement, memory give-back, big virtiofs wins). Same codebase as macOS if built on libkrun/OpenVMM-style Rust VMM. Needs own virtiofs server for NTFS, own net stack (Consommé-like user-mode networking is the right model).
- Windows ARM64 is the weakest platform: hcsshim disables KernelDirect/VPMem, Docker VMM and libkrun are x86-only; only WSL/HCS and OpenVMM claim Arm64.
- VPMem 64/128 and SCSI LUN limits cap simultaneously attached layer devices → prefer one merged EROFS device per image (EROFS multi-device) or file-backed mounts over virtiofs.

### Gaps
- Whether non-Microsoft apps can create HCS Linux utility VMs with virtiofs on Home without elevation; HCS SCSI LUN limits (background: 64 per controller, unverified).
- WSL kernel/initrd sizes, idle RAM: no numbers found.
- NTFS bind-mount fidelity (case sensitivity, POSIX modes, symlinks, Defender overhead) not researched.
- Docker VMM's memory-reclaim mechanism on WHP is not disclosed.

---

## 3. Guest memory footprint, elasticity, and boot time (RAM-only rootfs trade-off)

### Takeaway
MicroVM overhead is tiny (Firecracker: ≤5 MiB VMM overhead, ≤125 ms to init). The real cost of a diskless design is that anything in initramfs/tmpfs is guest RAM, and that give-back of freed guest RAM is unreliable on VZ. Docker VMM, OrbStack and WSL 2 show reclaim is achievable when you control the VMM; Hyper-V backend and VZ show what happens when you do not.

### Cited Findings
- Firecracker [P]: ≤125 ms from `InstanceStart` to guest `/sbin/init`; VMM start ≤8 CPU-ms (6–60 ms wall); ≤5 MiB VMM overhead for 1 vCPU/128 MiB; >95% bare-metal compute; storage up to 1 GiB/s. — [Firecracker SPECIFICATION.md](https://raw.githubusercontent.com/firecracker-microvm/firecracker/main/SPECIFICATION.md)
- Apple containerization: "sub-second start times" [P]. — [apple/containerization](https://github.com/apple/containerization)
- VZ balloon is cooperative only: guest "may" return pages; otherwise size unchanged [P]. — [Apple balloon docs](https://developer.apple.com/documentation/virtualization/vzvirtiotraditionalmemoryballoondevice.md)
- Apple `container`: `--memory 16g` may show ~2 GiB used (lazy allocation) but freed pages are not returned to host [P]. — [apple/container overview](https://raw.githubusercontent.com/apple/container/main/docs/technical-overview.md)
- libkrun: free-page reporting via virtio-balloon [P]. — [containers/libkrun](https://github.com/containers/libkrun)
- Docker VMM: "Returns idle memory to the host when containers aren't active"; requires ≥4 GB VM allocation; "Reduces engine and container start-up time" [P]. — [Docker VMM docs](https://docs.docker.com/desktop/features/vmm/)
- Backend taxonomy per Docker [P]: "Some reserve a fixed amount up front and hold all of it… Others start small and grow as your containers need more, but keep that memory after the work is done." — [Docker VMM GA](https://www.docker.com/blog/announcing-docker-vmm-ga/)
- OrbStack 1.7.0 tracks in-use vs releasable guest RAM and releases it under host pressure [P]. — [OrbStack blog](https://orbstack.dev/blog/dynamic-memory)
- Free-page reporting definition [S]. — [Red Hat Developer](https://developers.redhat.com/articles/2024/03/13/save-memory-openshift-virtualization-using-free-page-reporting)
- EROFS via virtio-pmem lets "the host page cache… be easily shared at a finer sub-image granularity" [P]. — [EROFS merging docs](https://erofs.docs.kernel.org/en/latest/merging.html)
- Kata: kernel "highly optimized for kernel boot time and minimal memory footprint"; initrd is the smallest/fastest guest image type; virtio-fs DAX cache default 0 [S]. — [Kata architecture](https://github.com/kata-containers/kata-containers/blob/51bf98073d0c2e7b83bf2320be827e0942b9316a/docs/design/architecture.md), [Kata images wiki](https://github.com/kata-containers/kata-containers/wiki/Kata-images)
- boot2docker ran "completely from RAM"; ISO ≈ 23–45 MB by era; boot ≈ 5–6 s [S]. — [boot2docker README mirror](https://github.com/wfarr/boot2docker), [TechTarget](https://www.techtarget.com/it-infrastructure/definition/Boot2Docker)

### Inferences
- Keep the initramfs to a few MB (init + agent). Ship dockerd/containerd/runc/BuildKit as a read-only EROFS **file on the host** attached as a block/pmem device: it costs ~100+ MB of disk once but only touched pages of RAM — avoiding the classic "RAM-disk rootfs eats 200 MB" penalty of boot2docker-style designs.
- Double page-cache (host + guest) is the hidden RAM tax of file-backed block devices. Mitigate with `uncached` mode on VZ for layer devices, or DAX (virtio-pmem / VPMem / virtiofs-DAX in a custom VMM).
- Elasticity ranking: free-page reporting in a custom VMM > guest-agent-driven balloon with `drop_caches`/compaction on VZ (works only as far as the guest cooperates) > nothing. virtio-mem is not offered by VZ or HCS (background knowledge, unverified).
- Docker VMM's 4 GB minimum allocation suggests even a container-optimised VM is not a "tens of MB" guest; allocation ≠ resident use though.

### Gaps
- No verified MB sizes for Kata/Apple/WSL/LCOW kernels and initrds (background guess: 5–15 MB compressed kernel, 20–45 MB uncompressed arm64 `Image`, 3–30 MB initrd). Needs measurement.
- No measured idle RSS for dockerd-in-microVM; no boot-time figures for VZ or WHP direct-kernel boot.

---

## 4. Docker compatibility surface: unmodified dockerd in the guest vs re-implementing the API

### Takeaway
Every Docker-API re-implementation (Podman compat, socktainer on Apple container, WSLC's own CLI) has gaps in exactly the workflows that matter — BuildKit/buildx, Compose, Testcontainers/Ryuk, shared-kernel flags. "Everything keeps working" is only credible with the real Moby stack in the guest and new code limited to VM plumbing and storage. Docker Desktop, OrbStack and Docker VMM all do this.

### Cited Findings
- OrbStack: "A Docker engine runs alongside Linux machines in the OrbStack VM… The engine's server socket is forwarded to macOS." [P] — [OrbStack architecture](https://docs.orbstack.dev/architecture)
- Docker Engine: "The containerd image store is the default storage backend for Docker Engine 29.0 and later on fresh installations"; default snapshotter overlayfs; not available with `userns-remap`; pluggable snapshotters (stargz, nydus, overlaybd, soci) are supported and enable lazy pulling. [P] — [Docker containerd image store docs](https://docs.docker.com/engine/storage/containerd/)
- With lazily pulled images whose content is missing from the content store, "`docker save` can fail or produce an incomplete archive without reporting an error" and "`docker push` cannot upload missing layers" (can reuse them if the registry already has them). [P] — [same](https://docs.docker.com/engine/storage/containerd/)
- Engine 29 raised min API to 1.44, later reportedly lowered to 1.40 in 29.4.1; override `DOCKER_MIN_API_VERSION` [S]. — [Engine 29 release notes](https://docs.docker.com/engine/release-notes/29.md)
- socktainer: Docker REST API over Apple containerization, targets Engine API v1.51, "partial" compatibility, "under heavy development"; a user guide reports `docker build` only with `DOCKER_BUILDKIT=0` and that full Compose parity "requires running dockerd inside a VM"; Ryuk troubleshooting section exists [S]. — [socktainer docs](https://socktainer.github.io/docs/intro), [Testcontainers tutorial](https://socktainer.github.io/tutorial/testcontainers), [Zenn guide](https://zenn.dev/7kaji/articles/3ef5ca3ca4031e)
- Per-container-VM runtimes diverge on `--pid`, `--network host`, etc. [S]. — [container-compose limitations](https://full-chaos.github.io/container-compose/current/site/guides/limitations-and-gotchas/)
- Podman: "not 100% compatible with the Moby API" (Testcontainers maintainer); Ryuk flaky in some setups; BuildKit API "still pending" as of 2022 [S, dated]. — [testcontainers-dotnet #797](https://github.com/testcontainers/testcontainers-dotnet/discussions/797), [testcontainers-go #2264](https://www.github.com/testcontainers/testcontainers-go/issues/2264), [Red Hat blog](https://www.redhat.com/en/blog/podman-compose-docker-compose)
- WSLC has its own CLI and no Compose yet [P]. — [WSLC deep dive](https://devblogs.microsoft.com/commandline/wslc-architecture-deep-dive/)
- nerdbox: containerd on the macOS host, libkrun VM per container, EROFS snapshotter required (containerd ≥ 2.2, `-b4096`), experimental, Windows "soon" [P]. — [containerd/nerdbox](https://github.com/containerd/nerdbox)
- Bind-mount edge cases even in Docker's own VMM: MongoDB/Cassandra on virtiofs (Mac), 107-byte Unix-socket path limit and explicit share list (Windows) [P]. — [Docker VMM docs](https://docs.docker.com/desktop/features/vmm/)
- Workloads Docker itself benchmarks as representative: Compose `.:/app` bind mounts, dev containers, Testcontainers throwaway databases on the container's writable layer, image builds (`COPY`, `RUN npm install`) [P]. — [Docker VMM GA](https://www.docker.com/blog/announcing-docker-vmm-ga/)

### Inferences
- Recommended split: unmodified dockerd (containerd image store) + containerd + runc + BuildKit in one shared guest. New code = (1) host daemon: VMM lifecycle, `docker.sock` / `\\.\pipe\docker_engine` ⇄ vsock proxy, port publisher, file-share server + fs-event injection, layer-file manager; (2) guest init/agent; (3) a containerd **snapshotter (and content-store strategy)** making every layer / rw-layer / volume a host file. Docker officially supports alternative containerd snapshotters, so this is a supported extension point rather than a fork.
- The lazy-pull caveat is a direct warning for a "store layers only once" design: if compressed blobs are dropped from the content store, `docker save`/`push` break unless the store can regenerate them.
- Compatibility checklist (from Docker Desktop behaviour; background knowledge, not sourced here): `-p` to host localhost TCP/UDP; `host.docker.internal`; inotify on bind mounts; uid/gid and exec-bit mapping; ssh-agent socket; binfmt for amd64-on-arm64 (Rosetta on VZ, qemu-user elsewhere); DinD and kind/k3d (cgroup v2, privileged, nested overlayfs — nested overlay needs the rw layer on a real block FS, not virtiofs); host sleep clock sync; VPN/proxy/DNS tracking.
- Named volumes and container rw layers need full POSIX semantics → one sparse ext4/xfs image file per volume/container (as Apple container, WSLC "VHD volumes", and containerd EROFS `default_size` do), not host directories. Bind mounts are the only place host-FS semantics leak.

### Gaps
- Current Engine API version (≥1.51) and an authoritative endpoint list per client (compose, buildx, testcontainers, devcontainers) not obtained.
- No 2026 statement on Podman BuildKit support. kind/k3d/devcontainers not specifically researched.

---

## 5. Closest prior art and what each proves

### Takeaway
All ingredients exist separately — RAM-booted Docker VMs (boot2docker, LCOW), per-layer immutable image files passed to VMs (LCOW VHDs, containerd EROFS, Apple ext4 blocks), host-side containerd with a microVM (nerdbox) — but as of Dec 2026 no desktop product combines "one shared diskless VM + unmodified dockerd + every storage object a host file". Docker VMM, OrbStack and WSLC each keep one monolithic disk image.

### Cited Findings
- **boot2docker**: Docker's first Mac/Windows VM ran wholly from RAM off a ~23–45 MB ISO (Tiny Core) [S]. — [README mirror](https://github.com/wfarr/boot2docker), [TechTarget](https://www.techtarget.com/it-infrastructure/definition/Boot2Docker)
- **LCOW** [P]: `kernel` + `initrd.img`, up to 128 VPMem layer devices (default 64 × 4 GiB), SCSI fallback, Plan 9, GCS agent. — [constants.go](https://raw.githubusercontent.com/microsoft/hcsshim/main/internal/vm/vmutils/constants.go)
- **containerd EROFS snapshotter** [P]: one `layer.erofs` blob per layer, reproducible; "tar index mode" = small EROFS metadata image (512-byte blocks) + raw tar as `device-0.blob`; file-backed mounts need Linux ≥ 6.12 (else loop); rw layer can be a fixed-size block file (`default_size`); fs-verity / dm-verity / immutable flag; layers shared into VMs with "better performance and smaller memory footprints than virtiofs or 9p"; virtio-pmem FSDAX + page-cache sharing; also used by gVisor. — [containerd erofs.md](https://raw.githubusercontent.com/containerd/containerd/main/docs/snapshotters/erofs.md)
- **EROFS merging** [P]: EROFS can compose external payloads "such as… tarballs or other filesystems" via linear mappings; "only one EROFS mount will be passed in via virtio-blk or virtio-pmem instead of individual parts"; multi-device since Linux 5.16; fscache mode since 5.19 (Nydus). — [EROFS merging docs](https://erofs.docs.kernel.org/en/latest/merging.html)
- containerd's snapshotter does not yet implement fsmerge (2.1/2.2 docs) [S]. — [containerd 2.2 EROFS docs](https://containerd.io/docs/2.2/snapshotters/erofs/)
- **nerdbox** [P]: host containerd + EROFS + libkrun on macOS; on Linux can pass a host-mounted snapshot via virtio-fs; one VM per container (multi-container VM planned). — [containerd/nerdbox](https://github.com/containerd/nerdbox)
- **Apple container** [P]: per-container VM, host-built ext4 block images, vsock init. — [apple/containerization](https://github.com/apple/containerization)
- **Kata**: virtio-fs rootfs by default; devmapper block rootfs hot-plugged as virtio-blk is faster; Nydus/RAFS for lazy start [S]. — [Kata architecture](https://github.com/kata-containers/kata-containers/blob/51bf98073d0c2e7b83bf2320be827e0942b9316a/docs/design/architecture.md)
- **Fly.io** [P]: "what Firecracker wants is a set of block devices"; originally loop-file + copy tree; now a per-server containerd "as a cache", "configured to run on an LVM2 thin pool" (devmapper snapshotter), each VM gets a COW snapshot device. — [Docker without Docker](https://fly.io/blog/docker-without-docker/)
- Fly experimental overlaybd lazy block device via TCMU [S]. — [Fly community](https://community.fly.io/t/experimental-speedy-machine-creation-with-overlaybd/18958)
- **AWS Lambda** (ATC'23): layers flattened to one ext4 image, 512 KB content-hashed chunks, cross-image dedup, served to Firecracker as a block device, ~99.8% cache hit [S]. — [arXiv 2305.13162](https://arxiv.org/abs/2305.13162)
- **firecracker-containerd**: devmapper thin-pool snapshots as virtio-blk [S]. — [containerd devmapper docs](https://cos.googlesource.com/third_party/containerd/+/refs/heads/release-R129/docs/snapshotters/devmapper.md)
- **WSLC** [P]: HCS VM per session, session VHD for images, virtiofs + VHD volumes, user-mode networking. — [WSLC deep dive](https://devblogs.microsoft.com/commandline/wslc-architecture-deep-dive/)
- **Docker VMM** [P]: own VMM on HVF/WHP/KVM, memory reclaim, still "a separate disk image" per VMM. — [Docker VMM docs](https://docs.docker.com/desktop/features/vmm/)
- **OrbStack** [P]/[S]: shared-kernel VM, purpose-built services, virtiofs with dynamic caching, sparse 8 TB data image that auto-shrinks. — [architecture](https://docs.orbstack.dev/architecture), [FAQ](https://docs.orbstack.dev/faq)

### Inferences
- Strongest foundation: containerd's EROFS snapshotter/differ, with its root on host-file-backed storage. nerdbox proves host containerd + EROFS + libkrun runs on macOS today; what is missing for Docker compatibility is dockerd on top and one shared VM.
- Where layers are *built*: (a) host-side (`mkfs.erofs --tar` in the host daemon; guest gets a proxy snapshotter over vsock) or (b) guest-side writing through to host files. (b) is simpler and keeps stock containerd plugins; it requires either file-backed EROFS mounts on a virtiofs file (Linux ≥ 6.12; untested combination) or hot-attached block devices.
- Sparse monolithic images (OrbStack 8 TB, WSL `sparseVhd`, ASIF) show the incumbents' answer to disk bloat is "one image that shrinks". That fixes most of the user's complaint with far less work; per-object files go further (no fragmentation slack, no trim lag, deletable/inspectable per image, dedup across tools).
- LinuxKit / Alpine diskless / Tiny Core / gVisor rootfs overlay / Lima virtiofs / krunvm / Modal: not sourced (see Gaps). (Background knowledge, unverified: Docker Desktop's LinuxKit OS is already RAM-booted from kernel+initrd; only its data disk `Docker.raw` is persistent — the part this design replaces.)

### Gaps
- No sources retrieved for gVisor rootfs overlay, Lima `mountType: virtiofs`, krunvm, Modal's lazy FS, LinuxKit, Alpine diskless.
- No evidence of anyone running Docker's overlayfs lowerdirs directly from host *directories* on APFS/NTFS in production; all Mac/Windows prior art uses filesystem images (inference: ownership/xattr/device-node/case fidelity).

---

## 6. Hard limits: irreducible overhead and the theoretical minimum disk cost of a "1 GB image"

### Takeaway
Docker's own docs confirm today's default store keeps every layer twice (compressed + extracted). A single-copy EROFS-file-per-layer store can bring a "1 GB image" to roughly its uncompressed content size plus a few percent — or below it with EROFS compression — plus a one-time ~0.1–0.3 GB for kernel, initramfs and engine. Exactly "not a single byte more" is unattainable; "within a few percent, with no pre-allocated or slack space" is.

### Cited Findings
- "The containerd image store uses more disk space than the legacy storage drivers for the same images. This is because containerd stores images in both compressed and uncompressed formats, while the legacy drivers stored only the uncompressed layers." [P] — [Docker containerd image store docs](https://docs.docker.com/engine/storage/containerd/)
- Missing content-store blobs break `docker save`/`push` for those layers. [P] — [same](https://docs.docker.com/engine/storage/containerd/)
- EROFS snapshotter: per-layer blob; tar-index mode keeps the raw tar as the only data plus a 512-byte-block metadata image; normal mode 4096-byte blocks; optional per-file compression via mkfs options. [P] — [containerd erofs.md](https://raw.githubusercontent.com/containerd/containerd/main/docs/snapshotters/erofs.md)
- EROFS can map tarballs or other filesystems as external payloads with linear mappings. [P] — [EROFS merging docs](https://erofs.docs.kernel.org/en/latest/merging.html)
- VZ disk formats: RAW (sparse via `ftruncate`) or ASIF ("size… proportional to the actual data stored"). [P] — [Apple docs](https://developer.apple.com/documentation/virtualization/vzdiskimagestoragedeviceattachment.md)
- Incumbents still use one disk image: Docker VMM "separate disk image" [P] — [Docker VMM docs](https://docs.docker.com/desktop/features/vmm/); WSLC session VHD [P] — [WSLC deep dive](https://devblogs.microsoft.com/commandline/wslc-architecture-deep-dive/); OrbStack sparse 8 TB image [S] — [OrbStack FAQ](https://docs.orbstack.dev/faq)
- Fixed-cost reference: boot2docker's whole OS + Docker in a 23–45 MB ISO (2014–16) [S]. — [README mirror](https://github.com/wfarr/boot2docker)

### Inferences (budget; all estimates unless cited above)
- **Biggest avoidable waste = the duplicate copy.** Keep one representation per layer. Options: (i) EROFS layer file only, regenerate tar.gz on push (needs tar-split-like metadata for digest-exact reproduction, or accept re-upload with new digests); (ii) tar-index mode: keep the *uncompressed tar* + tiny index — single copy, digest of the uncompressed tar (diffID) stays verifiable, only gzip must be redone on push; (iii) keep compressed blob only and mount lazily (stargz/SOCI/zstd:chunked-style) — smallest, slowest.
- **Per-layer FS overhead:** EROFS uncompressed ≈ file bytes + ~1–3% metadata; ext4 image per layer (Apple style) pays inode tables/journal/4K rounding and free-space slack; unpacked host directories pay per-file cluster rounding on APFS/NTFS and lose POSIX fidelity.
- **Host granularity:** one file per layer ⇒ ≤ 4 KB rounding per layer — negligible.
- **Writable layers / volumes:** sparse image files cost written blocks + inner-FS metadata (a few MB for a small journal-less ext4); ephemeral containers can use a tmpfs upper (0 bytes disk, RAM instead). Deleting data only frees host space if discard reaches the host as a hole-punch — unverified on VZ/HCS; deleting the *whole* per-container file always frees everything, which is a structural advantage of per-object files over one big disk.
- **One-time fixed cost:** kernel 10–45 MB, initramfs 3–10 MB, engine bundle (dockerd, containerd, runc, buildkit, CNI, qemu-user) ~100–250 MB uncompressed (less as compressed EROFS), host daemon/VMM 10–50 MB. No pre-allocation, no swap file.
- **Result for an image with 1 GB uncompressed content:** ≈ 1.00–1.03 GB (uncompressed EROFS, DAX-friendly) or ≈ 0.4–0.6 GB (LZ4HC/zstd EROFS; ratio guess) versus ≈ 1.35–1.5 GB under today's containerd image store (compressed + extracted). For an image whose *compressed* pull size is 1 GB (often 2–3 GB extracted): ≈ 1 GB only with compressed EROFS or lazy-mounted compressed blobs; uncompressed storage costs the extracted size.
- **Irreducible:** kernel + init + engine; BuildKit cache (real data — must be stored as layer files and GC'd); logs; user data in volumes.

### Gaps
- No measured EROFS-vs-tar.gz-vs-ext4-image sizes on real images; benchmark needed.
- Can dockerd's containerd image store operate with the compressed blobs absent or regenerated on demand without breaking `push`/`save`/`history`? Docs indicate breakage; needs a custom content-store plugin or acceptance of 1× compressed + small index (lazy formats). Highest-impact open design question.
- Discard pass-through on VZ virtio-blk / HCS SCSI: unverified.

---

## 7. Engineering effort estimates and riskiest unknowns

### Takeaway
An MVP (unmodified dockerd in a diskless VM, per-layer host files) is a months-scale project per OS when built on VZ or libkrun (macOS) and on HCS or a WHP VMM (Windows). Product-grade parity is a multi-year tail: Docker needed from Desktop 4.35 (libkrun) to 4.101 (own VMM GA, Dec 2026) and still lists Rosetta, database-on-virtiofs and GPU gaps.

### Cited Findings
- Docker VMM timeline and residual gaps: libkrun-backed 4.35–4.85, own VMM from 4.86, GA in 4.101 on 1 Dec 2026; no Rosetta, MongoDB/Cassandra virtiofs failures, no GPU passthrough, no Windows Arm. [P] — [Docker VMM docs](https://docs.docker.com/desktop/features/vmm/), [GA blog](https://www.docker.com/blog/announcing-docker-vmm-ga/)
- Component maturity: libkrun Windows "in development" [P] — [libkrun](https://github.com/containers/libkrun); nerdbox "experimental" [P] — [nerdbox](https://github.com/containerd/nerdbox); OpenVMM host use "not yet ready" [S] — [The Register](https://www.theregister.com/2024/10/17/microsoft_preps_rust_hypervisor_for/); Apple container "many… features still unimplemented" [P] — [apple/container](https://raw.githubusercontent.com/apple/container/main/docs/technical-overview.md); WSLC lacks Compose at GA [P] — [WSLC deep dive](https://devblogs.microsoft.com/commandline/wslc-architecture-deep-dive/)
- OrbStack attributes its results to building "all important services… from scratch" [P]. — [OrbStack architecture](https://docs.orbstack.dev/architecture)

### Inferences (my own estimates — no external source)
- **macOS MVP (Apple silicon): ~2–4 engineer-months.** VZ or libkrun boot; guest init/agent; engine as EROFS file; socket proxy; port forwarding (gvisor-tap-vsock or TSI); virtiofs bind mounts; EROFS snapshotter with host-file layers; Rosetta binfmt (VZ). **Beta (+6–12 months):** memory elasticity, inotify, VPN/DNS, sleep/wake, sparse volumes with discard, GC and `docker system df` accounting, migration from Docker Desktop.
- **Windows MVP (x86_64): ~3–5 engineer-months via HCS** (reuse hcsshim + open-source WSL/WSLC code: init, Consommé-style networking, virtiofs) **or ~4–8 via a WHP VMM**; plus named-pipe endpoint, NTFS semantics, one-time feature enablement (admin + reboot). Windows Arm64: defer.
- A from-scratch VMM is not required for the disk goal; it is justified by memory give-back and file-sharing speed, and costs roughly a year-plus (Docker's path).
- **Cheapest 80% alternative** to mention in the report: keep one disk image but make it sparse + auto-trimmed (OrbStack/WSL approach) and switch dockerd to a single-copy snapshotter — removes most bloat with weeks of work.
- **Riskiest unknowns, ordered:**
  1. Presenting a growing set of host layer files to one long-lived VM (VZ: NBD pool / USB hot-plug / EROFS file-backed over virtiofs; HCS: SCSI hot-add limits).
  2. Single-copy storage vs dockerd's content-store expectations (`push`, `save`, digests).
  3. RAM: diskless guest + double page cache + weak give-back on VZ could trade tens of GB of disk for sticky GBs of RAM.
  4. Bind-mount and volume semantics on APFS/NTFS (databases, fsync, mmap, sockets, case sensitivity, inotify).
  5. Crash consistency and GC across thousands of independent files instead of one journaled disk.
  6. Windows Home/Arm64 and locked-down corporate machines.
  7. amd64 emulation speed without Rosetta when using a custom HVF VMM.

### Gaps
- No published effort data; all person-month figures are my estimates.
- Licensing not reviewed (libkrun Apache-2.0 and nerdbox Apache-2.0 confirmed [P]; others unverified).

---

## Blocked hosts

Hosts I wanted but the session proxy refused (HTTP 403 "network settings don't allow this host"):
- `openvmm.dev` (OpenVMM guide: device/host support matrix, production-readiness wording)
- `socktainer.github.io` (API parity table)
- `blogs.windows.com` (WSL open-source and WSLC GA announcements)
- `techcommunity.microsoft.com` (OpenVMM project post)
- `www.theregister.com` (OpenVMM coverage)
- `community.fly.io` (overlaybd rootfs posts)
- `modal.com` (lazy-loading image filesystem)
- `brooker.co.za` (Lambda snapshot/container loading)
- `kata-containers.github.io`, `firecracker-microvm.github.io` (docs sites; GitHub copies used instead)
- `support.apple.com`, `instagit.com`

Note: for the newly allowed hosts, the WebFetch tool still failed DNS for `docs.docker.com`, `www.docker.com`, `devblogs.microsoft.com`, `learn.microsoft.com`, `docs.orbstack.dev`, `orbstack.dev`; they were fetched successfully with `curl` through the proxy instead. `developer.apple.com` worked with WebFetch (use the `.md` URL suffix).
