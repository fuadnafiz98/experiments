# Windows test plan

The research recommends reusing the WSL2 virtual machine on Windows and keeping each image layer as its own file on NTFS (see `research_notes/Docker footprint verification round/windows_route_verification.md`, route R1). The Linux guest side is settled by experiment. What remains depends on WSL's file-sharing servers and on NTFS, and can only be answered on a real Windows PC. This file lists those experiments in order.

Nothing in this plan has been run yet.

## What the PC must have

- Windows 11, x64 or Arm64, Home or Pro.
- WSL 2 installed and updated (`wsl --update`), with a kernel of version 6.12 or later. The research read the WSL 6.18 kernel source and found the needed options present.
- About 30 GB free on `C:` and 8 GB free RAM during the tests.
- Administrator rights only for stage 5.

## What each stage installs or creates

| Stage | Installs | Creates | Removed at the end by |
|---|---|---|---|
| 1. Baseline of what is there today | nothing | a results file in `lean-docker/measurements/windows/` | not needed |
| 2. Layer mounting from NTFS | a test WSL distro named `leandocker-test` (Ubuntu); inside it `erofs-utils`, `e2fsprogs`, `fio` | `C:\leandocker\` (under 10 GB); edits `%UserProfile%\.wslconfig` after backing it up | `wsl --unregister leandocker-test`, delete `C:\leandocker`, restore `.wslconfig` |
| 3. Stock Docker engine on the layer share | dockerd and containerd inside the test distro only | more files under `C:\leandocker\` | same as stage 2 |
| 4. Competitor baselines | Docker Desktop, Podman Desktop or Rancher Desktop, one at a time, only those you agree to | each product's own data directory | each product's uninstaller; I record the paths first |
| 5. Fallback: one small virtual disk per layer (only if stage 2 fails) | nothing new | fixed VHD files under `C:\leandocker\vhd\`; needs an elevated prompt for `wsl --mount --vhd` | detach and delete the files |
| 6. Memory return | nothing new | nothing | not needed |

Changing `.wslconfig` needs `wsl --shutdown`, which stops every running WSL distro and Docker Desktop. I ask before each one.

## Stage 1. Baseline of the current setup (read-only)

1. Size and allocated size of every WSL and Docker virtual disk: `ext4.vhdx`, `docker_data.vhdx`, `DockerDesktop.raw` and per-distro disks.
2. `docker system df -v`, `docker buildx du`, `docker buildx ls`, volume list.
3. `wsl --version`, `wsl -l -v`, the `.wslconfig` contents, and `zcat /proc/config.gz` from a distro for the options `CONFIG_EROFS_FS`, `CONFIG_EROFS_FS_BACKED_BY_FILE`, `CONFIG_VIRTIO_FS`, `CONFIG_OVERLAY_FS`.
4. Free space on `C:` from `fsutil volume diskfree C:`.
5. Difference between virtual disk bytes on NTFS and the sum Docker reports in use. This is the waste the project is trying to remove.

Pass criteria: none; this is a record. If item 3 shows the kernel options missing, stage 2 uses a custom WSL kernel set through `.wslconfig`.

## Stage 2. Layer files mounted straight from NTFS

Run the whole stage three times, once per sharing method: WSL's default (Plan 9), `virtiofs=true`, and `virtio9p=true`.

| # | Check | Pass |
|---|---|---|
| 2.1 | Mount an EROFS layer file stored at `/mnt/c/leandocker/` with a direct `mount(2)` call, plain and with `directio` | Mounts on at least one sharing method; every file's SHA-256 matches the reference, cold and warm, over 10 cache-drop cycles |
| 2.2 | Same through a loop device with direct I/O | Same |
| 2.3 | Run a program from the mounted layer | Runs (tests memory-mapped reads) |
| 2.4 | Layer file larger than 4 GiB | Checksums match |
| 2.5 | Layer created from Windows after WSL started, and replaced by rename | Visible and mountable within 1 second; no stale data |
| 2.6 | Overlay of 3, 60 and 500 layers, writable part in a sparse ext4 file on the share | Mounts; file-operation checks pass |
| 2.7 | `truncate -s 20G` on the share | NTFS "size on disk" under 10 MB (file is sparse) |
| 2.8 | Write 2 GB into the writable file, delete it, `fstrim` | NTFS size on disk falls back to within 1% of the start |
| 2.9 | Repeat 2.8 one hundred times, then `fsutil file queryextents` | Extent count stays far below NTFS limits; no write errors |
| 2.10 | Delete a layer file from the guest, and from Windows after unmount | `C:` free space returns at once |
| 2.11 | Sequential, 4 KiB random and whole-tree walk speed against the same image on the distro's own virtual disk | Within about 2× |
| 2.12 | Same as 2.11 with Microsoft Defender real-time scanning on, off, and with `C:\leandocker` excluded | Recorded |
| 2.13 | `wsl --shutdown` during a write, PC sleep and resume | Store is consistent afterwards; checksums match |

Decision after stage 2:

- 2.1, 2.5, 2.6 and 2.8 pass on any sharing method: the design works on stock WSL. Continue to stage 3.
- 2.1 fails but 2.2 passes: use the loop fallback. Continue.
- 2.8 fails (no space return through the share): writable files move to small virtual disks, layers stay as files. Record and continue.
- 2.1 and 2.2 fail on all three methods: go to stage 5.

## Stage 3. Unmodified Docker engine on the layer share

1. Start stock containerd 2.x and dockerd in the test distro, with the EROFS snapshotter root on `/mnt/c/leandocker/snapshots`.
2. `docker pull` of three images sharing a base, then `run`, `build`, `commit`, `save`, `push` to a local registry, `compose up`, `rmi`, `system prune`.
3. After each step, total bytes under `C:\leandocker` from Windows, and the size of the distro's `ext4.vhdx`.

Pass criteria:

- Every command behaves as on a normal Linux Docker host.
- Host bytes after pull are within 3% of uncompressed image size plus compressed blobs, with no fixed slack.
- After `rmi` and prune, bytes return to the empty-engine baseline within 10 MB.
- The distro's `ext4.vhdx` does not grow by more than 50 MB across the whole stage.

## Stage 4. Competitor baselines on the same PC

For each product you agree to install, on a clean install: virtual disk bytes with zero images; after pulling the twelve images used in the Linux measurements; after deleting and pruning, immediately and after 10 minutes; after a 5 GB build-and-delete cycle; after `wsl --manage --compact` or the product's own reclaim; idle RAM of `vmmem` after 5 minutes.

Pass criteria: none; this replaces vendor claims in the report with measured numbers.

## Stage 5. Fallback: one small fixed virtual disk per layer (only if stage 2 fails)

1. Wrap an EROFS layer as a fixed VHD (the layer bytes plus a 512-byte footer).
2. Attach with `wsl --mount --vhd <file> --bare` while WSL is running; mount in the guest; verify checksums.
3. Attach 50 and then 200 such disks; record the ceiling, attach time and read speed.
4. Detach and delete one; confirm `C:` free space returns at once.

Pass criteria: a layer that did not exist when WSL started becomes mountable without restarting WSL, and checksums match.

## Stage 6. Memory return

1. In the test distro: fill 8 GB of page cache and 4 GB of anonymous memory, free both.
2. Record `vmmem` private working set and commit before, at peak, and 1, 5 and 15 minutes after, with WSL's `autoMemoryReclaim` at `dropCache`, `gradual` and `disabled`.

Pass criteria: working set drops by at least 80% of the freed memory within 15 minutes on at least one setting.

## Results

Each stage writes its commands, raw output and a short summary to `lean-docker/measurements/windows/`, committed after every stage.
