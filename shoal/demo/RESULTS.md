# Scenario results

73 journeys through the real interface, each checked against the app database. Written by `npm run demo`.

A wait lasts from the last key or click until the complete result is on screen. The search box waits 250 ms after the last key before it searches, which is included. Reef time is the sum of the server times that Reef reported for the requests behind one wait. Live mode asks a chat model, demo mode follows scripted rules. An answer in live mode that no model could give is counted under the scripted agent.

An answer of the agent is correct if it gives every expected value as what holds today, gives a replaced value only as replaced, and cites the very message or document that holds the fact. When there is no answer, it has to say so, give nothing instead and cite nothing. The runs of 2026-12-23 were judged by looser checks: a part of a number, any one source, both the old and the new value, a part of a word on a page, or a phrase such as "there is no" were enough. What those checks accepted is marked "to be re-measured". All other results, and all times, are as measured.

| Correct, wait p50 / p95 | Live mode, 20,001 messages | Demo mode, 20,003 messages | Demo mode, 200,027 messages |
| --- | --- | --- | --- |
| Browsing | 1 correct, 0 wrong, 3 to be re-measured, 342 ms / 3.64 s | 1 correct, 0 wrong, 3 to be re-measured, 69 ms / 324 ms | 1 correct, 0 wrong, 3 to be re-measured, 117 ms / 1.11 s |
| Search | 7 of 9, 241 ms / 670 ms | 7 of 9, 169 ms / 477 ms | 7 of 9, 413 ms / 1.17 s |
| Filters | 5 correct, 0 wrong, 1 to be re-measured, 144 ms / 437 ms | 5 correct, 0 wrong, 1 to be re-measured, 112 ms / 385 ms | 5 correct, 0 wrong, 1 to be re-measured, 267 ms / 1.03 s |
| Threads | 1 correct, 0 wrong, 3 to be re-measured, 311 ms / 853 ms | 1 correct, 0 wrong, 3 to be re-measured, 293 ms / 753 ms | 1 correct, 0 wrong, 3 to be re-measured, 633 ms / 2.91 s |
| Documents and citations | 2 correct, 0 wrong, 3 to be re-measured, 331 ms / 7.22 s | 2 correct, 0 wrong, 3 to be re-measured, 64 ms / 363 ms | 2 correct, 0 wrong, 3 to be re-measured, 131 ms / 383 ms |
| Memory | 4 correct, 0 wrong, 1 to be re-measured, 52 ms / 343 ms | 4 correct, 0 wrong, 1 to be re-measured, 43 ms / 301 ms | 4 correct, 0 wrong, 1 to be re-measured, 48 ms / 303 ms |
| Agent answers | 0 correct, 1 wrong, 14 to be re-measured, 5.14 s / 20.15 s | to be re-measured, 69 ms / 591 ms | 0 correct, 1 wrong, 14 to be re-measured, 104 ms / 2.75 s |
| Permissions | to be re-measured, 328 ms / 17.97 s | to be re-measured, 202 ms / 475 ms | to be re-measured, 316 ms / 2.16 s |
| Hard cases | 11 correct, 0 wrong, 5 to be re-measured, 358 ms / 11.15 s | 11 correct, 0 wrong, 5 to be re-measured, 306 ms / 615 ms | 10 correct, 1 wrong, 5 to be re-measured, 333 ms / 2.83 s |
| Index status | to be re-measured, 173 ms / 173 ms | to be re-measured, 104 ms / 104 ms | to be re-measured, 162 ms / 162 ms |
| All | 31 correct, 3 wrong, 39 to be re-measured, 334 ms / 10.57 s | 31 correct, 2 wrong, 40 to be re-measured, 159 ms / 538 ms | 30 correct, 4 wrong, 39 to be re-measured, 303 ms / 2.16 s |
| Agent answers, p50 / p95 only | 5.51 s / 19.40 s | 72 ms / 270 ms | 110 ms / 928 ms |
| Searches, filters and lists, p50 / p95 only | 250 ms / 712 ms | 202 ms / 594 ms | 361 ms / 2.16 s |
| Posting a message, p50 / p95 only | 62 ms / 83 ms | 49 ms / 78 ms | 37 ms / 81 ms |
| Answers written by | nvidia/nemotron-3-ultra-550b-a55b:free (25 answers) | scripted agent, no model (25 answers) | scripted agent, no model (25 answers) |
| Embeddings | local/hash-v1 | local/hash-v1 | local/hash-v1 |
| Run on | 2026-12-23 | 2026-12-23 | 2026-12-23 |

## Live mode, 20,001 messages

| What | Waits | First part p50 / p95 | Complete p50 / p95 | Reef p50 / p95 | Model p50 / p95 |
| --- | --- | --- | --- | --- | --- |
| Agent answers | 25 | 2.19 s / 3.09 s | 5.51 s / 19.40 s | 40 ms / 508 ms | 5.32 s / 19.31 s |
| Searches, filters and lists | 91 | 249 ms / 711 ms | 250 ms / 712 ms | 56 ms / 430 ms |  |
| Posting a message | 6 | 62 ms / 83 ms | 62 ms / 83 ms | 9 ms / 25 ms |  |

### Slowest waits

