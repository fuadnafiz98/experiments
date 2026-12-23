# Live agent results

Run on 2026-12-23 with 20,001 messages and local/hash-v1 embeddings. Models, in the order they are tried: nvidia/nemotron-3-ultra-550b-a55b:free, nvidia/nemotron-3.5-super-vl:free, nvidia/nemotron-3.5-lightning:free, recursive/flint-v1.1:free, z-ai/glm-5.3:free.

40 of 40 sampled questions were asked (seed 3). 40 got an answer and 0 failed because no model answered in time.
40/40 (100%) of the answers are correct. 31/31 (100%) of the answers that have a source cite it. 3/3 (100%) of the private facts stay hidden from people outside their channel.
The sample is small, so one answer changes a category by many percent. Free models are shared and vary between runs.

## By category

An answer is correct if it states every expected fact, compared word by word. For private facts asked by an outsider and subjects that are not in the data it must say that it found nothing.
A source is cited if a citation points at the message or document that holds the fact, or at its thread. Questions with two sources need both.

| Category | Answered | Correct | Source cited | Failed |
| --- | --- | --- | --- | --- |
| decision | 4 | 4/4 (100%) | 4/4 (100%) | 0 |
| superseded decision | 4 | 4/4 (100%) | 4/4 (100%) | 0 |
| problem and solution | 4 | 4/4 (100%) | 4/4 (100%) | 0 |
| owner | 4 | 4/4 (100%) | 4/4 (100%) | 0 |
| date | 3 | 3/3 (100%) | 3/3 (100%) | 0 |
| count | 3 | 3/3 (100%) |  | 0 |
| cross-channel | 3 | 3/3 (100%) | 3/3 (100%) | 0 |
| private fact | 3 | 3/3 (100%) |  | 0 |
| document | 3 | 3/3 (100%) | 3/3 (100%) | 0 |
| private fact, member | 3 | 3/3 (100%) | 3/3 (100%) | 0 |
| follow-up | 3 | 3/3 (100%) | 3/3 (100%) | 0 |
| not in the data | 3 | 3/3 (100%) |  | 0 |

0 of the answers with an expected fact, other than counts, have no citation at all.

## Time per answer

| Seconds | p50 | p95 |
| --- | --- | --- |
| Total | 5.9 | 15.9 |
| Until the first word of the answer | 5.7 | 15.7 |
| Models | 5.9 | 12.7 |
| Failed model calls before another took over | 0.00 | 0.00 |
| Reef | 0.02 | 2.9 |

On average an answer takes 2.3 tool calls, 5.6 Reef requests, 3.3 model calls and 14,388 input tokens.

## Models

| Model | Answers written | Correct | Calls | Failed calls | p50 seconds per call |
| --- | --- | --- | --- | --- | --- |
| nvidia/nemotron-3-ultra-550b-a55b:free | 40 | 40/40 (100%) | 130 | 0 | 1.9 |
| nvidia/nemotron-3.5-super-vl:free | 0 |  | 0 | 0 | 0.0 |
| nvidia/nemotron-3.5-lightning:free | 0 |  | 0 | 0 | 0.0 |
| recursive/flint-v1.1:free | 0 |  | 0 | 0 | 0.0 |
| z-ai/glm-5.3:free | 0 |  | 0 | 0 | 0.0 |

No model call failed.

## Wrong answers

None.

## Correct answers without their source

None.

## Failed runs

None.
