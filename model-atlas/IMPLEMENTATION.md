# Model Atlas implementation

[Graphics review and next visual direction](GRAPHICS-REVIEW.md) · [Agent assignments and acceptance criteria](GRAPHICS-GATES.md)

Use this page to resume work from GitHub after a session ends. The product and visual direction are in [README.md](README.md) and [CINEMATIC.md](CINEMATIC.md).

## Guided inspection

The default route and #studio use Studio.tsx and fibers.ts via the bounded tile reader in ThreeGallery.tsx. Verify that column 350 of embedding row 5 stays selected through all three shapes. With reduced motion enabled, transitions should snap and rotation should start paused. Check the eight-column tiny fixture and phone layout. Remaining work includes tile paging in Studio and GPU frame-time profiling on mobile hardware.

The #gallery route opens the original ThreeGallery.tsx layouts. Guide.tsx is at #guide. Verify the four layouts, selecting wte.weight in Table, switching to Waves and back, and local file loading. CSS3D uses OrbitControls and DOM picking. Waves uses a custom WebGL 2 shader and a bounded worker tile. It uses GPT-2-specific role labels only for the bundled checkpoint. Verify all five classes total 548,090,880 payload bytes. The fixed attention masks occupy 50,331,648 bytes. The sample query projection uses the GPT-2 Conv1D storage orientation [input, output]. For row 3, column 4, expect 0.24987126886844635 at file offset 270724067. The exercise displays one product, not the complete query. Other views are available via #architecture, #weights and #resonance.

## Row comparison

Resonance.tsx uses the existing single-row decoder. Issue worker requests sequentially because the worker coalesces pending requests. Verify embedding rows 0 and 1 score 0.44662, self-comparison scores 1, muting changes the score, and reset restores it. Check the attention matrix second window and a local tiny checkpoint.

## Current priority — stored weights

Architecture.tsx renders the opening stack from the same name groups as ModelInternals.tsx. The canvas projects plates in depth order and uses the visible face paths for picking. The selected tensor group can be split into individual tensors. The weight explorer is available for groups with readable samples.

WeightTerrain.tsx projects up to 9,216 weights with a Three.js orthographic camera and draws the depth-ordered strips on a canvas. Pointer selection uses the projected point coordinates. The worker bounds this view to 12 rows by 768 columns. The alternate radial view uses a sample of up to 12 rows and 32 columns. Each ring encodes one row and each sector one column. MatrixSchematic.ts shares the same geometry for rendering and pointer selection. The row animates into a flat grid on selection, with a direct switch for reduced motion. The readout and byte controls are standard HTML elements. Matrix selection in Playground.tsx requests a bounded tile. Opening a row requests one window of up to 768 values. Local data uses the worker. The two samples share the tile decoder. Bit changes are an XOR mask on one selected value, discarded on navigation.

The [pinned GPT-2 checkpoint](https://huggingface.co/openai-community/gpt2/blob/607a30d783dfa663caf39e06633721c8d4cfcd7e/model.safetensors) supplied bytes 287223763–287260626 inclusive. Decode 12 rows of 768 little-endian F32s. Row 0 matches `gpt2-row-sample.json`. The complete 12 rows are in embedding.bin. attention.bin contains bytes 270696403–270806994 inclusive from h.0.attn.c_attn.weight, 12 rows of 2,304 F32s.

Next add a pinned reference row for comparisons on a shared scale. Test nonfinite values, partial windows, and rapid matrix switching.

## Milestones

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

## Model internals is the opening view

The default screen now shows a light isometric assembly and linked inspector. A group can be selected in the drawing, byte share strip or list. The drawing is schematic. The strip encodes bytes and the inspector uses the checkpoint's exact tensor descriptors. Imported architectures use name-based groups and keep the local Three.js exact-value viewer.

The opening sample stores all 768 F32 values of GPT-2's embedding row zero. The public [checkpoint revision](https://huggingface.co/openai-community/gpt2/blob/607a30d783dfa663caf39e06633721c8d4cfcd7e/model.safetensors) returned HTTP 206 for bytes 287223763–287226834 inclusive. The header from that revision was checked against the bundled inventory. [Overview capture](../docs/screenshots/model-atlas-internals.png) · [Block capture](../docs/screenshots/model-atlas-internals-block.png)

## Exploded tensor view

The opening diagram uses a Three.js orthographic camera with Canvas 2D drawing. Drag to rotate and click a tensor to select it. Opening a group separates its tensors. Sizes are compressed for legibility. The visible window follows the selected group and draws up to 16 groups and up to 24 representative tensors per group. The inventory includes all tensors. The embedding view wraps the pinned 768-value row into 32 columns.

## Resume here

Continue from the structure view. Add tensor-shape diagrams and bounded weight previews for more selected matrices. Keep semantic roles separate from names inferred on import. The compact panel and live selection take precedence over a narrated runtime tour.
