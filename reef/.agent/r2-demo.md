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
