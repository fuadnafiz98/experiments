# Mac test plan

The research settled the Linux guest side by experiment (see `research_notes/Docker footprint verification round/erofs_over_virtiofs_experiment.md`). What remains can only be answered on a real Mac, because it depends on Apple's Virtualization.framework (VZ), its built-in file-sharing server, and APFS. This file lists those experiments in the order to run them.

Nothing in this plan has been run yet.

## What the Mac must have

- Apple silicon, macOS 15 or later (macOS 14 works for everything except the USB hot-plug comparison).
- About 30 GB free disk and 8 GB free RAM during the tests.
- Homebrew.
- For stage 1 only: nothing is installed. For stage 4: the products being compared, one at a time.

## What each stage installs or creates

| Stage | Installs | Creates | Removed at the end by |
|---|---|---|---|
| 1. Baseline of what is there today | nothing | a results file in `lean-docker/measurements/mac/` | not needed |
| 2. Layer mounting on VZ | Homebrew: `vfkit`, `erofs-utils`, `e2fsprogs`, `crane` | `~/lp/` (kernel, initramfs, layer files, sparse images; under 10 GB) | `rm -rf ~/lp`, `brew uninstall` of the four packages |
| 3. Stock Docker engine on the layer share | nothing new on the host; dockerd and containerd run inside the test VM | more files under `~/lp/` | same as stage 2 |
| 4. Competitor baselines | one of Docker Desktop, OrbStack, Colima, Podman Desktop, Rancher Desktop, Apple `container` at a time, only those you agree to | each product's own data directory | each product's uninstaller; I record the paths first |
| 5. Memory return | nothing new | nothing | not needed |
| 6. Fallback attach methods (only if stage 2 fails) | Homebrew: `nbdkit` | a socket and pool file under `~/lp/` | `brew uninstall nbdkit` |

Stage 2 needs an arm64 Linux kernel of version 6.12 or later with `CONFIG_EROFS_FS_BACKED_BY_FILE=y` and `CONFIG_VIRTIO_FS=y`, plus a small initramfs. Neither has been built yet: build both on Linux and copy them to `~/lp/`; nothing is compiled on the Mac.

## Stage 1. Baseline of the current setup (read-only)

Purpose: record what Docker costs on this Mac today, before changing anything.

1. Logical and allocated size of every VM disk file found (`Docker.raw`, OrbStack, Colima, Podman, Rancher Desktop data directories): `ls -l` against `du -k`.
2. `docker system df -v`, `docker buildx du`, `docker buildx ls`, volume list, model list if Docker Model Runner is on.
3. Host free space from `df -k /` and APFS purgeable space from `diskutil info /`.
4. Difference between the VM file's allocated size and the sum Docker reports as in use. This difference is the waste the project is trying to remove.

Pass criteria: none; this is a record.

## Stage 2. Layer files mounted straight from a shared folder on VZ

This is the experiment the whole design rests on. Commands are in `research_notes/Docker footprint verification round/macos_layer_attach_verification.md` (tests A to F). The Linux-side scripts in `measurements/erofs-over-virtiofs/` are reused inside the guest.

