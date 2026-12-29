# Use-case plan: thirteen customer stories replayed on Reef

This file is the plan that follows the replay of thirteen published turbopuffer customer stories on Reef, and the durable record of its work. A new session resumes from it: read the state table, then the logs named below.

It has two sources. The first is the replay: thirteen engineers each read one story, wrote a script that imitates it through the official Python SDK (3.5.0), and measured Reef. The second is [API-MAP.md](API-MAP.md), rechecked on the merged master: after round U4 1,436 of 1,682 applicable documented items are done, 210 partial, 36 missing. [COMPAT-ROUNDS.md](COMPAT-ROUNDS.md) lists what its three rounds left open.

Read the numbers with three limits in mind.

- The scale is small. The largest replay held 325,812 documents; the customers hold 200 million to 10 billion. No figure here can be set against a figure in a story.
- The machine was shared. One Reef process, the load client and up to twelve other engineers' servers ran on the same 4 cores. Timed sections took a common lock, but untimed work of others still ran. One concurrency figure differed by a factor of two between two runs.
- The data is synthetic: clustered random vectors with a fixed seed, generated texts, no model. Recall on real embeddings may differ. "Cold" mostly means "Reef restarted"; the file cache of the operating system stayed warm unless a row says otherwise.

The replay scripts are in `reef/benchmarks/use_cases/<story>.py`. The engineers' logs are `reef/.agent/usecase-<story>.md` and the collected results are `reef/.agent/usecases-final.json`; both are local working files, not part of the repository, so this document repeats every number it relies on.

## How to resume

