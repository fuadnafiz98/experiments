# r8-measure report
Tree: worktree scan (cc982be + uncommitted scan/text changes). Base: git archive cc982be. 4 vCPU; git snapshot job every 4 min.
Read: full engine diff, attributes.py, candidate_safe, embedding aliases (resolved to the real attribute before _single, so `mentioned` sees it).
Attack (scratch attack.py/acmp.py, raw response text compared, timers masked): text part 3,748 requests / 18,996 answers (24 namespaces: ids near 2^63/2^64, numeric-looking
strings, k1/b extremes, deleted+re-added docs, budget and union cap at +-1): cross 0, internal 0; union 3,600, merge 1,575, single-term 721, bm25_page 3,376.
Concurrent writer: 600 multi-queries against a writer replacing all docs: count, rows, vectors, billing all from one version.
fixed / fixed3 modes of the r5 driver (815 + 85 queries): cross 0, internal 0.
DISCARDED: first run of the scan and invalid attack parts: setup writes were rejected (arrays may not hold nulls), so answers were 404s. Setup now asserts 200; rerun below.
Mistyped values cannot be written over HTTP: every such write to an inferred or declared attribute is a 400 in both revisions.
shapes.py extended (r8 shapes, gzip, --max-seconds, --no-index). Deviation: base scan shapes take 5+ s, so a shape is capped at 25 s (min 5 requests) per round.
Attack invalid (rerun): 12,407 requests / 37,003 answers (index on, tiny caps, REEF_INDEX=0; main, cold pin, sharded, empty, encrypted, v1): cross 0, internal 0; pin refresh after writes and gzip vs identity included.
Extended r5 driver, seeds 81/82 x 3,000 queries x 5 variants (30,000 answers, 24,180 x 200): cross 1, internal 0. The one: E.1417 on the pinned namespace, cache_hit_ratio 1/hot -> 0/cold,
because the invalid E.1406 before it no longer warms the pin (the change the scan agent flagged).
Extended path counts (answers, seeds 81+82): partial scan 11,397; _matching 1,661; union 1,826; single-term 350.
Attack scan (rerun): 10,988 requests / 44,144 answers over 14 namespaces + caps at 99/100/101: cross 0, internal 0; partial scan 20,280, _matching 2,053, union 532.
Latency done 10:35-11:21 UTC (run.sh), results in benchmarks/read_perf/results/r8-master-vs-tree; k6 recheck because BM25 p99 27->43 ms: recheck 45->40, noise.
Lock: 207 cases passed in all 20 k6 invocations. PERF.md r8 section appended. pytest 1037 passed + 12 subtests; ruff check and format clean.
Finding: gzip level 1 grows the 1,000-row vector page 2.30 -> 3.28 MB on the shapes corpus (+43%), not +8% as the api.py comment suggests; level 4 = 133 ms / 2.69 MB.
No engine defect found.