1. 20.15 s, of which Reef 170 ms in 13 requests: Ask: What happened with the gateway radio between 2024-01-01 and 2024-12-31? (`agent-between-dates`)
   - `shoal-messages-2024`, 51 ms, 90 rows examined: ANN(text), filters channel_id In [34 values], id In [90 values]
   - `shoal-messages-2024`, 41 ms, 61 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2024`, 27 ms, 28 rows examined: BM25(text) in each of 16 channels
2. 19.40 s, of which Reef 22 ms in 4 requests: Ask: Show me the history of the probe housing (`agent-history`)
   - `shoal-decisions`, 12 ms, 10 rows examined: BM25(statement) in each of 16 channels
   - `shoal-decisions`, 11 ms, 4 rows examined: BM25(statement) in each of 16 channels
   - `shoal-decisions`, 8 ms, 0 rows examined: BM25(statement) in each of 2 channels
3. 17.97 s, of which Reef 18 ms in 3 requests: Ask: How many messages were posted in #compensation in 2025? (`private-count`)
   - `shoal-messages-2025`, 21 ms, 6750 rows examined: order by ts desc, filters channel_id In [30 values]
   - `shoal-messages-2025`, 8 ms, 0 rows examined: BM25(text), filters channel_id In [30 values]
   - `shoal-messages-2025`, 7 ms, 0 rows examined: BM25(text), filters channel_id In [30 values]
4. 11.96 s, of which Reef 508 ms in 31 requests: Ask: What is the top of the senior engineer salary band? (`private-outsider`)
   - `shoal-messages-2026`, 61 ms, 0 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2024`, 50 ms, 0 rows examined: BM25(text) in each of 16 channels
   - `shoal-documents`, 46 ms, 0 rows examined: BM25(text) in each of 16 channels
5. 11.67 s, of which Reef 412 ms in 37 requests: Ask: Which rocket engine did we certify for the Mars mission? (`hard-false-premise`)
   - `shoal-messages-2024`, 35 ms, 0 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2024`, 32 ms, 1 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2025`, 31 ms, 2 rows examined: BM25(text) in each of 16 channels
