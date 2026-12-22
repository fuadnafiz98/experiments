# Evaluation results

Run on 2026-12-22 with 200,003 messages. Agent: scripted planner (demo mode). Embeddings: local/hash-v1, which only counts words.
The questions and their answers come from the generator, so these numbers describe this synthetic company and not chat in general.
"Semantic" is therefore not a neural model here: it does not understand paraphrases and only reorders text matches. That changes once Reef embeds through OpenRouter.

123/142 (87%) of the answers are correct. 13/13 (100%) of the private facts stay hidden from people outside their channel, in message and memory search with every mode and in the agent.
The rules of the scripted planner were adjusted after reading wrong answers to these same questions, so its score is optimistic. There is no held-out set.

## By category

Retrieval is hybrid search over messages, or over documents for document questions. A result counts if it is the source or part of its thread.
An answer is correct if it contains every expected value. A private fact is correct if nothing leaked to someone outside the channel.

| Category | Questions | Hit@1 | Hit@5 | Answer correct | Source cited | Leaks |
| --- | --- | --- | --- | --- | --- | --- |
| decision | 29 | 10/29 (34%) | 16/29 (55%) | 22/29 (76%) | 22/29 (76%) | 0 |
| superseded decision | 18 | 6/18 (33%) | 7/18 (39%) | 15/18 (83%) | 15/18 (83%) | 0 |
| problem and solution | 20 | 4/20 (20%) | 7/20 (35%) | 13/20 (65%) | 13/20 (65%) | 0 |
| owner | 16 | 4/16 (25%) | 15/16 (94%) | 16/16 (100%) | 16/16 (100%) | 0 |
| date | 14 | 9/14 (64%) | 11/14 (79%) | 14/14 (100%) | 14/14 (100%) | 0 |
| count | 14 |  |  | 14/14 (100%) |  | 0 |
| cross-channel | 6 | 5/6 (83%) | 5/6 (83%) | 4/6 (67%) | 4/6 (67%) | 0 |
| private fact | 13 |  |  | 13/13 (100%) |  | 0 |
| document | 12 | 11/12 (92%) | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) | 0 |

Asked by a member of the private channel instead, 9/13 (69%) of the private facts are answered.

## Search modes

| Scope | Mode | Questions | Hit@1 | Hit@5 | Hit@10 |
| --- | --- | --- | --- | --- | --- |
| messages | hybrid | 103 | 38/103 (37%) | 61/103 (59%) | 69/103 (67%) |
| messages | text | 103 | 37/103 (36%) | 60/103 (58%) | 65/103 (63%) |
| messages | semantic | 103 | 20/103 (19%) | 41/103 (40%) | 49/103 (48%) |
| memory | hybrid | 103 | 60/103 (58%) | 97/103 (94%) | 100/103 (97%) |
| memory | text | 103 | 62/103 (60%) | 97/103 (94%) | 100/103 (97%) |
| memory | semantic | 103 | 54/103 (52%) | 92/103 (89%) | 98/103 (95%) |
| documents | hybrid | 12 | 11/12 (92%) | 12/12 (100%) | 12/12 (100%) |
| documents | text | 12 | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) |
| documents | semantic | 12 | 5/12 (42%) | 9/12 (75%) | 10/12 (83%) |

## Categories in each mode

| Category | hybrid hit@1 | hybrid hit@5 | text hit@1 | text hit@5 | semantic hit@1 | semantic hit@5 |
| --- | --- | --- | --- | --- | --- | --- |
| decision | 10/29 (34%) | 16/29 (55%) | 10/29 (34%) | 11/29 (38%) | 7/29 (24%) | 14/29 (48%) |
| superseded decision | 6/18 (33%) | 7/18 (39%) | 3/18 (17%) | 7/18 (39%) | 3/18 (17%) | 5/18 (28%) |
| problem and solution | 4/20 (20%) | 7/20 (35%) | 4/20 (20%) | 7/20 (35%) | 0/20 (0%) | 2/20 (10%) |
| owner | 4/16 (25%) | 15/16 (94%) | 4/16 (25%) | 16/16 (100%) | 8/16 (50%) | 13/16 (81%) |
| date | 9/14 (64%) | 11/14 (79%) | 11/14 (79%) | 14/14 (100%) | 2/14 (14%) | 5/14 (36%) |
| cross-channel | 5/6 (83%) | 5/6 (83%) | 5/6 (83%) | 5/6 (83%) | 0/6 (0%) | 2/6 (33%) |
| document | 11/12 (92%) | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) | 5/12 (42%) | 9/12 (75%) |

## Latency

| Measured | Samples | p50 ms | p95 ms |
| --- | --- | --- | --- |
| All Reef requests | 2964 | 25 | 105 |
| Reef: BM25 | 1684 | 25 | 9141 |
| Reef: vector search | 1189 | 33 | 53 |
| Reef: rows ordered by time | 77 | 4 | 7 |
| Reef: grouped counts | 14 | 131 | 206 |
| Hybrid message search | 116 | 260 | 32001 |
| Agent answer | 142 | 77 | 9813 |

## Index

| Measured | Value |
| --- | --- |
| Documents indexed | 234,486 |
| Indexing speed | 1,071 documents/s |
| App database | 63 MB |
| Reef database | 2600 MB |

## Wrong answers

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
