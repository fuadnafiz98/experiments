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

Run `node --test model-atlas/src/safetensors.test.ts` from the repository root with Node 24. The 30 GB fixture is synthetic. It proves read boundaries without measuring filesystem speed. Known types have shape-to-byte checks. Unknown types can be listed with their byte ranges. Matrix tiles support the three floating-point formats listed below.

## Browser prototype checkpoint

- Current entry point is `model-atlas/src/main.tsx`. `inspect.worker.ts` reads local metadata. `TransformerScene.tsx` contains the lazy-loaded WebGL scene. The app uses the existing vendored Nafiz Design System through a local package dependency.
- Browser checks exercised the GPT-2 example, the rendered storage strip, block separation, Attention selection, signal playback, search, pagination, a valid local checkpoint, an invalid drop, reset, the 390 px layout and the flat fallback with WebGL disabled. Chromium ran headless with software WebGL. Use physical devices for performance figures.
- The prototype exceeds the initial 250 KiB transfer target when the design-system fonts load cold. Record a trace on hardware and measure font, JavaScript and renderer transfer separately before setting a release budget.
- The 3D scene is a schematic of GPT-2. The header verifies stored tensor metadata. Actual embedding values and activations require the next phases.

## Storage and matrix checkpoint

- Package A now uses a shared tensor or block selection. Advancing a block preserves the selected operation when its canonical matrix exists. Choosing an inventory row updates the GPT-2 scene.
- Local imports open a CSS perspective assembly of up to six byte ranges. The exact byte ruler remains visible while the selected matrix opens. The assembly and matrix use separate surfaces with a reversible view toggle. The continuous extraction and row ribbon still need implementation.
- Package C can read bounded 32 × 32 F32, F16 and BF16 windows in the worker. Requests keep only the latest pending window. New sources replace the worker and remount the stage. Failed header reads preserve the previous source.
- Verified build, typecheck and unit tests. Chromium exercised block navigation, selection from search, import, row 3 column 5 at file offset 1204, last cell at 1852, Escape, invalid-file recovery, reduced motion at 390 px and operation with WebGL disabled.
- [Storage capture](../docs/screenshots/model-atlas-storage.png) · [Exact cell capture](../docs/screenshots/model-atlas-exact-cell.png)

## Three.js storage scene

- The local checkpoint opens on a WebGL byte deck. Each solid occupies the width of its actual byte range. The floor retains the footprint while the selected mesh rises and rotates toward the camera. The same mesh returns to the deck.
- The active face uses a texture generated from the worker's exact value tile. Raycasting translates click coordinates to a zero-based row and column. The existing text inputs and flat matrix remain available for keyboard navigation and browsers without WebGL.
- The device pixel ratio is capped. Rendering stops between interactions, and source changes dispose GPU resources. Reduced motion skips the camera move. The opening scene and exact cell are documented in the linked browser captures.
- Verified typecheck, unit tests, production build and Chromium with WebGL enabled and disabled. Physical-device performance and first-time viewer review are pending.

## Interactive attention lesson

The default screen now follows one token through scores, causal masking and the weighted sum. Stable token positions, distinct colors for the query and the output, and a visible change in link weight carry the explanation. The approach draws on the published frames from [Attention in transformers](https://www.3blue1brown.com/lessons/attention) and [Transformers and GPT](https://www.3blue1brown.com/lessons/gpt). All graphics and toy vectors are original to Model Atlas.

Chromium verified the score view, an 81.3% attention weight for the strongest key in the default example, a zero weight for the masked position, the output [0.77, −0.19], and 100% weight on the first token when selected. The checkpoint explorer still supports import and exact cell inspection. [Scores capture](../docs/screenshots/model-atlas-attention.png) · [Weighted sum capture](../docs/screenshots/model-atlas-attention-mix.png)

## Resume here

Prototype the detached row and match the animated surface to its source footprint during the full camera move. Capture the midpoint and compare it with the graphics acceptance gates. The built-in GPT-2 architecture still uses its separate prototype renderer.
