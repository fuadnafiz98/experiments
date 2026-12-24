# Lean Docker

Research into running Docker on macOS and Windows with disk use close to the size of the pulled images, with no large VM disk file.

## Where things are

- [Handoff](HANDOFF.md): current state, open questions and next steps. Start here.
- [Second report](reports/Docker%20footprint%20verification%20round.md): what is now measured, what was refuted, what is still unproven, and the updated design.
- [First report](reports/Docker%20minimal%20disk%20footprint.md): findings, proposed architecture, risks, roadmap, and the measurements still needed on real machines.
- [Research notes](research_notes/Docker%20minimal%20disk%20footprint/): the sourced notes behind the report.
  - `root_causes_of_bloat.md`: why Docker.raw and WSL2 VHDX files grow and do not shrink.
  - `existing_alternatives.md`: OrbStack, Colima, Podman, Apple `container`, WSL containers and others.
  - `host_side_image_storage.md`: EROFS layer files, virtiofs limits, double storage, host filesystem features.
  - `vm_less_approaches.md`: syscall translation, userspace kernels, emulators, thin hypervisors.
  - `from_scratch_microvm_design.md`: hypervisor APIs, prior art, Docker compatibility surface, effort estimates.

- [Mac test plan](Mac%20test%20plan.md) and [Windows test plan](Windows%20test%20plan.md): the experiments that need a real machine, in order, with pass criteria and what each installs. Not run yet.
- [Second-round notes](research_notes/Docker%20footprint%20verification%20round/): verification of the open risks.
  - `all_disk_consumers_inventory.md`: every Docker disk consumer beyond images and how to shrink it.
  - `macos_layer_attach_verification.md`: how layer files can reach a running VM on macOS.
  - `windows_route_verification.md`: routes on Windows, with reuse of the WSL2 VM recommended.
  - `single_copy_storage_vs_push_save.md`: what breaks in `docker push` and `docker save` when a layer is stored once.
  - `memory_and_file_sharing_trade.md`: RAM cost, memory return, bind mounts and volumes.
  - `erofs_over_virtiofs_experiment.md`: the layer-mount experiment run under QEMU.
  - `measured_storage_bytes_on_linux.md`: storage bytes for twelve real images in each storage design.
- [Measurements](measurements/): scripts and results from Linux. `results/summary.md` has storage bytes for twelve real images; `erofs-over-virtiofs/` has the layer-mount experiment.

## Status

Research and Linux-side measurements. Nothing has been run on a Mac or Windows machine.

- Measured on Linux, twelve images: Docker's default image store costs 1.40 times the uncompressed image size; one plain EROFS file per layer costs 0.98 times; LZ4 0.52 times; zstd 0.42 times.
- Measured under QEMU: a Linux 6.17 guest mounts layer files straight from a shared host folder, stacks up to 500 of them, sees layers created after boot, and returns deleted space to the host.

Next step: run stage 1 (read-only) and stage 2 (layer mounting) of the Mac and Windows test plans on real machines.
