# Word-count vectors and a neural model side by side

Run on 2026-12-23 with 20,001 messages. Word count: local/hash-v1. Neural: openai/text-embedding-3-small with 512 dimensions, called through the embedding relay. Written by `npm run eval:compare`.
Text search uses no vectors, so its two columns should be equal. MRR is the mean of 1 / rank, with 0 for results after the tenth.
The company is generated and its facts are stated in short, clear sentences. In a real chat they are harder to find.

## Searching by the gist

60 things that a person may remember without the words: messages, threads, records and document passages from three years, chosen by a seed. The queries were written by hand before any of them was run.
No query shares a word with its target. The script checks this with Shoal's stemmer and by asking Reef's text index for the target.
Text search can still find a document by another passage, or a message by another part of its thread. The list is in [paraphrases.json](paraphrases.json).

| Scope | Mode | Queries | Hit@1, word count | Hit@5, word count | Hit@10, word count | MRR, word count | Hit@1, neural | Hit@5, neural | Hit@10, neural | MRR, neural |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| all | text | 60 | 3/60 (5%) | 4/60 (7%) | 4/60 (7%) | 0.06 | 3/60 (5%) | 4/60 (7%) | 4/60 (7%) | 0.06 |
| all | semantic | 60 | 2/60 (3%) | 3/60 (5%) | 3/60 (5%) | 0.04 | 37/60 (62%) | 52/60 (87%) | 56/60 (93%) | 0.73 |
| all | hybrid | 60 | 3/60 (5%) | 4/60 (7%) | 4/60 (7%) | 0.05 | 34/60 (57%) | 51/60 (85%) | 56/60 (93%) | 0.69 |
| messages | text | 24 | 0/24 (0%) | 0/24 (0%) | 0/24 (0%) | 0.00 | 0/24 (0%) | 0/24 (0%) | 0/24 (0%) | 0.00 |
| messages | semantic | 24 | 0/24 (0%) | 0/24 (0%) | 0/24 (0%) | 0.00 | 15/24 (63%) | 22/24 (92%) | 22/24 (92%) | 0.76 |
| messages | hybrid | 24 | 0/24 (0%) | 0/24 (0%) | 0/24 (0%) | 0.00 | 14/24 (58%) | 21/24 (88%) | 22/24 (92%) | 0.72 |
| threads | text | 12 | 0/12 (0%) | 0/12 (0%) | 0/12 (0%) | 0.00 | 0/12 (0%) | 0/12 (0%) | 0/12 (0%) | 0.00 |
| threads | semantic | 12 | 0/12 (0%) | 0/12 (0%) | 0/12 (0%) | 0.00 | 5/12 (42%) | 9/12 (75%) | 11/12 (92%) | 0.56 |
| threads | hybrid | 12 | 0/12 (0%) | 0/12 (0%) | 0/12 (0%) | 0.00 | 5/12 (42%) | 9/12 (75%) | 11/12 (92%) | 0.55 |
| memory | text | 12 | 0/12 (0%) | 0/12 (0%) | 0/12 (0%) | 0.00 | 0/12 (0%) | 0/12 (0%) | 0/12 (0%) | 0.00 |
| memory | semantic | 12 | 0/12 (0%) | 0/12 (0%) | 0/12 (0%) | 0.00 | 11/12 (92%) | 12/12 (100%) | 12/12 (100%) | 0.94 |
| memory | hybrid | 12 | 0/12 (0%) | 0/12 (0%) | 0/12 (0%) | 0.00 | 10/12 (83%) | 12/12 (100%) | 12/12 (100%) | 0.90 |
| documents | text | 12 | 3/12 (25%) | 4/12 (33%) | 4/12 (33%) | 0.29 | 3/12 (25%) | 4/12 (33%) | 4/12 (33%) | 0.29 |
| documents | semantic | 12 | 2/12 (17%) | 3/12 (25%) | 3/12 (25%) | 0.21 | 6/12 (50%) | 9/12 (75%) | 11/12 (92%) | 0.63 |
| documents | hybrid | 12 | 3/12 (25%) | 4/12 (33%) | 4/12 (33%) | 0.27 | 5/12 (42%) | 9/12 (75%) | 11/12 (92%) | 0.58 |

Hybrid search with the neural model does not have 9 of the 60 among the first five:

- "who leads when everything breaks, the person that noticed it or somebody else" (threads, not among ten)
- "how much uptime did we promise" (threads, rank 6)
- "how many calls can one client make before we block them" (threads, rank 7)
- "impossible results, the river surface was apparently under the ground" (documents, not among ten)
- "big downloads die before they finish" (documents, rank 10)
- "screen with all locations is really sluggish for large clients" (documents, rank 7)
- "sensor that cleans itself" (messages, rank 9)
- "animals building dams mess up the measurements" (messages, not among ten)
- "devices keep restarting over and over" (messages, not among ten)

The weighting of text matches in hybrid search was chosen while looking at these queries, so its row is optimistic. The semantic row has nothing to adjust.

## Typing errors

The 103 known questions over messages, with a letter swapped, dropped or doubled in the two longest words.