1. Read the state table in [State](#state). An item without "done" is not finished.
2. Each lane keeps a log `reef/.agent/uN-<lane>.md` with one section per item: reproduced, design, changed files, tests run, measurement, what is left. Write the section before starting the next item.
3. Before the first gate, run `ruff format benchmarks/use_cases`. `ruff check .` passes, but `scripts/verify.sh` also runs `ruff format --check .`, and eleven of the thirteen story scripts are not in that format yet.
4. A round ends with its gate row. Until the gate is done, no lane of the next round starts on a file that the open round owns.
5. Update the state table when an item or a round ends, and correct the rows of [API-MAP.md](API-MAP.md) that the item changes in the same commit.

## Rules

- Two or three lanes per round. A lane edits only the files it owns in that round and reports anything it needs elsewhere in its log. The few hand-overs between lanes are named in the items and, for each round, below its lane table.
- Failing test first, smallest fix, then only the tests of the touched files. The whole suite runs once, at the end of the round (`scripts/verify.sh`: tests, model checks, SDK comparison, locked answers, compatibility suite).
- Every answer must stay equal to the exhaustive scan. `REEF_INDEX=0` is the reference; the differential tests compare each read path with it. A path that cannot be made equal is not merged.
- A Lean or TLA+ model that covers changed behaviour is brought in step in the same lane; see `reef/VERIFICATION.md` for which model covers which module.
- Python, one process, one SQLite file, single instance. Compatibility with the turbopuffer API must not get worse: the SDK comparison (121 of 121), the 207 locked answers (171 of them recorded again in U1: 48 for the documented 401 sentence, 12 for the documented 404 sentence, 111 for logical bytes in bills and metadata) and the compatibility cases (489 at the start) stay green, and a status code or body changes only towards the documented one.
- Not to be changed: a query without `rank_by` stays refused (until the owner's decision of 2026-12-29, since when it is ordered by `id`), base64 vectors stay little-endian float32, a write-only key stays refused for conditional and filter writes.
- Each item ends with a measurement. Run the story script named in the item before and after the change on the same machine, under the timing lock, and write both numbers into the log. A target that is missed is reported with the reason, not adjusted. Several figures came from one-off scripts that were not kept (noisy neighbours in Notion, writes during a delete, key files, 300,001 namespaces, forced probing); the story's log says which. The lane first adds such a probe as a phase of the story script, and that is part of the item. The scripts take `--scale`; use the scale of the table below.

## What the customers do

One row per story. "Shape" is how the customer lays out namespaces. The last two columns are what the replay found on Reef.

| Story | Use case | Namespace shape | Features used | Worked on Reef | Did not work, or only partly |
| --- | --- | --- | --- | --- | --- |
| Delphi | A question is answered by "digital minds": three hybrid searches pick the minds, a fan-out searches each of them | 1.5M+ small, mostly cold namespaces (median under 10 documents) and 3 always-hot indexes of up to 10M documents | Hybrid multi-query with RRF, native embedding (bge-m3, 1,024 dimensions), reranking, cold namespaces that warm on demand | Whole request pattern through the SDK; recall@10 0.998; a mind answers in 7 ms, 10 ms after a restart; writes found at once | The hot 105,000-document index: 355 ms per hybrid query, and fewer queries per second with more clients. No model included. Startup work per namespace |
| Notion | Search behind Q&A and research over workspace pages | 10M+ namespaces, one per workspace, about 1,000 documents each on average | Prewarm on dialog open, consistent reads during heavy writes, permission filters on UUID arrays, conditional upserts | No wrong row in 100 permission-filtered searches; 0 of 589 acknowledged writes lost after `kill -9`; all 305 edits found by the next query | One busy workspace slows the others 7 to 30 times; filter writes read the whole workspace; deleting 20,000 chunks holds the write lock 5.9 s; no high availability |
| Linear | Workspace search, similar issues, and delta sync of change history | 4M+ namespaces, one per (organisation, table) | Hybrid over six namespaces in parallel, client fusion, Cohere rerank, native embeddings, CMEK per namespace, array filters | Delta sync equals the exact id list and its time follows the rows returned; conditional writes; 2,111 namespaces | Six parallel queries are slower than six in sequence (711 against 177 ms); 429 at 4 users without retries; encrypted namespaces are scanned (1.8 s) |
| Atlassian | Workplace search and chat over tickets, pages and files | Millions of namespaces, one per customer; active ones cached | Vector search with permission filters, hybrid as an experiment, CMEK, BYOC | recall@10 1.0; 200 late connector events, none applied; small tenants in 6 to 10 ms | Deleting a 120,000-chunk tenant takes 54 to 62 s and other tenants' writes fail with 503; probing collapses at 4 clients; a key for `tenant-1` reads `tenant-10` |
| Superhuman | Mail search and "Ask AI" over an inbox | Hundreds of thousands of namespaces, one per inbox, 1 to 5 years of mail | Hybrid multi-query with filters, warm hint, strong consistency, bulk migration, encryption at rest | 50 of 50 new mails found at once; warm hint cut a first search from 261 to 84 ms; classification and auto-archive | Single writes fall from 85-99/s to 19-24/s beside 4 searching clients; deleting one 24,000-mail inbox stops all writes for 18 s; encrypted inboxes are scanned |
| Readwise | Chat over a reader's saved highlights | 200k+ namespaces, about 5,000 documents each, some with 100,000+ | Hybrid search, query-only native embedding with truncation to the column size, import of 100,000 highlights at once | Ordinary readers: 13 ms p50; query embedding on an existing column; export, sync, conditional upsert | A reader with 100,000 vectors of 1,536 dimensions: 1.7 s per search, 21 s with four at once; an embedding longer than the column gives 502; 16 parallel import batches give six 503 |
| Mem0 | Memory layer for AI agents | 150k+ namespaces, one per customer, up to millions of memories | Filtered hybrid search, strong consistency, add/correct/forget, their open-source adapter | The adapter runs once its address contains `{region}`; no stale read after 400 single writes on each of two namespaces; no row outside a filter | Hybrid under a broad filter 344 ms; forgetting one user reads 120,000 memories (1.8 s); `approx_logical_bytes` is about 5 times too high |
| Pylon | Support search for an AI agent | 50k+ namespaces, one per customer, few active | Vector search with a type filter, periodic full reindex, rebuild into new namespaces for a new embedding | No leak between tenants in 100 checks; reindex, conditional upserts, RRF, full text; idle namespaces cost only disk | Throughput peaks at 2 clients (105/s) and falls to 57/s at 8; 429 at 32 clients even after SDK retries; no figures per tenant |
| PlayerZero | Code search for a debugging agent | 45k+ namespaces, one per branch of each repository | `copy_from_namespace` or `branch_from_namespace` per branch, diff writes, delete after merge, vector search | Branches are correct and outlive their parent; recall 1.0 on changed branches; 28 ms p50 on 30,000 chunks | A branch of 30,000 chunks takes 8 to 11 s and a delete 14 to 15 s, and every other write waits; a branch takes 80 % of the space of a copy |
| Legora | Search over law-firm documents | 10M+ namespaces, one per legal matter, very uneven in size | Filtered hybrid search, CMEK that the firm rotates and revokes, strong consistency, pinning planned | Hybrid with filters; ethical-wall search over permitted matters; uploads found by the next search | A matter with a customer key has no index: 2.6 s per search at 10,000 chunks, all queries time out at 20,000 with 8 agents; key changes need a restart |
| Kepler | Research over filings for analysts | A few shared namespaces of 100M+ documents and many small private ones | Parallel hybrid searches with RRF, weighted BM25 over title and text, external reranker, verifier reads | 40 of 40 figures traced to their chunk; private namespaces in 13 ms | Shared namespace at 102,000 chunks: 446 ms; weighted BM25 ranks every matching document; recall@10 0.81 under a 6 % filter; the recall endpoint says 1.0 |
| fal | Search of generated images and videos | 225k+ namespaces, one per account | Hybrid search with inclusion lists of 1,000+ ids, tags, consistent reads, isolation by infrastructure | 150 of 150 saved assets found at once; never an asset outside a list; recall 1.0 with default settings | Lists of 1,000 to 10,000 ids cost 101 to 312 ms; throughput falls from 49/s to 17/s at 4 clients; a key prefix opens a longer account name |
| TELUS | Personal chatbots over uploaded files | 300k+ namespaces, one per chatbot | Vector search, pre-warming, unlimited namespaces, isolation per chatbot | 300,001 namespaces answer in 6 ms with 217 MB of memory; no slowdown from their number | p99 passes 100 ms at 8 clients; at 32 most requests get 429; `/metrics` takes 682 ms and startup checks 548 s at 300,001 namespaces |

Across the stories the shape is the same: many namespaces of which few are busy, hybrid or vector search with filters, reads that see the last write, and a fan-out of several queries per user action. Five stories name customer-managed keys or encryption at rest, and eight replays tried an encrypted namespace. Five stories use or plan a fan-out over several namespaces.

## Measured on Reef

Small scale, shared 4-core machine, one run per figure unless stated. p50 unless stated. "c" means parallel clients.

| Story | Scale replayed | Key numbers |
| --- | --- | --- |
| Delphi | 6,003 namespaces, 193,000 documents, 1,024 dimensions f16, file 1.45 GB (body format 2) | Whole question 470 ms (p99 804). Hybrid on 105,000 documents 355 ms; on 15,000 documents 98 ms; on one mind 7.0 ms. ANN alone on the large index: 5.4 QPS at 1 c, 1.4 QPS at 8 c. Mixed load 7.6 / 4.8 / 4.3 / 2.9 QPS at 1 / 4 / 8 / 16 c, 134 x 429 at 16 c. recall@10 0.998. Namespace creation 65/s. Startup work 11.8 s. `delete_by_filter` for 105 of 105,000: 1.4 s. Memory 77 MB after a restart, peak 1,239 MB |
| Notion | 1,000 workspaces, 61,639 chunks, 256 dimensions, then 5,000 tiny namespaces, file 1,051 MB (format 1) | Backfill 1,045 documents/s. Q&A on small workspaces 8.1 ms, on 20,005 chunks 80.9 ms. 58.8 answers/s at 1 c, 48.8 at 4 c; with 2 writers 13.6/s at 40 c with 4,001 x 429. A small tenant beside 16 loud clients: 434 ms against 13.7. `patch_by_filter` for 5 chunks among 20,005: 355 ms, by id 10.5 ms. Delete of 20,000 chunks 5.86 s. `kill -9`: healthy after 0.43 s, nothing lost |
| Linear | 325,812 documents, 2,111 namespaces, 256 dimensions; sync histories up to 200,000 actions; file 1,389 MB | Six-table search of 40,000 documents 397 ms; with a permission filter 814 ms. Delta sync 45,000 actions behind: 281 to 328 ms, the same at 50,000 and 200,000 actions. 6.6 / 5.8 searches/s at 1 / 8 users by default, 8.5 / 9.3 with `REEF_MAX_CONCURRENT_QUERIES=1`. Encrypted 10,000 documents: 1,847 ms. Sync backfill 15,317 documents/s |
| Atlassian | 1,002 namespaces, 179,048 chunks, 256 dimensions, file 1.43 GB (format 2) | Small tenants 6.4 ms (hybrid 8.9). 120,000 chunks: vector 74 ms, with permission filter 90 ms, hybrid 543 ms, facets 472 ms. Hybrid on small tenants 96 / 39 / 31 / 22 per s at 1 / 4 / 8 / 32 c. Probing at 120,000: 11.1/s at 1 c, 3.5/s at 4 c. Tenant delete 54 to 62 s with three 503 for others. Filter write for 708 chunks 2.55 s. Encrypted 8,000 chunks: hybrid 986 against 45 ms |
| Superhuman | 1,702 namespaces, 54,000 mails, 256 dimensions, file 1.06 GB (format 1) | Hybrid 19.9 ms on small inboxes, 82.8 ms on 24,000 mails (p99 233.5). Searches 78 / 38 / 28 per s at 1 / 8 / 32 c. Single writes 85-99/s alone, 19-24/s beside 4 searching clients. Write lock held 4.5 ms per write alone, 51 ms beside 4 searches. Inbox delete 17.5 to 18.8 s; 4 of 4 other writes got 503. Encrypted inbox 1,153 against 28 ms |
| Readwise | 401 namespaces, 159,271 highlights, 1,536 dimensions f16, file 1.09 GB (format 2) | Ordinary reader 13.3 ms. 100,000 highlights: 1,744 ms by default, 424 ms with a 1.5 GB vector cache, 260 ms at 120,000 (probing). Four searches at once on that reader: 21.2 s each. Import 418 documents/s; 16 parallel batches: six 503. Chats 55 / 39 / 33 / 32 per s at 1 / 4 / 8 / 32 c. Disk per document 44.8 KB in format 1, 10.9 KB in format 2 |
| Mem0 | 801 namespaces, 136,287 memories, 512 dimensions, file 1.1 GB (format 2) | Hybrid on 120,000 memories: 142 ms unfiltered, 344 ms with a project filter, 12 ms with a user filter. BM25 alone: 12 ms unfiltered, 214 ms with the project filter. Small customers 7.1 ms. Mixed load 22.9 / 13.6 / 13.2 searches/s at 1 / 8 / 32 c, p99 0.3 / 5.7 / 8.2 s. Forget a user 1.84 s. recall@10 0.997 to 1.0 |
| Pylon | 360 tenants, 28,627 documents, 384 dimensions, plus 3,000 idle namespaces, file 0.7 to 0.9 GB | Agent search 8.1 ms (p90 11.9), hybrid 15.2 ms (p90 23.2). 65 / 105 / 80 / 57 / 59 searches/s at 1 / 2 / 4 / 8 / 16 client processes. With `REEF_MAX_CONCURRENT_QUERIES=2`: 66 to 70/s from 2 to 16 clients. Startup check of 3,360 namespaces 6.7 to 8.2 s |
| PlayerZero | 203 namespaces, 150,000 logical documents through branches, 256 dimensions, file 1.08 GB (format 2) | Branch of 30,000 chunks 7.7 to 10.8 s, copy 12.5 s, delete 14.1 to 14.7 s; a write elsewhere waits as long, one 503. Branch of 300 chunks 69 ms. Vector search 27.7 ms on 30,000 chunks. A branch adds 198 MB, a copy 250 MB. 16 agents: 54 searches/s, p99 803 ms |
| Legora | 413 namespaces, 44,850 chunks, 256 dimensions, database on a RAM disk | Hybrid on 10,000 chunks 58.8 ms; with a customer key 2,648 ms; 20,000 chunks with a key 5,129 ms. 8 agents on the keyed matter: 0.3 searches/s, memory 1.26 GB; at 20,000 chunks all eight got 503 and memory reached 2.07 GB. Small matters 6.3 ms plain, 11.0 ms keyed. Phrase filter p95 1.6 s |
| Kepler | 546 namespaces, 149,409 chunks, 256 dimensions, file 1,068 MB (format 2) | Hybrid on 102,000 chunks 446 ms; with a company filter 36 ms; with BM25 on text only 185 against 535 ms. One question (6 searches + 5 reads): 1.2 s for 1 analyst, 9.0 s for 4; 3.0 s for 4 with a cap of 2 running queries. recall@10 0.945 unfiltered and 0.81 with a 6 % filter on the probing path, 0.99 on the exact path at 11 ms more. Replace a filing by filter 1.7 s |
| fal | 3,400 namespaces, 40,000 assets, 768 dimensions, file 632 MB (format 2) | Hybrid 12.2 ms over all accounts, 111 ms on 20,000 assets. With an inclusion list: 20 / 101 / 189 / 312 ms at 100 / 1,000 / 5,000 / 10,000 ids. 49 / 17 / 19 answers/s at 1 / 4 / 8 c by default; 35 / 41 / 52 with a cap of 1. Search over 50 accounts by fan-out 451 ms. Startup 6.3 to 8.2 s for 3,340 namespaces |
| TELUS | 20,500 namespaces with 52,168 chunks of 768 dimensions; second run 300,001 tiny namespaces | Search 6.1 ms (p99 20.1). 199 / 122 / 99 / 97 / 43 searches/s at 1 / 4 / 8 / 16 / 32 c; 2,097 x 429 in 8 s at 32 c. 300,001 namespaces: search 6.1 ms, memory 217 MB, `/metrics` 682 ms, startup check 548 s. Encrypted 1,000 chunks 85.5 against 9.8 ms |

Three results hold in every story. Answers were right wherever they were checked against an exact scan with default settings below 100,000 vectors. A write was visible to the next query in every one of more than 1,500 checks. No acknowledged write was lost, and no story reports an answer with status 500.

For this plan one more measurement was made on the same machine, outside the server, to size the first item. Distances of 100,000 vectors of 256 dimensions: 49 ms with the present arithmetic (blocks of 512 rows converted to float64, row-wise sum), 6.2 ms as one float32 matrix product. For 105,000 vectors of 1,024 dimensions: 219 ms against 27.6 ms. With four threads at once, one round took 187 ms against 9 ms at 256 dimensions. A second run on an idle machine, with one BLAS thread, shows that the present loop also runs partly in parallel: one scan of 100,000 x 256 took 111 ms and a round of four 212 ms, one of 20,000 x 1,024 took 73 ms and a round of four 59 ms. The float32 product took 7.3 and 8.0 ms, and 5.5 and 4.2 ms. So the gain is less arithmetic first, and less waiting for the interpreter lock second. The largest difference between the two results was 2.9e-07, and the ten nearest by float32 with a small margin contained the ten nearest by float64.

## What is lacking

One list of causes, merged from the stories and from the section "What is missing or partial, by value" of [API-MAP.md](API-MAP.md). A cause that several stories met is listed once, with the stories named; the number of stories is its weight. Map rows are given by their numbers. "New" means the map has no row for it.

Sizes: S is about one agent-hour, M half a day, L more than a day. Value is for an operator who runs one of these thirteen workloads on Reef.

### Checked a second time

Every lack that is called a wrong answer, an error or high value, except L30 (one machine, by design), was probed again with new code and other data: 102,000 documents of 256 dimensions, an otherwise idle machine, one run. "Yes" means that the effect appeared, not that the figure was the same.

| Lack | Seen again | Figures, and what the second look changed |
| --- | --- | --- |
| W1 | Yes, with a narrower cause | A share of 6.25 % as one `Eq` gave recall@10 1.0. The same share as an `And` of two conditions gave 0.847 (worst query 0.3), and 10,000 random ids gave 0.955. Without a filter 1.0; Kepler's 0.945 did not appear on this data. The exact scan was also faster: 74 ms against 160 ms. See U1-A3 |
| W2, W3, W6 | Yes | `tenant-10` read with the key for `tenant-1`; 30,173 against 6,152 bytes per document, and 6,164 for vectors of ones; `[]float` with status 200 |
| W4 | Partly | With the filter sent along the endpoint gave 0.90 where queries got 0.847. Without it 1.0 |
| W5 | Yes | `vector-probe` for a page of 5,000 rows, which scans exactly; `bm25-stream` for a formula that ranked 102,000 documents |
| L1 | Yes, less steep | Small tenants 236 / 131 / 100 / 56 hybrid searches/s at 1 / 4 / 8 / 32 clients. Probing 7.0 / 6.0 / 5.0 per s at 1 / 4 / 8, no collapse. Six parallel queries took 5.5 times the sequence on the plan `candidates` (725 against 132 ms), twice on small tenants (59 against 28), else 1.1 to 1.2 times |
| L2 | Yes | 4.5 ms alone, 74 ms beside 4 loud clients, 320 to 353 ms beside 16. Four clients queue for nothing, so admission is not the whole cause. See U2-B1 |
| L3, L4 | Yes | 2,312 against 42 ms at 10,000 documents; 1,255 ms by filter against 14 ms by id for 17 of 102,000 |
| L5, L6 | Yes | New key 401, removed key 200, until a restart; 39.3 against 8.7 KB per document of 1,536 dimensions |
| L7, L17 | Yes | Delete of 102,000 documents 38.7 s with 503 for another tenant after 15 s; of 20,000 5.6 s. Branch of 20,000 4.6 s, copy 8.6 s; a write elsewhere waited as long |
| L9 | Yes, and one more case | New: (f), two columns that fit the cache one at a time. See U1-A2 |
| L10 | Yes, with a limit | Weighted formula 684 ms, its parts 127 and 53. The filter costs time only for rarer words (60 against 8 ms); for very common words the filtered way is the faster one (118 against 235 ms) |
| L11 | Yes | 502 "Invalid vector from model" from a stub that returns 4,096 numbers |
| L13 | Yes, with another victim | 140 single writes/s alone, 21 beside 4 searching clients. Sixteen parallel imports all ended, after up to 32 s, but a one-document write of another tenant got 503 after 16 s. See U2-A4 |
| L22 | Partly | The 503 already carries `retry-after-ms` and `x-should-retry`. Missing are the standard `Retry-After` and a message that names the queue |
| L23 | Yes | All three forms 400 |

### Wrong answers, data loss and exposure of data

No data loss was found. `kill -9` during writes lost none of 589 acknowledged writes (Notion), an asynchronous copy survived `kill -9` (PlayerZero), and no read was stale. What follows are wrong or misleading answers, and one way to expose a tenant's data by configuration.

| No | Lack | Evidence | Who is affected | Kind | Value | Size | Modules |
| --- | --- | --- | --- | --- | --- | --- | --- |
| W1 | Vector recall falls below 0.9 once clusters are probed and a filter of several conditions keeps a small or middle share of the documents, or an id list lies far from the query. The rule that ranks few matches exactly goes by the matches of the most selective single condition, not of the whole filter | Kepler: recall@10 0.81 with a 6 % filter and 0.945 without, worst query 0.3 to 0.4, on 102,000 vectors. fal: 0.94 with 10,000 ids when probing is forced. Notion: 0.986 when forced. Rows V5, A114, F106; round 3 of the compatibility work left 0.93 open | Every namespace above 100,000 vectors: shared corpora (Kepler, Delphi), large tenants (Atlassian, Mem0) | Wrong answer | High | M | `ann.py`, `vector_cache.py` |
| W2 | A key limited to a name prefix also opens every namespace whose name starts the same: the key for `tenant-1` reads `tenant-10`. A key holds one prefix only | Atlassian, Superhuman, Pylon, Kepler, fal (each read another tenant's rows with status 200); Legora (a list of prefixes is refused at start). Row A192 says only "isolation by prefix" | Any operator who gives tenants their own keys | Exposure of data | High | S | `access.py`, `proofs/Access.lean` |
| W3 | `approx_logical_bytes` counts a dense vector as JSON text: 4.3 to 5 times the billed size, and it changes with the digits | Mem0: 30,168 bytes per document in the metadata, 6,152 in the write bill. PlayerZero: 6,238 against 1,460; billed query bytes follow the larger figure. Row S152 is marked done | Anyone who sizes, limits or charges per tenant from the metadata; Mem0's adapter reads the field | Wrong answer | Medium | S to M | `index_meta.py`, `source.py`, `bodies.py` |
| W4 | The recall endpoint answers 1.0 where real queries reach 0.95 or 0.81 | Kepler: `recall(num=10, top_k=10)` gave 1.0 on the namespace of W1. It samples stored vectors and no filter unless one is sent. Rows V38, V52: only a column named `vector` | Operators who trust the figure | Wrong answer (diagnostic) | Medium | S | `recall.py`, `sampler.py`, README |
| W5 | `x-reef-plan` names a cheaper path than the one that ran | Kepler: `bm25-stream` for a weighted BM25 formula that ranked 103,920 documents. Round 3 note: `vector-probe` for a search that ended in the exact scan | Operators and engineers reading plans | Wrong answer (diagnostic) | Medium | S | `plan.py`, `text_index.py`, `ann.py` |
| W6 | A list of numbers patched into an undeclared attribute is stored as a filterable `[]float`, not as a vector, without a word | fal: `patch_columns` with 512 floats returned 200; 396 assets grew the file by 55 MB and a later filter write took 2.2 s instead of 0.27 s. The hosted behaviour is not confirmed; rows S117, A90 | A customer who moves to a new embedding | Wrong answer (suspected) | Low until confirmed | S | `schema.py`, README |

### Errors, missing features, speed, operations and limits

Ordered by weight: the number of stories first, then value.

| No | Lack | Evidence | Who is affected | Kind | Value | Size | Modules |
| --- | --- | --- | --- | --- | --- | --- | --- |
| L1 | More clients give fewer answers per second, and from 16 to 32 clients requests are refused with 429 | All 13 stories. TELUS 199 to 99/s from 1 to 8 clients; Atlassian 96 to 31; fal 49 to 19; Delphi ANN 5.4 to 1.4 QPS. A cap of 1 or 2 running queries gave 2 to 4 times more under load in Linear, fal and Kepler, but worse p99 in TELUS. Six parallel queries of one search took 711 ms, in sequence 177 ms (Linear). Rows A112, A69, A71, Q95, A110, A97 | Everyone with more than one user at a time; every fan-out | Scale limit | High | M, then L | `vector_cache.py`, `ann.py`, `text_index.py`, `admission.py`, `config.py` |
| L2 | One busy namespace takes all query places; there is no share or quota per namespace or key | Notion (13.7 to 434 ms, 3 of 22 refused), Atlassian (5 answers and 26 x 429 in 12 s), Mem0, Superhuman, Pylon, Legora, Delphi, Linear, Readwise, TELUS. The 16 places per namespace protect nobody, because the server-wide 8 + 16 comes first; only requests of many subqueries reach them. Even without a queue the loud queries slow the others (74 against 4.5 ms beside 4 clients). New; related A112, A192 | Every multi-tenant operator | Operations | High | M | `admission.py`, `api.py`, `tla/QueryAdmission.tla` |
| L3 | Encrypted namespaces have no index: every query reads and decrypts every document | Linear (1,847 ms at 10,000), Atlassian (986 against 45 ms), Superhuman (1,153 against 28), Legora (2,648 against 59; time-outs and 2 GB of memory at 20,000), Kepler, Pylon, PlayerZero, TELUS (503 under the Compose memory limit at 4,000). Row A171 | Customers with customer-managed keys; five stories name them | Slow, then error | High | L | `vector_cache.py`, `ann.py`, `source.py`, `readers.py`, `layout.py` |
| L4 | `patch_by_filter` and `delete_by_filter` read every document of the namespace | Delphi (1.4 s for 105 of 105,000), Notion (355 ms for 5 of 20,005; 10.5 ms by id), Linear, Atlassian (2.5 s), Superhuman, Mem0 (1.84 s), Kepler (1.7 s), fal, Legora. Written in the README under Limits; no map row | Permission changes, forgetting a user, replacing a file, retention rules | Slow | High | M | `store.py`, `writes.py` |
| L5 | Keys change only by file edit and restart: API keys and encryption keys. Lookup compares a request with every key in turn | Named in 10 stories; tried by Atlassian, Legora, Mem0 (150,000 grants: 11.5 ms per request, 3.5 s to start). Rows A2, A172, A173, W114 | Operators who add or remove customers; a revoked customer key keeps working until the restart | Operations | High | S to M | `access.py`, `layout.py`, `api.py` |
| L6 | The default document format takes 1.7 to 4 times the disk of format 2 | Readwise (44.8 against 10.9 KB per document), Mem0 (46.1 against 12.8), TELUS (26.5 against 9.3), Kepler (15.1 against 6.7), fal (33 against 15.8), Pylon (24.6 against 14.9), Superhuman (222 against 110 MB), PlayerZero (11 against 6.4 KB per branched row); Notion stored 17 KB per 5.9 KB chunk in format 1. New in the map | Everyone; storage cost is the main argument in several stories | Disk | High | S, after the conditions in [NEXT.md](NEXT.md) | `config.py`, `store.py`, tests |
| L7 | Deleting a namespace is one write transaction as long as the namespace is large; every other write waits and fails with 503 after 15 s | Notion (5.9 s for 20,000), Superhuman (17.5 to 18.8 s for 24,000; 4 of 4 other writes failed), PlayerZero (14 to 15 s for 30,000), Atlassian (54 to 62 s for 120,000), Linear, Legora. New; row S212 is done for the result | Offboarding, merged branches, closed accounts | Error for other tenants | High | M to L | `store.py`, `maintenance.py`, `worker.py`, `api.py` |
| L8 | No figures per namespace, no memory of the process in `/metrics`, and `/metrics` reads every namespace at each scrape | Notion, Mem0, Pylon, Superhuman, fal, PlayerZero (nothing says which write holds the lock), TELUS (682 ms per scrape at 300,001 namespaces; search p99 12.8 to 47 ms while scraping). New | Operators | Operations | Medium | S to M | `metrics.py`, `sampler.py`, `api.py` |
| L9 | The vector path is slower than it needs to be, and its choice of path ignores the cache. (a) The exact scan converts every block to float64. (b) A column is scanned exactly up to 100,000 vectors whatever its size, so 100,000 x 1,536 does not fit the cache and is read from the database for every query. (c) Probed vectors are read from the database for every query and never cached. (d) The warm hint loads nothing for such columns. (e) A filter or id list of medium size reads documents instead of the cached column, and suffers most from parallel queries. (f) Two columns that fit the cache only one at a time push each other out, and every query then reads a whole column from the database | Delphi (182 ms ANN on 105,000 x 1,024; 50 ms on 15,000 x 1,024, where the bare matrix product takes 4 ms), Readwise (1,744 ms at 100,000, 260 ms at 120,000, 21 s with four at once), Atlassian (probe 14 to 3.5/s), Kepler, Mem0, Linear (candidates 21 ms against 13 ms exact), fal (lists: 48 to 196 ms), second look for (f) (20,000 x 1,024 twice: 189 ms per query against 54, and 2.7 against 37 per s with four clients). Rows Q202, S224, Q204; [NEXT.md](NEXT.md) task 7 | Every namespace from about 15,000 vectors up | Slow | High | M + M | `vector_cache.py`, `ann.py`, `warm.py` |
| L10 | Text ranking: a formula of several BM25 parts (`Sum`, `Product`, `Max`) loads every posting into Python objects and ranks document by document; BM25 under a broad filter and with very common words is slow | Kepler (522 ms against 109 + 42 for the parts), Linear (163 ms hybrid, 24 ms vector part), Mem0 (214 ms with a project filter, 12 without), Atlassian (491 ms, 1.2 s unfiltered), Delphi (58 ms). Rows Q3, Q4; T16 to T24 check scores only | Hybrid search with field weights, which the hybrid guide recommends | Slow | High | M + M | `text_index.py`, `ranking.py` |
| L11 | No embedding model is included; one endpoint and token for all models; a longer embedding is refused instead of cut to the column; no default prompts | Delphi, Linear, Readwise (502 "Invalid vector from model"), Pylon, Kepler. Rows D55, D94 to D119, D127, D57, D67, Q18 to Q20 | Customers who moved to native embeddings (Delphi, Linear, Readwise) | Missing feature | High in the map; the planned part is small | S + M | `models.py`, `provider.py` |
| L12 | Startup looks at every namespace in its own write transaction: about 2 ms each | Delphi (11.8 s at 6,003), Pylon (6.7 to 8.2 s at 3,360), fal, TELUS (548 s at 300,001, nothing to repair). Row A87 was tested with 300 namespaces | Many-namespace operators; each key change is a restart today | Scale limit | Medium | S to M | `index.py`, `maintenance.py` |
| L13 | One writer: single writes fall to a quarter beside searches; small namespaces are created at 43 to 101 per second; parallel imports end in 503, and writes wait in order of arrival, so the import of one tenant also makes the small writes of others fail | Superhuman (85-99 to 19-24 writes/s; lock held 4.5 ms alone, 51 ms beside 4 searches; 1.1 ms per mail in a batch of 200), Readwise (six 503 of 16), second look (503 after 16 s for another tenant), Delphi, Notion, Pylon, TELUS, Mem0. Rows A96, A97, W204, Q209 | Steady streams of small writes; onboarding | Slow, error | High | M + S | `store.py`, `tla/Durability.tla` |
| L14 | Only one external reranker; hosted model names are refused | Delphi, Linear, Pylon, Kepler. Rows D142, D155 to D161, Q98, Q99 | Hybrid search with a learned last step | Missing feature | Medium | S to M | `models.py`, `provider.py` |
| L15 | No audit log: nothing records which key read or changed what | Linear, Atlassian, Legora, Kepler, TELUS, Notion. Rows A199 to A215, A282 | Enterprise and legal customers | Operations | Medium | M | new `audit.py`, `api.py` |
| L16 | No query over several namespaces; a fan-out costs one request per namespace in one process | Delphi (75 ms for 5 minds of 7 ms each), fal (451 ms for 50 accounts), Linear, Legora, Kepler. Not in the turbopuffer API either | Fan-out designs | Slow | Medium | M, an extension | `api.py`, `query.py` |
| L17 | Branch and copy take time and space in proportion to the namespace, in one write transaction | PlayerZero (7.7 to 10.8 s and 198 MB for 30,000 chunks; other writes wait; one 503), Atlassian (copy 4.0 s for 8,000). Rows W89, Q206, V95, D3, W216; D5 gives 430 to 659 bytes per row where 6.6 KB were measured | Branch-per-namespace designs, key rotation by copy | Slow, error for others | High for PlayerZero | L | `store.py`, `index.py`, `operations.py` |
| L18 | Memory of the process stays high after parallel queries | Delphi (985 MB, cache 126 MB), fal (695 MB seven minutes later), Readwise (peak 1.6 GB), Legora. README, Limits; still open in the compatibility rounds: compiled patterns | Operators who size the machine | Memory | Medium | M, measure first | `vector_cache.py`, `deadline.py`, `filters.py` |
| L19 | Warm hint, pinning and cache counters show no effect; the first searches after a restart are slow (Kepler: 1,684 ms, still 839 at the fourth) | Notion (10.9 ms without, 12.9 with the hint; `cache_temperature` always cold), Atlassian, Kepler (pinned 437 ms, unpinned 446), Pylon (150 hints one at a time), Delphi. Rows Q133, Q134, S246, S184, Q202 | Customers who prewarm on dialog open | Missing feature | Low to medium | S to M | `warm.py`, `api.py` |
| L20 | Counts and facets fall back to slow paths: groups on an attribute that many documents lack; facets under an `Or` of permission conditions; counts under many wide ranges | Superhuman (348 ms, plan scan, 70 % nulls), Atlassian (572 ms against 39 ms), compatibility rounds "still open" (4.2 s on 60,000 documents) | Facet displays under permission filters | Slow | Medium | M | `counts.py`, `source.py` |
| L21 | A filter or `Decay` inside a ranking formula scans the namespace | Kepler (1,360 ms for a filter boost), Atlassian (2.5 s for a recency boost). README, Limits | Boosted rankings | Slow | Medium | M | `text_index.py`, `ranking.py` |
| L22 | The write queue's refusal says "Storage unavailable" and gives its retry time only as `retry-after-ms`, not as `Retry-After`; a name with a slash gives a bare 404; a body over the limit gives 400 where the reference gives 413 | Readwise, Superhuman, PlayerZero, Atlassian (an SDK retry of a timed-out delete then meets 404), fal. Rows A78, A21, A75, A63 | SDK users reading errors | Error | Medium | S | `api.py`, `store.py` |
| L23 | Packed vector columns are refused: a flat list of numbers for `vector`, and a base64 string or flat list for a vector attribute with another name | Rows K81, K82: 400 over plain HTTP and the TypeScript SDK 2.16.0. No story met it, because the Python SDK converts | TypeScript and HTTP users, second vector columns | Error | Medium | S | `writes.py` |
| L24 | A phrase filter with common words is slow | Legora (p95 1.6 s on 10,000 chunks). Row F98 | Legal and quoted-phrase search | Slow | Medium | L (token positions) | `text_index.py`, `builder.py` |
| L25 | Key rotation in place and a cloud key service are missing | Linear, Atlassian, Legora, Kepler. Rows W117, W113, W114, A165, A376, D26, K11 | Customers who hold their own keys | Missing feature | Medium | L; KMS not planned | `layout.py`, `store.py` |
| L26 | Listing namespaces by prefix reads all names before the prefix | TELUS (3.0 ms for the first company, 20.5 ms for the last, at 300,001). Row S203 is done for the result | Many-namespace operators | Slow | Low | S | `api.py` |
| L27 | Returning free pages gives up when the database is busy, with a traceback in the log | Legora, seen once | Operators after large deletes | Disk | Low | S | `maintenance.py` |
| L28 | An official adapter cannot use a plain address | Mem0: the SDK refuses `region` with a base URL that lacks `{region}`. Row K63 | Users of adapters that always send a region | Operations | Low | S, README only | README |
| L29 | Storage is clear text by default and all tenants share one file | Superhuman, Mem0, Legora. Rows A163, A184, A192 | Customers with contracts on storage | Operations | Medium | Not planned beyond L3 | README |
| L30 | Capacity ends at one machine; no replica, no cold tier on object storage, no copy between servers through the API | All stories. Rows A82, A83, A85, A109, D19 to D21, W76, V99 | Anyone at the customers' real size | Scale limit | High, by design | Not planned | none |
| L31 | Map groups that no story met: stopwords and word splitting outside English (T135, T98, T99), `i8` embeddings (D123), late interaction (S49, V26), formulas around sparse vectors (S87), texts cut by an estimate of 4 bytes per token (D125), recall only for a column named `vector` (V38, V52), `explain_query` (Q184, Q185), an MCP server (Q163 to Q167), small differences of status codes and counters | API map only | Users of those features | Mixed | Medium to low | Later | see the map |

## How this relates to earlier decisions

[NEXT.md](NEXT.md) closed Reef for new features and struck Rounds 6 to 12 of the older plans. For each struck group it names what would reopen it. The replay is not an application in use; it is thirteen imitations of published workloads. So this plan proposes, and question 1 asks the owner which parts to reopen.

| Earlier decision | What the replay adds | In this plan |
| --- | --- | --- |
| Task 7 of [NEXT.md](NEXT.md) allows a float32 first pass and notes the trap of a column larger than the vector cache. Its question 4 assumes that no namespace holds more than 100,000 documents with vectors | Five replays had such a namespace (Delphi, Atlassian, Mem0, Kepler, Readwise), and it was the slow part in each | U1-A1 and U1-A2 |
| "While a large bulk edit runs, other writes wait 1 to 5 s" was accepted | Deletes held the write lock 6 to 62 s and branches or copies 8 to 15 s; other tenants' writes got 503 in three stories | U2-A1, U3-B1 |
| Group commit (P86) was struck, with its own rule: do not build it if the commit is under a fifth of a small write | A single write costs 4.5 ms, a mail in a batch 1.1 ms, so most of a small write is fixed cost. Measured since in one process with 256 dimensions: the lock is held 3.7 ms, of which the commit takes 1.3 ms, 36 % | U2-A2: above the fifth, so it may be built, but it can save only that third |
| Limits and metrics per namespace (P76) were reduced to one default | Ten stories met the missing share of query places | U2-B1, U2-B3 |
| Boosted rankings (P63): reopened by "needs boosted rankings under 200 ms" | Two stories, one query each (1.4 s and 2.5 s) | U2-C4, optional |
| Key reload, audit log, word positions, queries over several namespaces: "your application needs one" | Key changes by restart in ten stories; audit log implied in six; fan-out over namespaces in five; phrase filters in one | U2-B2; U4-B1; "Not planned" and question 4; U4-C1 |
| Reader processes: not built | Throughput fell with clients in all thirteen stories | Still not built; see "Not planned" |
| A second index engine on blocks (P77 to P90) | Nothing in the replay needs it at these sizes | Stays struck. Every item here uses the tables Reef has |

## The plan

Four rounds. Each has two or three lanes that own different files, so they can work at the same time. A round ends with one full test pass and one measurement pass on the combined tree.

The order follows three rules. Wrong answers and what an ordinary SDK user meets come first (round U1). Then what lets one tenant hurt another (U2). Then the large items that need a design decision from the owner (U3, U4).

Every item below has the same five parts: the change, the design choice with the alternative that was rejected, how it stays correct, what says it is finished, and what it costs.

### Round U1: wrong answers, and what an SDK user meets

| Lane | Log | Files the lane owns in this round |
| --- | --- | --- |
| A vectors | `reef/.agent/u1-vectors.md` | `reef/ann.py`, `reef/vector_cache.py`, `reef/warm.py`, `reef/recall.py`, `reef/sampler.py`, `reef/source.py`, `reef/attributes.py`, `tla/VectorCache.tla`, `scripts/refine_vector_cache.py`, new `proofs/FirstPass.lean`, the recall tests |
| B writes | `reef/.agent/u1-writes.md` | `reef/writes.py`, `reef/store.py`, `reef/schema.py`, `reef/index_meta.py`, `reef/index.py`, `reef/builder.py`, `reef/bodies.py`, `reef/text_index.py` (its use of `bodies.SIZE` only), `tla/FilterWrites.tla`, `scripts/refine_filter_writes.py`, the write tests |
| C access and errors | `reef/.agent/u1-access.md` | `reef/access.py`, `reef/api.py`, `reef/models.py`, `reef/config.py`, `proofs/Access.lean`, `scripts/refine_access.py`, `README.md`, `compatibility/` |

Hand-overs in this round. Lane C merges the README text, new default values in `config.py` and new compatibility cases (`compatibility/manifest.json`) that lanes A and B write into their logs (A2, A4, B1). Lane B only calls `source._exact_predicate` (B3), which lane A keeps unchanged. `reef/source.py` uses `bodies.SIZE` for billing; lane A makes the change that B2 needs there.

#### U1-A1. Float32 first pass in the exact vector scan (L9a, L1). Size M

- Change: `vector_cache.View.distances` converts each block of 512 rows to float64 and sums row by row. Compute all distances first as one float32 matrix product per block of rows that fits the processor cache, with the row norms kept beside the column. Take the rows within a safe margin of the k-th distance, and compute only those again with the present float64 code. The answer is built from the float64 values alone.
- Design: a first pass that only selects, then the unchanged exact arithmetic; this is the pass that task 7 of [NEXT.md](NEXT.md) allows. Rejected: switching the answer itself to float32 (distances would differ from the exhaustive scan in the last digits, and ties would order differently); and quantised vectors (more code, more memory, same second step needed).
- Correct because: the margin is an error bound of the float32 sum computed from the norms and the dimension; if more rows fall inside it than a fixed cap, or a value is not finite, the query uses the present path. New `proofs/FirstPass.lean`: if every approximate distance is within ε of the exact one, the exact k nearest lie among the rows whose approximate distance is at most the k-th approximate distance plus 2ε. Oracle: the differential tests against `REEF_INDEX=0`, a property test with near-ties, zero vectors and large norms, the 207 locked answers.
- Finished when: the locked answers are unchanged, and `delphi.py` shows vector search on 15,000 x 1,024 at 15 ms or less (50 ms today) and on 105,000 x 1,024 at 60 ms or less once U1-A2 keeps it in the cache (182 ms today). That namespace set needs the rule of U1-A2 for several columns: its three indexes take 567 MB of the default 537. Measured for this plan outside the server: 49 ms against 6.2 ms for 100,000 x 256.
- Cost: 8 bytes per cached row for the norm. One BLAS thread per query, or eight queries each start four threads: the image and the README already set `OPENBLAS_NUM_THREADS=1`; warn at start when it is not set. No cost on writes or disk.

#### U1-A2. Choose the vector path by what fits the cache, not by a count (L9b, L9d, W1). Size M

- Change: `ann.exact_planned` scans exactly up to `REEF_ANN_EXACT_BELOW` = 100,000 vectors whatever their size. Scan exactly when the column is in the cache or can be loaded without pushing out a column that was used in the last minutes; otherwise probe. Whether it fits `REEF_VECTOR_CACHE_BYTES` alone is not enough: two columns that fit one at a time push each other out, and each query then reads a whole column (189 ms against 54 for 20,000 x 1,024, and 2.7 against 37 per s with four clients; no cache at all took 124 ms). Small columns (up to about 10,000 vectors) may always be scanned. While one query loads a column, the others probe instead of reading it as well. The columns of a deleted namespace leave the cache at once; today they stay and count. The warm hint already loads every column that `exact_planned` names, so it then works above 100,000 vectors too. An explicit `REEF_ANN_EXACT_BELOW` or `REEF_ANN_PROBES` keeps its present meaning.
- Design: the cache budget is the one number the operator already sets for memory. Rejected: raising the count to 200,000 (the workaround one story used). It moves the trap: 100,000 vectors of 1,536 dimensions would still be scanned from the database at 1.7 s per query, and 120,000 vectors of 256 dimensions would still be probed although the exact scan is faster.
- Correct because: the exact scan is the reference path; more queries take it. `tla/VectorCache.tla` already bounds the cache; add the cases "column larger than the budget is never loaded and is probed" and "a load never pushes out a column in use" and rerun `scripts/refine_vector_cache.py`.
- Finished when: `readwise.py` with default settings answers the 100,000-highlight reader in 400 ms or less (1,744 ms today) and four searches at once in 2.5 s or less (21.2 s); `atlassian.py` at 120,000 x 256 holds at least the one-client rate with four clients (11.1/s against 3.5/s today); `kepler.py` reaches recall@10 of 0.99 or more on the shared namespace with and without the 6 % filter (0.945 and 0.81); a new phase with two columns of 20,000 x 1,024 and a cache for one and a half answers both, in turn, no slower than 1.5 times one alone (3.5 times today).
- Cost: memory up to the budget that is already configured; the first query on a large column pays the load (seconds for 400 MB), which the warm hint can take. No cost on writes or disk. Clusters are still trained, because the budget can change.

#### U1-A3. Rank the members of a filter exactly when that reads no more vectors than probing (W1, L9e). Size M

- Change: for a probed column, `ann._few_members` already ranks the documents of a filter exactly when they are no more than the vectors that the first probes read. But it goes by `Predicate.estimate`, the matches of the most selective single condition. So 6.25 % as one `Eq` is exact (recall 1.0, 38 ms), and the same share as an `And` of two conditions is probed (0.847, 160 ms). Count the members of the whole filter instead when the estimate is too large, up to the limit. Then widen the rule: whenever the filter's exact member set is known from the index and is no larger than the number of vectors the probes would read, rank the members and nothing else. For a cached column, rank the rows of a filter or id list straight from the cache by row position, instead of the `candidates` plan that reads up to 1,024 documents. Convert long UUID lists in bulk.
- Design: a rule in terms of vectors read, so the exact path is taken only where it costs no more than the approximate one. Rejected: probing more clusters when a filter is present (slower for every filtered query, and still no bound on recall).
- Correct because: ranking the full member set is the exhaustive answer for that filter. Oracle: the differential tests, `tests/test_r3c_recall.py` extended by the two failing cases (a filter that keeps 6 % across topics; an id list far from the query), each with the cache too small to hold the column.
- Finished when: those two cases reach 0.99 or more with probing forced (0.81 and 0.94 today); `fal.py` shows the vector part with 1,000 and 10,000 ids no more than 10 ms above the unfiltered search (65 and 196 ms against 48 ms today); `linear.py` shows the 9-of-40-teams filter no slower than the unfiltered search plus 5 ms (21 to 24 ms against 9 to 10 ms), and six such searches in parallel no slower than 1.5 times the same six in sequence (725 against 132 ms in the second look, on the plan `candidates`).
- Cost: the cached column already holds its keys in order; a second array of them for bulk look-up takes 8 bytes per row, or the key length for string ids. None on writes or disk.

#### U1-A4. Recall figures that say what queries get (W4, W5). Size S

- Change: the rolling gauge `reef_ann_recall_rolling` already replays real searches with their filters; make sure a filtered search is sampled at the same rate as an unfiltered one, and report the lowest sampled recall beside the mean. State in the README that the recall endpoint samples stored vectors unless `filters` or `rank_by` is sent. Make `x-reef-plan` say `vector-exact` when a probe search ended in the exact scan or ranked the members of the filter.
- Design: no change to the documented endpoint. Rejected: perturbing the sampled vectors in the endpoint (the documented endpoint does not, so numbers would stop being comparable).
- Correct because: the sampler compares with `recall.exact_ids`, the exhaustive answer; `tests/test_recall_sampler.py` gets a filtered case.
- Finished when: on the `kepler.py` data with a cache too small for the column, the gauge shows the measured 0.81 to 0.95 and not 1.0.
- Cost: none beyond the present sampling share.

#### U1-B1. Packed vector columns (L23: K81, K82). Size S

- Change: `writes._documents` unpacks a packed column only when it is a base64 string and the attribute is named `vector`. Accept a flat list of numbers and a base64 string for every attribute whose type is a dense single vector, and for `vector` on first write. The length must be the number of ids times the dimension.
- Design: decide by the declared type; without one, only the name `vector` is packed, as documented. Rejected: guessing from the list length alone (a `[]float` attribute with one number per row would be read as vectors of one dimension).
- Correct because: the unpacked rows go through the unchanged row path. Compatibility cases for K81 and K82 over plain HTTP and through the TypeScript SDK (`scripts/compat_node.py`); the Python SDK comparison stays 121 of 121.
- Finished when: both map rows are done and their cases pass.
- Cost: none.

#### U1-B2. `approx_logical_bytes` counts logical bytes (W3). Size M

- Change: the size kept per namespace is the length of the JSON text of each document, so a vector counts by its digits. Store the logical size that the write path already computes for the bill (`writes.logical_size`) with each payload, and let the triggers of `namespace_sizes` sum that. Payloads written before the change keep the old figure until the background worker has filled theirs. Check each use of `bodies.SIZE`: billing uses the logical figure, memory accounting keeps the stored one.
- Design: one more integer per payload, written by the code that already knows it. Rejected: estimating from the stored size and the vector count (wrong again for `f16`, sparse vectors and arrays of numbers).
- Correct because: the figure equals the sum of `logical_size` over the documents; a test compares the metadata with the sum of the write bills after upserts, patches, deletes, a copy and a branch. `scripts/refine_bodies.py` stays green.
- Finished when: for 100 documents with 1,536 float32 values the metadata is within 1 % of the write bill (5 times today), with body formats 1 and 2.
- Cost: 2 to 4 bytes per document on disk; one background pass over old payloads; an index format step that old releases must tolerate (state it in the release notes).

#### U1-B3. Filter writes select through the index (L4). Size M

- Change: `store.FilterRows._scan` reads and decodes every document to find the matches. Ask the read path for the filter's exact member set first (`IndexedSource._exact_predicate`, as vector search does). If the index answers the whole filter, read only those documents; if a part is left over, read the candidates and test them; if the index cannot help, scan as today. Two traps: a filter that fails for some document must still fail (`filters.candidate_safe` decides, as in `ann.prepare`), and the bill of a filter write counts the logical bytes of every stored row, which only the scan adds up today; take that total from U1-B2, so B2 comes first.
- Design: reuse the predicate compiler of the read paths. Rejected: a second, write-only selection in SQL (two places that must agree on every operator).
- Correct because: the two-phase protocol is unchanged: the selection is made on a snapshot and each selected id is tested again under the write lock, which `tla/FilterWrites.tla` and `scripts/refine_filter_writes.py` cover. That the predicate equals the filter is `proofs/ReadPaths.lean`. Oracle: the differential tests run every filter write with `REEF_INDEX=0` and compare the affected ids and the final documents.
- Finished when: `notion.py` patches 5 chunks among 20,005 in 30 ms or less (355 ms today), `delphi.py` deletes 105 of 105,000 in 100 ms or less (1.4 s), and `mem0.py` forgets a user in 50 ms or less (1.84 s).
- Cost: none on disk or memory. A filter write on a namespace whose index is not built yet, or that has a customer key (Legora: 873 ms for one document of 10,000 chunks), keeps today's speed.

#### U1-C1. Grants by exact name, and several per key (W2). Size S

- Change: a grant in `REEF_ACCESS_FILE` has one `prefix`. Add `names` (exact namespace names) and `prefixes` (a list) as alternatives, so that one key can cover a public namespace and a private one, and a key for `tenant-1` cannot read `tenant-10`. At start, warn for each grant whose prefix is also the beginning of a longer prefix of another grant.
- Design: extend Reef's own file format; `prefix` keeps its meaning. Rejected: changing `prefix` to mean "up to a separator" (silently changes who can read what in existing installations).
- Correct because: `proofs/Access.lean` gets the new match rule (a namespace is allowed if it is one of the names or starts with one of the prefixes) and `scripts/refine_access.py` compares it with `Grant.authorize` on generated grants and paths.
- Finished when: a test shows 403 for `tenant-10` with a key whose grant names `tenant-1`, and the README section on keys shows the three forms and the warning.
- Cost: none.

#### U1-C2. Errors that say what happened (L22). Size S

- Change: a write that waited `REEF_WRITE_WAIT_SECONDS` answers 503 "Storage unavailable". Keep the status and the present `retry-after-ms`, say that the write queue was busy, and add `Retry-After`. Unknown routes, wrong methods and unexpected errors get the documented error body `{"status","error"}`. A namespace name that is not valid, such as one with a slash, gets the documented error body instead of the router's bare 404. A body over the limit answers 413.
- Design: status codes move only towards the documented ones. Rejected: 429 for a busy write queue (the SDK treats both as retryable, but the documented meaning of 429 is a rate limit).
- Correct because: compatibility cases for rows A78, A21, A75 and A63; the SDK comparison shows that the SDK still retries.
- Finished when: a write that waited too long gets a 503 with the words "write queue" and `Retry-After`; `GET /v9/x`, `PUT /v1/namespaces`, a name with a slash and a forced exception each return the two-field body; a query body of 4 MiB + 1 byte returns 413; and rows A21, A63, A75 and A78 of the map are done.
- Cost: none.

#### U1-C3. Cut a longer embedding to the column (L11). Size S

- Change: `models._remote_embeddings` answers 502 "Invalid vector from model" when the provider returns more numbers than the column has. For a model whose entry in `REEF_EMBED_MODELS` says that its vectors may be cut, keep the first values and scale to unit length.
- Design: opt-in per model. Rejected: cutting every model's output (only models trained for it give useful shortened vectors; for the others a 502 is the honest answer).
- Correct because: a test with a stub provider that ignores `dimensions`; rows D57 and D67 get a case with such a provider.
- Finished when: `readwise.py` runs its query-only embedding against a stub that returns 4,096 numbers for a 1,536-dimension column.
- Cost: none.

#### U1-C4. Small items in the same files. Size S each

- Namespace list by prefix (L26): replace the `substr` test by a lower and an upper bound on the name. Finished when the first page for the last prefix at 300,001 namespaces takes the same 3 ms as for the first (20.5 ms today). Oracle: the list tests, with prefixes that end in the highest byte.
- README notes: the `{region}` form of the address for adapters that always send a region (L28, K63); that a list of numbers in an undeclared attribute becomes `[]float` and how to declare a second vector column in a new namespace (W6); what the recall endpoint measures (W4); the disk figures of body format 2 from this document (L6).

#### Added from the independent audit (branch reef-doc-audit-b0f1ad8, files in [audit/](audit/README.md))

The audit rechecked the 1,730 rows from the documentation alone. Its causes match the list above; these points are new or sharper and belong to U1:

| Lane | Addition | Finish test |
| --- | --- | --- |
| A | Recall on vectors without clusters: 100,001 normalized Gaussian vectors of 64 dimensions gave recall@10 of 0.56 unfiltered and 0.53 with a 10 % filter. U1-A2 and U1-A3 must hold recall@10 of at least 0.90 on this corpus, filtered at 1, 10, 50 and 100 %, as well as on the clustered corpora. If probing cannot reach it at a size, Reef ranks exactly. | A test with that corpus at a smaller size that still probes, and the measurement at 100,001 |
| B | A schema `drop` removes the stored values and answers `rows_affected: 0` (S137). The removal is what was asked; the count is wrong. Report the number of documents that lost a value. Also W160 (async copy with `sharding` or `encryption` settings) and K74 (`updateMetadata` with `read_only: false` and `pinning: null`): read [audit/differences.tsv](audit/differences.tsv) and bring Reef to the documented answer. | One test per row |
| C | Error forms that the audit moved from done to partial: A45, A51, A54, A55, A56, A58, A76, A42, A43 (rows of [audit/differences.tsv](audit/differences.tsv)). Part of U1-C2. | One test per row |

Rows the audit marks "documentation conflict" (W6, S100, W117, W152, S175, S226, K38, S137's place in the guide) stay as they are.

#### U1 gate

- One run of `scripts/verify.sh` on the combined tree.
- One measurement pass: `benchmarks/concurrency_limit.py` and the concurrency phases of `telus.py` (`mixed`), `fal.py` (`mix`), `linear.py` (`load_test`) and `mem0.py` (`mixed`) with `REEF_MAX_CONCURRENT_QUERIES` at 1, 2, 4 and 8. Lane C sets the default from the result (L1). The stories disagree today: a cap of 1 or 2 gave 2 to 4 times the throughput in three stories and a worse p99 in one. The second look agrees with both: for small tenants with 8 clients a cap of 1 gave 146/s and a p99 of 231 ms, the default 83/s and 122 ms. After U1-A1 a scan holds the interpreter lock for less time, so the best value may be different. If no value is clearly better, the default stays 8 and the README gets the table.
- One profile of small tenants at 1 and 8 clients (`telus.py`). Their queries do almost no arithmetic, so no item of U1 or U2 except the cap speeds them up; write into the log where the time goes.

##### Result of the gate

Checks: ruff check and format clean; whole suite 4,565 passed, 2 skipped; `check_refinement` passed; `check_models` 53 of 53; SDK comparison 121 of 121, retry 4 of 4, models 7 of 7; locked answers 207 of 207 with a valid load run; compatibility runner 496 cases, 0 not as recorded; differential test 62 of 62 and all five differential modes 12 of 12 with 300 requests for each family and profile. The modes had failed twice, on the state before this round too, and both times the harness was the cause: it took a plan cut off by its own shrunk limit on conditions for a fault, and no family sent a ranking by a sparse vector, so the switch `sparse-index` was never tried. The harness now asks again with the limit of the product, and has a family `sparse`.

Measured before (21c5358) and after this round on the same machine with 4 cores, default settings, one BLAS thread. p50 in ms unless stated.

100,001 normalized Gaussian vectors of 64 dimensions, seed 108, 60 queries, two runs, recall@10 against exact dot products:

| Documents that pass the filter | Recall before | Recall after | p50 before | p50 after | p50 after, column larger than the cache |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 100 % | 0.50 | 1.00 | 37, 38 | 10, 10 | 128, 139 (before 35, 37) |
| 50 % | 0.52 | 1.00 | 44, 47 | 17, 18 | 147, 156 (before 44, 45) |
| 10 % | 0.44 | 1.00 | 49, 50 | 23, 23 | 66, 63 (before 50, 51) |
| 1 % | 1.00 | 1.00 | 19, 19 | 22, 24 | 19, 18 (before 19, 19) |

Recall is the same with a cache of 20 MB, which does not hold the column. There the right answer costs 3 to 4 times the time of the wrong one.

Story scripts, one run each, scales 0.2, 0.2, 0.25 and 0.2:

| Story | Request | Before | After |
| --- | --- | ---: | ---: |
| Kepler, 35,139 chunks | Vector search, shared namespace | 19.5 | 6.7 |
| | Hybrid, shared namespace | 118.5 | 122.6 |
| | Replace, patch a filing by filter | 436, 377 | 82, 21 |
| | 4 analysts: searches per second | 15.8 | 16.6 |
| | Peak memory, MB | 474 | 568 |
| Notion, 12,138 chunks | Vector with permissions, largest workspace | 11.4 | 9.0 |
| | Q&A hybrid with permissions, largest workspace | 28.0 | 26.3 |
| | `patch_by_filter`, `delete_by_filter` | 75, 76 | 10.6, 12.4 |
| | 4 readers: answers per second | 45.4 | 42.0 |
| fal, 9,950 assets of 768 dimensions | Image search, largest account | 14.9 | 7.9 |
| | Hybrid with no list, 1,000 and 2,000 ids | 44, 86, 76 | 37, 57, 54 |
| | 1, 4, 8 clients: answers per second | 36.6, 14.0, 10.2 | 39.7, 22.9, 17.2 |
| | 4 and 8 clients: p99 | 2,106, 5,775 | 641, 1,700 |
| Mem0, 24,000 memories of the large customer | Vector, hybrid without a filter | 34, 40 | 10, 15 |
| | Hybrid with a project filter, with a user filter | 73, 11.9 | 48, 14.2 |
| | Forget a user | 385 | 28 |
| | 1, 8, 32 clients: searches per second | 31.7, 21.7, 18.5 | 36.2, 25.9, 26.1 |

Recall@10 in the four stories is 1.0 before and after, and no row outside a filter was returned: at these scales no column is probed. Slower in this single run, not looked into: the search of one analyst in Kepler (143 to 163), a user filter with text in Mem0 (11.9 to 14.2), fal with 4 clients (106 to 127, while throughput rose).

Vector searches on 400 small tenants (20 to 199 documents of 256 dimensions), three rounds, medians, closed loop, a refused client waits 10 ms. Each cell is answers per second / p99 in ms. The state before the round gives the same picture (247 against 120 per second at 8 clients).

| Clients | Cap 1 | Cap 2 | Cap 4 | Cap 8 (default) |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 264 / 6 | 239 / 8 | 240 / 7 | 250 / 7 |
| 4 | 268 / 37 | 217 / 41 | 147 / 39 | 149 / 37 |
| 8 | 256 / 92 | 205 / 121 | 137 / 126 | 114 / 89 |
| 32 | 51 / 757 | 44 / 831 | 39 / 900 | 56 / 877 |

At 32 clients 24 places are not enough: 3,221, 2,828, 2,376 and 1,682 answers 429 in 6 s.

The mixes of four stories after the round, one run each:

| Mix | Cap 1 | Cap 2 | Cap 4 | Cap 8 (default) |
| --- | ---: | ---: | ---: | ---: |
| TELUS, 8 clients and uploads | 155 / 182 | 129 / 193 | 102 / 166 | 88 / 132 |
| fal, 8 clients | 41 / 604 | 37 / 752 | 21 / 1,405 | 17 / 2,658 |
| Linear, 8 users, with the repeats of the SDK | 18.8 / 2,298 | 17.2 / 2,586 | 10.7 / 2,530 | 8.8 / 3,111 |
| Mem0, 8 clients | 43 / 633 | 41 / 660 | 34 / 715 | 35 / 1,310 |

The rule of question 5 asks for 1.5 times the throughput in three of four mixes without a worse p99. A cap of 1 has 1.8, 2.4, 2.1 and 1.2 times the throughput, but in the TELUS mix a worse p99 (182 against 132), so only two mixes meet both. A cap of 2 has 1.46, 2.2, 1.95 and 1.2 times and the same worse p99. Refusals rise as well: four Linear users without repeats got 182 answers 429 with a cap of 1 and none with 8. **The rule is not met and the default stays 8.** The gain is large enough to measure again after U2-B1, with more waiting places.

Where the time of small tenants goes (samples of the thread that holds the interpreter lock, 1 and 8 clients alike): 45 % in the event loop, that is HTTP parsing, FastAPI, middleware and JSON; 34 to 36 % in the evaluation of the query, of it 8 to 11 % in the distances; the rest in admission, the transaction and handing work to threads. No single function has more than 7 %. With 8 clients throughput falls although the work is the same, so the loss is the change between threads.

Not done at the gate: `delphi.py`, `readwise.py`, `atlassian.py` and the single searches of `linear.py` (done later, see [Full replays](#full-replays)), the phase with two columns in a story script, the targets at full scale, and `benchmarks/concurrency_limit.py`.

### Round U2: tenants do not disturb each other

| Lane | Log | Files the lane owns in this round |
| --- | --- | --- |
| A lifecycle | `reef/.agent/u2-lifecycle.md` | `reef/store.py`, `reef/maintenance.py`, `reef/worker.py`, `reef/index.py`, `reef/operations.py`, `reef/builder.py`, new `tla/NamespaceDrop.tla`, new `scripts/refine_namespace_drop.py`, `tla/Durability.tla`, `tla/WorkerBuilder.tla` |
| B admission and keys | `reef/.agent/u2-admission.md` | `reef/admission.py`, `reef/api.py`, `reef/access.py`, `reef/layout.py`, `reef/config.py`, `reef/metrics.py`, `reef/sampler.py`, `tla/QueryAdmission.tla`, `proofs/Admission.lean`, `proofs/ArrivalOrder.lean`, `README.md` |
| C text | `reef/.agent/u2-text.md` | `reef/text_index.py`, `reef/ranking.py`, `reef/counts.py`, `reef/plan.py`, `reef/source.py`, `proofs/RankingMerge.lean`, `scripts/refine_ranking_merge.py` |

Hand-overs in this round. Lane A adds to `store._write_lock` the namespace and kind of the current writer, which lane B's metrics read (B3), and whatever the index has to record for lane C (C3). Lane B adds the path name `bm25-combined` to the list in `reef/metrics.py` (C1) and hides dropped names in the list route (B4). Compatibility cases are free for all lanes; `compatibility/manifest.json` is merged at the gate.

#### U2-A1. Delete a namespace in short steps (L7). Size M to L

- Change: the route deletes the `namespaces` row and SQLite removes every dependent row in the same transaction: 0.3 to 0.5 ms per document, with the write lock held. Add `store.drop(name)`: one short transaction records the name as dropped; from then on reads and lists treat it as missing. The rows are removed in steps of bounded time, the first inside the request, the rest by the background worker, with the same step sizing that page reclaim uses. A small namespace is gone within the request, as today. A write that creates the same name first finishes the removal, step by step, within its own deadline.
- Design: a record of dropped names plus bounded steps. Rejected: giving every table a numeric namespace id so that a name can be detached at once (the cleanest form, but it changes the key of every table and every statement; it is the long-term design and is noted under "Not planned"); and one database file per namespace (ends the single file, the single backup and the atomic copy).
- Correct because: new `tla/NamespaceDrop.tla` with four invariants: after the delete is acknowledged no read returns a row of the namespace; a namespace created under the same name never holds an old row; removal ends after any number of crashes; each step holds the write lock for a bounded time. `scripts/refine_namespace_drop.py` replays generated traces against the store. `tla/Durability.tla` covers the crash between steps. Hand-over: lane B switches the DELETE route to `store.drop` as its last item (U2-B4).
- Finished when: `atlassian.py` deletes the 120,000-chunk tenant while writes to other tenants never wait more than 250 ms and none gets 503 (54 to 62 s and three 503 today); a create right after the delete of a large namespace returns a namespace without old rows; the file shrinks afterwards as before.
- Cost: the space of a large dropped namespace is returned seconds to a minute later than today. Total work is the same or slightly more.

#### U2-A2. Commit waiting writes together (L13). Size M

- Change: every write is its own transaction. When several writes wait in `WriteQueue`, take them in arrival order into one transaction, each inside its own savepoint, commit once, then answer each. A write that fails rolls back its savepoint only.
- First: measure the share of the commit in a small write on the target machine. The struck package P86 says not to build this if it is under a fifth; keep that rule. Here it was 36 % (1.3 of 3.7 ms with the lock held), on a disk whose bare commit takes 0.2 ms.
- Design: group commit with an upper bound on the time one group may take. Rejected: weaker `synchronous` settings (a write could be acknowledged and lost) and more than one writer (SQLite has one).
- Correct because: each write still sees every earlier write, so conditional writes keep their order; an answer is sent only after the commit. Extend `tla/Durability.tla` by "several writes, one commit" and rerun `scripts/refine_durability.py`; the crash tests kill the process between savepoint and commit.
- Finished when: `superhuman.py` stores single mails from 32 connections at 1.4 times its rate before the change or more (85 to 99 per second) and at 80 or more beside four searching clients (19 to 24); `telus.py` creates small namespaces at 1.4 times its rate or more (91 to 99). The first version of this plan asked for 250 per second. The second look does not support it: grouping saves the commit, a third of the time the lock is held, while the statements of each request stay. The 1.1 ms per mail of a batch come from work that one request shares, not from the shared commit alone. To go beyond, the statements of a single write have to become fewer; profile them in this item and report what is left.
- Cost: none for a write that is alone. A write in a group waits for the group; bound the group at about 25 ms of work.

#### U2-A3. Startup looks at namespaces in one read (L12, L27). Size S to M

- Change: `index.backfill` opens one write transaction per namespace even when nothing is to do: 548 s for 300,001 namespaces. Read the state of all namespaces in one read transaction, and take the write lock only for those that need a rebuild, an upgrade or queued maintenance. In the same lane: `maintenance.reclaim` tries again after a pause when it finds the database busy, instead of logging a traceback and giving up until the next delete.
- Design: decide by reading, write only on need. Rejected: skipping the check when the last shutdown was clean (a crash is exactly when it is needed, and the read pass is cheap enough to run always).
- Correct because: the conditions are the same as today (`valid`, the upgradable formats); `tla/WorkerBuilder.tla` covers the queued maintenance. Tests: a database with one invalid namespace among many is repaired; `x-reef-startup` reports `done`.
- Finished when: the startup check takes 30 s or less at 300,001 namespaces (548 s) and 2 s or less at 6,003 (11.8 s).
- Cost: none.

#### U2-A4. Writers take turns by namespace (L13, L2). Size S

- Change: `WriteQueue` gives the lock in order of arrival. While one tenant sends 16 batches of 1,000 at once, a one-document write of another tenant waits behind all of them and gets 503 after 15 s. Take turns by namespace: the next turn goes to the namespace that had the lock least recently; within a namespace the order of arrival stays.
- Design: the rule of U2-B1 for writes. Rejected: a longer wait (the small write would only wait longer) and a byte quota per tenant (`REEF_WRITE_BYTES_PER_SECOND` is one value for all).
- Correct because: writes to different namespaces do not depend on each other, except copies and branches, which run in one transaction and see a committed source in either order. A test with a fake clock checks the order; `scripts/refine_durability.py` stays green.
- Finished when: during 16 parallel batches of 1,000 x 1,536 to one namespace, a small write to another waits no longer than two batches (about 4 s; 503 after 16 s today) and none gets 503. Add this probe to `readwise.py` as a phase.
- Cost: the importing tenant finishes later by the small writes of others.

#### U2-B1. A fair share of the query places (L2, L1). Size M

- Change: `QueryLimit` gives the 8 running and 16 waiting places in order of arrival, so one namespace can hold all of them. Give places by namespace in turn: when queries of several namespaces wait, the next free place goes to the namespace that runs the fewest. While another namespace has a query, no further query of a namespace starts once it holds half of the running places, because loud queries slow the others even when nobody queues. A namespace may wait with at most its share of the waiting places when others wait too. When nobody else waits, a namespace may use every place, as today. Optional setting: the same rule per key instead of per namespace.
- Design: a rule that only matters under contention, so a single tenant loses nothing. Rejected: fixed quotas per namespace (idle capacity is wasted and every operator must tune them) and rate limits per client (a different feature, and not what the stories needed).
- Correct because: extend `tla/QueryAdmission.tla` with two namespaces and the invariants "a namespace with a waiting query is not refused while another namespace holds more than half of the places" and "no query of a namespace starts beyond half of the running places while another namespace has a query", and liveness "a waiting query of a namespace that runs none gets the next free place". Within one namespace the order of arrival stays, as `proofs/ArrivalOrder.lean` states. `scripts/refine_admission_deadline.py` replays traces.
- Finished when: in the noisy-neighbour probe of the Notion story a small workspace beside 16 loud clients on another namespace is never refused and needs no more time than beside four loud clients today (99 ms there; 434 ms and 3 of 22 refused beside 16, 13.7 ms alone). The second look measured 4.5 ms alone and 7 / 12 / 74 / 138 / 320 ms beside 1 / 2 / 4 / 7 / 16 loud clients, so a share of two running places instead of four would help much more; measure both. Three times the time alone, the first target, is out of reach of admission, since four loud clients that never queue already cost 16 times; the same for the `noisy` phase of `atlassian.py` (5 answers and 26 x 429 in 12 s today).
- Cost: the loud namespace gets fewer places under contention and sees 429 earlier. The SDK retries those.

#### U2-B2. Keys change without a restart (L5). Size S to M

- Change: API keys (`REEF_ACCESS_FILE`) and encryption keys (`REEF_KEYS_FILE`) load at start only. Load them again when the file changes (checked every few seconds) and on `SIGHUP`; a file that does not parse keeps the old keys and logs the reason. Look a request's key up by a keyed hash in a dictionary instead of comparing with every key in turn, then compare once in constant time. When an encryption key is gone from the file, the namespaces that use it answer 503 "Namespace key unavailable" at once, and their cached plain data is dropped (U3-A1).
- Design: the file stays the one source of truth. Rejected: a key management API (new routes outside the turbopuffer API, and a second place where keys live).
- Correct because: `proofs/Access.lean` is about one set of grants; the reload replaces the whole set at once, never part of it. Tests: add, remove and break the file under traffic.
- Finished when: a new key works and a removed key stops within 10 s without a restart; with 150,000 grants a request costs no more than with one (11.5 ms against 3.0 ms today) and the start takes under 1 s (3.5 s).
- Cost: a hash per request; a file check every few seconds.

#### U2-B3. Metrics an operator can use at 300,000 namespaces (L8). Size S to M

- Change: add the resident memory of the process; requests, time and refusals for the 20 busiest namespaces of the last minutes (behind `REEF_METRICS_NAMESPACES`, the rest summed as `other`); the namespace and kind of the write that held the write lock longest in the last minute. Make `sampler.gauges` read only the columns it has samples for, not every row of `index_meta` per scrape.
- Design: a bounded number of labelled series. Rejected: a label per namespace (300,000 series per scrape).
- Correct because: counters only; a test scrapes while namespaces are created and deleted.
- Finished when: a scrape at 300,001 namespaces takes 30 ms or less (682 ms today) and does not move the search p99; the busy tenant of the noisy-neighbour test is named.
- Cost: a small table in memory.

#### U2-B4. Hand-over. Size S

- Switch the DELETE route to `store.drop` when lane A's log says it is ready, and leave dropped names out of the list route.
- Finished when: the probe of U2-A1 passes over HTTP, and the name is missing from the list and answers 404 right after the delete.

#### U2-C1. Weighted BM25 without Python objects (L10, W5). Size M

- Change: a ranking that combines several BM25 parts (`Sum`, `Product` with a number, `Max`) goes through `_combined_page`: every posting of every word becomes an entry of a Python dictionary and every matching document is ranked one by one. Score each part with the array code that a single BM25 already uses (`_score_union`), combine the arrays in the order the formula gives, take the best rows with a margin, and rank only those with the unchanged `rank()`. Label the path truthfully in `x-reef-plan` (`bm25-combined`), also when it falls back.
- Design: arrays for the selection, the reference code for the final order. Rejected: a block-max early stop (more gain for very common words, but it needs new statistics in the index and a new build; note it for later).
- Correct because: the final scores and order come from `rank()`, as today. `proofs/RankingMerge.lean` states that merging per-part winners keeps the order; `scripts/refine_ranking_merge.py` gets formulas with two and three parts, weights and ties. Oracle: the differential tests with `REEF_INDEX=0` and with the path disabled through `REEF_DISABLE_PATHS`.
- Finished when: `kepler.py` ranks `Sum` of twice the title and the text on 103,920 chunks in 200 ms or less (522 ms today; the parts alone take 109 and 42 ms) and its hybrid search on the shared namespace in 250 ms or less (446 ms).
- Cost: arrays of 16 bytes per posting during the query, less than the dictionaries they replace.

#### U2-C2. BM25 under a broad filter (L10). Size M

- Change: under an `Eq` or `In` filter, BM25 reads the postings of every document that the filter matches (`_along_filter`). That is right for a filter with few matches and wrong for one that keeps 5 to 50 % of a namespace: 214 ms against 12 ms without a filter. The other way exists already for other filters (`_selected_winners`): score the postings as arrays without the filter and test the filter on the best rows in rank order, doubling the number tested until the page is full. Choose between the two by the estimated number of matches against the number of postings: with very common words the present way is the faster one (118 ms against 235 without a filter), with rarer ones the slower (60 against 8).
- Design: one cost test in front of two existing paths. Rejected: a third path that intersects sorted key lists (no faster than the better of the two at either end).
- Correct because: every row of the page is tested against the filter; rows are taken in score order until the page is full, so no better row is skipped. Oracle as U2-C1.
- Finished when: `mem0.py` runs BM25 with the project filter in 40 ms or less (214 ms today; 12 ms without a filter), and a query of three very common words under the same filter does not get slower.
- Cost: none.

#### U2-C3. Counts and facets (L20). Size M

- Change: three slow cases. A group count on an attribute that many documents lack falls back to the scan when more than a cap of documents have no entry; count those as the group of missing values from the difference to the total instead. A group count under an `Or` evaluates the member set once and joins it, as a single condition already does. The still-open case of a `Count` under many wide ranges (4.2 s against 0.2 s for the scan) gets a cost test that picks the scan.
- Design: stay on the index where a subtraction answers. Rejected: index entries for missing values (more disk for every sparse attribute).
- Correct because: string attributes have no index entry for values over 256 bytes, so "no entry" is not always "missing": the subtraction is used only when the attribute has no such value, which the index has to record (lane A owns `builder.py`; hand-over). Oracle: the differential tests.
- Finished when: `superhuman.py` groups by label with 70 % missing in 40 ms or less (348 ms), `atlassian.py` counts by source under the permission filter in 80 ms or less (572 ms).
- Cost: none.

#### U2-C4. Filter and decay clauses inside a formula (L21). Size M, optional

- Change: a formula such as `Sum` of a BM25 part and a weighted filter, or of a BM25 part and a `Decay` on a date, ranks by scan. With the arrays of U2-C1, a filter clause is a 0/1 array from the filter's member set, and a `Decay` reads one indexed number per candidate. Do this only if U2-C1 to U2-C3 are done before the gate.
- Design: more clause kinds on the same array path. Rejected: a separate path per clause kind.
- Correct because: the final order comes from `rank()`, as in U2-C1; the differential tests get both formulas.
- Finished when: `kepler.py` ranks the form boost in 250 ms or less (1,360 ms today) and `atlassian.py` the recency boost in 600 ms or less (2.5 s).
- Cost: none.

#### U2 gate

- One run of `scripts/verify.sh`. One measurement pass: the concurrency phases of the U1 gate again, plus the noisy-neighbour and delete-while-writing probes. Target for L1, to be reported whether met or not: with 8 clients, throughput is no lower than with one client in `telus.py`, `pylon.py` and `fal.py`.

##### Result of the gate

Checks: ruff check and format clean; whole suite 4,779 passed, 2 skipped, 1 failed; `check_refinement` passed; `check_models` 57 of 58; SDK comparison and locked answers passed, 207 of 207 contract cases with a valid load run; compatibility runner 496 cases, 0 not as recorded; differential test 62 of 62 and all modes 12 of 12 with 300 requests for each family and profile. Both failures were in the checks and pass now: a stand-in in `test_reference_parity.py` did not take the namespace that `ticket` gets since U2-B1, and `refine_backup` tried to cut a file that it had already cut to nothing (the state before this round stops the same way with seed 3). No product file changed at the gate. The Node SDK comparison of `scripts/verify.sh` was not run.

Measured before (495360c) and after this round on the same machine with 4 cores, default settings, one BLAS thread. Story scripts ran twice each and both values are given; times in ms.

**The target for L1 is not met.** Eight clients still get about half the answers per second that one client gets:

| Story, scale | 1 client before | 1 client after | 8 clients before | 8 clients after | p99 at 8 before | p99 at 8 after |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TELUS, 0.2 | 191, 206 | 203, 199 | 91, 92 | 96, 93 | 116, 125 | 129, 126 |
| Pylon, 0.2 | 106, 112 | 98, 105 | 57, 59 | 56, 58 | 228, 222 | 256, 255 |
| fal, 0.25 | 35.1, 31.9 | 31.1, 31.5 | 15.3, 15.0 | 15.6, 15.3 | 2,846, 2,984 | 3,263, 3,361 |
| Mem0, 0.2, beside 2 writers | 24.2, 27.7 | 28.1, 28.2 | 25.1, 25.7 | 30.2, 31.1 | 2,434, 2,056 | 777, 867 |

Notion (scale 0.2) has no phase with 8 clients: 1 reader 71, 80 before and 79, 79 after; 4 readers 37, 40 and 40, 39; 16 readers beside 2 writers 23, 25 and 28, 26. In Mem0 the two writers beside 8 clients store 27, 25 memories per second instead of 10, 11.

The fair share lengthens the tail where many small tenants compete: 16 clients in TELUS have p99 647, 573 instead of 429, 418 (p50 126, 130 instead of 166, 168), in Pylon p95 790, 780 instead of 569, 517 (p50 229, 227 instead of 265, 262).

A small workspace beside loud clients on the largest one (`notion.py`, phase `noisy`):

| Loud clients | p50 before | p50 after | p99 before | p99 after | Loud answers/s before | after |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 11.6, 11.4 | 11.8, 11.2 | 18, 22 | 17, 17 | | |
| 4 | 101, 104 | 38, 36 | 174, 190 | 84, 85 | 14.9, 14.6 | 21.8, 22.1 |
| 16 | 297, 320 | 38, 39 | 612, 529 | 122, 105 | 14.2, 14.1 | 21.6, 21.8 |
| 32 | 422, 731; 64, 50 refused | 66, 76; none refused | 1,077, 798 | 214, 293 | 9.8, 9.0 | 13.8, 13.0 |

Deleting a namespace of 100,000 documents (128 dimensions, 882 MB) while another tenant writes one document at a time and searches, three runs:

| | Before | After |
| --- | ---: | ---: |
| The delete answers after | 69.8, 71.4, 75.7 s | 0.05, 0.05, 0.06 s |
| Longest write of the other tenant | 15.0 s in each run | 0.20, 0.75, 0.54 s |
| Writes answered 503 | 4, 4, 5 | 0, 0, 0 |
| Longest search of the other tenant | 268, 226, 307 ms | 50, 564, 58 ms |
| All rows removed after | with the answer | not within the 75 s watched |

**The target of U2-A1, no write waits more than 250 ms, is not met at this size.** A fourth run that watched to the end found all rows removed after 258 s, with a longest write of 0.87 s and a p99 of 215 ms among 4,332 writes; without any other traffic the removal took 227 s. The plan expected seconds to a minute. `reef_write_lock_longest_seconds` names removal steps of up to 0.51 s, against an aim of 25 ms, and small writes that held the lock for up to 0.86 s. The cause was not looked into; a commit that has to copy the write-ahead log into the file is a possible one.

Text, counts and facets on the same 100,000 documents (title of 8 and text of 60 Zipf words), p50 of 20 queries, three runs; the answers of all runs before and after are the same:

| Query | Before | After |
| --- | ---: | ---: |
| BM25, no filter | 12.3, 16.3, 13.5 | 12.8, 13.8, 15.6 |
| Weighted BM25 over title and text | 26.5, 27.7, 24.6 (p99 137 to 151) | 25.5, 28.3, 29.5 (p99 63 to 82) |
| The same, filter keeps 10 % | 29.7, 29.4, 28.1 | 18.6, 19.8, 28.3 |
| BM25, filter keeps 10 % | 43.3, 44.0, 44.8 | 11.4, 10.7, 13.2 |
| BM25, filter keeps 50 % | 183, 189, 196 | 13.0, 12.3, 14.0 |
| BM25 with rare words, filter keeps 50 % | 147, 144, 142 | 9.6, 8.5, 11.1 |
| BM25, three very common words, filter keeps 10 % | 59.6, 61.1, 64.2 | 62.3, 59.8, 69.4 |
| Count under a filter | 3.9, 4.5, 4.6 | 4.0, 4.2, 4.4 |
| Count under an `Or` of two | 35.3, 39.7, 44.0 | 36.0, 32.6, 36.3 |
| Facet, every document has the attribute | 12.5, 12.9, 14.0 | 12.2, 12.1, 13.4 |
| Facet, 70 % lack the attribute | 893, 838, 857 | 8.6, 7.3, 7.8 |
| Facet under an `Or` of two | 250, 238, 245 | 110, 100, 110 |

For the middling words of this probe weighted BM25 gains only in the tail, not in the p50. In Mem0 (24,000 memories) BM25 with the project filter went from 40, 32 to 11, 11 and the hybrid search with it from 61, 55 to 25, 24.

Not done at the gate: the phase `load_test` of `linear.py`, which the U1 gate had, any story at full scale, and an `Or` of many wide ranges.

### Round U3: encrypted namespaces, branches, models

This round starts after the owner has answered questions 1 and 2 below.

| Lane | Log | Files the lane owns in this round |
| --- | --- | --- |
| A encrypted | `reef/.agent/u3-encrypted.md` | `reef/vector_cache.py`, `reef/ann.py`, `reef/source.py`, `reef/readers.py`, `reef/layout.py`, `reef/warm.py`, `tla/VectorCache.tla` |
| B copies and branches | `reef/.agent/u3-copies.md` | `reef/store.py`, `reef/index.py`, `reef/operations.py`, `reef/bodies.py`, `tla/Durability.tla` |
| C models and memory | `reef/.agent/u3-models.md` | `reef/models.py`, `reef/provider.py`, `reef/api.py`, `reef/deadline.py`, `reef/filters.py`, `README.md` |

Hand-overs in this round. Lane A counts hits in the vector cache and in `reef/source.py`, which lane C's fields read (C3). Lane A and B write README text for lane C.

#### U3-A1. Encrypted namespaces answered from memory (L3). Size L

- Change: an encrypted namespace has no index, so each query decrypts and decodes every document. Keep the plain form in memory only: its vector columns in the vector cache (then vector search is the exact scan of U1-A1), and its decoded documents with their analysed words in a second cache with its own byte budget. Both are filled on first use or by the warm hint, checked against the namespace's last write, and dropped when the key leaves the key file. Nothing plain is written to disk.
- Design: a memory-only plain copy. Rejected for now: an index on disk over keyed hashes of words and values. It would give index speed without the memory, but it shows which documents share a word or a value to anyone who reads the file, and it cannot serve ranges or ordering. It is question 2 for the owner. Also rejected: a plain index in the main file (it would defeat the encryption).
- Correct because: answers come from the same code as the scan, on the same decoded rows; only the decrypting is saved. Oracle: the differential tests run on an encrypted namespace against `REEF_INDEX=0`. `tla/VectorCache.tla` gets the event "key removed": no cached plain data of that key survives it. A test searches the database and WAL files for a marker word.
- Finished when: `legora.py` answers the hybrid search on 10,000 keyed chunks in 300 ms or less from the second query (2,648 ms today), 8 agents get 3 searches per second or more (0.3) with memory inside the two budgets (1.26 GB today), and the 20,000-chunk matter no longer times out.
- Cost: memory, bounded by the two budgets; the first query after a start or a write-heavy period pays the load. A large keyed namespace that does not fit keeps today's speed.

#### U3-A2. Probed clusters from memory (L9c). Size M

- Change: for a column too large for the cache, each query reads its probed vectors row by row from the database. Keep whole clusters as blocks in the vector cache, least recently used first out, and score them with the float32 pass.
- Design: cache at the grain the search reads. Rejected: memory-mapping the vectors (SQLite rows are not contiguous).
- Correct because: the candidates are the same vectors; `tla/VectorCache.tla` gets cluster blocks with a generation, so a retrained cluster is never served stale. Oracle: `tests/test_r3c_recall.py`, differential tests with probing forced.
- Finished when: with a cache too small for the column, probing on `atlassian.py` at 120,000 x 256 holds its one-client rate at four clients (14.1/s against 3.5/s today).
- Cost: shares the vector cache budget.

#### U3-B1. Copies and branches in short steps (L17). Size L

- Change: `store.copy` writes the whole destination in one write transaction: 7.7 to 15 s for 30,000 chunks, during which no other write runs. Fill the destination in steps of bounded time from one read snapshot of the source; it stays hidden until the last step. The request answers when it is complete, as today; an asynchronous copy already has an operation record to resume from.
- Design: the same step pattern as U2-A1, on a snapshot so that the copy is the source as it was at the start. Rejected for this plan: a branch in constant time by sharing index rows between parent and branch. It needs the numeric namespace id of U2-A1's rejected alternative and a read path over two key ranges; see "Not planned".
- Correct because: the destination becomes visible in the transaction that completes it; a crash before that leaves a hidden partial destination that the next start removes or resumes. Extend `tla/Durability.tla` by this operation; reuse the trace replay of `scripts/refine_namespace_drop.py`. Tests: a write to the source during the copy is not in the copy; `kill -9` at each step.
- Finished when: during a branch and a copy of 30,000 chunks in `playerzero.py`, a write to another namespace never waits more than 250 ms and none gets 503. The branch itself may take as long as today. Correct row D5 of the map with the measured space (6.6 KB per row with text and vectors, not 430 to 659 bytes).
- Cost: the write-ahead log cannot be checkpointed past the snapshot while the copy runs, so it grows by about the size of the copy.

#### U3-C1. Models: one endpoint per model, documented names, default prompts (L11, L14). Size M

- Change: all embedding models share one address and token, and one reranker can be configured. Let each entry of `REEF_EMBED_MODELS` and each reranker carry its own address, token variable, upstream name and prompts, so that the documented names (`baai/bge-m3`, `qwen/qwen3-embedding-8b`, the Cohere and ZeroEntropy rerankers) resolve to whatever the operator runs. Ship a table of the documented names with their dimensions and types, so that an unconfigured documented name answers "not configured on this server" instead of "unknown".
- Design: Reef names models, the operator supplies them. Rejected: bundling a model (a model runtime and gigabytes of weights inside a database server; no model key may be assumed).
- Correct because: compatibility cases for rows D55, D94 to D119, D127, D142 and D155 to D161 with stub providers; the embedding cache key already contains the endpoint.
- Finished when: `delphi.py` and `linear.py` run their documented model names against two stub endpoints at once, and two rerankers work in one server.
- Cost: none.

#### U3-C2. Memory after bursts (L18). Size M, measure first

- Change: first find where the memory is: run the `mix` phase of `fal.py` and the `onboard` phase of `readwise.py` (peak 1.6 GB during the import, 979 MB afterwards) with allocation tracing and with the allocator's own statistics. Then fix what is found. Known candidates: per-query float64 copies (gone with U1-A1), the last 256 compiled patterns kept whatever their size (still open from the compatibility rounds: bound them by bytes), and free memory that the allocator does not return (trim after a burst).
- Design: measure, then bound caches by bytes. Rejected: a periodic restart.
- Correct because: bounded caches change no answer; a test compiles large patterns and checks the bound.
- Finished when: 60 s after the burst the process is within 1.5 times its size before it (371 MB before, 695 MB after, today), or the log names the cause that remains.
- Cost: recompiling a rarely used large pattern.

#### U3-C3. Cache fields that tell the truth (L19). Size S

- Change: `cache_temperature` reads cold and `cache_hit_ratio` 0.0 on repeated queries. Report warm when the namespace's vector columns are in the cache and its index pages were read since the start; report the hit ratio from the vector cache and the decoded-row cache.
- Design: derive the fields from the caches Reef has. Rejected: removing the fields (the SDK types expect them).
- Correct because: fields only; compatibility cases for rows Q133 and Q134.
- Finished when: a prewarm followed by a query shows warm, and a query after a restart shows cold.
- Cost: none.

#### U3 gate

- One run of `scripts/verify.sh`; the measurement pass of U2 again, plus `legora.py` and `playerzero.py`.

### Round U4: defaults and extensions, by decision

Each lane starts only if the owner's answer allows it.

| Lane | Log | Files the lane owns in this round |
| --- | --- | --- |
| A storage default | `reef/.agent/u4-format.md` | `reef/config.py`, `reef/store.py`, `reef/bodies.py`, the tests that fail with format 2 |
| B audit | `reef/.agent/u4-audit.md` | new `reef/audit.py`, `reef/api.py`, `README.md` |
| C by decision | `reef/.agent/u4-extension.md` | `reef/query.py`, `reef/text_index.py`, `reef/builder.py`, `reef/index.py` |

If lane C builds the keyed index, it also needs `reef/layout.py` and a part of `reef/store.py`, which lane A owns; it then starts after U4-A1 is merged.

#### U4-A1. Body format 2 for new databases (L6). Size S, after its conditions

- Change: new databases store vectors in binary (`REEF_BODY_FORMAT=2`); existing databases keep their format until the operator converts them.
- Design: a default for new files only. Rejected: converting existing databases at start (a long write on first start after an upgrade, and no way back to an older release).
- Correct because: `proofs/Bodies.lean` and `scripts/refine_bodies.py` cover the format. The four conditions of [NEXT.md](NEXT.md) hold first: the 11 tests that fail under format 2 are adapted and the suite and the SDK comparison pass with it; a release that reads the format has shipped; converting and restoring a database of several GB was tried; the vector cache work used it.
- Finished when: a new database of `readwise.py` takes 11 KB per document or less (44.8 KB today) at the same import rate.
- Cost: a release older than the first one that reads format 2 cannot open such a database.

#### U4-B1. Audit log (L15). Size M

- Change: an append-only log, off by default, with one line per request that reads or changes data: time, a short hash of the key, route, namespace, status, rows affected. Written to a file beside the database, rotated by size.
- Design: a file for the operator's log shipper. Rejected: the hosted audit log routes (they belong to an organisation model that Reef does not have).
- Correct because: it changes no answer; a test checks that a failed write of the log never fails the request unless the operator sets "audit required".
- Finished when: the log names the key that read a namespace in `legora.py`'s ethical-wall phase.
- Cost: one short write per request when on.

#### U4-C1. One of two, by decision. Size L

- Either an index on disk for encrypted namespaces over keyed hashes (question 2), or word positions for phrase filters (L24, row F98, the feature-gap list names it too). Each is more than a day and changes the index format. If neither is wanted, the lane is not started.

#### U4 gate

- One run of `scripts/verify.sh` with the default format and with format 2.

## Follow-up round

The gate of round U4, on 28 December 2026, on the uncommitted state on top of `ad39609`. "Before" is an export of `ad39609`, "after" the state of this round.

**Checks.** Nothing failed, and the gate changed no code and no test.

| Check | Result |
| --- | --- |
| `ruff check .`, `ruff format --check .` | clean, 414 files |
| Whole suite, default (format 2 for new databases) | 4,847 passed, 2 skipped, 0 failed |
| Whole suite with `REEF_BODY_FORMAT=1` | 4,847 passed, 2 skipped, 0 failed |
| `check_refinement`, replay corpus | pass; the corpus is equal to the stored one |
| `check_models` | 58 of 58 in 1,334 s |
| SDK fixtures (new databases in format 2) | 121 of 121; models 7 of 7 twice, retries 4 of 4 |
| Locked answers | 207 of 207; the load run was valid |
| Compatibility runner | 496 cases, 0 not as recorded |
| Differential test, seed 1, 300 requests for each family and profile | 62 of 62 |
| All differential modes, 300 requests | 12 of 12 |

The Node SDK comparison of `scripts/verify.sh` was not run. The suite ran in two halves, one after the other. The two skipped tests are the replay of a saved sequence, which needs a file, and the open finding r2c-2 (the schema route shows `ann` in two forms).

**Measurements.** Same machine with 4 cores, nothing else running, one BLAS thread, times in ms. Values separated by commas are single runs.

Deleting a namespace of 100,000 documents (128 dimensions) while another tenant writes one document at a time and searches, watched until all rows were gone:

| | Before (format 1, 882 MB) | After (format 2, 515 MB) | After, format 1, one run |
| --- | ---: | ---: | ---: |
| The delete answers after | 53, 38, 39 | 53, 41, 51 | 55 |
| Longest write of the other tenant | 1,465, 1,649, 1,076 | 506, 510, 518 | 517 |
| Its writes: p50 | 44, 42, 41 | 15, 13, 12 | 12 |
| Its writes: p99 | 324, 243, 230 | 53, 53, 49 | 58 |
| Writes over 250 ms | 60, 37, 33 | 5, 2, 6 | 7 |
| Writes stored meanwhile | 4,531, 3,869, 3,485 | 8,397, 7,901, 7,778 | 8,121 |
| Longest search of the other tenant | 65, 191, 41 | 294, 53, 263 | 46 |
| Its searches: p99 | 18, 14, 12 | 22, 23, 23 | 22 |
| Answers 503 | 0, 0, 0 | 0, 0, 0 | 0 |
| All rows removed after | 294, 232, 199 s | 238, 211, 206 s | 215 s |

The gain for writers comes from the new removal and not from the format, as the last column shows. **Both targets of U2-A1 are still missed:** the longest write is about 0.5 s and not 0.25, and the rows are gone after 206 to 238 s and not 60. The time until they are gone overlaps with the time before. The p99 of searches is somewhat higher, beside twice as many writes.

Body formats, two runs each, `--scale 0.2` (Notion: 12,138 chunks of 256 dimensions in 200 namespaces; Mem0: 26,913 memories of 512 dimensions in 161):

| | Before, format 1 | Before, format 2 | After, format 1 | After, format 2 |
| --- | ---: | ---: | ---: | ---: |
| Notion: KB per document | 17.1, 17.1 | 8.4, 8.4 | 17.1, 17.1 | 8.4, 8.4 |
| Notion: documents/s in the import | 1,469, 1,449 | 1,542, 1,567 | 1,522, 1,474 | 1,473, 1,442 |
| Notion: Q&A search (hybrid, permissions) p50 | 26.5, 26.3 | 23.0, 22.2 | 25.0, 25.8 | 20.6, 21.4 |
| Notion: vector search with permissions p50 | 9.5, 10.1 | 10.4, 9.4 | 8.9, 10.1 | 8.7, 8.7 |
| Notion: BM25 with permissions p50 | 14.7, 14.8 | 15.4, 14.1 | 13.5, 14.5 | 12.8, 13.1 |
| Notion: page edit p50, 2 writers beside 4 readers | 98, 103 | 117, 113 | 100, 93 | 111, 103 |
| Notion: page edit p50, beside 16 readers | 148, 158 | 190, 177 | 155, 145 | 174, 173 |
| Notion: page edit p50, beside 40 readers | 522, 581 | 706, 720 | 542, 530 | 651, 664 |
| Mem0: KB per document | 21.3, 21.3 | 8.5, 8.5 | 21.3, 21.3 | 8.5, 8.5 |
| Mem0: documents/s in the import | 964, 938 | 979, 911 | 984, 903 | 1,004, 971 |
| Mem0: hybrid search p50 | 15.1, 15.3 | 15.8, 16.1 | 13.5, 16.0 | 14.2, 15.6 |
| Mem0: vector search p50 | 10.3, 10.4 | 10.5, 10.8 | 9.4, 10.8 | 9.8, 10.7 |
| Mem0: hybrid search fused by the server p50 | 34.3, 34.9 | 24.1, 24.3 | 31.2, 37.7 | 24.2, 24.0 |
| Mem0: single insert p50, large customer | 9.3, 10.0 | 9.1, 9.2 | 9.3, 11.2 | 9.0, 9.6 |

Format 2 halves the file or better, imports at the same rate and makes the hybrid searches fused by the server faster by a sixth to a third. **Page edits that send the stored vectors again cost more than the 4 to 7 % measured earlier in this round:** by the means of these runs 11 % beside 4 readers, 15 % beside 16 and 23 % beside 40 (before this round 14, 20 and 29 %). The spread between runs is large: the three runs without the audit log below, also in format 2, had 101 to 103, 155 to 161 and 569 to 601. Vector recall in Mem0 was 1.0 in all runs, and no edit in Notion was missing from a later search.

Audit log on `notion.py` at the same scale, format 2, three runs each, off and on in turn:

| | Off | On | Change of the mean |
| --- | ---: | ---: | ---: |
| Documents/s in the import | 1,489, 1,566, 1,575 | 1,499, 1,544, 1,438 | -3 % |
| Q&A search p50 | 22.6, 20.3, 20.1 | 21.4, 21.6, 23.7 | +6 % |
| Prewarm query p50 | 3.3, 2.7, 3.1 | 3.3, 3.5, 3.5 | +13 % |
| Answers/s, 1 reader | 105, 111, 107 | 98, 101, 95 | -9 % |
| Answers/s, 4 readers | 48.7, 48.6, 47.6 | 46.4, 46.1, 47.6 | -3 % |
| Answers/s, 16 readers beside 2 writers | 32.1, 33.2, 32.2 | 30.8, 29.6, 32.6 | -5 % |
| Page edit p50, 2 writers beside 4 readers | 101, 101, 103 | 105, 107, 106 | +5 % |

A line takes about 170 bytes; a run wrote 7,640 to 7,937 lines, 1.3 MB.

State of this follow-up:

| Item | State |
| --- | --- |
| Test pass in both formats, models, SDK comparison, locked answers, compatibility, differential tests | done, all green |
| Removal of a large namespace (rest of U2-A1) | partly: the longest write of others fell to about a third; both targets are missed |
| Format 2 as the default (U4-A1) | code and checks done; left: no release that reads the format has shipped, which the owner has to accept or to change; edits of stored pages are slower |
| Audit log (U4-B1) | done, off by default; the cost is measured |
| Node SDK comparison, any story at full scale | not done |
| U4-C1, round U3 | open |

## Real embeddings

Everything measured before this section used synthetic vectors. This run used real ones: 4,511 passages (median 935 characters, about 217 tokens) from 57 pages of the turbopuffer documentation (1,594) and the Markdown files of this repository (2,917), embedded with `openai/text-embedding-3-small` (1,536 dimensions) through OpenRouter for 0.02 USD. Script: `benchmarks/use_cases/real_embeddings.py`; server: commit `ad39609`, before the changes of U4, on a machine shared with other work.

**Answer quality.** 60 questions as a user types them, with typos and vague words.

| Ranking | hit@1 | hit@5 | hit@10 | MRR@10 | p50 ms | p99 ms |
| --- | --- | --- | --- | --- | --- | --- |
| Vector | 0.450 | 0.833 | 0.883 | 0.588 | 7.9 | 10.7 |
| BM25 | 0.350 | 0.517 | 0.600 | 0.425 | 14.3 | 33.2 |
| Hybrid (RRF over 50 + 50) | 0.417 | 0.683 | 0.850 | 0.549 | 46.6 | 75.2 |

- Vector search is clearly better than BM25 here (17 of 60 questions at ten rows). The gap between vector and hybrid at ten rows is two questions, which is too small to rank them. At five rows it is nine questions, in favour of vector. Hybrid is not a free gain for questions in whole sentences.
- With stemming and stop words removed, BM25 reached 0.650 and hybrid 0.750 at five rows and 0.850 at ten (one run).
- Times are for the search alone, one client, 300 searches per row; the question was embedded beforehand.

**Recall.** At this size every search compared all vectors: recall@10 was 1.0 for each question, without a filter and with four filters that keep 131 to 4,380 rows (p50 7.6 to 13.0 ms, p99 11.3 to 42.0 ms, no row outside a filter). 360 vector, BM25 and hybrid searches gave the same ids in the same order with `REEF_INDEX=0`.

**Embedding by Reef.** It works against OpenRouter end to end, so a query by text needs no embedding in the client. Settings: `REEF_EMBED_URL` (the full address, ending in `/embeddings`), `REEF_EMBED_TOKEN`, `REEF_EMBED_MODEL`, `REEF_EMBED_DIMS=1536` (the default is 512), and here `REEF_MODEL_PROXY=env`, because the machine reaches the internet through a proxy.

- All 60 questions gave the same ten rows as with the client's vectors, alone and in hybrid; 57 also in the same order.
- A new question took 299 ms at the median and 477 at p99, nearly all of it the provider. The same text again took 7 ms and no tokens.
- 200 passages written without vectors took 1.75 s; the lowest cosine to the vectors fetched by the client was 0.99993.
- The model by its documented name in `REEF_EMBED_MODELS` works too and stores `f16`. A refused token gives 502 with the provider's 401 in the text.

**Above the exact threshold.** 100,001 rows of 1,536 dimensions: the 4,511 real vectors and **95,490 synthetic copies**, each a real vector moved along the difference of two others (median cosine to its origin 0.928). They need 614 MB, more than the 512 MB of `REEF_VECTOR_CACHE_BYTES`, so Reef probes clusters by default.

| Setting | Path | Recall@10 | Worst question | p50 ms | p99 ms | Process memory |
| --- | --- | --- | --- | --- | --- | --- |
| Default | probes | 0.970 | 0.0 | 341 | 413 | 141 MB |
| `REEF_ANN_PROBES=64` | probes | 0.993 | 0.8 | 666 | 887 | 129 MB |
| `REEF_ANN_PROBES=128` | probes | 0.998 | 0.9 | 1,301 | 1,489 | 133 MB |
| `REEF_VECTOR_CACHE_BYTES=1073741824` | all compared | 1.0 | 1.0 | 53 | 79 | 718 MB |

- Each p99 rests on 60 searches (120 in the last row), so it is close to the slowest one.
- The rows for 64 and 128 probes come from a second run of the script (`large --unfiltered`), on the same commit with a database written again from the same seed. In it the default gave the same recall as in the table, at p50 345 ms. A first run, by a script that was not kept, had found the same recall at 630 and 1,148 ms.
- **The mean hides a complete miss.** By default "what does f16 do for me, is it less accurate" found none of its true ten rows. They are ten versions of one passage, so they were probably lost together; copies make a miss all or nothing.
- **When the column fits in memory, comparing everything is six times faster than probing, and exact.** For 1,536 dimensions the default memory holds about 87,000 vectors. Above that, raise `REEF_VECTOR_CACHE_BYTES` first if the machine has the memory.
- With a filter that keeps 35,275 rows, the default gave recall 0.973 (worst 0.1), p50 333 ms and p99 1,276 ms; with the column in memory 1.0, 62 and 245 ms.
- Without any copies, the 4,511 real vectors probed at 8 of 89 clusters (about the default share of clusters, below the default minimum of 32) gave recall 0.858, yet hit@10 only fell from 0.883 to 0.867 (`search` with `REEF_ANN_PROBES=8`).

**Limits of this run.** The questions and the labels come from one model, which judged mostly by the start of each passage; no person checked them. It read the first five rows of each ranking and searched the text for more. After the first measurement it also read rows six to ten for the questions that had failed, and added five labels; vector hit@10 rose from 0.867 to 0.883 by that, the other two did not change. The corpus is small and technical, much of it about Reef itself. The recall at 100,001 rows is not a figure for 100,001 real passages.

## Local models

Measured on 2026-12-28 with models served by `llama-server` (build 13741) on a laptop (RTX 5060 with 8 GB, 16 cores), in a Linux container beside other programs that used the GPU and the processors. Embedding: `Qwen3-Embedding-0.6B` (Q8, 1,024 dimensions, with its instruction before each question). Reranking: `Qwen3-Reranker-0.6B` (Q8). The settings are in the [README](../README.md).

**The run of [Real embeddings](#real-embeddings) again.** The same 4,511 passages and 60 questions; BM25 gave the same four figures as before. `rerank` puts 50 candidates in order: 50 of the vector search, or 25 of each ranking for hybrid.

| Ranking | hit@1 | hit@5 | hit@10 | MRR@10 | p50 ms |
| --- | --- | --- | --- | --- | --- |
| Vector, paid model | 0.450 | 0.833 | 0.883 | 0.588 | 7.9 |
| Vector, local model | 0.517 | 0.817 | 0.883 | 0.640 | 7.4 |
| Vector, local, reranked | 0.617 | 0.850 | 0.867 | 0.716 | 1,226 |
| Hybrid, local | 0.450 | 0.750 | 0.883 | 0.575 | 24.0 |
| Hybrid, local, reranked | 0.600 | 0.867 | 0.900 | 0.721 | 1,079 |

- The local embedding model is as good as the paid one here. The differences are one to four questions, too few to rank the two.
- Reranking moves right answers to the first place (6 and 9 questions more) and changes little at ten rows. It costs more than a second for each search on this machine.
- Recall was 1.0 with and without filters, and 360 searches gave the same rows with `REEF_INDEX=0`.
- Reef needed no change for either server. `llama-server` ignores `dimensions`. With its own calls Reef gave the same ten rows as the client's vectors for 50 of 60 questions, and the same answer quality: the server's vectors depend slightly on what else is in the batch (lowest cosine 0.9997).

**150,000 real passages.** Script: `benchmarks/use_cases/labelled_questions.py`. Quora questions from [BEIR](https://github.com/beir-cellar/beir), a median of 10 words, and 500 questions whose duplicates people marked. The column needs 614 MB, more than the 512 MB of `REEF_VECTOR_CACHE_BYTES`.

| Setting | Path | Recall@10 | Worst question | hit@10 | p50 ms | p99 ms | Process memory |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Default (60 questions) | all compared, from disk | 1.0 | 1.0 | 1.0 | 1,390 | 1,502 | 107 MB |
| `REEF_VECTOR_CACHE_BYTES=1073741824` | all compared, in memory | 1.0 | 1.0 | 0.998 | 42 | 50 | 707 MB |
| `REEF_ANN_PROBES=32` | probes | 0.944 | 0.3 | 0.984 | 158 | 268 | 125 MB |
| `REEF_ANN_PROBES=64` | probes | 0.971 | 0.5 | 0.994 | 295 | 363 | 104 MB |

- **By default the trial of the probes refused them on this column, narrowly (0.925, it asks for 0.93), and every search read all vectors from disk.** The answers are exact and 33 times slower than from memory. A second load of the same rows trained other clusters, which passed the trial narrowly: 0.959 recall at 203 ms. A column so near the limit can go either way. With the synthetic copies of [Real embeddings](#real-embeddings) the trial had accepted the probes, so those figures said too much about real data.
- Raising `REEF_VECTOR_CACHE_BYTES` above the size of the column (rows × dimensions × 4 bytes) is the first thing to do here too: exact, and faster than any number of probes tried.
- No question lost all its rows with 32 or 64 probes. Two of 500 lost more than half with 32.
- In the same memory setting, 100 questions gave hit@10 0.94 for BM25 (p50 105 ms) and 0.99 for hybrid (172 ms).

**Limits of this run.** The labels of the 60 questions were chosen from what the paid model, BM25 and hybrid had found, which favours those; nobody has checked them. The Quora labels come from people, but the texts are short and the task is finding the same question, not an answer. 128 probes were not measured. All times are from a shared machine.

## Full replays

The four replays that were left ran on 2026-12-29 at the full size of the scripts, on a laptop in a container, one after the other. "Before" is the older measurement under [Measured on Reef](#measured-on-reef), from **another machine**, so the ratio is not only the work done since. Targets are those of rounds U1 and U2.

| Story | What | Before | Now | Target |
| --- | --- | --- | --- | --- |
| Delphi | Vector search, 15,000 x 1,024 | 50 ms | 9.6 ms | 15 |
| Delphi | Vector search, 104,000 x 1,024 | 182 ms | 25 ms | 60 |
| Delphi | Whole question, p50 / p99 | 470 / 804 ms | 333 / 610 ms | |
| Delphi | Delete 105 of 105,000 by filter | 1.4 s | 140 ms | **100, missed** |
| Delphi | Mixed load, 1 / 4 / 8 / 16 clients | 7.6 / 4.8 / 4.3 / 2.9 per s | 14.7 / 15.4 / 10.9 / 10.9 per s | |
| Readwise | Reader with 100,000 highlights, hybrid | 1,744 ms | 151 ms | 400 |
| Readwise | Four vector searches at once on 120,000 | 21.2 s | 0.63 s | 2.5 s |
| Atlassian | 120,000 chunks: vector / hybrid with permissions | 74 / 543 ms | 14 / 113 ms | |
| Atlassian | Facets under permissions | 572 ms | 57 ms | 80 |
| Atlassian | Longest write of others while a tenant of 120,000 is deleted | 503 three times | 212 ms, none refused | 250 |
| Atlassian | Rows of that tenant gone after | 54 to 62 s | 167 s | **60, missed** |
| Linear | Search over six tables of 40,000 / with permissions | 397 / 814 ms | 139 / 267 ms | |
| Linear | 45,000 actions behind | 281 to 328 ms | 199 ms | |

Recall was 1.0 wherever a replay measures it, every write was found at once, and no older edit replaced a newer one.

Many clients remain the weak side: Atlassian's small tenants get 87 answers per second with one client and 50 with eight. With 16 to 32 clients some requests are refused with 429. Eight Linear users who search six tables at once and do not repeat refused requests got no complete answer at all; with the repeats of the SDK all succeed.

## State

| Round | Lane | Item | State |
| --- | --- | --- | --- |
| U1 | A vectors | U1-A1 float32 first pass | done: `delphi.py` data, vector search 9.6 ms on 15,000 x 1,024 and 25 ms on 104,000, see [Full replays](#full-replays) |
| U1 | A | U1-A2 path by cache fit | partly, code complete; left: two columns in turn: 1.6 times one alone instead of 1.5. A column in use now gives way to one that was searched 8 times since. `readwise.py` and `atlassian.py` meet their targets, see [Full replays](#full-replays). The phase with two columns is not in a story script yet |
| U1 | A | U1-A3 exact ranking of filter members and id lists | partly, code complete; left: the times: 10,000 ids cost 15 ms more than no filter instead of 10 (before the check of long lists became faster by about 2 ms for integers and 13 ms for UUIDs), 9 of 40 teams 6 ms instead of 5. `fal.py` ran at the gate at scale 0.25: hybrid with 1,000 ids 20 ms above no list instead of 43. `linear.py`: single searches measured, see [Full replays](#full-replays) |
| U1 | A | U1-A4 recall figures and plan label | done |
| U1 | B writes | U1-B1 packed vector columns (K81, K82) | done |
| U1 | B | U1-B2 logical bytes in the metadata | done |
| U1 | B | U1-B3 filter writes through the index | partly, code complete; left: the target for 105 of 105,000 documents: 101 and 115 ms instead of 100, with a separate driver. `delphi.py`: 140 ms |
| U1 | C access and errors | U1-C1 grants by exact name | done |
| U1 | C | U1-C2 error forms | partly: done with the audit rows; left: A43: a query over its time limit is not repeated by SDKs unless `REEF_REFERENCE_STATUS=1` |
| U1 | C | U1-C3 embeddings cut to the column | done |
| U1 | C | U1-C4 list by prefix; README notes | partly, code complete; left: the last prefix at 300,001 namespaces takes 3.8 ms, as the first (3.9), instead of 3 |
| U1 | audit | Recall on vectors without clusters | done: 1.0 on 100,001 x 64, unfiltered and with filters of 1, 10 and 50 %, with and without memory for the column |
| U1 | audit | S137, W160 | done: a schema drop counts the documents that lost a value; the asynchronous copy route takes only `copy_from_namespace` |
| U1 | audit | K74 | left as it is: the answer says `sse: false`, because Reef does not encrypt by default. The row is partial, as S194 |
| U1 | audit | A42, A45, A51, A54, A55, A56, A58, A76 | done; A43 see U1-C2 |
| U1 | gate | Full test pass; concurrency default decided from the measurement | partly: all checks pass and the rule for the default is not met, so it stays 8; the replays ran on 2026-12-29, see [Full replays](#full-replays); left: two columns in a story script |
| U2 | A lifecycle | U2-A1 delete in steps | partly: with 100,000 documents nothing gets 503, but the longest write beside the removal took 0.87 s and the removal 227 to 258 s, see the result of the gate. Left: steps of up to 0.5 s where 25 ms are the aim. At scale 0.2: a tenant of 24,000 chunks is deleted in 42 ms (9.6 to 15.9 s before); the longest write of another tenant meanwhile took 178 to 248 ms |
| U2 | A | U2-A2 group commit | partly: built and checked by `Durability.tla`; single mails from 32 connections 1.18 times and small namespaces 1.26 times the rate before instead of 1.4, 25 mails/s beside four searching clients instead of 80. Left: one processor under the interpreter lock is the limit; merge the schema once for each request, let the holder of the write lock go before searches |
| U2 | A | U2-A3 startup in one read; reclaim retry | done: 0.02 s at 6,003 namespaces, 0.7 s at 300,001 |
| U2 | A | U2-A4 writers take turns by namespace | done: longest single save beside an import 2.4 s (13.5 before). A namespace that begins to wait goes behind those that wait already. Batches of the import itself still get 503 after 15 s, 5 of 16 |
| U2 | B admission and keys | U2-B1 fair share of query places | done, on by default as question 5 recommends (`REEF_QUERY_SHARE`). The share is a quarter of the places, not half, and lasts 1 s after the last query of another namespace: a small workspace beside 16 loud clients needs 31 to 35 ms, with half 90 to 109, without 225 to 265. No query is refused while a place is free. Price: `pylon.py` with 16 clients has p95 0.7 s instead of 0.3 with the share off (p50 160 instead of 260); a share of half does not change that. Queries that call a model provider have no share |
| U2 | B | U2-B2 key reload and hashed lookup | done. U3-A1 has to drop its cached plain data in `replace_keys` of `reef/api.py` |
| U2 | B | U2-B3 metrics | done; memory is reported on Linux only |
| U2 | B | U2-B4 DELETE route uses `store.drop` | done |
| U2 | C text | U2-C1 weighted BM25 on arrays; plan label | done: weighted Sum 349 to 77 ms, hybrid 377 to 108 |
| U2 | C | U2-C2 BM25 under a broad filter | done: 231 to 17 ms |
| U2 | C | U2-C3 counts and facets | done: by label 244 to 4.9 ms, by source under the permission filter 437 to 67. An `Or` of many `And`s of a wide range and a narrow condition can take a third longer than before (247 to 329 ms), because the conditions are counted first |
| U2 | C | U2-C4 filter and decay clauses in a formula | done: 1,693 to 71 ms and 2,863 to 444. Still scanned: word filters in a clause, `Saturate`, `Attribute`, `SparseKNN`, `Decay` over plain numbers |
| U2 | gate | Full test pass; load, noisy-neighbour and delete measurements | partly: all checks pass and the measurements are done. Two targets are not met: with 8 clients throughput is about half of that with one (L1), and beside the removal of 100,000 documents a write waits up to 0.87 s instead of 0.25 (U2-A1) |
| U3 | A encrypted | U3-A1 encrypted namespaces from memory | open, needs answer 2 |
| U3 | A | U3-A2 probed clusters from memory | open |
| U3 | B copies and branches | U3-B1 copy and branch in steps; row D5 | done, see item 4.3 of [PLAN-PARITY.md](PLAN-PARITY.md): other writes wait 131 to 229 ms at 150,000 rows. Time still grows with the size |
| U3 | C models and memory | U3-C1 endpoints per model, documented names | done, see round 1 of [PLAN-PARITY.md](PLAN-PARITY.md) |
| U3 | C | U3-C2 memory after bursts | open |
| U3 | C | U3-C3 cache fields | open |
| U3 | gate | Full test pass; measurements | open |
| U4 | A storage default | U4-A1 body format 2 for new databases | partly, code complete: the server and the commands give a new database format 2, an existing one keeps its own. `readwise.py` 6.8 KB per document instead of 41.5 (target 11), import alone at the same rate, beside two chatting clients 18 % slower. Upserts that repeat a vector are 11 to 23 % slower at the gate (4 to 7 % in an earlier measurement beside 4 and 16 readers). The suite passes in both formats and the SDK comparison with format 2. Left: condition 2 of [NEXT.md](NEXT.md): no release that reads the format has shipped, which the owner has to accept or to change |
| U4 | B audit | U4-B1 audit log | done, off by default (`REEF_AUDIT_LOG`). `legora.py`, phase `walls`: the log names the key inside the wall (200) and the one outside (403). Small queries take 5 to 13 % longer with it. For the owner: if the answer "on by default" meant this log, the default has to change |
| U4 | C by decision | U4-C1 keyed index or word positions | open, not started in this round |
| U4 | A lifecycle | Miss of U2-A1: the removal of 100,000 documents beside other writers | partly: the longest write of others 420 and 499 ms in two whole removals (1,547 before) and 501 to 982 ms in four runs of 60 s, aim 250; writes over 250 ms 10 and 9 (74 before); rows gone in 220 and 250 s, 68 s without traffic, aim 60. Left: the removal still makes the disk stall under scattered pages. A longer rest makes that rarer and not shorter; next ideas are a layout of the postings without a second tree, or one file for each namespace |
| U4 | embeddings | Real embeddings | done, see [Real embeddings](#real-embeddings). 100,000 real passages and reranking: done, see [Local models](#local-models). Left: a person checks the labels; the trial of the probes in `reef/ann.py` accepts on the mean, so one question can miss all its rows |
| U4 | gate | Full test pass in both formats, SDK comparison with format 2 | done, all checks green, see [Follow-up round](#follow-up-round); the Node SDK comparison was not run |

## Not planned, with the reason

### Outside what one process on one file can be

| Item | Evidence | Reason |
| --- | --- | --- |
| Capacity beyond one machine; replicas; failover; 99.99 % uptime; regions | L30; all stories; rows A82, A83, A85, A109, A113 | Single instance by design. At 7 to 16 KB per document, 150 million documents are 1 to 2.4 TB in one file, and loading them takes days at 500 to 1,400 documents per second. Reef serves one application's share of such a workload, not the whole of it |
| A cold tier on object storage | Atlassian, Pylon, TELUS, Notion name it as the cost argument | Reef's cold tier is the local disk. Idle namespaces cost no memory (TELUS: 20,000 more namespaces did not raise it), so there is nothing to move |
| Reader processes for queries | L1; [NEXT.md](NEXT.md) estimated 8 to 12 working days | It ends "one process" and doubles the caches. The plan makes the arithmetic shorter instead (U1-A1, U2-C1), commits writes together (U2-A2) and shares the places fairly (U2-B1, U2-A4). That helps large namespaces. It does not help small tenants, the most common shape in the stories: their queries are mostly Python, and only a lower cap raised their throughput (83 to 146 per s at 8 clients). If the U2 gate still shows throughput falling with clients there, this is the next thing to reconsider |
| Pinning that reserves hardware or adds replicas | Kepler, Delphi; rows S246, S184, Q213, A278, K29 | Replicas are workers of the same process. The field is accepted so that SDK code runs; U3-C3 makes the cache fields true |
| A cloud key service for customer keys | Linear, Atlassian, Legora, Kepler; rows W113, W114, A165, A376, D26, K11 | Needs a cloud account and network calls on the read path. Keys stay in a file; U2-B2 lets the operator add and remove them without a restart, and an operator can fill the file from a key service |
| Changing a namespace's key in place | Row W117 | After U3-B1 a copy into a new name no longer blocks other writes; the client switches names. Re-encrypting under the same name would need two keys per namespace for the duration |
| Copy between servers or regions through the API | Atlassian, PlayerZero; rows D19 to D21, W76, V99 | There is one server. `reef.export` moves a namespace between installations |
| Encryption of everything at rest by default; one file per tenant | Superhuman, Mem0, Legora; rows A163, A184, A192 | An encrypted disk does the first at no cost to queries. Contracts that ask for separate storage per client are met by one Reef per client |
| A bundled embedding or reranking model | L11, L14; rows D55, D94 to D119, D142, D155 to D161 | A model runtime and its weights do not belong in a database server, and no model key may be assumed. U3-C1 makes the documented names work with the operator's endpoints |
| Dashboard, organisation routes, key names, IP allow list, TLS | Rows A230, A259, A353, A360, A52, A195, A270, A183 | Hosted account features, or the job of a reverse proxy in front of Reef |
| The hosted audit log routes | Rows A199 to A215, A282 | They belong to the hosted organisation model. U4-B1 writes a file instead |
| Shards, limits for unindexed data, 409 while an index is built, `encryption_context` | The map's group "no practical value" | Nothing a user of one instance can observe |

### Possible, but not in these rounds

| Item | Evidence | Reason |
| --- | --- | --- |
| Branches in constant time and without copied index rows | L17; PlayerZero; rows W89, Q206, V95, D3, D5 | Needs a numeric namespace id in every table, so that a branch can point at its parent's rows, and read paths over two key ranges. That changes every statement and the format of every database. U3-B1 removes the harm to other tenants; the branch itself stays as slow as now. A separate project, as [COMPAT-ROUNDS.md](COMPAT-ROUNDS.md) already says |
| One request over several namespaces | L16; Delphi, fal, Linear, Legora, Kepler | Not in the turbopuffer API, so client code would stop being portable. The fan-out is slow because parallel queries slow each other, which U1 and U2 address. Measure the fan-out again at the U2 gate; see question 4 |
| Word positions for phrase filters | L24; Legora; row F98 | More than a day and a new index format. It is one of the two choices of U4-C1 |
| Sharing cached vectors between a branch and its parent | PlayerZero: 60 MB for two branches that are 99 % equal | Follows from constant-time branches; not worth a separate mechanism |
| Warm hints handled in parallel | Pylon: 150 hints at once had little effect | One at a time is deliberate, so that warming does not compete with queries. U1-A2 makes a hint load large columns, which is where it matters |
| Recall of a column that is not named `vector`, without an own query vector; the `Embed` form | Rows V38, V52; second look: 400 "No vectors to sample" | `rank_by` with an own vector works for every column, and the rolling gauge covers all of them |
| Fast first searches of a large namespace after a restart | Kepler: 1,684 ms first, 839 at the fourth, the hint halves only the first; Atlassian: BM25 804 against 782 ms with the hint | U1-A2 lets the hint load large vector columns. The text index stays on disk; measure again at the U1 gate |
| Quotas for documents or disk per key prefix | Readwise; [FEATURE-GAPS.md](FEATURE-GAPS.md), idea 20 | No story ran into a full disk. U2-B1 covers queries; `REEF_WRITE_BYTES_PER_SECOND` covers write volume |
| A larger default body limit for queries | fal: 120,000 UUIDs in one query are refused at 4 MiB | `REEF_MAX_QUERY_BODY_BYTES` exists; the customer's lists are far smaller. U1-C2 corrects the status code |
| What the map lists and no story met | L31 | Stopwords and word splitting outside English, `i8` embeddings, late interaction, formulas around sparse vectors, long texts cut by an estimated number of tokens (D125; set `max_input_bytes`), a fuller `explain_query`, an MCP server: each stays in the map with its value. None blocked a replay |

### Three settled decisions that stay

These were decided in the compatibility rounds. No story met any of them, and the plan changes none.

- A query without `rank_by` is refused. The owner changed this on 2026-12-29: it is ordered by `id` ascending.
- Base64 vectors are little-endian float32.
- A write-only key is refused for conditional and filter writes (rows A6, W5, W159), because such a write reads stored documents to decide what it does.

## Open questions for the owner

1. **Does the replay reopen work that [NEXT.md](NEXT.md) struck?** The stories are imitations at a small scale, not an application in use. Recommendation: do U1 in full; it holds the wrong answers, what an SDK user meets, and the float32 pass that was already allowed. Do U2 if Reef is to serve more than one tenant or more than a few users at a time; every story failed there. Do U3 and U4 only for a named need: customer keys, branches per namespace, or native embeddings.
2. **Encrypted namespaces: plain data in memory only, or also an index on disk over keyed hashes?** In memory (U3-A1) nothing readable reaches the disk, at the price of memory and a slow first query; large keyed namespaces that do not fit stay slow. A keyed index gives index speed at any size, but someone who reads the file learns which documents share a word or a value. Recommendation: memory only. Build the keyed index (U4-C1) only if a user with large keyed namespaces accepts that leak in writing.
3. **Body format 2 as the default for new databases?** It saved 1.7 to 4 times the disk in the eight stories that measured both formats. A release that cannot read the format cannot open such a database. Recommendation: yes, in U4, after the four conditions of [NEXT.md](NEXT.md) hold; existing databases are never converted without the operator's command.
4. **Two extensions beyond the turbopuffer API: an audit log file, and one request over several namespaces.** Recommendation: the audit log yes, as a file that is off by default (U4-B1), because six stories imply it and it changes no request. The multi-namespace request no: decide again after the U2 gate, and add it only if a fan-out over five small namespaces still takes more than three times one query (75 ms against 7 ms today).
5. **Admission defaults.** Two changes alter behaviour for existing installations: the fair share of query places (a loud namespace sees 429 earlier when others wait), and a lower default of `REEF_MAX_CONCURRENT_QUERIES` if the U1 gate shows one to be better. Recommendation: fair share on by default, since it only acts under contention. Change the default cap only if the measurement shows at least 1.5 times the throughput in three of four story mixes without a worse p99, and raise the number of waiting places with it so that refusals do not increase.
