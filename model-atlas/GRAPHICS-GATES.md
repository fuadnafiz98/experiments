# Model Atlas · Delivery and review criteria

Use this with the [visual brief and evidence](GRAPHICS-REVIEW.md). These are proposed gates for future work. The baseline prototype has yet to pass them. The first review covers the six-tensor local import, the shot from bytes to a cell and the reverse journey. Later trace-dependent features have separate gates.

## Work in this order

| Package | Owner and deliverable | Acceptance and dependencies |
| --- | --- | --- |
| A · Selection | Application engineer. Replace separate block, role and table state with one source-aware selection. Keep the File handle scoped to the current session. | Reproduce and fix the stale selection sequence below. A fresh import cancels prior work. Land this before connecting any new visual. |
| B · Look development | Graphics engineer. Produce two real browser stills of the same six tensors. Try a low oblique exploded assembly and a plan view with one peeled surface. | Compare at phone width, full desktop and 320 px thumbnail. Choose the most legible depth order and clearest point of entry. Record the decision with both images. Can start from the fixture during A. |
| C · Value reader | Data engineer. Extend the worker for exact bounded F32, F16 and BF16 windows. Return coordinates, original bytes and decoded values. | Pass the independent numerical checks below. Keep unsupported layouts in metadata mode with a reason. Can start during A. |
| D · Continuous shot | Interaction engineer. Connect A, B and C to one camera director, a reversible transform and a flat fallback. | Deliver the 12-second sequence, keyboard equivalent, portrait layout and cancellation tests. |
| E · Rendering and review | Graphics and QA. Batch geometry, account for resources and profile the selected effect. Run the viewer study and score the evidence. | Publish a measured report. A failed gate returns to the package that owns it. |
| F · GPT-2 and traces | Model engineer and graphics engineer. Add the pinned row, attention and comparison chapters in that order. | Require artifact hashes, tokenizer agreement and numerical parity before displaying a recorded signal. |
| G · Broader coverage | Import engineer. Add index reconciliation, sharded layouts and provenance for partial files. | Missing shards stay visible. Full totals require a complete match. Preserve file-local addressing in every view. |

Each owner should read the repository instructions, tracker and relevant source before editing. Commit one working slice at a time. Update [the tracker](IMPLEMENTATION.md) with the completed gate, evidence paths, test results, open failures and precise next action. Push and verify the corresponding remote commit. Keep a recoverable branch for work in progress.

## Shared implementation contract

- **Selection.** Identify source generation, shard, raw tensor name, optional zero-based row and column, and optional verified operation. Keep view type and camera pose separate. A role mapped to several matrices must name the exact matrix displayed. A block without a chosen matrix gets a block summary.
- **Reads.** A request carries source generation, request ID, bounds and expected encoding. Resolve the name against validated inventory in the worker. Validate safe integers, row width, overflow and end-exclusive bounds before slicing. Reject late results even when names match across files. Budget two pending tiles on mobile and four on desktop. Drop work outside the visible region first.
- **Rendering.** Derive ordered instances, footprint corners, visible tile IDs and projected anchors from immutable records. Reuse typed arrays. Keep per-frame interpolation outside React. Use exact integer IDs for picking. Use local UVs to compute cells and define the top-left origin consistently across textures, keyboard and readouts.
- **Scale.** A byte ruler is linear. A shape view has square cells and an explicit reshape transition. An architecture view uses labeled computational roles. Never infer execution order from file offsets. Preserve tiny and empty ranges in the table. Group distant items by screen resolution with an inspectable count.
- **Time.** Evaluate a pure pose at normalized time. Keep manual orbit, playback and paused scrubbing mutually exclusive. On interaction, sample the current pose before canceling the move. Pause the clock on document hide. Interpolate camera orientation by quaternion with a fixed up convention. Fit the camera to the usable area after resize.
- **Resources.** One render loop, one active GPU renderer, no per-cell meshes. Coalesce invalidations. Track ownership of render targets, textures, materials, controls and observers. Test context loss and restore, failed chunk loads, source swaps and repeated disposal.
- **Truth labels.** Distinguish metadata, exact values, sampled summaries, schematic operations and recorded results at the point of use. On import clear all demo-only token, prompt and trace state. File names, bytes and prompts stay local.

## Hard gates for the first sequence

### Data and interaction

