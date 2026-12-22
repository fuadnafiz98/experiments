# EROFS file-backed mounts over virtiofs: hands-on experiment (Linux guest side)

Everything below marked **observed** was run in this sandbox on 2026-12-22. Nothing is inferred from code reading unless it sits under "Inferences". Scripts and logs: `lean-docker/measurements/erofs-over-virtiofs/` (called `M/` below; logs in `M/logs/`). Sources are those local log files, because this is a first-hand experiment.

**Environment (observed)**

| Item | Value |
|---|---|
| Host | Linux 6.18.44 (Firecracker microVM), Ubuntu 24.04.5, 4 vCPU, 16 GB, ext4. `/dev/kvm` absent |
| Hypervisor | QEMU 8.2.2 (`1:8.2.2+ds-0ubuntu1.20`), `-accel tcg,thread=multi -cpu max -smp 2`, `-object memory-backend-memfd,share=on` + `-numa node,memdev=`, `-device vhost-user-fs-pci` |
| virtiofs server | Rust virtiofsd 1.10.0 (`1.10.0-1ubuntu0.1`), flags `--cache={auto,never,always} --xattr --sandbox=chroot`. No DAX window. `--allow-direct-io` not used |
| Guest kernel | Ubuntu `6.17.0-42-generic` (`linux-image-unsigned-6.17.0-42-generic_6.17.0-42.42`), booted diskless from a 10.9 MB initramfs (busybox-static 1.36.1 + bash + util-linux 2.39.3 tools copied from the host) |
| Guest CONFIG | `CONFIG_EROFS_FS=m`, `CONFIG_EROFS_FS_BACKED_BY_FILE=y`, `CONFIG_EROFS_FS_ZIP=y`, `CONFIG_EROFS_FS_ZIP_ZSTD=y`, `CONFIG_EROFS_FS_XATTR=y`, `CONFIG_EROFS_FS_ONDEMAND` not set, `CONFIG_VIRTIO_FS=m`, `CONFIG_FUSE_FS=y`, `CONFIG_FUSE_DAX=y`, `CONFIG_FUSE_PASSTHROUGH=y`, `CONFIG_OVERLAY_FS=m` (`REDIRECT_DIR`, `INDEX`, `METACOPY` defaults not set), `CONFIG_BLK_DEV_LOOP=y`, `CONFIG_EXT4_FS=y`, `CONFIG_VIRTIO_BLK=y`, `CONFIG_VIRTIO_PCI=y` |
| Image tool | erofs-utils 1.8.10 built from the GitHub tag (packaged 1.7.1 was too old). `mkfs.erofs -b 4096 --tar=f --aufs`, variants plain, `-zzstd`, `-zlz4hc` |
| Test layers | l1 to l4 = the four real layers of `python:3.12-slim` (3273 / 546 / 1828 / 8 entries); l5 = synthetic (5110 entries: 5000 small files, 64 MiB file, hard link pair, symlinks, uid 1000 / 65534 / 100000:200000, setuid, setgid dir, sticky dir, `user.*` xattrs, `security.capability`, char device 1:3, fifo, UTF-8 name, 250-char name, 30-deep path, two `.wh.` whiteouts, one `.wh..wh..opq`); 60 one-file layers; one image with a single 700 MiB file (plain and zstd) |
| Guest RAM | 512 MiB (466 MiB usable); 256 MiB (209 MiB usable) for the memory-pressure run |

TCG boots this guest in 5 to 10 s. All timings are emulated-CPU numbers and are only comparable to each other.

---

## 1. Does a file-backed EROFS mount work on a file that lives on virtiofs?

### Takeaway
Yes. On a 6.17 guest, `mount(2)` of type `erofs` with a virtiofs regular file as the source succeeds with no loop device, with and without `directio`, under all three virtiofsd cache modes, for uncompressed, zstd and lz4hc images. Every file's SHA-256 and all metadata matched a reference computed independently from the layer tars (180 of 180 layer mounts identical across file-backed and loop modes).

