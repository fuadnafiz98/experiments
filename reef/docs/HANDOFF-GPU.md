# Handoff: Reef and Shoal, and the next step on a GPU machine

Written 2026-12-28, brought up to date 2026-12-29. Everything described here is on `master`. Nothing lives only in a side branch.

## What this repository holds

| Folder | What it is |
| --- | --- |
| `reef/` | A self-hosted search server that speaks the turbopuffer HTTP API. Python 3.12, FastAPI, one process, one SQLite file in WAL mode, numpy. Vector search, BM25, filters, aggregations, hybrid queries, optional embedding and reranking through an endpoint you run. |
| `shoal/` | A team chat (channels, threads, documents, an agent with memory) whose search and agent memory run on Reef. It is the demonstration that Reef carries a real application. |

Decisions that stand: Reef stays in Python, one process on one machine, no replication and no regions. The exhaustive scan (`REEF_INDEX=0`) is the correctness oracle; every indexed path must return what the scan returns.

## Where to read first

| Question | File |
| --- | --- |
| How do I run and configure Reef? | [README.md](../README.md) |
| Which module does what? | [HANDOFF.md](../HANDOFF.md) |
| What is tested and what is modelled in Lean and TLA+? | [VERIFICATION.md](../VERIFICATION.md) |
| Which documented turbopuffer item works, partly works, or is missing? | [API-MAP.md](API-MAP.md) |
| What did the customer workloads show, what was built for them, what is left? | [PLAN-USE-CASES.md](PLAN-USE-CASES.md) |
| What did the other agent's independent audit find? | [audit/README.md](audit/README.md) |
| What is deliberately not built? | "Not planned" in [PLAN-USE-CASES.md](PLAN-USE-CASES.md), and [NEXT.md](NEXT.md) |
| How does Shoal use Reef? | `shoal/README.md`, `shoal/REEF-FINDINGS.md` |

## State of the checks

One full pass on the final tree, in the default body format 2 and again in format 1.

| Check | Result |
| --- | --- |
| Lint and format | clean |
| Whole Reef suite, format 2 (default) | 5,190 passed, 4 skipped, 0 failed |
| Whole Reef suite, `REEF_BODY_FORMAT=1` | 5,191 passed, 3 skipped, 0 failed |
| Lean and TLA+ models | 58 of 58 |
| Refinement checks | pass |
| Official SDK fixtures | 121 of 121 |
| Locked answers | 207 of 207 |
| Compatibility suite | 496 cases as recorded |
| Differential tests, all modes | pass |
| Shoal tests against this Reef | 386 passed, 1 skipped, typecheck clean; 28 browser tests passed |

API map: 1,466 of 1,682 applicable documented items done (87.2 %), 182 partial, 34 missing, 165 not applicable to a single instance.

Not run: any workload at full customer scale. Shoal's video was recorded again with local models on 2026-12-29.

## What the last rounds changed

### Round U1: answers and writes

- Vector search compares every vector when the column fits in memory, and ranks filter members and id lists exactly. On 100,001 unclustered vectors recall@10 went from 0.50 to 1.00.
- A float32 first pass makes the exact comparison several times faster (Kepler vector search 19.5 to 6.7 ms).
- Patch and delete by filter touch only matching rows (Kepler patch 377 to 21 ms).
- Schema `drop` reports how many documents lost a value.
- Bills and metadata count logical bytes; the 401 and 404 messages follow the documentation. The locked answers were re-recorded for exactly these three reasons; no row, score or count changed.

### Round U2: tenants do not disturb each other

- A namespace delete answers in about 50 ms and removes the rows in the background in steps.
- A fair share of the query places, on by default (`REEF_QUERY_SHARE=off` turns it off). A quiet namespace beside 16 loud clients: about 300 ms to 38 ms.
- Keys reload without a restart. Metrics stay bounded at many namespaces. Startup surveys namespaces in one read.
- Weighted BM25, BM25 under a broad filter, counts and facets, and formulas with filter or decay clauses no longer read every document.

### Follow-up round

- Large delete: the cause was found (rows deleted in word order dirtied one page each) and the removal now works in windows. Another tenant's longest write went from 1.1–1.6 s to about 0.5 s.
- Body format 2 (binary vectors) is the default for new databases. Existing databases keep their format. About half the disk per document.
- Audit log, off by default: `REEF_AUDIT_LOG=1` writes one JSON line per data request beside the database, with a short hash of the key and never the key or document contents.
- A run with real embeddings (below).