1. On the built-in GPT-2 example, choose block 1 → Attention → Next block. Expect h.1.attn.c_attn.weight if preserving the role, or a block 2 summary with no tensor selected. Selecting h.0.mlp.c_fc.weight in the table must focus block 1 and its feed-forward projection. Search or pagination must never imply another tensor is selected.
2. Drop [tiny-demo.safetensors](fixtures/tiny-demo.safetensors). Confirm six tensors, 576 header bytes including prefix, 2,592 payload bytes and 3,168 file bytes. Keep the stage mounted. Open block.0.attn.qkv.weight from stage, ruler and table. Expect identical selection, 24 × 8, 768 bytes, 29.63% of the payload.
3. Pick zero-based row 3, column 5. The F32 at file offset 1204 is approximately −0.14696428. The four little-endian bytes are `ce 7d 16 be`. The float and bytes must agree with an independent reader. The following check runs from model-atlas.

   ```sh
   python3 - <<'PY'
   import json, pathlib, struct
   buf = pathlib.Path("fixtures/tiny-demo.safetensors").read_bytes()
   base = 8 + struct.unpack_from("<Q", buf)[0]
   item = json.loads(buf[8:base])["block.0.attn.qkv.weight"]
   address = base + item["data_offsets"][0] + (3 * item["shape"][1] + 5) * 4
   assert address == 1204 and buf[address:address+4].hex() == "ce7d16be"
   print(struct.unpack_from("<f", buf, address)[0])
   PY
   ```

4. Verify first and last cells, clipped windows, empty tensors, scalars and unsupported encodings. For half types, use known bit patterns for signed zero, subnormal, negative finite, infinity and NaN. Compare original bits independently of displayed rounding. Preserve exceptional values in the readout.
5. Interrupt halfway with a drag, Escape, resize, second file and rapid reverse. Repeat with a deliberately delayed worker response and two files sharing keys. Pass when no stale label, cell, camera jump or old trace appears. A failed import retains the prior coherent view and announces the error.
6. Repeat with a second unfamiliar checkpoint and permuted tensor offsets. Geometry and ruler must change with the bytes. A synthetic 30 GB fixture must read only prefix and header before value inspection. Log actual read intervals for a visible tile and show the byte budget.
7. With WebGL disabled, import, selection, exact cell lookup and return must work. With reduced motion, reach each state immediately by keyboard. Provide focus indication, equivalent text and touch targets for fine picks through explicit row and column controls.

### Visual and motion quality

| Review frame | Pass condition | Reject when |
| --- | --- | --- |
| Opening still | At 1440 × 900, the workspace gets at least 75% of viewport height. The projected assembly spans 50–85% of usable stage width or 65–85% of usable height. The selected face, ruler and primary action fit together. | A centered tower floats in a mostly empty panel or requires scrolling to identify the selection. |
| Portrait at 390 × 844 | The model, primary action and current selection remain readable together. Place secondary details in a deliberate lower region. Test 320 px and 200% zoom separately for reflow. | Buttons, captions or the device safe area cover the selected cell. Page-level horizontal overflow fails. |
| Midpoint | At 25%, 50% and 75%, reviewers can trace the original footprint to the active face. Record the fixed anchor in screen coordinates. Target ≤ 4 CSS px drift during the anchored phase. | A fade swaps unrelated scenes, the camera crosses a surface, or a selection teleports on reversal. |
| Close-up | The grid reads as 24 rows and eight columns. Zoom resolves a row and cell with raw coordinates. Sign, coverage and unloaded states survive a grayscale capture. | Random noise stands in for weights, labels collide, or glow changes a value's apparent sign. |
| Return | With a fixed viewport, the original ruler endpoints recover within 2 CSS px. Preserve selected name and keyboard focus. | A reset silently changes the source, scroll position or selection. |

Capture the actual browser at full resolution, at a 320 px-wide thumbnail and with the most expensive effect disabled. Check the silhouette at thumbnail size and typography at native size. Critical text needs at least 4.5:1 contrast and essential graphical marks 3:1 against adjacent surfaces. Measure the worst background behind overlays during motion.

### Does the experience deserve a second look?

Use five first-time viewers who did not implement the scene. Include at least three people unfamiliar with tensor formats. Give no narrated hints. Record anonymous counts and representative misunderstandings. These are proposed small-sample design checks, not a population survey.

