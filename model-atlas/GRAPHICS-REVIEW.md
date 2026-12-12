# Model Atlas · Graphics review and production brief

Reviewed revision `a4ae0ba` · [Delivery checklist](GRAPHICS-GATES.md) · [Earlier concept](CINEMATIC.md) · [Progress](IMPLEMENTATION.md)

**Decision:** Rebuild the first interaction around one visible transformation. A visitor opens the tiny checkpoint, sees all six tensors, pulls out the largest matrix and lands on the exact bytes for one number. The same interaction must work on an unfamiliar file. Fund the GPT-2 tour, attention animation and advanced lighting after that sequence passes review.

The current implementation proves local import, selection, orbit and fallback. Its strongest visual moment occurs when a white layer separates from the stack. The movement ends exactly where the explanation should begin. The viewer still has to scroll away to learn what moved.

## What shipped

| GPT-2 overview | Open block | Local checkpoint |
| --- | --- | --- |
| ![Current stack](../docs/screenshots/model-atlas-inventory.png) | ![Current attention selection](../docs/screenshots/model-atlas-block.png) | ![Current import](../docs/screenshots/model-atlas-tiny-model.png) |

[Phone capture after advancing a block](../docs/screenshots/model-atlas-review-phone.png) · [Scene source at review](https://github.com/fuadnafiz98/experiments/blob/a4ae0ba/model-atlas/src/TransformerScene.tsx) · [Application source at review](https://github.com/fuadnafiz98/experiments/blob/a4ae0ba/model-atlas/src/main.tsx)

### Findings in priority order

| Priority | Observed behavior and cause | Cost to the viewer | Required change |
| --- | --- | --- | --- |
| P0 | Importing the fixture unmounts the entire scene. The example flag gates the canvas in main.tsx around line 167. | The visual experience disappears at the promised moment of discovery. | Mount one viewport for every source. Give arbitrary files a storage layout and verified architectures a second layout. |
| P0 | Open first block → Attention → Next block leaves the inspector on h.0.attn.c_attn.weight while the stage says Block 2. Selecting a table row also bypasses scene state. | Two parts of the screen disagree about the same weight. | One selection owner. Preserve the role across blocks when available. Otherwise clear the tensor and show block details. Test both directions. |
| P0 | The twelve groups in TransformerScene.tsx lines 61–69 repeat three hard-coded boxes. The two terminal slabs have no visible identities. | A viewer could mistake the object for a stack of storage drives. Widths suggest quantities that the renderer never read. | Derive the storage layout from real byte spans. Give attention, expansion, projection and residual addition different silhouettes with labeled units. |
| P1 | At 1440 × 900 the stage begins 180 px down and measures 1088 × 592. The physical object occupies a narrow central column. At 390 × 844 the stage starts at y=236, and the subject competes with text and two lines of buttons. | The opening frame spends most of its space on margins and controls. The inspector falls below the subject. | Make the stage the primary workspace. Fit the subject to the unobstructed area after measuring the header and inspector. Compose a portrait camera separately. |
| P1 | The illuminated sheet moves sideways while the orbit pivot stays at the origin. Adjacent plates hide most of the selected face. The eleven zigzag tracks are identical for different tensors. | The viewer cannot tell what became selectable or why the pattern changed. | Transport the camera target with the selection. Reveal the real dimensions, an address ruler and a data-bearing face. |
| P1 | The 3.8 s signal travels along a straight external rail. Playback closes the block. Reduced motion hides the traveling mark and retains the timer. | The passage of time supplies little evidence of computation. | Use discrete, seekable operations with visible input and output states. Preserve the selected block. Reduced motion advances immediately by step. |
| P1 | The overlay, storage strip and inventory have independent focus. The strip drops spans under a pixel and widens a tiny selection. | Small tensors are hard to find and the apparent width can mislead. | Aggregate tiny neighbors into a labeled bin. Draw a locator above the true span. Clicking the bin zooms to its range. |
| P2 | Flat ambient illumination and bright outlines give nearly every edge the same importance. A stationary CSS dot pattern competes with geometry during orbit. | The hierarchy disappears in a thumbnail. | Separate focal face, context and silhouette by luminance. Put reference geometry on a world-space plane and fade it near the horizon. |

### Cost of the current frame

A fresh Chromium run with SwiftShader intercepted WebGL2 drawArrays, drawElements and both instanced variants, resetting the counter on clear. After a 1.2 s settle, the final overview frame issued **104 draws**. Opening block 1 issued **105**, as did Attention and the 390 px viewport. These measurements cover the current single-clear scene. Use whole-frame counters across all passes for the replacement. Software rendering supplies a submission count. Measure frame rate separately on hardware.

The arithmetic explains the result. Twelve blocks × three slabs plus two terminals and fourteen terminal tracks give 52 solids. Each solid also submits an edge object. Sharing BoxGeometry saves buffers while leaving all those submissions intact. The open view adds a trace. Instance the bodies and generate face boundaries in the material. Reserve actual line geometry for selected features and links.

The reviewed build reported 92.22 kB gzip for the main JS, 32.71 kB for CSS and 140.31 kB for the scene chunk. The Allo variable font alone is 291.46 kB on disk. The initial example mounts the lazy scene immediately. Measure the cold network waterfall, including fonts. Treat the earlier 250 KiB target as open. Keep the existing theme and seek a shared font delivery solution if the measured cost warrants it.

**Preserve** the bounded reader, worker cancellation, exact raw names, keyboard inventory, file locality, demand rendering, disposal and flat fallback. These are sound foundations for the next implementation.

## Art direction · an exploded scientific instrument

The first still should let someone describe the model with the title hidden. Give the eye one large, legible object, a smaller shape that explains the operation, and one fixed reference for scale. Aim for the clarity of a macro photograph of a cutaway instrument. Use the existing neutral theme. Create drama with depth, light, density, occlusion and changing scale.

**Hero composition.** A continuous ruler across the lower plane locates the file. Six thin, precisely separated surfaces rise from it. The largest surface lifts at a shallow angle, catching a broad reflection. Its near edge resolves into eight columns. Three groups of eight rows become visible when the viewer asks to inspect the 24 × 8 tensor. On unrecognized files those groups are merely ruler divisions. The other five surfaces remain recognizable below. The source span and its lifted surface share one alignment mark.

**Lighting.** Use a wide soft key reflected across the leading bevel, a narrower grazing light from behind and a restrained ambient floor. Shape reflections with a small procedurally generated studio environment and PMREM, generated once and disposed on source teardown if owned by the scene. Simulate contact at short separations with an analytic falloff along neighboring planes. Keep the readout surface unlit and apply a calibrated lookup texture for values. Test the same object at 0°, 35° and 75° elevation. A highlight must never become a fake data hotspot.

**Material vocabulary.** Context surfaces are matte with quiet edges. The selected edge carries a fine paired line. Sampled tiles use sparse stippling and a coverage label. Unread regions use a distinct diagonal hatch. Exact values use solid cells, with an explicit sign symbol at high zoom. Keep physical depth independent of numeric magnitude until the user asks for relief. In that mode draw a zero plane and show the scale.

**Motion.** Move one dominant thing at a time. Establish a locked point before a camera move. During extraction the surface moves first, then the lens follows and settles square to the face. The user's pointer always wins. No perpetual orbit. All directed moves reverse continuously and remain readable when paused halfway.

### The first deliverable, shot by shot

Use the committed [tiny fixture](fixtures/README.md). These are times for the review recording. In exploration mode, each shot holds until input. The first frame is fully composed before motion begins.

| Time | Picture and action | Implementation detail | Proof in the frame |
| --- | --- | --- | --- |
| 0–2 s | Open the file. Hold a low oblique view across six planes. The nearest edge carries the byte ruler. | Compute the six intervals in file order. Project a quiet locator from the longest span to its face. | Six tensors, 2,592 payload bytes and a visually dominant 768-byte range. |
| 2–4 s | Tap the widest range. Its corners detach from the ruler while a thin footprint stays behind. The other surfaces yield space. | Use a parameterized mesh with stable UVs. Interpolate from the extruded byte strip to a square-cell 8-wide × 24-high grid. Use a short camera dolly with a fixed screen anchor. | The same raw name and 512–1,280 payload interval survive the move. End is exclusive. |
| 4–6 s | A sweep reveals the grid in bands as exact bytes arrive. Pause on one row. | Drive reveal by worker completion. A single read can populate this entire tiny matrix. Avoid a fictional progress animation. | Exactly 192 cells, a scale, coordinate orientation and a clear loaded state. |
| 6–9 s | Pull row 3 toward the camera. Its eight values become a detached ribbon. Select column 5. | Keep an outline on the original row. Reproject the selected cell into a flat inspector. Use zero-based indices throughout. | The float occupies file bytes [1204, 1208). Show the decoded value and the four bytes in file order. |
| 9–12 s | Reverse to the original footprint. Pick the smaller projection matrix. | Replay the same interpolation backward and resolve a new selection ID. | The face changes to 8 × 8 and 256 bytes. The old label and pending reads disappear. |

**Address check.** The fixture header including length prefix is 576 bytes. The second tensor starts 512 bytes into the payload. Add four times (3 × 8 + 5) to get 1204. Decode the fixture directly for the oracle. Never hard-code this example into the renderer.

### A second sequence for GPT-2

1. **Enter a token.** A text selection links one tokenizer ID to one row of the 50,257 × 768 table. A 32 × 24 wrap shows all 768 components and a small glyph marks the wrap direction. Present the fixed row as a stored value. A second band joins it only when verified position data exists.
2. **Open a block from inside.** The residual stream stays in place. The selected branch opens away from it. A fused projection splits into query, key and value along the verified output axis. Show one head and a head index before revealing the other eleven. Validate the GPT-2 Conv1D weight orientation against the pinned implementation.
3. **Expose the mixing step.** A single query illuminates permitted positions. The causal triangle becomes a fan of weighted links. Preserve position order. Let the viewer flatten the fan into its exact attention row. Show skipped probability mass. Mark a trace with prompt, revision, layer, head and query.
4. **Reveal expansion and compression.** A 768-component band widens into 3,072 channels, passes through the nonlinear stage and returns to 768 before residual addition. A fixed ruler makes the 4× ratio readable. Distinguish operation dimensions from measured activations.
5. **Compare two continuations.** Hold the camera still while one word changes. Align top candidates by token ID. Include whitespace, remaining mass and percentage-point deltas. Replay the two runs with identical scales. Show a causal claim only for a controlled intervention with a baseline and repeatable reset.

## Graphics experiments worth prototyping

Build each experiment behind a development switch. Give the reviewer the same camera pose with the effect on and off. Keep the effect when it improves a specific observation at the target cost.

| Experiment | Rendering recipe | What earns a place in the product |
| --- | --- | --- |
| Matrix terrain | Displace a tessellated plane from a scalar texture around a marked zero plane. Preserve extrema and mean in separate downsampled channels. | A viewer can find an outlier, flatten the plane and recover its exact coordinate. Remove displacement at unreadable zoom levels. |
| Interactive section plane | Slide a local clipping plane across a block. Render a hatched cross-section using geometry intersections for simple boxes or a stencil cap for closed meshes. | A hidden branch becomes reachable with one drag. Clipping also constrains picking. |
| Residual bypass | Route two camera-facing strips around the operation. Mark the summation junction and align corresponding vector indices on hover. | A novice can follow what travels around the branch and identify where it rejoins. |
| Attention loom | Draw a small number of instanced curves with arc-length UVs. Let the fan flatten into the causal matrix. Highlight the same source position in both views. | The strongest source and total displayed mass agree in both views. Keep a complete row one action away. |
| Weight difference lens | Compare compatible tensors using a draggable lens that samples aligned tiles from two revisions. A fixed diverging scale and numeric delta travel with the lens. | Zero difference is visually neutral for an identical file. Disable comparison when shape, role or alignment is uncertain. |
| Semantic zoom into a vocabulary | Precompute a projection for a licensed demo. Use a point sprite atlas and density bins at distance. Resolve exact nearest neighbors from original vectors for a small subset. | Neighbors remain inspectable with the projection method and distortion caveat visible. Avoid semantic names invented from shape. |
| Sparse expert routing | For a supported mixture-of-experts trace, focus on one token. Light only selected experts and show gate weights with an alternate sorted list. | The highlighted expert IDs and weights match the recorded router output. Hide the view when routing data is absent. |
| Selective light spill | Render only the selected contour to a small mask, blur at quarter width and height, composite behind text and data. | The active route reads at thumbnail size. Reject halos that bridge adjacent cells or wash out the legend. |
| Local volumetric depth | Use a bounded view-space depth fade or a few analytic light shafts restricted to the cutaway. Composite before quantitative faces. | Layer order becomes easier to judge when orbiting. Remove the effect if it obscures the selected surface or creates sustained idle work. |

### Techniques and reference studies

| Study | Borrow the technique | Prototype decision |
| --- | --- | --- |
| [LLM Visualization](https://bbycroft.net/llm) and [Transformer Explainer](https://poloclub.github.io/transformer-explainer/) | Hold one token across changes of scale. Connect algebra to geometry. | Record whether a reviewer can follow one entity through three representations. |
| [Transformer Circuits](https://transformer-circuits.pub/) and [BertViz](https://github.com/jessevig/bertviz) | Explain the exact evidence underlying a head or feature view. | Require a trace inspector before visualizing an inferred network of concepts. |
| [Three.js instancing](https://threejs.org/examples/#webgl_instancing_performance) and [clipping stencil](https://threejs.org/examples/#webgl_clipping_stencil) | Batch repeated objects and study the extra passes needed for section caps. | Use the existing renderer first. Compare actual GPU captures for both paths. |
| [Three.js selective bloom](https://threejs.org/examples/#webgl_postprocessing_unreal_bloom_selective) and [pmndrs postprocessing](https://github.com/pmndrs/postprocessing) | Isolate emissive content and count intermediate targets. | Start with one contour shader. Consider a composer if multiple measured effects can share passes. |
| [deck.gl performance guide](https://deck.gl/docs/developer-guide/performance) | Stream typed arrays, avoid rebuilding unchanged attributes, pick only visible objects. | Apply these patterns to Three.js. Consider deck.gl for a dedicated multi-million-point projection after profiling. |
| [Three.js shading language](https://github.com/mrdoob/three.js/wiki/Three.js-Shading-Language) and [WebGPU](https://developer.mozilla.org/en-US/docs/Web/API/WebGPU_API) | Compare compute reductions and GPU-resident tiles on supported devices. | Spike identical 4,096² inputs. Include transfer and readback. Advance if end-to-end p95 improves at least 25% with matching values and fallback. |
| [React Three Fiber performance](https://r3f.docs.pmnd.rs/advanced/scaling-performance) and [GSAP timelines](https://gsap.com/docs/v3/GSAP/Timeline/) | Study invalidation and reversible choreography. | Keep one renderer owner and a single time source. Add a library only for a demonstrated editing or lifecycle need. |
| [Blender geometry nodes](https://docs.blender.org/manual/en/latest/modeling/geometry_nodes/) and [glTF Transform](https://gltf-transform.dev/) | Explore bevel profiles and lighting in offline look development. | Use an offline render as a labeled target. Reproduce the look in a real browser capture before acceptance. Keep data-driven geometry procedural. |

Follow [repository interface rules](../AGENTS.md). Use the existing design system and obtain approval for any missing UI pattern or new library as required. The above studies authorize no dependency changes. The first sequence is achievable with the installed Three.js, native browser APIs and existing controls.
