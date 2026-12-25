# r2-demo report
## Step 1: exploration (done)
- Facts: SDK turbopuffer 3.2.2; admission env REEF_MAX_CONCURRENT_QUERIES / REEF_MAX_QUEUED_QUERIES (429); deadline REEF_QUERY_TIMEOUT_SECONDS (503); healthz header x-reef-writable; `python -m reef.index check --db`; `python -m reef.backup --output`.
- COMPATIBILITY.md summary: 251 verified, 0 implemented-untested, 10 partial, 2 missing, 263 total.
- Plan: demo/capture.py execs the exact shown snippet (shown code == run code).
## Step 2: demo/capture.py written and working (scenes a-j verified)
- Real findings: ANN top hit id 42 $dist 0.0044; 24 concurrent queries vs limit 1 -> {200: 7, 429: 17}; kill -9 after 207 acked batches -> 20700 rows after restart, index check 0 problems.
- Deadline note: exact kNN (top_k 10, 1800 rows) did NOT trip a 1 ms REEF_QUERY_TIMEOUT_SECONDS (finished in 6 ms, 200); group_by / BM25 scans do return 503. Demo uses group_by. (Possible gap: kNN path may not check the deadline; worth a look by the owner of reef/deadline.py.)
- Full capture (with tests) started.
## Step 3: capture rerun ok (895 passed; Lean 7203/2187/1248; sim 1 passed; fuzz 1 passed); player.html, build.py, record.js, README written
## Step 4: recorded and verified (final)
Files (all under reef/demo/): capture.py, scenes.json (22 scenes a..l), player.html, build.py, build/index.html, record.js, reef-demo.mp4, screenshots/01-scene-b.png 02-scene-e3.png 03-scene-j1.png 04-scene-l.png, README.md.
Regenerate (from reef/, venv active): `python demo/capture.py` ; `python demo/build.py` ; `node demo/record.js`
(three commands: capture, inline scenes into build/index.html, record; README says the same.)

ffprobe demo/reef-demo.mp4:
```
codec_name=h264
width=1280
height=720
pix_fmt=yuv420p
r_frame_rate=25/1
duration=236.320000
size=2683880
bit_rate=90855
```
File size 2,683,880 bytes (2.68 MB, limit 15 MB); CRF 30; moov atom before mdat (faststart confirmed).
Screenshots and extracted video frames (intro, middle, end card) were inspected: text at 19px monospace / 22px captions, nothing cut off; long scenes scroll the code up with a top fade and keep the full output visible.

Real numbers captured in the final run: pytest 895 passed, 12 subtests passed; Lean refinement 7203 / 2187 / 1248 traces agree; simulation seed 0 (256 steps) 1 passed; wire fuzz seed 82 (500 steps) 1 passed; admission 24 concurrent vs limit 1 -> mix of 200 and 429; 1 ms deadline -> 503 on group_by scan; kill -9 mid-ingest -> every acknowledged batch present, whole batches only, index check 0 problems.

Notes / follow-ups for others:
- Exact kNN (top_k 10, ~1800 rows, 64 dims) completed in ~6 ms with 200 under REEF_QUERY_TIMEOUT_SECONDS=0.001, while group_by and BM25 scans returned 503. The kNN path may not check the deadline (or is simply fast and vectorized); worth a look by the deadline/query owner.
- benchmarks/results/single-instance.md changed during this session (ingest row split into two rows); scene l shows whatever the file contains at capture time.
- AGENTS.md asks web UIs to use the Nafiz design system (external fonts/components). The task requires a self-contained, no-network player, so the player uses system fonts and inline CSS; it is a recording surface, not an app UI. AGENTS.md also asks to keep the root README current with screenshots; I did not edit it (outside owned files).
- Nothing committed; no git state touched; servers were bound to 127.0.0.1 on free ports and stopped by PID. API key is random per run and only shown as $REEF_API_KEY (scan of demo/ for 32-hex strings: none).
