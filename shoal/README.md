# Shoal

Shoal is a team chat with channels, threads, direct messages and shared documents. You can search years of conversation, browse the decisions and problems found in it, and ask an agent that answers with sources. It is built to exercise [Reef](../reef/), a self-hosted search engine with a turbopuffer-compatible API: every search, filter count and agent answer goes through the official turbopuffer TypeScript SDK pointed at Reef.

The company, its people and all messages are generated. Nothing in the data is real.

[Watch the walkthrough](demo/shoal-walkthrough.mp4) (under ten minutes): 73 scenarios in the running app with a free chat model, each with its question, response time, time in Reef and verdict.

[Watch people search for what they only half remember](demo/shoal-realistic.mp4) (ten minutes): 34 journeys of people who are vague, misspell or remember wrongly, with neural search and a chat model. There is [another film with the scripted agent](demo/shoal-realistic-scripted.mp4), and the [results](demo/RESULTS-realistic.md) cover both.

![Search results with filters on the left and the requests to Reef on the right](../docs/screenshots/shoal-search.png)

## Run the demo

You need Node.js 22.13 or later and Python 3.12. The demo needs no API key and makes no model calls.

```sh
# once: Reef's Python environment
cd ../reef
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cd ../shoal

npm ci
cp .env.example apps/web/.env.local
npm run reef        # keep this running, use a second terminal for the rest

npm run setup       # writes 20,000 messages and indexes them, about 20 seconds
npm run dev         # http://127.0.0.1:3000
```

Things to try:

- Open a thread, post a message, then search for a word from it. It is found right away.
- Search for `gateway firmware`, switch between the kinds of match and choose a channel. The panel on the right lists each request to Reef with its time.
- Ask the agent "What is the public API rate limit, and why did it change?", open its steps and follow a source.
- View as Quill Coppergate and ask "What is the top of the senior engineer salary band?". Then ask the same as someone else. The answer is in a private channel.

