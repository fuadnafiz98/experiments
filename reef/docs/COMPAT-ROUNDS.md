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
- Not to be changed: a query without `rank_by` stays refused, base64 vectors stay little-endian float32, a write-only key stays refused for conditional and filter writes.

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
| 1 | gate | One full test pass on the combined tree | done, except the SDK comparison: 120 of 121, see `sparse_knn` above |
| 2 | A | The same `encryption` sent again is accepted after validation | open |
| 2 | A | Glob syntax and character classes | open |
| 2 | B | String, UUID and float attribute indexes | open |
| 2 | B | Prefix Glob and IGlob on the index | open |
| 2 | C | Cases for the rows marked done; property checks | open |
| 3 | A | Sparse vector index | open |
| 3 | B | Regex and fuzzy candidate index | open |
| 3 | C | Recall above 100,000 vectors; concurrency at 8, 12, 16, 24 | open |

Separate projects, not in these rounds: language analysers, model providers and prompts, branching speed, an MCP server.
