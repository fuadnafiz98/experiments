# Single-instance roadmap: turbopuffer's design inside one Reef process

> **Closed on 25 December 2026.** Rounds 0 to 5 are done and Rounds 6 to 12 are struck. Nothing in this document is a task any more, and words such as "open", "today" or "proposal" below describe the time when it was written. The only list of open work is [NEXT.md](NEXT.md); its section 3 says what would reopen a struck round.

Status when written, 2026-12-23: proposal. Nothing in this document had been implemented and nothing was measured for it: the machine was in use, so Reef was read, not run. Every Reef-side latency below is a target or a calculation and is marked as such; every turbopuffer number is quoted from the page named next to it.

What this is. `docs/IMPROVEMENT-PLAN.md` (packages P01 to P68, Rounds 0 to 6) removes what an application suffers from today, using the tables Reef already has. This document is the second programme: which parts of turbopuffer's storage and query design make sense for one Python process on one SQLite file, and how to bring them in. It adds packages P70 to P94. It does not change the text, the number or the file ownership of any existing package.

Out of scope by the owner's decision: several regions, replication between regions, a control plane for many tenants, anything that needs a fleet. Staying in Python is decided.

Sources. Two research notes with page-by-page quotes (`.agent/research-engineering.md`, `.agent/research-architecture.md`, not part of the repository), the finished parameter-by-parameter comparison `docs/FEATURE-GAPS.md` (27 gaps, G01 to G27), and the approved plan. The turbopuffer pages are cited as `B/<slug>` for `https://turbopuffer.com/blog/<slug>`, `D/<page>` for `https://turbopuffer.com/docs/<page>` and `V3` for `https://turbopuffer.com/v3`. They were fetched on 2026-12-23; the documentation's roadmap page says "Last updated: December 7, 2026". Not read word for word: the podcast and customer-talk transcripts (keyword extraction only) and one post that links to another site.

Words. *The scan*, *full scale*, *`In 34`* and the sizes S (up to 2 working days), M (3 to 6) and L (7 to 12) mean what they mean in the improvement plan. *Document number* is a compact integer that names one stored version of a document inside one namespace (section 3, P77). *Block* is an immutable binary value of some tens of kilobytes holding numpy arrays. *Tail* is the small set of row-level entries for documents written since the last block build.

---

## 1. What turbopuffer is underneath, and what Reef is today

| Layer | turbopuffer (source) | Reef today (code) |
| --- | --- | --- |
| Storage | Object storage is the source of truth; each namespace is a prefix holding a log-structured merge tree; "LSM 101", "the simplest tiered compaction", blocks of about 128 KB (B/turbopuffer, B/video-andy-pavlo-cmu). Since version 3 the data is columnar, "struct-of-arrays layout", with Constant, Dictionary, Run-Length and Frequency encodings (V3). | One SQLite file in write-ahead-log mode (`reef/store.py:324`). A document is one JSON body in `payloads`, named per namespace by `docs(name, key, pid)` (`reef/store.py:44-51`). Every derived table is keyed by the document's text key; there is no compact integer identity. |
| Write path | Concurrent writes are coalesced into one log entry: "we'll coalesce them into a buffer, and then we'll commit them to object storage ... commit a file and then commit it into a manifest with compare and swap"; "we will never acknowledge a write to the writer until it's been acknowledged by S3" (B/video-andy-pavlo-cmu). Published: p50 165 ms, p90 248 ms, p99 850 ms per 512 kB batch; 10k writes/s at 32 MB/s per namespace (D/performance, D/limits). | One request is one SQLite write transaction (`reef/store.py:347-361`); every derived index is updated inside it (`reef/index.py:125`). One write lock for the whole file. `PRAGMA synchronous` is never set, so the durability point is the build default. Ingest is about 1,000 documents per second (README). |
| Indexing | Asynchronous: "After data is committed to the log, it is asynchronously indexed ... Any data that has not yet been indexed is still available to search, with a slower exhaustive search" (D/architecture). A queue schedules the work and "is not part of the write path" (B/object-storage-queue). Writes are refused with 429 when unindexed data exceeds 2 GB or 1 million rows (D/write). | Synchronous for attributes, ordered values and text postings. Vector training and migration run after the commit on the caller's thread (`reef/store.py:362-367`); the plan's P24 moves them to a worker. No tail to scan, which is an advantage to keep. |
| Vector index | A centroid tree derived from SPFresh, "100x branching factor between levels", clusters of about 100 vectors stored contiguously; a 1-bit code per dimension (RaBitQ) beside the full vector; the error bound selects what to rerank: "less than 1% of data vectors in the narrowed search space need to be reranked" (B/ann-v3). Rescoring depth adapts per query: median 24 vectors, p99 97 at top 10 on 50M vectors (B/dynamic-vector-rescoring). Clusters are split and merged incrementally, "it doesn't need to be periodically rebuilt" (B/native-filtering). | A flat list of at most 4,096 centroids, `2 * sqrt(n)` (`reef/ivf.py:17-21`); one SQLite row per float32 vector (`reef/ivf.py:23-26`); a full retrain when the column grows fourfold (`reef/ivf.py:186-188`). No quantisation. Up to 100,000 vectors the answer is an exact scan (`reef/ann.py:28-32`); above, 8% of clusters are probed through a join that costs about four times the sequential scan per vector (`reef/ann.py:33-41`). |
| Filtered vector search | "Find the nearest clusters that contain at least one match; Evaluate matching candidates from those clusters"; attribute index keyed `(attribute_value, cluster_id)` with bitmaps of local ids, plus a per-cluster summary (B/native-filtering). The recall target holds "including filtered queries" (B/continuous-recall). | Score the probed vectors, fetch payloads in distance order, test the filter in Python on each row, widen, and give up to a full scan after 20,000 rows (`reef/ann.py:268-300`, `reef/config.py:51`). |
| Full text | Postings in blocks: "posting list blocks at a fixed target size of ~256 postings", bit-packed, with a maximum score per block; 9.9 times smaller than the first design (B/fts-v2-postings). Block-max MAXSCORE evaluated a window at a time (B/fts-v2-maxscore). Published: 5M documents, top 100, 3 to 7 ms (B/fts-v2); 1M documents warm p50 13 ms (D/performance). A positional index for phrases and proximity is in beta (D/fts, D/roadmap, November 2026). Regex and glob use a trigram index (B/video-andy-pavlo-cmu, D/filtering). | One row per posting with the text key in it (`reef/text_index.py:39-45`); no blocks, no maxima, no pruning. Above 500,000 postings a document-at-a-time merge in Python (`reef/text_index.py:29`, `:373-399`). No positions. Regex, glob and fuzzy read every text (`reef/filters.py:219-241`). |
| Filters, counts, ordering | "building a bitmap, which is an intersect (AND) or union (OR) of the bitmaps representing which documents match each filter"; "Unfiltered counts just read index statistics, and most filtered counts can popcount a bitmap"; grouped count over 10M documents 26,082 ms to 521 ms (V3). A permission filter with thousands of ids: 220 ms to 47 ms (B/zero-cost). | Equality postings as Python sets of text keys; the planner gives up above 1,024 keys or a quarter of the namespace (`reef/attributes.py:28`, `:129-211`, `reef/config.py:52`). The plan's P21 replaces this with a predicate evaluated inside SQLite. |
| Query execution | "every turbopuffer query will execute through an end-to-end vectorized pipeline"; "doing more work, predictably, is faster than doing less work, unpredictably" (B/fully-vectorized-search-engine). | Lists of row dictionaries; index paths are special cases tried in a fixed order (`reef/source.py:232-254`). |
| Caching | Memory, then NVMe, then object storage; cold query about 500 ms to 1 s, warm about 10 to 20 ms; a warm hint answers 202 at once (p50 1 ms) and warms in the background (D/architecture, D/warm-cache). A cold query "does not need to load the entire namespace into cache". Pinning reserves an always-warm node (D/pinning). | A new SQLite connection per transaction (`reef/store.py:369-376`), so SQLite's own page cache dies with the request and only the operating system's cache persists. The warm hint reads every document body inside the request, under admission (`reef/api.py:565-575`). Pinning decodes the whole namespace into Python rows (`reef/readers.py:118-200`). |
| Consistency | Strong by default: "if you perform a write, a subsequent query will immediately see the write" (D/architecture), at the cost of a check against object storage on each query: "a millisecond or less actually servicing the query, and 10 milliseconds going to S3" (B/video-andy-pavlo-cmu). Eventual consistency is an option. | Every read is one committed SQLite snapshot; a multi-query runs on one snapshot; no floor. Stronger than the reference and free. |
| Quality control | "automatically samples 1% of all queries to measure the accuracy of the vector index in production", target "90-95% recall@10 for all queries (including filtered queries)" (B/continuous-recall). New engines shadow production queries before they are enabled (V3). | Recall is measured on request only (`reef/recall.py:63-131`); no recall metric (`reef/metrics.py:27-36`). The differential harness of P02 compares paths in tests, not in production. |
| Branching | "a constant-time operation that creates a new namespace sharing the parent's underlying storage" (B/reinforcement-learning-sid-ai); p50 440 ms whatever the size (D/branching). | One `docs` row is copied per document and every derived index row is cloned (`reef/store.py:540-557`, `reef/index.py:210-222`): linear in the namespace. |

The one-sentence reading: turbopuffer is a search engine made of large immutable blocks of arrays, addressed by compact document numbers, built in the background from a small fresh tail, and read by code that works on whole arrays. Reef is a correct row-at-a-time engine over B-trees keyed by text. Everything in this roadmap follows from moving Reef, index by index, to "blocks of arrays plus a tail", inside the SQLite file it already has, while the scan stays the oracle.

What already matches and needs nothing: strong consistency, atomic batches, conditional and filter writes, admission (16 slots per namespace, 800 ms wait, two slots for exact vector search; `reef/admission.py:9-44`), namespaces as cheap units, online backup of the whole file, roles by key.

---

## 2. Every technique and feature found

Verdict: ADOPT as is, ADAPT (the "how" is in the package), SKIP (with the reason). "Lands in" names an existing package, a proposed addition to one, or a new package.

### 2.1 Storage and identity

| # | Technique (source) | Verdict and reason | Benefit for an application | Size | Lands in |
| --- | --- | --- | --- | --- | --- |
| T01 | Compact, sortable document numbers; do not key data by the vector index address (B/rip-vector-database, B/fts-v2-postings) | ADAPT: a per-namespace integer per stored version; Reef already keeps cluster membership apart | Precondition of bitmaps, packed postings, contiguous vectors | M | P77 (takes over the first half of P67) |
| T02 | Immutable blocks plus a small write buffer, merged in the background (B/turbopuffer, B/video-andy-pavlo-cmu) | ADAPT: blocks are rows of one SQLite table, shared by reference; SQLite stays the transaction engine | Smaller file, faster index reads, cheap branches, cheap incremental backups | L | P77 |
| T03 | Object storage as the source of truth, manifest with compare-and-swap, 128 KB range reads | SKIP: needs object storage; SQLite gives atomic commits locally | none on one machine | | |
| T04 | Columnar attributes with constant and dictionary encoding, compute on compressed data (V3) | ADAPT: a numpy array per attribute by document number; run-length and frequency encodings are not worth it at this scale | Group counts, filtered ordering, aggregates and boosted ranking in milliseconds | L | P84 |
| T05 | One posting format for text, filters, prefix and infix lists (B/fts-v2-postings) | ADOPT: one block codec, with and without weights | Less code, one verifier | in P77 | P77, used by P79, P81, P87, P88 |
| T06 | Dense values as bit sets ("dynamic bit-set encoding for high-frequency terms", D/roadmap, January 2026) | ADOPT inside the codec | Common filter values cost one bit per document | in P79 | P79 |
| T07 | Bit-packing with SIMD, 741M postings decoded per second | SKIP: needs native code. The smallest fitting integer type and zero-copy decoding get most of the size win | | | |
| T08 | Vectors stored in the declared element type (f16 halves, i8 quarters the bytes; D/performance) | ADOPT in the vector blocks; today everything is float32 (`reef/ivf.py:72-74`) | Half or a quarter of the vector bytes | in P80 | P80 |