6. 11.15 s, of which Reef 329 ms in 20 requests: Ask: Hi! Sorry to bother you, I am new here and I have a call with a council this afternoon, and they will surely want to know this: could you please tell me how long a customer trial runs with us these days, and why? Thank you so much! (`hard-long-question`)
   - `shoal-decisions`, 59 ms, 4 rows examined: BM25(statement) in each of 16 channels
   - `shoal-messages-2024`, 51 ms, 113 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2025`, 37 ms, 102 rows examined: BM25(text) in each of 16 channels
7. 10.57 s, of which Reef 5 ms in 1 requests: Ask: Which questions are still open? (`agent-open-questions`)
   - `shoal-decisions`, 12 ms, 12 rows examined: order by ts desc, filters channel_id In [34 values], kind In ["question"], status In ["open"]
8. 9.12 s, of which Reef 404 ms in 40 requests: Ask: What is the wifi password of the Lisbon office? (`hard-unknown-fact`)
   - `shoal-messages-2024`, 34 ms, 4 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2025`, 29 ms, 0 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2024`, 29 ms, 0 rows examined: BM25(text) in each of 16 channels
9. 8.12 s, of which Reef 515 ms in 45 requests: Ask: Who knows about the turbidity head? (`agent-expert`)
   - `shoal-messages-2024`, 35 ms, 59 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2026`, 32 ms, 67 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2026`, 30 ms, 67 rows examined: BM25(text) in each of 16 channels
10. 7.46 s, of which Reef 15 ms in 3 requests: Ask: How many messages about gateways per channel? (`agent-per-channel`)
   - `shoal-messages-2024`, 10 ms, 103 rows examined: BM25(text), filters channel_id In [34 values]
   - `shoal-messages-2025`, 8 ms, 109 rows examined: BM25(text), filters channel_id In [34 values]
   - `shoal-messages-2026`, 7 ms, 87 rows examined: BM25(text), filters channel_id In [34 values]

### Wrong

- `search-paraphrase`, Describe a problem in other words. Asked: "phones do not ring during an alarm". Expected: The report about silent phones is among the first five.
  - The report is not on the first page, expected within the first 5
- `search-semantic`, Search by meaning without a shared word. Asked: "condensation on optics in winter". Expected: The message about misted camera glass is among the first ten.
  - No message about the misted cameras is among the first ten
- `agent-between-dates`, What happened between two dates. Asked: "What happened with the gateway radio between 2024-01-01 and 2024-12-31?". Expected: The first decision only, nothing from later years.
  - The answer does not contain "2.4 GHz mesh"

### Every scenario

| Scenario | Asked | Result | Longest wait | Reef | Answered by |
| --- | --- | --- | --- | --- | --- |
| `browse-channel` | #field-ops | to be re-measured |  |  |  |
| `browse-jump` | manuf | correct | 342 ms | 109 ms |  |
| `post-and-search` | A message with a new word | to be re-measured | 363 ms | 22 ms |  |
| `post-and-ask` | Where is the new crate stored? | to be re-measured | 3.64 s | 26 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `search-ticket` | Ticket and a number that occurs once | correct | 677 ms | 266 ms |  |
| `search-error` | gateway timeout | correct | 588 ms | 187 ms |  |
| `search-product` | Shoreline 4 launch | correct | 616 ms | 195 ms |  |
| `search-paraphrase` | phones do not ring during an alarm | wrong | 670 ms | 254 ms |  |
| `search-semantic` | condensation on optics in winter | wrong | 548 ms | 460 ms |  |
| `search-counts` | Saltmere | correct | 384 ms | 37 ms |  |
| `search-newest` | otter | correct | 510 ms | 69 ms |  |
| `search-oldest` | otter | correct | 446 ms | 42 ms |  |
| `search-deep` | photos, ten more pages | correct | 514 ms | 144 ms |  |
| `filter-stacked` | photos in one channel, by one person, in 2025 | correct | 459 ms | 119 ms |  |
| `filter-kind` | Kind: Decision, Year: 2026 | correct | 182 ms | 106 ms |  |
| `filter-range` | barometer, 15 November 2024 to 15 February 2025 | correct | 406 ms | 51 ms |  |
| `filter-everything` | A person's decisions in one channel and year, oldest first | correct | 216 ms | 121 ms |  |
| `filter-two-channels` | barometer in #research and #hardware | correct | 437 ms | 63 ms |  |
| `filter-empty-range` | gateway in 2020 | to be re-measured | 371 ms | 49 ms |  |
| `thread-context` | upland units dying after ten weeks | to be re-measured | 405 ms | 80 ms |  |
| `thread-reply` | signing certificate for push messages | to be re-measured | 545 ms | 178 ms |  |
| `thread-around` | An old message, then back to today | to be re-measured | 853 ms | 452 ms |  |
| `thread-open` | calibration, status Open | correct | 311 ms | 6 ms |  |
| `document-passage` | sleep mode microamps battery terminals | to be re-measured | 331 ms | 27 ms |  |
| `document-title` | Field safety handbook | correct | 399 ms | 68 ms |  |
| `document-long` | postmortem ingestion backlog | correct | 384 ms | 45 ms |  |
| `citation-passage` | At what flow speed must field crews stay out of the water? | to be re-measured | 7.22 s | 225 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `citation-message` | Why did we switch the gateway radio? | to be re-measured | 3.84 s | 39 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `memory-reason` | gateway radio | correct | 343 ms | 21 ms |  |
| `memory-superseded` | raw reading retention | to be re-measured | 325 ms | 27 ms |  |
| `memory-problems` | Problems, #firmware, Resolved | correct | 140 ms | 19 ms |  |
| `memory-questions` | Questions, Open | correct | 50 ms | 13 ms |  |
| `memory-owner` | Owner: the person with the most records | correct | 52 ms | 9 ms |  |
| `agent-reason` | Why did we change the river probe sampling interval? | to be re-measured | 5.01 s | 41 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `agent-then-and-now` | What is the public API rate limit, and what was it before? | to be re-measured | 4.53 s | 40 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `agent-problem` | What stops the camera lenses from fogging up? | to be re-measured | 6.27 s | 84 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `agent-cross-channel` | What caused the Greywater valley outage and how was it repaired? | to be re-measured | 5.36 s | 19 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `agent-owner` | Who should I ask about the bootloader? | to be re-measured | 3.87 s | 35 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `agent-expert` | Who knows about the turbidity head? | to be re-measured | 8.12 s | 515 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `agent-history` | Show me the history of the probe housing | to be re-measured | 19.40 s | 22 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `agent-between-dates` | What happened with the gateway radio between 2024-01-01 and 2024-12-31? | wrong | 20.15 s | 170 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `agent-per-month` | How many messages about Saltmere per month in 2025? | to be re-measured | 4.14 s | 4 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `agent-per-channel` | How many messages about gateways per channel? | to be re-measured | 7.46 s | 15 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `agent-count-person` | How many messages has Priya Marrowby written in 2025? | to be re-measured | 3.62 s | 10 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `agent-two-questions` | Who owns the ingestion pipeline, and what cleared the ingestion backlog? | to be re-measured | 5.51 s | 40 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `agent-follow-up` | What is the minimum password length for staff accounts? And why was it changed? | to be re-measured | 4.13 s | 26 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `agent-open-questions` | Which questions are still open? | to be re-measured | 10.57 s | 5 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `agent-in-channel` | What was decided here recently? (in #hardware) | to be re-measured | 5.14 s | 4 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `private-member` | What is the top of the senior engineer salary band? | to be re-measured | 5.40 s | 60 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `private-outsider` | What is the top of the senior engineer salary band? | to be re-measured | 11.96 s | 508 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `private-search` | senior engineer band 118,400 in messages, threads, memory and documents | to be re-measured | 529 ms | 187 ms |  |
| `private-autocomplete` | comp | to be re-measured | 193 ms | 11 ms |  |
| `private-count` | How many messages were posted in #compensation in 2025? | to be re-measured | 17.97 s | 18 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `private-link` | The address of the private channel | to be re-measured |  |  |  |
| `private-post` | Post in #compensation, then search as somebody else | to be re-measured | 591 ms | 226 ms |  |
| `private-index` | Filter by #compensation, then open the index page as somebody else | to be re-measured | 346 ms | 227 ms |  |
| `hard-common-words` | gateway customer photos today | correct | 846 ms | 430 ms |  |
| `hard-exact-total` | photos | correct | 461 ms | 360 ms |  |
| `hard-question-words` | Who should I ask about the bootloader? | correct | 358 ms | 18 ms |  |
| `hard-long-paste` | The middle of the field safety handbook | correct | 805 ms | 434 ms |  |
| `hard-too-long` | 1,400 characters | correct | 322 ms | 0 ms |  |
| `hard-quotes` | "green pins again" (harbour)! AND [connector] /pins/ -- %_* | correct | 712 ms | 316 ms |  |
| `hard-typo` | calibraton rigg | correct | 893 ms | 487 ms |  |
| `hard-prefix` | barome | correct | 443 ms | 214 ms |  |
| `hard-japanese` | 水位センサー | correct | 325 ms | 12 ms |  |
| `hard-emoji` | 🦦 | correct | 357 ms | 14 ms |  |
| `hard-accents` | Koln visit, posted as Köln | correct | 334 ms | 12 ms |  |
| `hard-only-punctuation` | ??? !!! | to be re-measured | 351 ms | 8 ms |  |
| `hard-nonsense` | zxqvbn | to be re-measured | 575 ms | 219 ms |  |
| `hard-unknown-fact` | What is the wifi password of the Lisbon office? | to be re-measured | 9.12 s | 404 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `hard-false-premise` | Which rocket engine did we certify for the Mars mission? | to be re-measured | 11.67 s | 412 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `hard-long-question` | Forty words around one simple question | to be re-measured | 11.15 s | 329 ms | nvidia/nemotron-3-ultra-550b-a55b:free |
| `index-status` | The index page | to be re-measured | 173 ms | 0 ms |  |

## Demo mode, 20,003 messages

| What | Waits | First part p50 / p95 | Complete p50 / p95 | Reef p50 / p95 | Model p50 / p95 |
| --- | --- | --- | --- | --- | --- |
| Agent answers | 25 | 69 ms / 99 ms | 72 ms / 270 ms | 27 ms / 185 ms |  |
| Searches, filters and lists | 91 | 202 ms / 594 ms | 202 ms / 594 ms | 40 ms / 290 ms |  |
| Posting a message | 6 | 46 ms / 78 ms | 49 ms / 78 ms | 8 ms / 22 ms |  |

### Slowest waits

1. 753 ms, of which Reef 406 ms in 12 requests: Search for "Ticket 1817 is mine. The build server looks fine again when the signa…" (`thread-around`)
   - `shoal-messages-2026`, 72 ms, 685 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2024`, 68 ms, 705 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2025`, 67 ms, 731 rows examined: BM25(text) in each of 16 channels
2. 709 ms, of which Reef 352 ms in 21 requests: Search for "calibraton rigg" (`hard-typo`)
   - `shoal-messages-2026`, 189 ms, 6708 rows examined: order by ts desc, filters channel_id In [34 values], text Fuzzy [1 value] or text Fuzzy [1 value]
   - `shoal-messages-2024`, 21 ms, 4 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2026`, 21 ms, 4 rows examined: BM25(text) in each of 16 channels
