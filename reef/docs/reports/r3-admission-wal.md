# Query admission and WAL under mixed traffic

The probes were run with Python 3.12 and `OPENBLAS_NUM_THREADS=1`. They create their own temporary databases.

## Query admission over TCP

Run `python -m benchmarks.admission`. The probe starts Uvicorn on an ephemeral loopback port with the Compose concurrency limit of 64. It stalls execution on distinct namespaces, closes one HTTP connection after its query starts, and releases the active queries after checking overflow, `/healthz`, an unrelated write and queued admission timeouts. One query raises a validation error, one expires in a cooperative filter check, and one completes after the client disconnects.

| Build and query limits | Ticket holders | Overflow while full | Write while full | Health while full |
| --- | ---: | --- | --- | --- |
| Checkpoint, 8 executing and 16 waiting | 24 | 429 in 13.2 ms | 200 in 15.8 ms | 200, writable |
| Checkpoint, 40 executing and 0 waiting | 40 | Still blocked at 400 ms, then 200 after release | Still blocked at 400 ms, then 200 after release | 200, writable |
| Separate query workers, 8 executing and 16 waiting | 24 | 429 in 10.4 ms | 200 in 13.0 ms | 200, writable |
| Separate query workers, 40 executing and 0 waiting | 40 | 429 in 6.0 ms | 200 in 9.8 ms | 200, writable |

Each run with waiting enabled returned 429 to all 16 queued queries after admission expired. Each run returned one 400 and one 503 from the active queries. Tickets and executing slots returned to zero after release, and the next query returned 200. This is a bounded test against held execution, so its latency samples describe the test machine rather than production load. A disconnect still leaves the query running until it finishes or checks its deadline.

The 40-query case exhausted the shared AnyIO thread budget. Both the write and the excess query were waiting before reaching their handlers, while the independent health probe still reported that SQLite could accept a writer. Synchronous searches, legacy reads, cache warming and recall now use a separate query worker budget. HTTP reads reserve a ticket before entering it.

## SQLite WAL under overlapping snapshots

Run `python -m benchmarks.wal_overlap`. Three reader threads hold 30 ms read snapshots with staggered starts. Each case commits 120 batches of 40 distinct documents with 500-byte strings. The peak includes the WAL size immediately before the post-commit checkpoint. The hold case keeps the starting snapshot open in one of the three threads throughout the writes. The checkpoint retry interval stays at its production default.

| Reader pattern | Checkpoint threshold | Peak WAL | WAL after last write | Median write | Max write |
| --- | ---: | ---: | ---: | ---: | ---: |
| Staggered | Disabled | 14,160,472 B | 14,160,472 B | 3.03 ms | 6.02 ms |
| Staggered | 256 KiB | 395,552 B | 115,392 B | 3.69 ms | 86.54 ms |
| Held snapshot | Disabled | 14,160,472 B | 14,160,472 B | 3.26 ms | 6.91 ms |
| Held snapshot | 256 KiB | 14,160,472 B | 14,160,472 B | 2.64 ms | 105.28 ms |

This reduced workload reproduces the direction of the earlier mixed-load result. Its scale differs from the reported 544 MB to 67 MB run. The threshold is a checkpoint trigger. A held starting snapshot kept the WAL from shrinking and the checkpoint attempt occupied the write request for about 100 ms.