### Cited Findings
- **observed** Direct mount: `mount(2) /lp/layers/l1.erofs on /m/l1 type erofs data=: ok`; `/proc/mounts` shows `/lp/layers/l1.erofs /m/l1 erofs ro,relatime,user_xattr,acl,cache_strategy=readaround`; `losetup -a` empty; dmesg `erofs (device erofs): mounted with root inode @ nid 36`. With `directio` the mount line ends `...,directio`. (`M/logs/10_verify_cache-auto.log`)
- **observed** Verification matrix, per virtiofsd cache mode: 4 attach modes (file-backed, file-backed `directio`, `losetup -r`, `losetup -r --direct-io=on`) × 3 image variants × 5 layers = 60 mounts, each with guest page cache dropped, every regular file hashed, and type / mode / uid / gid / size / symlink target / device numbers / xattrs compared with the tar-derived reference.

  | virtiofsd mode | mounts compared | identical | mismatches | image-file sha256 via virtiofs = host |
  |---|---|---|---|---|
  | `--cache=auto` | 60 | 60 | 0 | yes |
  | `--cache=never` | 60 | 60 | 0 | yes |
  | `--cache=always` | 60 | 60 | 0 | yes |

  Logs: `M/logs/10_verify_cache-{auto,never,always}.log` (each ends `summary: 61 identical lines, 0 mismatches`; the 61st is the image-file digest check).
- **observed** Metadata fidelity is carried by the image, not the host filesystem: host files are all `root:root 0644` on ext4, yet the guest sees uid 1000, gid 200000, mode `04755`, `security.capability=0100000200040000…`, `user.test=hello`, a hard-link pair with one inode and nlink 2, char device 1:3, the fifo, and whiteouts as 0:0 char devices plus `trusted.overlay.opaque=y` (`M/logs/20_overlay_file.log`, lines "PASS lower …").
- **observed** `mkfs.erofs --aufs` additionally writes an empty `trusted.overlay.origin` xattr on each directory that contains a whiteout (2 directories in l5). The comparer counts and ignores it (`empty_overlay_origin=2`).
- **observed** Userspace `mount` does **not** give a file-backed mount: both util-linux 2.39.3 `mount -t erofs -o ro FILE DIR` and busybox 1.36.1 `mount` silently attached `/dev/loop0` first (`/proc/mounts` showed `/dev/loop0 /m/x erofs`). File-backed mounts were obtained only by calling `mount(2)` directly (`M/mnt.c`).
- **observed** The same image file can be mounted many times at once: 501 simultaneous file-backed mounts of 60 files (each file mounted 8 or 9 times), zero failures, zero loop devices; file-backed + file-backed + loop on one file gave identical content digests (`M/logs/21_many_layers.log`, `M/logs/40_robustness_cache-auto.log` 7b).
- **observed** 30 mount / drop-cache / read / unmount cycles alternating file, file-dio and loop on a zstd image produced one digest 30 times and left no mounts or loop devices (`40_robustness` 7a).

### Inferences
- The guest-kernel half of the recommended mechanism is settled for kernel 6.17 with `CONFIG_EROFS_FS_BACKED_BY_FILE=y`: the code-reading conclusion of the earlier round is confirmed by test. The option exists since 6.12; kernels 6.12 to 6.16 were not tested here.
- A runtime must call `mount(2)` (or the new mount API) itself. containerd's EROFS snapshotter does that; a shell `mount` in an init script would silently fall back to loop, which still works but is the slower path for small-file and random reads (section 6).

### Gaps
- Kernels 6.12 to 6.16 and arm64 guests not run.
- virtiofs DAX and `--allow-direct-io` not run.
- EROFS `fsoffset=`, multi-device (`-o device=`) and fs-verity/dm-verity not run.

---

## 2. Does the loop-device fallback work on a virtiofs file?

### Takeaway
Yes, in all cache modes, both buffered and with `--direct-io=on` (which the kernel accepted: `losetup -l` DIO column = 1). Content and metadata identical in all 90 loop-mode mounts.

### Cited Findings
- **observed** `losetup -r -f --show /lp/layers/lN.erofs` then `mount(2) /dev/loop0 … erofs`: 45 of 45 identical (15 per cache mode). `losetup -r --direct-io=on`: 45 of 45 identical; `losetup -l -n -O NAME,RO,DIO` printed `/dev/loop0 1 1` under `--cache=auto`, `never` and `always` (`M/logs/10_verify_*.log`, lines `[cache-*/loop-dio/…]`).
- **observed** A read-write loop device on a sparse virtiofs file advertises discard: `discard_max_bytes=4294966784 granularity=4096 write_zeroes_max=4294966784` (`M/logs/31_reclaim_cache-auto.log`).