### Parity round, 2026-12-29

Three audits, five rounds of work and the checks with local models: [PLAN-PARITY.md](PLAN-PARITY.md) has the results. A query without `rank_by` is accepted now.

## What is still open

| Item | Detail |
| --- | --- |
| Many clients | 8 clients get about half of one client's rate. One Python process runs one thing at a time. Accepted for now. |
| Large delete | Longest write of another tenant about 0.5 s (target 0.25 s); rows gone after 3.5 to 4 minutes beside traffic, 68 s idle (target 60 s). `REST_SHARE` in `reef/builder.py` trades one for the other. |
| Format 2 has no released way back | No tagged release reads format 2 yet. `REEF_BODY_FORMAT=1` chooses format 1 for a new database; `python -m reef.rewrite` converts in both directions. |
| Page edits in format 2 | Edits that resend stored vectors are 11 to 23 % slower than in format 1 beside readers. |
| Probe trial | Above the exact threshold, the trial in `reef/ann.py` accepts on mean recall, so a single question can miss all its rows. |
| Fair share tail | In a skewed mix with 16 clients the slow tail is worse (Pylon p95 about 0.55 to 0.78 s) while the median is better. |
| Shared commits | Single writes gained 1.18 to 1.26 times, target 1.4. |
| Timed-out query | Still tells SDKs not to retry unless `REEF_REFERENCE_STATUS=1`. |
| Not started | An index for encrypted namespaces (U3-A1) and word positions for phrase filters (U4-C1). No need was named. |
| Branch cleanup | The session that wrote this could not delete branches on GitHub. Every branch other than `master` that this work created is merged and can be deleted there. |

## The real-embeddings run

Script: `reef/benchmarks/use_cases/real_embeddings.py`. Results: "Real embeddings" in [PLAN-USE-CASES.md](PLAN-USE-CASES.md).

- Corpus: 4,511 passages from the turbopuffer documentation and this repository, embedded with `openai/text-embedding-3-small` (1,536 dimensions) through OpenRouter. Cost: 0.02 USD.
- 60 questions written as a user types them, with typos and vague wording.

| Ranking | hit@1 | hit@5 | hit@10 | MRR@10 | p50 ms |
| --- | --- | --- | --- | --- | --- |
| Vector | 0.450 | 0.833 | 0.883 | 0.588 | 7.9 |
| BM25 | 0.350 | 0.517 | 0.600 | 0.425 | 14.3 |
| Hybrid (reciprocal rank fusion) | 0.417 | 0.683 | 0.850 | 0.549 | 46.6 |

- Reef's recall against exact ranking was 1.0 for every question, with and without filters.
- Reef's own embedding hook works against the provider end to end: a query by text needs no embedding in the client. A new question took about 300 ms, nearly all of it the provider; a repeated one 7 ms.
- At 100,001 rows (95,490 of them synthetic perturbed copies): 0.970 recall with default probing at 341 ms; 1.0 at 53 ms once `REEF_VECTOR_CACHE_BYTES` is large enough to hold the column (1 GiB here).

Limits: one model wrote the questions and judged the answers, and nobody checked the labels. Hybrid did not beat vector on this set. No reranking model was tried.

## Next step: a GPU machine with local models

**Done on 2026-12-28**, on a Windows laptop with an 8 GB GPU. The numbers are under "Local models" in [PLAN-USE-CASES.md](PLAN-USE-CASES.md), the settings that worked in the [README](../README.md). What it changes in the text below:

- Reef needs Linux (`fcntl`). On Windows run it in WSL or a container, with the database on a Linux volume: on a mounted Windows folder writes were about twenty times slower.
- Git on Windows cannot check out `company-brain`, because a file name there contains `<`, `>` and `*`. A sparse checkout made by Git in a Linux container works. Commit from there as well: Git on Windows left an unrelated file out of a commit in such a checkout.
- Embedding and reranking with `llama-server` needed no change to Reef.
- `real_embeddings.py` takes `--embed-url`, `--model`, `--dims` and `--query-prefix`, and has a `rerank` phase. `labelled_questions.py` measures 150,000 real passages with labels from people.
- `SHOAL_CHAT_URL` points Shoal at a local chat server.
- Still open: a person has to check the labels of the 60 questions.