| # | Check | Pass |
|---|---|---|
| 2.1 | Mount an EROFS layer file from the share with a direct `mount(2)` call, plain and with `directio` | Mounts; every file's SHA-256 matches the host reference, cold and warm, over 10 cache-drop cycles |
| 2.2 | Same through a loop device with direct I/O | Same; `losetup -l` shows DIO=1 |
| 2.3 | Layer file larger than 4 GiB, reads near the end of the file | Checksums match |
| 2.4 | Layer created on the host after the VM booted, including after the guest already looked for the name and did not find it | Visible and mountable without reboot, within 1 second |
| 2.5 | Layer replaced by rename on the host | New mounts see the new content; no stale data |
| 2.6 | Overlay of 5, 60 and 500 layers with the writable part in a sparse ext4 file on the share | Mounts; the 23 file-operation checks pass |
| 2.7 | `truncate -s 20G` on the share, then format without a journal | Host `du` shows under 10 MB |
| 2.8 | Write 2 GB into the writable file, delete it, `fstrim` | Host `du` falls back to within 1% of the starting value |
| 2.9 | Same with `-o discard` and with `fallocate -p` on a plain shared file | Same |
| 2.10 | Delete a layer file from the guest; from the host after unmount; from the host while mounted | Host `df` regains the space at once in the first two cases; the third is recorded |
| 2.11 | Guest `Cached` and host file-cache growth for a 2 GB read, with and without `directio` | Recorded; the design needs at most 1× |
| 2.12 | Walk, sequential read and 4 KiB random read of the same image through the share and through virtio-blk | Share within about 3× of virtio-blk on cold random read |
| 2.13 | VM pause and resume, Mac sleep and wake, 60 seconds of `kill -STOP` on the VM process, host memory pressure | No errors in guest `dmesg`; checksums still match |
| 2.14 | Host truncates or overwrites a mounted layer | Clean read errors; guest keeps running |

Decision after stage 2:

- 2.1, 2.4, 2.6 and 2.8 pass: the design works on Apple's framework as proposed. Continue to stage 3.
- 2.1 fails but 2.2 passes: use the loop fallback. Continue.
- 2.8 and 2.9 fail (no space return through the share): writable files move to a virtio-blk attachment with discard, which Apple's own tests cover. Record and continue.
- 2.1 and 2.2 both fail: go to stage 6.

## Stage 3. Unmodified Docker engine on the layer share

1. Start stock containerd 2.x and dockerd in the guest, with the EROFS snapshotter root on the share.
2. `docker pull`, `run`, `build`, `commit`, `save`, `push` to a local registry, `compose up`, `rmi`, `system prune`.
3. After each step, `du -sk ~/lp` on the host.

Pass criteria:

- Every command behaves as on a normal Linux Docker host.
- Host bytes after pull are within 3% of the image's uncompressed size plus its compressed blobs (stock behaviour), with no fixed slack.
- After `rmi` and prune, host bytes return to the empty-engine baseline within 10 MB.

Known open point: containerd's EROFS snapshotter may probe the directory's filesystem and refuse a shared folder. If so, record the exact error; the fix is a small snapshotter change, not a design change.

## Stage 4. Competitor baselines on the same Mac

For each product you agree to install, on a clean install:

1. Host bytes with zero images.
2. Host bytes after pulling the same twelve images used in the Linux measurements.
3. Host bytes after deleting them and pruning, immediately and after 10 minutes.
4. Host bytes after a 5 GB build-and-delete cycle.
5. Idle RAM 5 minutes after start.

Pass criteria: none; this gives the comparison table the report currently fills with vendor claims.

## Stage 5. Memory return

1. In the stage 2 VM with a memory balloon: fill 8 GB of page cache and 4 GB of anonymous memory, free both, run reclaim and compaction in the guest, lower the balloon target.
2. Record the VM process `phys_footprint` before and after (`footprint`, `vmmap --summary`).
3. Repeat in a libkrun VM (`krunkit` from Homebrew, only if you agree to install it) to compare a custom monitor with Apple's framework.

Pass criteria: footprint drops by at least 80% of the freed memory. A fail on Apple's framework is expected by the research and does not block the disk goal; it decides whether a custom monitor is needed later.

## Stage 6. Fallback attach methods (only if stage 2 fails)

1. NBD pool: one sparse address space exported by `nbdkit`, layers mapped at offsets, mounted in the guest with `fsoffset=`; add a mapping while the VM runs.
2. USB mass-storage hot-plug (macOS 15 or later): attach 50 read-only layer files one by one; record the device ceiling, attach time and read speed.

Pass criteria: a layer that did not exist at boot becomes mountable without restarting the VM, and checksums match.

## Results

Each stage writes its commands, raw output and a short summary to `lean-docker/measurements/mac/`, committed after every stage so an interrupted session loses nothing.