### Inferences
- Loop is a complete fallback for guests older than 6.12 or built without `EROFS_FS_BACKED_BY_FILE`. It needs free loop devices (one per layer) while file-backed mounts need none.

### Gaps
- None for this server. Whether another virtiofs server accepts `O_DIRECT` opens (needed for `--direct-io=on`) is server-specific.

---

## 3. Does overlayfs work on top, and with which upper?

### Takeaway
Overlayfs over five file-backed EROFS lowers works with an upper on tmpfs and with an upper on ext4 inside a sparse file on the share (loop, `discard`): 23 of 23 workload checks pass in each, including whiteouts and opaque dirs baked into the lower images. An upper placed directly on virtiofs fails to mount with default options and is unusable with `userxattr`. 500 lower layers mount; 501 is refused by overlayfs itself.

### Cited Findings
- **observed** Workload (run by the image's own `python3` 3.12.16 in a chroot of the merged dir): create 200 files, append to a lower file, 1-byte change of a 64 MiB lower file (full copy-up), delete lower file, rename lower directory (`redirect_dir=on`), rename lower file, chown, chmod setuid, hard link, rm -r + mkdir (opaque), symlink, mkfifo, setxattr, fsync, import `sqlite3`/`ssl`, plus checks that layer 5's baked-in whiteouts hide `etc/motd` and `usr/share/doc`, that its opaque `var/cache` shows only the new file, and that lower xattrs / capability / uid / gid / mode / hard links are visible through the merge.

  | Lower attach | Upper | virtiofsd | Result |
  |---|---|---|---|
  | file-backed | tmpfs | auto | 23 PASS / 0 FAIL |
  | file-backed | ext4 in sparse file on share, loop, `-o discard` | auto | 23 PASS / 0 FAIL |
  | loop | tmpfs | auto | 23 PASS / 0 FAIL |
  | loop | ext4 in sparse file on share | auto | 23 PASS / 0 FAIL |
  | file-backed | tmpfs | never | 23 PASS / 0 FAIL |
  | file-backed | ext4 in sparse file on share | never | 23 PASS / 0 FAIL |
  | file-backed | directory on virtiofs, default options | auto, never | mount fails, `errno=22` |
  | file-backed | directory on virtiofs, `userxattr`, no `redirect_dir` | never (clean dir) | mounts; 16 PASS / 7 FAIL |

  Logs: `M/logs/20_overlay_file.log`, `20_overlay_loop.log`, `20_overlay_file_cache-never.log`. (In the two cache=auto logs the `userxattr` section re-used a dirty upper from an earlier run and shows 12/11; the clean run is the cache=never log.)
- **observed** Upper artefacts are the standard ones: 0:0 char-device whiteouts, `trusted.overlay.opaque="y"`, `trusted.overlay.redirect="zoneinfo"`; upper grew to 66 MiB (the copied-up 64 MiB file).
- **observed** Upper directly on virtiofs, dmesg: `overlayfs: upper fs does not support tmpfile.` / `overlayfs: failed to set xattr on upper` / `overlayfs: try mounting with 'userxattr' option` / `overlayfs: upper fs missing required features.` With `userxattr` it mounts, but copy-up of a lower file, chown, chmod, rename of a lower file, rm -r + mkdir and setxattr all fail with `EPERM`, and directory rename fails with `EXDEV`.
- **observed** Many lowers (`M/logs/21_many_layers.log`): 3, 60, 200 and 500 lowers mount and resolve the top layer correctly (`common='60'`, etc.); 501 fails with `overlayfs: too many lower directories, limit is 500`. Option string for 500 lowers with 6-character paths was 3391 bytes, under the 4096-byte `mount(2)` data page. A writable overlay over 60 lowers worked. 501 file-backed mounts took 53 s and 501 unmounts 55 s under TCG (about 0.1 s each, emulated).

### Inferences
- The proposed stack (EROFS lowers from the share, per-container sparse ext4 file as upper) works on the guest side exactly as designed. tmpfs upper works for ephemeral containers.
- With `mount(2)`, long layer paths will hit the 4096-byte option limit before the 500-layer limit; a runtime with long snapshot paths needs short mount points or the `lowerdir+` fsconfig interface (not tested).

### Gaps
- `lowerdir+` via fsconfig, `metacopy`, `index`, `volatile`, and idmapped mounts not run.
- No crash or power-loss test of ext4-on-loop-on-virtiofs.

---

## 4. Does the guest see layers created on the host after boot, without hot-plug?

### Takeaway
Yes, in all three cache modes. A new EROFS file written by the host while the guest ran was mounted file-backed (and via loop) at once, with matching content, including when the guest had already looked the name up and got `ENOENT`, and when the file was published by rename.

### Cited Findings
- **observed** Sequence: guest `ls` of the future names (ENOENT) → host `mkfs.erofs` into the share → guest `mount(2)` succeeds immediately and the 5 MB blob's SHA-256 equals the host's (`5a content sha256 matches host: PASS`). Second layer built as `.tmp-late2` then `mv` to `late2.erofs`: mounts file-backed and via loop. Overlay `lowerdir=/m/late2:/m/late1:/m/l1` (one boot-time layer plus two late ones) mounts and shows the newest file. Same result under `--cache=auto`, `never`, `always` (`M/logs/30_late_layers_cache-*.log`). No reboot, no device added.

### Inferences
- "No hot-plug at all" holds on the guest side: one share exported at boot is enough.

### Gaps
- Not tested against a server that caches negative lookups (virtiofsd did not in any mode). Apple's and Microsoft's servers must be checked for this specifically.

---

## 5. Is host space released when layers or writable data are deleted?

### Takeaway
Hole punching works end to end: `fstrim` and the ext4 `discard` mount option each returned 200 MiB of 200 MiB to the host file, and `fallocate -p` on a share file works. Whole-file deletes work too, with one caveat that the design must handle: when the **host** unlinks a file, virtiofsd keeps the inode open until the guest forgets it, so space is not freed until the guest revalidates the name or drops its dentry. Deleting from the **guest** freed space immediately in every mode.

### Cited Findings
Measured on a dedicated 3 GB ext4 filesystem mounted on the host at the share's `rw/` directory, so `df` is exact (`M/logs/31_reclaim_cache-*.log`). Identical numbers in all three cache modes unless stated.

- **observed** Discard chain (guest ext4 → loop → FUSE `fallocate(PUNCH_HOLE)` → virtiofsd → host ext4):

  | Step | Host allocated bytes of the 2 GiB sparse image |
  |---|---|
  | after mkfs + mount | 65.2 MiB |
  | after writing 200 MiB (`dd conv=fsync`) | 265.2 MiB |
  | after guest `rm`, no discard option | 265.2 MiB |
  | after `fstrim -v` (`1.9 GiB trimmed`) | 65.1 MiB (reclaimed 200.1 MiB) |
  | remount `-o discard`, write 200 MiB | 265.1 MiB |
  | after guest `rm` + sync, online discard | 65.1 MiB (reclaimed 200.0 MiB) |

- **observed** Plain file on the share: guest `fallocate -p -o 0 -l 32M` returned 0 and host allocation went 64.0 → 32.0 MiB; `fallocate -z` (zero range) also returned 0.
- **observed** Whole-file delete, by who deletes and cache mode ("fd" = virtiofsd still holds the deleted inode, seen in `/proc/<virtiofsd>/fd` as `… (deleted)`):

  | Action | `--cache=never` | `--cache=auto` | `--cache=always` |
  |---|---|---|---|
  | Guest unmounts layer, **host** `rm` | freed at once (−75.9 MiB) | not freed; fd held. Freed when the guest next looked the name up (after the 1 s entry timeout) | not freed; fd held; a guest lookup did not help. Freed only after guest `echo 2 > drop_caches` |
  | **Host** `rm` while the layer is still mounted in the guest | not freed; guest keeps reading correct data (full SHA-256 match); freed at guest unmount | same; freed after unmount + guest dentry drop | same; freed after unmount + `drop_caches`; guest `ls` still showed the deleted name |
  | Guest unmounts upper image, **guest** `rm` | freed at once (−215.1 MiB) | freed at once | freed at once |
  | Guest unmounts upper image, **host** `rm` | freed at once | not freed until guest dentry drop | not freed until guest `drop_caches` |

- **observed** On the shared scratch filesystem (other workloads writing) the same pattern showed for a 557 MB layer: `--cache=never` delta −556,752,896 bytes at host `rm`; `--cache=auto` delta 0 with an fd held (`M/logs/30_late_layers_cache-*.log`).

### Inferences
- For prompt reclaim the delete should be issued from inside the guest (the snapshotter removing its own files does this naturally), or the host-side delete must be followed by a guest-side lookup/invalidation of that name. A host-only garbage collector with a caching server leaks space until guest memory reclaim.
- This is a property of the FUSE lookup-count protocol plus this server holding an fd per known inode. Other servers may hold or not hold host resources for forgotten-but-cached inodes; the check must be repeated.

### Gaps
- Host filesystem was ext4. APFS and NTFS hole-punch behaviour is not covered.
- Durability (which fsync reaches the host disk) not tested.

---

## 6. Robustness and relative performance

### Takeaway
Reads stayed correct under memory pressure (700 MiB file, 209 MiB guest) in every attach mode. Mutating a mounted image on the host produces clean filesystem errors, not a guest crash. In relative terms, file-backed EROFS on virtiofs was as fast as virtio-blk for small-file walks and about 3× faster than reading the same tree as plain files over virtiofs; buffered file-backed and buffered loop mounts double-cache (2× page cache per byte read) unless `directio` / `--direct-io=on` is used or the server runs `--cache=never`.

### Cited Findings
- **observed** Memory pressure, 256 MiB guest (MemTotal 208,984 kB), 700 MiB file, cache dropped, SHA-256 equal to the host reference in all six cases, no OOM, no kernel error (`M/logs/41_mempressure.log`): file 24.1 s; file `directio` 13.8 s; loop 14.3 s; loop direct-io 12.4 s; zstd file 26.4 s; zstd file `directio` 17.8 s.
- **observed** Host mutations of a mounted image (`M/logs/40_robustness_cache-auto.log`), same outcome for file-backed and loop unless noted:

  | Host action while mounted | Guest result |
  |---|---|
  | Replace by rename (new inode, same name) | Existing mount keeps serving the old image correctly (same digest after cache drop). A new mount of the name gets the new image. For up to the entry timeout the guest still showed the old inode number and size for the name |
  | Overwrite in place with random bytes, same size | Warm cache: old data still served, no error. After cache drop: `find: '.': Structure needs cleaning`, dmesg `erofs (device erofs): invalid de[0].nameoff 23239 @ nid 36`. Unmount works |
  | Truncate to 0 | File-backed: `Structure needs cleaning`, `erofs: invalid de[0].nameoff 0 @ nid 36`. Loop: `Input/output error`, `I/O error, dev loop0, sector 0`, `erofs (device loop0): failed to readdir`. Guest stays up, unmount works |

- **observed** Soft-lockup watchdog messages (`watchdog: BUG: soft lockup - CPU#N stuck for 26s`) appeared four times in total: three during 700 MiB sequential `dd` on the **virtio-blk** device (`M/logs/50_perf_*.log`) and once during `sha256sum` of the 700 MiB file on a zstd file-backed mount. The reads completed with correct data each time. Treated as a TCG emulation artefact because it hits virtio-blk too; not reproduced in the six memory-pressure reads.
- **observed** Relative performance, **TCG-relative only**, 512 MiB guest, guest page cache dropped before each measurement, host page cache warm. `--cache=auto` values are run 1 / run 2; `--cache=never` is a single run (`M/logs/50_perf_cache-auto.log`, `50_perf_cache-never.log`).

  | Mode | Walk 2682 files, 78 MiB (s) | Sequential 700 MiB, `dd bs=1M` (s) | Random 4 KiB read (IOPS) | `Cached` growth reading one 64 MiB file |
  |---|---|---|---|---|
  | **`--cache=auto`** | | | | |
  | EROFS file-backed | 4.78 / 4.82 | 11.10 / 10.42 | 1221 / 1548 | +128 MiB |
  | EROFS file-backed, `directio` | 4.88 / 5.14 | 5.12 / 5.24 | 1815 / 1576 | +64 MiB |
  | EROFS on loop | 6.84 / 6.49 | 8.58 / 8.90 | 728 / 875 | +128 MiB |
  | EROFS on loop, `--direct-io=on` | 8.14 / 6.19 | 4.21 / 4.16 | 1045 / 830 | +64 MiB |
  | EROFS on virtio-blk (same image) | 4.61 / 4.86 | 54.26 / 90.48 (soft lockups) | 1609 / 3043 | not measured |
  | Plain files over virtiofs | 14.13 / 13.65 | 6.26 / 6.16 (734 MiB file) | 1956 / 2194 | +74 MiB for a 76 MiB file |
  | **`--cache=never`** | | | | |
  | EROFS file-backed | 11.25 | 6.12 | 1371 | +64 MiB |
  | EROFS file-backed, `directio` | 5.37 | 6.39 | 1436 | +64 MiB |
  | EROFS on loop | 7.06 | 3.94 | 944 | +64 MiB |
  | EROFS on loop, `--direct-io=on` | 6.38 | 3.82 | 980 | +64 MiB |
  | EROFS on virtio-blk | 4.92 | 57.58 (soft lockup) | 2082 | not measured |
  | Plain files over virtiofs | 32.61 | 1.33 | 3770 | +0 MiB |

### Inferences
- Double caching is real and measurable for buffered file-backed and buffered loop mounts under a caching virtiofs server (+128 MiB for 64 MiB). `directio` removes it and was also about 2× faster for sequential reads here. Recommended guest setting: mount with `directio` (or loop with direct-io) for layer files.
- The small-file walk is where the design wins over plain virtiofs sharing: one backing file instead of an open/read/close round trip per file (4.8 s vs 13.9 s, and vs 32.6 s under `--cache=never`).
- The virtio-blk sequential figure is an emulation outlier and must not be used as a baseline; the walk and random-read figures show file-backed virtiofs in the same range as virtio-blk, which is all TCG can say.
- Layer files must be immutable and published by rename under content-addressed names; in-place modification gives `EUCLEAN`/`EIO` after cache eviction, and stale data before it.

### Gaps
- No absolute throughput: needs KVM or a real Mac / Windows host.
- Host memory pressure, VM pause/resume, host sleep/wake, virtiofsd restart while layers are mounted: not run.
- fio not used; random-read test is 3000 single-threaded `pread` calls (`M/rr.c`).
- Experiment 9 (stock containerd 2.x EROFS snapshotter with its root on the share): **not run** (skipped on coordinator instruction).

---

## 7. Verdict and what this does not prove

### Takeaway
The recommended mechanism works on the Linux guest side. No fallback was needed on kernel 6.17; loop is a working fallback. The open risk is now entirely in the host-side virtiofs server on macOS and Windows.

### Cited Findings

Pass/fail summary (all rows **observed** unless marked):

| # | Experiment | Result |
|---|---|---|
| 1 | Build plain / zstd / lz4hc EROFS layers from real and synthetic tars, `--aufs` whiteouts | pass |
| 2 | File-backed mount from virtiofs file, with and without `directio`, 3 cache modes; content + metadata | pass, 90/90 identical |
| 3 | Loop fallback, with and without direct-io, 3 cache modes | pass, 90/90 identical, DIO=1 accepted |
| 4a | Overlay, upper on tmpfs | pass 23/23 |
| 4b | Overlay, upper on ext4 in sparse file on share (loop, discard) | pass 23/23 |
| 4c | Overlay, upper directly on virtiofs | fails: `EINVAL` by default; with `userxattr` copy-up fails `EPERM` |
| 4d | 3 / 60 / 200 / 500 lowers | pass; 501 refused (`limit is 500`) |
| 5 | Late-arriving layer, in place and by rename, 3 cache modes | pass |
| 5 | Host delete releases space | pass with caveat: immediate only under `--cache=never`; otherwise after guest forgets the inode |
| 6 | `fstrim`, `-o discard`, `fallocate -p` reach the host file | pass, 200 of 200 MiB reclaimed |
| 6 | Delete whole upper image from guest / from host | guest: immediate; host: same caveat as layer delete |
| 7 | Remount cycles, double mounts, memory pressure | pass |
| 7 | Host truncates / overwrites a mounted layer | clean `EUCLEAN` / `EIO`, guest survives |
| 8 | Relative performance table | measured, TCG-relative |
| 9 | Stock containerd EROFS snapshotter on the share | not run |

Requirements found:
- Guest kernel ≥ 6.12 with `CONFIG_EROFS_FS_BACKED_BY_FILE=y` for loop-free mounts (tested: 6.17). Ubuntu's 6.17 HWE kernel has it enabled.
- Mount through `mount(2)` directly; util-linux 2.39.3 and busybox `mount` insert a loop device.
- Use `directio` on layer mounts to avoid double page cache.
- Upper layer must be a real local filesystem (ext4 image on the share via loop, or tmpfs), never a virtiofs directory.
- Delete layer and upper files from the guest side, or invalidate the name in the guest after a host delete.
- At most 500 lower layers per overlay mount; keep mount-point paths short when using `mount(2)`.

### Inferences
**Not proven for Apple Virtualization.framework virtiofs, or for WSL2 / OpenVMM / libkrun virtiofs on Windows.** This experiment used QEMU's vhost-user transport and the Rust virtiofsd on a Linux ext4 host. The guest kernel code path (FUSE read_iter with bvec iterators from EROFS fileio and from loop) is the same on any host, but every server-side behaviour below was only shown for virtiofsd 1.10 and must be repeated on each target:

1. **File-backed mount itself**: `mount(2)` of an EROFS file on the share, plain and `directio`; full-tree SHA-256 against host digests, cold and warm, 10 cache-drop cycles. A server that returns short reads, rejects large reads, or mishandles `FOPEN_DIRECT_IO` / `O_DIRECT` opens would fail here or in the `directio` and `losetup --direct-io=on` variants.
2. **Large files and offsets**: files over 4 GiB and reads near the end of file (largest here was 734 MiB).
3. **Late-arriving files**: prime a negative lookup in the guest, create the file on the host, mount immediately. Fails if the server or its guest-side timeouts cache negative entries.
4. **Rename-into-place visibility** and stale attributes after replace.
5. **Hole punching**: `fstrim` and `-o discard` on a loop-mounted sparse image on the share, and `fallocate -p` on a plain share file; compare `du` on APFS / NTFS before and after. Requires the server to implement `FUSE_FALLOCATE` with `PUNCH_HOLE|KEEP_SIZE`; otherwise loop reports `discard_max_bytes=0` or discards fail with `EOPNOTSUPP`.
6. **Sparse file creation**: that `truncate -s 20G` on the share yields a sparse host file and that ext4 writes into it stay sparse.
7. **Delete semantics**: host unlink after guest unmount, host unlink while mounted, guest unlink; check `df` on the host each time and whether the server keeps the inode open.
8. **xattr and ownership needs of the share**: none were needed for layer files here (all metadata is inside the images) and none for the ext4 upper image; confirm the server does not need xattr support for this use.
9. **Memory**: `Cached` growth with and without `directio`; Apple's server gives no cache-mode control, so the observed mode must be measured.
10. **Performance with hardware virtualisation**: walk, sequential and 4 KiB random read against the same image on virtio-blk; the TCG numbers here cannot be transferred.
11. **Lifecycle faults**: VM pause/resume, host sleep/wake, server restart, host memory pressure while layers are mounted.
12. **arm64 guest** on Apple silicon (this run was x86-64 only).
13. **WSL2 specifically**: whether the shipped Microsoft kernel has `CONFIG_EROFS_FS_BACKED_BY_FILE` and virtiofs enabled at all (its default host sharing is 9p/DrvFs unless virtiofs is selected); check `zcat /proc/config.gz`.

### Gaps
- Blocked hosts: none. No request was refused by the sandbox proxy during this experiment (Ubuntu apt mirrors and github.com were sufficient).
- Bulk data (kernel, initramfs, images, sockets) was deleted from scratch after the runs; `M/01_build_layers.sh` and `M/02_build_initramfs.sh` rebuild it. The kernel debs must be re-downloaded with `apt-get download linux-image-unsigned-6.17.0-42-generic linux-modules-6.17.0-42-generic` and erofs-utils 1.8.10 rebuilt (see `M/README.md`).