### 2.2 Vector search

| # | Technique (source) | Verdict and reason | Benefit | Size | Lands in |
| --- | --- | --- | --- | --- | --- |
| T10 | Cluster-contiguous storage (B/ann-v3, B/dynamic-vector-rescoring) | ADOPT: one or a few blocks per cluster | A probe is a few sequential reads instead of thousands of point lookups | L | P80 (replaces the trigger-only P64) |
| T11 | 1-bit codes with an error bound, full-precision rerank (B/ann-v3) | ADAPT: sign code of the rotated residual, estimate by AND and popcount in numpy, bound calibrated per column and watched by the recall sampler | The first pass touches 32 times fewer bytes and fits in memory | in P80 | P80 |
| T12 | Dynamic rescoring from the bounds (B/dynamic-vector-rescoring) | ADOPT with T11 | Few vectors read from disk for easy queries, enough for hard ones | in P80 | P80 |
| T13 | Float32 scoring with an exact re-check ("napkin math", B/video-andy-pavlo-cmu) | ADOPT: already the stated follow-up of P32's abandon rule | Exact scan close to memory speed | S | P32 follow-up, unchanged |
| T14 | Unclustered buffer searched exhaustively until indexed (B/video-trillion-scale-search) | ADOPT: the vector tail | Fresh vectors are found by the next query | in P80 | P80 |
| T15 | Incremental split, merge and reassignment (SPFresh) | ADAPT: 2-means on one cluster, reassign neighbours, no global retrain | Index cost follows the writes, not the namespace | M | P83 |
| T16 | Target cluster size instead of a fixed formula | ADAPT: aim at 512 vectors per cluster; today `2 * sqrt(n)` capped at 4,096 gives 2,400 per cluster at 10M | Smaller probes | in P83 | P83 |
| T17 | Centroid tree with 100-way branching | SKIP below about 10M vectors per namespace: scoring 20,000 centroids is one small matrix product | | | P93 on evidence |
| T18 | Random sharding over 256 machines, scatter-gather | SKIP: fleet | | | |
| T19 | AVX-512 popcount kernels | SKIP: native code; `numpy.bitwise_count` (numpy 2, pinned 2.3.5) is the kernel | | | |
| T20 | Filter-aware search: nearest clusters that contain a match, bitmaps per cluster (B/native-filtering) | ADAPT: one in-memory array `cluster_of[document number]` and the filter's match set give matches per cluster by one count; no per-value-per-cluster keys to maintain | Permission-filtered vector search keeps its recall and its speed at any selectivity | L | P82 |
| T21 | Planner chooses filter-then-score or score-then-filter (B/video-andy-pavlo-cmu) | ADOPT: with a match set the exact match count is known before the choice | Tiny result sets are answered exactly | in P82 | P82 |

### 2.3 Full text and patterns

| # | Technique (source) | Verdict and reason | Benefit | Size | Lands in |
| --- | --- | --- | --- | --- | --- |
| T30 | Posting blocks with a maximum per block (B/fts-v2-postings) | ADAPT: 4,096 postings per block instead of 256, because a numpy call costs about a microsecond; store maximum term frequency and minimum length so the bound holds for any corpus statistics | Postings at least 8 times smaller; whole blocks skipped | L | P81 (takes over the second half of P67) |
| T31 | Block-max MAXSCORE, a window at a time (B/fts-v2-maxscore) | ADOPT: each step is a whole-array operation on one term, which is what numpy is good at; it is rank-safe, as Reef's exact contract requires | Long agent-written queries stop costing in proportion to their stop words | in P81 | P81 |
| T32 | Ranking by attribute as one more clause of the plan (B/rank-by-attribute) | ADAPT: on one machine every document's formula can be evaluated on the column in one pass, then the engine re-scores the few that can reach the page | Boosted rankings in tens of milliseconds instead of a read of every row | M | P85 (replaces the trigger-only P63) |
| T33 | Token positions for phrases and proximity (D/fts, D/roadmap November 2026, beta, request syntax not public) | ADAPT: positions as a parallel block per term; phrase queries answered from them; proximity when the syntax is published | Quoted phrases without reading candidate documents | L | P87 |
| T34 | Trigram index for regex, glob, fuzzy; start-anchored glob as a range scan (B/video-andy-pavlo-cmu, D/filtering) | ADOPT for attributes that carry the schema flags | Pattern filters stop being linear | L | P88 (promoted from P68) |
| T35 | Prefix queries from the term dictionary | ADOPT | covered | | P31 (existing), then P81 on blocks |
| T36 | New tokenizers, highlighting, `k3`, `ContainsAnyToken`, fuzzy | present in Reef (`docs/FEATURE-GAPS.md` section 2) | | | none |

### 2.4 Filters, counts, ordering, execution

| # | Technique (source) | Verdict and reason | Benefit | Size | Lands in |
| --- | --- | --- | --- | --- | --- |
| T40 | Filter evaluation as bitmap algebra, a page at a time (V3, B/zero-cost) | ADOPT: sorted arrays and bit sets of document numbers, numpy set operations, no candidate cap | A permission list of thousands of ids costs milliseconds | L | P79 |
| T41 | Counts from statistics and popcount (V3) | ADOPT | Totals and facets beside every search | in P79 | P79 |
| T42 | Batched iterators (B/zero-cost) | ADOPT as a rule: no per-document Python on a path whose length grows with the namespace | | rule | all of Rounds 7 to 11 |
| T43 | Dynamic threshold filter for order-by (V3) | ADAPT for the filtered case only: partial selection on the column under the match set. Unfiltered order walks an index already (`reef/ordered.py:246`) | Filtered "top by attribute" | in P84 | P84 |
| T44 | Vectorised operators exchanging batches (B/fully-vectorized-search-engine) | ADAPT, not a rewrite: one batch type (document numbers, columns, scores) used by the block paths; the row engine stays as fallback and oracle | Concurrent queries use more than one core, because numpy releases the interpreter lock | in P79 | P79, then every block path |
| T45 | Concurrent fetch of statistics, postings and filter data; speculation | SKIP: it hides 100 ms object-store round trips; local reads take microseconds | | | |

### 2.5 Writes, consistency, operations

| # | Technique (source) | Verdict and reason | Benefit | Size | Lands in |
| --- | --- | --- | --- | --- | --- |
| T50 | Acknowledge only after the durable commit (D/architecture) | ADOPT: set `synchronous=FULL` explicitly and test it with kills | An acknowledged write survives a crash, by statement and by test | S | P70 |
| T51 | Group commit (D/concepts, B/object-storage-queue) | ADAPT: the open transaction is handed from writer to waiting writer, one savepoint each, one commit for all | Many small writers are not limited by one disk flush each | M | P86, only if measured |
| T52 | Strong consistency by default, eventual as an option | ADOPT as is; Reef is stricter and has no floor. `max_staleness_seconds` stays accepted without effect | | | none |
| T53 | Asynchronous indexing over a searched tail (D/architecture) | ADAPT: row-level tail written in the transaction, blocks built by the worker; a reader's snapshot sees blocks and tail consistently, so there is no replay | Writes cost the tail only; freshness is immediate | in P77 | P77, P89 |
| T54 | Indexing queue: first in first out, at-least-once, resumable (B/object-storage-queue) | ADAPT the semantics, SKIP the object-store file: the worker of P24 with a durable per-namespace watermark | A crash loses at most one step | in P77 | P24 (existing), P77 |
| T55 | Backpressure when the unindexed backlog passes 2 GB or 1M rows (D/write) | ADAPT: 429 with `Retry-After` on tail size | A bulk load cannot outrun the indexer unnoticed | in P76 | P76 |
| T56 | `unindexed_rows`, `index.status` (D/metadata) | ADOPT (G08) | Import scripts can wait for the index | S | P72 |
| T57 | Conditional writes, patch and delete by filter | present | | | P15 (existing) |
| T58 | Branch as a metadata update (B/video-trillion-scale-search) | ADAPT in two steps: index blocks shared by reference (P90); the per-document `docs` row is still copied. Constant time needs layered namespaces | Branch per test, per agent run | M | P90; P93 on evidence |
| T59 | Server-side copy at 72 MB/s; export by paging; backups by scheduled copy (D/limits, D/export, D/backups) | ADAPT: a snapshot-consistent export and import command, incremental backup into a content-addressed chunk directory that any sync tool can ship to object storage | Small, frequent, restorable backups; a portable copy of a namespace | M | P74 |
| T60 | Cache tiers with read-through and write-through; warm hint returns at once (D/architecture, D/warm-cache) | ADAPT to two tiers: decoded arrays in process memory under a byte budget; the file through the operating system's cache with memory mapping. The object-storage tier is skipped | First query after a restart under a second; idle namespaces hold no memory | M + S | P78, P72, P70 |
| T61 | Pinning: reserved, always warm (D/pinning) | ADAPT: exempt from eviction, loaded at start and after each block build | Predictable latency for the few hot namespaces | in P78 | P43 (existing), P78 |
| T62 | Continuous recall measurement on 1% of live queries, with thresholds (B/continuous-recall) | ADOPT | A drop in vector quality is seen by the operator, not by users | M | P73 |
| T63 | Closed loop: no tuning knobs ("We prioritize consistent, accurate results over configurable performance optimizations", D/tradeoffs) | ADAPT: probe depth per column follows the sampled recall | `REEF_ANN_PROBES` stops being something to guess | in P73 | P73 |
| T64 | Shadowing production queries before enabling a path (V3) | ADOPT in small: sampled queries of a new exact path are re-run on the old path at low priority and compared | A wrong fast path is caught on real traffic | in P73 | P73 |
| T65 | Napkin math before profiling; every line of complexity earned (B/video-andy-pavlo-cmu, B/video-trillion-scale-search) | ADOPT as the sequencing rule and as a benchmark that prints model against measurement | No package starts without a measured gap | M | P75 |
| T66 | Per-namespace admission | present | | | P11 (existing) |
| T67 | Limits: 64 MiB allocated per query, size limit per namespace (D/limits, D/errors) | ADAPT: a per-query byte budget on every path; optional quotas per key prefix with the documented error text | One query or one tenant cannot take the instance down | M | P76 |
| T68 | Per-namespace metrics | ADAPT: rows, bytes, tail size, index state, recall, cache bytes, bounded in label count | Operable without a shell | in P76 | P76 |
| T69 | Audit log (D/audit-logs), dashboard | ADAPT small, on request | | M | P94 |
| T70 | Encryption without an indexing penalty (D/encryption) | ADAPT later: blocks are the unit that makes encrypting an index affordable (one sealed value per block, not per row). Key management services: SKIP | Encrypted namespaces stop being scan-only | L | P91 on evidence |
| T71 | Native embedding overlapped with query planning; cache of repeated texts (B/native-embedding) | Cache and "each text once": P14. Calls outside the slot: P43. Proposed addition to P43, inside its own files: issue the model groups of one request concurrently (`reef/models.py:351-366` embeds them one after another) | Hybrid search waits for the slowest provider call, not the sum | S | P14, P43 (addition) |
| T72 | Sharding of one namespace | SKIP further work: it exists to pass one machine's size (`reef/layout.py:42-46` keeps the accepted form) | | | |
| T73 | Sparse vectors and late interaction with a candidate index (D/roadmap April and June 2026) | Present as exact scoring. ADAPT later: sparse postings in the block codec with a maximum weight per block | Sparse search above a few hundred thousand documents | L | P92 on evidence |
| T74 | Fleet control plane, autoscaling, read replicas, private networking, regions | SKIP: fleet | | | |