| Command | What it does |
| --- | --- |
| `npm run reef` | Starts Reef from `../reef` with the settings in `apps/web/.env.local` |
| `npm run setup` | Generates the app database and rebuilds the index |
| `npm run generate -- --scale full` | Writes 200,000 messages instead of 20,000. Run `npm run index -- --rebuild` afterwards |
| `npm run index` | Continues an unfinished index run. `-- --rebuild` starts over |
| `npm run dev`, `npm run build`, `npm start` | The web app |
| `npm test`, `npm run typecheck` | Unit tests and types, without Reef |
| `npm run eval` | Asks 142 questions with known answers and writes [eval/RESULTS.md](eval/RESULTS.md) |
| `npm run eval -- --live` | Asks chat models a sample of 40 questions and writes [eval/RESULTS-live.md](eval/RESULTS-live.md). About 130 model requests |
| `npm run eval:paraphrases` | Searches for 60 things by their gist and for 103 questions with typing errors, and times searches. `npm run eval:compare` writes [eval/RESULTS-neural.md](eval/RESULTS-neural.md) from its results |
| `npm run eval:help`, `npm run eval:closeness` | Checks whether help finds what a search of messages misses, and measures up to which distance a text counts as close. Both need a neural model |
| `npm run embedding-relay` | Connects Reef to an embedding provider, see [Semantic search](#semantic-search) |
| `npm run e2e` | Browser checks against the running app and Reef. It posts messages. Needs a global Playwright; `SHOAL_URL` sets the address |
| `npm run findings` | Repeats the slow Reef requests of [REEF-FINDINGS.md](REEF-FINDINGS.md) |
| `npm run demo` | Plays 73 scenarios in a browser against the running app, checks them and writes [demo/RESULTS.md](demo/RESULTS.md). `-- --record` also films them. It posts messages, so use a fresh index |
| `npm run demo -- --suite realistic` | Plays 54 journeys of people who are vague, misspell or remember wrongly, and writes [demo/RESULTS-realistic.md](demo/RESULTS-realistic.md). Needs a neural model |

## Run it with models

Two parts use models, and each works without the other. Both are configured in `apps/web/.env.local`; [.env.example](.env.example) explains every setting.

**Agent.** Set `OPENROUTER_API_KEY` and restart the web app. A chat model then chooses the tools and writes the answers. It also classifies new messages and summarizes their threads. `SHOAL_CHAT_MODELS` lists the models to try, in order. Without it Shoal uses five free ones. When a model is rate limited, fails or sends nothing, the next one takes over, and the answer names the model that wrote it. If none answers, the agent says why. `SHOAL_DEMO_FALLBACK=1` lets the scripted agent answer then, marked as such. `SHOAL_MODE=demo` turns models off again.

Behind an HTTPS proxy start the web app and the scripts with `NODE_USE_ENV_PROXY=1`.

**Embeddings.** They make search understand other words. See the next section.

## Semantic search

Without further settings Reef uses `local/hash-v1`, which counts words. A search for "phones do not ring during an alarm" then leaves "Crews say their phones stay silent although alerts are visible in the app" off the first page. With an embedding model from a provider it is the first result.

You need an OpenRouter key with a little credit. Indexing the 20,000 messages with `openai/text-embedding-3-small` cost 0.007 USD and took 70 seconds. A search costs about 0.0000003 USD.

1. Put this into `apps/web/.env.local`:

   ```sh
   OPENROUTER_API_KEY=        # your key
   REEF_EMBED_URL=http://127.0.0.1:8788
   REEF_EMBED_MODEL=openai/text-embedding-3-small
   REEF_EMBED_DIMS=512
   ```

2. Start the relay and Reef, each in its own terminal. Restart Reef if it was running.

   ```sh
   npm run embedding-relay
   npm run reef
   ```

3. Build the index and start the web app:

   ```sh
   npm run setup       # or npm run index -- --rebuild, to keep the messages you posted
   npm run dev
   ```

The Index page then names the model. Vectors of two models cannot be compared, so rebuild the index after every change of model.

This sends the text of every message, thread, record and document to the provider, and later every search and every new message. The key also turns on the live agent. `SHOAL_MODE=demo` keeps the agent scripted.

**The relay** is a small server between Reef and the provider. Reef can also ask the provider itself (`REEF_EMBED_URL=https://openrouter.ai/api/v1/embeddings`), but the relay goes through an HTTPS proxy, repeats requests that fail, and remembers 5,000 vectors. Half of the generated messages are copies of others, and a search over three years asks for the same text three times. `curl http://127.0.0.1:8788` shows how much was asked and used. If the provider or the relay is down, hybrid search goes on with words alone.

**What it changes.** Measured on 20,000 messages with the relay, hybrid search:

| | Word count | Neural |
| --- | --- | --- |
| 60 things described without one of their words, found among the first five | 4 (7%) | 51 (85%) |
| 103 questions with two typing errors, source among the first five messages | 44 (43%) | 78 (76%) |
| The same questions without errors | 70 (68%) | 88 (85%) |
| Answers of the scripted agent that are correct | 123 of 142 | 137 of 142 |
| Hybrid message search across three years, p50 / p95 | 211 / 307 ms | 810 / 986 ms |

About 340 ms of the 810 are the wait for the embedding model. Posting a message waits for it too: 316 ms (p50 of 20) until it can be found. A search with the same text is faster, because the relay still has the vector. [eval/RESULTS-neural.md](eval/RESULTS-neural.md) has every scope and mode, and what is still missed. The ranking was adjusted while looking at these searches, so the hybrid numbers are optimistic.

## When you are not sure what you are looking for

With a neural model Shoal helps when the words do not match, or when filters may hide what you mean:

- **Maybe you mean.** Below the search box the closest records and documents appear, from every channel you can read and without your filters. A misspelled word is corrected there. The normal results are on screen before.
- **Also searched for.** With a chat model, your text is also put into two to four concrete searches once you stop typing. The page shows them, and you can continue with one.
- **Superseded.** A decision that was replaced later is marked in the results, and the help shows the current one first.
- **Nothing close found.** The search page and the quick search say so when the results are only the nearest there are.
- **Ask the agent** hands the same text to the agent, from the search page, the quick search and the memory page. The agent searches by meaning before it answers, says what it took you to mean, corrects a wrong person, date or reason with its source, and asks back only when several different things fit equally well.

Without a chat model the scripted agent does the same with vectors and rules. It cannot take a rambling question apart.

Measured with 54 journeys that were written and frozen before the first run, on 20,000 messages. Hardly a word they type occurs in what they look for:

| | Before | Now |
| --- | --- | --- |
| All 54, scripted agent | 28 | 50 |
| All 54, paid chat model | not played | 51 |
| Sample of 11 agent questions, free chat models | 5 of 6 played | 11 of 11 |
| 60 older descriptions, among the first five messages, without and with help | 49 | 57 |

The app was improved after reading the failures of the 54, so 50 is optimistic. The 60 descriptions were not used for that. With `google/gemini-3.1-flash-lite` two runs gave 51 each, with partly different journeys wrong, for 0.04 to 0.05 USD per run. Direct results take 0.9 s (p50). Help is complete after 1.6 s without a chat model and 5.3 s with this one, an agent answer after 1.1 s and 2.1 s (p95 7.9 s). [demo/RESULTS-realistic.md](demo/RESULTS-realistic.md) has every journey.

## How Shoal uses Reef

SQLite holds the app data. Reef holds a copy for search, which can be rebuilt at any time.

| Namespace | One document per | Text |
| --- | --- | --- |
| `shoal-messages-<year>` | message | The message |
| `shoal-threads` | thread | Its summary |
| `shoal-decisions` | decision, problem, solution, question or idea | Topic and statement |
| `shoal-documents` | passage of a shared document | Title and passage |

Messages are split by year because Reef's vector search is exact up to 100,000 vectors per namespace. A date filter then also skips whole namespaces.

| Screen | Reef features |
| --- | --- |
| Channel | Upserts with embeddings generated by Reef. A posted message is written while you wait |
| Search | BM25 with stemming, vector search from text, `In` and date range filters, grouped counts, ordering by time |
| Memory | The same over records, with filters for kind, status, owner and date |
| Agent | Ten tools, one of which searches records, documents and messages by meaning at once. Those that search or count use the same requests |
| Index | Namespace list, metadata and the time of recent requests |

Permissions: [`scoped.ts`](apps/web/lib/scoped.ts) is the only path to a query. It adds `channel_id In <channels this person can read>` as a required condition. Rows are then loaded from SQLite and checked again, so a wrong answer from the index cannot reveal a private message.

[ARCHITECTURE.md](ARCHITECTURE.md) describes the parts, ranking and API.

## Evaluation

The generator plants facts and writes down the questions they answer. These are the results of demo mode with 20,001 messages:

| Measured | Result |
| --- | --- |
| Answers of the scripted agent that are correct | 123 of 142 (87%) |
| Private facts kept from people outside the channel | 13 of 13 |
| Source among the first five, message search, hybrid / text / semantic | 68% / 65% / 45% of 103 questions |
| Source among the first five, memory search, hybrid / text / semantic | 94% / 94% / 89% of 103 questions |
| One Reef request, p50 / p95 | 12 ms / 34 ms |
| Hybrid message search across three years, p50 / p95 | 215 ms / 333 ms |
| Indexing | 23,982 documents in 15 to 19 seconds |
| Reef database | 268 MB, for an app database of 7 MB |

The scripted agent was adjusted while looking at these same questions, so its score is optimistic. There is no held-out set. In this data the local embeddings add little: plain text match does as well as hybrid. Neural embeddings add a lot, see [Semantic search](#semantic-search). [eval/RESULTS.md](eval/RESULTS.md) has every category, mode, latency and wrong answer.

A chat model answered three samples of 40 questions on free OpenRouter models and local embeddings: 33, 40 and 40 correct. The prompt and the grading were corrected after the first sample, and the samples overlap. In the last one every answer with a source cited it, and an answer took 5.9 s (p50) or 15.9 s (p95), nearly all of it spent waiting for the model. [eval/RESULTS-live.md](eval/RESULTS-live.md) has the last sample.

**In the interface.** The scenario suite plays 73 journeys in a browser and checks each against the app database: search, filters, threads, documents, citations, memory, the agent, permissions and hard cases.

| | Live mode, 20,000 messages | Demo mode, 20,000 | Demo mode, 200,000 |
| --- | --- | --- | --- |
| Correct | 70 of 73 (67 to 71 in seven runs) | 71 of 73 | 69 of 73 |
| Agent answer, p50 / p95 | 5.5 s / 19.4 s | 72 ms / 270 ms | 110 ms / 928 ms |
| Search, filter or list, p50 / p95 | 250 ms / 712 ms | 202 ms / 594 ms | 361 ms / 2.2 s |
| Post and index a message, p50 / p95 | 62 ms / 83 ms | 49 ms / 78 ms | 37 ms / 81 ms |

In live mode nearly all of the wait is the model, Reef takes 40 ms of the median answer. Two scenarios fail in all three runs because they ask for a paraphrase, which local embeddings cannot match. The app was improved after reading failures of these same scenarios, so the scores are optimistic. [demo/RESULTS.md](demo/RESULTS.md) has every scenario and run.

## Limits

- Shoal has no sign-in. The person menu sets who is looking, and the API trusts it. Do not put real data in it or expose it to a network.
- Neural embeddings were measured with one model and 20,000 messages only. The free embedding models on OpenRouter did not answer on 2026-12-22 and 2026-12-23.
- Search results do not say that a decision was replaced, and the older one can stand first. The memory page and the agent do say it.
- Sorting by date uses the matched words only, also with neural embeddings. A vague description needs the order "Most relevant".
- With models, a posted message is searchable at once, but a decision without a marker such as "Decision:" reaches the memory a few seconds later, after the model has read it.
- If Reef is down when someone replies in a thread, the next `npm run index` adds the reply but not the updated thread. `npm run index -- --rebuild` does.
- There are no edits, deletions, reactions, unread marks or live updates from other people.
- Only Chromium was tested.
- With 200,000 messages a hybrid search takes 0.9 s (p50) or 1.4 s (p95), because finding 2 below forces one query per channel. 121 of 142 answers are correct ([eval/RESULTS-full.md](eval/RESULTS-full.md)). The Reef database is then 2.6 GB.

## Reef findings

[REEF-FINDINGS.md](REEF-FINDINGS.md) lists 29 problems that Shoal ran into, with requests and times for 20,000 and 200,000 messages. The five that matter most:

1. Requests that overlap slow each other down. Four people together get less than a thirtieth of what one person gets, and Reef keeps working for clients that have left.
2. A permission filter turns text search into a full scan once a query matches many rows: 1.1 s instead of 10 ms, and 10.5 s instead of 33 ms on the large set.
3. A second filter turns off the fast path of a single one.
4. Counting or sorting the messages that contain a word reads every text.
5. One request cannot return results and their counts.

Shoal works around them: it asks one year at a time and one channel at a time, cancels requests nobody waits for, drops question words, and counts the matches itself. Results were correct in all 223 comparisons with SQL and with Reef's own scans.

## Design system

The web app uses [Nafiz Design System](https://github.com/fuadnafiz98/nafiz-design-system). Its `@workspace/ui` package is copied unchanged into `packages/ui` from [revision `49ba808`](https://github.com/fuadnafiz98/nafiz-design-system/tree/49ba8081eb9b03226da79e345ae1c7d0775fc54f/packages/ui).

It has no Markdown renderer, date range field, channel or lock icon, or style for highlighted search words. Shoal uses its own small text renderer built from system components, two date inputs, a `#` character, and a `mark` with the system's muted warning color.
