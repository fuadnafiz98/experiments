# Root causes of Docker Desktop disk bloat on macOS and Windows (state as of December 2026)

Research notes. Sources: Docker Desktop release notes were read directly from docs.docker.com (latest release there: 4.103.0, 2026-12-15). Other Docker and Microsoft docs were read from their GitHub sources (`docker/docs`, `MicrosoftDocs/WSL`), and GitHub issues were read directly. Forum and blog content is quoted **from search-result snippets only** and is marked "(snippet)". See "Blocked hosts" at the end.

---

## 1. Why Linux containers need a Linux kernel (and so a VM), and what lives inside the VM disk

### Takeaway
Docker Desktop on both OSes runs dockerd/containerd inside a Linux VM, and everything Docker stores (image blobs, unpacked snapshots, container writable layers, build cache, named volumes, logs, plus Docker's own internal files) lives inside one ext4 filesystem inside one host-side disk-image file. Host disk use is therefore governed by the disk-image file's allocation, not by what Docker thinks it is using.

### Cited Findings
- Docker's Mac FAQ: "Docker Desktop stores Linux containers and images in a single, large 'disk image' file in the Mac filesystem. This is different from Docker on Linux, which usually stores containers and images in the `/var/lib/docker` directory." — [docker/docs macfaqs.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/troubleshoot-and-support/faqs/macfaqs.md)
- Docker Desktop "supports multiple Virtual Machine Managers (VMMs) to power the Linux VM that runs containers". Options in late 2026: **Docker VMM** (Docker's own VMM since Desktop 4.86; `libkrun`-based in 4.35–4.85 on Mac; available on Mac Apple silicon, Windows x86_64, and Linux from 4.98), Apple Virtualization framework (Mac default per the FAQ), WSL 2, Hyper-V. — [docker/docs vmm/_index.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/features/vmm/_index.md); [macfaqs.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/troubleshoot-and-support/faqs/macfaqs.md)
- HyperKit is "a legacy hypervisor"; "Current versions of Docker Desktop use the Apple Virtualization framework by default." (Historical: HyperKit + Docker.qcow2, later HyperKit + Docker.raw.) — [macfaqs.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/troubleshoot-and-support/faqs/macfaqs.md)
- "Each VMM stores its data in a separate disk image. Images, containers, and volumes that you create with one VMM aren't available in another. When you switch VMMs, the data from the previous VMM stays on disk." On Windows, Docker VMM's disk image defaults to `%LOCALAPPDATA%\Docker\vm-data`. — [vmm/_index.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/features/vmm/_index.md)
- The classic and containerd image stores are also separate: "When switching between them, images and containers from the inactive store remain on disk but are hidden until you switch back." — [docker/docs desktop containerd.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/features/containerd.md)
- WSL 2 "uses a virtualization platform", creating "a Virtual Hard Disk (VHD) to store files for each of the Linux distributions"; these "use the ext4 file system type and are represented on your Windows hard drive as an *ext4.vhdx* file." — [MicrosoftDocs/WSL disk-space.md](https://github.com/MicrosoftDocs/WSL/blob/main/WSL/disk-space.md)
- Docker Desktop's own internal files sit on the data disk: a user on Desktop 4.71 reported it "permanently keeping all historical versions of its internal ISO files inside `/mnt/docker-desktop-disk/isocache/entries`" (Windows/WSL2); on macOS a user saw no isocache but an `/oldroot` folder of 625 MB. — [Docker forum 151729 (snippet)](https://forums.docker.com/t/docker-desktop-wsl2-vhdx-grows-by-1-5gb-after-every-update-no-way-to-reclaim-space/151729)
- Container logs: Desktop 4.94.0 (2026-10-05) "Changed the default logging driver for new Linux containers to `local` to enable automatic log rotation and reduce disk usage." Before that, the default driver did not rotate. — [Docker Desktop release notes](https://docs.docker.com/desktop/release-notes/)
- Swap: Docker Desktop's VM swap file is "1 GB default" (Mac, Linux, Windows Hyper-V). In WSL 2 mode swap is a WSL setting: default "25% of memory size on Windows rounded up to the nearest GB", stored in a separate `%Temp%\swap.vhdx`. — [docker/docs settings.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/settings-and-maintenance/settings.md); [MicrosoftDocs/WSL wsl-config.md](https://github.com/MicrosoftDocs/WSL/blob/main/WSL/wsl-config.md)
- A 2020 HN commenter's description: "The 'native' Docker.app is an Hypervisor.framework virtual machine and an 8 GB Docker.raw image in your homedir… It definitely doesn't run containers under Darwin kernel." — [HN 23805983](https://news.ycombinator.com/item?id=23805983)

### Inferences
- Linux container images contain Linux ELF binaries that make Linux syscalls and rely on Linux-kernel-only features (namespaces, cgroups, overlayfs, seccomp). Neither XNU nor the NT kernel implements that ABI, so a real Linux kernel must run somewhere; on a non-Linux host that means a VM (WSL 2 is itself a lightweight Hyper-V utility VM). I did not fetch a primary source that states this in one sentence, so it is standard background rather than a cited finding.
- There are three accounting layers, each of which can leak: (a) Docker's view (`docker system df`), (b) the guest ext4 used blocks (`df` in the VM), (c) the host file's allocated blocks. Bloat = (c) − (a). (b) − (a) is data Docker doesn't account for (isocache, orphaned snapshots, logs, swap, hidden inactive image store). (c) − (b) is freed-but-not-discarded blocks.
- Switching VMM or image store silently doubles data, because the old disk image or store is kept, not migrated.

### Gaps
- No authoritative breakdown of the guest OS itself (kernel + initrd + system ISO size). The only number is ~1.5 GB of ISO blobs retained per Docker Desktop update in `isocache` on Windows (user report).
- Whether the 1 GB VM swap file lives inside Docker.raw or as a separate host file was not confirmed.

---

## 2. Docker.raw on macOS: sparse-file semantics, TRIM propagation, reclaim, reported failures

### Takeaway
Docker.raw is a sparse file on APFS: its apparent size (`ls -l`) is the configured maximum (since Desktop 4.42, the size of the physical disk), and real consumption is its allocated blocks (`du` / `ls -s`). Blocks return to macOS only when the guest issues discard/TRIM; Docker triggers that after image deletion and, since 4.20, faster for files deleted in containers. Many "Docker.raw is huge" complaints are therefore misreadings, but real cases of non-returned space remain open and unanswered by Docker.

### Cited Findings
- Official measurement method: `ls -klsh Docker.raw` in `~/Library/Containers/com.docker.docker/Data/vms/0/data`; the doc example shows `2333548` KB actually used (≈2.2 GiB) against a `64G` maximum. "Note that many tools report the maximum file size, not the actual file size." — [macfaqs.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/troubleshoot-and-support/faqs/macfaqs.md)
- Current official reclaim semantics: after `docker system prune`, "It might take a few minutes to reclaim space on the host. Space is only freed when images are deleted. Space is not freed automatically when files are deleted inside running containers. To trigger a space reclamation at any point, run `docker run --privileged --pid=host docker/desktop-reclaim-space`." — [macfaqs.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/troubleshoot-and-support/faqs/macfaqs.md)
- Default maximum size history, from release notes: 4.37.0 (2024-12-12) "The default disk usage limit for Docker Engine in new installations is now 1TB." 4.42.0 (2025-06-04) "Docker Desktop now sets the disk usage limit to the size of the physical disk on fresh install and reset to defaults on Mac and Linux." (The 64 GB in the FAQ example is historical.) — [Docker Desktop release notes](https://docs.docker.com/desktop/release-notes/)
- Reclaim-related release notes: 4.20.0 (2023-05-30) "You can now reclaim disk space more quickly when files are deleted in containers. Related to docker/for-mac#371." 4.44.0 (2025-08-07) "Fixed disk corruption on DockerVMM when reclaiming disk space." 4.90.0 (2026-09-07) "Fixed a bug where repeatedly replacing files on a shared folder leaked VM disk space until Docker Desktop was restarted." 4.94.0 (2026-10-05) "Improved VM disk creation speed and reduced host disk space usage by skipping unnecessary inode table zeroing on sparse and pre-zeroed storage." — [Docker Desktop release notes](https://docs.docker.com/desktop/release-notes/)
- Historical wording (2018 docs): for `Docker.raw`, "space on the host should be reclaimed within a few seconds"; for `Docker.qcow2`, "space will be freed by a background process after a few minutes"; the manual trigger then was `docker run --privileged --pid=host justincormack/nsenter1 /sbin/fstrim /var/lib/docker`. — [docker/docs PR 6944](https://github.com/docker/docs/pull/6944/files/5e715eabea441c9b8cf8a9e2f69dbf8fbd0752fc)
- Historical mechanism (2017 post by Docker engineer djs55, snippet only): a task listens for image-deletion events, waits a few seconds, then runs `fstrim`; the file grows as the guest writes and does not shrink on delete unless trimmed. — [djs55 blog (snippet)](https://djs55.github.io/jekyll/update/2017/11/27/docker-for-mac-disk-space.html)
- Historical qcow2 era: "Docker.qcow2 never shrinks" opened Aug 2016 (41 GB file after deleting 141 images; a zero-fill + `qemu-img convert` workaround took a file from 12 GB to 772 MB). Closed 30 May 2023 citing 4.20. A user that month reported pruning freed only 11 of 58 GB and deleting Docker.raw was the only full recovery. — [docker/for-mac #371](https://github.com/docker/for-mac/issues/371)
- Shrinking the maximum is destructive: "When you reduce the maximum size, the current disk image file is deleted, and therefore, all containers and images are lost." — [macfaqs.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/troubleshoot-and-support/faqs/macfaqs.md)
- No compaction feature: "Simple Way to Shrink Docker.raw Disk" (builds using 120+ GB; only fix is deleting the image) was closed as duplicate of roadmap #771, open since 2 Jan 2025 with no Docker staff reply. One user there reported a 1 TB Docker.raw created when ~100 GB was needed; another (Jun 2026) countered that a 137 GB apparent file used about 480 MB on disk. — [docker/for-mac #7517](https://github.com/docker/for-mac/issues/7517); [docker/roadmap #771](https://github.com/docker/roadmap/issues/771)
- Open bug since Jun 2023, no staff reply, reports through Jul 2025 (Desktop 4.43.2): Desktop showed ~180 GB of a 183 GB disk used while `docker system df` showed ~30 GB; another user had ~7 GB unaccounted for after pruning; limits of 8 or 16 GB displayed as ~33 GB. — [docker/for-mac #6865](https://github.com/docker/for-mac/issues/6865)
- Forum reports (snippets): Docker.raw 104 G by `ls` but ~69 G by `du` after pruning; lowering the limit to 8 GB left Docker.raw at 34 GB after recreation. — [forum 123497 (snippet)](https://forums.docker.com/t/docker-raw-is-way-too-big/123497); [forum 147964 (snippet)](https://forums.docker.com/t/docker-desktop-mac-ignoring-the-disk-usage-limit-i-specified-in-settings-resources/147964)
- HN commentary that many complaints are sparse-file misunderstandings ("if you want to look at the physical size of a file… you don't use ls, you use du"). — [HN 23590810](https://news.ycombinator.com/item?id=23590810)

### Inferences
- On macOS the path for giving space back exists and works online (discard → hole-punch in the sparse file), unlike stock Windows. Residual Mac bloat is mostly (i) data Docker still holds (build cache, unused images, volumes, double-stored layers), (ii) files deleted inside running containers or volumes not yet trimmed, and (iii) bugs.
- A raw sparse file has no format overhead: allocated size ≈ guest-used blocks + untrimmed garbage. The Mac floor is "ext4 metadata + Docker internals + image data as containerd stores it".
- With the limit now equal to the physical disk, the guest filesystem never feels pressure, so `ls` on Docker.raw will show the whole disk size; this explains the 137 GB and 1 TB apparent sizes reported.

### Gaps
- No primary source describes discard behaviour specifically under Apple Virtualization.framework or the post-4.86 Docker VMM (whether ext4 is mounted with online `discard` or relies on periodic `fstrim`). Community claims that "4.28+/4.34+ reclaim automatically" come from one commenter promoting a cleanup app and are unconfirmed.
- No published measurement of Docker.raw allocated size on a fresh zero-image install in 2026. Data points: ~2.2 GiB in the doc example (age unknown), ~480 MB in a Jun 2026 user comment, 1.16 GB idle in 2016 (qcow2, historical).
- Docker.app bundle size on disk: no source found.
- Intel Mac specifics in 2026 were not researched beyond the FAQ calling HyperKit legacy.

---

## 3. Windows: why the VHDX only grows; compaction; sparse VHD; docker_data.vhdx

### Takeaway
On Windows the data disk is a dynamically expanding VHDX that grows on write and does not shrink by itself. Docker added automatic reclamation for WSL 2 in 4.34 (Aug 2024) but **"temporarily disabled VHDX compaction for the WSL data disk" in 4.59 (Feb 2026)**, and no later release note re-enables it. WSL's own sparse VHD is still experimental and off by default after a corruption scare. The only structural change is Desktop 4.100 (Nov 2026): new Docker VMM installs on Windows use a sparse raw disk instead of VHDX.

### Cited Findings
- WSL 2 VHDs are "initially allocated a 1TB maximum" (512 GB before WSL 0.58.0, 256 GB earlier); "WSL mounts a VHD that will expand in size as you use it". `defaultVhdSize` default = 1099511627776 (1 TB). — [disk-space.md](https://github.com/MicrosoftDocs/WSL/blob/main/WSL/disk-space.md); [wsl-config.md](https://github.com/MicrosoftDocs/WSL/blob/main/WSL/wsl-config.md)
- `sparseVhd` is under `[experimental]`, bool, **default `false`**: "When set to `true`, any newly created VHD will be set to sparse automatically." `autoMemoryReclaim` default is `dropCache` (values `disabled`/`gradual`/`dropCache`); it concerns RAM, not disk. — [wsl-config.md](https://github.com/MicrosoftDocs/WSL/blob/main/WSL/wsl-config.md)
- Sparse VHD was disabled in WSL with the message "Sparse VHD support is currently disabled due to potential data corruption", overridable with `wsl.exe --manage <Distro> --set-sparse true --allow-unsafe` (seen June 2025). — [microsoft/WSL #13075](https://github.com/microsoft/WSL/issues/13075)
- The corruption issue "vhdx files becoming corrupted since 2.0.4.0 pre-release install" (opened 8 Oct 2023; corruption "within an hour or two" with `sparseVhd` on) is **still open** with no confirmed root cause. A community tester on WSL 3.0.3 (Nov 2026) reported ~4 TB of churn, ~120 disruptions and 8.6 M discards with zero verify errors (no real power-cut test). — [microsoft/WSL #10609](https://github.com/microsoft/WSL/issues/10609)
- WSL 3.0.2 (pre-release, 5 Oct 2026): "Enable experimental sparse VHD creation". WSL 3.0.5 (3 Nov 2026, marked Latest): "Fix encrypted disk support for compact", "Fix VHD operations on older Windows versions". WSL 3.1.0 (pre-release, 11 Dec 2026): no sparse/trim changes; "Avoid stale WSL swap file". — [microsoft/WSL releases](https://github.com/microsoft/WSL/releases); [3.0.2](https://github.com/microsoft/WSL/releases/tag/3.0.2); [3.1.0](https://github.com/microsoft/WSL/releases/tag/3.1.0)
- Docker Desktop release notes on Windows disk handling — [Docker Desktop release notes](https://docs.docker.com/desktop/release-notes/):
  - 4.34.0 (2024-08-29): "Windows now supports automatic reclamation of disk space in Docker Desktop for WSL2 installations using a managed virtual hard disk."
  - 4.59.0 (2026-02-02): "Temporarily disabled VHDX compaction for the WSL data disk to improve stability."
  - 4.87.0 (2026-08-17): "Fixed the virtual disk limit not being applied when lowered on Windows with Hyper-V"; "Fixed the disk usage limit slider being hidden and ignored for the Docker VMM backend on Windows".
  - 4.95.0 (2026-10-12): "Fixed an issue where the Hyper-V VM could fail to start after a restart because its disk was still being compacted." (So the Hyper-V backend does compact its disk.)
  - 4.100.0 (2026-11-19): "Added sparse raw disk format (`DockerDesktop.raw`) for new Docker VMM installations, replacing VHDX to prevent `meta.db` corruption; existing installations are unaffected."
  - 4.101.0: "Docker Desktop no longer disables proactive memory compaction and watermark boosting in the WSL 2 kernel that all WSL distros share."
- Docker Desktop (WSL 2 backend) keeps data at `%LOCALAPPDATA%\Docker\wsl\disk\docker_data.vhdx` (snippet). Manual compaction: quit Docker Desktop, `wsl --shutdown`, then `Optimize-VHD -Path … -Mode Full` (needs Hyper-V tools, not on Windows Home) or diskpart `select vdisk` / `attach vdisk readonly` / `compact vdisk` / `detach vdisk`; an `fstrim` first is needed or compaction "succeeds" and the file barely changes. — [forum 152616 (snippet)](https://forums.docker.com/t/one-click-script-to-shrink-docker-data-vhdx-on-windows-prune-fstrim-diskpart-compact/152616); [woshub (snippet)](https://woshub.com/shrink-wsl2-and-docker-desktop-vhdx-files-in-windows/)
- Docker's disk limit is ignored on WSL 2 (open, no staff reply, Desktop 4.92.0, Oct–Nov 2026): `DiskSizeMiB`=65536 but the data disk inside the VM is 1006.9 G; used inside VM 56.9 G vs `docker_data.vhdx` 264 GB on a 500 GB drive with 18 GB free. A second user: 57.8 G used vs 144.8 GB file (~87 GB reclaimable), sparse flag not set, and `wsl --manage --resize` cannot reach `docker_data.vhdx` because it is attached as a bare disk, not a registered distro. — [docker/desktop-feedback #728](https://github.com/docker/desktop-feedback/issues/728)
- Compaction can fail outright (Desktop 4.71.0, WSL 2.7.3, May 2026): VHDX ~15.9 GB vs `docker system df` ~12.4 GB, growing ~1.5 GB per Desktop update; `fstrim` reported "990GB trimmed" with no host change; diskpart compact gave no change; `--set-sparse true` was blocked without `--allow-unsafe`; `Optimize-VHD -Mode Full` errored that the VHDX is sparse or in use. Closed as duplicate, no staff reply. — [docker/desktop-feedback #412](https://github.com/docker/desktop-feedback/issues/412)
- Hyper-V backend and Docker VMM on Windows use their own separate disk images; installer flags `--hyper-v-default-data-root` and `--wsl-default-data-root` set locations. — [vmm/_index.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/features/vmm/_index.md); [windows-install.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/setup/install/windows-install.md)
- Docker requires WSL ≥ 2.1.5 (≥ 2.6 for Enhanced Container Isolation). — [wsl/best-practices.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/features/wsl/best-practices.md)

### Inferences
- The asymmetry with macOS is structural: a dynamic VHDX allocates blocks on first write and cannot de-allocate them online unless the file is NTFS-sparse and discards are honoured. Without that, the file converges on the high-water mark of guest usage until an offline compact.
- The 2026 reports of 2.5–4.6x bloat on Desktop 4.92 (issue #728) are consistent with automatic compaction having been switched off since 4.59; the release notes show no re-enable up to 4.103. This link is my reading, not a Docker statement.
- Because the ext4 filesystem believes it has ~1 TB, the allocator has no pressure to reuse freed blocks, which spreads writes over fresh blocks and speeds host-file growth under churn. Inference from the #728 numbers.
- Docker's own move to a sparse raw file on Windows (4.100, Docker VMM only) indicates that sparse raw + discard, not VHDX, is the direction even for the vendor. A design targeting "disk ≈ images" on Windows needs sparse storage with reliable discard, or layer data stored as ordinary host files.

### Gaps
- No release note between 4.59 and 4.103 mentions re-enabling WSL VHDX compaction; I could not confirm its status beyond that absence. The forum claim that "a bug causing VHDX growth was fixed in Docker Desktop 4.76" matches no release-note line I found. The "16 GB reclaim threshold" attributed to 4.34 is not in the release-note text.
- No measurements of the new Windows `DockerDesktop.raw` (4.100+) reclaim behaviour were found.
- The changeover from `docker-desktop-data` (`ext4.vhdx`) to a single `docker_data.vhdx` was not dated; it is probably the 4.34 "managed virtual hard disk", unconfirmed.
- Windows 10 vs 11 differences were not found in any source.

---

## 4. The containerd image store: double storage and what a "1 GB image" really costs

### Takeaway
Yes: with the containerd image store (default in Docker Desktop, and in Docker Engine 29.0+ fresh installs) every layer is kept twice, as the compressed registry blob and as an unpacked snapshot. In the one maintainer-published example the compressed copy is about a quarter of total disk use, i.e. roughly 1.3x the classic overlay2 footprint. A fix (discard compressed blobs / lazy unpack) is only an open RFC targeted at Engine 30.

### Cited Findings
- "The containerd image store is the default storage backend for Docker Engine 29.0 and later on fresh installations"; upgraded hosts stay on overlay2 until enabled. Docker Desktop "uses containerd as its image store by default". — [docker/docs engine containerd.md](https://github.com/docker/docs/blob/main/content/manuals/engine/storage/containerd.md); [desktop containerd.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/features/containerd.md)
- "The containerd image store uses more disk space than the legacy storage drivers for the same images. This is because containerd stores images in both compressed and uncompressed formats, while the legacy drivers stored only the uncompressed layers." — [engine containerd.md](https://github.com/docker/docs/blob/main/content/manuals/engine/storage/containerd.md)
- Maintainer (vvoland, May 2025) examples, "Disk usage / Content size": golang:1.22 = 1.21 GB / 289 MB; golang:1.20 = 1.26 GB / 319 MB; golang:1.24-alpine (two platforms) = 779 MB / 162 MB; "the compressed content is roughly 1/4 of the total disk space". — [moby/moby #50103](https://github.com/moby/moby/issues/50103)
- RFC "containerd image store: Smarter image storage management" (opened 24 Nov 2025, **open**, milestone 30.0.0): "we store the image data twice"; "Snapshots are 1:1 reproducible from the distributable blobs while the reverse is not always true". Proposed knobs (names TBD): `lazy-unpack`, `snapshot-gc-time`, `discard-compressed-blobs`; suggested developer default `lazy-unpack=true discard-compressed-blobs=false snapshot-gc-time=72h`, host default `lazy-unpack=false discard-compressed-blobs=true snapshot-gc-time=-1`. A Dec 2026 comment notes `containerd.WithDiscardUnpackedLayers()` already exists for import. — [moby/moby #51581](https://github.com/moby/moby/issues/51581)
- containerd's store lives outside Docker's data-root (`/var/lib/containerd`), so tools that only look at `/var/lib/docker` undercount. — [engine containerd.md](https://github.com/docker/docs/blob/main/content/manuals/engine/storage/containerd.md)
- Accounting gaps on the containerd store: `docker system df` showing 265.5 GB used for images with no images present; orphaned snapshots not garbage-collected; prune output overstating freed space (147.6 MB reported vs 72.7 MiB freed on Engine 29.9). — [moby/moby #52539](https://github.com/moby/moby/issues/52539); [coollabsio/coolify #7270](https://github.com/coollabsio/coolify/issues/7270); [maximilianfeix/dockdu PR 29](https://github.com/maximilianfeix/dockdu/pull/29)
- Lazy-pulling snapshotters (stargz, nydus, overlaybd, soci) can run an image without all content in the content store, at the price that `docker save`/`push` may be incomplete. — [engine containerd.md](https://github.com/docker/docs/blob/main/content/manuals/engine/storage/containerd.md)

### Inferences
- Reading the golang:1.22 row as total 1.21 GB, of which 289 MB is compressed content: unpacked ≈ 0.92 GB, so containerd-store total / overlay2-equivalent ≈ **1.31x**, and total / compressed registry size ≈ **4.2x**. For golang:1.20: ≈ 1.34x and 3.9x. These depend on compressibility; a poorly compressible image approaches 2x overlay2.
- So "a 1 GB image" is ambiguous by a factor of about 3–4: an image whose *compressed* size is 1 GB costs roughly 3–4 GB unpacked on overlay2 and roughly 4–5 GB on the containerd store; an image that `docker images` (containerd store) lists as 1 GB already includes both copies and costs about 1 GB of guest blocks, before ext4 and host-file overhead. Extrapolated from the golang examples only.
- The floor for "runnable image on disk" is the compressed size only if layers can be mounted without unpacking (seekable/lazy formats such as eStargz, SOCI, EROFS/nydus, or a compressing filesystem). With standard gzip tar layers and overlayfs the floor is the uncompressed size, or less if the backing filesystem compresses transparently.
- Running a container adds only its writable layer plus logs, so the user's goal mostly concerns pull-time storage and the host-file layer.

### Gaps
- No independent benchmark of the containerd-store vs overlay2 ratio across varied images; the 1/4 figure is one maintainer's example.
- Whether any shipped Engine 29.x or Desktop release already exposes `discard-compressed-blobs` or lazy unpack was not confirmed; the RFC was open in December 2026.
- Could not confirm whether the "Disk usage" column in #50103 counts shared layers once or per image.

---

## 5. Fixed baseline overheads

### Takeaway
Hard numbers for the fixed cost are scarce: the sourced items are a 1 GB default VM swap (Mac/Hyper-V), WSL swap of 25% of RAM in a separate VHDX, a 4 GB minimum VM memory for Docker VMM, and an apparent 0.5–2.3 GB near-empty disk image. App bundle and VM OS image sizes are not published.

### Cited Findings
- Swap: "1 GB default" for the Docker Desktop VM (Mac, Linux, Windows Hyper-V); VM memory "defaults to 50% of your host's memory". — [settings.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/settings-and-maintenance/settings.md)
- WSL 2 swap default: 25% of Windows memory rounded up to the nearest GB, at `%Temp%\swap.vhdx`. — [wsl-config.md](https://github.com/MicrosoftDocs/WSL/blob/main/WSL/wsl-config.md)
- Docker VMM requires at least 4 GB of memory allocated to the Linux VM. — [vmm/_index.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/features/vmm/_index.md)
- Stated system requirements mention RAM only (Mac: at least 4 GB; Windows: 8 GB); no disk-space requirement. Windows install locations: `C:\Program Files\Docker\Docker` (all users) or `%LOCALAPPDATA%\Programs\DockerDesktop` (per-user). — [mac-install.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/setup/install/mac-install.md); [windows-install.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/setup/install/windows-install.md)
- Near-empty disk image data points: 2,333,548 KB in the doc example; ~480 MB actual for a 137 GB apparent file (user, Jun 2026). — [macfaqs.md](https://github.com/docker/docs/blob/main/content/manuals/desktop/troubleshoot-and-support/faqs/macfaqs.md); [docker/roadmap #771](https://github.com/docker/roadmap/issues/771)
- Disk creation cost was reduced in 4.94.0 by "skipping unnecessary inode table zeroing on sparse and pre-zeroed storage". — [Docker Desktop release notes](https://docs.docker.com/desktop/release-notes/)
- Windows per-update residue: ~1.5 GB of stale ISO blobs kept per Docker Desktop update, with updates "almost weekly". — [docker/desktop-feedback #412](https://github.com/docker/desktop-feedback/issues/412)

### Inferences
- On Windows/WSL 2 with 16 GB RAM, default WSL swap can reach 4 GB of host disk in `swap.vhdx`, outside any Docker accounting (dynamic VHDX, so it grows only as used).
- ext4 on a ~1 TB virtual disk carries metadata (inode tables, journal) proportional to the virtual size, which is why inode-table zeroing mattered; the VM system image is probably 1–1.5 GB judging from the isocache growth. Both are guesses.

### Gaps
- Docker.app size, the Windows install directory size, and the VM boot/system image size: no source found. These need direct measurement.
- Fresh-install, zero-image size of `docker_data.vhdx` / `DockerDesktop.raw`: no source found.

---

## 6. Published real-world measurements of bloat

### Takeaway
Published reports show host disk files 1.3x to about 6x larger than what Docker reports, with Windows consistently worse in 2026; all are anecdotes from issues, forums and blogs, not controlled measurements.

### Cited Findings
| Platform | Host file | Docker-reported / in-VM used | Ratio | Source |
|---|---|---|---|---|
| Windows WSL2, Desktop 4.92 (Oct 2026) | 264 GB | 56.9 G used in VM | 4.6x | [desktop-feedback #728](https://github.com/docker/desktop-feedback/issues/728) |
| Windows WSL2, Desktop 4.92 (Nov 2026) | 144.8 GB | 57.8 G used in VM | 2.5x | [desktop-feedback #728](https://github.com/docker/desktop-feedback/issues/728) |
| Windows WSL2, Desktop 4.71 (May 2026) | 15.9 GB | 12.4 GB `docker system df` | 1.3x | [desktop-feedback #412](https://github.com/docker/desktop-feedback/issues/412) |
| macOS, Desktop 4.19 (2023) | ~180 GB used of 183 GB (Desktop UI) | ~30 GB `docker system df` | 6x | [for-mac #6865](https://github.com/docker/for-mac/issues/6865) |
| macOS (May 2023) | 58 GB, prune freed 11 GB | n/a | n/a | [for-mac #371](https://github.com/docker/for-mac/issues/371) |

- Windows compaction results (snippets): 145.2 GB → 52.0 GB; 171 GB → 112 GB; 113 GB → 94 GB after pruning build cache older than 7 days; `ext4.vhdx` 377.7 GB → 117.2 GB with Optimize-VHD; a VHDX growing to 150–160 GB within hours. — [forum 152616 (snippet)](https://forums.docker.com/t/one-click-script-to-shrink-docker-data-vhdx-on-windows-prune-fstrim-diskpart-compact/152616); [Medium/rigel (snippet)](https://medium.com/rigel-computer-com/docker-has-been-hoarding-your-disk-space-for-years-3b378ec4d63f); [dev.to hamada147 (snippet)](https://dev.to/hamada147/docker-on-windows-eating-your-c-drive-how-i-reclaimed-over-350gb-from-bloated-vhdx-files-11dm); [forum 151236 (snippet)](https://forums.docker.com/t/dockers-vhdx-takes-up-150gb-after-a-few-hours/151236)
- Same failure in another WSL-based tool: Rancher Desktop VHDX of 80 GB with 3 GB of images (snippet). — [Rancher forum (snippet)](https://forums.rancher.com/t/extreme-growth-of-vhdx-file/44091)
- Part of some gaps is unit mismatch: `docker system df` prints decimal GB while VHDX sizes are often read in GiB (about 7%). — [kEchiCZ/GEX #1573](https://github.com/kEchiCZ/GEX/issues/1573)
- `docker builder prune --max-used-space 20gb` and `--reserved-space 20gb` both reclaimed 0 B from a 30 GB build cache while an age filter worked (snippet). — [forum 152616 (snippet)](https://forums.docker.com/t/one-click-script-to-shrink-docker-data-vhdx-on-windows-prune-fstrim-diskpart-compact/152616)

### Inferences
- Ranked contributors to bloat, combining all sections: (1) freed-but-never-returned blocks in the host disk file (dominant on Windows; 2.5–4.6x in 2026 reports); (2) data Docker holds that users don't think of as "images" (build cache, unused images, volumes); (3) containerd double storage (about 1.3x on the image portion); (4) data invisible to `docker system df` (isocache, orphaned snapshots, inactive image store or VMM disk, logs, swap); (5) fixed VM/app baseline.
- The 1.3x case (#412) is near the floor for the current architecture with little churn, suggesting the remaining gap there is Docker-internal data rather than untrimmed blocks.

### Gaps
- No HN thread dedicated to Docker.raw/VHDX bloat with measurements was found via HN Algolia; only scattered comments.
- No 2026 macOS report gives both the `du` size of Docker.raw and `docker system df` side by side.
- No controlled experiment (pull N GB, delete, measure host file) was found for either OS.

---

## Blocked hosts

Hosts the proxy refused (DNS failure) that I wanted:
- `forums.docker.com` — many 2026 user reports with numbers; used via search snippets only.
- `dev.to` — the "reclaimed over 350GB" VHDX write-up.
- `djs55.github.io` — the Docker engineer's 2017 post on Docker.raw, TRIM and sparse files.

Also unavailable: the GitHub API through `gh` ("GitHub access to this repository is not enabled for this session") for microsoft/WSL, so issue and release pages were read as HTML and long threads were truncated (for example for-mac #371 hides about 280 comments).

Not attempted, snippets only: `medium.com`, `woshub.com`, `forums.rancher.com`, `www.avonture.be`, `www.tekonline.com.au`.

`docs.docker.com` became reachable mid-task and was used for the release notes. `learn.microsoft.com` was not re-fetched; the WSL docs were read from their GitHub source instead.