### 2.6 API surface that appeared after the pinned reference

All from `docs/FEATURE-GAPS.md`, which was finished when this was written.

| # | Item | Verdict | Size | Lands in |
| --- | --- | --- | --- | --- |
| G01 | `order_by` alias of `rank_by`, 422 when both are set | ADOPT; current documentation and clients use it in every ordered query | S | P71 |
| G03 | Role table (`write` may delete a namespace, patch metadata, warm) | ADOPT | S | P71 |
| G04, G05 | 408 for a timed-out query, 413 for a body over the limit | ADOPT behind a setting first (owner decision 5) | S | P71 |
| G06, G12 | `help_url` in errors; `limit: 0` | ADOPT | S | P71 |
| G09 | v1 encryption form on the metadata `PATCH` | ADOPT | S | P71 |
| G02 | `explain_query` returns the real plan | covered | | P21 (existing) |
| G07, G15, G23 | Provider 502 and 504 with `Retry-After`; retry hints on 429; hosted model names | covered or proposed additions inside the owning package | | P14, P11 (existing) |
| G08, G10, G13 | `unindexed_rows`; `progress_percent`; warm hint answers 202 at once | ADOPT | S | P72 |
| G16 | Positional index | ADAPT | L | P87 |
| G17 | Trigram index, prefix range scan | ADOPT | L | P88 |
| G18 | Memory bound per query | ADAPT | in P76 | P76 |
| G19 | Automatic recall monitoring | ADOPT | M | P73 |
| G20 | Backpressure by backlog | ADAPT | in P76 | P76 |
| G14, G21, G22 | 409 during index build; eventual consistency; Read Committed filter writes | stay as documented differences, or are P15 | | none |
| G25 to G27 | Cross-region copy, key management services, replicas; other clients' conformance | SKIP; the clients' conformance is a later test job in new files on the harness P02 provides | | none |

---

## 3. New packages

Conventions. Everything section 3 of the improvement plan says about lanes, switches, fallback, thresholds as settings, accounting, proof of equality, size and abandon applies. Additional rules for Rounds 7 and later:

