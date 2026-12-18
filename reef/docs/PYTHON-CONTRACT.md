# Python reference and migration checks

Reef remains a single-instance Python service. Keep compatibility work separate from changes to the execution engine. The [historical matrix](../COMPATIBILITY.md) describes the 24d8221 audit. It predates the current public aggregation API and cannot serve as a completion percentage.

## Sources and decisions

| Evidence | Decision for the reference implementation |
| --- | --- |
| [Query](https://turbopuffer.com/docs/query.md) and [aggregations](https://turbopuffer.com/docs/aggregations.md) | Check sorted distinct values, null handling, derived group keys, UTC boundaries, typed expressions, 64-bit overflow and invalid expressions. The aggregate examples include grouping without a limit. |
| [Limits, note 16](https://turbopuffer.com/docs/limits.md) and [errors](https://turbopuffer.com/docs/errors.md) | Budget 16 slots per unpinned namespace per process. Charge two for exact kNN and one for other searches. Reserve a multi-query as a unit. Reject overweight requests with 400 and timeouts with 429 after waiting up to 800 ms. The older third-party four-slot aggregation rule is absent from the current limits. |
| [Full text ranking](https://turbopuffer.com/docs/fts.md), [filters](https://turbopuffer.com/docs/filtering.md) and [vector search](https://turbopuffer.com/docs/vector.md) | Check ranking separately from candidate selection. Use exhaustive results for exact queries. Measure approximate recall against an independent numeric oracle at several selectivities. |
| [Metadata](https://turbopuffer.com/docs/metadata.md) and [writes](https://turbopuffer.com/docs/write.md) | Report only observable local state. A synchronous index has no cloud WAL backlog. Never manufacture a transient 409 or a queue of unindexed data to make a probe pass. |
| [Pinned Blowfish research](https://github.com/Endgame-Labs/blowfish/blob/937ca88c61a84ae0d119417823fb36e24d83bf42/docs/research/turbopuffer-api.md) and [implementation](https://github.com/Endgame-Labs/blowfish/tree/937ca88c61a84ae0d119417823fb36e24d83bf42/crates) | Treat compatibility fixtures as independent evidence for the requests they contain. Record disagreements with current official docs. Keep a separate record of extensions such as unfiltered exact kNN. |

The audit used public documentation, the Python SDK 3.2.2 types and the pinned reference code. No requests were made to a paid service. A probe against Reef can demonstrate what Reef does. Only a reference observation or specification can establish what the upstream service promises.

## What to preserve across languages

1. **Wire behavior.** Start each suite with empty local storage. Compare HTTP status, returned row and group order, key sets, missing versus null values, scalar types, affected IDs, exact scores where representable and decoded vector bytes. Exercise both default mode and the older signed-byte SDK mode. Report volatile fields separately and enforce their presence and type. Never normalize away IDs, errors, ranks or data loss.
2. **State transitions.** Replay ordered writes, invalid batches, conditional writes, deletes, copies and branch mutations. Read the resulting state after each transition and again after restart. A failed batch must preserve the previous schema and data. A branch must remain readable after deletion of its parent.
3. **Concurrency.** Run the same admission schedules against each implementation. Check the per-namespace bound, isolation between names, timeout behavior, cancellation and release on errors. Keep the queue outside the write transaction.
4. **Storage.** Preserve original databases during an upgrade trial. Reingest into fresh storage and compare namespace inventory, typed document values, schema, snapshots, query responses and access scopes. Test a failed migration and restoration before switching traffic.
5. **Evidence.** Record revision, dependencies, random seed, initial state, request sequence and first divergent response. Review each difference before changing expected outputs. An agreed extension or documented approximation belongs in the comparison policy.

## Proof boundary

Lean proves theorems about the definitions in the proof files. A refinement check compares those definitions with actual implementation results for a finite set of inputs. Simulation, SDK fixtures and property tests exercise additional behavior. None proves the Python interpreter, SQLite, OS scheduling, provider behavior or future Rust code. A Rust migration must independently run the same checks against the candidate and investigate every discrepancy.

See [verification commands](../VERIFICATION.md) and the [benchmark evidence](../benchmarks/results/single-instance.md).
