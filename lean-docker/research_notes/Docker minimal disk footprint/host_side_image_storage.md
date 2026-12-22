# Host-side image storage: keeping container images on APFS/NTFS instead of inside a growing VM disk

Research date: 2026-12-22. Scope: storage-layer techniques only.

Confidence labels: **[primary]** = read from the project's or vendor's own page in this session; **[snippet]** = seen only in a search-result summary, full page not read; **[secondary]** = third-party blog, guide or forum. Anything I know only from background knowledge and could not source is placed under *Gaps* and marked "unverified".

---

## 1. Sharing a host directory into the Linux guest as the container store (virtiofs / 9p / DAX)

### Takeaway
A host-shared directory works in principle as an overlayfs **lowerdir** but is a poor and semantically unsafe **upperdir**, and neither APFS nor NTFS can natively hold Linux ownership, device nodes and `trusted.*` xattrs for an unpacked image tree. The projects that ship VM-backed containers (Kata runtime-rs, nerdbox on macOS) have moved to passing per-layer filesystem images as block devices, "bypassing virtio-fs / 9p entirely".

### Cited Findings
- overlayfs upper-layer requirements: the upper filesystem "must support the creation of trusted.* and/or user.* extended attributes, and must provide valid d_type in readdir responses, so NFS is not suitable"; workdir must be on the same filesystem as upperdir. **[primary]** — [Linux overlayfs.rst](https://github.com/torvalds/linux/blob/master/Documentation/filesystems/overlayfs.rst)
- "Overlayfs further limits risk by disallowing network filesystems as upper layer." The document does not name FUSE or virtiofs. **[primary]** — [Linux overlayfs.rst](https://github.com/torvalds/linux/blob/master/Documentation/filesystems/overlayfs.rst)
- A whiteout is either a character device with device number 0/0 or a zero-size regular file with the `trusted.overlay.whiteout` xattr; opaque directories carry `trusted.overlay.opaque=y`. **[primary]** — [Linux overlayfs.rst](https://github.com/torvalds/linux/blob/master/Documentation/filesystems/overlayfs.rst)
- Lower layers need not be writable and "a read-only overlay of read-only filesystems may use any filesystem type", but "not all filesystems that are mountable by Linux have the features needed for OverlayFS to work". **[primary]** — [Linux overlayfs.rst](https://github.com/torvalds/linux/blob/master/Documentation/filesystems/overlayfs.rst)
- `userxattr` makes overlayfs use `user.overlay.*` instead of `trusted.overlay.*`. Overlay can be nested (xattrs escaped as `overlay.overlay.*`), and an alternative xattr-only whiteout form exists (zero-size file with `overlay.whiteout` in a directory with `overlay.opaque=x`). **[primary]** — [Linux overlayfs.rst](https://github.com/torvalds/linux/blob/master/Documentation/filesystems/overlayfs.rst)
- Docker's supported backing filesystems for `overlay2`: "xfs with ftype=1, ext4, btrfs, (and more)", with the note "Most filesystems should work if they have the required features"; `fuse-overlayfs` and `vfs` work on "any filesystem". `fuse-overlayfs` is "preferred only for running Rootless Docker on hosts that don't support rootless overlay2", and `vfs` performance "is poor". **[primary]** — [Docker: select a storage driver](https://docs.docker.com/engine/storage/drivers/select-storage-driver/)
- The kernel's virtiofs doc says virtio-fs "takes advantage of the co-location of the guest and host to increase performance and provide semantics that are not possible with network file systems", and lists "booting from a root file system located on the host" as a use case. **[primary]** — [Linux virtiofs doc](https://docs.kernel.org/filesystems/virtiofs.html)
- Apple Virtualization.framework virtiofs permission policy: "The framework reads and writes files using the user ID (UID) of the effective user ... The framework doesn't allow reading or overwriting of files with permissions where the file is inaccessible to the current user. The framework ignores requests from guest operating systems to change the UID or group ID (GID) of files on the host." **[primary]** — [Apple VZVirtioFileSystemDevice](https://developer.apple.com/documentation/virtualization/vzvirtiofilesystemdevice)
- A developer using a shared directory as a Linux rootfs under Virtualization.framework reports ownership problems (host uid 0 appears as uid 1000 in the guest); no mapping mechanism. **[snippet]** — [Apple Developer Forums 779176](https://developer.apple.com/forums/thread/779176)
- virtiofsd passes xattrs through; `trusted.*` needs CAP_SYS_ADMIN on the host, so `trusted.overlay.*` often fails; the workaround is `-o xattrmap`. **[snippet]** — [Red Hat Bugzilla 1860491](https://bugzilla.redhat.com/show_bug.cgi?id=1860491)
- virtiofsd xattr-mapping examples prefix guest `trusted.*` names with `user.virtiofs.` on the host. **[snippet]** — [virtiofsd xattr-mapping.md](https://docs.rs/crate/virtiofsd/latest/source/doc/xattr-mapping.md)
- OrbStack file sharing "builds on top of a modern base (VirtioFS) with custom dynamic caching and optimizations" for bind mounts. It is used for Mac files, not for the image store. **[primary]** — [OrbStack architecture](https://docs.orbstack.dev/architecture)
- Docker Desktop 4.6 virtiofs versus gRPC-FUSE: 284 MB MySQL import 3 m 16 s → 18 s (90%); `composer install` 1 m 27 s → 11 s (87%); "up to 98%" on filesystem operations. These compare two host-share implementations, not share versus block. **[primary, vendor]** — [Docker blog](https://www.docker.com/blog/speed-boost-achievement-unlocked-on-docker-desktop-4-6-for-mac/)
- WSL: `virtiofs` in `.wslconfig` defaults to `false` and is "an experimental setting to use VirtioFS for Windows filesystem shares. Requires virtio and hostFileSystemAccess to be enabled." **[primary]** — [Microsoft Learn: WSL config](https://learn.microsoft.com/en-us/windows/wsl/wsl-config)
- WSL2 small-file loop: about 1.5 s on `/mnt/c` versus about 0.05 s on ext4 (≈30×); another build measured about 13.5 s. **[snippet]** — [microsoft/WSL #9430](https://github.com/microsoft/WSL/issues/9430)
- Docker with `data-root` on `/mnt/d/...` under WSL2 fails to start; respondents attribute this to an unsupported backing filesystem. Exact error not retrieved. **[snippet]** — [Docker forum](https://forums.docker.com/t/unable-to-change-docker-default-root-data-directory/143005)
- virtio-blk about 2× faster than virtio-fs (`--cache=always`) on a buffered-read workload; a separate fio random-read test found them similar. **[snippet]** — [virtiofsd issue 66](https://gitlab.com/virtio-fs/virtiofsd/-/issues/66); contrasted by [virtio-fs list](https://listman.redhat.com/archives/virtio-fs/2022-July/005069.html)
- Kata: virtio-fs with DAX is close to bare metal for sequential reads and beats 9p and non-DAX virtio-fs; 9p won random writes in that test. **[snippet]** — [StackHPC slides](https://stackhpc.com/images/IO-Performance-of-Kata-Containers-TheNewStack.pdf)
- nerdbox: "On Linux, a snapshot could be mounted on the host and passed to the VM via virtio-fs. For macOS, the erofs snapshotter is required." **[primary]** — [containerd/nerdbox](https://github.com/containerd/nerdbox)
- Kata: the EROFS snapshotter "enables block-level image pass-through to the guest VM, bypassing virtio-fs / 9p entirely. This delivers lower overhead, better performance, and smaller memory footprints". No numbers. **[primary]** — [Kata EROFS how-to](https://github.com/kata-containers/kata-containers/blob/main/docs/how-to/how-to-use-erofs-snapshotter-with-kata.md)

### Inferences
- **As lowerdir:** permitted by the kernel, but fidelity depends on what the host can store. On APFS (case-insensitive by default; an unprivileged process cannot create device nodes or arbitrary owners) and NTFS, an unpacked Linux tree needs a metadata sidecar (xattr-mapped mode/uid/gid) or a private case-sensitive volume. Real images contain setuid bits, hardlinks, device nodes and names differing only by case, so this is a real compatibility risk.
- **As upperdir:** Apple's documented policy of ignoring guest chown is by itself disqualifying for a container writable layer on Virtualization.framework. A custom virtiofs server (libkrun, or a from-scratch VMM on Hypervisor.framework) could remap metadata into xattrs, at the cost of owning that correctness surface.
- `userxattr` plus xattr whiteouts would reduce host requirements to "regular files, directories, user xattrs", which is the most plausible route if an unpacked host tree were insisted upon. Ownership, case and hardlink semantics would still be unsolved.
- The user's literal mental model ("the image's files sit on my disk") is the least compatible and slowest option. Measured evidence for metadata-heavy work puts shared filesystems behind block-attached images, from about 2× (virtiofs) to 30× or more (WSL2 9p).

### Gaps
- No authoritative statement found on which exact overlayfs checks reject virtiofs/9p as upper in kernel 7.x, nor the exact dockerd/containerd error strings. Unverified background: dockerd's overlay2 driver keeps a deny-list of backing filesystems and checks d_type.
- Apple documents nothing on virtiofs xattr, hardlink, mknod or case behaviour beyond the uid/gid policy above.
- Virtualization.framework virtiofs DAX support: not found. Unverified background: not available; WSL2 virtiofs is also non-DAX.
- No controlled `npm install` benchmark for virtiofs versus block found.

---

## 2. Immutable per-layer filesystem images stored as plain host files (EROFS, composefs, block-per-layer)

### Takeaway
This is the most mature route to "host bytes ≈ image bytes". containerd's EROFS snapshotter stores each layer as one `layer.erofs` host file; Kata runtime-rs and nerdbox attach those files to the guest read-only, with a small ext4 block file as the writable upper. Apple's `container` instead builds an ext4 block file per container, which is faithful but duplicates data and has growth complaints.

### Cited Findings
**containerd EROFS snapshotter and differ**
- One EROFS blob per committed snapshot; an overlayfs mount per active snapshot. Per-layer directory holds `.erofslayer`, `fs/`, `layer.erofs`, optional `layer.erofs.dmverity`, `work/`. **[primary]** — [containerd erofs.md](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)
- With the EROFS differ, OCI tar layers are converted straight to EROFS (no unpack to a directory); conversion is reproducible; default differ order `["erofs","walking"]`. **[primary]** — [containerd erofs.md](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)
- Requirements: Linux 5.4+ for EROFS; Linux 6.12+ for file-backed mounts (otherwise loop devices); erofs-utils 1.7+ (1.8+ for reproducible builds, 1.8.2+ for `--sort=none`). **[primary]** — [containerd erofs.md](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)
- **Tar index mode** (`enable_tar_index`): writes `layer.erofs` (metadata only, 512-byte blocks, chunk index) plus `device-0.blob` (file contents, 512-byte aligned), or with `mkfs.erofs` "a single layer file with the tar index followed by the original tar". Must be mounted through containerd's mount-manager EROFS handler. **[primary]** — [containerd erofs.md](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)
- "Typically, the tar index is much smaller than a full EROFS blob." Not quantified. **[snippet]** — [containerd 2.2 EROFS docs](https://containerd.io/docs/2.2/snapshotters/erofs/)
- Writable layer "block mode": a fixed-size virtual block file per active snapshot as overlayfs upper, sized by `default_size`, which doubles as a quota. **[primary]** — [containerd erofs.md](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)
- Integrity: `set_immutable`, `enable_fsverity`, per-layer dm-verity. `set_immutable` cost: tensorflow:2.19.0 unpack on ext4 10.090 s → 21.074 s; no runtime impact. **[primary]** — [containerd erofs.md](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)
- `layer_content_caches`: pre-built EROFS blobs keyed by diffID; on a hit "a fully cached image does not fetch layer blobs". Native EROFS layers can be pulled without conversion. **[primary]** — [containerd erofs.md](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)

**EROFS kernel features**
- LZ4, MicroLZMA, DEFLATE, Zstandard per-inode compression; chunk-based dedup and rolling-hash compressed-data dedup; multiple devices referencing external blobs; Direct I/O and FSDAX on **uncompressed** inodes; file-backed mounts from a path or fd; cross-filesystem page-cache sharing (`domain_id=`, `inode_share`); metadata compression from v6.17. **[primary]** — [Linux erofs.rst](https://github.com/torvalds/linux/blob/master/Documentation/filesystems/erofs.rst)
- Native sub-filesystem merging: EROFS has only one fixed-offset on-disk part (the superblock), so external payloads "like tarballs or other filesystems" can be composed "just with linear physical mappings". "It's particularly useful for virtualization cases since only one EROFS mount will be passed in via virtio-blk or virtio-pmem instead of individual parts", and with virtio-pmem "the host page cache can be easily shared at a finer sub-image granularity". Multiple devices supported since Linux 5.16. **[primary]** — [EROFS docs: merging](https://erofs.docs.kernel.org/en/latest/merging.html)

**Kata runtime-rs with the EROFS snapshotter (the reference VM wiring)**
- Requirements: containerd ≥ 2.2, erofs-utils ≥ 1.8.2, QEMU ≥ 5.0. Config targets containerd 2.3.0: differ `mkfs_options = ["-b4096","-T0","--mkfs-time","--sort=none"]`, `enable_tar_index = false`; snapshotter `default_size` 6G/10G, `max_unmerged_layers = 0` (fsmerge). **[primary]** — [Kata EROFS how-to](https://github.com/kata-containers/kata-containers/blob/main/docs/how-to/how-to-use-erofs-snapshotter-with-kata.md)
- Guest view: `Mount[0]` an ext4 read-write layer as one virtio-blk device (overlay upper and work); `Mount[1]` the EROFS layers as one read-only virtio-blk device. For multiple layers the runtime generates a **VMDK flat-extent descriptor** (`twoGbMaxExtentFlat`) so QEMU presents all layer files as a single contiguous block device, which the guest EROFS driver mounts. **[primary]** — [Kata EROFS how-to](https://github.com/kata-containers/kata-containers/blob/main/docs/how-to/how-to-use-erofs-snapshotter-with-kata.md)
- Limitation: "The fsmerged EROFS rootfs feature currently only supports QEMU"; Cloud Hypervisor and Firecracker lack VMDK block support (work in progress), Dragonball is TODO. The single-blob case attaches as a raw block device and may work elsewhere. **[primary]** — [Kata EROFS how-to](https://github.com/kata-containers/kata-containers/blob/main/docs/how-to/how-to-use-erofs-snapshotter-with-kata.md)

**nerdbox (EROFS into a VM on macOS today)**
- Experimental containerd shim on libkrun ≥ 1.18; Linux and macOS; "Windows support coming soon"; one VM per container (multiple containers per VM "coming soon"); rootless. macOS needs containerd 2.2+ and the erofs snapshotter with `-b4096`; example `default_size = "64M"`. No tagged release seen. **[primary]** — [containerd/nerdbox](https://github.com/containerd/nerdbox)

**composefs**
- overlayfs + EROFS metadata-only image + content-addressed object store, optional fs-verity. "composefs does not store any persistent data itself"; the store must sit on a Linux filesystem (ext4, xfs, btrfs). Data is found via `trusted.overlay.redirect`. **[primary]** — [composefs README](https://github.com/containers/composefs/blob/main/README.md)
- Dedup is per file across all images, including files differing only in metadata; data files share page cache across images. No space numbers published. **[primary]** — [composefs README](https://github.com/containers/composefs/blob/main/README.md)
- History: composefs was proposed as a new filesystem and redirected to overlayfs + EROFS at LSFMM 2023 (data-only layers, lazy lookup, `overlay.verity`); the overlay version "doubles the number of inodes and dentries" in use. **[primary]** — [LWN 933616](https://lwn.net/Articles/933616/)

**Nydus (RAFS)**
- Chunk-level dedup across layers and images, optional shared chunk dictionary. Ten versions per image: without a dictionary Nydus was larger than compressed OCI (Redis 419.37 vs 341.78 MB; Ubuntu 308.59 vs 290.26 MB; Alpine 27.55 vs 26.9 MB). With a dictionary: Redis 319.48 MB (23.82% saved vs plain Nydus), Ubuntu 140.28 MB (54.54%), Alpine 24.7 MB (10.34%). **[primary]** — [Nydus chunk-deduplication.md](https://github.com/dragonflyoss/nydus/blob/master/docs/chunk-deduplication.md)

**Apple `container` / Containerization**
- One lightweight VM per container; the framework can "create and populate ext4 file systems"; a helper "manages the local content store". On-disk layout is not documented in either page. **[primary]** — [apple/containerization README](https://github.com/apple/containerization/blob/main/README.md), [apple/container technical overview](https://github.com/apple/container/blob/main/docs/technical-overview.md)
- Reports: snapshots directory holds full `rootfs.ext4` copies (one near 500 GB); ext4 images are sparse with 1.5 TB apparent size and inflate under Time Machine over SMB; BuildKit images' apparent size exceeded the whole disk. **[snippet]** — [apple/container #784](https://github.com/apple/container/issues/784), [#612](https://github.com/apple/container/issues/612), [#497](https://github.com/apple/container/issues/497)
- Third-party claim: guest mounts `rootfs.ext4`/`volume.img` `nodiscard`, so files only grow (119 GB on disk for 7 GB used in one report); `container clean <id>` (since 1.4.1) trims from the host. **[secondary, single unvetted source]** — [Eaiger-Ent/ee-standard PR 447](https://github.com/Eaiger-Ent/ee-standard/pull/447)

**Hypervisor attachment facts**
- Virtualization.framework disk attachments accept RAW and ASIF images with selectable caching and synchronization modes; a network block device attachment class (`VZNetworkBlockDeviceStorageDeviceAttachment`) also exists. **[primary]** — [Apple VZDiskImageStorageDeviceAttachment](https://developer.apple.com/documentation/virtualization/vzdiskimagestoragedeviceattachment)
- `VZUSBController` has runtime `attach(device:)` / `detach(device:)`, so USB devices can be added to a running VM. **[primary]** — [Apple VZUSBController](https://developer.apple.com/documentation/virtualization/vzusbcontroller)

**Windows-native analogue (Windows containers only)**
- CimFS was "originally designed and optimized to be used as a Windows Container image layout"; containerd has a CimFS snapshotter/differ and hcsshim supports classic and Block CIMs. **[snippet]** — [Microsoft Learn CimFS](https://learn.microsoft.com/en-us/windows/win32/api/_cimfs), [hcsshim pkg/cimfs](https://pkg.go.dev/github.com/Microsoft/hcsshim/pkg/cimfs)

### Inferences
- EROFS-per-layer meets the accounting goal directly: a layer is one host file of deterministic size; deleting an image is a host unlink that returns space immediately with no TRIM chain; all Linux metadata lives inside the file, so APFS/NTFS limitations stop mattering. Overlay semantics stay exact because lowers are a real kernel filesystem and the upper is ext4.
- The hard engineering problem is **attaching a variable set of layer files to a running VM**. Known answers: (a) Kata's VMDK flat-extent trick, QEMU-only; (b) one VM per container so devices are fixed at boot (nerdbox, Apple), which complicates Docker networking and shared volumes; (c) a virtiofs share of the layer directory plus EROFS file-backed mounts (kernel 6.12+) in the guest, where virtiofs carries only a few large files; (d) Virtualization.framework's NBD attachment or runtime USB mass-storage attach as hot-add substitutes. A from-scratch VMM could implement (a) natively as a "concatenated extents" block backend.
- Compression versus DAX is a direct trade: compressed EROFS can go below the uncompressed image size, but FSDAX needs uncompressed inodes.
- composefs has the best dedup but needs a Linux filesystem for its object store, so on macOS/Windows it reintroduces a guest disk. EROFS chunk dedup with shared external blob devices is the host-file-friendly equivalent.
- Nydus's numbers show chunk dedup can cost space without a shared dictionary, and that savings vary from 10% to 55% by workload.
- Apple's block-per-container design could be made space-efficient with APFS `clonefile` of a cached per-image block, but as reported it copies and does not trim.

### Gaps
- No published space numbers for containerd EROFS (plain, compressed, tar-index) or composefs.
- nerdbox's exact transport for `layer.erofs` on macOS is not stated in its README.
- Limits on virtio-blk device count and hot-plug in Virtualization.framework and Hyper-V/HCS not found. Unverified background: no virtio-blk hot-plug in Virtualization.framework; HCS supports SCSI hot-add; neither exposes virtio-pmem to Linux guests.
- firecracker-containerd devmapper snapshotter and squashfs comparisons not retrieved.
- Apple's exact image→ext4 flow (full unpack per container versus clone) not documented in pages read.

---

## 3. Eliminating "compressed blob + unpacked snapshot" double storage

### Takeaway
containerd keeps both the compressed blob and the unpacked snapshot by default, so a pulled image costs roughly compressed + uncompressed. The duplicate goes away by discarding blobs after unpack or by formats where the stored blob is directly mountable. The floor is the compressed size (or lower with cross-image dedup), which is below the "image size" Docker displays; reaching it conflicts with byte-exact `docker push`.

### Cited Findings
- `discard_unpacked_layers` "allows GC to remove layers from the content store after successfully unpacking these layers to the snapshotter"; default `false`; unsupported by the Transfer Service path (falls back to local pull with a warning). **[primary]** — [containerd CRI config](https://github.com/containerd/containerd/blob/main/docs/cri/config.md)
- "Docker Desktop uses containerd as its image store by default", enabling "containerd snapshotters with unique characteristics, such as stargz ... or nydus". Switching stores leaves the inactive store's images on disk but hidden. **[primary]** — [Docker Desktop containerd image store](https://docs.docker.com/desktop/features/containerd/)
- EROFS tar-index mode stores file data once as an aligned tar payload plus a small index; native EROFS layers need no conversion. **[primary]** — [containerd erofs.md](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)
- EROFS can compose "binary formats like tarballs" into a filesystem view by linear mapping. **[primary]** — [EROFS docs: merging](https://erofs.docs.kernel.org/en/latest/merging.html)
- An erofs-utils patch series (October 2025) adds "tarindex mode with zinfo for OCI". Merge status unverified. **[snippet]** — [linux-erofs list](https://lists.ozlabs.org/pipermail/linux-erofs/2025-October/014028.html)
- stargz-snapshotter mounts eStargz via FUSE with on-demand fetch and its own on-disk caches (`.../stargz/fscache`, `httpcache`); killing the snapshotter without the FUSE manager unmounts all snapshots. **[primary]** — [stargz-snapshotter overview](https://github.com/containerd/stargz-snapshotter/blob/main/docs/overview.md)
- composefs with zstd:chunked avoids fetching or recreating files already present. **[primary]** — [composefs README](https://github.com/containers/composefs/blob/main/README.md)
- EROFS-over-fscache (Linux 5.19+) is what Nydus uses for on-demand loading without explicit block devices. **[primary]** — [EROFS docs: merging](https://erofs.docs.kernel.org/en/latest/merging.html)

### Inferences
- "1 GB image = 1 GB on disk" has three possible meanings, and the design must pick one:
  1. **Uncompressed size** (the `docker images` number): uncompressed EROFS layers, compressed blob discarded. Simple and DAX-capable.
  2. **Compressed download size**: the pulled blob must be readable at random offsets. Plain gzip is not, so this needs an index (eStargz/SOCI/zstd:chunked style) and decompress-on-read.
  3. **Below compressed size**: re-encode into zstd/LZMA EROFS with cross-image chunk dedup.
- Options 1 and 3 drop the original blob bytes, yet `docker push`, `docker save` and digest checks expect them. Byte-exact gzip regeneration is not generally possible, so a compatible design must re-fetch on push, keep blobs only for locally built images, or push re-compressed layers with new digests. This is the main compatibility trade in the area.
- Tar-index removes duplication only if what is kept is the *uncompressed* tar, because registries ship compressed blobs.
- FUSE lazy-pull formats optimise pull latency, not steady-state disk, and add a daemon plus caches to the read path.

### Gaps
- SOCI, OverlayBD and zstd:chunked primary docs were not read.
- Typical compressed:uncompressed ratio for popular images not sourced (unverified background: roughly 1:2.5 to 1:3 for gzip).
- Whether Docker Engine's containerd image store exposes an equivalent of `discard_unpacked_layers` was not confirmed.

---

## 4. Host filesystem features that help

### Takeaway
APFS offers sparse files, clones and (macOS 26+) the ASIF sparse image format; Windows offers dynamically expanding VHDX and, on ReFS/Dev Drive only, block cloning. These help with *image files and block files*; none can hold an unpacked Linux tree faithfully.

### Cited Findings
- "Sparse files are an APFS feature"; a sparse file "only takes as much space as you use". Time Machine supports them, "Migration Assistant does not"; third-party backup tools (Backblaze named) may need exclusions. **[primary, vendor]** — [OrbStack FAQ](https://docs.orbstack.dev/faq)
- Virtualization.framework supports RAW images (1-to-1 offset mapping, file is the requested size) and ASIF, where "the size the ASIF file takes on the file system is proportional to the actual data stored" and which "transfer more efficiently between hosts or disks because their intrinsic structure doesn't depend on the host file system's capabilities". **[primary]** — [Apple VZDiskImageStorageDeviceAttachment](https://developer.apple.com/documentation/virtualization/vzdiskimagestoragedeviceattachment)
- ASIF benchmark: 5.8 / 6.6 GB/s read / write on a 100 GB image. **[snippet]** — [Eclectic Light](https://eclecticlight.co/2025/06/12/macos-tahoe-brings-a-new-disk-image-format/)
- macOS 27 DiskImageKit: API to create and manage disk images for Virtualization, including stacked ASIF layers. **[snippet]** — [Apple DiskImageKit](https://developer.apple.com/documentation/diskimagekit.md)
- Since Monterey, read-write disk images on APFS are stored sparse after trim and must stay on APFS to remain sparse. **[snippet]** — [Eclectic Light](https://eclecticlight.co/2024/10/14/disk-images-how-read-write-disk-images-have-gone-sparse/)
- APFS clones are distinct files sharing data blocks copy-on-write. **[snippet]** — [Eclectic Light](https://eclecticlight.co/2023/01/02/inside-apfs-from-containers-to-clones/)
- ReFS block cloning makes a copy "a low-cost metadata operation"; "identical data isn't physically stored multiple times"; writes to shared regions allocate-on-write per cluster. Restrictions: regions must start and end on cluster boundaries; a cloned region must be under 4 GB; "the maximum number of file regions that can map to the same physical region is 8175"; source and destination must be on the same ReFS volume; if the source is sparse the destination must be sparse. From Windows 11 24H2 and Server 2025, block cloning happens natively in supported copy operations. **[primary]** — [Microsoft Learn: ReFS block cloning](https://learn.microsoft.com/en-us/windows-server/storage/refs/block-cloning)
- Copy-on-write is on by default for Dev Drive in 24H2. **[snippet]** — [Microsoft engineering blog](https://devblogs.microsoft.com/engineering-at-microsoft/copy-on-write-performance-and-debugging/)
- WSL2 VHDs are ext4 inside an `ext4.vhdx` that "will expand in size as you use it", default maximum 1 TB (`defaultVhdSize`); `wsl --manage` resize requires WSL 2.5+. **[primary]** — [Microsoft Learn: WSL disk space](https://learn.microsoft.com/en-us/windows/wsl/disk-space), [WSL config](https://learn.microsoft.com/en-us/windows/wsl/wsl-config)

### Inferences
- macOS: `clonefile` gives zero-cost per-container copies of a template or cached block file, and file deletion returns blocks immediately. ASIF and DiskImageKit stacked layers are a host-native layered block mechanism, but Apple-only and block-level, not file-level.
- Windows: the Microsoft page scopes block cloning to ReFS, so copy-on-write sharing of block files requires the store to be on a Dev Drive/ReFS volume, which is a deployment constraint. On plain NTFS the design must avoid needing clones at all (immutable shared layer files do).
- Immutable, already-compressed layer files gain nothing from NTFS or APFS transparent compression and should be plain files.

### Gaps
- Not sourced: `F_PUNCHHOLE` alignment on APFS, decmpfs/LZFSE applicability, case-sensitive APFS volumes/sparsebundles, NTFS compression/CompactOS/WOF, ProjFS, WCIFS/UnionFS. Unverified background: `F_PUNCHHOLE` needs block-aligned ranges; decmpfs files decompress on write.

---

## 5. Writable layer and volumes on the host with no pre-allocated disk

### Takeaway
Exact Linux semantics require a real Linux filesystem as overlay upper. Making it a small sparse block file **per container** (as the containerd EROFS snapshotter, Kata and nerdbox do) is what turns "delete container" into an immediate host file delete.

### Cited Findings
- EROFS snapshotter block mode: fixed-size virtual block file per active snapshot as upper, sized by `default_size`. **[primary]** — [containerd erofs.md](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)
- Kata: the guest "mounts the ext4 block device as the writable upper layer" and the EROFS device as lower; example sizes 6G/10G. nerdbox's example uses 64M and needs host `mkfs.ext4`. **[primary]** — [Kata EROFS how-to](https://github.com/kata-containers/kata-containers/blob/main/docs/how-to/how-to-use-erofs-snapshotter-with-kata.md), [containerd/nerdbox](https://github.com/containerd/nerdbox)
- overlayfs `volatile` mounts skip sync and "are not guaranteed to survive a crash"; `metacopy=on` copies up only metadata on chown/chmod. **[primary]** — [Linux overlayfs.rst](https://github.com/torvalds/linux/blob/master/Documentation/filesystems/overlayfs.rst)
- `fuse-overlayfs` and `vfs` work on any backing filesystem; `vfs` performance "is poor". **[primary]** — [Docker: select a storage driver](https://docs.docker.com/engine/storage/drivers/select-storage-driver/)
- Docker Desktop: "Space is not freed automatically when files are deleted inside running containers." **[primary]** — [Docker Desktop Mac FAQ](https://docs.docker.com/desktop/troubleshoot-and-support/faqs/macfaqs/)

### Inferences
| Upper-layer option | Linux fidelity | Host space on container delete | Notes |
|---|---|---|---|
| tmpfs in guest | Exact | Nothing on disk | Uses guest RAM; lost on VM stop, which breaks `docker stop`/`start` unless spilled |
| Sparse ext4 block file per container on host | Exact | Immediate (unlink) | Fixed max size (sparse, so cheap); shrinking while running needs discard; needs attach to a running VM |
| One shared guest disk (Docker Desktop, WSL2, OrbStack) | Exact | Only after TRIM propagates | Status quo |
| Upper on virtiofs/9p host dir | Broken on Apple virtiofs (chown ignored) | Immediate | Fails overlay upper requirements without remapping |
| fuse-overlayfs / custom userspace overlay | Approximate | Immediate | FUSE in the hot path |

- Named volumes face the same choice; a sparse block file per volume is exact and deletable but attaches to one VM only, which favours a single shared VM for Docker-compatible volume sharing. Bind mounts must use virtiofs/9p regardless, as today.

### Gaps
- No measurements of per-container mkfs/attach latency or empty-filesystem footprint (unverified background: a lazily initialised sparse ext4 allocates a few MB).
- fuse-overlayfs fidelity gaps and performance not sourced.

---

## 6. Discard/TRIM propagation done right

### Takeaway
Every "one big sparse disk" product depends on a guest→host discard chain that vendors describe as automatic but that fails in the field on both platforms. Docker's docs concede host reclaim "might take a few minutes" and never happens for deletions inside running containers; WSL's sparse VHD is still experimental; OrbStack closed a 2.5-year over-reservation bug in December 2026.

### Cited Findings
- Docker Desktop for Mac: after `docker system prune`, "it might take a few minutes to reclaim space on the host. Space is only freed when images are deleted. Space is not freed automatically when files are deleted inside running containers." Manual trigger: `docker run --privileged --pid=host docker/desktop-reclaim-space`. Docs example: `Docker.raw` apparent 64 GB, actual 2,333,548 KB. **[primary]** — [Docker Desktop Mac FAQ](https://docs.docker.com/desktop/troubleshoot-and-support/faqs/macfaqs/)
- The reclaim image is over six years old and users report it ineffective on Apple Silicon. **[snippet]** — [Docker Hub](https://hub.docker.com/r/docker/desktop-reclaim-space), [docker/docs PR 15407](https://github.com/docker/docs/pull/15407)
- OrbStack: `data.img` is an 8 TB sparse file that "only takes as much space as you use, and automatically shrinks when you delete data"; "the large 8 TB size allows OrbStack to manage the disk dynamically". Location `~/Library/Group Containers/HUAQ24HBR6.dev.orbstack/data`. The mechanism is not described. **[primary]** — [OrbStack FAQ](https://docs.orbstack.dev/faq)
- OrbStack bug: 247 GB reserved for about 3 GB of Docker data; maintainer: "OrbStack isn't supposed to reserve any more disk space than what you're actually using"; opened July 2024, closed 10 December 2026 as fixed in Canary v2.3.0. **[primary]** — [orbstack/orbstack #1331](https://github.com/orbstack/orbstack/issues/1331)
- WSL: `sparseVhd` (default `false`) sits in the `[experimental]` section: "any newly created VHD will be set to sparse automatically". The disk-space guide documents expanding only and calls reducing a virtual disk "much more complicated". **[primary]** — [Microsoft Learn: WSL config](https://learn.microsoft.com/en-us/windows/wsl/wsl-config), [WSL disk space](https://learn.microsoft.com/en-us/windows/wsl/disk-space)
- Field reports: sparse VHD not reclaiming or corrupting disks (microsoft/WSL #12103, #10703); Docker Desktop's VHDX growing about 1.5 GB per update, with users resorting to prune + fstrim + diskpart compact. **[snippet]** — [Docker forum](https://forums.docker.com/t/one-click-script-to-shrink-docker-data-vhdx-on-windows-prune-fstrim-diskpart-compact/152616), [Docker forum](https://forums.docker.com/t/docker-desktop-wsl2-vhdx-grows-by-1-5gb-after-every-update-no-way-to-reclaim-space/151729)
- Apple `container`: reported `nodiscard` guest mounts; host-initiated `container clean` added in 1.4.1. **[secondary]** — [Eaiger-Ent/ee-standard PR 447](https://github.com/Eaiger-Ent/ee-standard/pull/447)

### Inferences
- A working chain has four links: guest filesystem issues discard (online mount option or periodic fstrim) → virtual disk advertises discard → VMM punches holes in the backing file → host filesystem deallocates. A break anywhere is silent and produces exactly the user's complaint.
- Even a perfect chain cannot equal "image size": the guest filesystem adds metadata, journal and fragmentation, and VHDX/APFS reclaim at their own block granularity.
- Huge-apparent-size sparse files cause secondary harm with backup and migration tools (documented by OrbStack itself). Plain per-layer files avoid this class of problem.
- Design conclusion: confine discard-dependent storage to the small writable parts (container uppers, volumes, build cache) and keep image bytes in immutable host files that never depend on TRIM.

### Gaps
- OrbStack's actual mechanism (guest filesystem, online discard versus periodic trim, hole-punching path) is not documented on the pages read.
- No primary statement that Virtualization.framework honours virtio-blk discard for RAW or ASIF with Linux guests, nor on VHDX unmap granularity (unverified background: both work; VHDX reclaims in units of its 1 to 32 MB block size).
- No measurements of online discard versus fstrim cost.

---

## 7. Published numbers

### Takeaway
Hard numbers are scarce. The only quantified dedup data is Nydus's own; nobody has published host-bytes-per-image for EROFS-per-layer versus the sparse-disk baseline on macOS or Windows, so this project would have to measure it.

### Cited Findings
- Nydus chunk-dict dedup: 23.82% (Redis), 54.54% (Ubuntu), 10.34% (Alpine); without a dictionary 2% to 23% larger than OCI. — [Nydus chunk-deduplication.md](https://github.com/dragonflyoss/nydus/blob/master/docs/chunk-deduplication.md)
- EROFS `set_immutable` roughly doubles unpack time (10.090 s → 21.074 s). — [containerd erofs.md](https://github.com/containerd/containerd/blob/main/docs/snapshotters/erofs.md)
- virtiofs versus gRPC-FUSE on Docker Desktop for Mac: 80% to 90% faster on real workloads, up to 98% on filesystem operations. — [Docker blog](https://www.docker.com/blog/speed-boost-achievement-unlocked-on-docker-desktop-4-6-for-mac/)
- virtio-blk about 2× faster than virtio-fs on a buffered-read workload (snippet). — [virtiofsd issue 66](https://gitlab.com/virtio-fs/virtiofsd/-/issues/66)
- WSL2 9p about 30× slower than ext4 on a small-file loop (snippet). — [microsoft/WSL #9430](https://github.com/microsoft/WSL/issues/9430)
- Kata virtio-fs significantly outperforms 9p and is on par with QEMU (snippet). — [arXiv 2110.11462](https://arxiv.org/pdf/2110.11462)
- Failure magnitudes: OrbStack 247 GB reserved for about 3 GB; Apple `container` 119 GB for 7 GB (single third-party report); Docker.raw docs example 64 GB apparent versus 2.3 GB actual. — [orbstack #1331](https://github.com/orbstack/orbstack/issues/1331), [ee-standard PR 447](https://github.com/Eaiger-Ent/ee-standard/pull/447), [Docker Mac FAQ](https://docs.docker.com/desktop/troubleshoot-and-support/faqs/macfaqs/)
- ReFS limits: 8175 references per region, clone regions under 4 GB. — [Microsoft Learn](https://learn.microsoft.com/en-us/windows-server/storage/refs/block-cloning)
- ASIF: 5.8 / 6.6 GB/s read / write (snippet). — [Eclectic Light](https://eclecticlight.co/2025/06/12/macos-tahoe-brings-a-new-disk-image-format/)

### Inferences
- Ranking against the goal (host bytes ≈ image bytes, exact return on delete, full Docker compatibility):
  1. Immutable EROFS layer files on the host + sparse per-container ext4 upper + stock in-guest overlayfs. Exact semantics, unlink-based reclaim, already running in Kata (QEMU) and nerdbox (macOS, experimental).
  2. composefs-style content-addressed store: better dedup, but needs a Linux filesystem for objects.
  3. ext4 block per container (Apple): exact, duplicates data unless host clones are used.
  4. Single sparse guest disk with TRIM (Docker Desktop, OrbStack, WSL2): status quo; reclaim is the weak point.
  5. Unpacked tree on host via virtiofs/9p: breaks ownership, case and upper-layer requirements, and is slowest.

### Gaps
- No EROFS/composefs space figures, no DAX memory-saving figures, no virtiofs-versus-block `npm install` benchmark.

---

## Blocked hosts

After the network update, the WebFetch tool still failed DNS for the newly allowed hosts, but `curl` through the session proxy reached them, so docs.docker.com, www.docker.com, learn.microsoft.com, developer.apple.com (JSON data endpoint), docs.orbstack.dev, orbstack.dev, lwn.net, docs.kernel.org and erofs.docs.kernel.org were read as primary sources.

Hosts I wanted that the proxy refused (HTTP 403, "network settings don't allow this host"), verified once after the update:

- `eclecticlight.co` — APFS sparse files, trim, clones, ASIF articles
- `lore.kernel.org` — virtiofs/overlayfs developer threads
- `bugzilla.redhat.com` — overlayfs `trusted.*` xattr on virtiofs bug
- `docs.rs` — virtiofsd xattr-mapping documentation
- `virtio-fs.gitlab.io` — virtiofs design and DAX docs
- `forums.docker.com` — data-root and VHDX reclaim threads
- `stackhpc.com` — Kata I/O benchmark slides

Not blocked but unusable: `gitlab.com` returned HTTP 429 (rate limited) for the virtiofsd issue. Not retried: `listman.redhat.com`, `lists.ozlabs.org`, `www.tomshardware.com`, `devblogs.microsoft.com` (the last is on the allowed list; its content was used from snippets only).
