# Reef improvement plan

> **Closed on 25 December 2026.** Rounds 0 to 5 are done and Rounds 6 to 12 are struck. Nothing in this document is a task any more, and words such as "open", "today" or "proposal" below describe the time when it was written. The only list of open work is [NEXT.md](NEXT.md); its section 3 says what would reopen a struck round.

Status (2026-12-24): approved and largely implemented. The text below is the plan as it was approved, corrected after an adversarial review against the code (section 7 lists every defect the review found and where the plan now handles it). Words such as "today" mean the release `08db7a8`, and line numbers refer to it.

| Round | Implemented | Open |
| --- | --- | --- |
| 0 | P01, P02 | |
| 1 | P11, P12, P13, P14, P15, P16, P70, P71 | |
| 2 | P21, P22, P23, P24 | |
| 3 | P31, P32, P72 | |
| 4 | P41, P42, P43, P44, P73 in part | P73: the server hands no query to the shadow comparison, and the metadata do not name columns compared exactly because of measured recall. P45: measured; a pool of reader processes was proposed and not built ([report](reports/r10/round-4/reader-processes.md)) |
| 5 | P51, P52, P74 | |
| 6 and 7 to 12 | | none started; struck |

The gate of section 4 has not been run over the final tree. The missed targets are listed in [README](../README.md#targets-that-were-missed), the open review findings in [NEXT](NEXT.md), and every change that clients see in [COMPATIBILITY](../COMPATIBILITY.md#what-changed-for-clients-since-the-release).

Two settings named below do not exist in the code, because their packages are not built: `REEF_READ_PROCESSES` (P45) and `REEF_FILTER_WRITE_CHUNK_ROWS` (P62).

Owner decisions, recorded 2026-12-23. (1) Concurrent filter-based writes follow the reference API: Read Committed, as package P15 proposes; the setting that keeps today's serializable behaviour stays available but is not the default. (2) Package P45 may propose a pool of reader processes if its measurement shows the one-core limit still hurts. (3) The one-way storage format of package P51 is accepted, with its rewrite command. Implementation started on 2026-12-23.

How to read it. Section 1 is the one-page summary. Section 2 maps every known finding to a work package or to a stated reason for leaving it. Section 3 holds the work packages in the order they are executed. Section 4 gives the verification gate of each round. Section 5 lists what must be measured before a decision. Section 6 is the end-to-end acceptance test: what the Shoal application removes once the plan is done. Section 7 is the review of this plan.

Words used throughout.

- *The scan* is the exhaustive path: read every document of the namespace and evaluate the query in Python. It is the correctness oracle. It stays, and every new fast path must return exactly what it returns.
- *Full scale* is the larger of the two data sets the findings were measured on: 200,000 chat messages, of which 67,764 are in the namespace that was probed, with 512-dimension vectors. *Small scale* is 20,000 messages (6,750 in that namespace).
- *`In 34`* is the permission filter the application attaches to every request: `["channel_id", "In", [34 channel ids]]`. It keeps most rows.
- *Finding n* is finding n of the application team's `REEF-FINDINGS.md`. The file had 28 findings when the two analyses behind this plan read it. It was read again at the end of planning and had grown: a new finding 29 (nothing says which results are close enough), a new paragraph in finding 1 (searches that wait for an embedding provider are also slower side by side than one after another: 12 searches take 3.3 to 3.7 s in sequence and 4.4 to 6.1 s together), and a seventh row in finding 22, called N1 here. These additions were traced to the code for this plan and are in the coverage table.
- File references are relative to the Reef tree, for example `reef/text_index.py:488-535`. References marked (re-opened) were opened again while this plan was written; the others were opened by the two analyses this plan is built on and should be spot-checked by the implementer before relying on an exact line.
- "Not verified" marks anything inferred without reading the code or without a measurement.

Constraints that every package obeys. Python, one process by default, one SQLite file. The HTTP API stays compatible with the reference API; every existing test keeps passing unchanged unless a package says which test changes and why. Writes stay atomic, branches stay isolated, encrypted namespaces keep working (they have no index and keep the scan). An index change must upgrade existing databases in place.

No timing in this plan was measured on Reef itself while writing it: the machine was in use for filming and latency measurement. Numbers called "measured" come from the findings file, or from three throw-away snippets on scratch SQLite files that are named where they are used. Every acceptance number is a target that the baseline run of package P01 must first reproduce in its "today" form.

---

## 1. Summary

### What an application on Reef suffers from today, in order of harm

1. **Requests that overlap destroy each other's throughput (finding 1).** The same cheap request (newest 20 rows, `In 34`) gets 21 answers per second with one client and 0.4 with four at full scale (101 and 2.9 at small scale). 40 requests cause 211 voluntary context switches with one client and 1.36 million with four. Five requests whose client has gone raise a 58 ms search to 6.0 s. Cause: the planners hand index entries to Python one row at a time (about 68,000 keys to return 20 rows, `reef/attributes.py:159-165` through `reef/source.py:406` (re-opened)), each row is a hand-over of the interpreter lock once a second thread is runnable, and nothing stops a query whose client left (`reef/metrics.py:241-247` (re-opened) only logs it).
2. **Text search with the permission filter reads and tokenizes the whole namespace (findings 2, 3).** A sentence ranked by BM25 takes 33 ms without a filter and 10.5 s with `In 34`. An `And` around a single condition takes 10.0 s where the bare condition takes 40 ms. Cause: with a filter the planner gives up unless the filter matches at most 1,024 keys or is literally one `Eq` (`reef/text_index.py:505-520` (re-opened)).
3. **Conditions on words, counts beside them, prefix search, highlight, one-result-per-thread and boosted rankings all scan (findings 4, 8, 9, 10, 11).** 9.8 to 26.3 s at full scale, although the postings hold the answer (all matches of the same word by BM25: 72 ms).
4. **One large edit stops every write in every namespace (findings 7, 13).** Deleting 4,330 rows by filter holds the single write lock for 12.3 s; a text option change holds it for 44.6 s; a post to another namespace fails after 15 s. About 10 s of the delete is a scan of the namespace that does not need the lock (`reef/store.py:728-731` (re-opened)).
5. **Vector search costs most of a second (finding 6).** 773 ms for the nearest 10 of 67,764 vectors, because every query reads the whole vector column from SQLite (139 MB); 580 to 700 ms on 6,750 rows when distances tie, because every tied document is read whole. A permission filter makes it slower.
6. **Counts per attribute grow with the namespace (finding 14)**: 406 to 830 ms each at full scale, two of them for every year whenever the search page opens.
7. **The embedding provider path is fragile (finding 27).** The proxy is ignored on purpose (`reef/models.py:84` (re-opened)), there is one attempt with a fixed 15 s limit, the reason of a failure is dropped (`:96`), equal texts and repeated queries are embedded again, and a query holds an execution slot and a snapshot while it waits for the provider.
8. **Writes slow down beside a search (finding 15)**: 169 rows per second instead of about 1,000.
9. **Nothing says that a query will scan (finding 23), messages do not say what to do (findings 21, 22, 24), a vector search cannot be limited by distance (finding 29), the database is 4 to 12 times the data (finding 25), memory peaks at 1 GB (finding 26).**

### What the plan changes

- **Round 0** records the baseline and arms the gates: the missing benchmark shapes, a concurrency sweep, write probes, the container and latency jobs, and a differential test harness that compares every new path with the scan.
- **Round 1** needs no new mechanism: cancel a query when its client leaves and make long SQL statements interruptible; first-come order and retry hints in admission; index keys handed to Python as one value instead of one row each on the paths that exist today (P16, the cheapest relief for finding 1); planner admissions that are pure rule changes (single-child `And`, an `In` list streamed like a single `Eq`, highlight on the page only, long term lists); a provider client with proxy, time limits, retries, reasons, kept connections and a vector memory; filter writes that find their rows before taking the write lock.
- **Round 2** builds the one shared read mechanism, the *key predicate*: a filter compiled into SQL over the existing index tables, so that a statement walks one index and tests the rest of the filter inside SQLite instead of shipping keys to Python. Its first users are the newest-first walk, exact counts, grouped counts, word conditions and negations. The plan of every query becomes visible (`explain_query`, a response header). On the write side: one statement per table per batch, and a background worker that takes index training and draining off the request.
- **Round 3** puts text search (filters, prefix, boosted formulas) and vector search (ties without documents, filters by membership, a vector cache fed by a change log) on the mechanism.
- **Round 4** removes the remaining stalls: index builds in short steps in the background (text option changes, start-up backfill), pinned namespaces through the index, provider calls outside the transaction, one result per group, and the decision on reader processes.
- **Round 5** halves the database by storing vectors in binary inside the document body.

Expected end state at full scale, to be confirmed by the gates: every request of findings 1 to 4, 9, 10 and 14 at or below 150 ms (today 0.4 to 17 s); four clients get at least the total throughput of one; a post never waits more than about 3 s behind an atomic bulk edit and 250 ms behind a chunked one (today: fails after 15 s); a schema change answers in under 100 ms (today 44.6 s); vector search at or below 200 ms warm (today 773 ms).

### What stays out of reach for a single Python process

- **Throughput beyond about one core for Python work.** After this plan most query work happens inside SQLite and numpy, which release the interpreter lock, so clients stop hurting each other; but tokenizing, JSON decoding and response encoding still share one core. Real multi-core scaling needs the reader-process pool (package P45), which is a decision after measurement and leaves the "single process" model.
- **One writer for the whole file.** SQLite has one write lock. An atomic delete of 30,000 rows costs about 0.5 ms per row in index maintenance, so it holds the lock for seconds however it is written. Only the non-atomic chunked form (opt-in, P62) gets other writers through in under 250 ms.
- **Fuzzy, glob and regular-expression matching read every text.** Their semantics are over raw text, not over index terms; without a trigram index (a new index several times the text size) they stay linear. The plan only makes the linear pass cheaper.
- **Boosted rankings (a formula around BM25) still read every row that passes the filter**, because nearly every row has a non-zero score. The plan removes the tokenizing (target 1.5 s instead of 15 to 26 s), not the read.
- **Vector search is approximate above the exact threshold** (100,000 vectors today). The plan raises the threshold by measurement; it does not make the approximate index exact.
- **The first query after a restart, and after a write that changed more than a fiftieth of a vector column, pays to load the column once.**
- **Phrase search reads its candidate documents**, because the postings hold no positions.
- **API limits of the reference stay**: no ranking plus aggregation in one query, no ordering of groups, no query over several namespaces, 10,000 rows per page, no patch of an embedding source. The plan gives the client cheap recipes instead (section 6).

---

## 2. Coverage

Every finding from the application team, the review documents and the compatibility matrix is listed once: 175 rows in all (43 from `REEF-FINDINGS.md`, with finding 27 split into its measured rows, finding 29 into its three parts, and the two late additions to findings 1 and 22 as rows of their own; 56 open or partly fixed items of `docs/history/REVIEW-2.md`; 38 of `docs/history/REVIEW-FINDINGS.md`; 8 open items of the vector index review; 8 of `docs/history/INDEPENDENT-REVIEW-5.md`; 1 of `docs/history/INDEPENDENT-REVIEW-3.md`; 5 remaining-work items of `HANDOFF.md`; 2 leftovers of `PERF.md`; 2 items the review of this plan found without a row (a known gap of `docs/history/PLAN.md` and the residue of a fixed review item); 12 partial or missing rows of `COMPATIBILITY.md`). The review counted the status lines of `docs/history/REVIEW-2.md` by script: 56 are open or partly fixed; the first version of this table had 55. "Package" names the work package of section 3. Other outcomes are *client* (the application does it, section 6), *not worth it* and *obsolete* (already fixed in today's code), each with its reason.

### 2.1 Application findings (43 rows)

| Finding | Outcome | Reason or note |
| --- | --- | --- |
| 1 Overlapping requests collapse | P11, P16, P21, P22, P31, P32; P45 on evidence | Cancellation first, then fewer rows across the SQLite boundary: P16 on the paths that exist today (this includes BM25 without a filter, 225 to 81 answers per second in the finding), P21 onward on the new ones |
| 1 (second part) abandoned requests keep running | P11 | |
| 1 (added late) searches that wait for an embedding provider are slower side by side than in sequence | P14, P43, then the same packages as the first row | Each waiting search holds an execution slot and a snapshot (`reef/store.py:481`, `reef/models.py:520`); P43 moves the provider call out of both, P14 makes repeated texts free |
| 2 BM25 with `In` scans | P12 item 8 (stopgap: the `In` list streamed like one `Eq`), then P31 | The stopgap gives in the server what the application does with 34 `Eq` queries |
| 3 A second condition or a wrapping `And` scans | P12 (single child), P31 (the rest) | |
| 4 Word conditions scan | P22 (count, newest first), P31 (phrase candidates) | |
| 5 No ranking plus count in one request | client, after P22 | Reference API rule (`reef/query.py:414-416`); recipe in section 6 |
| 6 Vector search slow, ties read all documents, filter makes it slower | P32 | |
| 7 Large edits stop all writes | P15, P23, P24; P62 on request | |
| 8 Prefix search scans | P31 | |
| 8 Fuzzy and glob scan | P12 (cheaper pass only) | A term dictionary would change results (`reef/filters.py:414-416`, `:234-238`); trigram index not worth it now |
| 9 Highlight scans | P12 | |
| 10 `limit.per` scans | P44 | |
| 11 Formula around BM25 scans | P31 (statistics from postings) | Bound-based top-k: P63, on evidence |
| 12 Sub-queries share no work | P44 | Mostly solved by P22 and P31 |
| 13 Text option change rebuilds inside the request | P42 | |
| 14 Counts per attribute, negations, two sort keys | P22 | Sort by a text attribute: not worth it, no client asks |
| 15 Batch writes slow beside a search | P23 | |
| 16 Text cannot be patched | P13 (message), P61 on request | Reference API rule (`reef/writes.py:80-86`) |
| 17 No groups by month | P13 (message), P52 (extension) | The SDK type has no such unit |
| 18 No order for groups | client | Reference rule; 10,000 groups fit one response |
| 19 One request cannot span namespaces | client, after P11/P21/P14 | Not in the reference API; parallel requests become cheap |
| 20 Results end at row 10,000 | client; P13 (message says how to page) | Reference limit |
| 21 Misspelled attribute in a filter is no error | P13 (warning header), P52 (strict setting) | Cannot be an error by default: write conditions name attributes no document has yet |
| 22 Six unhelpful messages | P13 | |
| 23 Nothing says a query will scan | P21 | |
| 24 No retry hint on 429 | P11 | |
| 25 Database 4 to 12 times the data | P51; P64 on evidence | |
| 26 Memory | P15 (filter-write scan), P32 (vector queries), memory gauge in P15 | A per-request memory budget: P32 guard |
| 27a Proxy ignored | P14 | |
| 27b One failed provider request discards the write | P14 | Retries per part; the vector memory makes a client retry cheap |
| 27c Reason lost | P14 | |
| 27d Fixed 15 s limit | P14 | |
| 27e Same query text embedded per request | P14 | |
| 27f Equal texts embedded one by one | P14 | |
| 27g BM25 and ANN fail together in a multi-query | not worth it | One status per request in the reference API; with P14 failures are rare; the client can send BM25 separately |
| 27h Unchanged row embedded again | P14 (memory); digest table P65 on evidence | |
| 27i New connection per provider call | P14 | |
| 28 SDK retries writes six times | client; P11 (server says when a retry cannot help) | SDK behaviour |
| 29a No rank fusion in the server | obsolete; recipe in P13 | It exists: a multi-query with `"rerank_by": ["RRF", {"rank_constant": ..., "weights": [...]}]` (`reef/query.py:465-498`, `:540-541` (re-opened); `COMPATIBILITY.md` rows 331 and 332, verified). The application's extra weight (share of query words in the row, cubed) is not expressible by it and stays in the client |
| 29b No limit on the vector distance | P52 (extension `max-distance`) | Not in the reference API as far as the pinned copy shows (not verified against the hosted service). Until then the client drops rows; after P32 only the page's documents are read, so the dropped rows cost little |
| 29c General passages are near every query | client | A property of the embedding model and of the application's passages, not of the engine; the application can request the vectors with `include_attributes` |
| 22, seventh row (added late; N1): vector search on the embedding source attribute with a ready vector answers "query vector dimension does not match stored vectors" | P13 | `reef/models.py:303-322` maps the source attribute to its vector attribute only for an `Embed` value; a literal vector keeps the source name and `reef/ranking.py:312-315` compares its length with a string (both re-opened) |

### 2.2 `docs/history/REVIEW-2.md`, items open or partly fixed (56 rows)

| Item (short title; line of its status in the review) | Outcome | Reason or note |
| --- | --- | --- |
| Pinned namespaces have no bound of their own (59) | P43 | Pinned, indexed namespaces go through the index and the normal gate accounting |
| No first-come order in the gate (67) | P11 | |
| Slot weights: aggregates and recall cost 1 (75) | not worth it | After P22 an aggregate is cheap; recall is a debug route |
| Abandoned queries still run (91) | P11 | |
| Extra connection per query for the pin flag (99) | P15 | Pin flags are remembered in the process, read again after any committed write (see P15 item 5) |
| `In` over the cap scans; linear test per row (137) | P12 (set lookup), P21 (no cap in the predicate) | |
| `explain_query` and metadata never reflect index use (146) | P21 | |
| Published recall from a planted corpus (175) | P32 (threshold by measurement) | Stays documented above the threshold |
| Exact kNN memory scales with concurrency (194) | P32 | |
| Reference comparison measures transient state (208) | not worth it | Benchmark of another system |
| Filtered ANN recall@100 about 0.88 (224) | P32 below the threshold; P66 above, on evidence | |
| Throughput is one core (238) | P21, P22, P31; P45 on evidence | |
| `/_debug/recall` decodes the namespace (256) | not worth it | Debug route, bounded and under the global cap |
| No memory budget, no cancellation (432) | P11, P32 | |
| Deleted data never frees disk (457) | P24 | Mostly obsolete; filter deletes remain |
| Backfill and recovery before the port opens (478) | obsolete as written; rest in P41 | Runs on a thread (`reef/api.py:299-301`); the single-transaction rebuild remains |
| Observability gaps (505) | P15, P14, P21, P24 each add their metrics | Mostly obsolete |
| Index command line `rebuild` holds the write lock (544) | P41 | |
| Maintenance runs inside the triggering request (584) | P24 | |
| Exact kNN loads the whole vector column (600) | P32 | |
| BM25 with a broad filter scans (636) | P31 | |
| Composite BM25 cannot stream (644) | P31 (statistics from postings) | |
| Text option change reindexes in one transaction (652) | P42 | |
| Selective filter plus 21 terms scans (660) | P12 | |
| Stemming slow and not remembered (668) | P12 | |
| Streaming cost linear in postings (676) | not worth it now | 33 ms for a sentence at full scale; pruning needs a new postings format (P67 on evidence) |
| Legacy v1 query never uses the text index (684) | not worth it | Only the 0.1.x SDK reaches it |
| Requests the reference treats as invalid answer 200: offset on grouped aggregations, a limit on an ungrouped one, unknown keys in `Saturate`/`Decay`, BM25 length in code points (386) | not worth it | Kept by design and documented; the two confirmed parts were fixed. Row added by the review of this plan |
| No work budget; runs after disconnect (730) | P11 | |
| Legacy GET export loads the namespace (738) | not worth it | Legacy route, under the global cap |
| A writer blocks writers of other namespaces (762) | P15, P23, P24, P42 | |
| Pending operations re-run at start (770) | obsolete | `reef/maintenance.py:83-93` |
| Database file created world-readable (794) | P15 | Create with mode 0600 when the file does not exist |
| Import cycles hidden by local imports (818) | not worth it separately | P21 must not add one |
| `models.py` mixes provider client and search entry (826) | P14 | The client moves to its own module |
| Equivalence helper catches every exception (866) | P02 | Must be fixed before any differential test is trusted |
| Settings read in several modules (874) | not worth it separately | New settings use `config.env_int` |
| `create_app` is one long function (882) | not worth it separately | P43 and P11 extract the search path |
| Dense-vector regex written four times (890) | not worth it | |
| Rank-expression shape checks copied (898) | not worth it | |
| Three conventions for "not applicable" in planners (906) | P21 | The plan record gives every planner one way to decline, with a reason |
| `text_index.select` nested flags (914) | P31 | Restructured when the filtered path is added |
| Unnamed numeric limits (930) | not worth it separately | New limits are named |
| `writes.apply` mutates the caller's schema (938) | P15 | The two phases need a pure plan step |
| `Store.write` does eight jobs (946) | P15 | Split into plan and persist |
| Missing docstrings (954) | not worth it separately | New code is documented |
| `operations.complete` handles two job kinds (962) | not worth it | |
| Test layout and names (970) | not worth it | New tests are named after what they test |
| Planner fallbacks swallow `ValueError` silently (986) | P21 | A fallback records its reason in the plan |
| Fetch-by-key implemented twice (994) | P51 | One decode function for bodies |
| Private names imported across modules (1002) | not worth it | |
| Test-only hooks in production classes (1010) | not worth it | |
| Dead helpers (`tokenize_positions`) (1018) | not worth it | |
| Wall-clock assertions in tests (1026) | P02 | Only where they make the gate flaky |
| Additive migrations hand-rolled twice (1034) | P15 | One helper, used by the revision table and later columns |
| Long older functions (1042) | not worth it | |

### 2.3 `docs/history/REVIEW-FINDINGS.md` (38 rows)

Still applying or not verified (14 rows):

| Finding | Outcome | Reason or note |
| --- | --- | --- |
| Every BM25 clause tokenizes the whole corpus on the scan | P31 | `reef/ranking.py:196` |
| `In`/`NotIn` linear in the operand list per row | P12 | `reef/filters.py:182-186` |
| Query vector not rounded to stored precision | P32 (check first) | Not verified; the vector stubs rely on stored and query precision being handled in one place |
| Stop-word lists larger than the reference's | P42 follow-up, on request | Changes what is indexed; needs the background builder |
| `ContainsTokenSequence` ignores positions across removed tokens | not worth it now | P31 keeps the behaviour identical on its new path; positions need a new postings format |
| Highlight word pattern differs from the tokenizer | not worth it now | Not verified |
| Fuzzy highlight cost on repetitive text | not worth it now | Not verified; bounded by the deadline |
| Highlight sentence splitting is ad hoc | not worth it now | Not verified |
| Token filters with zero tokens match nothing | not worth it now | Not verified against the hosted service; P22 keeps today's result |
| Sub-word matching of `word_v3`/`word_v4` tokens | not worth it now | Not verified |
| `ascii_folding` over-folds through NFKD | not worth it now | Still applies (`reef/text.py:88`); changing it changes what is indexed |
| Large gzip body: write routes accept 512 MB without a container limit | P15 | Lower default with a setting; queries are already bounded |
| Copy into a pre-created namespace replaces its creation time | not worth it | The pin is kept today (`reef/store.py:520`, `:538-539`) |
| `max_token_length` measured in bytes | not a defect | The reference says bytes (not verified again for this plan) |

Obsolete in today's code (24 rows; evidence in parentheses): untyped empty array then a scalar (`reef/schema.py:582-583`); vector schema from metadata rejected (`reef/schema.py:224-229`, not verified by a run); duplicate ids accepted (`reef/writes.py:118-122`); long strings after enabling `filterable` (`reef/store.py:673-687`; its cost under the lock goes to P42); attribute limit bypassed (`reef/writes.py:263-268`); async copy stranded (`reef/operations.py:248-283`); reader lock across a cold pinned scan (`reef/readers.py:200-217`); released snapshot re-installed (`reef/readers.py:214`, `:227`); async results outlive deletion (`reef/api.py:509-511`); `ForEachUnique` cross product unbounded (`reef/query.py:248-271`); 500 for arithmetic over a non-numeric attribute (`reef/ranking.py:374-378`); 500 for `Min`/`Max` on a sparse attribute (`reef/query.py:165-167`); `Dist` on a datetime with missing rows (`reef/ranking.py:379-395`); ascending order puts nulls last (`reef/ranking.py:440-446`); reversed `Product` rejected (`reef/ranking.py:368-369`); `["Count", "attr"]` rejected (`reef/query.py:155`); quadratic highlight pattern (`reef/highlight.py:27`); small gzip body stalls queries (`reef/api.py:59-112`); legacy routes reject old SDK payloads (`reef/legacy.py:76`, not verified by a run); legacy query ignores `rank_by` (`reef/legacy.py:83-91`); provider calls before validation (`reef/models.py:515-520`); write-only grant reads through conditions (`reef/access.py:14`); malformed provider responses give 500 (`reef/models.py:100-109`, `:185-198`); async operation stays running after a lock timeout (same fix as above); legacy delete answers `OK` (`reef/api.py:514`). That is 25 names for 24 findings because the stranded-operation fix closes two of them.

### 2.4 Vector index review, open items in `docs/history/PLAN.md` (8 rows)

| Item | Outcome | Reason or note |
| --- | --- | --- |
| k-means inside the write transaction | obsolete; rest in P24 | Training runs outside the lock (`reef/ivf.py:241-275`) but still on the request's thread |
| Indexed sharded namespaces lose the one-shard memory bound | not worth it now | Fallback scans omit vector text since round r8; re-measure after P32 |
| Rebuild holds a namespace in one write transaction | P41 | |
| Branching copies the whole vector table | P64 on evidence | Sharing would need vectors keyed by payload |
| A filter that raises only on some rows answers 200 on the index path | obsolete | `candidate_safe`, `reef/filters.py:28-42`; P21 keeps the rule |
| Read transaction open across provider calls | P43 | |
| `$dist` differs in the last bits above 8,192 dimensions | P12 | The vector planner declines such columns for euclidean distance |
| A mistyped `--db` creates an empty database | obsolete | `reef/index_cli.py:17-21` |

### 2.5 Independent reviews, hand-off, performance notes and two items without a row (18 rows)

| Item | Outcome | Reason or note |
| --- | --- | --- |
| Review 5, 1: latency gate unreliable | P01 | Already replaced by medians with margins; P01 runs it for the first time on the hosting service |
| Review 5, 2: a count can outlive the deadline | P11 | The interrupt hook stops a running statement |
| Review 5, 3: ANN median rose 0.7 ms | not worth it | Not reproduced in process |
| Review 5, 4: test gaps (two namespaces, encrypted count, BM25 ties) | P02 | |
| Review 5, 5: `PERF.md` numbers not traceable | P01 | Every gate run commits its output under `docs/reports/` |
| Review 5, 6: CI job details | P01 | |
| Review 5, 7: base runs collapsed 4 times in 18 | P01, P11 | Same mechanism as finding 1; the sweep records context switches |
| Review 5, 8: an invalid query scans twice before 400 | P44 | Validation before the first read, checked by the plan record |
| Review 3: common terms with broad filters stay on the scan | P31 | |
| Hand-off 1: upgrades, disk exhaustion on disposable volumes | P24 (full-volume test), P41, P51 (upgrade tests) | |
| Hand-off 2: recall above the exact threshold; memory for ties and filters | P32 | |
| Hand-off 3: text fallbacks, write budgets, wide requests starve | P31, P15, P11 | |
| Hand-off 4: container build and graceful stop | P01 | |
| Hand-off 5: code quality and matrix | P13 (matrix), rows of 2.2 | |
| `PERF.md` r8: pinned namespaces decode everything on the first read | P43 | |
| `PERF.md` r9: sorts the index cannot follow | P22 (negations, two keys), P44 (`limit.per`) | Text attributes: not worth it |
| `docs/history/PLAN.md`, known gaps: tokenizer parity with the analyzer the reference publishes; no object storage, replication or several nodes | P68 on request (tokenizers); out of scope (the rest) | A tokenizer change alters what is indexed and needs the background builder of P42; a single instance is the owner's choice. Row added by the review |
| `docs/history/REVIEW-2.md` line 445, fixed with a residue: overlapping long readers can keep the write-ahead log from being truncated | P11, P24 | Queries get shorter and are cancelled; the worker of P24 adds steady small writes, so P24 exports the log size as a gauge and its test holds a reader open across builder steps. Row added by the review |

### 2.6 `COMPATIBILITY.md`, partial and missing rows (12 rows)

| Row (line) | Outcome | Reason or note |
| --- | --- | --- |
| 112, 409 while an index is building (missing) | P42, stays a documented difference | Reef answers from the old index or the scan instead of 409 |
| 216, cross-region copy (missing) | not worth it | One instance has one region |
| 113, write backpressure (partial) | not worth it | Keep |
| 153, CJK tokenizers (partial) | not worth it | No reference output to compare with |
| 196, customer-managed encryption (partial) | not worth it | Local key file |
| 215, cross-organisation copy (partial) | not worth it | |
| 223, pinning replicas (partial) | P43 | Stays partial (threads, not replicas) |
| 244, eventual consistency (partial) | not worth it | Stronger than asked |
| 256, kNN requires filters (partial) | not worth it | Setting exists |
| 272, `Dist` on a datetime (partial) | not worth it | Hosted behaviour unknown |
| 356, `index` status (partial) | P13 now (the row is stale: `reef/api.py:126-130` reports `updating`), P42 makes it meaningful | |
| 361, v1 metadata names (partial) | not worth it | SDKs use v2 |

---
## 3. Work packages

Conventions for every package.

- **Lanes.** Each round has two lanes, A and B, each worked by one implementer. A lane's packages are done in the order listed. "Files" lists every file the package may change; within one round the two lanes never share a file. A file that is not listed must not be touched; if a package turns out to need one, stop and ask.
- **Switch.** Every new read path is guarded by a name in `index_settings.disabled` (a set in `reef/config.py`, empty by default, added by P02). With its name in the set, the path is skipped and the request takes exactly the path it takes today. The differential tests use this.
- **Fallback rule.** A new path either answers completely or declines before it has changed any state or accounting; a declined request takes today's path. A path never "tries and patches up". Every decline records its reason in the plan record (P21).
- **Entry rule.** A new read path is entered only after today's code for the same request has declined (returned `None` or raised its fallback). It is never placed in front of, or instead of, a branch that answers some requests today: that branch runs first and unchanged, and the new path is its `except`. This keeps the path and the accounting of every request that is fast today.
- **Thresholds are settings.** Every numeric threshold of a new path (chunk sizes, tie bands, estimates, paging sizes, the 2% overlay) is a member of `index_settings`, as the existing ones are (`reef/config.py:37-54`), so the differential tests can shrink them until namespaces of a few hundred documents cross every boundary. *As built:* the thresholds of the new paths are constants of their modules (`walk.py`, `counts.py`, `predicate.py`, `source.py`, `text_index.py`, `vector_cache.py`), and `tests/differential.py` shrinks them there, all but `source.READ_COST`, `predicate.MAX_PARAMETERS` and `vector_cache.LOAD_ROWS`. Moving them into `index_settings` is open (finding M1).
- **Accounting rule.** `billing.billable_logical_bytes_queried` and `performance.exhaustive_search_count` come from `IndexedSource.size` and `.examined`. A request keeps the accounting of the path that answers it today: a request that scans today calls `account_scan()` (`reef/source.py:367-371` (re-opened)) on its new path, and a request that is billed by the documents it fetched keeps being billed for exactly those documents. This keeps the 207 locked responses in `benchmarks/read_perf/responses.json` byte-identical. Whether a query scanned is told by the plan record, not by these counters. Two consequences the review made explicit. (1) `_few_candidates` (`reef/source.py:257-268`) is never extended: its candidates are billed one by one, which is why ranges are kept out of it today (`reef/attributes.py:213-222`); new candidate sources go into `_matching` (`reef/source.py:335-350`), which is billed as a scan. (2) The only requests whose accounting changes are those that P12 rewrites into a request that is already answered from the index today (a single-child `And` becomes its child; an `In` list takes the stream of an `Eq`; a filter with many terms takes the existing filtered path): they take the accounting of that existing path. They are listed in P02's table of differences, and none of them is among the locked shapes (`benchmarks/read_perf/shapes.py` has no single-child `And` and no BM25 with `In`; checked by reading, the lock itself holds only hashes).
- **Proof of equality.** For each new path: the argument why it returns what the scan returns, then the differential test (P02) with the listed adversarial inputs. A package is not done while any differential run differs.
- **Size.** S is up to 2 working days, M 3 to 6, L 7 to 12, for one implementer including tests.
- **Abandon.** Each package names the measurement that would make us stop and what happens then.

### Round 0: measure, and arm the gates

#### P01 (lane A). Baseline, missing benchmark shapes, concurrency sweep, container and latency jobs

*Goal.* Every acceptance number of this plan has a script that measures it and a recorded "today" value on an idle host. Acceptance: the committed baseline reproduces the "full" column of findings 1, 2, 3, 4, 6, 7, 9, 10, 14 and 15 within a factor of two (the findings were taken on a busy machine), and the container job is green.

*Design.*
1. `benchmarks/generate.py`: a corpus named `chat` with the shape of the probed namespace: 67,764 documents (and a 6,750 variant), 40 channels of unequal size, 200 authors, a `ts` datetime, `month`, `kind`, `thread_id`, an array `participants`, a text of 5 to 40 words from a skewed vocabulary, and a 512-dimension float32 vector; a second vector variant in which a third of the documents repeat one of 50 texts (and therefore vectors), to reproduce the tie case of finding 6. No file of the Shoal application is read.
2. `benchmarks/read_perf/shapes.py`: one named shape per measured row: `newest_in34`, `bm25_sentence`, `bm25_sentence_in34`, `bm25_two_common_in34`, `bm25_and_single_eq`, `bm25_and_two_eq`, `word_newest_in34`, `word_rare_newest_in34`, `phrase_newest_in34`, `word_count_in34`, `word_count_per_channel`, `word_count_distinct`, `bm25_prefix`, `fuzzy_filter`, `bm25_highlight`, `bm25_per_thread`, `bm25_decay_in34`, `bm25_boost_in34`, `multi_four_counts`, `group_person_in34`, `group_person_month_in34`, `group_day_in34`, `count_distinct_in34`, `group_array_in34`, `newest_notcontains`, `order_two_keys`, `ann_10`, `ann_10_in34`, `ann_100_ties`, `ann_20_one_channel`. Each shape adds one entry to the locked responses once its package lands (never before, so the lock always describes behaviour that is tested).
3. New `benchmarks/read_perf/sweep.py`: 1, 2, 4 and 8 closed-loop clients for 5 s each over `newest_in34`, one-word BM25, `bm25_sentence_in34`, `group_person_in34` and `ann_10`; under `REEF_MAX_CONCURRENT_QUERIES` of 1, 2, 4 and 8. It records answers per second, p50, p99, the number of 429 answers, process CPU seconds and the voluntary and involuntary context switches read from `/proc/<pid>/status` before and after. Option `--abandon n`: start n requests of `word_count_in34`, close their connections after 50 ms, then time one-word BM25.
4. New `benchmarks/write_perf.py`: on a copy of the `chat` namespace, (a) `delete_by_filter` of one channel, (b) `patch_by_filter` of one attribute on one channel, (c) a delete of the older half by `ts`, (d) a schema change to `ascii_folding: true`, each while a second client posts one row per 100 ms to another namespace; it reports the request time and the slowest and median post. (e) 5,120 rows in batches of 256 with and without one client repeating `bm25_sentence`. Each of (a) to (d) is run once with and once without a searching client, because the findings mixed the two effects.
5. `.github/workflows/reef.yml`: a manual trigger for the existing `read-performance` job; a new job `docker-smoke` for the root `Dockerfile` and `compose.yaml` (build, `docker compose up --wait`, write and query, `docker compose stop` within the grace period, no write-ahead log with content left, start again and read the data, and `python -m pytest -q tests/test_api.py` inside the image).
6. Run all of it once on an idle four-core host at commit `08db7a8` and commit the raw outputs to `docs/reports/r10/baseline/`.

*Files.* `benchmarks/generate.py`, `benchmarks/read_perf/shapes.py`, `benchmarks/read_perf/sweep.py` (new), `benchmarks/write_perf.py` (new), `benchmarks/README.md`, `.github/workflows/reef.yml`, `docs/reports/r10/**` (new).

*Tests.* `tests/test_benchmarks.py` stays green (it is in lane B's tree but is not edited; if a new shape needs a line there, lane B adds it).

*Abandon.* If the idle-host baseline does not show the collapse of finding 1 (four clients below a quarter of one client), stop and report before Round 1: the order of the plan rests on it.

*Size.* M. *Depends on.* Nothing. It cannot run on the shared machine while it is used for filming.

#### P02 (lane B). Differential harness and repair of the tests the plan relies on

*Goal.* One command proves that a fast path equals the scan. Acceptance: `REEF_DIFF_QUERIES=20000 python -m pytest -q tests/test_differential.py` passes at `08db7a8`, and fails when a deliberate fault is planted (the package includes three planted-fault checks: a path that ignores the namespace name, one that drops ties, one that returns a superset).

*Design.*
1. `reef/config.py`: add `disabled=set()` to `index_settings` (`reef/config.py:37-54` (re-opened)). No other change.
2. `tests/differential.py`: a seeded generator of namespaces and requests.
   - Namespaces: 0 to 400 documents; attributes of every filterable type; nulls and missing attributes; arrays with repeated and with no elements; equal values across many documents (ties); strings longer than 256 bytes (they have no attribute posting, `reef/attributes.py:23-24` (re-opened)); uint values of 2**63 and above; ids that are integers, strings and UUIDs, including strings whose text order differs from numeric order ("10", "9"); non-ASCII keys; text with stemming, stop words and `ascii_folding` variants; vectors of each element type with duplicates and zero vectors; some documents deleted, patched and re-upserted; one branch of the namespace; one second namespace in the same database with overlapping ids.
   - Requests: built from shape families (`ordered`, `count`, `group`, `bm25`, `bm25_filter`, `word_filter`, `prefix`, `formula`, `vector`, `vector_filter`, `per`, `highlight`, `multi`), each with random filters over all operators, limits, offsets, and invalid variants that must produce the same error.
   - Runner: every request is sent through the HTTP app three times: with `REEF_INDEX=0` (the oracle), with the index and every new path disabled, and with everything enabled. The three response texts must be equal after zeroing `server_total_ms` and `query_execution_ms`, for 200 answers and for errors alike. The first run is exempt from the two accounting fields only for shapes listed in an explicit table of "differs today".
   - Deadline pass: the same requests with a deadline of 1 to 5 ms; each answer must be either the oracle's answer or 503, never different rows.
   - `REEF_DIFF_SEED` and `REEF_DIFF_QUERIES` (default 300 per family in the normal suite) select the run; a failure prints seed, family and request.
3. `tests/test_index.py`: the index-against-scan helper catches every exception (review item, line 866 of `docs/history/REVIEW-2.md`). Change it to compare status and message of both paths, so a query that fails on both sides with different errors, or on one side only, fails the test.
4. `tests/test_count_read.py`: add a count with two namespaces in one database, a count on an encrypted namespace, and a BM25 page with score ties across the page boundary (gaps named in `docs/history/INDEPENDENT-REVIEW-5.md`, finding 4).
5. Replace wall-clock assertions that fail under load with counters, only where P01's CI runs show them flaky.
6. Additions from the review. (a) The oracle run with `REEF_INDEX=0` goes through the reader cache and reports `cache_hit_ratio` and `cache_temperature` that change from the first to the second read (`reef/api.py:599`, `:625-626`); the comparison zeroes these two fields for that run. The index is switched off for queries only: a write with `REEF_INDEX=0` drops the index (`reef/index.py:128-131`). (b) Each family runs twice: with the default thresholds and with every threshold of `index_settings` shrunk (chunks of 3, a tie band of 4, an estimate limit of 5, paging of 7), because with at most 400 documents no default threshold is ever crossed. (c) The generator also produces: `["And", []]` and `["Or", []]`; `In` and `ContainsAny` with an empty list; ids, attribute values and tokens that contain U+0000, quotes, backslashes, U+D7FF, U+E000 and characters outside the basic plane; float group values 0.0 and -0.0; arrays that are empty, null, and made only of strings over 256 bytes; a filter write whose limit is reached exactly and exceeded by one.

*Files.* `reef/config.py` (the one line), `tests/differential.py` (new), `tests/test_differential.py` (new), `tests/test_index.py`, `tests/test_count_read.py`.

*Abandon.* None; without this package no later package can be accepted.

*Size.* M. *Depends on.* Nothing.

### Round 1: what needs no new mechanism

Lane A (request path): P11, then P16, then P12, then P13. Lane B (provider and writes): P14, then P15.

#### P11 (lane A). Cancel on disconnect, interruptible statements, first-come admission, retry hints

*Goal.* Work ends when nobody waits for it, and a refused client is told when to come back. Acceptance, measured with `sweep.py --abandon 5` at full scale: one-word BM25 after five abandoned requests takes at most twice its time alone (today 58 ms against 6.0 s). With eight one-slot clients running, a 16-slot multi-query is admitted within the admission wait in 20 of 20 tries (0 of 3 in the review). A count under a 5 ms deadline on 50,000 documents answers 503. A statement that runs 2 s inside SQLite is not slowed by more than 5% when three other clients run Python-heavy queries beside it (this is the number a callback-based design would miss).

*Cause lines.* The route awaits a worker thread and nothing links it to the connection (`reef/api.py:407-415` (re-opened)); the only stop condition is the clock, checked between rows (`reef/deadline.py:61-76` (re-opened)); the access middleware sees the disconnect but only records it (`reef/metrics.py:241-247` (re-opened)); the gate admits whoever fits when woken (`reef/admission.py:48-54` (re-opened)); the 429 handler returns a body only (`reef/api.py:368-371` (re-opened)), unlike write backpressure three lines above it.

*Design.*
1. `reef/deadline.py`: a second context variable holding a `threading.Event` ("cancelled"). `check()` raises a new `QueryCancelled` when it is set. New `guard(db)` registers the connection of this query with a *watchdog* and returns a handle to unregister it. The watchdog is one daemon thread with a heap of (deadline, connection, cancel event); it sleeps until the nearest deadline or until woken, and calls `connection.interrupt()` on a registered connection whose deadline has passed or whose event is set. `interrupt()` may be called from another thread and aborts the running statement with `sqlite3.OperationalError: interrupted`. Every transaction has a connection of its own (`reef/store.py:369-376` (re-opened by the review)), so an interrupt can only hit the query it is meant for; registration and unregistration take one lock, the watchdog interrupts under the same lock, and a connection is unregistered before it is closed, so a late interrupt never reaches another statement. New context manager `interruptible()`: converts the error into `QueryTimeout` or `QueryCancelled` according to which condition holds, and re-raises any other `OperationalError` unchanged. The first version of this plan used `set_progress_handler` instead. The review rejected it: the handler is a Python callback made from inside `sqlite3_step`, so a statement would have to take the interpreter lock every few thousand instructions, which is the hand-over this plan removes; with other threads running Python, each callback can wait for a whole switch interval.
2. `reef/metrics.py`: the watcher that sets `disconnected` (`:241-247`) also sets the request's event and wakes the watchdog. The event is created by the middleware and stored in the ASGI scope under `reef.cancel`.
3. `reef/api.py`: `run_query` takes the event from the request scope, installs it in the context before `to_thread.run_sync`, and checks it once more after the execution slot is obtained and before the query starts (a request that waited for a slot while its client left does no work). `search_admitted` calls `deadline.guard(db)` right after the transaction is opened (`:583`) and wraps the query in `deadline.interruptible()`. `QueryCancelled` gets a handler that returns an empty 499-style response; the access log already writes such requests as `disconnected`.
4. `reef/admission.py`: `QueryGate` keeps one first-in-first-out queue of waiters per namespace; a waiter is admitted only when it is at the head and fits. The wait limit is unchanged. Pinned namespaces are unchanged. A request with a wait limit of 0 never enters the queue: it is admitted at once if it fits and no one waits, else refused. The attribute `_active` keeps its name and meaning, because the Lean comparison builds the gate with `timeout=0` and reads `gate._active` (`scripts/check_refinement.py:73-105`).
5. `reef/api.py`, exception handlers: a helper that copies `exc.headers` (a dict, optional on any exception) onto the response. `QueryBusy` carries `Retry-After: 1`, `retry-after-ms` of the admission wait plus a random 0 to 400 ms, and `x-should-retry: true`. `QueryTimeout` raised while the query was executing carries `x-should-retry: false` (a repeat does the same work again); a timeout while waiting for a slot carries none. P14 and P15 set `headers` on their own exceptions and need no change in `api.py`.

*Fallback, equality.* No answer changes: a cancelled request has no reader, and a statement interrupted by the deadline answers 503 as the row loop does today. The Lean model of the gate covers admission decisions without waiting; `scripts/check_refinement` must pass unchanged (2,187 traces). The 207 locked responses hold only the statuses 200, 400, 401 and 404 (counted by the review), so the new 429 headers touch none of them.

*Files.* `reef/deadline.py`, `reef/metrics.py`, `reef/api.py`, `reef/admission.py`, `tests/test_admission.py`, new `tests/test_cancellation.py`.

*Tests.* Disconnect in the middle of a scan: a counter of documents read stops rising within 50 ms and the slot is free again. Disconnect while waiting for a slot: the query function is never entered. A long single statement (unfiltered count over a large table with a 5 ms deadline): 503. Queue order: the starvation case above. Headers on both 429 messages and on the timeout. The deadline pass of P02.

*Abandon.* If registering with the watchdog raises the p50 of any of the five benchmark operations by more than 3% (two lock operations and a heap push per query; not expected), register only queries that have run longer than 50 ms, from the row loop's existing `check()`.

*Size.* M. *Depends on.* Nothing.

#### P16 (lane A). Keys cross the SQLite boundary as one value on the paths that exist today

Added by the review. It is the smallest change that attacks the measured cause of finding 1, it needs no planner change, and the later packages depend on it.

*Goal and acceptance* (full scale, `sweep.py`). `newest_in34`: 40 requests from four clients cause fewer than 20,000 voluntary context switches (today 1.36 million) and four clients together get at least half the answers per second of one client (today a fiftieth). One-word BM25 without a filter: four clients get at least the answers per second of one (today 81 against 225). Every response is byte-identical.

*Cause lines* (all re-opened by the review). Each of these loops takes one row per step from SQLite, and the `sqlite3` module releases and takes back the interpreter lock for every step (`fetchmany` and `fetchall` step per row too, as the planning measurement showed): `_Planner.lookup` (`reef/attributes.py:159-165`), which `matching_keys` uses with a budget of 500,000 and which `_few_candidates` runs for every filtered query before any other planner, up to 1,025 keys per operand (`reef/source.py:235`, `:257-268`); `Reader.keys`, `absent_keys` and `values` (`reef/ordered.py:206-213`, `:220-228`, `:230-234`); `attributes.values` and `unposted_keys` (`reef/attributes.py:274-294`); the posting readers `_lookup`, `_postings_by_key`, `_single_term_winners`, `_posting_batches` and `_documents` (`reef/text_index.py:163-181`, `:196-201`, `:281-285`, `:303-317`, `:232-245`); the key list of `_aggregate_rows` (`reef/source.py:428-429`).

*Design.* New module `reef/bulk.py` (about 40 lines): `keys(db, sql, params)` runs `SELECT json_group_array(key) FROM (<sql>)` and decodes it with `json.loads`; `columns(db, sql, params, names)` does the same for several columns with one `json_group_array` per column in the same statement (the aggregates of one statement see the rows in the same order; the helper asserts equal lengths). A statement that may return more than `index_settings.bulk_page` (50,000) entries is paged by key range. The helper keeps the order of the inner statement, including `ORDER BY` and `LIMIT`. Then each loop above reads through the helper; nothing else in those functions changes. The ordered walk (`Reader._walk`, `reef/ordered.py:236-244`) stays a row cursor: it stops after about a page of rows, and reading ahead would cost more than it saves. At start, `bulk` runs a self-test on an in-memory database: a string containing U+0000, a quote, a backslash and a character outside the basic plane must survive the round trip. If it does not (older SQLite releases treat text in JSON functions as ending at the first zero byte; not verified for the release in the container image), the helper falls back to row transfer and logs it once, and P01's container job reports which form is in use.

*Fallback, equality.* The helper returns the same values in the same order as the row loop it replaces; the callers are unchanged. The deadline is checked before and after each paged statement, and P11's watchdog interrupts a statement that runs too long.

*Files.* `reef/bulk.py` (new), `reef/attributes.py`, `reef/ordered.py`, `reef/text_index.py`, `reef/source.py`, new `tests/test_bulk.py`.

*Tests.* For random tables: helper output equals the row loop, with the paging size shrunk to 7; keys with every character class of P02 item 6; an empty result; a `LIMIT` inside the statement; the fallback form forced. The whole existing suite and the locked responses unchanged.

*Abandon.* If `newest_in34` under four clients does not improve at least fivefold, row transfer is not the main cause: stop and report before P21, whose design rests on the same assumption.

*Size.* S. *Depends on.* P11 (a statement that returns 500,000 keys as one value has no row loop that could check the deadline).

#### P12 (lane A). Planner admissions that are pure rule changes

*Goal and acceptance* (full scale, shapes of P01): `bm25_and_single_eq` within 20% of the bare `Eq` (40 ms; today 10.0 s). `bm25_sentence_in34` at most 1.5 s through item 8 (today 10.5 s; the application's 34 separate `Eq` queries take 0.95 s). `bm25_highlight` at or below 40 ms (today 10.2 s). `fuzzy_filter` at or below 0.7 s (today 1.4 to 1.8 s). A 30-term query with a filter matching 1,000 documents fetches at most 1,000 documents (today it scans).

*Design*, one item per rule; each has its own name in `index_settings.disabled`.
1. `normalise`: for planning only, `And`/`Or` with one child is its child, and `And` directly inside `And` is flattened. One helper in `reef/attributes.py`, applied at the top of `filter_keys`, `matching_keys` and `scalar_equality_keys` (`reef/attributes.py:226-253` (re-opened)) after the original filter has been compiled and checked. The engine still compiles and applies the original filter. Equality: `all()` over one child equals the child (`reef/filters.py:72-73`); errors are raised by the compile of the original, first, as today. An `And` or `Or` without children is left alone (it is constant true or false). Accounting: the rewritten request takes the accounting of the request it is rewritten into (accounting rule, consequence 2).
2. `computed-page`: every planner declines any request with `compute_attributes` (`reef/text_index.py:471-476`, `reef/attributes.py:220` (re-opened), `reef/ann.py:204-210` (re-opened), `reef/source.py:393` (re-opened)). They decline because a computed BM25 expression needs corpus statistics. `Highlight` needs none (it ranks the fragments of one document against each other, `reef/highlight.py:310-315`) and `VectorDist` reads only the row. Replace the four tests by one function `needs_corpus(part)` that is true unless every computed expression is `Highlight` or `VectorDist`; and complete the page rows before the computed attributes are evaluated (today completion comes after, `reef/query.py:443-448`). Equality: the page is chosen by the same planner as for the plain query; the computed values are functions of the stored documents of the page (`highlight` ranks only the fragments of one row, `reef/highlight.py:310-315` (re-opened by the review)). Completion must add the highlighted attribute and any vector a `VectorDist` names even when the projection leaves them out: `complete` reads by `wanted(name)` (`reef/source.py:484-497`), so the function passed here is "projected, or named by a computed attribute", and the extra attributes are removed again before the row is returned. Accounting: these requests scan today, so the path calls `account_scan()` before it fetches.
3. `in-set`: `In`, `NotIn` test the operand list linearly for every row (`reef/filters.py:182-186`). For attributes of type string or UUID, where equality is plain equality (`reef/filters.py:124-129`), build a `frozenset` once at compile time. Other types keep the list.
4. `fuzzy-prefilter`: a text within `d` edits of the query contains at least one of `d + 1` disjoint pieces of the query unchanged (the highlighter already relies on this, `reef/highlight.py:174-180`). In the `Fuzzy` test (`reef/filters.py:419-444`), check those pieces with `in` first, on the same case-folded form the loop uses, and run the character loop only on texts that pass.
5. `term-budget`: `_lookup` charges the whole filter key set against the posting budget once per term (`reef/text_index.py:174-176`), so 1,000 keys and 21 terms exceed 20,000 and the query scans. Charge the postings actually read.
6. `stem-cache`: a bounded cache (65,536 entries) of stems per (language, word) around the stemmer call (`reef/text.py:74-80`, `:141-151`).
7. `wide-euclid`: the vector planner declines euclidean columns wider than 8,192 dimensions (`reef/ann.py:200-226` (re-opened)), where chunked and whole-matrix distances can differ in the last bits; they take the scan.
8. `in-stream` (added by the review; a stopgap for finding 2 that P31 supersedes). `scalar_equality_keys` (`reef/attributes.py:247-263`) streams the keys of one `Eq` in key order, and `_stream` ranks any such exact key stream (`reef/text_index.py:402-434`, reached at `:511-514`). Extend the function to `In` on a scalar attribute whose operands are all non-null and have postings: one statement `SELECT key FROM attrs WHERE name=? AND field=? AND value IN (...) ORDER BY key`, read through `bulk.keys`. Equality: a scalar attribute has one value, so a document has a posting under at most one operand and matches the `In` exactly when it has one; the stream is the exact match set in key order, which is all `_stream` requires. A null operand, an operand over the posting size, an array attribute or more than 1,000 operands decline. The cost stays linear in the number of matching keys (500 keys per statement and term), so this is the application's detour moved into the server, not the final answer.

*Files.* `reef/attributes.py`, `reef/text_index.py`, `reef/ann.py`, `reef/source.py`, `reef/query.py`, `reef/filters.py`, `reef/text.py`, and their tests (`tests/test_filters.py`, `tests/test_filter_properties.py`, `tests/test_highlight_limits.py`, `tests/test_r7_bm25_stream.py`).

*Tests.* Property: wrapping any generated filter in layers of single-child `And`/`Or` leaves the response text unchanged. Highlight family of P02 with filters and offsets, a `VectorDist` on a vector the projection excludes, and a request mixing `Highlight` with a computed BM25 expression (must take today's path). `in-set` against the linear form with nulls and mixed types. `in-stream`: BM25 with `In` against the scan for lists of 1, 2 and 40 operands, repeated operands, an operand no document has, score ties, and a list holding null (must take today's path). `fuzzy-prefilter`: it never rejects a text the full test accepts, for distances 0 to 2, both case settings, non-ASCII text, and case folding that changes the length of the text. Stems equal the uncached stemmer on a word list per language.

*Abandon.* Any item whose differential run differs and cannot be explained within a day is dropped and the others ship.

*Size.* M. *Depends on.* P02, P16 (same files, and item 8 uses the helper).

#### P13 (lane A). Messages, warnings, and stale documentation

*Goal.* Each request of finding 22 (and N1, and the limits of findings 17, 19 and 20) answers with a text that names the attribute or the rule. One test per message.

*Design.* Every text keeps today's wording as its beginning, so tests and clients that look for it still find it; the status never changes. Each message is raised at exactly one place, which the index path and the scan share.

| Today | Where | New text (the part after today's wording) |
| --- | --- | --- |
| `Invalid isoformat string: 'last week'` | `reef/filters.py:142` (same call at `reef/schema.py:448`, `reef/ranking.py:337-338`, `reef/aggregate_expr.py:46`) | ` for attribute 'ts': expected a date and time such as 2026-01-31T00:00:00Z` |
| `body must have full_text_search enabled` for an unknown attribute | `reef/ranking.py:36-38` | `: unknown attribute 'body'` |
| `Expected string value` | `reef/schema.py:461` through `reef/filters.py:150` | ` for attribute 'channel_id'` |
| `Fuzzy requires max_edit_distance thresholds` | `reef/filters.py:398` | `, for example [{"min_query_chars": 6, "distance": 1}]` |
| `Invalid Fuzzy threshold order or minimum` | `reef/filters.py:408` | `: min_query_chars must be at least 3 times (distance + 1) and increase` |
| `Query exceeded the REEF_QUERY_TIMEOUT_SECONDS limit; narrow the filters or ranking` | `reef/deadline.py:65` (re-opened) | Replace the advice, which is wrong for findings 2 to 4, by `; see explain_query for whether the query reads every document`. P21 later appends the recorded reason. This is the one text whose tail changes; search the tests for the old tail first. |
| `Query requires more than 16 slots` | `reef/admission.py:44` (re-opened) | `: a request can hold at most 16 queries, and a kNN query counts twice` |
| `Invalid date expression unit` | `reef/aggregate_expr.py:106` | ` 'month': expected second, minute, hour or day` |
| `offset must be an integer from 0 to 9998` | `reef/query.py:41-44`, `:89` | `; to read further, filter on the ranking attribute and repeat`. The same helper produces the `limit` text, which three tests compare as a whole (`tests/test_r9p_corrupt.py:41`, `tests/test_query_validation.py:145`, `tests/test_r9p_validation.py:187`): add the hint for `offset` only. |
| `cannot patch embedding source 'text'` | `reef/writes.py:80-86` | lane B's file: P15 adds `: upsert the whole row so that it is embedded again` |
| `query vector dimension does not match stored vectors` when the ranked attribute is not a vector (N1) | `reef/ranking.py:298-315` (re-opened) | Before the dimension check: if the attribute's type is not a vector type, raise `'text' is not a vector attribute` and, when its schema entry has an `embed` setting, add `; rank by its vector attribute 'embed_text'`. |

Unknown attribute in a query filter: `reef/filters.py:83-86` treats it as an attribute no document has. Keep the 200 and add a response header `x-reef-warnings: unknown-attribute=<name>` (set from a list that `reef/query.py` fills before the filter is compiled, `:424-426`), plus a counter on `/metrics`. Write conditions and filter writes are not touched.

Documentation in the same package: correct row 356 of `COMPATIBILITY.md` (the metadata reports `updating` with `unindexed_bytes` when the index is not valid, `reef/api.py:126-130`, tested at `tests/test_operability.py:54`), the introduction of that file, and the index format number in `HANDOFF.md` (the code has 6, `reef/index_meta.py:14` (re-opened)). Add a README section "Recipes" with the client recipes of section 6; each recipe names the round from which it is fast, because recipe 1 is a scan until P22.

*Files.* `reef/filters.py`, `reef/ranking.py`, `reef/schema.py`, `reef/aggregate_expr.py`, `reef/deadline.py`, `reef/admission.py`, `reef/query.py`, `reef/api.py` (the header), `COMPATIBILITY.md`, `HANDOFF.md`, `README.md`, `tests/test_query_validation.py`, `tests/test_r8_validation.py`, `tests/test_filters.py`, `tests/test_aggregate_expr.py`.

*Tests.* One test per row asserting the old beginning and the new part, through the index path and with `REEF_INDEX=0`. The error fixtures of `scripts/compat.py` compare status and a keyword category and must pass unchanged. The locked responses contain none of these texts (searched by the write-side analysis; search again).

*Size.* S. *Depends on.* P11 and P12 (same files, same lane).

#### P14 (lane B). Provider client: proxy, time limits, retries, reasons, kept connections, each text once

*Goal and acceptance*, against the stand-in provider of the application's probes and in tests with an in-process stand-in: a request through a proxy succeeds with `REEF_MODEL_PROXY=env` (today it fails in 0.03 s). With every eighth provider request failing, an index run of 23,982 rows needs no repeated write (today 14 writes repeated). 23,982 rows holding 9,993 distinct texts send at most 9,993 texts (today all, 430,508 tokens). The same query text sent to three namespaces makes one provider call (today three; 913 of 1,444 ms of a hybrid search). A provider answer of 401 reaches the client as `502 Embedding provider answered 401: <first 300 characters>` with `x-should-retry: false`, and is logged.

*Cause lines.* All provider traffic goes through `_post` (`reef/models.py:76-97` (re-opened)): an empty proxy map on purpose (`:84`), `timeout=15` as a literal (`:84`), one attempt, any HTTP error but 429 becomes `ModelUnavailable("Model request failed")` without reading status or body (`:96`), a new opener and connection per call. `pool.map` over the parts of a write ends at the first exception (`reef/models.py:201-205`). Inputs are sent as given (`:172-173`, `:258-260`); every upsert without a vector is embedded (`:252`); every request embeds its query texts (`:351-366`).

*Design.* New module `reef/provider.py` (standard library only) with a class `Client`, one instance per task (embedding, reranking); `reef/models.py` keeps the search entry point and calls it.
1. Settings, read with `config.env_int` so a bad value stops the start: `REEF_MODEL_PROXY` (unset: direct, as today; `env`: the environment's proxy variables; a URL: that proxy; redirects stay refused); `REEF_EMBED_TIMEOUT_SECONDS`, `REEF_RERANK_TIMEOUT_SECONDS` (default 15; for a query also capped by the time left until the query deadline); `REEF_MODEL_RETRIES` (default 2); `REEF_MODEL_ERROR_DETAIL` (default 1); `REEF_EMBED_CACHE_BYTES` (default 64 MB, 0 turns it off).
2. Retries: a part that fails with 429, a 5xx status, a timeout or a connection error is sent again after the provider's `Retry-After` or a pause of 0.2 s doubling, while the total stays inside the time limit. Finished parts of the same write are kept. A 4xx other than 429 is not retried.
3. Reasons: status and the first 300 characters of the provider's answer are logged and, unless switched off, put into the 502 text. For a 4xx the exception carries `headers = {"x-should-retry": "false"}` (P11's helper sends it).
4. Connections: a pool of `http.client.HTTPSConnection` objects per provider host, as many as `REEF_EMBED_CONCURRENCY`; a connection is handed to one thread at a time and dropped on any error.
5. Each text once: inside one call, equal inputs are sent once and the result copied to every position.
6. Vector memory: an in-process cache keyed by (model, dimensions, precision, document-or-query template, SHA-256 of the text), bounded by bytes, least recently used out first, filled by writes and by queries. The token count the provider reported is stored with the vector, and `performance.embedding_tokens` keeps reporting the tokens of the request's texts, cached or not, so no response changes and the model fixtures cannot see the cache. The tokens actually sent go to a new counter on `/metrics` (`reef_embedding_tokens_sent_total`). (The first version changed the response field; the review replaced that, because the fixtures run twice against one server and an owner decision is not needed for a cache.)

*Fallback, equality.* Embedding happens before the query engine runs and both the index path and the scan receive the same vector (`reef/models.py:520-521`), so no fast path is involved. A cached vector is the vector the provider returned for the same model, shape, template and text; the cache key must contain all of them (templates at `reef/models.py:156-158`).

*Files.* `reef/provider.py` (new), `reef/models.py`, `tests/test_models.py`, new `tests/test_provider.py`.

*Tests* (in-process stand-in; the tests already replace `_post`, `tests/test_models.py:50`): a part that fails once then succeeds; a part that always fails (nothing stored; `test_embedding_pin_input_and_atomic_failure` unchanged); `Retry-After` honoured and capped by the limit; 401 with text and header; time limit from the setting and from the query deadline; equal texts sent once and placed correctly, with both templates; cache bounded and off at 0; two threads never share a connection. The model fixtures of `scripts/compat.py` (7 of 7, twice) and the retry fixtures (4 of 4) pass unchanged.

*Abandon.* None foreseen; if kept connections prove unreliable against a provider, keep one connection per call and ship the rest.

*Size.* M. *Depends on.* Nothing (the header in item 3 is inert until P11 merges).

#### P15 (lane B). Filter writes find their rows before the lock; writers queue in order; a revision per namespace

*Goal and acceptance*, measured with `write_perf.py` at full scale without a searching client: during the one-channel `delete_by_filter` (4,330 rows) the write lock is held for at most 3 s (today the whole 12.3 s) and a post to another namespace succeeds; during the `patch_by_filter` it is held at most 8 s (17.0 s). Peak resident memory during these probes falls by at least 0.8 GB. With no other write in between, responses and stored state are byte-identical to today's.

*Cause lines.* One write lock for the whole file (`BEGIN IMMEDIATE`, `reef/store.py:358` (re-opened)); a writer that waits 15 s gets `sqlite3.OperationalError`, answered 503 (`reef/store.py:98`, `reef/api.py:386-400`). A body with a filter operation makes `needs_rows` true (`reef/store.py:728-731` (re-opened)); `filter_ids` iterates all rows (`reef/writes.py:142`) through `Rows.scan` (`reef/store.py:265-273`), which decodes every document with its vector and keeps them all: about 10 of the 12.3 s and about 1 GB at full scale, inside the lock.

*Design.*
1. Revision. `namespace_sizes` (`reef/index_meta.py:35-48` (re-opened)) gets a column `rev INTEGER NOT NULL DEFAULT 0`, added in place with `ALTER TABLE ... ADD COLUMN` the way `reef/store.py:329-341` adds columns. The two size triggers are dropped and created again with `rev=rev+1` added to their `UPDATE`, so no extra statement runs per row and every build that writes the file, older ones included, advances the revision. A namespace without a `namespace_sizes` row has no revision; every user of the revision must then behave as today. Put the "add column if missing" pattern in one helper (review item, line 1034). Every statement that names this table already lists its columns (`reef/index_meta.py:127`, `reef/index.py:219`, `:360`, `reef/source.py:23`), so an older build keeps working on the upgraded file.
   The revision must never go backwards and must not be the only thing compared (both found by the review). `track_size` replaces the row (`INSERT OR REPLACE`, `reef/index_meta.py:124-129`) and is called by rebuild, upgrade and clone (`reef/index.py:188`, `:205`, `:224`), which would reset the new column to 0; change it to `INSERT ... ON CONFLICT(name) DO UPDATE SET docs=excluded.docs, bytes=excluded.bytes, rev=rev+1`. The triggers fire only for document rows, so a write that changes only the schema leaves the revision alone. Users of the revision therefore compare a *state stamp*: (lifetime generation of the name, `reef/store.py:33-43`; index identity, `reef/index_meta.py:21`; revision; the stored schema text and metric). "Unchanged" in this plan always means the whole stamp.
2. Two phases, in `Store.submit` (`reef/store.py:641-656` (re-opened)), which already opens a read transaction before the lock. Phase 1 runs `writes.apply` against a streaming view of the snapshot and keeps: the ids each filter operation selected, the sum of `logical_size` over all rows read (the billing figure of `reef/writes.py:253-257`), the revision, and any error, which is returned as it is. Phase 2 takes the lock and runs `apply` again, with `filter_ids` walking the phase-1 ids (`Rows.get` reads single rows by key, `reef/store.py:246-260`) and evaluating the filter on each again. Phase 1 also keeps whether a filter operation set `rows_remaining`, and phase 2 takes that flag from it: phase 2 walks only the selected ids and can never meet the next match that sets the flag today (`reef/writes.py:145-149`). If the state stamp is unchanged, the result is the one today's code gives, because the same function ran on the same rows under the same schema. If it changed, the documented rule of the reference applies ("phase 1 finds IDs on a snapshot, and phase 2 re-evaluates the filter atomically on those IDs"): rows that no longer match are skipped, rows that began to match are left for the next request. `REEF_FILTER_WRITES=locked` keeps today's evaluation inside the lock. To make phase 1 possible, `writes.apply` stops mutating the caller's schema (`reef/writes.py:262`) and `Store.write` is split into "plan" and "persist" (review items, lines 938 and 946).
3. Streaming scan: the phase-1 view keeps only the selected rows and a running size sum, and cuts vectors the filter does not name out of the text before parsing, with the function queries use (`reef/source.py:72-89`; imported, not edited). The size sum is `logical_size` of the whole row (`reef/writes.py:253-257`); a dense vector counts with its declared width whatever its values (`reef/schema.py:539-542`), so for each vector that was cut the view adds that width; a vector stored as null is not cut and counts 0 as today.
   Phase 1 runs after the embedding step of `submit` (`reef/store.py:647-653`), with the embedded rows, so `apply` never calls a provider in it. Asynchronous writes call `store.write` directly (`reef/operations.py:208-220`) and would keep the scan inside the lock; route them through the same two phases.
4. Writers' queue: one process-wide lock taken before `BEGIN IMMEDIATE`, first come first served, with a wait of at most `REEF_WRITE_WAIT_SECONDS` (default 15). On expiry: 503 with `headers` of `retry-after-ms` (the time the current holder has held the lock, at least 200) and `x-should-retry: true`. SQLite's own 15 s timeout stays as the backstop against other processes (backup, the index command line). Metrics: histograms `reef_write_lock_wait_seconds` and `reef_write_lock_held_seconds`; `performance.lock_wait_ms` in the write response beside `server_total_ms` (`reef/api.py:474-477`; the member is added by `Store`, not by `api.py`).
5. Small items in the same files: create a new database file with mode 0600 (`reef/store.py:320`); remember pin flags in the process so a query no longer opens a second connection to read one (`reef/store.py:474-476` (re-opened)): only a store that holds the single-server lock remembers them, and it forgets all of them whenever one of its write transactions commits, because a pin also disappears when its namespace is deleted (`ON DELETE CASCADE`, `reef/store.py:61-64`), not only through the pin route; gauge `reef_process_resident_bytes` from `/proc/self/statm`; `REEF_MAX_WRITE_BODY_BYTES` (default unchanged at 512 MB, documented); the patch message of P13's table; headers `x-should-retry: false` on 507 and on a missing encryption key.

*Fallback, equality, isolation.* With an unchanged revision the two phases equal the locked evaluation by construction. With writes in between, isolation for filter writes changes from serializable to the reference's documented Read Committed; state it in README and `COMPATIBILITY.md`. The simulation and the Lean refinement call `Store.write` directly (`scripts/check_refinement.py:55`, `tests/test_simulation.py:113-162`), which keeps the evaluation inside the lock, so the model keeps covering what it covers; the new tests cover `submit`.

*Files.* `reef/store.py`, `reef/writes.py`, `reef/index_meta.py`, `reef/operations.py` (the asynchronous route), `tests/test_writes.py`, `tests/test_write_contract.py`, `tests/test_write_path.py`, new `tests/test_filter_write_phases.py`. The two sentences on isolation for the README and the compatibility matrix are handed to P13, which owns those files in this round.

*Tests.* Differential: random namespaces and bodies with filter operations (alone and combined with upserts, patches, deletes and conditions; limits of 1, exactly n and n+1 matches; `allow_partial` on and off; `return_affected_ids`) through `REEF_FILTER_WRITES=locked` and through the two phases on two copies of the database; compare the full response (billing, `rows_remaining`, order of ids), every stored document, the schema, and `index.verify(...) == []` (`reef/index.py:427-464`). `rows_remaining` at exactly the limit and one above it. A schema-only write between the phases (the stamp must differ). A rebuild and an upgrade between the phases (the revision must not repeat). The asynchronous route. Interleaving: random writes between the phases; the outcome equals "the locked path applied to the phase-1 ids on the final state" and no row outside those ids changed. Edges: a filter that raises on some row gives the same error in both; an encrypted namespace; a namespace deleted and created again between the phases (lifetime generation, `reef/store.py:33-43`); a schema change between the phases; a body whose later part is invalid; null and array attributes; ids that are numbers and strings with the same text. Upgrade: a database written by `08db7a8` opens, gets the column, and the old triggers are replaced. Queue: waiters are served in order; expiry gives the headers.

*Abandon.* If the differential run cannot be made equal for combined bodies (a filter operation plus other operations in one request), restrict the two phases to bodies whose only operations are filter operations and keep the rest locked.

*Size.* L. *Depends on.* Nothing.

### Round 2: the shared read mechanism, and cheaper writes

Lane A: P21, then P22. Lane B: P23, then P24.

#### P21 (lane A). The key predicate, bulk transfer, and the plan record

This is the one mechanism behind findings 1, 2, 3, 4, 6 (filters), 10, 12 and 14. It adds no table, no write cost and no upgrade.

*Goal and acceptance.* (a) For 20,000 generated filters over generated namespaces, the keys the predicate selects equal the ids the scan's filter accepts (exact predicates), or are a superset whose members that pass the residual equal them (predicates with a residual). (b) For every request of the findings that takes more than 1 s today, `explain_query` names the scan and its reason without reading a document, in under 20 ms. (c) The plan that `explain_query` reports equals the plan the query then takes, for every request of P02's generator.

*Cause lines.* Today a filter is answered from the index only by reading the matching keys into Python and intersecting sets there, and only if every leaf is `Eq`, `In`, `Contains`, `ContainsAny` or a range (`reef/attributes.py:176-210` (re-opened)); every key is one row handed to Python (`:159-165`). `explain_query` returns a fixed sentence built from the request's keys (`reef/api.py:633-647`); a fallback is silent (`reef/source.py:249-255` (re-opened)).

*Measured while planning* (scratch SQLite file, 30,000 documents, tables shaped like `attrs`, `postings` and `ordered`; no Reef code): testing the 34-channel list on each of 60,000 postings costs 298 ms as a correlated `EXISTS` (about 5 microseconds per test) and 47 ms as `key IN (SELECT key ...)`, which SQLite materialises once. Walking `ordered` newest first until 21 rows pass costs 0.2 ms with the correlated form and 16 ms with the set form. So the predicate has two forms, and each user picks one by how many entries it expects to test.

*Design.* New module `reef/predicate.py`.

```python
class Predicate(NamedTuple):
    probe: Callable[[str], tuple[str, list]]   # SQL boolean over the given key expression, correlated EXISTS form
    members: Callable[[], tuple[str, list]]    # "SELECT key FROM ..." selecting exactly the keys probe accepts
    residual: list | None                      # filter the engine must still apply to fetched documents, or None
    estimate: int                              # capped count of the most selective exact leaf (see below)

def compile(source, expr, schema) -> Predicate | None
```

`compile` first compiles the original filter with `compile_filter(expr, schema, allow_ref_new=False)` (so errors are raised exactly as today) and returns `None` when `candidate_safe(expr, schema)` is false (`reef/filters.py:28-42`: a row that would make the scan raise must never be skipped), when the namespace's index is not in the current format (`IndexedSource.covered`), when the filter has more than 500 nodes or would need more than 30,000 SQL parameters. Otherwise it translates:

| Filter node | `probe(K)` | Condition for being exact |
| --- | --- | --- |
| scalar `Eq` v, v not null | `EXISTS(SELECT 1 FROM attrs WHERE name=? AND field=? AND value=? AND key=K)` | attribute has postings (`attributes.fields`), v encodes with `_value(_scalar(v, kind, False))` as the planner does (`reef/attributes.py:201-204` (re-opened)) and is `postable` |
| scalar `In` [v...] | same with `value IN (?,...)` | every non-null operand postable; a null operand makes the leaf a residual |
| array `Contains` v, `ContainsAny` [v...] | same statements (the postings hold each distinct element once per document, `reef/attributes.py:72`) | as above |
| `Lt`, `Lte`, `Gt`, `Gte` on a numeric or datetime attribute | `EXISTS(SELECT 1 FROM ordered WHERE name=? AND key=K AND field=? AND value <op> ?)`; for `Lt` and `Lte` additionally `OR NOT EXISTS(SELECT 1 FROM ordered WHERE name=? AND key=K AND field=?)`, because the engine sorts a missing value below every value (`Span.missing`, `reef/ordered.py:117` (re-opened)) | `Reader.kind(field)` is not `None`, that is, the field has no unsortable entry (`reef/ordered.py:144-150` (re-opened)); the operand is converted by `ordered.span` |
| scalar `Eq` null on a type that always has a posting (`not attributes.may_be_unposted(kind)`) | `NOT EXISTS(SELECT 1 FROM attrs INDEXED BY attrs_keys WHERE name=? AND key=K AND field=?)` | strings: residual (long strings have no posting, `reef/attributes.py:60-62` (re-opened)) |
| `NotEq`, `NotIn`, `NotContains`, `NotContainsAny`, `Not` | `NOT (<probe of the positive form>)` | the positive form is exact; a negated leaf is evaluated as "the test is false" (`reef/filters.py:121`) |
| `ContainsAllTokens` | one `EXISTS(SELECT 1 FROM postings WHERE name=? AND field=? AND term=? AND key=K)` per distinct query token, joined by `AND` | the attribute has full-text search; tokens come from the same `tokenize` call and configuration the filter uses (`reef/filters.py:377-384`); a query that analyses to no tokens is constant false (`reef/filters.py:357-358`) |
| `ContainsAnyToken` | the same joined by `OR` | as above |
| either with `last_as_prefix` | the last token as `term >= ? AND term < ?` (upper bound: drop trailing U+10FFFF characters, then increase the last code point, stepping from U+D7FF to U+E000 because the code points between cannot be bound as text; a prefix made only of U+10FFFF has no upper bound) inside `postings INDEXED BY postings_keys WHERE name=? AND key=K AND field=?` | as above |
| `ContainsTokenSequence` | the `ContainsAllTokens` probe, as a superset | never exact: the leaf is also the residual |
| `And`, `Or` | children joined by `AND`, `OR` in parentheses; without children the constants `1` and `0` (the engine's `all([])` and `any([])`, `reef/filters.py:72-73`; an empty pair of parentheses is a syntax error in SQLite) | |
| `In`, `ContainsAny`, `NotIn`, `NotContainsAny` with an empty list | the constants `0`, `0`, `1`, `1` | |
| anything else (array `Eq`, `Glob`, `Regex`, `Fuzzy`, an unpostable operand, an attribute without an index) | none | residual |

Residual rule: in a top-level `And`, exact children go to SQL and the others are collected as the residual (the list `["And", others]`); a residual anywhere else makes `compile` return `None`. A predicate whose `And` has only residual children is `None`.

`members()` is `SELECT key FROM docs WHERE name=? AND (<probe(docs.key)>)` in general. Two shortcuts: for a single positive attribute leaf it is the leaf's own postings (`SELECT key FROM attrs WHERE name=? AND field=? AND value IN (...)`); for a top-level `And`, the positive leaf with the smallest estimate supplies the rows and the other children are probed on its key.

`estimate` is, for each positive exact leaf of the top-level `And` (or the filter itself), `SELECT count(*) FROM (<leaf postings> LIMIT 20001)`, as `reef/text_index.py:184-193` already does for terms; the smallest wins; 20,001 means "many". Negated and `Or` nodes count as many.

Bulk transfer. The helper of P16 (`reef/bulk.py`, with its start-up self-test and its row-transfer fallback) wraps a key-selecting statement as `SELECT json_group_array(key) FROM (<sql>)` and decodes it with `json.loads`, so any number of keys crosses the SQLite boundary as one row. A one-off check on scratch tables showed why: 30,000 keys fetched row by row gave 67 calls per second with one thread and 6 with four (182,000 context switches); `fetchmany` and `fetchall` did not help (6 and 8); one aggregated value gave 159 and 137. Numbers are transferred with `group_concat` and parsed by numpy. Statements that return more than 50,000 entries are paged by a key range so that one value stays under a few megabytes.

Plan record. New module `reef/plan.py`: `Record(path, reason)`, one per query part, kept in a list on `IndexedSource`. `path` is one of a fixed vocabulary (`candidates`, `ordered-walk`, `count-index`, `group-index`, `bm25-stream`, `bm25-filtered`, `vector-exact`, `vector-probe`, `scan`); `reason` is set for `scan` and comes from a fixed list of short sentences (for example "filter has a leaf the index cannot answer: Glob", "ranking formula", "more than 256 query terms", "index not built"). Every planner declines through one function that records the reason (this replaces the three "not applicable" conventions and the silent `except ValueError`, review items at lines 906 and 986). In this round that function lives in `reef/plan.py` and is called from `IndexedSource.select` (`reef/source.py:232-255`): it records which planner answered, and for a decline it derives the reason from the request and schema alone (a leaf the index cannot answer, `limit.per`, a computed attribute, a prefix, a formula) or, failing that, the general "text planner declined" or "vector planner declined". The planners themselves are in files the other lane owns in this round (`reef/text_index.py`, `reef/attributes.py`) or that this package does not list (`reef/ann.py`); they report their own reasons when their files are next opened by lane A (P31) and lane B (P32). Reported in three places, none of which changes a response body: `explain_query` runs the planners up to the first document read and returns the real plan text, and because it now executes statements it goes through `run_query` like a search (admission, execution slot, deadline, watchdog; today it is an unadmitted route, `reef/api.py:633-647`); every query response carries the header `x-reef-plan` (one word per query part, comma separated); the timeout message appends the reason, and the access log names it. A counter `reef_query_plans_total{path=...}` goes to `/metrics`.

*Files.* `reef/predicate.py` (new), `reef/plan.py` (new), `reef/source.py`, `reef/api.py`, `reef/deadline.py` (the message tail), `tests/differential.py` (the header is compared between the second and third run only where the path is expected to be the same), new `tests/test_predicate.py`, new `tests/test_plan_record.py`.

*Tests.* The property of acceptance (a), with the namespace generator of P02 and every operator, under `Not` at every level; operands at the 256-byte posting limit and one byte over; uint 2**63; datetimes given as integers; a namespace whose `ordered` holds an unsortable entry (the leaf must become residual); a filter that would raise on some row (must return `None`); a second namespace with the same keys in the same database (no statement may forget `name=?`); the inputs of P02 item 6 (empty `And` and `Or`, empty lists, prefixes ending in U+D7FF and U+10FFFF, keys with U+0000). Plan record: acceptance (c); no test pins the old plan text (searched `tests/`, `benchmarks/`, `scripts/` by the read-side analysis; search again).

*Abandon.* If SQLite's planner cannot be made to use the intended index for a leaf (checked with `EXPLAIN QUERY PLAN` in a test for every leaf form), that leaf becomes a residual. If more than a third of the generated permission-style filters end up with a residual, stop and review the design before P22.

*Size.* L. *Depends on.* P02, P11 (long statements need the interrupt hook), P16 (the bulk helper), P12 (the single `needs_corpus` function).

#### P22 (lane A). First users of the predicate: newest-first walk, counts, grouped counts, word conditions, negations, two sort keys

*Goal and acceptance* at full scale (shapes of P01). `newest_in34`: at most 15 ms alone (today 46 ms); 40 requests from four clients cause fewer than 5,000 voluntary context switches (today 1.36 million; reachable only because P16 has removed the up to 1,025 single-row steps that `_few_candidates` makes for every filtered query, `reef/source.py:235`), and four clients together get at least the answers per second of one client (today 0.4 against 21). `word_newest_in34` and `word_rare_newest_in34` at most 100 ms and 20 ms (today 9.9 and 10.3 s). `word_count_in34` at most 60 ms (16.9 s; the word has 8,692 matches and the planning measurement gives about 5 microseconds per probe, so the first version's 30 ms contradicted the plan's own number); `word_count_per_channel` and `word_count_distinct` at most 100 ms (9.8 and 10.9 s). `group_person_in34` and `group_person_month_in34` at most 100 ms each (406 and 548 ms); `count_distinct_in34` at most 100 ms (510 ms); `group_array_in34` at most 100 ms (722 ms). `newest_notcontains` at most 30 ms (614 ms). `order_two_keys` at most 150 ms (812 ms). Invariant in the test suite: adding a condition to an `And` never increases the number of documents the request fetches.

*Cause lines.* The newest-first walk asks `attributes.matching_keys` for every key the filter matches, with a budget of 500,000 (`reef/source.py:406` (re-opened), `reef/attributes.py:31`), and declines if the filter is not expressible (`:407-408`). The exact count does the same (`reef/source.py:283-284`; the first version cited `:285`). The index answers a grouped count only without a filter and for one group (`reef/query.py:388` (re-opened)); otherwise `_aggregate_rows` builds one Python row per document from index columns read row by row (`reef/source.py:411-444` (re-opened)) and refuses arrays (`:423-425`). The ordered walk accepts one attribute, optionally followed by the id (`reef/ordered.py:159-161` (re-opened)). No planner knows word conditions or negations (`reef/attributes.py:184-189` (re-opened)).

*Design.* New modules `reef/walk.py` and `reef/counts.py`, called from `reef/source.py` and `reef/query.py`; `reef/ordered.py` and `reef/attributes.py` are not edited (lane B owns them in this round).

1. Ordered walk (`walk.py`, switch `walk-predicate`). In `_first_ordered` (`reef/source.py:386-409`), where today `matching_keys` is called: compile the predicate; if it is `None` or has a residual, continue with today's code. Otherwise use a subclass `FilteredReader(ordered.Reader)` that overrides four methods (the review found the first version's list incomplete). `_walk` (`reef/ordered.py:236-244`) appends `AND (<probe(key)>)` to both of its statements: the one over `ordered`, and the one over `docs` that a sort by a string or UUID id uses and that does not go through `_select` at all (`:239-243`). `absent_keys` (`:206-213`) adds the probe to its statement over `docs`. `absent` (`:200-204`) is today "documents minus entries", which is wrong under a filter; it becomes `SELECT count(*)` over the filtered `absent_keys` statement. `_select` itself is not overridden, so `kind` and `count`, which call it, keep the parent's statement: whether a field has an unsortable entry is a property of the whole namespace; then call the unchanged `first_keys(order, needed, span)` (`reef/ordered.py:246-271` (re-opened)). `first_keys` reads the statement in value order through a generator and stops after the group of equal values that completes the page, so only about `needed` rows plus ties cross the boundary; the tie and missing-value rules are today's code, unchanged. Driver rule: when `predicate.estimate` is at most 20,000 and `estimate * 8 < documents`, the filter is selective and a walk might test most of the index; then run instead `SELECT o.value, o.key FROM (<members>) m JOIN ordered o INDEXED BY ordered_keys ON o.name=? AND o.key=m.key AND o.field=?` through the bulk helper, and take the page from it with `first_keys`' own `first` function, absent keys as above.
2. Exact count (`counts.py`, switch `count-predicate`). In `count_matches` (`reef/source.py:270-288`), before `matching_keys`: when the predicate is exact, `SELECT count(*) FROM (<members>)`. The refusal where `_few_candidates` applies stays first, so accounting is unchanged.
3. Grouped `Count` and `CountDistinct` (`counts.py`, switch `group-predicate`). In `_index_counts` (`reef/query.py:380-402`), lift the two refusals (filter present; more than one group), after the same refusal as item 2 (where `_few_candidates` applies, the request is billed by its candidates today and keeps today's path; the locked shapes `group_eq` and `group_range`, `benchmarks/read_perf/shapes.py:75`, `:111`, depend on it), when: every aggregate is `Count` or `CountDistinct` of an attribute, every group is a plain attribute or `ForEachUnique` of an array attribute, and each such attribute is in `attrs` or `ordered`. Statement for one group `g` in `attrs`: `SELECT g.value, count(*) FROM attrs g WHERE g.name=? AND g.field=? AND g.key IN (<members>) GROUP BY g.value` (without the `IN` when there is no filter); for two groups, the same with a second alias joined on `key`; for an attribute in `ordered`, the same over `ordered`; `CountDistinct` of `d` is `count(DISTINCT d.value)` over a join on `key`. The group of documents without a value is the filter's exact count minus the sum, exactly as the unfiltered path does (`reef/source.py:302-311` (re-opened)), with its fallback: for a type whose values may lack a posting (`attributes.may_be_unposted`), read the missing documents if they are at most `filter_budget`, else decline. Values are decoded with the function the unfiltered path uses (`reef/attributes.py:266-271`); groups are sorted and paged in Python as now (`reef/query.py:396-402`). Decline when the statement returns more than 10,000 groups or when the group counts sum to more than 10,000,000, so the engine's own limits raise their own errors: they are budgets of memberships per row and in total (`reef/query.py:268-271`), not of groups, and a request can exceed them with few distinct groups. Three further declines found by the review. (a) `ForEachUnique`: "count minus sum" does not give the null group, because the sum counts memberships, an empty array belongs to no group, and null, an empty array and an array of unposted strings all have no posting (`reef/query.py:260-265`); the documents that match the filter and have no posting for the field are read (without vector text) and grouped by the engine, and the path declines when they exceed `filter_budget`. The unfiltered path this item extends refuses arrays altogether (`reef/source.py:298-300`). (b) A group attribute of type float declines: SQLite groups 0.0 and -0.0 together and the engine reports the one it saw last. (c) `CountDistinct` of a string attribute uses the same rule for unposted values as a string group. Other aggregates (`Sum`, `Avg`, expressions such as `DateTrunc`) keep today's path; their columns are moved with the bulk helper instead of row by row (`reef/source.py:426-442`), which is the only change for them.
4. Word conditions and negations need no code of their own: they are predicate leaves, so items 1 to 3 and the scan-billed candidate fetch answer them: `_matching` (`reef/source.py:335-350`) gets a branch "`attributes.candidates` returned `None`, the predicate is exact and `estimate` is at most `filter_budget`: read `members`". The branch is not added to `_few_candidates` (the first version did): that function's candidates are billed one by one, a predicate knows ranges and negations that are deliberately kept out of it (`reef/attributes.py:213-222`), and locked shapes such as a `Sum` under a range filter (`shapes.py:108`) would change their billing. Parts whose result depends on other rows (BM25 statistics, computed attributes that need the corpus) stay refused as today (`reef/attributes.py:220`). `ContainsTokenSequence` has a residual: its candidates are fetched and the engine applies the real phrase test; decline when the candidates exceed `filter_budget` (20,000, `reef/config.py:51` (re-opened)).
5. Two sort keys (`walk.py`, switch `walk-two-keys`): for `rank_by` of two attribute sorts (plus an optional id), one statement joining `ordered` twice on `key` (left joins from `docs` so documents without a value take part), filtered by the predicate in set form, `ORDER BY` both values in the requested directions with SQLite's rule that a missing value sorts first ascending and last descending (the engine's rule, `reef/ranking.py:440-446`), `LIMIT needed + 1000`; the page is then fetched and ranked by the engine, which settles the id order of ties. Decline when either attribute has an unsortable entry or the id type is numeric and more rows tie at the cut than the 1,000 extra.

*Fallback, equality.* Counts: a document contributes to a group exactly when it has the posting, and the index verifier holds postings to the documents (`reef/index.py:338-345`). Walk: the statement returns the entries `first_keys` would have kept after its own `allowed` test, because `probe` accepts exactly the filter's matches; everything after that is unchanged code. The engine still applies the complete filter to the fetched rows; in the test build, assert that it drops none when the predicate has no residual. Accounting by the rule (these requests scan today, so `account_scan()`).

*Files.* `reef/walk.py` (new, holds `FilteredReader`), `reef/counts.py` (new), `reef/source.py`, `reef/query.py`, `tests/test_r9_ordered.py`, `tests/test_count_read.py`, new `tests/test_group_counts.py`, the shapes' entries in `benchmarks/read_perf/responses.json`.

*Tests.* P02 families `ordered`, `count`, `group`, `word_filter` with: ties on the sort value across the page boundary; missing values in both directions; ids "10" and "9"; offsets; a filter matching nothing, everything, exactly the page; null and missing group values; booleans beside integers; uint above 2**63; strings over 256 bytes as group values (fallback); arrays with repeated and no elements; group paging; aggregation names clashing with group names (error first, as now); string arrays and pre-tokenized arrays as text; repeated query tokens; a token longer than the length limit; an empty analysis; the prefix form with a prefix that is a whole token; text search enabled after documents existed; `Not` around a token leaf; a phrase whose words all occur but not adjacent. A sort by a string id and by a UUID id under a filter, in both directions (the `docs` statement of `_walk`). A group over an array attribute where some documents hold null, some an empty array and some only strings over 256 bytes. A float group holding 0.0 and -0.0. The Lean aggregate comparison in `scripts/check_refinement` must pass; the review read it: it calls `compile_expression` on two operands (`scripts/check_refinement.py:120-133`) and never reaches a source, so it neither covers nor constrains this path; the differential run is the only proof here.

*Abandon.* If `group_person_in34` misses 150 ms, try the statement driven from the filter's members with a probe of the group attribute; if both miss, keep the bulk-column path for grouped counts and record the number. If four clients still get less than one client on `newest_in34`, the cause is not row transfer: stop and run the sweep of P45 before Round 3.

*Size.* L. *Depends on.* P21, P16.

#### P23 (lane B). One statement per table per batch; a patch maintains only what it changed

*Goal and acceptance* (`write_perf.py` (e) and (b)): at least 600 rows per second at small scale and 500 at full scale while one client repeats a search (today 348 and 169), unchanged without the search. A `patch_by_filter` of one non-text, non-vector attribute costs at most 0.5 ms per row inside the lock (today about 1.6 ms). The database written by a random write sequence is identical, table by table, to the one written by `08db7a8`.

*Cause lines.* The write of one row issues many separate statements from Python, each a hand-over point of the interpreter lock: `INSERT INTO payloads` and `INSERT INTO docs` per row (`reef/store.py:450-456`, `:761-762`), a `SELECT` per row to compare the stored vector (`reef/ivf.py:150-153`), a `DELETE ... RETURNING` and a `DELETE` per key for the text index (`reef/text_index.py:115-124`), and one step per element of every `executemany` (`reef/store.py:758-760`, `reef/attributes.py:80-83` (re-opened), `:110-113`, `reef/ordered.py:277-281`, `reef/text_index.py:101-102`, `reef/ivf.py:142-147`, `:159-176`): about 6,000 steps for a batch of 256 messages. A patched row is treated as a new row: re-encoded with its vector, re-tokenized, all postings rewritten (`reef/store.py:755`, `:761-762`). That the hand-overs are the cause is inferred, not measured; P01's probe (e) with and without the search is the check.

*Design.*
1. Build the rows of each table in Python first, then insert with multi-row `INSERT ... VALUES (?,?,?),(?,?,?),...` in two fixed chunk sizes (500 rows and the remainder padded by a second statement shape), below SQLite's parameter bound; delete with `WHERE key IN (...)` in chunks of `KEY_BATCH` (`reef/text_index.py:20`). Payload ids are assigned from `max(pid)+1` inside the write lock instead of reading `lastrowid` per row. The stored-vector comparison becomes one `SELECT` for all keys of the batch.
2. `IndexedWrite` (`reef/index.py:105-117`) carries, for patched rows, the set of attribute names the patch changed. `text_index.update`, `attributes.update` and `ordered.update` touch only those fields; the vector code is skipped when no vector attribute is named. Upserts and deletes are unchanged.

*Fallback, equality, upgrade.* No stored format changes and no table changes; nothing to upgrade. Equality is of stored bytes: same rows in every table after the same writes (payload ids included on a fresh database), and `index.verify` empty.

*Files.* `reef/store.py`, `reef/index.py`, `reef/attributes.py`, `reef/ordered.py`, `reef/text_index.py`, `reef/ivf.py`, `tests/test_write_path.py`, `tests/test_index_maintenance.py`, `tests/test_storage_edges.py`.

*Tests.* Old-against-new database comparison over random write sequences (the old side is produced with the item's switch off, `REEF_WRITE_BATCH=0`, kept for one release). Edges: a batch larger than one chunk; a batch that fails in its last row (nothing stored, `tests/test_crash.py`); duplicate ids (rejected before any statement); rows whose vector is unchanged; ids that need escaping; a patch that changes a text field, a filterable field, a vector's source, nothing. After random patch sequences the index tables equal those of a rebuilt copy row for row. `tests/test_simulation.py` and `tests/test_r7w_schema_vectors.py` unchanged.

*Abandon.* If probe (e) gains less than a third, the mechanism was wrong: keep item 2 (it is independent), revert item 1, and measure `sys.setswitchinterval` as an operator setting instead (section 5).

*Size.* M. *Depends on.* P15 (same files, same lane in the previous round).

#### P24 (lane B). A background worker; index training, draining and space reclaiming leave the request

*Goal and acceptance.* The write that crosses a vector-training threshold answers in the time of an ordinary write (today tens of seconds). No post waits more than 50 ms for a drain step. After the retention delete of P01's probe (c) the database file shrinks within a minute without any namespace being deleted (today: not until one is).

*Cause lines.* `Store.transaction` runs `index.maintain` for every queued namespace before it returns to the request (`reef/store.py:360-367` (re-opened)); `maintain` drains, trains and drains again (`reef/ivf.py:344-367`). Draining moves 2,000 vectors per write transaction and pauses at most 20 ms (`reef/config.py:43-45` (re-opened), `reef/ivf.py:278-309`). Every user write to a namespace with rows of an older generation migrates up to 2,000 of them inside its own transaction (`reef/ivf.py:203-205`). Free pages are returned only after a namespace or index delete (`reef/api.py:513`, `:530`).

*Design.* New module `reef/worker.py`: one daemon thread with a de-duplicating queue of `(kind, namespace)` jobs, started and stopped like `Startup` (`reef/maintenance.py:63-105`), taking the writers' queue of P15 for each short step and sleeping between steps. A `Store` hands maintenance to the worker only while a worker is attached to it, which the server does at start; a store without one (tests, the simulation, the index command line, and `scripts/check_refinement.py`, which runs every storage trace inside one write transaction on a bare store, `:160-175`) runs maintenance after the commit exactly as today (`reef/store.py:365-367`). This is the default, not a test-only switch, so no existing test changes its assumptions. Jobs: `maintain` (what `index.maintain` does today; the write only queues it), `reclaim` (queued after a committed write when free pages exceed 64 MB or a tenth of the file; `reclaim` already works in short steps and gives up when the lock is busy, `reef/maintenance.py:122-144`). Drain steps are sized by time: start at 200 rows and adapt so one step holds the lock about 25 ms. User writes stop migrating old-generation rows themselves. Tests get a helper `worker.wait_idle()`. Metrics: queue length, step duration, jobs in progress, size of the write-ahead log (steady small writes beside long readers can keep it from being truncated, `reef/store.py:378-403`). A full-volume test on a small loop-mounted file system in CI (507, delete a namespace, writes work again, restart works); if it shows a delete can fail on a full volume, add the emergency reserve file described in the write-side analysis (a pre-allocated file deleted on the first disk-full error) as a follow-up.

*Fallback, equality.* Training and draining change which cluster lists a vector, never which vectors exist: exact search is unaffected and approximate search is covered by the recall tests. Reclaiming moves pages and changes no row.

*Files.* `reef/worker.py` (new), `reef/maintenance.py`, `reef/ivf.py`, `reef/index.py`, `reef/store.py` (the hand-over in `transaction`), `tests/test_index_maintenance.py`, `tests/test_operability.py`, `tests/test_vacuum_safety.py`, `tests/conftest.py` (the idle helper).

*Tests.* After any interleaving of writes and worker steps `index.verify` is empty; a write during k-means still publishes; shutdown in the middle of a drain and restart resume it; the file shrinks after a large filter delete; a reclaim step that meets a busy lock gives up and is queued again; a database without auto-vacuum is left alone. The script `docs/history/review-6df9698/training_lock.py` shows the request no longer waits.

*Abandon.* None. Tests that drive the server and assume maintenance has finished when a write returns call `worker.wait_idle()`.

*Size.* M. *Depends on.* P15 (the writers' queue), P23 (same files).

### Round 3: text search and vector search on the mechanism

Lane A: P31. Lane B: P32.

#### P31 (lane A). BM25 with any filter, prefix queries, formulas without tokenizing, phrase candidates

*Goal and acceptance* at full scale. `bm25_sentence_in34` with limit 20: at most 100 ms and at most twice the unfiltered query plus 10 ms (today 10.5 s against 33 ms). The same with limit 10,000 (what the application sends today): at most 400 ms (10.4 s; the application's one-query-per-channel detour takes 0.95 s). `bm25_two_common_in34`, `bm25_and_two_eq` and every other row of the tables of findings 2 and 3: at most 150 ms (10.0 to 14.4 s). The document-passage query: at most 50 ms (12.2 s). `bm25_prefix` with a six-letter prefix: at most 100 ms (10.4 s). `bm25_decay_in34` and `bm25_boost_in34`: at most 1.5 s (15.4 and 15.0 s). The phrase boost: at most 2 s with item 4b (26.3 s). `Fuzzy` inside the ranking: at most 3 s (7.8 s; the fuzzy test itself costs about 0.9 s per 37,803 rows by finding 4 and is not removed). `phrase_newest_in34`: at most 150 ms (11.2 s). No request that is fast today becomes slower by more than the gate's margin.

*Cause lines* (`reef/text_index.py:488-535` (re-opened)). With a filter, `_select_keys` asks for at most `min(1024, documents / 4)` exact keys (`:509`); the stream is offered only to a filter that is literally one scalar `Eq` (`:511-514`); what remains is to load every posting of the query terms if there are at most `min(4096, documents / 4)` (`:519-520`), and above that `_lookup` raises `_Fallback` (`:171-172` (re-opened)). The scan that follows reads every document, and `_bm25` tokenizes every document of the namespace to rebuild the statistics (`reef/ranking.py:196` (re-opened)); that tokenizing, not the reading, is most of the 10 s (estimated from the code path, not profiled). Prefix: the planner gives up on any leaf with a prefix (`:494-496`). Formulas: `_leaves` accepts only `Sum`, `Max` and `Product` over BM25 leaves (`:138-160` (re-opened)). The threshold also explains the small-scale numbers of the finding: 577 passages give a limit of 144 postings.

*Design.* All in `reef/text_index.py`; each item has a switch. The new code is entered only at the points where today's code gives up (entry rule), so every request that is fast today takes exactly today's path. Concretely there are two such points in `_select_keys`. (A) With a filter that `filter_keys` could not bound and that is not one scalar `Eq` or `In`, today's code tries to load the postings of the query terms within `posting_limit` (`:519-520`); for rare terms this succeeds, and the request is answered and billed by its candidates. That call stays, unchanged and first; items 1 and 2 are its `except _Fallback`, and `_load` has billed nothing when it raises (it only reads postings, `:215-229`). The first version of this plan placed item 1 "after `:514`" and item 2 "instead" of the call, which would have moved rare-term requests onto a scan-billed path. (B) Without a usable plan at all (`_leaves` or a prefix raises `_Fallback`, `:493-496`), items 3 and 4.

1. `bm25-filter`, single BM25 leaf with at most 256 terms (`stream_terms` is not `None`), reached at point (A). Compile the predicate (P21). If it is `None`, continue with today's code. If the query terms have more than `MAX_UNION_POSTINGS` (500,000) postings together (`_over_budget`), continue with today's code. Otherwise build a *ranked iterator* of `(key, score)` in exactly `rank()`'s order, by one of two routes:
   - *Rank, then test* (when `needed <= 1000` and `predicate.estimate` is "many", that is 20,001, or more than an eighth of the documents): score all postings without a filter with the existing `BM25Union` code of `_union_winners` (`:320-358` (re-opened)), but instead of cutting to `needed` with `_page_candidates`, order every non-zero slot by `(-score, typed id)`. Then take keys in that order in chunks of `max(256, 4 * needed)`, doubling, and test each chunk with one statement `SELECT key FROM docs WHERE name=? AND key IN (<chunk>) AND (<probe(docs.key)>)`. Stop when `needed` keys have passed. If 20,000 keys have been tested without filling the page, switch to the other route.
   - *Restrict, then rank* (otherwise): one statement for all terms, `SELECT term, json_group_array(key), group_concat(tf), group_concat(len) FROM postings WHERE name=? AND field=? AND term IN (...) AND key IN (<members>) GROUP BY term` (SQLite builds the member set once per statement; measured 47 ms for 25,000 members and 60,000 postings on the scratch file), fed to the same union code in the term order `_posting_batches` promises (`:303-317` (re-opened)).
   If the predicate has a residual, the iterator's keys are fetched in the same growing chunks (without vector text) and the complete compiled filter is applied before a key counts; give up to today's code after `filter_budget` (20,000) fetched documents. Document frequencies and totals always come from the unfiltered counts (`:204-207`, `:410-416`), as the scan computes them over all rows.
2. `bm25-filter-composite`, `Sum`/`Max`/`Product` of BM25 leaves with a filter, at point (A) when item 1 does not apply: load the postings of all leaf terms restricted to `key IN (<members>)` with the bulk statement of item 1, up to `MAX_UNION_POSTINGS`, into the corpus object, and return the sorted keys and the corpus exactly as line `:521` does today. `rank()` scores them with the indexed corpus, which is existing code.
3. `bm25-prefix`: where a prefix raises `_Fallback` (`:494-496`). The terms starting with the prefix are a contiguous range of the postings primary key (terms compare by code point in SQLite and in Python alike). Load the postings of the exact terms and of every term in the range `term >= prefix AND term < <prefix with its last code point increased>` into the corpus (bulk statement, restricted by the predicate's members when there is a filter), bounded by `MAX_UNION_POSTINGS`, and rank the documents found with `rank(..., corpus=corpus)`. `_bm25` then finds the prefix terms among each document's loaded words (`reef/ranking.py:212-220` (re-opened): the exact-term sum plus 1.0 if any word of the document starts with the prefix), so no scoring code changes.
4. `bm25-formula-stats`: where `_leaves` raises `_Fallback` because the expression is not a pure BM25 combination. Collect the BM25 leaves anywhere in the expression; if they have at most `MAX_UNION_POSTINGS` postings (prefix ranges included), build the corpus from the postings and return `(source.scan(part, schema), corpus)`. The scan still reads every document (without vector text) and the engine still evaluates the formula on every row that passes the filter, but nothing is tokenized. `select`'s docstring contract ("every row that can reach the page") holds trivially.
4b. `rank-clause-candidates` (added by the review). A ranking clause that is a filter is compiled and evaluated on every row (`reef/ranking.py:426-429`); for `ContainsAllTokens`, `ContainsAnyToken` and `ContainsTokenSequence` that tokenizes every row that passes the filter, so item 4 alone leaves the phrase-boost row of finding 11 at many seconds. For each such clause, compile its predicate (P21) and read `members` once (for a phrase: the superset given by its tokens). The corpus object carries `{id(clause): set of ids}`; `_score` gives 0.0 to a row outside the set without calling the test and calls the unchanged test on rows inside it. Equality: the predicate is exact for the two token operators, and a row that lacks one of the phrase's tokens cannot contain the phrase. A clause whose predicate is `None` is evaluated as today. This adds `reef/ranking.py` to the files of this package (four lines in `_score`).
5. Phrase candidates need nothing here: P22 item 4 already answers `ContainsTokenSequence` filters; a phrase inside a ranking formula is item 4.
6. Restructure `select`/`_select_keys` while doing this (review item, line 914): one function per route, each ending in "return rows and corpus" or "decline with a recorded reason".

*Fallback, equality.* Scores: unchanged code, already proven bit-identical to `_bm25` (`reef/ranking.py:114-162`). Statistics: those of the whole namespace, as the scan. Order: `(-score, typed id)` as `rank` (`reef/ranking.py:475-476`). The engine still applies the complete filter to the fetched rows (`:484-485` (re-opened)); the test build asserts it drops none when the predicate has no residual. Rows with score zero are never returned, as `rank` drops them (`reef/ranking.py:475`). Accounting by the rule: these requests scan today, so `account_scan()`. Errors: every route starts after the limit, the BM25 options and the filter were validated in today's order.

*Files.* `reef/text_index.py`, `reef/ranking.py` (item 4b only), `tests/test_r7_bm25_stream.py`, `tests/test_r8t_bm25_union.py`, `tests/test_bm25_page.py`, new `tests/test_bm25_filtered.py`, entries in `benchmarks/read_perf/responses.json`.

*Tests.* P02 families `bm25_filter`, `prefix`, `formula` with: terms present in every document and in none; a filter matching nothing, everything, exactly the page; score ties across the page boundary and across chunk boundaries of the rank-then-test route; offsets; numeric ids; a filter with a residual `Glob`; `Not` and `NotIn`; a date range beside the `In`; the forced switch from the first route to the second (a filter that keeps 0.1% with common terms); rare terms with a broad filter (must take today's `_load` path with today's billing, checked through the plan record and the billing fields); a ranking with a phrase clause, a token clause and a `Fuzzy` clause, each beside a BM25 leaf. Prefix: equal to a whole term; matching no term; the only query token; ending in the highest code point; with stemming and folding; score ties. Formulas: random expression trees mixing BM25 leaves with `Decay`, `Dist`, `Attribute`, conditions, `Max` and `Product`, with and without filters. The oracle suite (`tests/test_oracle.py`) unchanged.

*Abandon.* If `bm25_sentence_in34` with limit 20 misses 200 ms, profile; the expected culprit is the full ordering of scores (replace by repeated partial selection). If the limit-10,000 form misses 800 ms, keep it and tell the application to stop asking for 10,000 rows (section 6), which it should do anyway. Item 4 is dropped if it does not at least halve the four formula rows.

*Size.* L. *Depends on.* P21, P22.

#### P32 (lane B). Vector search: ties without documents, filters by membership, a vector cache, the exact threshold

*Goal and acceptance.* `ann_100_ties` on 6,750 rows: at most 100 ms (today 580 to 700 ms). `ann_10` at full scale: at most 200 ms warm (773 ms), reading at most 0.5 MB from SQLite. `ann_10_in34` and the neural-vector rows of finding 6: a filtered search is never more than 20% slower than the same search without the filter when the predicate applies (today 50 to 140% slower). `ann_20_one_channel`: within 30 ms of the unfiltered time (197 ms more today). Eight concurrent limit-100 searches on the tie corpus add less than 200 MB to the resident size.

*Cause lines.* Below `REEF_ANN_EXACT_BELOW` (100,000) every query reads the whole vector column: `SELECT key, vec` (`reef/ann.py:38`, `:122-124`), 8,192 rows at a time, joined, converted to float64 and scored (`:137-148`); at 67,764 x 512 that is 139 MB of blobs, one row per vector, each on an overflow page. Ties: `nearest` keeps every key within a margin of the cutoff (`:182-197`), and the caller fetches all of them as whole documents (`reef/ann.py:261-262` (re-opened)), which `rank` turns back into a float64 matrix from JSON lists (`reef/ranking.py:316` (re-opened)). With a filter the planner keeps every distance (`:253-254` (re-opened)) and `_walk` fetches whole documents in distance order, parses each and applies the Python filter (`:268-290`); after 20,000 documents it gives up and the query scans.

*Design.*
1. `vector-stubs`. The rows handed to `rank` are `{"id": <typed id>, <column>: <vector as a list>}` built from the float32 values already in hand, not whole documents; only the page is completed afterwards (`reef/source.py:484-497`, extended to know which rows are stubs). A tie band of more than 1,000 rows is ranked in chunks of 1,000 by the engine's own `_dense` and merged by `(distance, id)`. Billing takes each stubbed document's size from its record header, as `reef/text_index.py:437-460` does, so the bytes billed equal today's fetch.
2. `vector-membership`. In `_walk`, for a predicate without a residual, each chunk of the distance order is tested with `SELECT key FROM docs WHERE name=? AND key IN (<chunk>) AND (<probe>)`; no document is read until the page is known, then stubs as in item 1. Accounting (made explicit by the review): today the walk bills every document it fetches, matching or not (`reef/ann.py:290` through `source.fetch`), and gives up after `filter_budget` fetched documents (`:287-288`), after which the request is answered and billed as a scan. The new walk bills every key of every tested chunk from the record header (one statement per chunk, as `_stubs` does), and when the tested keys pass `filter_budget` it calls `account_scan()` and goes on probing instead of scanning. Which tied keys fall into a chunk depends on the order in which keys reach the stable sort (`:275`), so every source of keys and distances, the cache of item 3 included, must present them in the order of today's statement (the primary key of `vectors`: key order). With a residual, the chunk's documents are read without vector text (`reef/source.py:72-89`; a filter can never name a vector, `reef/filters.py:102`) and the vector is attached from the index. The stopping rule (`:279-282`) is unchanged.
3. `vector-cache`. New module `reef/vector_cache.py`. Per (index identity, column): an immutable float32 matrix in key order, the key list, a key-to-row dictionary, and the revision `Rc` of the namespace (P15) at which it was read. Storage (redesigned by the review; the table `vectors` is not altered): a new table `vector_changes(name, col, rev, key, PRIMARY KEY(name, col, rev, key)) WITHOUT ROWID`, to which `ivf._apply` (`reef/ivf.py:133-183`) adds one row for every key whose vector it inserted, replaced or removed, with the namespace revision read at that point of the writing transaction; and a table `vector_change_floor(name, col, rev)` holding the revision below which the log is no longer complete. A query whose snapshot has revision `R`: if no cache exists, or `R < Rc`, or the floor of the column is above `Rc`, or the namespace has no revision, it runs today's code, and (except when `R < Rc`) hands the vectors it read to the cache as the new matrix at `R`. Otherwise it reads the keys of the log with `Rc < rev <= R` (one bulk statement), looks each of them up in `vectors` inside its own snapshot (a key found there is overlaid with that vector; a key not found is masked out), merges the overlay into key order, and scores with the same function as today, converting 2,048 rows at a time to float64. When the overlay exceeds 2% of the matrix, the query publishes the merged matrix as the new cache. The worker (P24) raises the floor and deletes older log rows when a column's log passes 100,000 rows, and at every start raises the floor of every column to the current revision and empties the log (the cache of a new process is empty, and a build that does not know the log may have written in between). The first version stamped a revision into `vectors` and kept one "last delete" revision per column. The review found two faults: the insert in `ivf._apply` names no columns (`reef/ivf.py:160`), so after an added column an older build fails every vector write (reproduced on an in-memory table), and a single deleted document discarded the whole cache, which in a chat application means most queries pay the full read. A third fault lay in the revision itself and is repaired in P15 (it could go backwards while the index identity stayed, `reef/index.py:205-206`). Memory is bounded by `REEF_VECTOR_CACHE_BYTES` (default 512 MB, least recently used column out first, 0 turns it off). A rebuild gives the index a new identity (`reef/index.py:172-175`), so a rebuilt or branched namespace never meets an old matrix.
4. Exact threshold: with the cache, the exact scan costs arithmetic only. Measure the largest column that answers `ann_10` in 200 ms warm (section 5) and make that the default of `REEF_ANN_EXACT_BELOW`. Above it, search stays approximate and documented.
5. Memory guard: `REEF_QUERY_MEMORY_BYTES` (default 0, off): a counter in `IndexedSource` where documents are decoded; a request over the budget answers 503 with a fixed message.
6. Before item 1: check whether a query vector is rounded to the stored element precision before distances are computed (open, never verified review finding). Whatever the answer, do not change it here; record it in the plan's log and make the stub test cover it.

*Upgrade.* Two `CREATE TABLE IF NOT EXISTS` statements at start where the index tables are created (`reef/index.py:70-81`); no existing table changes, no rebuild, no pass over the vectors, and the write lock is held for the two statements only. An older build that opens the file does not know the two tables and leaves them alone; its writes are not logged, which is why the new build raises every floor at start. The two tables are not added to `index.TABLES`, so a branch or copy does not copy them; a branch gets a new index identity (`reef/index.py:222`) and therefore an empty cache, and `index.drop` deletes their rows by name. Encrypted namespaces have no index and are unaffected.

*Fallback, equality.* `rank` stays the only code that orders the answer and computes `$dist`. Stubs: `_dense` reads only `row["id"]` and the vector (`reef/ranking.py:298-322` (re-opened)), so a stub gives the same result as the document if its vector equals the stored one: vectors are rounded to their element type before they are stored (`reef/schema.py:405-427`) and the index holds exactly those values (`reef/ivf.py:72-74`; the verifier compares them, `reef/index.py:326-335`). Chunked ranking equals one call because each row's distance does not depend on the other rows (`reef/ranking.py:281-295`); the one known exception, euclidean above 8,192 dimensions, is declined by P12. Cache: the matrix holds the column as of `Rc`; every key whose vector changed or disappeared between `Rc` and `R` is in the log (the floor proves the log is complete over that range, the state stamp of P15 proves the revision did not restart), and its value is read from the query's own snapshot, so the overlaid matrix is the column as of `R`; the arithmetic per row is unchanged and the rows are in today's order. Membership: the candidate test changes from "fetch and evaluate" to "probe", equal by the predicate's exactness.

*Files.* `reef/ann.py`, `reef/ivf.py`, `reef/vector_cache.py` (new), `reef/source.py`, `reef/index.py`, `reef/worker.py` (the pruning job), `reef/recall.py`, `tests/test_recall_memory.py`, `tests/test_index.py`, new `tests/test_vector_cache.py`, `tests/test_simulation.py` (the cache as a second configuration).

*Tests.* Property: for random vectors of each element type, both metrics and random chunkings, chunked-and-merged `_dense` equals one `_dense` call bit for bit; a stub's vector equals the document's for f16, f32 and i8. Cache on against off under interleaved upserts, replacements, patches that null a vector, deletes, `delete_by_filter`, a rebuild and a branch, with readers holding old snapshots while writers advance. P02 family `vector_filter` with filters keeping 0%, 0.1%, 6%, 50% and 100%, ties at the cutoff among passing and failing rows, and a filter that would raise (must decline, as now at `reef/ann.py:241-242`). Edges: zero vectors under cosine; equal vectors with numeric and string ids; a base64 query; non-finite distances (must still decline, `reef/ann.py:146-147`); limit plus offset beyond the column. A delete and a re-insert of the same id between two queries; one deleted document among 10,000 (the cache must be kept and the row masked); the log pruned while a reader holds an older cache (it must reload); a filtered walk with ties at a chunk boundary, cache on against off, comparing the billing fields; an upgrade (`index.upgrade`) between two queries. Upgrade from a database written by `08db7a8`, and the way back: the older build writes vectors to the upgraded file and the new build then starts and answers correctly. `tracemalloc` on the selection step as `docs/history/reports/r2-recall-memory.md` did.

*Abandon.* If `ann_10` misses 300 ms warm with the cache, add float32 preselection (score in float32, keep everything within a proven rounding bound of the cutoff, score only that band in float64) as a follow-up package with its own written error bound; do not lower the exact threshold instead. Drop item 3 if its differential run under concurrent writers cannot be made equal in three days; items 1 and 2 stand alone.

*Size.* L. *Depends on.* P15 (revision and state stamp), P21 (predicate), P12 (wide vectors declined), P24 (worker).

### Round 4: the remaining stalls

Lane A: P43, then P44, then the decision P45. Lane B: P41, then P42.

#### P41 (lane B). Index builds in short steps (start-up backfill, upgrade, command-line rebuild)

*Goal and acceptance.* During the backfill of a 67,764-row namespace a post to another namespace stays under 100 ms (today it waits for the whole rebuild and can fail after 15 s). A kill during the backfill loses at most one step. The built index equals the single-transaction rebuild row for row.

*Cause lines.* One namespace is rebuilt or upgraded in a single write transaction (`reef/index.py:261-273` (re-opened); `rebuild` at `:166-190`). A write to a namespace without a valid index returns early or drops the index (`reef/index.py:142-147`).

*Design.* New module `reef/builder.py` and a table `index_builds(name PRIMARY KEY, kind, cursor, target)`. A build walks the documents in key order; each step is one short write transaction (through P15's writers' queue, on P24's worker) that writes the index rows of the next documents and advances the durable cursor; the step size adapts so that a step holds the lock about 50 ms. While a build from nothing runs, `index_meta.version` holds a value that `valid()` (`reef/index_meta.py:132-144` (re-opened)) rejects, so every query scans, as it does today before a rebuild has committed; no query can see half an index. An upgrade from format 4 is different (found by the review): today such a namespace keeps answering from its index until the upgrade commits (`reef/index.py:84-91`), and a stepwise upgrade must not take that away for its whole duration. The version therefore stays at 4 while the missing structures are built in steps, exactly the state queries already handle (`IndexedSource.current` is false, so nothing reads the ordered index), and the last step writes the current version. `index.update` today drops the index of a namespace whose version it does not know (`reef/index.py:144-147`); it learns the build marker and applies the cursor rule below instead, and an older build that meets the marker drops the index, which is safe. Ordinary writes during a build maintain the built part: for a changed or deleted key at or before the cursor the index rows are replaced or removed with the existing per-key code; keys after the cursor are left to the builder. The last step verifies the document count, writes the real version, signature and `changes=0`, and queues vector training. A stop request takes effect between steps. `python -m reef.index rebuild` uses the same builder.

*Files.* `reef/builder.py` (new), `reef/index.py`, `reef/index_meta.py`, `reef/maintenance.py`, `reef/worker.py`, `reef/index_cli.py`, `tests/test_index.py`, `tests/test_index_maintenance.py`, `tests/test_crash.py`, `tests/test_operability.py`.

*Tests.* All index tables equal a single-transaction rebuild after random writes interleaved with builder steps; `index.verify` empty; a crash between steps resumes; writes to keys before and after the cursor; the namespace deleted, copied or branched during the build; upgrade from format 4 (`reef/index.py:193-207`).

*Abandon.* None; if "maintain the built part" cannot be proven, writes during a build mark their keys in a small table that the builder re-reads before finishing.

*Size.* M. *Depends on.* P24.

#### P42 (lane B). Text option changes build beside the old postings; newly enabled indexes scan until built

*Goal and acceptance.* The schema request of finding 13 (`ascii_folding: true` on 67,764 rows) answers in under 100 ms (today 38.5 to 44.6 s); no other write waits longer than one build step (50 ms); BM25 on the field keeps its indexed speed during the build and returns results under the old options until the switch, as the reference documents ("the old settings keep serving until it's done"); the metadata shows `index: {"status": "updating", ...}` until then.

*Cause lines.* The schema route calls `store.write` inside a write transaction (`reef/api.py:558-563`); `text_index.update` deletes every posting, length and total of each changed field (`reef/text_index.py:110-113`) and tokenizes every document again (`:128-131`). The same pattern exists for enabling `filterable` (`reef/attributes.py:106-109`, `reef/ordered.py:290-293`) and for the check of long strings (`reef/store.py:673-687`).

*Design.* A table `text_fields(name, field, stored, config, state, cursor)` maps a schema field to the value stored in the `field` column of `postings`, `text_lengths` and `text_totals`. No row means "stored under its own name", which is every existing database, so nothing is migrated. A change of options commits at once: it records the wanted configuration with state `building` and a new stored name (the field name, a separator that attribute names cannot contain, a counter) and leaves the effective configuration and the old postings alone. The builder (P41) writes the postings under the new stored name in steps. Ordinary writes maintain both sets while the build runs (the per-key code, `reef/text_index.py:115-127`, is idempotent). When the cursor reaches the end, one short transaction makes the new configuration effective and points the field to the new stored name; the old postings are deleted in steps. Queries, index path and scan alike, use the effective configuration at every moment, so they agree with each other. The review found that this sentence had no mechanism behind it: the tokenizer configuration is read from the schema in many places (`reef/filters.py:83-88` and `:222`, `reef/ranking.py:36`, `reef/text_index.py:59-65`, `reef/highlight.py`), and whether an index may be used at all is decided by comparing a signature of the schema (`reef/index_meta.py:93-105`, `:132-144`). The mechanism is: the stored schema holds the wanted configuration (so the schema route shows what the client set); `Store.info` (`reef/store.py:420-431`) returns as `info["schema"]` the *effective* schema, with the full-text configuration of every field under construction replaced by the one in force, and the wanted one under `info["wanted_schema"]`; every reader keeps using `info["schema"]` and needs no change; the signature is computed from the effective schema; writes validate rows against the wanted schema and maintain both sets of postings. Where nothing is built (`REEF_INDEX=0`, an encrypted namespace) there is no field under construction and the change is effective at once, as today; the differential run of this package therefore compares the index path with the scan inside the same process, not with a second server started with `REEF_INDEX=0`. An older build reads the wanted configuration from the stored schema, finds the signature different and distrusts the index (it scans, and drops the index at its next write, `reef/index.py:144-147`): slow but correct. Each row of `text_fields` stores the state stamp of P15 at its last step; a build that finds a different stamp after a restart starts again. Every statement over the postings tables takes its field value from one function `text_index.stored_field(db, name, field)`; this includes the token leaves of `reef/predicate.py` and the statements of P31, which this package edits for that purpose only. For a field that had no full-text search, and for newly enabled `filterable`, there are no old settings to serve: the planners decline that field ("index not built") and queries scan until the build finishes.

*Files.* `reef/text_index.py`, `reef/predicate.py` (the one call), `reef/attributes.py`, `reef/ordered.py`, `reef/builder.py`, `reef/store.py`, `reef/index.py`, `reef/index_meta.py` (the signature), `tests/test_schema.py`, `tests/test_schema_properties.py`, new `tests/test_text_rebuild.py`. If the metadata status is computed inline in `reef/api.py:126-130`, lane A makes the one-line change to call the function this package provides.

*Tests.* After each builder step, with random writes interleaved, the index path equals the scan under the effective configuration (the differential runner of P02). After the switch, `index.verify` is empty and the postings equal a rebuilt copy. Edges: a second option change during a build (the running build is abandoned and its rows deleted in steps); the namespace deleted, copied or branched during a build (`index.clone`, `reef/index.py:210-225`, copies the mapping or finishes as "not built"); a crash between steps; documents without the field, empty texts, string arrays; `text_totals` after deletes during the build; an encrypted namespace (nothing to build).

*Abandon.* If serving the old postings during the build cannot be proven equal to the scan under the old configuration, fall back to "commit at once, scan that field until rebuilt" (about 180 lines less) and state that search on the field is slow for the duration of the build.

*Size.* L. *Depends on.* P41, P31 (same file, earlier round).

#### P43 (lane A). Pinned namespaces through the index; provider calls outside the transaction and the slot

*Goal and acceptance.* The first query after a write on a pinned, indexed namespace costs the same as on an unpinned one within 20% (today it decodes the whole namespace, about 5 s per 50,000 documents by the round r8 figures), and the process holds no decoded rows for it. A hanging provider occupies neither an execution slot nor a read snapshot: with eight searches waiting for a provider that does not answer, a BM25 query without `Embed` still answers in its normal time.

*Cause lines.* A pinned namespace never uses the index (`reef/api.py:586-587` (re-opened)); its first query after any write loads and decodes every document (`reef/readers.py:55-62`, `:186-242`; the pin generation changes on every write, `reef/store.py:65-67`). `run_search` resolves `Embed` expressions and reranking inside the read transaction and the execution slot (`reef/api.py:583-597` (re-opened), `reef/models.py:520`, slot at `reef/store.py:481` (re-opened)).

*Design.*
1. Pinned and indexed: serve through `IndexedSource` and keep only what pinning promises to the client: the worker limit, the `pinning.status` numbers (`reef/readers.py:162-169`), exemption from the namespace gate (`reef/admission.py:45-47` (re-opened)), and the `cache_hit_ratio` sequence (cold on the first read of a generation, hot after), reproduced from a small per-generation marker instead of a loaded snapshot. Encrypted pinned namespaces keep the snapshot.
2. Split the search into resolve, query, rerank. Resolve: read the schema in a short transaction, validate the whole request as today (`reef/models.py:515-519`), resolve the `Embed` expressions (cache of P14, then provider) with no transaction and no slot held. The query deadline starts when the request arrives, not when the slot is taken (today it starts in `query_slot`, `reef/store.py:481`), so the provider time still counts against `REEF_QUERY_TIMEOUT_SECONDS` and a request cannot take the provider limit plus the query limit. Query: take the slot, open the transaction, check that the namespace is the same one (lifetime generation, `reef/store.py:33-43`) with the same embedding configuration (which cannot be changed in place, `reef/schema.py:151-152`, `:187-188`); if not, repeat once. Rerank by a model: after the transaction is closed.

*Fallback, equality.* A pinned snapshot is the committed state the reader's transaction sees (`reef/readers.py:186-190`), so it equals the scan, which the index paths equal. The query sees the same vectors as before the split; one request still reads one snapshot.

*Files.* `reef/api.py`, `reef/readers.py`, `reef/models.py`, `tests/test_pinning_status.py`, `tests/test_reader_fixes.py`, `tests/test_models.py`.

*Tests.* Every request of P02's generator against the same namespace pinned and unpinned gives the same text except the two cache fields, whose sequence is asserted separately. Check first whether the locked responses include a pinned namespace (not verified). A schema replaced between resolve and query; a namespace deleted and recreated between them.

*Size.* M. *Depends on.* P14, P21.

#### P44 (lane A). One result per group; shared work in a multi-query; validation before the first read

*Goal and acceptance.* `bm25_per_thread` at full scale: at most 80 ms (today 10.4 s); one result per document over 3,039 passages: at most 80 ms (13.5 s). `multi_four_counts`: at most 1.3 times one of its parts (today 4.2 times, and 503 at full scale). An invalid request such as `top_k: -1` reads no document before answering 400 (today it scans twice).

*Cause lines.* Every planner needs to know at how many leading rows the page ends, and with `per` that depends on the rows (`reef/text_index.py:498-500` (re-opened), `reef/ann.py:219-221` (re-opened), `reef/source.py:102-113`). Sub-queries run one after another on one source (`reef/query.py:539`) and share decoded rows but not what is derived from a filter (`reef/source.py:264-268` (re-opened) remembers per sub-query object only).

*Design.*
1. `per-deepen`, in `IndexedSource.select` (`reef/source.py:232-255` (re-opened)): for a part with `limit.per`, call the planners with a copy of the part whose limit is the plain number N and no `per` (N starts at four times `offset + limit`), and run the engine's own `_page` (`reef/query.py:121-134`) on the ranked result. `_page` reads the `per` attributes from each row (`:128`), and the planners may return stubs that hold only the id (`reef/text_index.py:437-460`, used when there is no filter, `:482-483`) or the id and a vector (P32). On stubs every group key would be null and the page would hold at most `per.limit` rows, so (found by the review) the N ranked rows are completed with the `per` attributes before `_page` runs: read from the attribute and ordered indexes through `bulk.columns` when every `per` attribute is indexed there and has no unposted values, else the documents are fetched without vector text. They are billed as today's scan (`account_scan()`). If `_page` kept fewer than `offset + limit` rows and the planner returned N rows (it was not exhausted), double N and repeat; decline to today's path when N would exceed 10,000 minus the offset or `filter_budget`. The planners themselves are not edited: they see a request without `per`.
2. `filter-memo`: per request, keyed by the exact JSON text of the filter: the compiled predicate, its key sets and counts, and for scans the list of rows that passed. About 40 lines in `reef/source.py`.
3. Validation before reading: move the checks that today run after `source.select` to before it where their order relative to other errors allows; the plan record (P21) gets a test that an invalid request has no `scan` entry.

*Fallback, equality.* `_page` walks the ranking in order and stops when it has kept `offset + limit` rows; its result depends only on the rows up to that point. A planner's first N rows are the first N of `rank`'s order (their existing contract), so `_page` over them equals `_page` over everything whenever it stops inside them or they are all there is. A filter is a pure function of the snapshot and all sub-queries read one snapshot, so reuse cannot change a result; an error is raised by the first sub-query that evaluates the filter, as now.

*Files.* `reef/source.py`, `reef/query.py`, `tests/test_r9p_pages.py`, `tests/test_query_validation.py`, new `tests/test_per_limit.py`.

*Tests.* Family `per` of P02: every row in one group (the walk exhausts and must equal the scan); null and missing group values (one group, `reef/query.py:128`); array-valued group attributes; `per.limit` above 1; offsets; score ties across the N boundaries; BM25 without a filter and a vector search without a filter (the two stub cases); a `per` attribute that is an array, a long string, and missing. Any multi-query equals the list of its sub-queries run alone on the same snapshot, including one that fails in third position. `tests/test_query_validation.py` and `tests/test_r8_validation.py` pin the validation order and must pass unchanged.

*Size.* M. *Depends on.* P31, P32 (their paths are what gets deepened).

#### P45 (lane A). Decision: reader processes

*Status:* measured, threshold missed on three of five shapes, pool proposed and not built. `REEF_READ_PROCESSES` is read by no code.

Not a build package. After P44, run `benchmarks/read_perf/sweep.py` on an idle four-core host. If four clients get at least 1.5 times the answers per second of one client on all five shapes, record the numbers, set the default of `REEF_MAX_CONCURRENT_QUERIES` to the best value of the sweep, and close the question. Otherwise propose, as its own round, a pool of reader processes on the same write-ahead-log database: the parent keeps HTTP, authentication, body parsing, admission (the gate the Lean model checks stays in one process), writes, the vector cache and the provider calls (already outside the query since P43); `REEF_READ_PROCESSES` spawned workers each open the database read-only (`reef/store.py:296-316`, `:369-376`, which does not take the single-server lock, `:318-319`), run what `search_admitted` runs, and return the encoded answer. Strong consistency holds: a reader sees every commit that finished before its transaction started, across processes. This leaves the "one process" model, costs one worker's memory each (estimate 60 to 120 MB, not verified), and needs the owner's approval; target then: four clients get at least 2.5 times one client.

### Round 5: storage size

Lane A: P51. Lane B: P52.

#### P51 (lane A). Vectors in binary inside the document body

*Status:* built. Beyond the design below, the index refers to the vectors in documents of format 2 instead of holding copies, and the command is `python -m reef.rewrite`.

*Goal and acceptance.* On the application's 512-dimension database: documents shrink from about 10.3 KB to about 4 KB each (247 MB to about 96 MB; the file from 416 MB to about 265 MB), measured with `python -m reef.maintenance stats`. Every response, billing fields included, is byte-identical between body format 1 and 2 across the whole test suite.

*Cause lines.* The body is the JSON text of the whole row, vector included (`encode(row)`, `reef/store.py:762`, `:568`): a 512-number float32 vector is 10,764 bytes as text against 2,048 in binary; the index holds a second copy (`reef/ivf.py:23-26` (re-opened)).

*Design.* A second body format: the JSON text of the row without its dense single-vector attributes, followed by their values as little-endian binary in the declared precision, behind a first byte that cannot start JSON, so the two formats are told apart per document. All places that decode a body (`reef/store.py:256`, `:271`, `:443`; `reef/source.py:227`, `:381`, `:463`, `:478`) go through one function (this also removes the duplicated fetch-by-key, review item at line 994); the cut of unread vectors (`reef/source.py:72-89`) becomes "do not attach". The length of the JSON text is what Reef reports as billed and approximate bytes (`reef/index_meta.py:38-48` (re-opened), `:117-121` (re-opened), `reef/text_index.py:452`, `reef/store.py:443`, `reef/api.py:134`), so it is stored in a new nullable column `payloads.size`, and the triggers and the two queries read `coalesce(size, length(body))`. Bodies stay the only authority; encrypted bodies are sealed as a whole (`reef/layout.py:113-118`); branches keep sharing payloads.

*Upgrade.* Old bodies stay readable forever. New writes use format 2 only when `REEF_BODY_FORMAT=2` is set (default 1 for one release, because an older build cannot read format 2). `python -m reef.maintenance rewrite --body-format 1|2` converts in short steps on the worker; going back to an older build needs the rewrite to 1 first, and the start refuses with a clear message if it meets format 2 while configured for a build that cannot read it (the check is in the new build; the README states the order).

*Files.* `reef/store.py`, `reef/source.py`, `reef/layout.py`, `reef/index_meta.py`, `reef/maintenance.py`, `reef/text_index.py` (the size read at `:452`), `reef/api.py` (`:134`), `tests/test_storage_edges.py`, `tests/test_layout.py`, new `tests/test_body_format.py`.

*Tests.* Property: every row survives encode and decode unchanged in both formats (all vector precisions, null vectors, multi-vector and sparse attributes which stay in the JSON part, attribute names that need escaping, empty documents). The whole suite once with each format, including the 207 locked responses and the simulation. A mixed database with both formats in one namespace; an encrypted namespace; a copy from a format-1 into a format-2 namespace; `python -m reef.index check` on both; the triggers on a database upgraded from `08db7a8`.

*Abandon.* If any response differs between the formats and cannot be explained by the `size` column, keep format 1 as the only format.

*Size.* L. *Depends on.* P24 (worker), P32 (it reads vectors from the body in the scan path).

#### P52 (lane B). Opt-in extensions: strict filters, more date units, a distance limit

*Goal.* With `REEF_EXTENSIONS=strict-filters`, the request of finding 21 answers `400 Unknown attribute 'chanel_id' in filters; known attributes: channel_id, ...`. With `date-units`, `["DateTrunc", "month", "ts"]` answers 200 with one group per month. With `max-distance`, a vector query with `"max_distance": 0.6` returns only rows whose `$dist` is at most 0.6 (finding 29). Unset, every request behaves exactly as before and the locked responses and `scripts/compat.py` run with it unset.

*Design.* `REEF_EXTENSIONS` is a comma-separated list read once in `reef/config.py`; an unknown name stops the start. `strict-filters`: in `_single`, before the filter is compiled (`reef/query.py:424-426`), reject a query filter (not a write condition, not a filter write) that names an attribute which is neither `id`, nor in the schema, nor an embedding alias (`reef/schema.py:219-221` (re-opened)); on a namespace without documents every name is unknown, which is the documented price of the setting. `date-units`: `DateTrunc` also accepts `week` (Monday), `month`, `quarter`, `year`; `DatePart` also `month`, `year`, `weekday`; all in UTC like the existing units (`reef/aggregate_expr.py:19`, `:45-50`, `:104-119`). Grouped expressions are always computed from documents (`reef/query.py:383-384` (re-opened)), so there is one implementation. `max-distance`: `max_distance` joins the accepted query fields (`reef/query.py:25-37`, checked at `:409-410` (re-opened)) for a part whose `rank_by` is `ANN` or `kNN`; in `_single`, the ranked list (`reef/query.py:443` (re-opened)) is cut at the first row whose distance exceeds the value, before `_page` applies offset and limit. There is one implementation for the index path and the scan, and it is exact on both: the index path hands `rank` a set that contains the first `offset + limit` rows of the full order, and cutting a list sorted by distance at a threshold commutes with taking its first rows. A TypeScript caller needs a cast for the extra field. A section "Reef extensions" in README and `COMPATIBILITY.md`.

*Files.* `reef/config.py`, `reef/query.py`, `reef/aggregate_expr.py`, `README.md`, `COMPATIBILITY.md`, `tests/test_local_extensions.py`, `tests/test_aggregate_expr.py`.

*Tests.* Unknown name at top level, inside `And`, `Or`, `Not`, with each negated operator, in each sub-query; write conditions and filter writes unchanged in both modes. `max_distance` with ties exactly at the value, with a value below every distance (no rows), with offsets, with a filter, through the index and with `REEF_INDEX=0`; rejected with 400 for a BM25 or attribute ranking. Truncation against Python's calendar: first and last second of a month and a year, 29 February, the ISO week around New Year, null values, dates with offsets. `tests/test_aggregate_expr.py:52` (which asserts that `week` is rejected) passes with the extension unset.

*Size.* S. *Depends on.* P13.

### Round 6: only on request or on evidence

Each of these is listed so that nothing is lost; none is scheduled or built (`REEF_FILTER_WRITE_CHUNK_ROWS` of P62 is read by no code). The trigger is what would have to be observed first.

| Package | What | Trigger |
| --- | --- | --- |
| P61 | Extension `embed-on-patch`: a patch of an embedding source embeds the new text before the lock and writes the vector with the patch (`reef/writes.py:80-86`, `reef/store.py:612-656`) | An application needs redaction without the read-then-upsert window |
| P62 | Chunked filter writes: with `*_allow_partial` set and `REEF_FILTER_WRITE_CHUNK_ROWS` configured, phase 2 of P15 runs as several short transactions; the request is then no longer one atomic step | Posts must stay under 250 ms during bulk edits (the 100 ms target of finding 7 is reachable only this way) |
| P63 | Exact top-k for formulas by score bounds (text ranking merged with the ordered index for `Decay` parts) | A client needs boosted ranking under 200 ms at this scale |
| P64 | Vectors packed 32 to a row (2,073 instead of 4,697 bytes per 512-dimension vector, measured on a scratch file by the write-side analysis); sharing vectors between a branch and its source | Disk size or cold-start vector load still hurts after P32 and P51 |
| P65 | A table of text digests so an upsert of unchanged text reuses its stored vector across restarts | Re-indexing with unchanged texts is common and the provider is paid per token |
| P66 | Radius-bounded exact probing above the exact threshold | An offline count shows it would probe under a quarter of the clusters on real embeddings (section 5) |
| P67 | Integer document numbers and packed posting blocks with a maximum score per block | A sentence query without a filter exceeds 200 ms, or the per-probe cost of the predicate proves too high |
| P68 | A trigram index for fuzzy, glob and regular expressions; strings in the ordered index; the legacy v1 route on the index; group ordering; a query over several namespaces | A client demonstrates the need |

---

## 4. Rounds and gates

A round is merged only when its gate passes on an idle host. The gate is the same list every round; the last line differs.

1. `scripts/verify.sh` green: lint, formatting, the whole pytest suite, the Lean comparisons (`python -m scripts.check_refinement`, including the 2,187 gate traces and the storage and aggregate traces), the replay corpus, the 121 SDK fixtures, the model and retry fixtures, both TypeScript checks.
2. The 207 locked responses byte-identical (`benchmarks/read_perf/responses.json`), plus the entries added by this and earlier rounds. An entry may change only in a commit that says which and why.
3. Simulation and fuzz with fresh seeds in addition to the fixed ones: `REEF_TEST_SEEDS=<8 new seeds> REEF_TEST_STEPS=2048 python -m pytest -q tests/test_simulation.py` and `REEF_WIRE_SEED=<new> REEF_WIRE_STEPS=3000 python -m pytest -q tests/test_wire_fuzz.py`. Seeds are recorded in the round's report.
4. Differential run: `REEF_DIFF_QUERIES=20000` per family touched by the round, with three new seeds, zero differences, once with the default thresholds and once with the shrunk ones (P02 item 6); and the deadline pass with 2,000 requests per family.
5. Latency against the previous round's commit: `benchmarks/read_perf/run.py` five runs per revision, compared with `benchmarks/read_perf/compare.py` (median of each run's p50, p95 and p99, relative margin and absolute floor as it stands, `MARGINS` at line 43 (re-opened)); no operation regressed. From Round 2 on also `sweep.py` (three repeats) and from Round 1 on `write_perf.py` (three repeats); their outputs are committed under `docs/reports/r10/round-N/`.
6. The round's acceptance numbers, each measured by the named shape or probe, three repeats, median reported.

| Round | Lane A | Lane B | Round-specific gate |
| --- | --- | --- | --- |
| 0 | P01 | P02 | Baseline committed and reproduces the findings within a factor of two; the three planted faults are caught by the differential run; container job green |
| 1 | P11, P16, P12, P13 | P14, P15 | Abandoned-request probe; a long statement beside three busy clients (P11); `newest_in34` and one-word BM25 under the sweep (P16); `bm25_and_single_eq`, `bm25_highlight`, `bm25_sentence_in34` at most 1.5 s; write probes (a) to (c) with the lock-held histogram; provider tests with the stand-in; database written by `08db7a8` upgrades, and `08db7a8` still reads and writes the upgraded file |
| 2 | P21, P22 | P23, P24 | Predicate property run (20,000 filters); `newest_in34` under the sweep (context switches under 5,000 per 40 requests; four clients at least one client); the count and group shapes; write probe (e); old-against-new database comparison; `explain_query` names the scan for every shape still scanning |
| 3 | P31 | P32 | All `bm25_*`, `word_*`, `phrase_*` and `ann_*` shapes; `ann_10` warm again after one document was deleted; cache on against off under the simulation; `08db7a8` writes vectors to the upgraded file and the new build answers correctly afterwards; resident-size check with eight concurrent tie searches |
| 4 | P43, P44, P45 | P41, P42 | Schema-change probe (d); backfill with a concurrent post; pinned against unpinned differential; `bm25_per_thread`, `multi_four_counts`; the sweep that decides P45 |
| 5 | P51 | P52 | Whole suite under both body formats; `maintenance stats` on the application's database before and after `rewrite`; downgrade path exercised (rewrite to 1, start `08db7a8`) |

Every round that changes a table or a trigger (1, 3, 4, 5) also runs the way back: the previous release opens the upgraded file, writes and reads, and the new build then opens it again. Within a round the two lanes merge independently; the gate runs on the merge of both. The order of lanes across rounds is fixed by file ownership: a file belongs to one lane per round, and the lists in section 3 are the whole truth about it.

---

## 5. Risks and open questions, each with its measurement

| Question | Why it matters | Measurement | Decides |
| --- | --- | --- | --- |
| Does the collapse of finding 1 reproduce on idle cores, and how much remains once row transfer is gone? | The absolute numbers were taken on a busy machine; a one-off check without Reef saw an 11-fold drop at four threads where the finding saw 35 to 50. JSON decoding, tokenizing and numpy also trade the interpreter lock. | P01 `sweep.py` at `08db7a8`, then after P22 and after P44 | Order of Rounds 2 and 3; P45 |
| What does the watchdog cost, and does an interrupt always arrive? | Two lock operations per query; `interrupt()` is called from another thread. | P11: p50 of the five benchmark operations with and without registration; 1,000 interrupts at random moments of a long statement, each must end it within 50 ms and never touch the next query | Registering only queries older than 50 ms |
| Does every query pay for a cold connection? | Every transaction opens a new connection (`reef/store.py:369-376`), which starts with an empty page cache of 2 MB and parses the schema again; the probe-heavy statements of P21 and the vector read may suffer more than the scratch measurement showed (that used one warm connection). Not verified. | P01: the five benchmark operations and `ann_10` with `PRAGMA mmap_size` of 0 and of 1 GB, and with a small pool of reused read connections | A one-line pragma in `Store.transaction`, or a connection pool as its own small package before P21 |
| Does the aggregated key transfer survive every string on the container's SQLite? | Older releases cut text at a zero byte inside JSON functions; the review saw 3.53 keep it. | P16's start-up self-test, reported by P01's container job | Bulk form or row form in production |
| What does it cost to build the set of 60,000 matching keys? | The `IN (SELECT ...)` form was measured at 47 ms for 25,000 keys on a scratch file; `bm25_sentence_in34` with limit 10,000 and the grouped counts build the full-scale set. | P21's micro-benchmark, at 60,000 members | The 400 ms target of P31's limit-10,000 form and the 100 ms targets of the grouped counts in P22 |
| Cost of the predicate's two forms on Reef's real tables | Measured only on a scratch file of 30,000 documents (5 microseconds per correlated probe; 47 ms to build and use a 25,000-key set). | P21: a micro-benchmark over the `chat` corpus at full scale for each leaf form and both forms, committed with the package | The thresholds in P22 item 1 (20,000; one eighth) and P31 item 1 (1,000; 20,000 tested keys) |
| Does one statement per batch fix finding 15? | The lock hand-over per statement is inferred, not measured. | P01 `write_perf.py` (e) before and after P23 item 1 | Keep item 1, or measure `sys.setswitchinterval` (the finding saw 3 times at 0.01 ms) as an operator setting |
| How do finding 7's times split into scan and index maintenance? | The plan assumes about 10 s of the 12.3 s is the scan; the finding was measured beside a searching client. | P01 `write_perf.py` (a) to (c) without the searching client, with timers around the scan and around `index.update` | Whether P15 alone reaches 3 s; the priority of P62 |
| Best default for `REEF_MAX_CONCURRENT_QUERIES` | With per-row paths 1 is best; after Round 3 probably the core count. A query waits only 0.8 s for an execution slot (`reef/store.py:473` (re-opened)), so a low value turns into 429 answers behind a slow query. | `sweep.py` under 1, 2, 4, 8 after each of Rounds 1 to 3 | The default, and whether the execution wait needs its own longer setting |
| Largest column the exact vector scan answers in 200 ms warm | Sets `REEF_ANN_EXACT_BELOW`; recall above it was 0.31 on unclustered data at the earlier default. | After P32 item 3: `ann_10` warm at 50, 100, 200 and 400 thousand vectors of 384 and 512 dimensions | The default threshold |
| Would radius-bounded probing be worth building? | It would make search exact above the threshold, but may probe nearly everything on high-dimensional data. | Offline, no server: on the Gaussian and clustered benchmark corpora and one real embedding set, count the clusters a query must probe under the triangle bound | P66 only if under a quarter of the clusters |
| Memory of one reader process | Decides whether P45's pool fits the 4 GB limit of `compose.yaml:44`. | Resident size of a process that imported Reef and opened the database read-only | P45 sizing |
| Do the locked responses contain a pinned namespace? | P43 changes the pinned path. (Settled by the review for 429: the lock holds statuses 200, 400, 401 and 404 only. The lock stores hashes, so shapes must be read from `benchmarks/read_perf/shapes.py`.) | Read `shapes.py` and `run.py` for a pin request | Whether lock entries are regenerated deliberately |
| Does SQLite on the deployment's Python release the interpreter lock per step as observed on 3.13? | The row-transfer table was measured on CPython 3.13; Reef targets 3.12. | Repeat the four-line check of the read-side analysis under 3.12 in P01 | None expected; confirms the mechanism |
| Container build | Never run: wheels for every dependency, read-only root, health check, graceful stop, 512 process ids. | P01 `docker-smoke` | A build stage if a wheel is missing |
| A delete on a truly full volume | The existing test limits the page count; a real full disk must still append to the write-ahead log. | P24's loop-mounted volume test | The emergency reserve file |
| Isolation change of filter writes | P15 moves concurrent filter writes from serializable to the reference's Read Committed. | None; an owner decision | Approve, or keep `REEF_FILTER_WRITES=locked` as the default |

Risks without a measurement, stated plainly. The predicate compiler is the largest single source of possible wrong answers; its defence is that the engine re-applies the full filter to every fetched row (so a wrong predicate can lose rows but never add wrong ones) and that the property test compares key sets directly. Counts have no such second check, so the count and group paths rely entirely on the differential run and the index verifier. The vector cache is the second largest; it is switchable and falls back on any doubt. P42 touches every reader of the postings.

---

## 6. End-to-end acceptance: what the Shoal application removes

When a round is merged, the application team removes the matching workaround, runs its own suites (`npm run findings`, the probe scripts, the scenario suite at both scales) and compares rows, totals and order with its SQL checks as before (223 and 108 comparisons found no difference at the start; they must still find none). The plan is done when all of the following are gone and the scenario suite's slowest wait at full scale is under 1 s (today 2.2 s after the workarounds, 39.1 s before them).

| Workaround in the application | Where | Removed after | Replaced by |
| --- | --- | --- | --- |
| One BM25 query per channel, three multi-queries of 16 per year, other conditions applied in the client | `apps/web/lib/scoped.ts`, `scopedTextQuery` (lines 42 to 54) | P12 item 8 for a filter that is only the channel list (same cost as the detour, one request); P31 for every filter and the full speed | One query with the full filter. This also removes the 16-slot multi-queries that cause `429 Namespace query concurrency limit reached` |
| Years searched one after the other (`SHOAL_FAN_OUT=1`) | `apps/web/lib/search.ts`, `fanOut` (lines 84 to 93) | P22 for counts and newest-first; P31 and P32 for search | All years in parallel |
| Loading up to 10,000 matches with four attributes and counting them in the client | `apps/web/lib/search.ts` (`textMatches = 10_000`, lines 13 and 109) | P22 | Recipe 1 below; the 10,000-row ceiling on totals disappears |
| No counting in a second request; own cancellation as the only protection | `apps/web/lib/search.ts` | P11 | Keep cancelling (it is right), but counts may run beside the search again |
| The embedding relay (proxy, retries of parts, memory of 5,000 vectors, provider messages) | `scripts/embedding-relay.ts` | P14 | `REEF_MODEL_PROXY=env`, `REEF_MODEL_RETRIES`, the vector memory |
| Marking matched words in the client | `apps/web/lib/highlight.ts` | P12 | `compute_attributes` with `Highlight` (optional; the client code may stay) |
| Asking for more rows and removing repeats per thread | search code | P44 | `limit.per` |
| A stored `month` attribute | indexer and search | P52 with the extension enabled (optional) | `["DateTrunc", "month", "ts"]`; keeping the attribute is equally good |
| Dropping vector hits that are too far, after loading 100 of them | `apps/web/lib/search-help.ts` and the agent's search tool | P52 with the extension enabled (optional) | `max_distance` on the query |
| Help searches run one after another because side by side is slower | search help | P14 and P43, confirmed by P45's sweep | The 12 help searches side by side take no longer than in sequence (today 4.4 to 6.1 s against 3.3 to 3.7 s) |
| Fuzzy search only in the newest year and only when nothing matched | search code | stays | Fuzzy remains a linear pass (section 1) |
| `maxRetries` passed on every write call | write calls | stays | SDK behaviour; Reef now says when a retry cannot help |
| Retention and channel deletes as one request | write calls | P62 if built | `delete_by_filter_allow_partial`, repeated while `rows_remaining` is true |

Recipes that go into the README (P13).

1. *Ranking and totals in one request.* A multi-query of the ranking query (limit 20) and `{"aggregate_by": {"n": ["Count"]}, "filters": ["And", [<the same filter>, ["text", "ContainsAnyToken", "<the query>"]]]}`, plus the same with `group_by` for each facet. The two sets are equal: BM25 returns exactly the rows with a non-zero score (`reef/ranking.py:475`), every term weight is positive (`reef/ranking.py:88-98`), so a row scores non-zero exactly when it contains a query token, which is the `ContainsAnyToken` test with the same tokenizer (`reef/filters.py:382-383`). P22 adds a property test of this equality. Target at full scale: ranking, total and two facet counts in one request at or below 150 ms.
2. *Largest groups.* Ask for all groups (up to 10,000 fit one response) and sort in the client.
3. *Reading past row 10,000.* Order by an attribute and filter on the last value seen.
4. *Hybrid search fused in the server* (within one namespace; a search over several years still fuses the per-year pages in the client). A multi-query of the BM25 query and the ANN query with `"rerank_by": ["RRF", {"weights": [w1, w2]}]` and the page's `limit`; Reef returns the fused page instead of 100 neighbours and up to 10,000 text matches per year. This exists today (`reef/query.py:465-498`); it becomes fast with the permission filter after P31 and P32. A fusion that weighs each text match by its share of query words stays in the client.

Acceptance numbers the application team reports back, at full scale: hybrid message search over three years, median at or below 300 ms (today 895 ms with the detour); opening the search page for one year at or below 150 ms (1.0 to 1.25 s); "newest first with a word" at or below 100 ms (9.9 s); four people searching at once each see at most twice the single-user time (today more than thirty times); a channel delete does not make any post fail.

---

## 7. Review of this plan

The plan above was written by one team and then attacked by a reviewer who had not written it, with the code open and without running a server, a benchmark or a test suite (the machine was in use). The reviewer read in full `reef/text_index.py`, `attributes.py`, `ordered.py`, `source.py`, `query.py`, `filters.py`, `deadline.py`, `admission.py`, `index_meta.py`, `ann.py`, `config.py`, and the parts of `store.py`, `writes.py`, `index.py`, `ivf.py`, `ranking.py`, `models.py`, `api.py`, `metrics.py`, `highlight.py` and `scripts/check_refinement.py` that the ten largest packages rest on, and ran one snippet on an in-memory SQLite database (three statements). Everything below is fixed in the text above unless it says otherwise; "first version" means the plan before this review.

What held. The cited causes of the ten packages with the largest claimed effect (P11, P12, P15, P21, P22, P23, P24, P31, P32, P44) say what the plan says, with the four exceptions in 7.2. The 207 locked responses were opened: they are hashes with statuses 200, 400, 401 and 404. The application's findings file was read again at the end of the review: 290 lines, 29 findings, unchanged since the plan's last reading; its raw logs hold no observation that the file lacks.

Defects found: 46 (coverage 6, causes and citations 4, equality with the scan 18, feasibility 10, order 3, simpler alternatives 5).

### 7.1 Coverage (6)

| # | Defect | Handling |
| --- | --- | --- |
| C1 | `docs/history/REVIEW-2.md` has 56 open or partly fixed items (status lines counted by script); the table had 55. Missing: line 386, requests the reference calls invalid that answer 200 by design | Row added in 2.2 (not worth it) |
| C2 | `docs/history/PLAN.md` lists as a known gap that the tokenizers approximate the analyzer the reference publishes; no row. The same paragraph names object storage, replication and several nodes | Row added in 2.5 (P68 on request; out of scope) |
| C3 | `docs/history/REVIEW-2.md` line 445 is "fixed" with a residue (overlapping long readers defer truncating the write-ahead log), which the steady small writes of the new worker and builder make more likely | Row added in 2.5; gauge and test in P24 |
| C4 | Finding 1 also reports BM25 without a filter falling from 225 to 81 answers per second. The first version changed only new paths and promised that "every request that is fast today takes exactly today's path", so this row had no package | New package P16 |
| C5 | Asynchronous writes call `Store.write` directly (`reef/operations.py:208-220`) and would keep evaluating filters inside the write lock after P15 | P15 item 3 |
| C6 | "`max_token_length` measured in bytes: not a defect, the reference says bytes" was stated as fact | Marked not verified |

### 7.2 Causes and citations (4)

| # | Defect | Handling |
| --- | --- | --- |
| K1 | P32 said an older build "ignores" a column added to `vectors`. `reef/ivf.py:160` inserts with `VALUES(?,?,?,?)` and no column list; with a fifth column every vector write of an older build fails (reproduced: "table has 5 columns but 4 values were supplied") | P32 item 3 redesigned without altering `vectors` |
| K2 | P22 said the null group of a filtered group count is "the count minus the sum, exactly as the unfiltered path does". The unfiltered path refuses arrays (`reef/source.py:298-300`); for `ForEachUnique` the rule is false | P22 item 3, decline (a) |
| K3 | P31 item 4 said that with statistics from the postings "nothing is tokenized". A ranking clause that is a filter is compiled and run on every row (`reef/ranking.py:426-429`); a phrase or token clause tokenizes each of them | P31 item 4b, and separate acceptance numbers |
| K4 | P22 cited `reef/source.py:285` for the exact count; the call is at `:283-284` | Corrected |

### 7.3 Equality with the scan (18)

Each row is a request, or a state, for which the first version's design would have answered differently from the scan, or billed differently from today, without a fallback rule that covered it.

| # | Request or state | Why it differed | Handling |
| --- | --- | --- | --- |
| E1 | Newest-first by a string or UUID id, with a filter | `Reader._walk` reads `docs` directly for an id sort (`reef/ordered.py:239-243`) and never calls `_select`, the only method the subclass overrode; unfiltered keys came back and the engine's filter shortened the page. `absent` is "documents minus entries" (`:200-204`), wrong under a filter | P22 item 1 lists the four overrides |
| E2 | `["And", []]`, `["Or", []]`, an empty `In` list | "Children joined in parentheses" gives `()`, a syntax error; the engine answers true and false | P21 table: constants |
| E3 | A prefix ending in U+D7FF | "Last code point increased" gives a surrogate that cannot be bound | P21 table: carry rule |
| E4 | BM25 with a broad filter and rare terms | Answered today by loading the terms' postings and billed by candidates (`reef/text_index.py:519-521`); the new routes were placed before and instead of that call | Entry rule; P31 points (A) and (B) |
| E5 | `Sum` or a ranked page under a range or negated filter with few matches | A predicate branch inside `_few_candidates` would bill candidates where today the request is billed as a scan; ranges are kept out of it on purpose (`reef/attributes.py:213-222`). Touches locked shapes | P22 item 4 moves the branch to `_matching` |
| E6 | Grouped count with a selective filter (`group_eq`, `group_range` of the lock) | No guard for the candidate-billed case, unlike the plain count (`reef/source.py:279-280`) | P22 item 3 |
| E7 | `ForEachUnique` over an attribute where some documents hold null, an empty array, or only long strings | Postings cannot tell them apart; an empty array belongs to no group | P22 item 3 (a) |
| E8 | A group count whose memberships exceed the engine's budgets with few distinct groups | The scan answers 400 from per-row and total membership budgets (`reef/query.py:268-271`); the plan declined on the number of groups only | P22 item 3 |
| E9 | Group by a float attribute holding 0.0 and -0.0 | SQLite merges them and picks one; the engine reports the last one it saw | P22 item 3 (b) |
| E10 | `limit.per` on BM25 without a filter, and on vector search after P32 | Planners return stubs with only the id; `_page` reads the `per` attributes from the row (`reef/query.py:128`) | P44 item 1 completes the rows first |
| E11 | `delete_by_filter_allow_partial` with more matches than the limit | Phase 2 walks only the selected ids and never meets the match that sets `rows_remaining` (`reef/writes.py:145-149`) | P15 item 2 |
| E12 | Any filter write on a namespace with vectors | The billed bytes are `logical_size` of every row read, vectors included (`reef/writes.py:253-257`); rows parsed without their vector lack it | P15 item 3 |
| E13 | A rebuild, upgrade or clone, or a schema-only write, between two readings of the revision | `track_size` replaces the row and would reset the revision (`reef/index_meta.py:124-129`); an upgrade keeps the index identity (`reef/index.py:205-206`), so a vector cache read at revision 500 would later miss every vector written between the reset and 500; the triggers do not fire for schema changes | P15 item 1: monotonic revision and the state stamp |
| E14 | Filtered vector search with tied distances, or with more than 20,000 candidates tested | Today every fetched candidate is billed and the request becomes scan-billed after 20,000 (`reef/ann.py:287-290`); the membership walk reads no document and had no rule; the tied keys in a chunk depend on input order (`:275`) | P32 item 2 |
| E15 | `Highlight` or `VectorDist` on an attribute the projection leaves out; accounting of the computed-page path | `complete` reads only what the projection wants (`reef/source.py:484-497`); these requests scan today and the item did not say they keep that billing | P12 item 2 |
| E16 | Any request on a namespace small enough for the generator | With at most 400 documents no new threshold is crossed, so route switches and chunk boundaries were never compared; the oracle run reports cache fields that differ from run to run (`reef/api.py:599`, `:625-626`) | Convention "thresholds are settings"; P02 item 6; gate line 4 |
| E17 | A key or token containing U+0000 on an older SQLite | JSON functions of older releases end text at a zero byte (not verified for the container's release; the release here keeps it) | P16 self-test and row fallback |
| E18 | A namespace deleted while its pin flag is remembered | The pin row goes by cascade, not through the pin route (`reef/store.py:61-64`) | P15 item 5 |

Requests the review tried and found covered by the first version's own rules: filters that raise on some rows (`candidate_safe`, kept); null operands and long strings (residual); unsortable ordered entries (residual); encrypted namespaces and indexes in the older format (`covered`); uint values of 2**63 and above; BM25 statistics under a filter (whole namespace on both sides, `reef/query.py:433-443`); vector stubs against stored vectors (vectors are rounded to their element type before they are stored, `reef/schema.py:405-429`, so the index values widen to the same float64); chunked distances (`reef/ranking.py:281-295` computes each row alone); `max_distance` (a cut of a sorted list); the recipe "count with `ContainsAnyToken` equals the BM25 match set" (`reef/ranking.py:88-98`: every weight is positive).

### 7.4 Feasibility (10)

| # | Defect | Handling |
| --- | --- | --- |
| F1 | P11 used a progress handler: a Python callback from inside every long statement, which re-creates the interpreter-lock hand-over the plan removes, and its abandon test measured one client only | Watchdog with `Connection.interrupt()`; new acceptance line with three busy clients |
| F2 | P22 promised fewer than 5,000 context switches per 40 requests while forbidding edits to `reef/attributes.py`, whose `lookup` makes up to 1,025 single-row steps per filtered query before any new path runs | P16 in Round 1 |
| F3 | `word_count_in34` at most 30 ms contradicted the plan's own 5 microseconds per probe (8,692 matches) | 60 ms |
| F4 | Phrase boost and `Fuzzy` in a ranking at most 1.5 s could not follow from item 4 (see K3; the fuzzy test alone costs about 0.9 s per 37,803 rows) | Item 4b; 2 s and 3 s |
| F5 | One deleted document discarded the whole vector cache, so in a chat application the warm number would rarely apply | Change log with per-key overlay |
| F6 | A stepwise upgrade from format 4 would have made every query of the namespace scan for the whole build, where today it is served from the index until the upgrade commits | P41 |
| F7 | P42's "effective configuration" had no mechanism: no statement of which schema the filter compiler, the ranking, the highlighter and the index signature read | P42 design paragraph |
| F8 | P24's worker exists only in the server; a bare store (the Lean comparison runs all storage traces in one write transaction) would never train or drain | Synchronous maintenance is the default without a worker |
| F9 | P43 moved provider calls in front of the slot, where the query deadline does not yet run | One deadline from arrival |
| F10 | P21 made `explain_query` execute planner statements on a route with no admission and no deadline | Routed through `run_query` |

Checked and found sound: no package needs a second process (P45 says openly that it would); P15's and P51's added columns are safe for an older build because every statement on those tables lists its columns; the Lean gate comparison constrains only the non-waiting behaviour and the name `_active`; the Lean storage comparison calls `Store.write` inside one transaction and is untouched by P15, P23 (payload ids are still "largest plus one") and P24.

### 7.5 Order (3)

| # | Defect | Handling |
| --- | --- | --- |
| O1 | P21 required every planner to record its own decline reason, but `reef/text_index.py` and `reef/attributes.py` belong to lane B in Round 2 and `reef/ann.py` was not in its file list | Reasons derived in `reef/plan.py` from the request in Round 2; planners report their own from P31 and P32 |
| O2 | P22 depended on a change in `reef/attributes.py` it was not allowed to make (see F2) | P16 owns those files in Round 1, lane A |
| O3 | P32 needs the worker of P24 for pruning; the README recipes of P13 describe requests that are scans until P22 | Dependency added; each recipe names its round |

Checked: with P16 added, no file is owned by both lanes in any round (Round 1 lane A: `api.py`, `deadline.py`, `metrics.py`, `admission.py`, `bulk.py`, `attributes.py`, `ordered.py`, `text_index.py`, `ann.py`, `source.py`, `query.py`, `filters.py`, `text.py`, `ranking.py`, `schema.py`, `aggregate_expr.py`; lane B: `provider.py`, `models.py`, `store.py`, `writes.py`, `index_meta.py`, `operations.py`). `reef/operations.py` is new in lane B's list through C5.

### 7.6 Simpler alternatives the first version missed (5)

| # | Alternative | Handling |
| --- | --- | --- |
| S1 | Hand keys to Python as one aggregated value on the existing statements. About 40 lines, no planner change, trivially equal, and it addresses the measured cause of finding 1 one round earlier | P16 |
| S2 | Stream an `In` list exactly as a single `Eq` is streamed today. About 10 lines; the application's 34-query detour becomes one request in Round 1 | P12 item 8 |
| S3 | `Connection.interrupt()` from a watchdog instead of a progress handler | P11 |
| S4 | A change log beside `vectors` instead of a revision column in it | P32 item 3 |
| S5 | Store the provider's token count with the cached vector, so the response field does not change and no owner decision is needed | P14 item 6 |

### 7.7 Points the review could not settle without a measurement

1. How much of the collapse of finding 1 P16 removes by itself (its abandon rule decides whether P21 goes ahead as designed).
2. Whether a new connection per transaction, with its empty page cache, costs the probe-heavy statements more than the scratch measurement showed (new row in section 5).
3. The cost of building the full-scale key set of 60,000 members, on which P31's limit-10,000 target and the grouped-count targets rest (new row in section 5).
4. Whether the aggregated transfer keeps every string intact on the container's SQLite (self-test, reported by P01).
5. Whether P15 alone brings the 4,330-row delete under 3 s of lock time: the split between scan and index maintenance was measured beside a searching client (already in section 5).
6. Whether `ann_10` reaches 200 ms warm: arithmetic over 67,764 float32 rows converted to float64 in blocks was estimated, not timed (already in section 5).
7. Whether the 1.5 s target for `bm25_sentence_in34` through the `In` stream holds; it is inferred from the application's 0.95 s for the same work in 34 requests.
8. Whether SQLite uses the intended index for every probe form (P21 checks each with `EXPLAIN QUERY PLAN` and turns a leaf into a residual otherwise).
9. Whether 500,000 postings loaded into Python dictionaries for a formula (P31 item 4) fit the 1.5 s target; the loop is per posting.

---

## Additions from turbopuffer research

Added 2026-12-23. No existing package text, number, lane or file list above is changed by this section. The full designs, the table of every technique with its verdict, the limits of a single instance and the open owner decisions are in [`SINGLE-INSTANCE-ROADMAP.md`](SINGLE-INSTANCE-ROADMAP.md); the parameter-by-parameter comparison with the current documentation is in [`FEATURE-GAPS.md`](FEATURE-GAPS.md). The new packages are numbered from P70 so they cannot collide with P01 to P68. P70 to P74 have since been implemented (P73 in part, see the status at the top); P75 to P94 have not.

Packages that join an existing round. Each comes last in its lane and touches only files that lane already owns in that round, or new files.

| Package | Round, lane | What | Size |
| --- | --- | --- | --- |
| P70 | 1, B (after P15) | An acknowledged write is durable (`synchronous=FULL`, kill test); memory mapping and reused read connections as P01's measurement decides | S |
| P71 | 1, A (after P13) | Reference parity: `order_by`, role table, `limit: 0`, `help_url`, v1 encryption form on `PATCH`; 408 and 413 behind a setting | S |
| P72 | 3, A (after P31) | Warm hint answers 202 at once and warms in the background; `unindexed_rows`, `progress_percent` | S |
| P73 | 4, B (after P42) | Continuous recall sampling with metrics and an alert floor; probe depth follows measured recall; shadow comparison of new paths | M |
| P74 | 5, B (after P52) | Namespace export and import from one snapshot; incremental backups as a content-addressed chunk directory | M |

New rounds, two lanes each with disjoint files. They start after the Round 5 merge; only P75's generators may be written earlier.

| Round | Lane A | Lane B |
| --- | --- | --- |
| 7 | P75 benchmarks W1 to W8 with a model for each number (M); P76 per-query memory budget, quotas, backlog pressure, per-namespace metrics (M) | P77 document numbers, block store, tail and compactor (L); P78 memory tier for decoded arrays, pinning and warming on it (M) |
| 8 | P79 attribute postings as number sets; filters, counts and large `In` lists by set algebra (L) | P80 vector blocks by cluster, binary codes, rescoring from error bounds (L) |
| 9 | P81 posting blocks with maxima and block-max MAXSCORE (L) | P82 vector search that respects filters (M); P83 clusters that split and merge (M) |
| 10 | P84 attribute columns for grouped counts, aggregates, filtered ordering (L); P85 boosted rankings on columns (M) | P86 group commit, only if P75 shows the flush dominates (M) |
| 11 | P87 token positions for phrases (L); P88 trigram postings and prefix range for patterns (L) | P89 blocks become the index, row tables become the tail (M); P90 branches and copies share blocks (M) |
| 12, on evidence | P91 index for encrypted namespaces; P92 sparse and late-interaction candidates on blocks; P93 layered namespaces and a second centroid level; P94 audit table, key reload, admin page | |

Relation to Round 6: P67 is specified by P77 and P81; P63 is replaced by P85; P64 by P80 and P90; the trigram item of P68 by P88. P61, P62, P65, P66 and the rest of P68 stand as written.

Proposed additions inside existing packages, for their implementers, each within the files the package already owns: P43 issues the model groups of one request concurrently (`reef/models.py:351-366`); P14 maps the documented hosted model names and answers a provider timeout with 504 and `Retry-After` A small conformance job per official client, in new files that use the harness P02 provides, can follow in any later round; P02 itself is not changed.

## 8. Second review: corrections that bind Rounds 0 and 1

A second independent reading of packages P01, P02, P11, P16, P12, P13, P14 and P15 against the code confirmed every cited cause and found the defects below. Where this section and a package text disagree, this section wins. Paths that begin with `apps/web` are in the Shoal application, not in Reef.

1. **Plan P16: the bulk helper changes float values and fails on one stored value.**
   - Evidence: `json_group_array` returned `0.30000000000000004` as `0.3`, `-0.0` as `0.0`, `1.7976931348623157e308` as `inf`, and raised "JSON cannot hold BLOB values" for `b""`.
   - `ordered.value` has no type affinity and stores floats as they are (`reef/ordered.py:26-30`, `:62-76`); malformed values are stored as `UNSORTABLE = b""` (`:54`, `:90`).
   - P16 lists `Reader.values` (`reef/ordered.py:230-234`) among the loops to convert. It feeds `_column` (`reef/source.py:453-456`), which supplies aggregate and group values.
   - Request that changes: `group_by` or `Sum` on a float attribute holding `0.30000000000000004` or `-0.0`. A namespace with one unsortable entry would raise a `sqlite3.OperationalError` (answered 503 by today's handler, or possibly swallowed as a fallback).
   - Fix: restrict `bulk` to TEXT columns (keys, `attrs.value`) and INTEGER columns (`tf`, `len`). Keep a row cursor for `ordered.value`, or carry REAL as `hex(ieee754)`. Add floats with 17 significant digits and an unsortable entry to P16's tests and the P02 generator.


2. **Plan P14: "no response changes" is false for `performance.embedding_tokens`.**
   - Evidence: the count is the provider's `usage.prompt_tokens` per batch, minus the prefix tokens times the batch length (`reef/models.py:195-198`, summed at `:205`, reported at `:223`). No per-text count exists to "store with the vector".
   - Request that changes: an upsert of two rows with the same text on a remote model. Today the provider counts two inputs; after "each text once" it counts one. The same applies to any cache hit inside a batch of several texts.
   - Fix: either declare the change (owner decision, add to P02's difference table), or define the reported figure as a local estimate for every text and say it is no longer the provider's number. Do not claim equality.


4. **Plan P11: four design defects in cancellation.**
   - Name clash: `deadline.guard(function, interval)` already exists (`reef/deadline.py:79`) and wraps every compiled filter (`reef/filters.py:50`). The plan's new `guard(db)` would break it. Rename it (for example `watch(db)`).
   - `sqlite3_interrupt` does nothing when no statement is running. If the watchdog fires between two statements, the next statement (after P16, possibly one returning 500,000 keys) runs to the end. Fix: re-interrupt every few milliseconds until the connection is unregistered, and call `check()` immediately before every statement.
   - The interrupt only reaches the query's own connection. Work handed to `cache.submit` and the reader pool (`reef/api.py:597-603`) and provider calls is not stopped. State this, or pass the event along.
   - The acceptance test "unfiltered count over a large table with a 5 ms deadline: 503" runs no long statement: an unfiltered count is `self.count` (`reef/source.py:277-278`). It can pass today through the trailing `check()` (`reef/deadline.py:51`). Fix: use a statement that provably runs 2 s inside SQLite and assert the time to the 503.


5. **Plan P11 item 4: first-come admission turns a 200 into a 429.**
   - Evidence: the gate wait and the wait for an executing slot share one deadline (`reef/store.py:473`, `:481`).
   - Request that changes: a one-slot query arrives while a 16-slot multi-query is at the head and the 8 executing slots are busy. Today it passes the gate at once and has 0.8 s for a slot. With the queue it reaches the head when the big request expires, with no time left, and gets "Server query concurrency limit reached".
   - Shoal sends 16 queries per request on its per-channel text path (`apps/web/lib/scoped.ts:40`, `:47-55`), so each such search would block the namespace for others.
   - "20 of 20" only holds if the eight clients' queries finish within 0.8 s, which they do not at full scale before P16.
   - Fix: give the execute wait its own budget from the moment of gate admission; state the acceptance per query shape; consider letting requests that fit pass a head that cannot.


10. **Plan P13: two messages break the package's own rules.**
    - `x-reef-warnings: unknown-attribute=<name>` puts a client-chosen string into a header. A name with CR/LF or a character outside Latin-1 turns a 200 into a 500 or injects a header. Fix: percent-encode and cap the length.
    - N1's new text `'text' is not a vector attribute` does not keep today's beginning. If raised "before the dimension check" without regard to rows, a request that answers 200 with no rows today becomes 400: `_dense` returns `[]` first (`reef/ranking.py:306-308`), and `_check_ranked_attributes` only checks existence (`reef/query.py:64-82`). Fix: append to the existing text, and raise only where it is raised today.
    - "The locked responses contain none of these texts (searched)" cannot be done: the lock holds hashes (`benchmarks/read_perf/responses.json`: 111×200, 48×401, 36×400, 12×404). Run the comparison instead. The 36 are `invalid_limit`, which P13 rightly leaves alone.


11. **Plan P12 and P02: the harness has no place for the designed accounting changes.**
    - Items 1, 5 and 8 change `billable_logical_bytes_queried` and `exhaustive_search_count` between "new paths disabled" and "enabled". P02 exempts accounting only for the first (oracle) run.
    - Item 7 (`wide-euclid`) moves requests from the vector path to the scan, changing accounting and possibly the last bits of `$dist`. It is not in the list of "the only requests whose accounting changes".
    - Fix: a second table keyed by rule name, with exactly the two fields exempt; list item 7.
    - Smaller: item 3 needs a guard for unhashable stored values.
    - The `fuzzy_filter ≤ 0.7 s` target needs P01 to record the scan floor first, because the prefilter cannot go below the cost of reading every row.


12. **Plan P14: the new 502 text is a client-visible change, and forwards provider text by default.**
    - `502 Embedding provider answered 401: <300 characters>` no longer contains "Model request failed". Shoal matches on that phrase (`apps/web/lib/route.ts:38`) and would fall to the generic message.
    - Provider bodies can echo account details or key fragments to any API client. Fix: keep "Model request failed" as the beginning, and default `REEF_MODEL_ERROR_DETAIL` to log-only.


13. **Plan P15: one lane conflict and thin targets.**
    - "`x-should-retry: false` on 507" cannot be done in lane B. The 507 is built in the `api.py` handler from SQLite's own exception (`reef/api.py:386-398`). Move it to P11.
    - The queue-expiry headers need P11's helper; declare the dependency as P14 does.
    - The isolation sentences are handed to P13, which may merge before P15. Gate them on P15.
    - Lock targets of 3 s and 8 s leave almost no margin and rest on busy-machine figures. Restate them relative to P01's idle baseline.
    - Specify that a body with two filter operations scans twice in phase 1 but bills rows once.


19. **Plan P01/P02: citations hold; two additions.**
    - P02's generator should include the values of finding 1 (17-digit floats, an unsortable entry) and a 16-query multi-query under admission.
    - P01 should record the plain scan floor used by finding 11.


20. **Plan: confirmed as cited.** Every file:line cited for P01, P02, P11, P16, P12, P13, P14 and P15 was opened and matches, within a line or two. The list is in the report.



Round 1 also takes these from the research documents: package P70 (durable on acknowledge) after P15 in lane B, package P71 (`order_by`, roles, small response fields) after P13 in lane A, and the fix for the fuzzing defect D1 (close the document generator inside the transaction in `reef/text_index.py` when a statement fails during a text backfill) in P12.
