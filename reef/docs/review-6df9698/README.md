# Recovery checkpoint after 6df9698

Use the branch reef-checkpoint-6df9698 for this work. The original reef-self-hosted handoff remains at 6df9698. Inspect the diff against that commit before merging. Work is deliberately checkpointed before final verification to protect it against session limits.

## Review of 5c414b3

- Ordinary writes reconcile the change triggers. Store.write takes actual SQLite delete rowcount after resolving changed and deleted IDs and then inserts once per surviving changed ID. Skipped conditions and missing deletes contribute zero. Filter writes take the same final path. Schema changes can still cause intentional rebuilds.
- Copy and branch bypass index.update. Store.copy rejects populated destinations and deletes the empty destination namespace with foreign keys enabled. Its old index metadata cascades away before index.clone. Directly invoking clone on an existing index would violate this precondition.
- Migration previously added a zero changes counter to pre-trigger databases. That cannot prove the old vectors still match. The checkpoint invalidates those indexes for rebuild. Back up before upgrading. An older executable using positional INSERTs into index_meta may be incompatible with the new identity column.
- K-means and sample reading move outside the committing writer transaction. Training remains synchronous for the caller. Publication checks index identity, schema, metric, generation and count. Initial migration takes bounded transactions. Query paths must keep reading generation zero until it drains. A sustained stream of changes may defer training.
- Existing test diffs preserve assertions on valid inputs. The write generator avoids repeated IDs and dedicated tests require duplicate rejection. The injected lost-candidate test selects the nonindexed path explicitly. The simulation adds verification. The two removed strict xfail decorators covered four cases, which failed on their older revision. The pinned-reader regression checks against old code were inconclusive.
- Review client changes in ../../SESSION-HANDOFF.md before upgrading, especially duplicate rejection, null ordering, empty arrays and the group expansion cap. The checkpoint also touches v1 SDK handling, filter validation, distance calculations, pin preservation and schema limits. Review the tests and rerun them before deployment.

## Measurement and next steps

The indexed.json file was produced from an isolated archive of 6df9698 with REEF_INDEX=1. The archive had no Git metadata. On 10k x 384, median ANN was 37.39 ms, kNN 53.39 ms and tenant-filtered ANN recall@10 was 0.87. This was a short run on a different host with concurrent work. A matched scan.json run with REEF_INDEX=0 measured ANN 1515.29 ms, kNN 1361.87 ms and tenant-filtered recall@10 of 1.0. No 100k or 1M result is claimed. training_lock.py is a historical benchmark draft for 6df9698 only. It instruments the old _balance function and must be adapted before testing the new postcommit path.

The original 32-seed simulation passed before the checkpoint. Re-run scripts/verify.sh and the longer simulation and fuzz commands from ../../SESSION-HANDOFF.md against the checkpoint. Add focused tests for CLI missing paths and filter error parity. Re-measure unrelated writer latency under load. Persistent attribute and BM25 indexes have not started. Use one worker at a time and checkpoint after each verified unit. Do not restore an older WIP branch over this work.
