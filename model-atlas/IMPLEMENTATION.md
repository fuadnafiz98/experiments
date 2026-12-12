# Model Atlas implementation

Use this page to resume work from GitHub after a session ends. The product and visual direction are in [README.md](README.md) and [CINEMATIC.md](CINEMATIC.md).

| Order | Milestone | Status and acceptance |
| --- | --- | --- |
| 1 | Single-file inventory | Implemented and tested. A synthetic 30 GB file records only prefix and header reads. Malformed input reports an error. |
| 2 | Flat browser map | In progress. Open a local file, find the largest tensor and inspect its shape, dtype and range. |
| 3 | Sharded models | Pending. Reconcile index entries and surface missing shards and partial totals. |
| 4 | Exact row and tiled heatmap | Pending. Check F32, F16 and BF16 decoding against reference data. Read only requested ranges. |
| 5 | Three.js signature sequence | Pending. Transition from storage strip to the same selected tensor and exact row. Measure the flat and 3D views on physical devices. |
| 6 | Recorded prompt comparison | Pending. Pin checkpoint and tokenizer revisions and verify both traces. |
| 7 | Optional live inference | Pending. Verify baseline, intervention and reset for a small supported model. |

## Checkpoint routine

1. Start from the latest pushed commit and inspect the working tree for uncommitted changes.
2. Finish one vertical slice and run the relevant checks. Record the command, outcome and any gaps here.
3. Commit the code and this status together. Push and verify the branch contains the commit before moving to the next slice.
4. If work stops mid-slice, record the exact next step and save the work on a named branch with its current verification status.

## Verification

Run `node --test model-atlas/src/safetensors.test.ts` from the repository root with Node 24. The 30 GB fixture is synthetic. It proves read boundaries without measuring filesystem speed. Known types have shape-to-byte checks. Unknown types can be listed with their byte ranges. Value decoding is a separate milestone.

Resume with the flat browser view and worker for local imports.