| Mode | Hit@1, word count | Hit@5, word count | Hit@10, word count | MRR, word count | Hit@1, neural | Hit@5, neural | Hit@10, neural | MRR, neural |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| text | 26/103 (25%) | 44/103 (43%) | 51/103 (50%) | 0.33 | 26/103 (25%) | 44/103 (43%) | 51/103 (50%) | 0.33 |
| semantic | 18/103 (17%) | 39/103 (38%) | 42/103 (41%) | 0.26 | 48/103 (47%) | 79/103 (77%) | 83/103 (81%) | 0.59 |
| hybrid | 22/103 (21%) | 44/103 (43%) | 51/103 (50%) | 0.30 | 46/103 (45%) | 78/103 (76%) | 83/103 (81%) | 0.58 |

## The known questions

The questions of [RESULTS.md](RESULTS.md), which share words with their answers.

| Scope | Mode | Questions | Hit@1, word count | Hit@5, word count | Hit@10, word count | MRR, word count | Hit@1, neural | Hit@5, neural | Hit@10, neural | MRR, neural |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| messages | text | 103 | 40/103 (39%) | 67/103 (65%) | 82/103 (80%) | 0.52 | 40/103 (39%) | 67/103 (65%) | 82/103 (80%) | 0.52 |
| messages | semantic | 103 | 28/103 (27%) | 46/103 (45%) | 51/103 (50%) | 0.34 | 56/103 (54%) | 86/103 (83%) | 92/103 (89%) | 0.68 |
| messages | hybrid | 103 | 35/103 (34%) | 70/103 (68%) | 80/103 (78%) | 0.49 | 54/103 (52%) | 88/103 (85%) | 93/103 (90%) | 0.67 |
| memory | text | 103 | 63/103 (61%) | 97/103 (94%) | 100/103 (97%) | 0.76 | 63/103 (61%) | 97/103 (94%) | 100/103 (97%) | 0.76 |
| memory | semantic | 103 | 55/103 (53%) | 92/103 (89%) | 99/103 (96%) | 0.67 | 64/103 (62%) | 101/103 (98%) | 103/103 (100%) | 0.80 |
| memory | hybrid | 103 | 61/103 (59%) | 97/103 (94%) | 100/103 (97%) | 0.75 | 67/103 (65%) | 101/103 (98%) | 103/103 (100%) | 0.81 |
| documents | text | 12 | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) | 1.00 | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) | 1.00 |
| documents | semantic | 12 | 4/12 (33%) | 8/12 (67%) | 8/12 (67%) | 0.49 | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) | 1.00 |
| documents | hybrid | 12 | 9/12 (75%) | 12/12 (100%) | 12/12 (100%) | 0.86 | 12/12 (100%) | 12/12 (100%) | 12/12 (100%) | 1.00 |

## Answers of the scripted agent

| Category | Word count | Neural |
| --- | --- | --- |
| all | 123/142 (87%) | 124/142 (87%) |
| decision | 21/29 (72%) | 22/29 (76%) |
| superseded decision | 15/18 (83%) | 15/18 (83%) |
| problem and solution | 14/20 (70%) | 13/20 (65%) |
| owner | 16/16 (100%) | 16/16 (100%) |
| date | 14/14 (100%) | 14/14 (100%) |
| count | 14/14 (100%) | 14/14 (100%) |
| cross-channel | 4/6 (67%) | 5/6 (83%) |
| private fact | 13/13 (100%) | 13/13 (100%) |
| document | 12/12 (100%) | 12/12 (100%) |
| private facts kept from outsiders | 13/13 (100%) | 13/13 (100%) |

## Time of one search

Milliseconds, p50 / p95, 100 searches per row, one after the other. Each text is new, so the embedding model is asked every time. Messages are searched in three namespaces, one for each year.

| Scope | Mode | Searches | Word count | Neural | of which embedding | Neural without embedding |
| --- | --- | --- | --- | --- | --- | --- |
| messages | text | 100 | 154 / 205 | 176 / 237 |  |  |
| messages | semantic | 100 | 213 / 309 | 617 / 851 | 328 / 535 | 285 / 320 |
| messages | hybrid | 100 | 211 / 307 | 810 / 986 | 342 / 514 | 461 / 532 |
| threads | text | 100 | 39 / 51 | 47 / 62 |  |  |
| threads | semantic | 100 | 55 / 82 | 379 / 463 | 303 / 386 | 75 / 93 |
| threads | hybrid | 100 | 56 / 87 | 429 / 558 | 302 / 413 | 123 / 146 |
| memory | text | 100 | 23 / 32 | 31 / 38 |  |  |
| memory | semantic | 100 | 27 / 41 | 335 / 416 | 307 / 388 | 30 / 35 |
| memory | hybrid | 100 | 27 / 38 | 367 / 516 | 303 / 466 | 61 / 77 |
| documents | text | 100 | 39 / 58 | 42 / 58 |  |  |
| documents | semantic | 100 | 91 / 128 | 354 / 423 | 294 / 359 | 59 / 68 |
| documents | hybrid | 100 | 94 / 125 | 409 / 508 | 298 / 385 | 112 / 138 |
