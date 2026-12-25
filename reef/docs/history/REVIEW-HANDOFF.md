# Reef: handoff for an independent review (2026-12-19)

Repository `fuadnafiz98/experiments`, branch `reef-self-hosted`, directory `reef/`. You are asked to review the
work described here as a sceptic. Do not trust the numbers in this file: reproduce them.

Reef is a self-hosted, turbopuffer-API-compatible search engine (Python 3.12, FastAPI, SQLite WAL, numpy). The
owner's target is a **single-instance production service** used through the official turbopuffer SDKs, with code
that is clean and easy to read.

## Scope of this review

Four commits on top of `ae4069c` (the previous agent's last commit):

| Commit | What | How it was produced |
| --- | --- | --- |
| `fb1786a` | `docs/history/REVIEW-2.md`: 90 findings from nine reviewers on `6df9698..ae4069c` | Reviewers had to reproduce or prove each finding. Only the 3 attribute-index findings were re-verified by a second agent; a tenth reviewer (docs and compatibility) never ran |
| `851e6fd` | Request-path and index-maintenance hardening | Two implementing agents, each told to reproduce a finding before fixing it; one planning agent read both diffs and re-ran all checks |
| `16b0e2a` | Query semantics and security fixes, query deadline, index module split | Same process |
| `484a94d` | Demo video, benchmarks on non-clustered data, refreshed docs, compose limits | Same process; the planning agent read the compose/Dockerfile diff, looked at two screenshots, and re-ran the checks, but did not read every documentation line |

```bash
git diff ae4069c..484a94d --stat -- reef
```

```bash
git diff ae4069c..484a94d -- reef/reef reef/tests
```

The implementing agents' own reports (what they reproduced, what they changed, what they doubt) are in
[docs/reports/](../reports). The review findings with a fixed / partly / open status each are in
[docs/history/REVIEW-2.md](REVIEW-2.md). Module layout: [HANDOFF.md](../../HANDOFF.md). Operations and every setting:
[README.md](../../README.md), "Running Reef in production".

**A fifth commit landed after this file was first written** (the one that updates this paragraph): ANN exact up
to `REEF_ANN_EXACT_BELOW` (default 100,000), bounded-memory exact kNN, the query deadline on index paths,
`/_debug/recall` from the vector sidecar; background startup, `/metrics` and access logging, SQLITE_FULL as 507,
incremental auto-vacuum and `python -m reef.maintenance`, graceful shutdown, Dockerfile and compose changes. It is
in scope too. Reports: `docs/history/reports/r2-recall-memory.md` and `docs/history/reports/r2-ops.md`. Points to check in it:

- The implementing agent set the default so that every default ANN query was exact at every size. The planning
  agent changed that to "exact up to 100,000 vectors, IVF probing at 8% of clusters above". Judge that default.
- IVF centroids are still trained from 2,000 vectors although default queries do not use them below 100,000.
- The bounded scan claims identical results to the unbounded one (1,080-response randomized test). Check ties.
- At checks after this commit: 936 tests, Lean 7,203 / 2,187 / 1,248, 121/121 fixtures, 32 x 512 simulation,
  3,000 fuzz steps, and a manual smoke run of a real server (healthz headers, write, query, /metrics, SIGTERM).
- Docker was not available: the image was never built. On a truly full volume a namespace delete can still fail.
- A clean SIGTERM exit status is 143, not 0.

## What changed, by commit

### `851e6fd` request path and index maintenance

- `admission.QueryLimit`: process-wide cap on executing (default 8) and waiting (default 16) queries; excess gets
  the existing 429. `Store.admit_query` composes ticket, per-namespace gate, executing slot.
- `/healthz` is `async`, uses its own probe thread with a 1 s cache, and reports `x-reef-writable`.
- Pinned namespaces, legacy GET/HEAD and `hint_cache_warm` go through admission.
- `recall.validate`: unknown fields rejected, `top_k` capped, `num * top_k` capped, result size capped, at most 4
  queued recalls per namespace. A GET recall route for the 0.1.x SDK.
- Non-write bodies: 4 MiB decoded limit and at most 100,000 JSON arrays/objects, counted before parsing.
- `operations.recover` marks a failing pending operation failed instead of crashing startup.
- `ivf._train` publishes centroids if identity, metric, column and newest generation are unchanged (row count may
  differ). The 3-attempt retry was removed.
- Generation-0 drain pauses between chunks and is resumed by any later write.
- `Store.checkpoint_wal`: `wal_checkpoint(TRUNCATE)` after a write once the WAL exceeds 64 MiB.
- Attribute values over 256 bytes get no postings; the planner treats such operands as not plannable. **Index
  FORMAT 3 -> 4**, so every unencrypted namespace rebuilds once at the next start.
- `python -m reef.index check` opens the database read-only. `backup` cleans up after SIGTERM and gained
  `--output`. `<db>.lock` (flock) stops a second server process.

### `16b0e2a` semantics, security, cleanup

- Fractional literal with an int/uint operand: 400. Integer `Sum`: range-checked. `Max` protects signed
  attributes and **clamps its result at 0** (the implementing agent's own decision).
- `slots()` caps a multi-query's weight at 16, so 9-16 kNN subqueries are admitted.
- `deadline.py`: cooperative per-query deadline (`REEF_QUERY_TIMEOUT_SECONDS`, default 30) checked in filter,
  BM25, late-interaction, aggregate, group_by and highlight loops; expiry is HTTP 503.
- A query is validated over no rows before any embedding-provider call; at most 16 distinct texts per query.
- Write-only grants need `read` for write conditions, `patch_by_filter`, `delete_by_filter`,
  `return_affected_ids`.
- `REEF_API_KEY` from the environment shorter than 16 characters stops startup unless `REEF_ALLOW_WEAK_KEY=1`.
- Declared behaviour-preserving: `index.py` (944 lines) split into `index`, `ivf`, `ann`, `index_meta`,
  `index_cli`; positional rows became NamedTuples; `config.env_int`; `tests/conftest.py`; 73 docstrings.

### `484a94d` demo, benchmarks, docs

- `demo/`: `capture.py` runs a real server and records real output into `scenes.json`; `player.html` plays it;
  `record.js` records `reef-demo.mp4` (3.9 min).
- `benchmarks`: `--corpus gaussian`, recall over every query against exact float64 neighbours, BM25 ids compared
  with a numpy oracle. New result files `benchmarks/results/r2-*.json`.
- `docs/history/REVIEW-2.md` status lines; `COMPATIBILITY.md` row updates; README production section; HANDOFF and
  VERIFICATION rewritten; compose resource limits and `--limit-concurrency 64`.

## Where I would look hardest

1. **The index split was not read line by line by the reviewer.** It was accepted on tests, a 32-seed x 512-step
   simulation with the index verifier at every step, and a 450-query differential against the exhaustive engine.
   Diff the moved functions against `851e6fd:reef/reef/index.py` and confirm nothing changed but location and
   names. Two function-level imports remain (`ann.plan` importing from `query`; `index.__main__`).
2. **Training publication (`ivf._train`).** Publishing with a stale row count was accepted because rows written
   during k-means stay in an older generation and migrate later. Check that `trained` (the sampled count) cannot
   cause repeated or never-ending retraining, and that `index.verify` holds under concurrent writers.
3. **Admission under real concurrency.** Tests use threads and TestClient. Drive a real uvicorn server with more
   clients than `executing + waiting` and confirm slots never leak (exceptions, timeouts, client disconnects) and
   writes and `/healthz` stay responsive. There is no FIFO ordering; a wide multi-query can starve.
4. **WAL checkpoint.** `TRUNCATE` after writes holds off writers for up to 0.1 s; continuously overlapping readers
   can still defeat it. Measure WAL size under sustained mixed load.
5. **The deadline.** It does not cover writes, the index paths (kNN/ANN/filtered walk) or each shard of the
   partitioned path as a whole. Client disconnect does not cancel work.
6. **Behaviour changes for real clients** (below). Decide whether each is right against the API reference.
7. **Tests that were edited to match new behaviour.** Confirm none was weakened:
   - `test_admission.py`: global cap raised in one test; 9 kNN subqueries now expected to succeed.
   - `test_contract.py`: invalid async recall now 400 immediately, not 202 then an error result.
   - `test_limits.py`: JSON container cap raised in one test.
   - `test_index.py`: the stalled-training test now expects the first sample to publish (`sizes == [40]`); its
     name still says "refreshes_sample". Monkeypatch targets moved to `ivf.*` and `index_cli.main`.
   - `test_query_validation.py`: `["Max", [-1, value]]` no longer expected to be rejected.
   - `test_local_extensions.py`: rerank token counts 5 -> 6 and 6 -> 7.
8. **Benchmark claims.** Re-run them. Other agents were running on the same 4-core machine, so absolute timings
   are noisy.
9. **Docs.** `COMPATIBILITY.md` counts (251 verified, 10 partial, 2 missing) were kept after a 25-row sample
   re-probe; the other rows were not re-checked. Nothing was checked against the live turbopuffer docs (not
   reachable); the reference was the copy in the pinned Blowfish checkout.

## Behaviour changes a client could notice

- 429 when more than 8 queries execute and 16 wait (process-wide), including on pinned namespaces and legacy reads.
- 503 when a query passes 30 s.
- 400 for non-write bodies over 4 MiB decoded or with more than 100,000 JSON containers.
- Recall: unknown fields, `top_k > 10,000` or `num * top_k > 10,000` are 400; an invalid async recall is 400 at once.
- 403 for a write-only key using conditional or filter writes or `return_affected_ids`.
- 400 for a fractional literal with an integer operand, for an integer `Sum` outside 64 bits, and for ordering or
  ranking by an unknown attribute.
- `Max` results are never negative.
- `reranking_tokens` counts the query once per candidate.
- Startup fails with a short `REEF_API_KEY` or a second process on the same database.
- First start after upgrade rebuilds every unencrypted namespace's index (format 4).

## Measured, and by whom

| Claim | Source | Re-run by the reviewer? |
| --- | --- | --- |
| 895 tests, 12 subtests pass at `484a94d` | planning agent | yes |
| Lean refinement agrees on 7,203 / 2,187 / 1,248 cases | planning agent | yes |
| 121/121 SDK fixtures, models 7/7 + 7/7, retries 4/4 (fixtures run with `REEF_LEGACY_I8=1`) | planning agent | yes |
| 32 seeds x 512 simulation steps; 3,000 wire-fuzz steps | planning agent, at `16b0e2a` | yes, not repeated at `484a94d` (docs/benchmarks/demo only) |
| Default ANN recall@10: 1.00 clustered 10k; 0.45 Gaussian 10k; 0.31 Gaussian 100k | implementing agent | no |
| Exact kNN 43 ms at Gaussian 10k; probes=all 153 ms | implementing agent | no |
| WAL peak 544 MB -> 67 MB in a 10 s overlap test | implementing agent | no |
| Gzip amplification 7.8 KB -> 350 MB before the fix | implementing agent | no |
| 25 sampled "verified" compatibility rows held | implementing agent | no |

## Reproduce

Python 3.12 venv with `requirements-dev.txt` and `ruff==0.17.7`; Lean 4.8.0 on `PATH`; a checkout of Blowfish at
`937ca88c61a84ae0d119417823fb36e24d83bf42` for the fixture suite (ports 18787-18789 and 18897-18898 must be free).

```bash
ruff check . && ruff format --check .
```

```bash
python -m pytest -q
```

```bash
python -m scripts.check_refinement
```

```bash
python -m scripts.compat /path/to/blowfish
```

```bash
REEF_TEST_SEEDS="$(seq -s, 0 31)" REEF_TEST_STEPS=512 python -m pytest -q tests/test_simulation.py
```

```bash
REEF_WIRE_SEED=82 REEF_WIRE_STEPS=3000 python -m pytest -q tests/test_wire_fuzz.py
```

```bash
OPENBLAS_NUM_THREADS=1 python -m benchmarks.run --docs 10000 --dims 384 --corpus gaussian --queries 20 --seed 0 --workdir /tmp --out gaussian-10k.json
```

## Known open items at `484a94d`

From `docs/history/REVIEW-2.md`: 35 fixed, 25 partly fixed, 30 open. The ones that matter most for production:

- Default ANN recall on non-clustered data (being addressed in the uncommitted batch).
- Exact kNN memory grows with concurrency; `/_debug/recall` decodes the whole namespace (same batch).
- Index backfill and operation recovery run before the port opens; no metrics; deleted data never frees disk; a
  full disk is hard to recover from (same batch).
- The whole server is effectively one core; a small writer halves read throughput. Not being fixed.
- Text index: BM25 with a broad or non-equality filter, or a composite expression, falls back to a full scan;
  changing a field's text configuration reindexes inside one write transaction. Six of eight findings open, none
  independently verified.
- Code quality: 16 of 29 items open (long functions in `api.create_app`, `Store.write`, `writes.apply`; import
  cycles around `query.py`; `models.py` mixing provider client and search entry point).
- Compose resource limits and the Dockerfile change were never run under Docker.

## What I would like back

For each commit: confirmed-correct areas, defects with a reproduction, behaviour changes you think are wrong
against the API reference, tests you consider weakened or vacuous, and any claim in the table above that does not
reproduce.
