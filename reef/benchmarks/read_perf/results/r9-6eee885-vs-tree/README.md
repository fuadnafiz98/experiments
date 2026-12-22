# Round r9: base `6eee885` against the commit that adds this directory

One namespace of 50,000 documents with 384-dimension f32 vectors on a real Uvicorn server, three
alternating rounds per revision, 30 requests per shape and round. `run.sh` holds the commands.

- `summary.txt`: client p50 / p95 per shape, and whether both revisions returned the same body.
- `shapes/`, `shapes-recheck/`: raw per-round output; the recheck repeats the shapes that fall back to a scan.
- `base/`, `candidate/`, `compare-base-vs-candidate.txt`: the locked-response k6 runs (5 per revision).
- `ingest-numeric/`: `ingest_numeric.py`, 10,000 documents with five numeric attributes, five alternating runs.
- `upgrade/`: `upgrade.py`, first start on a database created by the base, with clients reading and writing.
  It was recorded before the old index was kept in use during the upgrade, so its long window describes
  the code as measured, not as committed.