- Show the opening frame for five seconds and hide it. At least four should identify the main object as a file or model divided into parts and point to the largest region when it returns.
- Ask each viewer to find what occupies the most space, then inspect one number. At least four should finish within 45 seconds and explain the relationship between the number and its source.
- Show a muted, caption-free replay of the transition. At least four should recognize that the selected strip becomes a matrix. Three should be able to describe one distinctive visual moment from memory after another task.
- Offer 30 seconds of free exploration. Record whether viewers voluntarily try a second tensor or reverse the shot. Target three of five. Ask what prompted the action. Record hesitation separately from curiosity.
- Compare the old and new captures in alternating order at the same resolution. Ask which makes the model easier to understand and which they would show someone else. Record both answers and the reasons.

If reviewers are unavailable, label this gate pending. Automated screenshots and an agent's own preference cannot substitute for responses.

### Scorecard for creative review

Two reviewers score independently from 0 to 4. Zero means absent or incorrect, 1 means difficult to follow, 2 means functional with obvious friction, 3 means clear and coherent, 4 means the evidence below is visible. Multiply each rating by its weight divided by four. Resolve disagreements greater than one point by replaying the cited frame.

| Dimension | Weight | Evidence for 4 |
| --- | ---: | --- |
| Distinctive art direction | 20 | The silhouette and the same visual language connect the byte ruler, lifted face and ribbon even with the title hidden. |
| Continuity and camera | 20 | A user can pause, reverse or interrupt at any point and keep sight of the same value. |
| Discovery and agency | 15 | The next action is discoverable in the scene. A second selection produces a visibly different, meaningful result. |
| Explanation and fidelity | 20 | A viewer can verify one number from its bytes and distinguish stored values from a schematic or recorded calculation. |
| Craft | 15 | Stable edges, readable depth, intentional reflections, clean typography and no tearing, z-fighting or flickering labels during recorded paths. |
| Inclusive delivery | 10 | Phone, keyboard, reduced motion and flat mode preserve the same discovery. |

Target 85/100 from each reviewer with every dimension at least 3. Data errors, broken imports, inaccessible core actions or a failed performance gate block release regardless of the total. Label a visually approved prototype separately from a release candidate.

## Performance evidence

Retain the [earlier performance contract](CINEMATIC.md#performance-contract). Measure on a named integrated-GPU laptop and physical midrange phone, plus a desktop browser with WebGL disabled. Report browser, OS, viewport, DPR, renderer, quality tier, revision and fixture.

- Run five cold and five warm starts at 10 Mbps and 80 ms RTT. Log time to usable map, interactive 3D and first exact cell separately. Aim for map ≤ 2 s desktop and ≤ 3 s phone. Count fonts and every request initiated before first interaction.
- Record a 20-second orbit, extraction, ten row scrubs and reverse. Report median and p95 frame interval, longest stall, input latency, total draws across passes and peak app-owned resource estimates. Separate compilation and steady state. Target p95 ≤ 20 ms desktop and ≤ 37 ms phone. Target ≤ 80 and ≤ 40 draws respectively. Count calls over the full frame with renderer.info.autoReset disabled and an explicit reset.
- Budget decoded tiles at 64/16 MiB and tracked GPU resources at 128/48 MiB for laptop/phone. Include depth and resolve targets. Use the existing drawing pixel caps. Repeat import/disposal 20 times. Investigate monotonic retained growth. Confirm zero scheduled scene frames during a settled ten-second idle interval.
- Over budget, disable spill, reduce internal pixel count and aggregate distant marks in that order. Repeat the same path. Preserve exact values and DOM text. Publish per-tier results and any misses.

## Evidence required for handoff

Attach a real-time, uncut browser capture of the first sequence and a separate interaction recording covering cancel, reverse and source replacement. Include the opening, midpoint, exact cell and return stills at desktop and portrait sizes. Supply a before/after pair at matched scale, the two candidate compositions, effect-off comparison, numerical check output, test commands, score sheets and performance table. Link each item from the tracker with the tested SHA. Clearly label concept renders, software-rendered captures and any tests pending hardware or viewers.

For later attention work, attach the pinned trace manifest, source token indices, omitted attention mass, numerical tolerances and comparison against an uninstrumented run. Verify that a different prompt or checkpoint invalidates the trace. A trace-dependent feature stays unavailable until these checks pass.
