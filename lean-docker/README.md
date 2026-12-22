# Lean Docker

Research into running Docker on macOS and Windows with disk use close to the size of the pulled images, with no large VM disk file.

## Where things are

- [Report](reports/Docker%20minimal%20disk%20footprint.md): findings, proposed architecture, risks, roadmap, and the measurements still needed on real machines.
- [Research notes](research_notes/Docker%20minimal%20disk%20footprint/): the sourced notes behind the report.
  - `root_causes_of_bloat.md`: why Docker.raw and WSL2 VHDX files grow and do not shrink.
  - `existing_alternatives.md`: OrbStack, Colima, Podman, Apple `container`, WSL containers and others.
  - `host_side_image_storage.md`: EROFS layer files, virtiofs limits, double storage, host filesystem features.
  - `vm_less_approaches.md`: syscall translation, userspace kernels, emulators, thin hypervisors.
  - `from_scratch_microvm_design.md`: hypervisor APIs, prior art, Docker compatibility surface, effort estimates.

## Status

Research only. No number here was measured on a Mac or Windows machine; all figures are published claims, user reports, or labelled estimates.

Next step from the report: build a measurement harness and take baselines on one Mac and one Windows PC, then prototype the storage layer on Linux (stock dockerd with the containerd EROFS snapshotter).