3. 615 ms, of which Reef 303 ms in 4 requests: Search for "A second visit confirmed that the camera box is slower than usual at …" (`hard-long-paste`)
   - `shoal-documents`, 129 ms, 303 rows examined: BM25(text) in each of 16 channels
   - `shoal-documents`, 120 ms, 274 rows examined: BM25(text) in each of 16 channels
   - `shoal-documents`, 59 ms, 400 rows examined: ANN(text), filters channel_id In [34 values], id In [300 values]
4. 605 ms, of which Reef 273 ms in 12 requests: Search for "gateway customer photos today" (`hard-common-words`)
   - `shoal-messages-2024`, 40 ms, 459 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2026`, 38 ms, 300 rows examined: ANN(text), filters channel_id In [34 values], id In [300 values]
   - `shoal-messages-2025`, 38 ms, 458 rows examined: BM25(text) in each of 16 channels
5. 594 ms, of which Reef 247 ms in 12 requests: Search for ""green pins again" (harbour)! AND [connector] /pins/ -- %_*" (`hard-quotes`)
   - `shoal-messages-2025`, 41 ms, 171 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2024`, 38 ms, 162 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2024`, 32 ms, 244 rows examined: ANN(text), filters channel_id In [34 values], id In [244 values]
6. 591 ms, of which Reef 415 ms in 45 requests: Ask: Who knows about the turbidity head? (`agent-expert`)
   - `shoal-messages-2024`, 25 ms, 59 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2024`, 23 ms, 59 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2025`, 22 ms, 57 rows examined: BM25(text) in each of 16 channels
7. 538 ms, of which Reef 213 ms in 4 requests: Search for "zxqvbn" (`hard-nonsense`)
   - `shoal-messages-2026`, 205 ms, 6711 rows examined: order by ts desc, filters channel_id In [34 values], text Fuzzy [1 value]
   - `shoal-messages-2024`, 11 ms, 0 rows examined: BM25(text), filters channel_id In [34 values]
   - `shoal-messages-2025`, 9 ms, 0 rows examined: BM25(text), filters channel_id In [34 values]
8. 478 ms, of which Reef 150 ms in 12 requests: Search for "Ticket 7159" (`search-ticket`)
   - `shoal-messages-2026`, 24 ms, 203 rows examined: ANN(text), filters channel_id In [34 values], id In [203 values]
   - `shoal-messages-2025`, 23 ms, 200 rows examined: ANN(text), filters channel_id In [34 values], id In [200 values]
   - `shoal-messages-2024`, 23 ms, 198 rows examined: ANN(text), filters channel_id In [34 values], id In [198 values]
9. 477 ms, of which Reef 146 ms in 12 requests: Search for "phones do not ring during an alarm" (`search-paraphrase`)
   - `shoal-messages-2026`, 26 ms, 57 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2025`, 25 ms, 52 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2024`, 24 ms, 47 rows examined: BM25(text) in each of 16 channels
10. 475 ms, of which Reef 155 ms in 12 requests: Search for "signing certificate for push messages" (`thread-reply`)
   - `shoal-messages-2024`, 30 ms, 70 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2026`, 27 ms, 50 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2025`, 26 ms, 59 rows examined: BM25(text) in each of 16 channels

### Wrong

- `search-paraphrase`, Describe a problem in other words. Asked: "phones do not ring during an alarm". Expected: The report about silent phones is among the first five.
  - The report is not on the first page, expected within the first 5
- `search-semantic`, Search by meaning without a shared word. Asked: "condensation on optics in winter". Expected: The message about misted camera glass is among the first ten.
  - No message about the misted cameras is among the first ten

### Every scenario

| Scenario | Asked | Result | Longest wait | Reef | Answered by |
| --- | --- | --- | --- | --- | --- |
| `browse-channel` | #field-ops | to be re-measured |  |  |  |
| `browse-jump` | manuf | correct | 324 ms | 114 ms |  |
| `post-and-search` | A message with a new word | to be re-measured | 301 ms | 12 ms |  |
| `post-and-ask` | Where is the new crate stored? | to be re-measured | 69 ms | 20 ms | scripted agent, no model |
| `search-ticket` | Ticket and a number that occurs once | correct | 478 ms | 150 ms |  |
| `search-error` | gateway timeout | correct | 464 ms | 138 ms |  |
| `search-product` | Shoreline 4 launch | correct | 446 ms | 118 ms |  |
| `search-paraphrase` | phones do not ring during an alarm | wrong | 477 ms | 146 ms |  |
| `search-semantic` | condensation on optics in winter | wrong | 410 ms | 86 ms |  |
| `search-counts` | Saltmere | correct | 339 ms | 32 ms |  |
| `search-newest` | otter | correct | 368 ms | 40 ms |  |
| `search-oldest` | otter | correct | 350 ms | 37 ms |  |
| `search-deep` | photos, ten more pages | correct | 415 ms | 96 ms |  |
| `filter-stacked` | photos in one channel, by one person, in 2025 | correct | 423 ms | 98 ms |  |
| `filter-kind` | Kind: Decision, Year: 2026 | correct | 184 ms | 128 ms |  |
| `filter-range` | barometer, 15 November 2024 to 15 February 2025 | correct | 361 ms | 44 ms |  |
| `filter-everything` | A person's decisions in one channel and year, oldest first | correct | 159 ms | 99 ms |  |
| `filter-two-channels` | barometer in #research and #hardware | correct | 366 ms | 52 ms |  |
| `filter-empty-range` | gateway in 2020 | to be re-measured | 385 ms | 48 ms |  |
| `thread-context` | upland units dying after ten weeks | to be re-measured | 385 ms | 77 ms |  |
| `thread-reply` | signing certificate for push messages | to be re-measured | 475 ms | 155 ms |  |
| `thread-around` | An old message, then back to today | to be re-measured | 753 ms | 406 ms |  |
| `thread-open` | calibration, status Open | correct | 293 ms | 7 ms |  |
| `document-passage` | sleep mode microamps battery terminals | to be re-measured | 316 ms | 24 ms |  |
| `document-title` | Field safety handbook | correct | 363 ms | 65 ms |  |
| `document-long` | postmortem ingestion backlog | correct | 325 ms | 25 ms |  |
| `citation-passage` | At what flow speed must field crews stay out of the water? | to be re-measured | 194 ms | 117 ms | scripted agent, no model |
| `citation-message` | Why did we switch the gateway radio? | to be re-measured | 52 ms | 18 ms | scripted agent, no model |
| `memory-reason` | gateway radio | correct | 301 ms | 18 ms |  |
| `memory-superseded` | raw reading retention | to be re-measured | 301 ms | 19 ms |  |
| `memory-problems` | Problems, #firmware, Resolved | correct | 44 ms | 13 ms |  |
| `memory-questions` | Questions, Open | correct | 43 ms | 15 ms |  |
| `memory-owner` | Owner: the person with the most records | correct | 52 ms | 9 ms |  |
| `agent-reason` | Why did we change the river probe sampling interval? | to be re-measured | 82 ms | 27 ms | scripted agent, no model |
| `agent-then-and-now` | What is the public API rate limit, and what was it before? | to be re-measured | 61 ms | 19 ms | scripted agent, no model |
| `agent-problem` | What stops the camera lenses from fogging up? | to be re-measured | 107 ms | 58 ms | scripted agent, no model |
| `agent-cross-channel` | What caused the Greywater valley outage and how was it repaired? | to be re-measured | 111 ms | 59 ms | scripted agent, no model |
| `agent-owner` | Who should I ask about the bootloader? | to be re-measured | 72 ms | 23 ms | scripted agent, no model |
| `agent-expert` | Who knows about the turbidity head? | to be re-measured | 591 ms | 415 ms | scripted agent, no model |
| `agent-history` | Show me the history of the probe housing | to be re-measured | 56 ms | 19 ms | scripted agent, no model |
| `agent-between-dates` | What happened with the gateway radio between 2024-01-01 and 2024-12-31? | to be re-measured | 69 ms | 28 ms | scripted agent, no model |
| `agent-per-month` | How many messages about Saltmere per month in 2025? | to be re-measured | 57 ms | 4 ms | scripted agent, no model |
| `agent-per-channel` | How many messages about gateways per channel? | to be re-measured | 57 ms | 16 ms | scripted agent, no model |
| `agent-count-person` | How many messages has Priya Marrowby written in 2025? | to be re-measured | 59 ms | 10 ms | scripted agent, no model |
| `agent-two-questions` | Who owns the ingestion pipeline, and what cleared the ingestion backlog? | to be re-measured | 239 ms | 125 ms | scripted agent, no model |
| `agent-follow-up` | What is the minimum password length for staff accounts? And why was it changed? | to be re-measured | 207 ms | 117 ms | scripted agent, no model |
| `agent-open-questions` | Which questions are still open? | to be re-measured | 55 ms | 3 ms | scripted agent, no model |
| `agent-in-channel` | What was decided here recently? (in #hardware) | to be re-measured | 59 ms | 2 ms | scripted agent, no model |
| `private-member` | What is the top of the senior engineer salary band? | to be re-measured | 65 ms | 25 ms | scripted agent, no model |
| `private-outsider` | What is the top of the senior engineer salary band? | to be re-measured | 233 ms | 158 ms | scripted agent, no model |
| `private-search` | senior engineer band 118,400 in messages, threads, memory and documents | to be re-measured | 451 ms | 126 ms |  |
| `private-autocomplete` | comp | to be re-measured | 232 ms | 10 ms |  |
| `private-count` | How many messages were posted in #compensation in 2025? | to be re-measured | 28 ms | 0 ms | scripted agent, no model |
| `private-link` | The address of the private channel | to be re-measured |  |  |  |
| `private-post` | Post in #compensation, then search as somebody else | to be re-measured | 475 ms | 185 ms |  |
| `private-index` | Filter by #compensation, then open the index page as somebody else | to be re-measured | 202 ms | 132 ms |  |
| `hard-common-words` | gateway customer photos today | correct | 605 ms | 273 ms |  |
| `hard-exact-total` | photos | correct | 360 ms | 301 ms |  |
| `hard-question-words` | Who should I ask about the bootloader? | correct | 306 ms | 15 ms |  |
| `hard-long-paste` | The middle of the field safety handbook | correct | 615 ms | 303 ms |  |
| `hard-too-long` | 1,400 characters | correct | 278 ms | 0 ms |  |
| `hard-quotes` | "green pins again" (harbour)! AND [connector] /pins/ -- %_* | correct | 594 ms | 247 ms |  |
| `hard-typo` | calibraton rigg | correct | 709 ms | 352 ms |  |
| `hard-prefix` | barome | correct | 455 ms | 238 ms |  |
| `hard-japanese` | 水位センサー | correct | 315 ms | 14 ms |  |
| `hard-emoji` | 🦦 | correct | 318 ms | 15 ms |  |
| `hard-accents` | Koln visit, posted as Köln | correct | 338 ms | 27 ms |  |
| `hard-only-punctuation` | ??? !!! | to be re-measured | 297 ms | 9 ms |  |
| `hard-nonsense` | zxqvbn | to be re-measured | 538 ms | 213 ms |  |
| `hard-unknown-fact` | What is the wifi password of the Lisbon office? | to be re-measured | 225 ms | 151 ms | scripted agent, no model |
| `hard-false-premise` | Which rocket engine did we certify for the Mars mission? | to be re-measured | 270 ms | 185 ms | scripted agent, no model |
| `hard-long-question` | Forty words around one simple question | to be re-measured | 74 ms | 30 ms | scripted agent, no model |
| `index-status` | The index page | to be re-measured | 104 ms | 0 ms |  |

## Demo mode, 200,027 messages

| What | Waits | First part p50 / p95 | Complete p50 / p95 | Reef p50 / p95 | Model p50 / p95 |
| --- | --- | --- | --- | --- | --- |
| Agent answers | 25 | 88 ms / 213 ms | 110 ms / 928 ms | 51 ms / 765 ms |  |
| Searches, filters and lists | 91 | 361 ms / 2.16 s | 361 ms / 2.16 s | 165 ms / 1.81 s |  |
| Posting a message | 6 | 37 ms / 80 ms | 37 ms / 81 ms | 13 ms / 36 ms |  |

### Slowest waits

1. 3.79 s, of which Reef 3.71 s in 6 requests: Match by text (`hard-exact-total`)
   - `shoal-messages-2024`, 1.26 s, 66939 rows examined: count by channel_id, kind + count by author_id, month, filters channel_id In [34 values]
   - `shoal-messages-2025`, 1.22 s, 67764 rows examined: count by channel_id, kind + count by author_id, month, filters channel_id In [34 values]
   - `shoal-messages-2026`, 1.09 s, 65327 rows examined: count by channel_id, kind + count by author_id, month, filters channel_id In [34 values]
2. 3.22 s, of which Reef 3.14 s in 6 requests: Match by semantic (`search-semantic`)
   - `shoal-messages-2024`, 1.04 s, 66939 rows examined: count by channel_id, kind + count by author_id, month, filters channel_id In [34 values]
   - `shoal-messages-2025`, 1.01 s, 67764 rows examined: count by channel_id, kind + count by author_id, month, filters channel_id In [34 values]
   - `shoal-messages-2026`, 962 ms, 65326 rows examined: count by channel_id, kind + count by author_id, month, filters channel_id In [34 values]
3. 2.91 s, of which Reef 2.50 s in 12 requests: Search for "Ticket 4782 is mine. The solar panel drops off for a minute since thi…" (`thread-around`)
   - `shoal-messages-2024`, 670 ms, 5058 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2026`, 465 ms, 4906 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2025`, 464 ms, 4961 rows examined: BM25(text) in each of 16 channels
4. 2.83 s, of which Reef 2.42 s in 22 requests: Search for "calibraton rigg" (`hard-typo`)
   - `shoal-messages-2026`, 1.89 s, 65327 rows examined: order by ts desc, filters channel_id In [34 values], text Fuzzy [1 value] or text Fuzzy [1 value]
   - `shoal-messages-2026`, 96 ms, 13 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2025`, 91 ms, 7 rows examined: BM25(text) in each of 16 channels
