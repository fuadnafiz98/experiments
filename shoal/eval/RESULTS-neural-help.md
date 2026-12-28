# Evaluation results

Run on 2026-12-23 with 20,001 messages. Agent: scripted planner (demo mode). Embeddings: openai/text-embedding-3-small, a neural model.
The questions and their answers come from the generator, so these numbers describe this synthetic company and not chat in general.


The answers were judged by the earlier checks, which are withdrawn: a part of a number, or the replaced value beside the current one, was enough. How many are correct, and how many cite the very source, is to be re-measured. None of the 13 private facts showed up for one person outside their channel, in message and memory search with every mode and in the agent. That is a sample, not a proof. Times, and the ranks of the source or its thread, hold.
The rules of the scripted planner were adjusted after reading wrong answers to these same questions, so any score is optimistic. There is no held-out set.

## By category

Retrieval is hybrid search over messages, or over documents for document questions. A result counts if it is the source or part of its thread.

| Category | Questions | Hit@1 | Hit@5 | Answer correct | Source cited | Leaks |
| --- | --- | --- | --- | --- | --- | --- |
| decision | 29 | 21/29 (72%) | 28/29 (97%) | to be re-measured | to be re-measured | 0 |
| superseded decision | 18 | 5/18 (28%) | 17/18 (94%) | to be re-measured | to be re-measured | 0 |
| problem and solution | 20 | 1/20 (5%) | 8/20 (40%) | to be re-measured | to be re-measured | 0 |
| owner | 16 | 8/16 (50%) | 16/16 (100%) | to be re-measured | to be re-measured | 0 |
| date | 14 | 14/14 (100%) | 14/14 (100%) | to be re-measured | to be re-measured | 0 |
| count | 14 |  |  | to be re-measured |  | 0 |
| cross-channel | 6 | 5/6 (83%) | 5/6 (83%) | to be re-measured | to be re-measured | 0 |
| private fact | 13 |  |  | to be re-measured |  | 0 |
| document | 12 | 12/12 (100%) | 12/12 (100%) | to be re-measured | to be re-measured | 0 |

How many of the private facts a member of the channel gets answered is to be re-measured.

## Search modes

| Scope | Mode | Questions | Hit@1 | Hit@5 | Hit@10 |
| --- | --- | --- | --- | --- | --- |
| messages | hybrid | 103 | 54/103 (52%) | 88/103 (85%) | 93/103 (90%) |
| messages | text | 103 | 40/103 (39%) | 67/103 (65%) | 82/103 (80%) |
| messages | semantic | 103 | 56/103 (54%) | 86/103 (83%) | 92/103 (89%) |
| memory | hybrid | 103 | 67/103 (65%) | 101/103 (98%) | 103/103 (100%) |
| memory | text | 103 | 63/103 (61%) | 97/103 (94%) | 100/103 (97%) |
| memory | semantic | 103 | 64/103 (62%) | 101/103 (98%) | 103/103 (100%) |
| documents | hybrid | 12 | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) |
| documents | text | 12 | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) |
| documents | semantic | 12 | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) |

## Categories in each mode

| Category | hybrid hit@1 | hybrid hit@5 | text hit@1 | text hit@5 | semantic hit@1 | semantic hit@5 |
| --- | --- | --- | --- | --- | --- | --- |
| decision | 21/29 (72%) | 28/29 (97%) | 9/29 (31%) | 13/29 (45%) | 20/29 (69%) | 28/29 (97%) |
| superseded decision | 5/18 (28%) | 17/18 (94%) | 3/18 (17%) | 11/18 (61%) | 4/18 (22%) | 15/18 (83%) |
| problem and solution | 1/20 (5%) | 8/20 (40%) | 4/20 (20%) | 8/20 (40%) | 5/20 (25%) | 8/20 (40%) |
| owner | 8/16 (50%) | 16/16 (100%) | 8/16 (50%) | 16/16 (100%) | 8/16 (50%) | 16/16 (100%) |
| date | 14/14 (100%) | 14/14 (100%) | 11/14 (79%) | 14/14 (100%) | 14/14 (100%) | 14/14 (100%) |
| cross-channel | 5/6 (83%) | 5/6 (83%) | 5/6 (83%) | 5/6 (83%) | 5/6 (83%) | 5/6 (83%) |
| document | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) |

## Latency

| Measured | Samples | p50 ms | p95 ms |
| --- | --- | --- | --- |
| All Reef requests | 4874 | 24 | 140 |
| Reef: BM25 | 3122 | 15 | 37 |
| Reef: vector search | 1562 | 112 | 384 |
| Reef: rows ordered by time | 176 | 6 | 9 |
| Reef: grouped counts | 14 | 16 | 48 |
| Hybrid message search | 116 | 818 | 993 |
| Agent answer | 142 | 592 | 883 |

## Index

| Measured | Value |
| --- | --- |
| Documents indexed | 23,982 |
| Indexing speed | 344 documents/s |
| App database | 7 MB |
| Reef database | 428 MB |

## Wrong answers

At least these. The earlier checks rejected them already.

- decision: What approach did we choose for building the field app?
- problem and solution: How did we get people back in after the sign-in lockout?
- document: Within what period do we delete a departing customer's data?
- document: How old may a signed webhook be before receivers reject it?
- document: What pressure did the mark 3 probe survive in testing?
