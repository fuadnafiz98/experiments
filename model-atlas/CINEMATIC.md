# Model Atlas · Cinematic graphics for the browser

[Project overview and GPT-2 experiment](README.md) · [Watch the proposed sequence](#one-continuous-shot) · [Study the references](#reference-room) · [Build the renderer](#rendering-architecture) · [Measure it](#performance-contract)

Design proposal. The timings are choreography and the budgets are acceptance targets. No renderer has been benchmarked.

## The shot people should remember

A thin strip spans the screen. It represents every byte in the checkpoint. Select the widest segment. Its ends stay pinned to the strip as the surface folds toward you, revealing a table of 50,257 rows. Choose a token. One row lifts out of the table like a ribbon of film. Magnify it until you can read one of its 768 numbers.

The camera pulls back. That same ribbon enters the first transformer block. For the first time, the viewer can connect **a piece of a file on disk** to **a piece of a word in a sentence**.

That is the signature interaction. Build it before spending time on particles. It teaches something that a static architecture diagram struggles to show.

## One continuous shot

Use the GPT-2 example from the [file experiment](README.md). Open instantly on a still, interactive composition. Offer **Follow a token**, **Explore a file** and a keyboard-accessible table. Start directed motion only when requested. Each beat ends in a useful state where the visitor can stay indefinitely.

| Tour time | Direction | What the viewer learns | Required evidence |
| --- | --- | --- | --- |
| 0–3 s | Frame the storage strip edge to edge. Dim the surrounding segments while the largest one stays bright. | One table occupies 28.17% of the tensor payload. | Header ranges |
| 3–7 s | Pivot the selected rectangle around its lower edge. Reveal ticks first, then row groups. Leave a miniature strip anchored below. | An embedding table has one row per vocabulary entry. | Shape and verified architecture |
| 7–12 s | Select a piece of the displayed sentence. A locator moves to its row. Expand that row into a 32 × 24 contact sheet. | 768 values make one token embedding. The wrapping is a display choice. | Matching tokenizer and actual row bytes |
| 12–17 s | Tilt to a shallow three-quarter view. The table recedes. A second ribbon joins the first at a clearly marked addition. | GPT-2 adds position information before its first block. | Verified GPT-2 computation or labeled schematic |
| 17–23 s | Open one block like an exploded technical drawing. Hold the selected token fixed as other positions fan out. | One attention head mixes information from available positions. | Recorded attention row for the selected head and query |
| 23–28 s | Collapse the remaining blocks into a depth scale. Bring the output distribution into the same plane as the prompt. | The model assigns probabilities to possible next tokens. | Final logits from the same run |
| 28–32 s | Hold the camera still. Change one word and slide the second distribution into alignment. | A different context changes the prediction. | A second recorded run with the edit identified |

The times are chapter markers. Manual mode waits for input. A user can pause, reverse, skip or jump directly to a chapter. Captions describe the current operation even when the audio is off. Tour time is illustrative and conveys no inference latency.

**The first public demo needs no model download.** Prepare a versioned, compact example offline with a pinned checkpoint and tokenizer, two short prompts, selected rows, a few attention slices and final probabilities. Publish only material permitted by the relevant licenses. Include a manifest with hashes, source revision, preprocessing, tensor names, axis order, numeric precision and capture method. Check that the selected embedding matches the actual lookup for that token. Keep the example isolated from local files. When a visitor drops another model, clear the example trace immediately.

### Three compositions

**Overview.** Place the model on the left two-thirds at desktop widths. Keep the right third quiet for one question and one answer. A narrow offset ruler remains visible below. Use an orthographic view for byte comparisons. A perspective stack can reveal depth but should never be used to judge area. Separate storage order from execution order with an explicit switch and caption.

**Inspection.** Bring the selected surface square to the camera. Hide unrelated labels. Show tensor name, shape, dtype, range and source in a stable inspector. On a phone, use the upper area for the image and a documented sheet below. Keep the selected cell clear of the sheet and the user's finger. Tap selects, a second action opens details. Provide zoom buttons and a reset action alongside pinch gestures.

**Comparison.** Lock camera, axes, bins and color scale. Place two runs side by side on wide screens or use a synchronized toggle on narrow ones. Show the union of top candidates, preserve token IDs and whitespace, and include remaining probability mass. Capture the scores of every displayed candidate in both runs. Absence from a top-k list does not mean zero. Display deltas in percentage points.

## Reference room

Study these interactions in the browser. The aim is to learn a technique from each project and produce original visuals and assets.

| Open the example | Look for | Apply to Model Atlas |
| --- | --- | --- |
| [Brendan Bycroft · LLM Visualization](https://bbycroft.net/llm) | Switch between the walkthrough and free exploration. Notice how tensors keep their spatial identity. | Give every tour stop a stable selection that survives leaving the tour. |
| [Transformer Explainer · Georgia Tech](https://poloclub.github.io/transformer-explainer/) | Follow a prompt through the pipeline and inspect predictions. | Keep tokens visible while internals change. Explain attention using one query first. |
| [BertViz](https://github.com/jessevig/bertviz) | Compare its head, model and neuron views. | Show an overview matrix before expanding a single head into links. |
| [Netron](https://netron.app/) | Inspect a model node and find its exact properties. | Make raw names, dimensions and search as easy to reach as the guided scenes. Distinguish a known graph from inferred structure. |
| [TensorFlow Embedding Projector](https://projector.tensorflow.org/) | Select points and inspect neighbors in a projection. | Consider a later vocabulary view with projection method, distance metric and distortion caveat. |
| [Distill · Feature Visualization](https://distill.pub/2017/feature-visualization/) | Read how the method changes what an image can mean. | Put the method and limitations beside every derived visual. |
| [Three.js · Instancing](https://threejs.org/examples/#webgl_instancing_performance) | Change object count and compare rendering strategies. | Reuse a single plate geometry across blocks and test draw calls. |
| [Three.js · Selective bloom](https://threejs.org/examples/#webgl_postprocessing_unreal_bloom_selective) | Observe how emissive subjects separate from the rest of the scene. | Reserve a small glow for the active path. Keep values and text outside the effect. |
| [The Boat · SBS](https://www.sbs.com.au/theboat/) | Notice how pauses, layered depth and sound establish pacing in a browser story. | Let one event finish before shifting attention. Offer a silent, motion-free path through the same material. |

For a design review, have one person try to explain a tensor after using the first two examples. Have a second person try to find a specific shape in Netron. Record the steps where each loses context. Use those observations to refine the tour and search independently.

## Effects with a job to do

Use the [Nafiz Design System](https://github.com/fuadnafiz98/nafiz-design-system) for the application around the scene. Keep existing controls, semantic tokens, Allo, Maple Mono and Nucleo exports. Resolve theme tokens to shader uniforms on theme change. Respect the repo's approval rule for missing UI patterns or new dependencies. The techniques below are proposals. No dependency is installed by this plan.

| Visual | Production technique | Lower-cost rendering |
| --- | --- | --- |
| Machined edges on stacked plates | Shared beveled geometry, analytic rim from view angle and normal, soft contact gradient. Keep most surfaces opaque with depth writes. | Flat faces and one directional light |
| Glass-like cutaway | Clip the selected shell with a plane. Draw the exposed section with a fine procedural hatch. Limit transparency to the selected edge. | Hide the shell and show a section line |
| A strip opening into a table | Interpolate four corners of a subdivided grid from stored strip coordinates to the matrix plane. Carry the tensor ID and UV coordinates throughout. | Instant switch with persistent selection |
| Fine etched grid | Derivative-based antialiasing in the fragment shader. Fade grid lines below readable spacing. | Draw only major divisions |
| Active signal | Use a shared strip mesh with an arc-length attribute. Animate a short pulse from one uniform clock. Width encodes weight only where the legend says so. | Static highlighted route with arrows |
| Attention fan | Draw the strongest eight links for one query. Show omitted mass and offer the full row. Use screen-space ribbons for consistent width. | Ranked table or heatmap |
| Soft light spill | Isolate selected emissive geometry, blur at quarter width and height, composite behind crisp annotation. | Analytic rim alone |
| Depth and scale | Fade distant context by depth and reduce detail. Keep the selected surface and quantitative scales sharp. | Orthographic layers with spacing |
| Signed weight field | Sample scalar textures through a theme-derived scale centered on zero. Add sign text and numeric readout. Mark missing data with hatching. | Canvas tiles with the same scale |

Avoid full-screen motion blur, chromatic fringe, film grain over numbers, persistent camera drift and decorative streams of random data. Test each effect with it disabled. Keep it only if the viewer can identify the selected object, its depth or the next operation more easily.

### Camera and sound direction

- Use a 30–40° vertical field of view for the stack. Fit the selected bounds to the usable viewport after subtracting the inspector. Use a fixed up vector and quaternion interpolation. Avoid roll and passing through geometry.
- Keep ordinary selections around 180–280 ms and major changes around 500–800 ms. Use a gentle acceleration and deceleration curve. During a projection change, match the apparent height at the focus plane before swapping cameras. Preserve a visible anchor across the cut.
- On pointer down, stop the director at the current pose and hand control to the user on the next frame. Resuming the tour starts at the current chapter. Never hijack page scrolling. Escape returns to the parent selection.
- Honor reduced motion before the first frame. Use cuts with a persistent locator, no pulses, and step-through captions. Offer a separate motion switch. Keep all navigation available by keyboard.
- Sound is optional and silent by default. After explicit activation, use Web Audio for a short soft click on selection and a resolved tone at the output. Stop on pause or hidden tabs. No looping ambience is required. No information depends on hearing a cue.

## Rendering architecture

**Recommended first build:** React for the existing interface, a small imperative Three.js renderer using WebGL2 for depth, Canvas 2D for the first map and fallback, and a dedicated worker for reading and decoding. Use one persistent canvas per active renderer and one animation clock. Ship a static site. No GPU server is needed to play recorded examples.

| Option | Choose it when | Decision for the first build |
| --- | --- | --- |
| [Three.js](https://threejs.org/docs/) with WebGL2 | Custom geometry, shaders, camera control and direct resource accounting matter | Preferred. Import only used modules and load effects separately. |
| [React Three Fiber](https://r3f.docs.pmnd.rs/advanced/scaling-performance) | The team wants declarative scene composition across many React contributors | Credible alternative to imperative ownership. Use demand rendering and refs for frame updates. Avoid two scene owners. |
| [Three.js WebGPU renderer](https://threejs.org/docs/#WebGPURenderer) and TSL | A measured bottleneck benefits from compute or a new material pipeline | Separate spike after baseline. Test feature availability, device limits and shader portability. Raw GLSL effects need a port. |
| [GSAP timelines](https://gsap.com/docs/v3/GSAP/Timeline/) | Designers need to coordinate many overlapping sequences | Begin with a pure chapter-time function. Add a timeline library only if choreography justifies its cost. |
| [PixiJS](https://pixijs.com/) | The product becomes predominantly a large interactive 2D diagram | Evaluate as a replacement for the 2D drawing layer if Canvas becomes a bottleneck. Avoid a second GPU context for overlays. |
| [Transformers.js](https://huggingface.co/docs/transformers.js/) | A later demo needs local inference with a supported exported model | Separate opt-in download. Check intermediate output availability. Arbitrary dropped SafeTensors files cannot automatically expose attention through this runtime. |

### Data flow

```mermaid
flowchart LR
    A[Built-in example] --> D[Validated records]
    B[Local files] --> C[Worker and bounded reads]
    C --> D
    D --> E[Selection and evidence]
    E --> F[Layout and camera]
    F --> G[Three.js scene]
    F --> H[Flat map]
    E --> I[Accessible inspector]
    J[Recorded trace] --> K{Matching revision and input?}
    K -->|Yes| E
    K -->|No| L[Explain mismatch]
```

1. **Keep identity stable.** A selection carries source ID, shard, tensor key, optional row and column. A trace selection also carries run ID, token position, layer and head. Keep raw facts immutable. A layout maps those IDs to bounds in each view. Picking changes selection once and all views consume it.
2. **Prepare the scene off the critical path.** Show the flat map and native text first. Start the 3D import after the first useful paint when permitted by the connection and user's quality preference. Precompile only the next chapter's materials where supported. Keep the map usable if compilation fails.
3. **Batch by appearance.** Use InstancedMesh for plates, shared BufferGeometry for ribbons and a small set of materials. Store start and end transforms per instance. Animate a single progress uniform. Expand only the selected block. Cull hidden groups. Use coarse bounds for picking and calculate the heatmap cell from UV coordinates. Avoid a mesh or DOM node per weight.
4. **Keep the CPU quiet.** React owns controls and chapter changes. Keep camera matrices, pointer deltas, scratch vectors and animation progress outside React state. Reuse typed arrays. Invalidate on interaction, resize, tile arrival or tour playback. Stop requesting frames when still. Pause on visibility change and reset the clock on resume.
5. **Keep labels legible.** Project only visible anchor points into a DOM overlay. Prioritize the selected object, reject overlapping labels and cap secondary labels. Keep the complete list in the searchable table. Render text after postprocessing. Use one polite announcement per settled selection.
6. **Recover cleanly.** Each new file gets a generation ID. Cancel stale reads and discard late messages. Dispose retired textures, render targets, materials, buffers and listeners. On context loss show the flat view with selection intact. Rebuild only visible resources on restoration.

### From billions of values to a few pixels

A 4,096 × 4,096 F16 matrix is 32 MiB. A 256 × 256 F16 tile is 128 KiB. Sixteen such tiles consume 2 MiB of raw samples, or 4 MiB after conversion to F32. Count worker buffers, CPU copies and GPU allocations independently.

- At overview scale, draw rectangles from metadata. No value reads. At intermediate scale, request a bounded stratified sample and label coverage. Use a fixed seed so revisiting a surface gives the same preview. A complete average requires a complete scan or a trusted precomputed summary.
- At cell scale, read exact visible row spans using the offset formula in the [file plan](README.md). A rectangular tile can be strided. Coalesce nearby reads only within a byte budget. Track bytes fetched versus displayed to catch excessive read amplification.
- Start at two in-flight jobs on mobile and four on desktop. Prioritize the selected cell, then visible tiles, then one ring of neighbors when idle. Transfer ArrayBuffers and evict least-recently-used tiles by bytes. Limit uploads per frame and defer background work while dragging.
- Use nearest sampling for exact cells. Display unloaded, NaN and infinite values distinctly. Show the raw value before color clipping. For broad views preserve min/max separately from the mean so opposite signs cannot silently cancel. Lock scales for comparisons.
- At 1,920 × 1,080, one RGBA8 target costs about 7.9 MiB. Doubling device pixel ratio in both dimensions quadruples that cost. Depth, multisampling and ping-pong buffers add more. Cap actual pixel count using the canvas bounds and device ratio. Keep DOM text at native resolution.

## Performance contract

These are starting gates for a small example and a specified test scene. Publish measured values with device, browser, viewport, build hash and fixture revision. A fast desktop average cannot stand in for phone results.

| Metric | Laptop with integrated graphics | Midrange phone |
| --- | --- | --- |
| First useful map, cold cache, 10 Mbps and 80 ms RTT | ≤ 2 s | ≤ 3 s |
| Initial compressed transfer including example overview | ≤ 250 KiB | ≤ 250 KiB |
| Additional 3D code and first chapter data | ≤ 650 KiB compressed | ≤ 650 KiB compressed, optional |
| Frame goal during orbit | 60 fps, p95 interval ≤ 20 ms | 30 fps, p95 interval ≤ 37 ms |
| Input to visible selection, p95 | ≤ 100 ms | ≤ 150 ms |
| Scene drawing pixels | ≤ 2.1 million | ≤ 0.9 million |
| Draw calls including effects | ≤ 80 | ≤ 40 |
| Decoded CPU tile cache | 64 MiB | 16 MiB |
| Estimated app-owned GPU resources | ≤ 128 MiB | ≤ 48 MiB |
| Idle after settling | Zero continuous frames | Zero continuous frames |

**Adapt to measured frame time.** Start conservatively. Over two consecutive two-second windows above budget, drop bloom first, then lower render scale in 15% steps, then simplify distant geometry and reduce secondary labels. Keep all data available. Restore one step only after ten seconds of sustained headroom. Ignore hidden time and loading transitions. Offer manual quality and flat mode. Respect data saver when exposed. If the floor still misses the target, suggest the flat view.

**Measure the expensive parts separately.** Use performance marks for header ready, map visible, first 3D frame, first selected value and chapter change. Record frame intervals with requestAnimationFrame, draw calls via renderer.info across all passes and GPU time via disjoint timer queries when available. Discard invalid samples. Use DevTools and [Spector.js](https://spector.babylonjs.com/) to inspect overdraw, allocations and duplicate passes. Browser memory APIs are incomplete. Track allocation estimates alongside observed process memory.

## Browser delivery and verification

- Deploy the static build over HTTPS on a CDN with compressed, content-hashed chunks and short-lived HTML. Keep routes under the configured base path. Use fragment links such as `#/demo/gpt2/embedding` for curated chapters. Opening a link should work on a fresh browser without a login, extension or Python installation.
- Local import uses the browser File API. No upload or analytics containing names, prompts or values. Do not put local file details in a URL. Cache only public versioned examples. Verify offline local exploration after loading the required app modules. Make live inference an explicit separate action.
- Test current Chromium and Firefox on an integrated-GPU laptop, Safari on macOS and iPhone, and Chrome on a physical Android phone. Include disabled WebGL, failed chunk fetch, lost context, reduced motion, keyboard navigation, 200% zoom, rotation and a backgrounded tab.
- Run a fixed replay five times from cold cache and five warm. Orbit for 20 seconds, open the largest matrix, scrub across ten rows, switch chapters, compare prompts and return. Report median startup, worst startup, p95 frame interval, long tasks and cache high-water marks. Repeat import and disposal 20 times and investigate retained resources that grow each cycle.
- Test a synthetic 30 GB byte source with a real-sized header and instrument every read. Assert zero payload bytes before opening a value view. Separately test a real local checkpoint on a permitted device. A synthetic source cannot prove filesystem latency or mobile file-picker behavior.
- Freeze the clock for screenshot tests at each chapter and halfway through each major transition. Compare the selected ID, numeric readout and evidence label against fixtures before checking pixels. Verify that disabling all effects preserves the same answer.

## Build sequence and release decisions

| Milestone | Deliverable | Gate |
| --- | --- | --- |
| 1 · Storyboard | Three still compositions using real GPT-2 metadata, plus the flat map | A newcomer can explain why the largest rectangle is large. |
| 2 · Signature shot | Storage strip → embedding table → exact token row, reversible and interruptible | The row agrees with the reference lookup. The entire interaction works by keyboard. |
| 3 · Depth | Instanced stack, block cutaway and camera transitions | Profile before adding bloom. Keep the flat path if the device misses budget. |
| 4 · Replay | Two verified short traces with attention and output comparison | Users can distinguish stored, measured and illustrated information. |
| 5 · Polish | Adaptive effects, optional sound, responsive layout and recovery | Meet the browser matrix and performance gates. Capture actual screenshots for the repository. |
| 6 · Later research | WebGPU timing study, optional local inference, projections and interventions | Ship each only after measuring its benefit and disclosing model coverage. |

**First release boundary.** A visitor opens a link, follows one token, sees the exact numbers behind it, compares two recorded predictions and can then inspect their own compatible local checkpoint. The tour remains useful if 3D never starts. The strongest test is whether a first-time visitor can point to a stored weight and a computed activation and explain why they are different.
