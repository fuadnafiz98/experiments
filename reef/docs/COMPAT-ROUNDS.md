# Compatibility rounds: plan and state

This file is the durable record of the work that follows [API-MAP.md](API-MAP.md). A new session resumes from it: read the state table, then the logs named below.

## How to resume

1. Check out the round's branch (`compat-round-N`). If it is behind the snapshot branch `claude/compat-round-N-wip`, the snapshot holds uncommitted work and the agents' logs under `reef/.agent/`; restore it with `git checkout claude/compat-round-N-wip -- .`.
2. Each lane keeps a log `reef/.agent/rN-<lane>.md` with one section per item: reproduced, fixed, tests run, what is left. An item without "DONE" in its section is not finished.
3. Update the state table below when an item or a round ends.

## Rules

- Three lanes per round; a lane edits only its own files and reports anything it needs elsewhere.
- Failing test first, smallest fix, then only the tests of the touched files. The whole suite runs once, at the end of the round.
- A Lean or TLA+ model that covers changed behaviour is brought in step in the same lane.
- Not to be changed: a query without `rank_by` stays refused (until the owner's decision of 2026-12-29, since when it is ordered by `id`), base64 vectors stay little-endian float32, a write-only key stays refused for conditional and filter writes.

## State

| Round | Lane | Item | State |
| --- | --- | --- | --- |
| 1 | A writes and schema | Empty arrays kept in every row order, update and copy | done |
| 1 | A | `sparse_knn` in the schema answer | done; the recorded hosted answer (Blowfish fixture `m7_schema`) leaves it out, so the SDK comparison sets `REEF_LEGACY_SCHEMA=1` and passes 121 of 121 |
| 1 | A | The same `sharding` sent again is accepted | done |
| 1 | B routes and models | 404 for deleting a missing namespace | done |
| 1 | B | `embed.attribute` may name a new vector attribute | done for a write that creates the namespace |
| 1 | B | Embedding text is cut by characters, not bytes | done: a character was never split; the cut is now the context length of the model at 4 bytes per token. Row D125 stays partial, because tokens are estimated |
| 1 | C suite and documents | Compatibility suite: manifest, runner, report | done |
| 1 | C | Replayable cases for the partial and missing rows of the map | done; rows without a case have a reason in `compatibility/README.md` |
| 1 | C | Correct COMPATIBILITY.md, README and the three reclassified rows | done |
| 1 | gate | One full test pass on the combined tree | done; the SDK comparison passes 121 of 121 with `REEF_LEGACY_SCHEMA=1`, see `sparse_knn` above |
| 2 | A | The same `encryption` sent again is accepted after validation | done; another setting stays a 400, and a missing or wrong key gives 503 |
| 2 | A | Glob syntax and character classes | done, compared with globset 0.4.22; `And`, `Or` and `Not` nest 64 levels, so row F13 stays partial |
| 2 | A | Attributes that hold only empty arrays are known to queries; the target of `embed.attribute` is checked under the write lock | done |
| 2 | B | String, UUID and float attribute indexes, and the `Any...` comparisons on arrays | done; index format 8, upgraded in the background. In one measurement writing took about 47 % longer and the file grew by a third |
| 2 | B | Prefix Glob and IGlob on the index | done; open: a vector search does not use the prefix (row Q35), and other patterns read every document (row F72) |
| 2 | C | Cases for the rows marked done; property checks | done: 483 cases; every applicable row has a case or a reason. Open: the schema route shows `ann` as `true` or with its metric, depending on how the namespace was created (row K32, one skipped test) |
| 2 | gate | The schema that the metadata shows for an embedded attribute can be sent back | done |
| 2 | gate | One full test pass on the combined tree | done: 4,053 tests pass and 2 are skipped, 52 of 52 model checks, SDK comparison 121 of 121, 207 locked answers unchanged. One test failed in the first pass because it expected no ordered entry for a patched string; it was corrected and run again |
| 3 | A | Sparse vector index | done for a ranking that is one `SparseKNN`, exact. Open: formulas around it read every document (row S87 stays partial). Writing documents with many sparse dimensions takes about twice as long |
| 3 | B | Write cost of round 2 | done: 13.4 s for 100,000 documents, against 24.5 s after round 2 and 15 s before it; index format 9, upgraded in the background. Open: under writes before every single step, the first phase of an upgrade from format 4 can go on without end; it could before |
| 3 | B | Regex, Glob, IGlob and Fuzzy on trigrams | done for attributes with `regex`, `glob` or `fuzzy`. Open: a vector search with such a filter does not use them (row Q35) |
| 3 | C | Recall above 100,000 vectors | done: the three required cases reach 0.9995 to 1.0 on 200,000 vectors in topics. Open: 0.93 under a filter that keeps only topics far from the query, and vectors without any structure (row V5 stays partial). `x-reef-plan` says `vector-probe` also when such a search ended in the exact scan |
| 3 | C | Concurrency at 8, 12, 16, 24 | done: the default stays 8, as a higher limit gave no clear gain in throughput |
| 3 | gate | One full test pass on the combined tree | done: 4,210 tests pass and 2 are skipped, 52 of 52 model checks, SDK comparison 121 of 121, 207 locked answers unchanged, 489 compatibility cases. Two of the tests failed in the first pass because their documents had no value that is still stored in `attrs`; they were corrected and run again |

| 3 | review | Findings of three independent reviews of rounds 1 to 3 | done: eleven findings, all but the memory use listed below corrected. Tests: `test_schema_change_during_upgrade.py`, `test_empty_arrays_without_type.py`, `test_pattern_planning.py` |

## Still open

* **Memory of compiled patterns.** Reef keeps the last 256 compiled `Regex` and glob expressions, whatever their size. One like `(?i)\pL{300}0` takes about 3 MB, so 256 of them take up to 788 MB. The query timeout now also stops the translation of patterns, but only between two of them; one can take up to about 0.3 s.
* **Counts with many wide ranges.** `Count` under an `Or` of 250 comparisons `["n","Gte",i]` reads the entries of each. On 60,000 documents it took 4.2 s, against 0.2 s with `REEF_INDEX=0`. The answer is right.
* **Names of deleted empty arrays.** An attribute with nothing but empty arrays keeps its name when its documents are deleted, as one with a type does, and counts towards the 1,024 until it is dropped. A namespace that a build of round 1, 2 or 3 let grow beyond that limit stays slow until the names are dropped.

Separate projects, not in these rounds: language analysers, model providers and prompts, branching speed, an MCP server.