- **Block rule.** A block path may answer a request only when the namespace's blocks of the kinds it reads are marked `ready` in `block_state` (P77) and its switch is not in `index_settings.disabled`. Otherwise the request takes exactly the path it takes at the end of Round 5.
- **Order of entry.** From Round 7 on a block path stands in front of the row path it replaces (this is the one deliberate difference from the plan's entry rule, which keeps new paths behind old ones). It is allowed in front only after the shadow comparison of P73 has run on it with zero differences for the round's gate.
- **Accounting.** A block path reports the billing and `exhaustive_search_count` values of the path it replaces, computed the same way (the scan's totals through `account_scan()`, or the fetched documents' sizes from their record headers).
- **The engine ranks.** A block path selects candidates; the existing engine computes every returned score, distance, group label and aggregate value from those candidates, as the text and vector paths do today (`reef/text_index.py:402-435`, `reef/ann.py:182-197`). Where a block path prunes by score it keeps everything within a relative margin of 1e-9 of its threshold, so a difference in the last bits between numpy and the engine can never drop a row.
- **No per-document Python** on any block path whose length grows with the namespace.
- **Approximate search** keeps its place: only above `REEF_ANN_EXACT_BELOW`. There the proof of equality is replaced by a recall floor that P73 measures continuously.
- **"Today" values.** Every acceptance number below is a target. The value before the package is recorded by P75 (or by P01 for packages that join Rounds 1 to 5) before work starts; a target that the measured "before" already meets closes the package.

### Packages that join the existing rounds

#### P70 (Round 1, lane B, after P15). A write is durable when it is acknowledged; connections stop starting cold

*Goal and acceptance.* (a) 100 runs that kill the server process with signal 9 at a random moment while 10,000 single-row writes are acknowledged: after restart every acknowledged row is present and `python -m reef.index_cli verify` passes. (b) The question of the plan's section 5, "Does every query pay for a cold connection?", is closed with the setting it calls for: on P01's five benchmark operations and `ann_10`, no p50 is worse than before and the probe-heavy statement improves by the amount P01 measured, or the pool is dropped and only the pragmas ship.

*Cause lines.* turbopuffer: "If a write returns successfully, data is guaranteed to be durably written to object storage" (D/architecture). Reef sets `journal_mode=WAL` (`reef/store.py:324`) and never `synchronous`; every transaction opens a new connection (`reef/store.py:369-376`) with an empty 2 MB page cache and no memory mapping.

*Design.*
1. `PRAGMA synchronous=FULL` on every write connection, next to the existing pragmas (`reef/store.py:353-356`). The README states the durability point: an acknowledged write is in a flushed frame of the write-ahead log on the one disk; a disk loss is answered by backups (P74).
2. Settings `REEF_SQLITE_MMAP_BYTES` (default from P01's measurement, 0 keeps today) and `REEF_SQLITE_CACHE_KIB`.
3. Only if P01 shows a gain: a pool of up to `REEF_READ_CONNECTIONS` read connections, each returned after `ROLLBACK`; a connection that saw an error is closed. The interrupt registry of P11 registers the connection per query, not per connection lifetime.

*Fallback, equality.* No query path changes; the suite and the locked responses must be identical.

*Files.* `reef/store.py`, new `tests/test_durability.py`. The README sentence goes to P13, which owns that file in Round 1.

*Tests.* The kill loop above in a subprocess; a pooled connection never serves a snapshot older than a commit that finished before the query began (1,000 write-then-read pairs from different threads); an interrupted query does not poison the next user of its connection.

*Abandon.* The pool, if any test of snapshot freshness fails or P11's interrupt cannot be made safe on reused connections; items 1 and 2 stand.

*Size.* S. *Depends on.* P01 (measurement), P11, P15 (same file, same lane).

#### P71 (Round 1, lane A, after P13). Requests written from today's documentation work

*Goal.* The requests of G01, G03, G06, G09 and G12 answer as documented; G04 and G05 do so when `REEF_REFERENCE_STATUS=1`. Acceptance: a test per item; the current official Python client's ordered-query, lookup, pagination and export examples run unchanged against Reef.

*Design.* `order_by` is accepted wherever `rank_by` is, rewritten to `rank_by` before validation, and a body with both answers 422 `duplicate field rank_by` (today 400, `reef/query.py:25-37`, `:409-410`). The role table follows D/api-overview: `write` may delete a namespace, patch metadata and send a warm hint (`reef/access.py:52-61`). `limit: 0` returns no rows and the usual envelope (`reef/query.py:103`). Errors may carry `help_url` pointing at Reef's own documentation anchors (`reef/api.py:56`). The metadata `PATCH` answers the v1 encryption form (`reef/api.py:548`). With the setting: a query over its time limit answers 408 `Request timed out.` instead of 503 (`reef/api.py:372-375`) and a body over the limit 413 instead of 400 (`reef/api.py:107-110`). The default stays 503 and 400 because P02's deadline pass and P11's acceptance are written against 503.

*Files.* `reef/query.py`, `reef/access.py`, `reef/api.py`, `COMPATIBILITY.md`, new `tests/test_reference_parity.py`.

*Tests.* One per item; the differential families of P02 run once with `order_by` substituted for `rank_by` and must give identical responses.

*Abandon.* None. *Size.* S. *Depends on.* P13 (same files, same lane).

#### P72 (Round 3, lane A, after P31). The warm hint answers at once; metadata says how far the index is

*Goal and acceptance.* `GET .../hint_cache_warm` answers 202 in at most 5 ms at p99 without taking an admission slot (reference: p50 1 ms, D/warm-cache; today it reads every document body under admission with the weight of a full scan, `reef/api.py:565-575`). 1,000 hints for one namespace within a second cause one warm run. After a restart and one hint, `ann_10` and `bm25_sentence` at full scale answer within 1.5 times their warm time. Metadata carries `index.unindexed_rows` while `status` is `updating`; a running copy reports `progress_percent`.

*Design.* New module `reef/warm.py`: a de-duplicating set of namespace names and one daemon thread started and stopped with the application. A warm run opens a read transaction and (1) asks the vector cache of P32 to load each vector column through its public loader, (2) touches the index pages of the namespace with range counts over `attrs`, `ordered`, `postings` and `text_lengths` restricted to the name, which brings them into the operating system's cache without decoding a document. It never reads `payloads`. It yields between steps when queries wait. `index_status` (`reef/api.py:126-130`) adds `unindexed_rows` from the worker's backlog (P24) and the builders of P41. `reef/operations.py:92`, `:164-166` add `progress_percent` where the operation knows its total.

*Fallback, equality.* A warm run changes no data. A failure is logged and counted, never returned.

*Files.* `reef/warm.py` (new), `reef/api.py`, `reef/operations.py`, new `tests/test_warm_hint.py`, `tests/test_operability.py` is not edited (lane B owns it in other rounds).

*Abandon.* If the page touching does not bring the first query within twice its warm time, keep the 202 and the vector cache load and drop item (2).

*Size.* S. *Depends on.* P24, P32 (the loader; used, not edited).

#### P73 (Round 4, lane B, after P42). Continuous recall, a closed loop on probe depth, and shadow comparison

*Goal and acceptance.* (a) With probing forced to one cluster on the independent Gaussian corpus (100,000 vectors of 384 dimensions, where default probing measured 0.31 recall at 10, `reef/config.py:45-48`), the low-recall counter and the log warning appear within 200 approximate queries at the default sampling rate raised to 1 in 4. (b) With the loop on, the rolling recall at 10 of that column reaches at least 0.90 within 2,000 queries, or the column is switched to the exact scan and the metadata and a metric say so. (c) At a sampling rate of 1%, the p50 and p99 of `ann_10` rise by at most 2%. (d) A planted fault in a path under shadow comparison raises the mismatch counter within 500 sampled queries.

*Cause lines.* turbopuffer: "automatically samples 1% of all queries to measure the accuracy of the vector index in production"; "90-95% recall@10 for all queries (including filtered queries)" (B/continuous-recall); "currently the configuration is hardcoded for this recall" (D/limits). Reef: `reef/recall.py:63-131` on request only; a fixed probe share (`reef/config.py:49-50`).

*Design.* New module `reef/sampler.py`.
1. *Sampling.* Where `ann.select` returns an approximate answer (`reef/ann.py:229-266`), with probability `REEF_RECALL_SAMPLE` (default 0.001: at 0.01 the p99 of searches without a pause rose by a third) it records (namespace, index identity, namespace revision of P15, column, query vector, filters, k, returned ids) in a bounded queue of 256; a full queue drops the sample and counts it.
2. *Measuring.* A worker job (P24) that runs only while no query waits for a slot: in a read transaction, if the namespace's revision still equals the recorded one, it computes the exact answer with the same filters through the function the recall endpoint uses (`reef/recall.py:171-182`) and takes recall = found among truth / min(k, size of truth). A sample whose revision moved is counted as stale and skipped. Each measurement has a time budget; an overrun is counted.
3. *Reporting.* Metrics: `reef_ann_recall` (histogram, buckets from 0.5 to 1.0), `reef_ann_recall_rolling` (gauge for the 100 most active columns, the rest summed), `reef_ann_recall_low_total` (samples under `REEF_RECALL_FLOOR`, default 0.90), `reef_ann_recall_samples_total` with a `result` label (measured, stale, dropped, overrun). One log warning per column per ten minutes when the rolling mean of at least 20 samples is under the floor.
4. *Closed loop* (switch `recall-loop`). A table `ann_tuning(name, col, probes, updated)`; when the rolling mean is under the floor the column's probe count is multiplied by 1.5, when it has been above 0.98 for 200 samples it is multiplied by 0.9, within `min_probes` and the share above which `ann.py` scans exactly anyway (`reef/ann.py:33-41`). `REEF_ANN_PROBES`, when set, wins.
5. *Shadow.* For each path name listed in `REEF_SHADOW_PATHS`, a sampled request that the path answered is replayed by the same worker job with the path in `disabled`, at the recorded revision; the two response texts are compared as P02 compares them. `reef_shadow_compared_total{path}` and `reef_shadow_mismatch_total{path}`; a mismatch logs the request.

*Fallback, equality.* Sampling copies references and returns; it cannot change an answer. The loop changes only how many clusters an approximate search probes, never an exact search.

*Upgrade.* One `CREATE TABLE IF NOT EXISTS`; an older build ignores it.

*Files.* `reef/sampler.py` (new), `reef/recall.py`, `reef/ann.py` (the hook and the probe lookup), `reef/metrics.py`, `reef/worker.py`, new `tests/test_recall_sampler.py`.

*Abandon.* If (c) fails at 1%, sample 0.1% and report. The loop is dropped if it oscillates (more than four changes of direction in 2,000 queries on either benchmark corpus); reporting stands alone.

*Size.* M. *Depends on.* P15 (revision), P24 (worker), P32.

#### P74 (Round 5, lane B, after P52). Export and import of a namespace; incremental backups that any tool can ship off the machine

*Goal and acceptance.* (a) `python -m reef.export dump <namespace>` writes newline-delimited JSON from one read snapshot at 30 MB/s or more (reference server-side copy: 72 MB/s, D/limits); `load` of that file into an empty namespace followed by `dump` gives a byte-identical file. (b) An incremental backup taken with no write since the previous one stores no chunk. After writes to 1% of the documents of the full-scale database it stores at most 30% of the file's bytes (target; the "before" is a full copy). (c) Every backup generation restores to a file that passes `PRAGMA integrity_check` and the index verifier. (d) A backup beside 8 queries per second raises their p99 by at most half.

*Cause lines.* turbopuffer has no automatic backups; it documents scheduled copies and "branch the namespace first, export the branch, then delete it" (D/backups, D/export). Reef: a whole-file snapshot with an integrity check (`reef/backup.py:21-30`, `:51-73`), every time the whole file, which is 4 to 12 times the data.

*Design.*
1. `reef/export.py`. `dump`: one read transaction; first line `{"schema": ..., "distance_metric": ..., "format": 1}`; then one document per line taken from the stored body without decoding it where the body format allows. `load`: batches of 500 through `Store.write`, so every index is built by the normal path. No branch is needed for consistency: the read transaction is the snapshot.
2. `reef/chunkstore.py`. A backup directory holds `chunks/<first two hex digits>/<sha256>` and `manifests/<time>.json`. A backup takes the existing snapshot into the staging file (unchanged code), then cuts it into 64 KiB chunks, writes the chunks that are not present, and writes a manifest listing the digests in order, the size, the SQLite page size and the result of the integrity check. `restore <manifest>` concatenates and verifies; `prune --keep N` deletes manifests and unreferenced chunks. Chunks are immutable and named by content, so shipping the directory to object storage with any synchronising tool is incremental by construction and needs no code in Reef. This is turbopuffer's "immutable files plus a manifest" on a small scale.
3. A documented schedule recipe (README).

*Fallback, equality.* Nothing on the query or write path changes. The existing whole-file backup stays the default command.

*Files.* `reef/export.py` (new), `reef/chunkstore.py` (new), `reef/backup.py`, `README.md`, new `tests/test_export.py`, new `tests/test_incremental_backup.py`.

*Abandon.* If (b) stores more than 60% after 1% of writes, row-level B-trees keyed by text scatter changes over the whole file; keep export and the chunk format, say so in the README, and revisit after P89, when most of the file is immutable blocks.

*Size.* M. *Depends on.* P52 (same lane, README).

### Round 7: measure the second programme, and lay its foundation

#### P75 (lane A). Benchmarks for the single-instance shapes, and the model each must meet

*Goal.* Every acceptance number of P76 to P90 has a script and a recorded "before" on an idle host, and each has a napkin-math model next to it. Acceptance: the report lists, for each of eight primitives, the modelled and the measured cost and flags every gap above tenfold ("if that gap is off by an order of magnitude ... either there's a massive opportunity to improve the system or there's a bug in your understanding", B/video-andy-pavlo-cmu); the block sizes and thresholds proposed in P77 to P88 are replaced by the measured optimum.

*Design.* New directory `benchmarks/engine/`.
1. `napkin.py`, no server: bytes per second of reading 64 KiB and 1 MiB values from SQLite with and without memory mapping, and partial reads through incremental blob access; `numpy.frombuffer` plus a float32 matrix-vector product per million rows at 384, 768 and 1,024 dimensions; AND plus `bitwise_count` per million 768-bit codes; set union and intersection of sorted uint32 arrays of 10^3 to 10^7; a dense accumulator add per million postings; `searchsorted` per million probes; `bincount` per million; one flushed commit (the fsync cost that decides P86).
2. Workloads, each a generator and a driver with the shape of turbopuffer's own harness (V3: fixed 8 queries per second, hot after warm-up, cold after a restart with the page cache dropped; p50, p90, p99; recall at 10 beside latency):
   - W1 many small namespaces: 100,000 namespaces, sizes from 100 to 50,000 rows, 1% of them get 90% of the queries; 200 concurrent writers of 1 to 50 rows with read-your-write checked.
   - W2 permission-filtered search: 1M documents with 1 to 20 group ids out of 10,000 and `is_public` on 5%; `Or(is_public, ContainsAny(groups, U))` with 10, 100, 1,000 and 10,000 ids, selectivity 0.01% to 50%; vector and BM25 forms.
   - W3 hybrid agent search: 1M passages; queries of 2 to 3 and of 15 to 40 terms with stop words; 16 simulated agents.
   - W4 code search: 500,000 chunks with `path`, `repo`, `lang`; glob prefixes, a negated glob keeping 95%, regex with and without three literal characters; branch a 50,000-chunk namespace 100 times and patch 2% of each.
   - W5 vector scale: 1M x 768 and 5M x 384, clustered, independent Gaussian, and an operator-supplied file of real embeddings.
   - W6 writes with freshness: 1k, 5k and 10k documents per second in batches of 500 beside 8 hybrid queries per second; the next query must see each write.
   - W7 aggregation and order (the V3 benchmark): 1M and 10M documents, count, filtered count, grouped count over 1,000 values, order by a number with and without a filter.
   - W8 operations: copy throughput, branch time against size, export, backup, restart to first answer.
3. One run at the commit that ends Round 5, committed under `docs/reports/r11/baseline/`.

*Files.* `benchmarks/engine/**` (new), `benchmarks/README.md`, `docs/reports/r11/**` (new).

*Abandon.* If W2, W3 and W5 at 1M documents already meet the targets of P79 to P82 after Round 5, stop: the second programme is not earned ("every single line of complexity in turbopuffer has been earned", B/video-trillion-scale-search). Report which targets are missed and build only those packages.

*Size.* M. *Depends on.* Round 5 merged (for the "before"); the generators can be written earlier.

#### P76 (lane A, after P75). Limits and metrics per namespace: a byte budget per query, quotas, pressure from the index backlog

*Goal and acceptance.* A query that would allocate more than `REEF_QUERY_MEMORY_BYTES` answers 503 with a fixed text on every path, and eight such queries side by side add less than eight times the budget plus 100 MB to the resident size (reference: "Max allocated bytes per query: 64 MiB", D/limits). A key prefix with a quota of N bytes is refused its next write at N with `Namespace size limit exceeded. Current size: X, Limit: Y` (the documented text, D/errors), while other prefixes write. With the tail of a namespace above the backlog bound, writes answer 429 with `Retry-After`. `/metrics` shows rows, logical bytes, tail rows and index state for the 100 most active namespaces and a sum for the rest.

*Design.* `reef/limits.py` (new): quotas (`max_bytes`, `max_documents`, `max_namespaces`, writes and queries per second) attached to a grant of the access file (`reef/access.py`), checked from `namespace_sizes` (`reef/index_meta.py:37`) before a write is admitted. The memory counter that P32 adds to `IndexedSource` becomes a small budget object that every allocation site of the block paths charges (the rule is stated here; each later package charges its arrays). Backlog pressure reads the worker's backlog and, after P77, `block_state`. Default: all off, as today.

*Files.* `reef/limits.py` (new), `reef/access.py`, `reef/metrics.py`, `reef/api.py`, `reef/source.py`, new `tests/test_limits.py`.

*Abandon.* None; each of the four parts is independent. *Size.* M. *Depends on.* P32 (the counter), P24.

#### P77 (lane B). Document numbers, the block store, the tail and the compactor

*Goal and acceptance.* The mechanism every later package stands on, with no reader yet. (a) After numbering, every document of every namespace has a number, unique in its namespace, and the verifier proves it. (b) A write costs at most 5% more than before on `write_perf.py` (e). (c) A kill at any point of a block build loses at most that build; the state is consistent at every commit (crash test with 200 kills). (d) A random sequence of writes followed by compaction gives blocks that decode to exactly the entries a fresh build from the documents gives. (e) A database from the end of Round 5 upgrades in place while posts to other namespaces stay under 100 ms; the Round 5 build opens the upgraded file, writes, and the new build then starts correctly.

*Cause lines.* turbopuffer: v3 "don't key on the ANN address" (B/rip-vector-database); posting lists "sorted in ascending order by document ID" (B/fts-v2-postings); a write buffer searched until indexed, blocks merged by "the simplest tiered compaction" (B/video-andy-pavlo-cmu). Reef: text keys in every table (`reef/attributes.py:14-19`, `reef/text_index.py:39-45`, `reef/ivf.py:23-31`).

*Design.*
1. *Numbers* (`reef/docnum.py`). `ALTER TABLE docs ADD COLUMN doc INTEGER` (the way `shard` was added, `reef/store.py:329-331`), a unique partial index on `(name, doc)`, and `doc_state(name, next, numbered)`. Every stored version gets the next number of its namespace inside the write transaction: an upsert of an existing key, and a patch, give the document a new number and add the old one to `doc_dead(name, doc)`; a delete adds its number. This is the rule of a log-structured engine and of Lucene: a version is immutable, so a block is never wrong, only partly dead. Numbers fit uint32 (4.29 billion versions per namespace; the compactor renumbers nothing, a namespace that approaches the bound is rebuilt by the command line).
2. *Live set.* The set of live numbers of a snapshot is derived from `docs` itself (one bulk statement over the unique index) when the memory tier (P78) builds it, and kept current by overlaying `doc_dead` rows newer than the build, exactly as P32 overlays its change log. `docs` stays the authority: a number that is not in `docs` cannot be returned, because results are resolved by `SELECT key FROM docs WHERE name=? AND doc IN (...)`.
3. *Blocks* (`reef/blocks.py`). `blocks(bid INTEGER PRIMARY KEY, body BLOB)`; `block_refs(name, kind, field, seg, k, lo, hi, n, stat, bid, PRIMARY KEY(name, kind, field, seg, k, lo)) WITHOUT ROWID` with an index on `bid` and a delete trigger that removes a block when its last reference goes, the way `payloads` are collected today (`reef/store.py:52-56`); `block_state(name, kind, field, through, version, status)`. A block body is a small header and little-endian arrays read with `numpy.frombuffer` without copying. The codec has two forms: a *chain* (one key with many entries, several blocks ordered by `lo`) and a *pack* (many small keys in one block: sorted keys, offsets, concatenated entries), because per-key overhead dominates small lists ("median partition 1.5 postings", B/fts-v2-postings). Target body size 64 KiB, replaced by P75's measurement.
4. *Segments.* A segment covers a contiguous range of document numbers `(lo, hi]`. Because numbers follow write order, the entries of one key over all segments, taken in segment order, are already sorted by number: merging is concatenation. The compactor (`reef/compact.py`, a job of the worker of P24, built in steps like the builder of P41) turns the tail into a new segment when the tail passes 8,192 documents or 16 MB or has been idle for 5 s, and merges four adjacent segments of the same tier into one, dropping dead numbers. With these numbers a namespace of 1M documents has at most about 16 segments.
5. *Tail.* Each kind keeps a row-level table keyed by document number for the documents above `block_state.through`, written in the write transaction by the module that owns the kind. The compactor's commit inserts the new blocks, advances `through` and deletes the tail rows in one short transaction, so every reader's snapshot sees each entry exactly once, in blocks or in the tail. There is no replay and no eventual mode.
6. *Registry.* A kind registers its tables, its builder (tail rows to blocks), its merger and its verifier with `blocks.register`; `index.install` (`reef/index.py:70-81`) creates what is registered and `index.verify` (`reef/index.py:427`) runs the verifiers. Later packages add kinds without editing the files of this one.
7. In this package the only kind is `live` (the dead numbers folded into a bit set per 524,288 numbers), which exercises the whole path.

*Upgrade.* The column and tables are added at start (instant). The worker numbers existing documents in key order in steps of about 25 ms. A build from before this package ignores the new tables and writes `docs` rows with a null number; at start the new build numbers such rows and, because the live set is derived from `docs`, numbers that the old build replaced or deleted are dead without any log. `block_state.status` of a namespace is `ready` only when no null number exists.

*Fallback, equality.* No read path uses any of this yet. Equality is of structures: the verifier decodes every block and compares with what the documents say.

*Files.* `reef/docnum.py`, `reef/blocks.py`, `reef/compact.py` (new), `reef/store.py`, `reef/index.py`, `reef/index_meta.py`, `reef/worker.py`, `reef/builder.py`, `reef/index_cli.py`, new `tests/test_docnum.py`, `tests/test_blocks.py`, `tests/test_compaction.py`, `tests/test_crash.py`, `tests/test_simulation.py` (compaction as a random step).

*Tests.* Property: random writes, deletes, patches, filter writes, branches and copies interleaved with compaction steps and kills; after each step the live set equals the numbers in `docs`, the blocks decode to the fresh build, and a reader that began before a compaction commit sees the state before it. Codec round trip for every integer width, for empty, single and maximal blocks. Reference counts: a block is deleted exactly when its last reference is.

*Abandon.* If (b) fails by more than 15% with only the `live` kind, the numbering itself is too dear: assign numbers in the compactor instead of the write (documents without a number are the tail), and re-measure.

*Size.* L. *Depends on.* P15, P23, P24, P41.

#### P78 (lane B, after P77). The memory tier: decoded arrays under a byte budget; pinning and warming that mean something

*Goal and acceptance.* (a) The process holds decoded index arrays of at most `REEF_INDEX_CACHE_BYTES` (default: a quarter of the memory limit, at most 2 GiB) plus pinned namespaces; on W1 the resident size stays under the budget plus 300 MB with 100,000 namespaces of which 1,000 are active. (b) A namespace that has not been queried for the eviction period holds no decoded bytes. (c) The first query on a 1M-document namespace after a restart answers in under 1 s without a hint and within twice the warm p99 after a hint (turbopuffer: cold p50 874 ms at 10M vectors, 316 ms for text at 1M; D/performance). (d) `cache_temperature` and `cache_hit_ratio` report what happened (today "hot" only for pinned snapshots, `reef/api.py:625-626`).

*Design.* `reef/cache.py`: a least-recently-used map from `(bid)` for decoded blocks and from `(index identity, kind, field, version)` for assembled arrays, to read-only numpy arrays, with byte accounting, hit and miss counters, and single-flight loading. Because blocks are immutable and named by `bid`, nothing is ever invalidated, only dropped; a branch shares its parent's entries. Pin (P43 keeps the API): the namespace's assembled arrays are exempt from eviction, loaded at start and again by the compactor after each build. The warm run of P72 loads, in order: block directories, the live set, centroids and codes (P80), length columns (P81), the most used filter sets (P79, by a small frequency counter). Nothing reads `payloads`.

*Files.* `reef/cache.py` (new), `reef/readers.py`, `reef/warm.py`, new `tests/test_array_cache.py`. The two response fields are computed in `reef/api.py`; lane A makes the one-line change to call the function this package provides.

*Tests.* Budget never exceeded under 16 threads loading random entries; an evicted entry reloads to identical bytes; a pinned namespace survives pressure; arrays are not writable.

*Abandon.* None; without it the block paths decode per query. *Size.* M. *Depends on.* P77, P72, P43.

### Round 8: filters as sets of numbers; vectors as blocks with a quantised first pass

#### P79 (lane A). Attribute postings as number sets; filters, counts and large `In` lists by set algebra

*Goal and acceptance* (W2 at 1M documents, and the plan's full-scale shapes). `Or(is_public, ContainsAny(groups, U))`: the match set is built in at most 5 ms for 10 ids, 30 ms for 1,000 and 150 ms for 10,000 (turbopuffer: a `ContainsAny` of thousands of ids inside a BM25 query 220 ms to 47 ms, B/zero-cost). A filtered count answers in the set time plus 2 ms. `newest_in34`, `word_count_in34` and the grouped counts of P22 are no slower than after Round 5. For 20,000 generated filters the set equals the ids the scan accepts, or is a superset whose members that pass the residual equal them. No request scans because a filter matched "too many" keys.

*Cause lines.* turbopuffer: bitmaps intersected and united a page at a time (V3); "very, very large intersects ... well-suited for posting lists over B-trees" (B/video-andy-pavlo-cmu). Reef: Python sets of text keys with a cap of 1,024 (`reef/attributes.py:143-165`, `reef/config.py:52`); after Round 2 the key predicate of P21, measured at 47 ms to build and use a 25,000-key set on a scratch file (plan, section 5).

*Design.*
1. Kind `attr` (`reef/attr_blocks.py`): for each filterable attribute, per value the sorted uint32 numbers of the documents that hold it; a value held by more than 1/32 of a segment's documents is stored as a bit set over the segment's range. Small values are packed. Tail table `tail_attrs(name, field, value, doc)`, written where `attrs` is written (`reef/attributes.py:77-83`, `:99-115`). Values over the posting limit (`REEF_ATTRIBUTE_POSTING_MAX_BYTES`, `reef/attributes.py:24`) are not posted, as today.
2. `reef/docset.py`: a `DocSet` is either a sorted uint32 array or a boolean array over `[0, next)`; `union`, `intersect`, `difference` and `complement` (against the live set) choose the form by density. A filter compiles to a tree over leaves: `Eq`, `In`, `Contains`, `ContainsAny` and their negations read `attr`; ranges and null tests use the predicate of P21 restricted to numbers (`SELECT doc FROM ... `) until P84 gives them columns; anything else is a residual, and the set is then a superset tested by the engine. A leaf with thousands of values sorts them, walks each segment's directory once and decodes each touched pack once.
3. Users. `IndexedSource._matching` and `count_matches` (`reef/source.py:268-290`, `:335-350`) take the set when blocks are ready, before the predicate; counts are the set's size with the scan's accounting. Keys, when a caller needs keys, come from one bulk statement over `docs(name, doc)`.
4. The batch type: `Batch(docs, columns, scores)` in `reef/docset.py`, the unit every later block path produces and consumes.

*Fallback, equality.* The set contains exactly the numbers whose document satisfies the leaf, because a posting exists exactly when the scan's leaf test is true for a postable value; unpostable values and unknown operators are residuals. The engine re-applies the full filter to every fetched row, so a wrong set can lose rows but not add wrong ones; counts have no second check and rest on the differential run and the verifier.

*Files.* `reef/attr_blocks.py`, `reef/docset.py` (new), `reef/attributes.py`, `reef/source.py`, `reef/counts.py`, new `tests/test_docset.py`, `tests/test_attr_blocks.py`, the shapes' entries in the locked responses.

*Tests.* P21's 20,000-filter property test run against sets; every adversarial input of P02 (nulls, missing attributes, arrays with repeats, uint above 2^63, strings over the posting limit, U+0000 in values, empty `In`); sets across a compaction boundary, with dead numbers in blocks and live ones in the tail; a branch.

*Abandon.* If a 1,000-id set misses 100 ms, profile directory walks and pack decoding against P75's model; if the model itself says more than 100 ms, keep the predicate for small lists and use sets only above the size where they win.

*Size.* L. *Depends on.* P77, P78, P21, P22.

#### P80 (lane B). Vector blocks by cluster, binary codes in memory, rescoring from error bounds

*Goal and acceptance* (W5; approximate search only, above `REEF_ANN_EXACT_BELOW`). 1M x 768 real embeddings, top 10: recall at 10 of at least 0.92 on average and at least 0.90 as the rolling value P73 reports, p50 at most 50 ms and p99 at most 150 ms warm (turbopuffer: 10M x 768 f16 warm p50 14 ms, p99 27 ms, D/performance). Memory for the column at most 130 bytes per vector (the code is 96). Independent Gaussian vectors: recall at least 0.90 through the loop of P73, whatever that costs in latency, or the exact scan and a statement that it was used. At most 2% of the scanned codes are read in full precision at the median (turbopuffer: "less than 1%", B/ann-v3). Exact search and every search below the threshold are byte-identical to before.

*Cause lines.* turbopuffer: clusters stored contiguously; "the system stores both the full-precision vector ... and a transparently computed, quantized form of the vector (1-bit per dimension)"; "uses the error bounds to determine all vectors that could be in the true top-k, then fetches their corresponding full-precision vectors, and reranks" (B/ann-v3); "we first sort all the quantized vectors by their worst-case distance to the query vector, then collect the top k vectors. The largest worst-case distance becomes our global worst case. We then collect all vectors whose best-case distance ... overlaps the global worst case" (B/dynamic-vector-rescoring). Reef: one row per vector, probe by join at four times the sequential cost per vector (`reef/ann.py:33-41`), no quantisation.

*Design.*
1. Kind `vec` (`reef/vec_blocks.py`): per column and cluster, blocks of a uint32 number array and a matrix in the column's declared element type (f32, f16, i8), about 256 KiB each. Kind `code`: per cluster one block of numbers, packed codes as uint64 words, and two float32 values per vector (below). Tail table `tail_vectors(name, col, doc, vec)`: the unclustered buffer, scanned exactly by every query, folded into the clusters by the compactor when it passes 4,096 vectors (turbopuffer's first design did the same: "as you wrote more vectors, it would keep them off to the side and search those too", B/video-trillion-scale-search). In memory (P78): centroids, the concatenated codes ordered by cluster with an offset per cluster, and `cluster_of[doc]` as int32.
2. Code (`reef/quant.py`), following RaBitQ as the post names it. Per column a seeded random orthogonal matrix `P`. Per vector `x` in a cluster with centroid `c`: `r = x - c`, `n = |r|`, `u = P^T r / n`, bits `b = u > 0`, `g = <(2b - 1) / sqrt(D), u>`. Stored: `b`, `n`, `g`. Per query and probed cluster: `v = P^T (q - c) / |q - c|`; the estimate of `<u, v>` is `<(2b - 1)/sqrt(D), v> / g`, computed for all codes of the cluster by quantising `v` to four bits per dimension and summing four `AND` plus `bitwise_count` passes weighted 1, 2, 4, 8; the distance follows from `n`, `|q - c|` and the estimate. The band around the estimate is `eps * sqrt((1 - g^2) / (g^2 (D - 1)))` with `eps` taken from the paper as the starting value and calibrated per column at build time: 256 stored vectors are used as queries and `eps` is raised until 99.9% of true distances fall inside the band. The band is a statistical bound, not a proof; that is why this path serves approximate search only and why P73 watches it.
3. Query. Order the centroids; take the probe count from `ann_tuning` (P73); estimate all codes of the probed clusters; `threshold` = k-th smallest upper bound; candidates = codes whose lower bound is at most the threshold; read their full vectors by position through incremental blob reads of only the needed rows, in chunks, tightening the threshold with exact distances; add the exact scan of the tail; mask dead numbers; hand `{id, vector}` stubs to the engine as P32 does, so the engine computes every `$dist`.
4. Cluster sizing here stays what training gives; P83 changes it.
5. The exact scan below the threshold keeps P32's cache; a column that has blocks loads the cache from them instead of from one row per vector.

*Upgrade.* The builder of P41 assigns the existing vectors to the existing centroids and writes blocks in steps; `vectors`, `ivf` and `centroids` stay and are maintained (P89 retires them). Until `ready`, queries take today's path.

*Recall floor, and how it is measured continuously.* The acceptance values are measured by W5 at the gate, on clustered, Gaussian and real data, with filters of P82 added in Round 9. In production P73 samples 1% of the queries of this path against the exact answer; the floor is 0.90 rolling per column; under it the loop deepens the probe and widens `eps` by half, and a column that cannot reach the floor under the probe share where the exact scan is cheaper is answered exactly. `tests/test_recall_floor.py` runs a seeded 50,000-vector case of each data shape in the normal suite and fails under 0.90.

*Files.* `reef/vec_blocks.py`, `reef/quant.py` (new), `reef/ann.py`, `reef/ivf.py`, `reef/vector_cache.py`, `reef/recall.py`, `reef/sampler.py`, new `tests/test_vec_blocks.py`, `tests/test_quant.py`, `tests/test_recall_floor.py`.

*Tests.* Blocks decode to the stored vectors bit for bit in each element type. Property: for random data the fraction of true distances outside the calibrated band is at most 0.2%. Exact kNN and sub-threshold ANN identical with the path on and off (differential family `vector`). A vector written a moment ago is in the next answer (tail). Deletes are never returned. Zero vectors under cosine, equal vectors, non-finite distances decline as today (`reef/ann.py:146-147`).

*Abandon.* If recall at 0.92 needs more than 10% of codes rescored on real embeddings, the code is too coarse for this dimension: store two bits per dimension, or use the codes only to order clusters' contents and rescore a fixed share, and report. If p50 misses 100 ms at 1M, compare with P75's model; if the model says so too, the realistic ceiling of approximate search on one Python process is lower than hoped and section 5 is corrected.

*Size.* L. *Depends on.* P77, P78, P32, P73.

### Round 9: text on blocks with pruning; vector search that respects filters and maintains itself

#### P81 (lane A). Posting blocks with maxima, and block-max MAXSCORE a window at a time

*Goal and acceptance* (W3 at 1M passages, and the plan's shapes). Queries of 15 to 40 terms with stop words, top 20: p50 at most 40 ms, p99 at most 120 ms warm (turbopuffer: 1M documents warm p50 13 ms, D/performance; 5M, top 100, 3 to 7 ms, B/fts-v2; 13 terms over 363M postings 107.7 ms at 200M documents, B/bm25-latency-musings). The same with the W2 permission filter: at most 1.5 times the unfiltered time plus the set time. Postings on disk at least 8 times smaller than the `postings` table and its index (turbopuffer: 9.9 times against its own first design, B/fts-v2-postings). Every response byte-identical to the row path. No query falls to the document-at-a-time merge (`reef/text_index.py:373-399`).

*Cause lines.* turbopuffer: "use essential terms to find candidates, use all terms to compute scores"; "After computing the next range of doc IDs to evaluate based on local max scores, it processes all matching doc IDs and scores needed from each postings iterator in one batch before moving to the next iterator" (B/fts-v2-maxscore); "with every block of documents, we store the maximum contribution to the full-text search score" (B/video-andy-pavlo-cmu). Reef: one row per posting, exhaustive scoring, a 500,000-posting limit (`reef/text_index.py:29`, `:320-358`).

*Design.*
1. Kind `post` (`reef/text_blocks.py`): per field and term a chain of blocks of up to 4,096 postings: numbers (uint32), term frequencies (smallest fitting type); in `block_refs`: count, first and last number, and in `stat` the block's maximum term frequency and minimum field length. The BM25 term weight rises with frequency and falls with length, so `weight(max tf, min length)` bounds every posting of the block for any average length and any `k1`, `b`; nothing has to be rebuilt when corpus statistics move. Small terms are packed. Field lengths are a column by number (kind `len`), loaded through P78; document frequencies and totals stay where they are (`text_totals`, `reef/text_index.py:52-56`), with per-term frequencies kept in the pack and chain headers. Tail table `tail_postings(name, field, term, doc, tf)`.
2. `reef/maxscore.py`. Terms are sorted by their maximum weight. `theta` is the score of the current needed-th best candidate (zero at first). Terms whose maxima, summed from the smallest, stay below `theta` are non-essential. The number range is processed in windows of 65,536 numbers: a window whose sum of block maxima over all terms is below `theta` is skipped without decoding; otherwise each essential term adds its weights into a dense float64 accumulator indexed by `number - window start` (one fancy-indexed add per term; numbers are unique within a term); the filter set of P79 and the live set zero the accumulator outside them; candidates whose accumulated score plus the non-essential block maxima can reach `theta` are completed from the non-essential terms by `searchsorted`; `theta` is raised by a partial selection. The tail is scored the same way as one more window. Everything with a score of at least `theta * (1 - 1e-9)` is kept, ties included.
3. Hand-over. The kept numbers are resolved to keys and handed, with their term frequencies and lengths, to the same ranking code the stream uses today (`reef/text_index.py:402-435`), which computes the scores and orders the page. Prefix queries expand over the sorted term keys of the directory. `Sum` and `Product` of several BM25 leaves are clauses with weights.
4. Rule of entry: when the field's `post` blocks are ready, `text_index.select` (`reef/text_index.py:463-486`) asks this path first.

*Fallback, equality.* MAXSCORE is rank-safe: a document is dropped only when an upper bound of its score is below the score of `needed` documents already found; the bound is valid by the monotonicity in item 1 and is widened by the margin against rounding; ties at the threshold are kept because their order depends on the id (the rule of `_page_candidates`, `reef/text_index.py:259-271`). The engine then ranks exactly those candidates. The path declines for what the row path declines for (depth, `limit.per`, expressions it does not know).

*Upgrade.* The builder writes blocks from `postings` in steps; `postings` stays and is maintained until P89.

*Files.* `reef/text_blocks.py`, `reef/maxscore.py` (new), `reef/text_index.py`, new `tests/test_text_blocks.py`, `tests/test_maxscore.py`, entries in the locked responses.

*Tests.* Differential families `bm25`, `bm25_filter`, `prefix` with the block size shrunk to 3 and the window to 8, so that namespaces of 400 documents cross every boundary; score ties across pages, windows and blocks; a term whose every posting is dead; a term only in the tail; documents re-upserted (dead in a block, live in the tail); statistics changed by deletes between two queries; all tokenizer variants. Property: for random data the kept set contains the scan's page.

*Abandon.* If long queries at 1M miss 80 ms p50, compare with P75's model of the accumulator; the expected remedy is a larger window. If postings are less than 4 times smaller, the pack form is wrong; fix before going on, because P87 and P88 use the same codec.

*Size.* L. *Depends on.* P77, P78, P79, P31.

#### P82 (lane B). Vector search that respects filters

*Goal and acceptance* (W2, 1M documents, vector form). In every selectivity bucket (0.01%, 1%, 10%, 50%): recall at 10 of at least 0.90, measured by the gate and continuously by P73 (turbopuffer's target holds "including filtered queries", B/continuous-recall); p50 at most 80 ms warm; never a walk over fetched documents and never the 20,000-row give-up (`reef/config.py:51`). A filter that keeps at most 20,000 documents is answered exactly, identical to the scan.

*Cause lines.* turbopuffer: "no matter what kind of filters we have, the number of candidates considered remains roughly the same as it would be for an unfiltered query"; "Find the nearest clusters that contain at least one match; Evaluate matching candidates from those clusters" (B/native-filtering); "For every cluster, we keep track of whether there's anything in that cluster that matches the filter" (B/video-trillion-scale-search). Reef: `reef/ann.py:268-300`; P32 replaces the document fetch with a membership probe but keeps the walk.

*Design.* The filter's `DocSet` (P79) is built first; its size decides.
1. At most `filter_exact` matches (20,000): read exactly those vectors by position (`cluster_of` and a position array give block and row) and rank them exactly. This is the scan's answer.
2. Otherwise: `count = bincount(cluster_of[matches])` is the number of matches per cluster. Clusters are taken in centroid order, skipping those with a zero count, until the matching codes scanned reach the unfiltered candidate budget; inside a cluster only the matching rows' codes are estimated (a boolean mask over the cluster's numbers); rescoring as in P80. A filter with a residual is tested on the rescoring candidates' documents and the scan continues until k pass.
3. No per-value-per-cluster index is kept (turbopuffer keeps one because its attribute data and clusters live on object storage; one machine holds `cluster_of` in memory at four bytes per document), so nothing needs updating when a vector moves.

*Recall floor, continuously.* P73 samples filtered queries with their filters; the rolling recall is reported per column, and the gate reports it per selectivity bucket.

*Files.* `reef/ann.py`, `reef/vec_blocks.py`, new `tests/test_filtered_ann.py`, `tests/test_recall_floor.py`.

*Tests.* Differential family `vector_filter` for the exact branch (filters keeping 0%, 0.1%, 6%), ties at the cutoff among passing and failing rows. Recall floor on seeded data where the matches sit in few clusters, in every cluster, and in none of the nearest 50. Accounting equal to P32's for the same request.

*Abandon.* If the 50% bucket is slower than the unfiltered search by more than a third, mask after estimating instead of before; if the 0.01% bucket misses the floor, raise `filter_exact`.

*Size.* M. *Depends on.* P79, P80.

#### P83 (lane B, after P82). Clusters that split and merge as vectors arrive

*Goal and acceptance* (W6). While 5,000 vectors per second are written into a 1M-vector column, no global retrain runs, index work per written vector is independent of the column size within a factor of two between 100,000 and 1M vectors, and the rolling recall (P73) stays at or above 0.90 during and after the load. Clusters hold between 128 and 1,024 vectors.

*Cause lines.* turbopuffer in 2023 "would just throw away the existing vector index whenever too many writes built up"; later "indexing time scales relative to the number of vectors that you're writing instead of the total" (B/video-trillion-scale-search); "the SPFresh algorithm dynamically splits and merges clusters to maintain balance" (B/native-filtering). Reef: full retrain on a sample at fourfold growth, then migration of every row (`reef/ivf.py:186-210`, `:278-303`).

*Design.* `reef/clusters.py`, a worker job. Target size 512. When folding the tail leaves a cluster above 1,024: 2-means on that cluster's vectors (a few milliseconds in numpy), two new clusters, and the members of the nearest 8 clusters whose nearest centroid is now one of the two are moved. A cluster under 128 is dissolved into its neighbours. Each step rewrites only the touched clusters' blocks and codes, in one short transaction; `cluster_of` is rebuilt for the touched numbers. Training from scratch remains for a column's first build and for the command line.

*Recall floor.* P73 is the judge; the test replays W6 at a tenth of the size with sampling at 1 in 4.

*Files.* `reef/clusters.py` (new), `reef/ivf.py`, `reef/vec_blocks.py`, `reef/worker.py`, new `tests/test_cluster_maintenance.py`.

*Abandon.* If recall drifts under the floor without the neighbour reassignment being at fault, schedule a background retrain at twofold growth instead and keep splits only.

*Size.* M. *Depends on.* P80, P73.

### Round 10: columns; boosted rankings; group commit

#### P84 (lane A). Attribute columns: grouped counts, aggregates and filtered ordering on arrays

*Goal and acceptance* (W7). At 1M documents: grouped count over 1,000 values at most 30 ms, filtered count at most 10 ms, order by a number with a filter keeping 1%, limit 10, at most 15 ms; at 10M documents the grouped count at most 400 ms (turbopuffer v3, 10M documents, p90: grouped count 521 ms, filtered order-by 22 ms, V3). Responses identical to the row path, including group order and number formatting.

*Design.* Kind `col` (`reef/columns.py`): per filterable scalar attribute, per 65,536 numbers a block holding int64, float64 or dictionary codes (uint32, with a `dict` block of values) and a validity bit set; a constant block is a header only. Tail values come from `tail_attrs`. Grouped counts are `bincount` of codes under the match set; `Min`, `Max`, `Count` and integer `Sum` (declined when the bound on the absolute sum passes 2^63) are numpy reductions; float `Sum` and `Avg` gather the matching values in the scan's order and fold them with the engine's own function, because the order of additions changes the last bits. Filtered order-by selects with a partial sort on the column under the set and keeps ties at the cut. Range and null leaves of P79 become comparisons on columns.

*Fallback, equality.* Labels and values are produced by the engine from the gathered (group value, count) pairs. Arrays and attributes without a column decline.

*Files.* `reef/columns.py` (new), `reef/counts.py`, `reef/ordered.py`, `reef/query.py`, `reef/source.py`, `reef/docset.py`, new `tests/test_columns.py`.

*Tests.* Differential families `count`, `group`, `ordered`; float group values 0.0 and -0.0; nulls and missing; uint above 2^63; ties at the cut; 10,000 groups and one more.

*Abandon.* If after Round 5 the SQL forms of P22 already meet these numbers at 1M, keep only the range leaves and the float-safe aggregates.

*Size.* L. *Depends on.* P79, P22.

#### P85 (lane A, after P84). Boosted rankings on columns

*Goal and acceptance.* `bm25_decay_in34` and `bm25_boost_in34` at full scale at most 150 ms (P31's target 1.5 s; today 15.4 and 15.0 s). On W3 a `Sum` of BM25 and a weighted `Decay` over a date, 1M documents: p50 at most 60 ms. Identical responses.

*Cause lines.* turbopuffer: "turbopuffer compiles it into an additional clause that sits alongside the BM25 term clauses in the MAXSCORE plan"; "the reranker cannot rescue what the first stage never surfaces" (B/rank-by-attribute). Reef: formulas are evaluated value by value over row dictionaries (`reef/ranking.py:347-415`) and leave the index path (`reef/text_index.py:157`).

*Design.* A formula of `Sum`, `Product`, `Dist`, `Decay`, `Saturate` and BM25 leaves compiles to numpy operations over the columns of P84 and the accumulator of P81. Since almost every document has a non-zero formula score, the path evaluates the whole filtered set in one pass (1M documents, a handful of array operations) instead of pruning, selects the needed best with the 1e-9 margin, and hands those documents to the engine, which computes the scores it returns. Where the attribute clause is small against the text scores, it is a clause with maximum equal to its weight in P81's plan, as the post describes.

*Files.* `reef/maxscore.py`, `reef/ranking.py`, `reef/text_index.py`, new `tests/test_formula_blocks.py`.

*Abandon.* If numpy and the engine disagree by more than the margin on any generated formula (special functions at extreme arguments), that function declines. *Size.* M. *Depends on.* P81, P84. Replaces the trigger-only P63.

#### P86 (lane B). Group commit

*Goal and acceptance* (W1, 200 writers of one row each to many namespaces). At least three times the acknowledged writes per second of one commit per request, with p99 at most 50 ms. Every request stays atomic; a failing request does not fail its neighbours; conditional writes stay serializable; the kill test of P70 passes.

*Cause lines.* turbopuffer: "When a write is in flight, incoming writes are buffered in memory. As soon as the current write completes, all buffered writes are flushed together" (D/concepts). Reef: one lock wait and one flush per request (`reef/store.py:347-361`).

*Design.* `reef/writer.py`. The writers' queue of P15 stays. The writer at its head opens the transaction and runs inside a savepoint; when it is done and other writers wait, it hands the open connection to the next one instead of committing; that one runs in its own savepoint. The chain ends when the queue is empty or at 64 requests, 8 MB or 5 ms; the last writer commits, and only then is every writer of the group released with its own result. An error rolls back to the request's savepoint. A failed commit fails the group. Post-commit work (`reef/store.py:362-367`) runs once per group. No fixed delay is added: a flush takes about a millisecond, not the 100 ms of an object store.

*Files.* `reef/writer.py` (new), `reef/store.py`, `reef/operations.py`, new `tests/test_group_commit.py`, `tests/test_write_contract.py`, `tests/test_simulation.py`.

*Tests.* The Lean storage traces and the simulation with grouping on and off give the same states; 10,000 random interleavings with injected failures; a group whose commit hits a full disk.

*Abandon.* Before building: if P75 shows the flush to be under a fifth of the time of a small write (the interpreter work dominates), do not build it. *Size.* M. *Depends on.* P15, P70, P75.

### Round 11: positions and trigrams; blocks become the index

#### P87 (lane A). Token positions: phrases without reading documents

*Goal and acceptance.* `phrase_newest_in34` at most 30 ms at full scale (P31's target 150 ms; today 11.2 s); a three-word phrase over 1M passages at most 50 ms. The position data is at most the size of the indexed text. Identical responses. A proximity operator is added only when the reference publishes its syntax (it is "in private beta", D/fts).

*Design.* Kind `pos` (`reef/positions.py`), built only for fields named in `REEF_TEXT_POSITIONS` (or all, by the owner's decision 6): parallel to each `post` block, an offsets array and the concatenated token positions of each posting (uint16 where the field length allows). A phrase intersects the terms' number sets, then tests adjacency on whole arrays: for consecutive terms, the values `number * 2^24 + position + i` are intersected. The tokenizer, stop-word and stemming rules are the ones the scan's sequence test uses (`reef/filters.py:350-383`), applied at build time.

*Files.* `reef/positions.py` (new), `reef/text_blocks.py`, `reef/text_index.py`, new `tests/test_positions.py`.

*Tests.* Differential family `word_filter` with phrases: repeated words, phrases across stop words, at field start and end, in arrays of strings, a field over 65,535 tokens.

*Abandon.* If the data is more than twice the text, restrict to named fields for good. *Size.* L. *Depends on.* P81.

#### P88 (lane A, after P87). Trigram postings for regex, glob and fuzzy; start-anchored glob as a range

*Goal and acceptance* (W4, 500,000 chunks). `Glob` with a start-anchored pattern at most 10 ms; with a five-character literal anywhere at most 30 ms; `Regex` with at least three literal characters at most 100 ms; the negated glob keeping 95% no slower than today. The index is at most three times the bytes of the attributes that carry the flags. Identical results.

*Cause lines.* turbopuffer: "parse the regex into an AST, you break it into trigrams, and then you post-process on all the documents that match the trigrams" (B/video-andy-pavlo-cmu); "A start-anchored pattern ... narrows to a range scan on the `filterable` attribute index" (D/filtering). Reef: the flags are accepted, every text is read (`reef/filters.py:90-100`, `:219-241`).

*Design.* Kind `tri` (`reef/trigrams.py`) for attributes whose schema has `regex`, `glob` or `fuzzy`: case-folded three-character windows to number sets, in the `attr` codec. A pattern yields required literals only where that is certain: for glob, the runs between wildcards; for regex, literal runs outside every group, class, alternation and quantifier (anything else contributes no constraint); for fuzzy with distance `d` and a word of length `L`, at least `L - 2 - 3d` of its trigrams must be present, counted with `bincount`. The resulting set is a superset; the existing matcher runs on its members. No usable literal means the path declines. A start-anchored glob is a range over `attrs(name, field, value)` (`reef/attributes.py:14-18`).

*Files.* `reef/trigrams.py` (new), `reef/filters.py`, `reef/attributes.py`, `reef/docset.py`, new `tests/test_trigrams.py`.

*Abandon.* If the index passes five times the attribute bytes on W4, index only attributes with `regex` or `glob`. *Size.* L. *Depends on.* P79. Takes the first item of P68.

#### P89 (lane B). Blocks become the index; the row tables become the tail

*Goal and acceptance.* For a namespace whose kinds have run in front for one release with zero shadow mismatches: the index bytes of `postings`, `attrs`, `vectors` and `ivf` fall by at least 60% (`python -m reef.maintenance stats`); sustained ingest of W6 is at least twice the Round 5 rate (turbopuffer: 10k writes per second per namespace, D/limits; a single Python writer will not reach that); every response is identical before and after; the rewrite command restores the row tables for a downgrade.

*Design.* `block_state.status` gains `primary`. For a primary kind `index.update` (`reef/index.py:125`) writes the tail table only; the worker deletes the row-table rows in steps; `IndexedSource.select` (`reef/source.py:232-254`) and the predicate do not ask a row path for a primary kind. The scan, which reads documents, is untouched and remains the oracle. `python -m reef.index_cli rows <namespace>` rebuilds the row tables. One-way in the sense of P51: an older build cannot serve a primary namespace from its index and must be given the rewritten file.

*Files.* `reef/index.py`, `reef/index_meta.py`, `reef/index_cli.py`, `reef/maintenance.py`, `reef/source.py`, `reef/compact.py`, new `tests/test_primary_blocks.py`, `tests/test_simulation.py`.

*Abandon.* Any shadow mismatch in the release before, for that kind. *Size.* M. *Depends on.* P79 to P81, P73. Owner decision 3.

#### P90 (lane B, after P89). Branches and copies share blocks

*Goal and acceptance* (W4, W8). A branch of a 1M-document primary namespace takes at most 2 s and adds at most 5% of the source's index bytes (today every index row is copied, `reef/index.py:210-222`; turbopuffer: p50 440 ms at any size, D/branching). 100 branches of a 50,000-chunk namespace with 2% patched each cost at most 15% of 100 full copies. A branch and its source never see each other's writes.

*Design.* `index.clone` copies the `block_refs` rows (some thousands per million documents), the tails and `block_state`; block bodies are shared and collected by reference count. The branch keeps the source's document numbers and continues from its `next`. The per-document `docs` row is still copied (`reef/store.py:540-551`); that linear part is what remains, and its time per million documents is published.

*Files.* `reef/index.py`, `reef/blocks.py`, `reef/store.py`, new `tests/test_branch_blocks.py`.

*Tests.* The existing branch isolation tests; a source deleted while branches live; compaction on both sides of a shared block; reference counts after every combination.

*Abandon.* None. *Size.* M. *Depends on.* P89. Takes the second half of P64.

### Round 12: only on request or on evidence

| Package | What | Trigger |
| --- | --- | --- |
| P91 | Encrypted namespaces get an index: each block sealed with the namespace key, one sealed value per block (`reef/layout.py`); tails stay unindexed scans of the few newest rows | An encrypted namespace above 50,000 documents is in use, and disk encryption is not acceptable instead |
| P92 | Sparse vectors in the block codec with a maximum weight per block and MAXSCORE over them; a candidate index for late interaction | A sparse or multi-vector namespace passes the size where exact scoring exceeds 200 ms |
| P93 | Layered namespaces (a branch is a pointer to its parent at a document number, so no `docs` row is copied), and a second centroid level | Branch time on W4-like use exceeds 1 s in practice; a single vector column passes 10M vectors |
| P94 | Append-only audit table of administrative actions, reload of the access file without restart, key expiry, a read-only admin page (`docs/FEATURE-GAPS.md`, section 4) | The instance is operated by people without a shell on the host |

---

## 4. How this fits the rounds

Additions to the existing rounds (the existing packages, their order and their files are unchanged; each addition comes last in its lane and touches only files that lane owns in that round, or new files):

| Round | Lane A (existing, then added) | Lane B (existing, then added) | Added to the round's gate |
| --- | --- | --- | --- |
| 1 | P11, P16, P12, P13, **P71** | P14, P15, **P70** | Kill loop of P70; the client examples of P71 |
| 3 | P31, **P72** | P32 | Hint p99; first query after restart and hint |
| 4 | P43, P44, P45 | P41, P42, **P73** | Alert on forced low recall; sampling overhead; planted shadow fault |
| 5 | P51 | P52, **P74** | Export round trip; restore of every generation |

File check for the additions. P70: `reef/store.py` (lane B in Round 1 through P15). P71: `reef/query.py`, `reef/api.py`, `COMPATIBILITY.md` (lane A through P11 to P13) and `reef/access.py` (nobody's). P72: `reef/api.py`, `reef/operations.py`, new `reef/warm.py` (in Round 3 lane A owns `reef/text_index.py` and `reef/ranking.py`, lane B the vector files and `reef/worker.py`; none of the three is listed). P73: `reef/recall.py`, `reef/ann.py`, `reef/metrics.py`, `reef/worker.py`, new `reef/sampler.py` (lane B owns the worker in Round 4; lane A owns `api`, `readers`, `models`, `source`, `query`). P74: `reef/backup.py`, new files, and `README.md` (lane B through P52).

New rounds:

| Round | Lane A | Lane B | Round-specific gate |
| --- | --- | --- | --- |
| 7 | P75, P76 | P77, P78 | Baseline of W1 to W8 with the model beside it; numbering and compaction under kills; upgrade and the way back; cache budget held on W1 |
| 8 | P79 | P80 | 20,000-filter set property; W2 set times; W5 recall and latency on three data shapes; exact search identical |
| 9 | P81 | P82, P83 | W3 long queries; postings size; W2 recall in every bucket; W6 recall during load |
| 10 | P84, P85 | P86 | W7; boosted shapes; W1 write throughput (or the recorded reason P86 was not built) |
| 11 | P87, P88 | P89, P90 | Phrase and pattern shapes; index bytes and ingest rate after the switch; W4 and W8 branch numbers; downgrade by rewrite exercised |
| 12 | P91 to P94 | | per trigger |

Each new round keeps the six-point gate of the improvement plan's section 4, plus: the shadow comparison of every path that the round puts in front, with zero mismatches over at least 100,000 replayed requests from W1 to W7; and for approximate paths the recall table by data shape and selectivity.

Relation to Round 6. P67 (integer document numbers and packed posting blocks) is what P77 and P81 specify; if its trigger fires before Round 7, build P77 then P81 under their own numbers. P63 is replaced by P85, P64 by P80 and P90, the trigram item of P68 by P88. P61, P62, P65, P66 and the rest of P68 are untouched.

What must be measured first, in order.
1. P01's baseline and its section 5 rows (already planned). They decide P70's pool.
2. After Round 3: the largest column the exact scan answers in 200 ms warm (plan, section 5). It sets the threshold above which P80 matters at all; if it is above the largest namespace in use, P80, P82 and P83 wait.
3. P75 before any of P76 to P90: the napkin models fix block, window and cluster sizes; W1's flush share decides P86; W2, W3, W5 and W7 after Round 5 decide which of P79 to P85 are earned.
4. P73 before P80: no quantised path without the sampler that watches it.
5. One release of shadow comparison before P89.

Rounds 7 and later may overlap Rounds 4 and 5 only in P75's generators (new files). Everything else waits for the Round 5 merge, because P77 changes `reef/store.py` and `reef/index.py`, which Rounds 1 to 5 own.

---

## 5. What a single instance will never match, and what to tell users

| Dimension | turbopuffer publishes | One Reef instance: realistic target | What to tell users |
| --- | --- | --- | --- |
| Data per namespace | 500M documents at 1 TB per shard; 128B at 256 TB sharded; seen 100B vectors at 200 TiB (D/limits, B/ann-v3) | 1M to 10M documents per namespace; codes for 10M x 768 vectors need about 1.3 GB of memory | Above 10M vectors in one namespace, or an index larger than the machine's memory several times over, use the hosted service |
| Data per instance | "Unlimited (seen: 1T+ @ 3PB+)" | One file on one disk; tens of millions of documents, a few hundred GB | Size the disk for the file plus one snapshot; watch `reef_storage_*` |
| Namespaces | "Unlimited (seen: 250M+)" | 100,000 measured by W1 is the claim to make; all share one write lock | Many small namespaces are fine; many concurrently written ones share one writer |
| Warm vector search | 10M x 768 f16: p50 14 ms, p90 17, p99 27 (D/performance) | After P80: 1M x 768, p50 50 ms, p99 150 ms; below the exact threshold, exact and under 200 ms (P32) | Expect tens of milliseconds, not single digits; the answer below the threshold is exact, which the hosted service does not offer |
| Warm text search | 1M documents: p50 13 ms, p99 29; 5M, top 100: 3 to 7 ms (D/performance, B/fts-v2) | After P81: 1M passages, long query, p50 40 ms, p99 120 ms | Same order of magnitude for short queries; long agent queries about three times slower |
| Cold query | p50 874 ms at 10M vectors, 316 ms for text at 1M; about 500 ms as a rule (D/performance, B/turbopuffer) | First query after a process restart under 1 s at 1M documents (P78); after a machine reboot it depends on the disk | Send the warm hint when a session starts; pin the few namespaces that must never be cold |
| Recall | 90 to 95% at 10, sampled on 1% of traffic, filtered queries included (B/continuous-recall) | The same floor (0.90 rolling per column) measured the same way (P73); exact below the threshold and for small filtered sets | Read `reef_ann_recall_rolling`; a column that cannot hold the floor is answered exactly and says so |
| Write latency | p50 165 ms, p90 248, p99 850 per 512 kB (D/performance) | Small writes under 20 ms at p50: a local flush instead of an object-store commit | Reef is faster per write |
| Write throughput | 10k writes/s at 32 MB/s per namespace; "10M+ writes/s" globally (D/limits) | About 1,000 documents per second today; a few thousand after P23 and P89; one writer for the whole file | Bulk loads of hundreds of millions of documents belong on the hosted service, or take hours here |
| Query throughput | 5k+ per second per namespace, 100k+ globally (D/limits) | Tens to low hundreds per second; Python work shares one core, array work does not (P45 decides on reader processes) | Put a cache in front of repeated queries; ask for the reader pool if the sweep shows the limit |
| Branching | Constant time, p50 440 ms; "Unlimited (seen: 10M+)" branches (D/branching, D/limits) | After P90: about 2 s per million documents (the `docs` rows), index shared | Branch per test or per agent run is fine at tens of thousands of documents; it is not instant at millions |
| Copy | 72 MB/s (D/limits) | Local copy, to be measured by W8 | |
| Durability | Committed to object storage before the acknowledgement | A flushed log frame on one disk (P70) | Run incremental backups (P74) on a schedule and ship the chunk directory elsewhere; the backup interval is the most that can be lost if the disk dies |
| Availability | Any node serves any namespace; consistency preferred over availability when object storage is unreachable (D/guarantees) | One process: a restart is downtime (seconds, plus warming); no failover | State the restart time as the availability number; a standby is a restored backup, started by the operator |
| Strong reads | About 10 ms floor per query for the consistency check (B/video-andy-pavlo-cmu) | No floor: every read is a committed snapshot | Reef is stricter and cheaper here |
| Regions, private networking, key management services, replicas, autoscaling | offered | never | Out of scope by decision; use a reverse proxy, disk encryption and the firewall |

The honest summary for a user: on one machine Reef aims at the same guarantees (strong reads, durable acknowledged writes, a measured recall floor) and the same API, at latencies a few times the hosted ones, for namespaces up to a few million documents. It will not match size, cold-start independence from local disks, write and query throughput, or availability.

---

## 6. Open decisions for the owner

| # | Decision | Options | Recommendation |
| --- | --- | --- | --- |
| 1 | Is the second programme (Rounds 7 to 11) approved? | Approve all; approve P75 only and decide after its numbers; decline | Approve the four additions to Rounds 1 to 5 now (P70 to P74: small, and four of them are what the current documentation and operators expect). Approve P75. Decide Rounds 8 to 11 package by package on P75's report: its abandon rule exists for this |
| 2 | A new document number for every stored version (an upsert or a patch retires the old number) | New number per version; a stable number per key with per-index staleness marks | New number per version. Blocks are then never wrong, only partly dead, which is what makes them shareable between branches and makes every reader simple. The price is that a patch re-enters the document's index entries in the tail |
| 3 | Retiring the row tables (P89), a one-way format with a rewrite command | Keep both forever (twice the index bytes, slower writes); retire per kind after a clean shadow release; never | Retire per kind after one release with zero shadow mismatches, as P51's one-way format was accepted. Until then the row tables are also the safety net |
| 4 | Approximate vector search with a statistical bound (P80) and a loop that tunes itself (P73) | Loop on with a 0.90 floor; alert only; never quantise | Loop on, floor 0.90 rolling per column, exact answer with a visible flag when the floor cannot be held. Without the sampler in place, do not ship P80 |
| 5 | Status codes 408 and 413 instead of 503 and 400 | Switch now; setting now and default later; never | Setting in P71, default switched at the Round 5 merge, when P02's deadline pass can be told about both codes in one commit |
| 6 | Positions for every text field or only named ones | All; named by a setting; schema option once the reference publishes one | Named by a setting until the reference's syntax is public; phrases use positions silently where they exist |
| 7 | Backups to object storage | A storage client inside Reef; a content-addressed chunk directory that the operator's tool ships | The chunk directory (P74). It keeps credentials and cloud code out of Reef and is incremental with any tool |
| 8 | Constant-time branches (P93) | Build layered namespaces; publish the linear number | Do not build. Publish the time per million documents after P90 and revisit only if a real workload branches namespaces of millions of documents |
| 9 | Default of the per-query memory budget and of quotas (P76) | 64 MiB as the reference; a larger default; off | Quotas off by default. Memory budget off in Round 7 and 256 MiB by default once the block paths charge it, because row paths allocate far more per row than the reference engine |
| 10 | Default budget of the memory tier (P78) | A quarter of the memory limit, at most 2 GiB; fixed 1 GiB | A quarter, at most 2 GiB: it fits the 4 GB limit of the shipped container configuration beside eight queries |
| 11 | Group commit (P86) | Build; build only on evidence | Only if P75 shows the flush at a fifth or more of a small write's time |
| 12 | Encrypted namespaces | Stay scan-only; P91 | Stay scan-only and recommend disk encryption for data that must be indexed, until the trigger of P91 is met |
| 13 | The proposed additions inside existing packages (concurrent model groups in P43; hosted model names and 504 in P14; a per-client conformance job in new test files that use P02's harness) | Hand them to the packages' implementers; make them separate packages | Hand them over as notes; each stays inside the files its package already owns |