The aim is to replace the paid provider with models served on your own GPU, and to measure what the paid run could not: reranking, larger real corpora, and Shoal's agent on a local chat model.

### 1. Set up

```bash
git clone https://github.com/fuadnafiz98/experiments.git
cd experiments/reef
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q tests/test_api.py
```

The README describes how to start the server and which settings exist. Lean 4.8.0 and the TLA+ tools are only needed for `scripts/verify.sh`.

### 2. Point Reef at a local embedding server

Reef needs an OpenAI-compatible embedding endpoint. llama.cpp's `llama-server` started with its embedding option, and Ollama, both offer one under `/v1/embeddings`. `llama-server` was tried and works; Ollama was not.

```bash
export REEF_EMBED_URL=http://127.0.0.1:8080/v1/embeddings
export REEF_EMBED_MODEL=<the model name your server reports>
export REEF_EMBED_DIMS=<the model's vector size>
```

Things to know before the first request:

- `REEF_EMBED_DIMS` must equal the size the model really returns. Its default is 512. Reef sends a `dimensions` field; a local server may ignore it, and then a mismatch shows up as an error on the first write.
- Many local embedding models want a prefix on queries and another on passages. `REEF_EMBED_MODELS` registers a model with `query_template` and `document_template`; the README shows the JSON.
- `REEF_EMBED_MAX_INPUTS` and `REEF_EMBED_CONCURRENCY` control batch size and parallel requests. Lower them if the GPU runs out of memory.
- Leave `REEF_MODEL_PROXY` unset on a machine with direct network access.

### 3. Point Reef at a local reranker

Reef speaks a Cohere-style rerank request (`REEF_RERANK_URL`, `REEF_RERANK_MODEL`). llama.cpp can serve a reranking model on a rerank route. `Qwen3-Reranker-0.6B` works on it without a change to Reef. `reef/models.py` holds the client.

### 4. Repeat the measurement with local models

`real_embeddings.py` has phases for fetching the corpus, embedding, loading and measuring; run it with `--help`. The steps were:

1. The same 4,511 passages and 60 questions with the local embedding model: is answer quality close to the paid model?
2. Hybrid plus the local reranker: does reranking the top 50 beat vector alone? This is the open question from the paid run.
3. A corpus of 100,000 or more real passages, which costs nothing locally. This replaces the synthetic copies and tests recall above the exact threshold on real data. Watch `reef_ann_recall_lowest` in the metrics.
4. Have a person check a sample of the question labels.

### 5. Shoal on local models

- Semantic search: `npm run embedding-relay` connects Reef to an embedding provider, and `EMBED_RELAY_UPSTREAM` names the endpoint, so it can point at the local server.
- Chat: `shoal/apps/web/lib/model.ts` builds its client with the OpenRouter provider and reads `OPENROUTER_API_KEY` and `SHOAL_CHAT_MODELS`. `SHOAL_CHAT_URL` names another OpenAI-compatible server, such as `llama-server`, and `SHOAL_CHAT_KEY` its key. The agent calls tools, so pick a model that supports tool calling.
- Then rerun `npm test`, `npm run e2e` and the evaluation script, and compare answer quality and time to first answer with the recorded run in `shoal/README.md`.

### 6. What not to expect from the GPU

Reef itself does not use the GPU. Vector comparison is numpy on the CPU, and the limit with many clients is the single Python process. The GPU speeds up embedding, reranking and chat, which were the slow and paid parts of every earlier run.

## Rules for whoever continues

- Repository `AGENTS.md` binds: the Nafiz Design System for any web UI, plain descriptive names, and a comment only if it contains a URL, begins "Upstream fix:", or is a tool directive. Docstrings stay, one plain sentence plus what a caller needs.
- Never remove or weaken a failing test to get a green run. If documented behaviour changes an expectation, say so in the commit.
- Three behaviours are settled and must not change: a query without `rank_by` and without `aggregate_by` is ordered by `id` ascending (the owner's decision of 2026-12-29; it was refused before); base64 vectors are little-endian float32 whatever the element type; a write-only key is refused for conditional and filter writes.
- No secrets, e-mail addresses or absolute local paths in any file. Keys go in environment variables or a key file outside the repository.
- Run `scripts/verify.sh` before merging a change to Reef; `VERIFICATION.md` says which model covers which module.
