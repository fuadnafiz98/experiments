# r2-demo report
## Step 1: exploration (done)
- Facts: SDK turbopuffer 3.2.2; admission env REEF_MAX_CONCURRENT_QUERIES / REEF_MAX_QUEUED_QUERIES (429); deadline REEF_QUERY_TIMEOUT_SECONDS (503); healthz header x-reef-writable; `python -m reef.index check --db`; `python -m reef.backup --output`.
- COMPATIBILITY.md summary: 251 verified, 0 implemented-untested, 10 partial, 2 missing, 263 total.
- Plan: demo/capture.py execs the exact shown snippet (shown code == run code).
