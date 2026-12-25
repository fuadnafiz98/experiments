# Reports of the improvement plan

The measurements and decisions behind the packages of the [improvement plan](../../IMPROVEMENT-PLAN.md). The release that they are compared with is `08db7a8`.

| Report | Content |
| --- | --- |
| [Baseline](baseline/README.md) | P01: every query shape, overlapping clients and large writes of the release, on an idle machine, with commands and raw results |
| [Reader processes](round-4/reader-processes.md) | P45: whether several reader processes are worth it. Proposed, not built |

The other packages wrote no report into this directory. Their results are in these documents:

| Question | Where |
| --- | --- |
| How fast is each request now, against the baseline | [README, How fast is it](../../../README.md#how-fast-is-it) |
| Which targets were missed | [README, Targets that were missed](../../../README.md#targets-that-were-missed) |
| What clients notice | [COMPATIBILITY](../../../COMPATIBILITY.md#what-changed-for-clients-since-the-release) |
| Which packages are in the code | [HANDOFF](../../../HANDOFF.md#packages) |
| What is still open | [NEXT](../../NEXT.md) |
| How each gate works | [VERIFICATION](../../../VERIFICATION.md#the-gates) |

## Background of the figures

* The baseline was measured over HTTP on an idle machine with 4 virtual cores at 2.30 GHz and 16 GB of memory.
* The later figures come from the engineer of each package. The machine was shared with other work, and most requests were sent inside the process, without a network connection. Compare orders of magnitude, not percentages.
* The corpus is synthetic: chat messages with 512-dimension vectors, 67,764 of them ("full") or 6,750 ("small"). See [the benchmarks](../../../benchmarks/README.md#chat-corpus-query-shapes-overlapping-requests-and-large-edits).
* The plan asks for a gate with committed raw results after each round (`round-N/`). Only the baseline and the report on reader processes have them.

## Further measurements that no other document holds

| Package | What | Result | Corpus |
| --- | --- | --- | --- |
| P15 | Peak memory of large filter writes | 1,584 to 74 MB | full |
| P23 | Batch writes beside a searching client, rows per second | 302 to 431 (full), 210 to 297 (small) | both |
| P23 | One-attribute `patch_by_filter`, time under the lock per row | 0.95 to 0.42 ms | full |
| P32 | Comparison of all vectors in memory, cosine, 384 dimensions, median | 50 ms at 50,000 vectors, 101 at 100,000, 194 at 200,000, 375 at 400,000 | generated vectors |
| P32 | The same with 512 dimensions | 94 ms at 50,000, 180 at 100,000, 296 at 200,000 | generated vectors |
| P41 | Upgrade of an index of the previous format beside other writes | 19.5 s, longest wait of a write 67 ms | full |
| P42 | Build of new postings after a change of text options | 98 s in the background; the release took 40 s inside the request | full |
| P73 | p99 of searches that never pause: no samples, 0.1%, 1% | 273 to 274, 285, 427 ms; the 1% run started from 293 | 100,000 vectors, 384 dimensions |
| P74 | Export and import of a namespace | 427 to 537 MB/s out, 8.7 MB/s in | full |
| P74 | p99 of searches beside incremental backups without a pause | 88 to 94 ms over all rounds; in the worst round 35% more | full |

All of them were measured by the package's engineer on the shared machine.
