# Evaluation results

Run on 2026-12-23 with 20,001 messages. Agent: scripted planner (demo mode). Embeddings: local/hash-v1, which only counts words.
The questions and their answers come from the generator, so these numbers describe this synthetic company and not chat in general.
"Semantic" is therefore not a neural model here: it does not understand paraphrases and only reorders text matches. That changes once Reef embeds through OpenRouter.

The answers were judged by the earlier checks, which are withdrawn: a part of a number, or the replaced value beside the current one, was enough. How many are correct, and how many cite the very source, is to be re-measured. None of the 13 private facts showed up for one person outside their channel, in message and memory search with every mode and in the agent. That is a sample, not a proof. Times, and the ranks of the source or its thread, hold.
The rules of the scripted planner were adjusted after reading wrong answers to these same questions, so any score is optimistic. There is no held-out set.

## By category

Retrieval is hybrid search over messages, or over documents for document questions. A result counts if it is the source or part of its thread.

| Category | Questions | Hit@1 | Hit@5 | Answer correct | Source cited | Leaks |
| --- | --- | --- | --- | --- | --- | --- |
| decision | 29 | 8/29 (28%) | 18/29 (62%) | to be re-measured | to be re-measured | 0 |
| superseded decision | 18 | 6/18 (33%) | 12/18 (67%) | to be re-measured | to be re-measured | 0 |
| problem and solution | 20 | 2/20 (10%) | 6/20 (30%) | to be re-measured | to be re-measured | 0 |
| owner | 16 | 6/16 (38%) | 16/16 (100%) | to be re-measured | to be re-measured | 0 |
| date | 14 | 9/14 (64%) | 13/14 (93%) | to be re-measured | to be re-measured | 0 |
| count | 14 |  |  | to be re-measured |  | 0 |
| cross-channel | 6 | 4/6 (67%) | 5/6 (83%) | to be re-measured | to be re-measured | 0 |
| private fact | 13 |  |  | to be re-measured |  | 0 |
| document | 12 | 9/12 (75%) | 12/12 (100%) | to be re-measured | to be re-measured | 0 |

How many of the private facts a member of the channel gets answered is to be re-measured.

## Search modes

| Scope | Mode | Questions | Hit@1 | Hit@5 | Hit@10 |
| --- | --- | --- | --- | --- | --- |
| messages | hybrid | 103 | 35/103 (34%) | 70/103 (68%) | 80/103 (78%) |
| messages | text | 103 | 40/103 (39%) | 67/103 (65%) | 82/103 (80%) |
| messages | semantic | 103 | 28/103 (27%) | 46/103 (45%) | 51/103 (50%) |
| memory | hybrid | 103 | 61/103 (59%) | 97/103 (94%) | 100/103 (97%) |
| memory | text | 103 | 63/103 (61%) | 97/103 (94%) | 100/103 (97%) |
| memory | semantic | 103 | 55/103 (53%) | 92/103 (89%) | 99/103 (96%) |
| documents | hybrid | 12 | 9/12 (75%) | 12/12 (100%) | 12/12 (100%) |
| documents | text | 12 | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) |
| documents | semantic | 12 | 4/12 (33%) | 8/12 (67%) | 8/12 (67%) |

## Categories in each mode

| Category | hybrid hit@1 | hybrid hit@5 | text hit@1 | text hit@5 | semantic hit@1 | semantic hit@5 |
| --- | --- | --- | --- | --- | --- | --- |
| decision | 8/29 (28%) | 18/29 (62%) | 9/29 (31%) | 13/29 (45%) | 7/29 (24%) | 12/29 (41%) |
| superseded decision | 6/18 (33%) | 12/18 (67%) | 3/18 (17%) | 11/18 (61%) | 5/18 (28%) | 8/18 (44%) |
| problem and solution | 2/20 (10%) | 6/20 (30%) | 4/20 (20%) | 8/20 (40%) | 1/20 (5%) | 3/20 (15%) |
| owner | 6/16 (38%) | 16/16 (100%) | 8/16 (50%) | 16/16 (100%) | 11/16 (69%) | 14/16 (88%) |
| date | 9/14 (64%) | 13/14 (93%) | 11/14 (79%) | 14/14 (100%) | 4/14 (29%) | 7/14 (50%) |
| cross-channel | 4/6 (67%) | 5/6 (83%) | 5/6 (83%) | 5/6 (83%) | 0/6 (0%) | 2/6 (33%) |
| document | 9/12 (75%) | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) | 4/12 (33%) | 8/12 (67%) |

## Latency

| Measured | Samples | p50 ms | p95 ms |
| --- | --- | --- | --- |
| All Reef requests | 6126 | 12 | 34 |
| Reef: BM25 | 4851 | 13 | 33 |
| Reef: vector search | 1188 | 11 | 45 |
| Reef: rows ordered by time | 73 | 3 | 5 |
| Reef: grouped counts | 14 | 8 | 51 |
| Hybrid message search | 116 | 215 | 333 |
| Agent answer | 142 | 73 | 243 |

## Index

| Measured | Value |
| --- | --- |
| Documents indexed | 23,982 |
| Indexing speed | 1,499 documents/s |
| App database | 7 MB |
| Reef database | 268 MB |

## Wrong answers

At least these. The earlier checks rejected them already.

- superseded decision: On which weekday do we ship the dashboard?
- superseded decision: What uptime target do we hold ingestion to?
- superseded decision: How far ahead must field trips be booked?
- decision: Which time zone do stored readings use?
- decision: What sits between gateways and the ingestion workers?
- decision: Which battery type goes in the winter probes?
- decision: How do employees sign in to internal tools?
- decision: When is the support desk staffed?
- decision: What approach did we choose for building the field app?
- decision: How long is a customer trial?
- decision: Why are customer trials as long as they are?
- problem and solution: What was the remedy for readings that showed up twice?
- problem and solution: What resolved the empty map some customers saw?
- problem and solution: How do we prevent connector corrosion at coastal sites?
- problem and solution: How did we get people back in after the sign-in lockout?
- problem and solution: How did we stop junk entries on the contact form?
- problem and solution: How did we handle the delayed sensor shipment?
- cross-channel: Why were installers wiring probes backwards and how was it corrected?
- cross-channel: What crashed the monthly reports and how did we solve it?