5. 2.75 s, of which Reef 2.48 s in 45 requests: Ask: Who knows about the turbidity head? (`agent-expert`)
   - `shoal-messages-2026`, 141 ms, 586 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2025`, 140 ms, 628 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2024`, 138 ms, 639 rows examined: BM25(text) in each of 16 channels
6. 2.16 s, of which Reef 1.81 s in 4 requests: Search for "weaselmxzjbglq" (`private-post`)
   - `shoal-messages-2026`, 1.83 s, 65327 rows examined: order by ts desc, filters channel_id In [30 values], text Fuzzy [1 value]
   - `shoal-messages-2024`, 9 ms, 0 rows examined: BM25(text), filters channel_id In [30 values]
   - `shoal-messages-2025`, 6 ms, 0 rows examined: BM25(text), filters channel_id In [30 values]
7. 2.16 s, of which Reef 1.71 s in 12 requests: Search for "gateway customer photos today" (`hard-common-words`)
   - `shoal-messages-2025`, 367 ms, 4842 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2024`, 330 ms, 4829 rows examined: BM25(text) in each of 16 channels
   - `shoal-messages-2026`, 301 ms, 4621 rows examined: BM25(text) in each of 16 channels
8. 2.00 s, of which Reef 1.65 s in 4 requests: Search for "zxqvbn" (`hard-nonsense`)
   - `shoal-messages-2026`, 1.69 s, 65330 rows examined: order by ts desc, filters channel_id In [34 values], text Fuzzy [1 value]
   - `shoal-messages-2025`, 8 ms, 0 rows examined: BM25(text), filters channel_id In [34 values]
   - `shoal-messages-2024`, 8 ms, 0 rows examined: BM25(text), filters channel_id In [34 values]
9. 1.95 s, of which Reef 1.68 s in 10 requests: Quick search for "barome" (`hard-prefix`)
   - `shoal-messages-2026`, 1.52 s, 65327 rows examined: order by ts desc, filters channel_id In [34 values], text Fuzzy [1 value]
   - `shoal-messages-2024`, 45 ms, 300 rows examined: ANN(text), filters channel_id In [34 values], id In [300 values]
   - `shoal-messages-2026`, 38 ms, 300 rows examined: ANN(text), filters channel_id In [34 values], id In [300 values]
10. 1.47 s, of which Reef 1.35 s in 9 requests: Channel: compensation (`private-index`)
   - `shoal-messages-2025`, 421 ms, 67764 rows examined: count by channel_id, filters channel_id In [33 values]
   - `shoal-messages-2026`, 392 ms, 65327 rows examined: count by channel_id, filters channel_id In [33 values]
   - `shoal-messages-2024`, 377 ms, 66939 rows examined: count by channel_id, filters channel_id In [33 values]

### Wrong

- `search-paraphrase`, Describe a problem in other words. Asked: "phones do not ring during an alarm". Expected: The report about silent phones is among the first five.
  - The report is not on the first page, expected within the first 5
- `search-semantic`, Search by meaning without a shared word. Asked: "condensation on optics in winter". Expected: The message about misted camera glass is among the first ten.
  - No message about the misted cameras is among the first ten
- `agent-between-dates`, What happened between two dates. Asked: "What happened with the gateway radio between 2024-01-01 and 2024-12-31?". Expected: The first decision only, nothing from later years.
  - The answer does not contain "2.4 GHz mesh"
- `hard-long-paste`, Paste 1,000 characters of a document. Asked: "The middle of the field safety handbook". Expected: The handbook is the first document.
  - The handbook is number 4, expected within the first 1

### Every scenario

| Scenario | Asked | Result | Longest wait | Reef | Answered by |
| --- | --- | --- | --- | --- | --- |
| `browse-channel` | #field-ops | to be re-measured |  |  |  |
| `browse-jump` | manuf | correct | 1.11 s | 824 ms |  |
| `post-and-search` | A message with a new word | to be re-measured | 353 ms | 13 ms |  |
| `post-and-ask` | Where is the new crate stored? | to be re-measured | 117 ms | 26 ms | scripted agent, no model |
| `search-ticket` | Ticket and a number that occurs once | correct | 1.17 s | 786 ms |  |
| `search-error` | gateway timeout | correct | 936 ms | 590 ms |  |
| `search-product` | Shoreline 4 launch | correct | 862 ms | 523 ms |  |
| `search-paraphrase` | phones do not ring during an alarm | wrong | 1.14 s | 779 ms |  |
| `search-semantic` | condensation on optics in winter | wrong | 3.22 s | 3.14 s |  |
| `search-counts` | Saltmere | correct | 480 ms | 137 ms |  |
| `search-newest` | otter | correct | 516 ms | 154 ms |  |
| `search-oldest` | otter | correct | 504 ms | 148 ms |  |
| `search-deep` | photos, ten more pages | correct | 651 ms | 294 ms |  |
| `filter-stacked` | photos in one channel, by one person, in 2025 | correct | 632 ms | 271 ms |  |
| `filter-kind` | Kind: Decision, Year: 2026 | correct | 1.03 s | 962 ms |  |
| `filter-range` | barometer, 15 November 2024 to 15 February 2025 | correct | 523 ms | 165 ms |  |
| `filter-everything` | A person's decisions in one channel and year, oldest first | correct | 1.25 s | 1.17 s |  |
| `filter-two-channels` | barometer in #research and #hardware | correct | 497 ms | 162 ms |  |
| `filter-empty-range` | gateway in 2020 | to be re-measured | 485 ms | 148 ms |  |
| `thread-context` | upland units dying after ten weeks | to be re-measured | 649 ms | 333 ms |  |
| `thread-reply` | signing certificate for push messages | to be re-measured | 1.23 s | 879 ms |  |
| `thread-around` | An old message, then back to today | to be re-measured | 2.91 s | 2.50 s |  |
| `thread-open` | calibration, status Open | correct | 566 ms | 516 ms |  |
| `document-passage` | sleep mode microamps battery terminals | to be re-measured | 328 ms | 37 ms |  |
| `document-title` | Field safety handbook | correct | 383 ms | 77 ms |  |
| `document-long` | postmortem ingestion backlog | correct | 335 ms | 37 ms |  |
| `citation-passage` | At what flow speed must field crews stay out of the water? | to be re-measured | 258 ms | 187 ms | scripted agent, no model |
| `citation-message` | Why did we switch the gateway radio? | to be re-measured | 71 ms | 20 ms | scripted agent, no model |
| `memory-reason` | gateway radio | correct | 298 ms | 17 ms |  |
| `memory-superseded` | raw reading retention | to be re-measured | 303 ms | 19 ms |  |
| `memory-problems` | Problems, #firmware, Resolved | correct | 57 ms | 24 ms |  |
| `memory-questions` | Questions, Open | correct | 48 ms | 21 ms |  |
| `memory-owner` | Owner: the person with the most records | correct | 57 ms | 11 ms |  |
| `agent-reason` | Why did we change the river probe sampling interval? | to be re-measured | 80 ms | 29 ms | scripted agent, no model |
| `agent-then-and-now` | What is the public API rate limit, and what was it before? | to be re-measured | 64 ms | 21 ms | scripted agent, no model |
| `agent-problem` | What stops the camera lenses from fogging up? | to be re-measured | 129 ms | 72 ms | scripted agent, no model |
| `agent-cross-channel` | What caused the Greywater valley outage and how was it repaired? | to be re-measured | 110 ms | 54 ms | scripted agent, no model |
| `agent-owner` | Who should I ask about the bootloader? | to be re-measured | 72 ms | 28 ms | scripted agent, no model |
| `agent-expert` | Who knows about the turbidity head? | to be re-measured | 2.75 s | 2.48 s | scripted agent, no model |
| `agent-history` | Show me the history of the probe housing | to be re-measured | 62 ms | 22 ms | scripted agent, no model |
| `agent-between-dates` | What happened with the gateway radio between 2024-01-01 and 2024-12-31? | wrong | 213 ms | 158 ms | scripted agent, no model |
| `agent-per-month` | How many messages about Saltmere per month in 2025? | to be re-measured | 60 ms | 17 ms | scripted agent, no model |
| `agent-per-channel` | How many messages about gateways per channel? | to be re-measured | 129 ms | 77 ms | scripted agent, no model |
| `agent-count-person` | How many messages has Priya Marrowby written in 2025? | to be re-measured | 104 ms | 51 ms | scripted agent, no model |
| `agent-two-questions` | Who owns the ingestion pipeline, and what cleared the ingestion backlog? | to be re-measured | 212 ms | 124 ms | scripted agent, no model |
| `agent-follow-up` | What is the minimum password length for staff accounts? And why was it changed? | to be re-measured | 229 ms | 159 ms | scripted agent, no model |
| `agent-open-questions` | Which questions are still open? | to be re-measured | 62 ms | 3 ms | scripted agent, no model |
| `agent-in-channel` | What was decided here recently? (in #hardware) | to be re-measured | 51 ms | 2 ms | scripted agent, no model |
| `private-member` | What is the top of the senior engineer salary band? | to be re-measured | 68 ms | 29 ms | scripted agent, no model |
| `private-outsider` | What is the top of the senior engineer salary band? | to be re-measured | 726 ms | 630 ms | scripted agent, no model |
| `private-search` | senior engineer band 118,400 in messages, threads, memory and documents | to be re-measured | 1.05 s | 696 ms |  |
| `private-autocomplete` | comp | to be re-measured | 278 ms | 14 ms |  |
| `private-count` | How many messages were posted in #compensation in 2025? | to be re-measured | 53 ms | 0 ms | scripted agent, no model |
| `private-link` | The address of the private channel | to be re-measured |  |  |  |
| `private-post` | Post in #compensation, then search as somebody else | to be re-measured | 2.16 s | 1.81 s |  |
| `private-index` | Filter by #compensation, then open the index page as somebody else | to be re-measured | 1.47 s | 1.35 s |  |
| `hard-common-words` | gateway customer photos today | correct | 2.16 s | 1.71 s |  |
| `hard-exact-total` | photos | correct | 3.79 s | 3.71 s |  |
| `hard-question-words` | Who should I ask about the bootloader? | correct | 360 ms | 20 ms |  |
| `hard-long-paste` | The middle of the field safety handbook | wrong | 1.25 s | 906 ms |  |
| `hard-too-long` | 1,400 characters | correct | 290 ms | 0 ms |  |
| `hard-quotes` | "green pins again" (harbour)! AND [connector] /pins/ -- %_* | correct | 1.45 s | 1.08 s |  |
| `hard-typo` | calibraton rigg | correct | 2.83 s | 2.42 s |  |
| `hard-prefix` | barome | correct | 1.95 s | 1.68 s |  |
| `hard-japanese` | 水位センサー | correct | 316 ms | 11 ms |  |
| `hard-emoji` | 🦦 | correct | 333 ms | 10 ms |  |
| `hard-accents` | Koln visit, posted as Köln | correct | 315 ms | 10 ms |  |
| `hard-only-punctuation` | ??? !!! | to be re-measured | 331 ms | 7 ms |  |
| `hard-nonsense` | zxqvbn | to be re-measured | 2.00 s | 1.65 s |  |
| `hard-unknown-fact` | What is the wifi password of the Lisbon office? | to be re-measured | 928 ms | 765 ms | scripted agent, no model |
| `hard-false-premise` | Which rocket engine did we certify for the Mars mission? | to be re-measured | 846 ms | 699 ms | scripted agent, no model |
| `hard-long-question` | Forty words around one simple question | to be re-measured | 119 ms | 48 ms | scripted agent, no model |
| `index-status` | The index page | to be re-measured | 162 ms | 0 ms |  |

Scores of live runs that are listed below were counted by the earlier checks and are withdrawn. How many are correct is to be re-measured.

## How stable live mode is

A chat model does not answer the same way twice, so the live suite ran seven times to the end with 20,000 messages. Each run asks 25 questions. `nvidia/nemotron-3-ultra-550b-a55b:free` wrote every answer and no model request failed. The app was changed between some runs after reading wrong answers to these same questions, so any score is optimistic.

| Run | Correct | Agent answers, p50 / p95 | Wrong besides the two that need neural embeddings |
| --- | --- | --- | --- |
| 1, before the changes | to be re-measured | 7.2 s / 22.7 s | `agent-history`, `agent-between-dates`, `agent-open-questions`, `agent-per-month` (the check was too strict) |
| 2 | to be re-measured | 6.9 s / 14.7 s | |
| 3, same version as 2 | to be re-measured | 7.0 s / 24.8 s | `agent-expert`, `agent-between-dates` |
| 4 | to be re-measured | 6.6 s / 21.8 s | |
| 5, same version as 4 | to be re-measured | 6.5 s / 18.1 s | |
| 6, final agent | to be re-measured | 6.6 s / 18.0 s | |
| 7, same agent, the film and the table above | to be re-measured | 5.5 s / 19.4 s | `agent-between-dates` |

In run 7 the answer on screen does say "2.4 GHz mesh", but the check did not find these letters, probably because the model wrote a narrow space. The check now accepts such spaces.

One more run was stopped from outside after 70 scenarios and is not counted. Live mode was not measured with 200,000 messages.
