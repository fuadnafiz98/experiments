# Model Atlas

[Graphics review and next visual direction](GRAPHICS-REVIEW.md) · [Agent assignments and acceptance criteria](GRAPHICS-GATES.md)

## Weight Studio

The opening scene (`#studio`) draws one Three.js strand per column in a selected row. Choose **Iris**, **Dunes** or **Coil** to morph the same weights between three coordinate systems. Drag to orbit and scroll to zoom. Pick a column with the second slider to isolate it and read the value and raw bytes. Move the slider fully left to show all strands. Row and column indices start at zero.

The sample starts at the top left of the matrix and covers up to 12 rows and 768 columns. Iris adds radial reach and Coil adds radius proportional to `sqrt(abs(weight) / peakMagnitude)`. Dunes adds signed vertical displacement relative to the same peak. Negative values have lower base brightness. Nonfinite values use zero displacement. Curvature, motion, and palette are artistic choices. Use **Inspect matrix** for exact comparisons. WebGL 2 is required for Studio. **Gallery** retains the previous CSS3D views.

## Three.js gallery

The gallery at `#gallery` uses [Three.js r187](https://github.com/mrdoob/three.js/tree/r187/examples). Drag to orbit, scroll or pinch to zoom, and select a tensor for its original name, shape, format and byte count. Use **Guide** to open the existing learning and inspection pages. Local files with supported matrices use the same gallery.

- [CSS3D periodic table](https://github.com/mrdoob/three.js/blob/r187/examples/css3d_periodictable.html) supplies the CSS3D object and sphere, helix, table and grid layout techniques. Tiles represent stored arrays. Positions are illustrative. Files larger than 180 tensors are paged in batches.
- [Point waves](https://github.com/mrdoob/three.js/blob/r187/examples/webgl_points_waves.html) and [custom particle attributes](https://github.com/mrdoob/three.js/blob/r187/examples/webgl_buffergeometry_custom_attributes_particles.html) are combined in the WebGL 2 **Waves** scene. Select a readable matrix before opening Waves, or it uses the first available matrix. Each dot represents one element from up to 12 rows and 768 columns. Sign controls color, magnitude controls base size, and sine displacement is an animation effect. Gray marks zero or nonfinite values.

These ports use the [Three.js MIT license](public/three-license.txt). No runtime example assets or CDN downloads are required.

## Other views

The **Guide** opens with a breakdown by function. Choose Embeddings to look up a GPT-2 vocabulary entry or Attention to multiply a stored weight by a sample input. Inspect any of the 160 GPT-2 directory entries. Two sampled matrices include real bytes. Local checkpoints use name groups and show a 5 × 5 corner of supported matrices. The guide reads a bounded tile in the browser.

The **Architecture** stack groups tensors by checkpoint name. Drag to rotate and click a plate or use the arrows to select a group. **Expand stack** increases spacing. **Split tensors** gives each tensor its own plate. The stack displays 18 plates at a time, and the arrows continue through all groups. The etched pattern is decorative. Use the displayed byte counts and payload bar for storage comparisons.

**Explore weights** opens an available matrix in the selection. The demo has metadata for 160 tensors and values from two matrices. **Weight explorer** provides direct access to those matrices. **Inventory** opens the full file browser.

Drag the landscape to rotate, scroll to zoom, and click a peak to inspect its bytes. Each sample covers up to 12 rows and 768 columns. Height scales with the square root of absolute weight relative to the sample maximum. Cyan represents positive values and orange represents negative values. Rows wrap into strips of up to 128 consecutive columns. The strips show storage order, so proximity across folds has no learned meaning. **Separate rows** lifts the highlighted row above the others.

Choose **Radial map** for a smaller window of up to 32 columns. Each ring represents one sampled row, starting with the innermost ring. Columns run clockwise from the top. Hover to preview a value or click a segment to unfold its row. The outer bars show magnitude in row-major order. The side chart shows the selected row’s sampled weights. Click or drag across the grid to inspect a weight. The readout shows its value, file offset and bytes. Use the row and column fields to jump directly to a weight.

Click a bit or use **Flip sign** to edit a temporary copy. **Restore** or selecting a different weight discards the edit. The readout rounds the decimal to nine significant digits. Hover over the value for the full decimal representation.

GPT-2 includes the first 12 rows of two matrices. Open a local SafeTensors file for arbitrary rows in supported F32, F16 and BF16 matrices. The grid displays up to 768 weights at a time. Color intensity scales with the square root of magnitude relative to the original window peak.

![The selected weight and its four stored bytes](../docs/screenshots/model-atlas-bytes.png)

The inventory includes a 3D inspector. Drag to rotate. Select a tensor directly on the assembly, or choose a group from the byte share strip or list. The drawing compresses size differences to keep biases visible. The strip shows actual byte proportions. The inspector reports tensor names, shapes, types and sizes. The GPT-2 example includes all 768 embedding weights from row zero, wrapped into 32 columns.

Drop a single local SafeTensors checkpoint to inspect groups inferred from its tensor names. **Show local tensor viewer** opens the Three.js storage view and exact-value inspector for nonempty F32, F16 and BF16 matrices. Imports use a worker and stay in the browser.

## Resonance

Choose **Resonance** in the header or visit `/#resonance`. Pick two rows of a matrix. Each strand connects the same column on both sides. Mint marks matching signs, coral marks opposite signs and violet marks a zero product. Click an endpoint or a ranked product to highlight the column. The rotating curves are a visual layout. Only the endpoint radii, sign colors and reported numbers encode weights.

The score is cosine similarity within the displayed window of up to 768 columns. **Mute column** omits that pair from the dot product and both lengths. **Reset all** restores the original score. An empty or zero-length vector gives an undefined result. Selecting another row or window resets the experiment.

![Two GPT-2 embedding rows in Resonance](../docs/screenshots/model-atlas-resonance.png)

## Run locally

From the repository root with Node.js 24:

```sh
cd model-atlas
npm ci
npm run dev -- --port 3000 --strictPort
```

The Vite server prints its local URL. Run `npm test`, `npm run typecheck` and `npm run build` to verify a checkout. The build in `dist/` is a static site.

See the [implementation tracker](IMPLEMENTATION.md) for completed milestones, checks and where to resume.

**Can I drop a 30 GB file and explore it immediately?** Yes for a SafeTensors checkpoint with a reasonably sized header. We can draw a storage map before reading the numbers, then fetch patches of numbers as you zoom. Watching a model answer questions requires a compatible implementation, tokenizer and enough compute to run it. Start that experience with a small supported model.

## What did I actually download?

Imagine typing “The capital of France is”. A tokenizer splits the text into pieces and assigns each an integer. The model looks up a row of numbers for each ID. Repeated blocks mix information between positions (attention) and transform each position's features (a feed-forward network). The final position produces a score for every possible next piece. A decoding rule chooses one and the process repeats. This describes a typical decoder language model. Other families work differently.

Most of the download pays for tables of numbers used in these operations. Training adjusted many of those numbers to improve predictions. A **tensor** is an array with a shape. A matrix with 4,096 rows and 4,096 columns holds 16,777,216 entries. At two bytes per entry it takes 32 MiB. A **weight** is a learned value. An **activation** is a value computed for this input. The same weights can produce very different activations for two sentences.

| File | What it tells you |
| --- | --- |
| config.json | Settings such as block count, width and head count |
| tokenizer.json, vocabulary, merges, chat template | How messages become IDs, including special tokens |
| model.safetensors or numbered shards | Named arrays, data types, dimensions, byte ranges and the numbers themselves |
| model.safetensors.index.json | Which shard holds each named array |
| Model code and model card | How the arrays are used, license and reported training details |

A 30 GB payload could hold about 15 billion 16-bit values or 7.5 billion 32-bit values. Four-bit packing could fit up to 60 billion before overhead. Real files mix types, scales, padding and fixed buffers. Shared weights may be stored once. A download can include several alternate versions. Report disk bytes, stored elements and estimated learned parameters separately. Runtime needs additional space for intermediate results, attention caches and framework allocations. File size alone cannot predict whether it fits your GPU.

## Experiment 01 • a real checkpoint

A request for bytes 0–65,535 of [GPT-2](https://huggingface.co/openai-community/gpt2/blob/main/model.safetensors) returned enough information to map the file. Only the first 14,291 bytes were needed. The eight-byte length prefix indicated 14,283 bytes of JSON. It described 160 tensors and 548,090,880 payload bytes. These measurements describe the header observed on main, which can change. They do not verify the payload.

The most interesting click is the largest rectangle. GPT-2's token lookup table, wte.weight, holds 50,257 rows × 768 columns × 4 bytes = **154,389,504 bytes**, about 28% of the payload. Zoom to one token and the browser needs just 3,072 bytes for its row. Another surprise is h.0.attn.bias, a 1 × 1 × 1,024 × 1,024 array. GPT-2 uses a fixed causal mask to keep positions from looking ahead. Counting all entries as learned parameters would overcount.

Reproduce with curl and Python 3 in a temporary directory. The request is capped in case a server ignores ranges. This snippet is for this known file only.

```sh
curl -fsSL --range 0-65535 --max-filesize 65536 https://huggingface.co/openai-community/gpt2/resolve/main/model.safetensors -o prefix.bin
python3 - <<'PY'
import json
with open("prefix.bin", "rb") as f:
    n = int.from_bytes(f.read(8), "little")
    assert 0 < n <= 65528
    tensors = json.loads(f.read(n))
tensors.pop("__metadata__", None)
def size(item):
    start, end = item["data_offsets"]
    return end - start
total = sum(map(size, tensors.values()))
print(n + 8, "header bytes,", len(tensors), "tensors,", total, "payload bytes")
for name, item in sorted(tensors.items(), key=lambda pair: -size(pair[1]))[:8]:
    print("#" * round(80 * size(item) / total), name, item["shape"], size(item))
PY
```

## The first five minutes in the proposed app

1. **Drop a folder.** The opening scene assembles an exploded stack of translucent plates. Each plate is a block. A linked strip below shows actual file offsets. Switch between execution order and storage order and watch the same selection move. When only storage is known, open directly on the strip. A guided example works without a download.
2. **Ask where the space went.** Flatten the stack into a treemap whose area represents bytes. Select the token table. A side panel explains its dimensions and cost. Drag a precision slider from 32 to 16 bits and see the hypothetical size halve. Keep measured sizes pinned alongside estimates. This control does not convert the file or predict answer quality.
3. **Dive into a matrix.** The selected plate opens into a tiled heatmap. Zoom from sampled regions to individual cells. Hover for row, column, signed value and byte address. Show a zero-centered scale, clipping threshold, sample coverage and a histogram. Lock the scale to compare layers. Empty tiles stay visibly unloaded. A bright cell means a large value on this scale. It has no automatic semantic label.
4. **Follow a token.** Type “The cat slept on the” in a supported live example and select the last token. Scrub block by block. A ribbon follows its changing vector. Select one attention head to see links to earlier tokens with thickness proportional to measured attention. Show actual next-token probabilities at the output. Pause, step or replay a recorded trace identified by model, revision and prompt.
5. **Change one thing.** Replace “cat” with “baby” and compare top candidates side by side. Then keep the prompt fixed and temporarily zero one head's output before the output projection. Highlight changes in next-token probability in percentage points. Restore baseline with one click. No checkpoint writes. A small effect on one prompt says little about the head's general importance. Attention alone cannot explain a decision.

Keep camera movement tied to selection. Use depth to separate blocks, outlines for selection and motion only for measured events or clearly labeled diagrams. Offer a flat keyboard-navigable table, reduced motion and text equivalents. Label evidence as **read from file**, **inferred**, **sampled**, **simulated** or **measured during a run**.

## How to build it

### 1. Make the file map trustworthy

Use TypeScript and a Web Worker. Wrap local File.slice in a byte source with size, read(start, endExclusive) and cancellation. Read the little-endian length as BigInt. Check file bounds and a header budget before parsing. Validate shapes, data types, offsets relative to the payload, expected byte lengths for known encodings, overlaps and gaps. Handle scalars and empty tensors. Reject duplicate keys and unsafe integers. Never execute repository code or deserialize pickle in the browser.

Build one record per tensor with source file, raw name, shape, dtype, range and optional role with evidence. Join shards using the index. Show missing or duplicate entries and mark totals partial. Let users choose between alternative checkpoints. Keep local files local, including prompts and filenames. No analytics or automatic remote lookup.

| Input | Useful view | Limit |
| --- | --- | --- |
| Single or sharded SafeTensors | Inventory and byte map | Names alone may be ambiguous |
| GPT-2 with matching config | Embeddings, blocks, attention and feed-forward map | Handle fused query/key/value matrices and shared output weights |
| Unknown architecture, vision or diffusion model in SafeTensors | Raw tensor browser and name groups | No guessed execution paths |
| Adapter only | Adapter inventory and declared base reference | Missing base weights cannot be reconstructed |
| GGUF or packed weights | Later format-specific reader | Block scales and packing require separate decoding |
| Pickle-based .bin or unsupported files | Explain format and point to a SafeTensors variant | No in-app execution |

For Hub URLs later, pin a commit, check CORS and HTTP 206 with matching Content-Range, cancel unexpected full responses and offer local import. Defer private and gated access until credentials can be handled safely.

### 2. Render progressively

Follow the repository's Nafiz Design System instructions for the interface. Start with a Canvas 2D treemap and linked table. Prototype the exploded view with instanced WebGL2 geometry after selection works. Use one object per visible group. Keep a single selection state across views. Fade between levels of detail. Preserve breadcrumbs and a reset camera action.

Decode F32, F16 and BF16 tiles in the worker. For a contiguous matrix the address is payloadStart + tensorStart + (row × columns + column) × bytesPerValue. Read adjacent rows in bounded batches. Transfer buffers to the renderer. Evict old tiles under a 64 MiB cache budget. Cancel stale reads on zoom. Use deterministic stratified samples for overviews, with exact values on close inspection. A full min/max scan must be opt-in with progress.

### 3. Add optional execution

Begin with a recorded trace from a small pinned GPT-2 family model. Then add a local Python process using PyTorch and Transformers with remote code disabled. Require explicit connection, restrict origins and bind to loopback. Only run supported architectures and SafeTensors weights. Use evaluation mode, fixed token IDs and a reproducible baseline. Verify logits against an uninstrumented run before enabling edits.

Return token IDs, selected positions, activation magnitudes, requested attention rows and top probabilities. Avoid capturing all heads at all positions. Attention maps grow quadratically with sequence length. Cap the first demo at 128 tokens. Some optimized kernels hide attention weights, so use an eager implementation for inspection and check numerical drift. Remove hooks even after cancellation. Confirm reset reproduces baseline within a documented tolerance.

## Suggested delivery order

Rough solo estimates assuming familiarity with TypeScript and Python. Each stage can ship independently.

| Stage | Effort | Exit test |
| --- | --- | --- |
| Inventory | 2–4 days | GPT-2 totals match the experiment. A synthetic 30 GB file records only prefix and header reads. Malformed files fail safely |
| Interactive storage map | 4–7 days | A beginner can find the largest tensor and explain its size. Missing shards remain visible |
| Matrix microscope | 4–7 days | Known test tiles match a reference reader across three dtypes. Rapid zoom stays within cache budget |
| Exploded architecture and replay | 1–2 weeks | A real trace is synchronized with tokens and layers. Unrecognized files retain the flat view |
| Live comparison | 1–2 weeks | Baseline, intervention and reset are repeatable. Unsupported or oversized models stay inspectable |

**First milestone:** drop a local GPT-2 file, find the biggest table, select a row and inspect its 768 values. Measure bytes read, time to first map and peak memory on a named laptop. Aim for under two seconds to the map for a local file with a sub-1 MiB header. Treat that as a target until benchmarked.

## Technical references

- [SafeTensors layout and constraints](https://github.com/huggingface/safetensors#format)
- [Hugging Face sharded checkpoints](https://huggingface.co/docs/transformers/main/en/big_models)
- [GPT-2 implementation](https://github.com/huggingface/transformers/blob/main/src/transformers/models/gpt2/modeling_gpt2.py)
- [Attention is not Explanation](https://aclanthology.org/N19-1357/)
