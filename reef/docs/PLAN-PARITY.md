# Plan: closing what is left against turbopuffer, and using local models

Written and approved on 2026-12-29.

## Where Reef stands

Three independent audits compared Reef with all 56 pages of the turbopuffer documentation, the official SDKs and the public OpenAPI specification. They sent requests to a running Reef and used real local models for embedding and reranking.

- The documentation has not changed since the [API map](API-MAP.md). None of its statuses is wrong, and no open row had closed. It still has 210 partial and 36 missing rows; 236 of these 246 belong to the server and were divided among the audits, 10 to the SDKs.
- Python SDK 3.5.1 and TypeScript SDK 2.16.0 are the newest. Every method and parameter was called. What fails is listed below.
- LangChain for JavaScript works completely. LangChain for Python and the quickstart each stop at one query without `rank_by`. Mastra passes 29 of 34 checks; the rest are limits of its adapter.
- About 155 further rows marked "done" were probed again and hold.

Most open rows are not work: they describe the hosted service (regions, dashboard, organisation accounts, capacity) or are decided differences. The work that is left is below.

## Decision

**A query without `rank_by`.** Reef refuses it, and that was settled because the query page asks for `rank_by` or `aggregate_by`. New evidence: the official quickstart sends `{"limit": 10, "filters": [...]}` in every language, the write page has such an example, and LangChain's `get_by_ids` depends on it. So a new user's first script fails. The owner decided on 2026-12-29 that Reef accepts it and returns rows in the order of their ids. What the hosted service returns could not be checked. This is item 2.7 and ends the older rule in [PLAN-USE-CASES.md](PLAN-USE-CASES.md) and [HANDOFF-GPU.md](HANDOFF-GPU.md).

## Round 1: failures with real models

These break a whole search or write today. The stand-in endpoint of the earlier tests could not show them.

| Item | Today | Finished when | Size |
| --- | --- | --- | --- |
| 1.1 Long texts in reranking (D162) | One passage longer than the model's context answers 502 for the whole search | Passages of 1, 2 and 5 times the context are ranked; a long question too | M |
| 1.2 Long texts in embedding (D125) | Reef assumes 4 bytes a token. Code, numbers and base64 have 1.0 to 1.9, so the write is refused with 502 | A set of prose, code, numbers, base64 and Chinese from 2 to 30 KB is stored and found | M |
| 1.3 Models by name (D155 to D161, D55) | One address for all embedding models and one reranking model, without aliases | Each model has its own address and aliases, in embedding and reranking; two real models work in one namespace | M |
| 1.4 Model entry with `dims` | Accepts only f16, so two examples of the embedding page fail | All examples of the page pass unchanged | S |
| 1.5 Slow model server | Can answer 503 "do not retry" where the errors page says 504 with Retry-After | 504 whichever limit is reached first | S |
| 1.6 Vectors of only zeros | Are stored | Refused like NaN | S |
| 1.7 README example | Counts the template's tokens and sets `max_input_bytes` too high | Corrected and measured | S |

Files: `reef/models.py`, `reef/provider.py`, `README.md`. 1.3 is item U3-C1 of [PLAN-USE-CASES.md](PLAN-USE-CASES.md).

## Round 2: small differences an SDK user meets

| Item | Today | Size |
| --- | --- | --- |
| 2.1 Recall (V38, V52, V60) | Refused if the vector column is not called `vector`, for every column that Reef embeds, and with a text | M |
| 2.2 Highlight by word (T77) | `snake_case`, `foo.bar` and emoji match, but the highlight is empty | S |
| 2.3 Pinned namespaces (S168, S169, S171, S238, V85, K26) | Ready replicas show 0 after each write, and `updated_at` is missing | M |
| 2.4 Forms and texts of answers (S139, S208, W172, W137, Q182, S257, S50, A367, A20, D76 to D78, D89) | `next_cursor: null` on the last page, other wording, 403 instead of 400 for a malformed copy, and similar | M together |
| 2.5 Unclear errors | For example `["vector","ANN"]` answers "Invalid logical filter" | S |
| 2.7 A query without `rank_by` (Q6, W152) | Refused, see the decision above | S |
| 2.6 Tests with the newest SDK | The harness stops with 3.5.1, so nothing checks it. Add the audit's test: every SDK method, and every answer against the OpenAPI schemas | M |

`sse: false` in the metadata (K28, K74, S194) stays: Reef does not encrypt by default and must not say so. The audit read in the Rust SDK's source that it cannot decode this answer; nobody has run it.

## Round 3: languages

These change what is stored, so existing text indexes have to be rebuilt.

| Item | Today | Size |
| --- | --- | --- |
| 3.1 Chinese and Japanese compounds (T98, K59, A246, A247) | A search for a part of a compound finds nothing | M |
| 3.2 Stopwords (T135) | German `drei` and `kleine` are removed; the lists remove far more than the documented ones | M |
| 3.3 Dutch stemming (T119) | `fiets` does not find `fietsen`. Compare the older algorithm with the map's word list first | S |
| 3.4 `ascii_folding` (T137) | Rare letters do not fold; the common European ones do | S |

## Round 4: speed

| Item | Today | Size |
| --- | --- | --- |
| 4.1 Phrases of common words (F98) | 797 ms on 40,000 documents, also for a page of 10 | M |
| 4.2 Formulas with BM25 or sparse vectors (S87) | About 300 ms on 30,000 documents; the ranking alone takes 4 to 7 ms | L |
| 4.3 Copies and branches in short steps (D3, D5; item U3-B1) | Large ones hold up other writes. Not seen at 40,000 rows, so measure at 110,000 first | L |

## Round 5: checks that local models make possible

They cost nothing now. Checks 5.1 to 5.4 can start at once, the others follow the round they need.

| Check | What it shows | Needs |
| --- | --- | --- |
| 5.1 Question instruction on and off, 256, 512 and 1,024 dimensions, f16 against f32 | Which settings the README should recommend | |
| 5.2 The replays that were never run: `delphi.py`, `readwise.py`, `atlassian.py`, `linear.py` | Whether round U1 met its targets | A quiet machine |
| 5.3 Copy, branch and export of a namespace with 100,000 embedded rows | Equal answers at size | |
| 5.4 The test that failed once under load | Which one it is | |
| 5.5 Model server stopped, slow or full during writes and searches | Nothing half written, and searches without a model stay fast | Round 1 |
| 5.6 Recall on 150,000 embedded passages | Recall as Reef itself reports it | 2.1 |
| 5.7 Chinese with real embeddings, BM25 and hybrid | Whether 3.1 helps answers | 3.1 |
| 5.8 Shoal's agent on all its questions under the strict grading | Replaces the withdrawn scores marked "to be re-measured" | Chat model, 3.3 GB |
| 5.9 Shoal with reranking of its search results | Whether it closes the gap to the paid embedding model (42 of 60 against 51) | Round 1 |
| 5.10 A person checks a sample of the 60 question labels | Whether the figures can be trusted | A person |

## Order

Round 1, then 2, 3 and 4. Rounds 1 and 2 share no files except in 2.1, so 2.2 to 2.6 can run beside round 1. After each round: `scripts/verify.sh`, both body formats, Shoal's tests, the API map corrected, and a review by an agent that did not write the code.

## Not planned

Regions, replicas, dashboard, organisation accounts, KMS and IP allow lists; bundled model names and `i8` embeddings; a late-interaction index; an MCP server; proximity filters, which have no published syntax. Encrypted namespaces from memory (U3-A1) stays open until somebody needs it.
