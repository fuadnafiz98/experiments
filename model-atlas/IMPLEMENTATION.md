# Model Atlas implementation

[Graphics review and next visual direction](GRAPHICS-REVIEW.md) · [Agent assignments and acceptance criteria](GRAPHICS-GATES.md)

Use this page to resume work from GitHub after a session ends. The product and visual direction are in [README.md](README.md) and [CINEMATIC.md](CINEMATIC.md).

| Order | Milestone | Status and acceptance |
| --- | --- | --- |
| 1 | Single-file inventory | Implemented and tested. A synthetic 30 GB file records only prefix and header reads. Malformed input reports an error. |
| 2 | Flat browser map | Implemented. Import with a file picker or drop one file. Select segments or search and page through tensor names. |
| 3 | Sharded models | Pending. Reconcile index entries and surface missing shards and partial totals. |
| 4 | Exact row and tiled heatmap | Pending. Check F32, F16 and BF16 decoding against reference data. Read only requested ranges. |
| 5 | Three.js architecture and signature sequence | Architecture prototype implemented for GPT-2. Orbit, open a block, inspect sublayer weights and play an illustrative signal. The storage strip → matrix → exact row transition and physical device measurements are pending. |
| 6 | Recorded prompt comparison | Pending. Pin checkpoint and tokenizer revisions and verify both traces. |
| 7 | Optional live inference | Pending. Verify baseline, intervention and reset for a small supported model. |

## Checkpoint routine

1. Start from the latest pushed commit and inspect the working tree for uncommitted changes.
2. Finish one vertical slice and run the relevant checks. Record the command, outcome and any gaps here.
3. Commit the code and this status together. Push and verify the branch contains the commit before moving to the next slice.
4. If work stops mid-slice, record the exact next step and save the work on a named branch with its current verification status.

## Verification

Run `node --test model-atlas/src/safetensors.test.ts` from the repository root with Node 24. The 30 GB fixture is synthetic. It proves read boundaries without measuring filesystem speed. Known types have shape-to-byte checks. Unknown types can be listed with their byte ranges. Value decoding is a separate milestone.

## Browser prototype checkpoint

- Current entry point is `model-atlas/src/main.tsx`. `inspect.worker.ts` reads local metadata. `TransformerScene.tsx` contains the lazy-loaded WebGL scene. The app uses the existing vendored Nafiz Design System through a local package dependency.
- Browser checks exercised the GPT-2 example, the rendered storage strip, block separation, Attention selection, signal playback, search, pagination, a valid local checkpoint, an invalid drop, reset, the 390 px layout and the flat fallback with WebGL disabled. Chromium ran headless with software WebGL. Use physical devices for performance figures.
- The prototype exceeds the initial 250 KiB transfer target when the design-system fonts load cold. Record a trace on hardware and measure font, JavaScript and renderer transfer separately before setting a release budget.
- The 3D scene is a schematic of GPT-2. The header verifies stored tensor metadata. Actual embedding values and activations require the next phases.

## Resume here

Start with package A in [the graphics delivery checklist](GRAPHICS-GATES.md). Fix selection drift and keep a viewport available after local import. The first visual milestone follows the six-tensor fixture from its storage ruler to an exact F32 cell. Build the camera studies and bounded value reader alongside that work. The linked review supersedes the earlier order for the next milestone. All new graphics gates are pending.
