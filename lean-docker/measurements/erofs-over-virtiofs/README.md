# EROFS file-backed mounts over virtiofs: experiment scripts

Results and interpretation: `../../research_notes/Docker footprint verification round/erofs_over_virtiofs_experiment.md`.

Host needs: `qemu-system-x86`, `virtiofsd`, `busybox-static`, erofs-utils 1.8+ in `$W/erofs`, an Ubuntu
`linux-image-unsigned-6.17.0-42-generic` + `linux-modules-…` pair extracted with `dpkg-deb -x` into `$W/kern`,
and the python:3.12-slim layer tars from `../01_pull.sh` / `../02_layers.sh`. Bulk data stays in `$W` (see `00_env.sh`).

Order: `01_build_layers.sh`, `02_build_initramfs.sh`, `03_boot.sh <cache> <MiB>`, then any of `10_verify.sh`,
`20_overlay.sh`, `21_many_layers.sh`, `30_late_layers.sh`, `31_reclaim.sh` (needs a dedicated host filesystem
mounted at `$SHARE/rw`), `40_robustness.sh`, `41_mempressure.sh` (boot with 256), `50_perf.sh`; `04_stop.sh` ends the guest.
`gx 'commands'` runs a snippet in the guest. Logs are in `logs/`.
