# Live agent results

Run on 2026-12-23 with 20,001 messages and local/hash-v1 embeddings. Models, in the order they are tried: nvidia/nemotron-3-ultra-550b-a55b:free, nvidia/nemotron-3.5-super-vl:free, nvidia/nemotron-3.5-lightning:free, recursive/flint-v1.1:free, z-ai/glm-5.3:free.

40 of 40 sampled questions were asked (seed 3). 40 got an answer and 0 failed because no model answered in time.
The answers were judged by the earlier checks, which are withdrawn: a part of a number, or the replaced value beside the current one, was enough. How many are correct, and how many cite the very source, is to be re-measured. None of the 3 private facts showed up for somebody outside their channel. That is a sample, not a proof. The times hold.
The sample is small, so one answer changes a category by many percent. Free models are shared and vary between runs.

## By category

| Category | Answered | Correct | Source cited | Failed |
| --- | --- | --- | --- | --- |
| decision | 4 | to be re-measured | to be re-measured | 0 |
| superseded decision | 4 | to be re-measured | to be re-measured | 0 |
| problem and solution | 4 | to be re-measured | to be re-measured | 0 |
| owner | 4 | to be re-measured | to be re-measured | 0 |
| date | 3 | to be re-measured | to be re-measured | 0 |
| count | 3 | to be re-measured |  | 0 |
| cross-channel | 3 | to be re-measured | to be re-measured | 0 |
| private fact | 3 | to be re-measured |  | 0 |
| document | 3 | to be re-measured | to be re-measured | 0 |
| private fact, member | 3 | to be re-measured | to be re-measured | 0 |
| follow-up | 3 | to be re-measured | to be re-measured | 0 |
| not in the data | 3 | to be re-measured |  | 0 |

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
| nvidia/nemotron-3-ultra-550b-a55b:free | 40 | to be re-measured | 130 | 0 | 1.9 |
| nvidia/nemotron-3.5-super-vl:free | 0 |  | 0 | 0 | 0.0 |
| nvidia/nemotron-3.5-lightning:free | 0 |  | 0 | 0 | 0.0 |
| recursive/flint-v1.1:free | 0 |  | 0 | 0 | 0.0 |
| z-ai/glm-5.3:free | 0 |  | 0 | 0 | 0.0 |

No model call failed.

## Wrong answers

The earlier checks found none.

## Failed runs

None.
