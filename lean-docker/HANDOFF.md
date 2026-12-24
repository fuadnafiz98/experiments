# Lean Docker handoff

State as of 24 December 2026. Branch: `claude/amazing-einstein-wkm8xi` of `fuadnafiz98/experiments`. No pull request exists.

## Goal

Run Docker on macOS and Windows so that a 1 GB image takes about 1 GB of host disk, with no large VM disk file. Everything must stay backward compatible: CLI, API, Compose, builds, volumes, push and save. Writing parts from scratch is acceptable.

## Where it stands

There is research, Linux measurements and two test plans. There is no app or prototype to install. Nothing has been run on a Mac or a Windows PC.

## Proposed design

One small Linux VM with no disk of its own runs the normal Docker engine. Each image layer is a read-only EROFS file on the host, in one folder shared with the VM at boot. The guest mounts layers from that folder and stacks them with overlayfs. Writable data lives in sparse ext4 files, one per container or volume.

- **macOS:** Apple's Virtualization.framework first. A custom VM monitor is only needed later, for returning memory.
- **Windows:** reuse the WSL2 VM to test the idea; ship later on the Windows Hypervisor Platform.

## Known, from Linux only

Storage for twelve real images, as a multiple of uncompressed size:

| Design | Cost |
|---|---|
| Docker's default store | 1.40 |
| overlay2 | 1.05 |
| Plain EROFS file per layer | 0.98 |
| EROFS with LZ4HC | 0.52 |
| EROFS with zstd level 19 | 0.33 |

The EROFS rows do not include the compressed download, which stock Docker also keeps. With it kept, the plain EROFS store measured 1.38.

Under QEMU (x86-64, kernel 6.17, virtiofsd), layer files mounted correctly from the shared folder, up to 500 stacked, including layers created after boot. Deleted space returned to the host.

Rules learned from that experiment:

- Call `mount(2)` directly (`measurements/erofs-over-virtiofs/mnt.c`). The `mount` command silently uses a loop device, so tests A to C in `macos_layer_attach_verification.md` do not test the intended path as written.
- Mount with `directio`, or data is cached twice.
- Delete layer files from inside the guest, or space may not return promptly.
- Never modify a layer file in place; replace it by rename.
- The writable part cannot sit directly on the shared folder.

## Not known

1. Whether the same mounts work through Apple's and Microsoft's file-sharing servers. The design depends on this.
2. Whether containerd's EROFS snapshotter accepts a shared folder as its root.
3. How often a layer's compressed copy can be dropped and rebuilt exactly. This decides how close push-compatible storage gets to 1.0. The push and save behaviour was read from code, not run.
4. Whether Apple's framework returns freed memory to macOS.

## Next steps

### Mac

1. Run stage 1 of `Mac test plan.md`. It is read-only and installs nothing.
2. **Build the stage 2 boot files first. They do not exist yet.** Stage 2 needs an arm64 kernel (6.12 or later, with `CONFIG_EROFS_FS_BACKED_BY_FILE=y` and `CONFIG_VIRTIO_FS=y`) and an arm64 initramfs. `measurements/erofs-over-virtiofs/02_build_initramfs.sh` is the x86-64 version to adapt. This can be done on Linux without the Mac.
3. Run stage 2. The plan says what to do for each result.

### Windows

1. Run stage 1 of `Windows test plan.md`. It is read-only.
2. Run stage 2. It uses WSL's own kernel, so there is nothing to build. It edits `.wslconfig` and needs `wsl --shutdown`, which stops all distros and Docker Desktop.

### Linux, no Mac or PC needed

These were identified in the second report and not done:

1. Run the engine with its layer store on a shared folder: pull, run, build, delete. Use dockerd built from current master; released 29.10.2 lacks the change needed to run containers on EROFS layers. Stage 3 of both plans needs this build too.
2. Remove compressed layers from a real daemon and test run, commit, push, save and build.
3. Recompress layers of a few hundred popular images and count exact matches.
4. Repeat the mount tests on arm64 and on kernels 6.12 to 6.16.

## Cautions for whoever runs the tests

- Say what a stage installs before running it, and ask before `wsl --shutdown` or installing a competing product.
- The Mac plan's cleanup uninstalls four Homebrew packages. Record which were already installed and keep those.
- Commit results after each stage to `measurements/mac/` or `measurements/windows/`.

## Files

- `reports/Docker footprint verification round.md`: read this first.
- `reports/Docker minimal disk footprint.md`: the first report. The second corrects parts of it.
- `Mac test plan.md`, `Windows test plan.md`
- `research_notes/`: sourced notes for both rounds.
- `measurements/`: scripts and results. `results/summary.md` has the storage tables.
