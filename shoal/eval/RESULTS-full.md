# Evaluation results

Run on 2026-12-23 with 200,033 messages. Agent: scripted planner (demo mode). Embeddings: local/hash-v1, which only counts words.
The questions and their answers come from the generator, so these numbers describe this synthetic company and not chat in general.
"Semantic" is therefore not a neural model here: it does not understand paraphrases and only reorders text matches. That changes once Reef embeds through OpenRouter.

The answers were judged by the earlier checks, which are withdrawn: a part of a number, or the replaced value beside the current one, was enough. How many are correct, and how many cite the very source, is to be re-measured. None of the 13 private facts showed up for one person outside their channel, in message and memory search with every mode and in the agent. That is a sample, not a proof. Times, and the ranks of the source or its thread, hold.
The rules of the scripted planner were adjusted after reading wrong answers to these same questions, so any score is optimistic. There is no held-out set.

## By category

Retrieval is hybrid search over messages, or over documents for document questions. A result counts if it is the source or part of its thread.

| Category | Questions | Hit@1 | Hit@5 | Answer correct | Source cited | Leaks |
| --- | --- | --- | --- | --- | --- | --- |
| decision | 29 | 10/29 (34%) | 16/29 (55%) | to be re-measured | to be re-measured | 0 |
| superseded decision | 18 | 6/18 (33%) | 7/18 (39%) | to be re-measured | to be re-measured | 0 |
| problem and solution | 20 | 4/20 (20%) | 7/20 (35%) | to be re-measured | to be re-measured | 0 |
| owner | 16 | 4/16 (25%) | 16/16 (100%) | to be re-measured | to be re-measured | 0 |
| date | 14 | 9/14 (64%) | 11/14 (79%) | to be re-measured | to be re-measured | 0 |
| count | 14 |  |  | to be re-measured |  | 0 |
| cross-channel | 6 | 5/6 (83%) | 5/6 (83%) | to be re-measured | to be re-measured | 0 |
| private fact | 13 |  |  | to be re-measured |  | 0 |
| document | 12 | 11/12 (92%) | 12/12 (100%) | to be re-measured | to be re-measured | 0 |

How many of the private facts a member of the channel gets answered is to be re-measured.

## Search modes

| Scope | Mode | Questions | Hit@1 | Hit@5 | Hit@10 |
| --- | --- | --- | --- | --- | --- |
| messages | hybrid | 103 | 38/103 (37%) | 62/103 (60%) | 70/103 (68%) |
| messages | text | 103 | 37/103 (36%) | 60/103 (58%) | 64/103 (62%) |
| messages | semantic | 103 | 21/103 (20%) | 42/103 (41%) | 50/103 (49%) |
| memory | hybrid | 103 | 61/103 (59%) | 97/103 (94%) | 100/103 (97%) |
| memory | text | 103 | 63/103 (61%) | 97/103 (94%) | 100/103 (97%) |
| memory | semantic | 103 | 54/103 (52%) | 91/103 (88%) | 98/103 (95%) |
| documents | hybrid | 12 | 11/12 (92%) | 12/12 (100%) | 12/12 (100%) |
| documents | text | 12 | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) |
| documents | semantic | 12 | 5/12 (42%) | 9/12 (75%) | 10/12 (83%) |

## Categories in each mode

| Category | hybrid hit@1 | hybrid hit@5 | text hit@1 | text hit@5 | semantic hit@1 | semantic hit@5 |
| --- | --- | --- | --- | --- | --- | --- |
| decision | 10/29 (34%) | 16/29 (55%) | 10/29 (34%) | 11/29 (38%) | 7/29 (24%) | 14/29 (48%) |
| superseded decision | 6/18 (33%) | 7/18 (39%) | 3/18 (17%) | 7/18 (39%) | 3/18 (17%) | 5/18 (28%) |
| problem and solution | 4/20 (20%) | 7/20 (35%) | 4/20 (20%) | 7/20 (35%) | 0/20 (0%) | 2/20 (10%) |
| owner | 4/16 (25%) | 16/16 (100%) | 4/16 (25%) | 16/16 (100%) | 9/16 (56%) | 14/16 (88%) |
| date | 9/14 (64%) | 11/14 (79%) | 11/14 (79%) | 14/14 (100%) | 2/14 (14%) | 5/14 (36%) |
| cross-channel | 5/6 (83%) | 5/6 (83%) | 5/6 (83%) | 5/6 (83%) | 0/6 (0%) | 2/6 (33%) |
| document | 11/12 (92%) | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) | 5/12 (42%) | 9/12 (75%) |

## Latency

| Measured | Samples | p50 ms | p95 ms |
| --- | --- | --- | --- |
| All Reef requests | 6111 | 14 | 192 |
| Reef: BM25 | 4835 | 15 | 202 |
| Reef: vector search | 1187 | 31 | 41 |
| Reef: rows ordered by time | 75 | 4 | 5 |
| Reef: grouped counts | 14 | 55 | 81 |
| Hybrid message search | 116 | 895 | 1367 |
| Agent answer | 142 | 87 | 722 |

## Index

| Measured | Value |
| --- | --- |
| Documents indexed | 234,486 |
| Indexing speed | 1,304 documents/s |
| App database | 63 MB |
| Reef database | 2598 MB |

## Wrong answers

At least these. The earlier checks rejected them already.

- superseded decision: On which weekday do we ship the dashboard?
- superseded decision: What uptime target do we hold ingestion to?
- superseded decision: How far ahead must field trips be booked?
- decision: Which time zone do stored readings use?
- decision: Which battery type goes in the winter probes?
- decision: How do employees sign in to internal tools?
- decision: When is the support desk staffed?
- decision: What approach did we choose for building the field app?
- decision: How long is a customer trial?
- decision: Why are customer trials as long as they are?
- problem and solution: What was the remedy for readings that showed up twice?
- problem and solution: What resolved the empty map some customers saw?
- problem and solution: How do we prevent connector corrosion at coastal sites?
- problem and solution: What did we do about large exports timing out?
- problem and solution: How did we get people back in after the sign-in lockout?
- problem and solution: How did we stop junk entries on the contact form?
- problem and solution: How did we handle the delayed sensor shipment?
- cross-channel: Why were installers wiring probes backwards and how was it corrected?
- cross-channel: What crashed the monthly reports and how did we solve it?
- count: How many messages were posted in #field-ops in 2026?
- count: How many decisions were recorded in 2026?
