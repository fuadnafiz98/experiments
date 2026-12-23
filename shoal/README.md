# Shoal

Shoal is a team chat with channels, threads, direct messages and shared documents. You can search years of conversation, browse the decisions and problems found in it, and ask an agent that answers with sources. It is built to exercise [Reef](../reef/), a self-hosted search engine with a turbopuffer-compatible API: every search, filter count and agent answer goes through the official turbopuffer TypeScript SDK pointed at Reef.

The company, its people and all messages are generated. Nothing in the data is real.

[Watch the walkthrough](demo/shoal-walkthrough.mp4) (under ten minutes): 73 scenarios in the running app with a free chat model, each with its question, response time, time in Reef and verdict.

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
| `npm run e2e` | Browser checks against the running app and Reef. It posts messages. Needs a global Playwright; `SHOAL_URL` sets the address |
| `npm run findings` | Repeats the slow Reef requests of [REEF-FINDINGS.md](REEF-FINDINGS.md) |
| `npm run demo` | Plays 73 scenarios in a browser against the running app, checks them and writes [demo/RESULTS.md](demo/RESULTS.md). `-- --record` also films them. It posts messages, so use a fresh index |

## Run it with models

Two parts use models, and each works without the other. Both are configured in `apps/web/.env.local`; [.env.example](.env.example) explains every setting.

**Agent.** Set `OPENROUTER_API_KEY` and restart the web app. A chat model then chooses the tools and writes the answers. It also classifies new messages and summarizes their threads. `SHOAL_CHAT_MODELS` lists the models to try, in order. Without it Shoal uses five free ones. When a model is rate limited, fails or sends nothing, the next one takes over, and the answer names the model that wrote it. If none answers, the agent says why. `SHOAL_DEMO_FALLBACK=1` lets the scripted agent answer then, marked as such. `SHOAL_MODE=demo` turns models off again.

Behind an HTTPS proxy start the web app and the scripts with `NODE_USE_ENV_PROXY=1`.

**Embeddings.** Reef creates them, so it needs the settings when it starts:

```sh
REEF_EMBED_URL=https://openrouter.ai/api/v1/embeddings
REEF_EMBED_MODEL=openai/text-embedding-3-small
REEF_EMBED_DIMS=512
REEF_EMBED_TOKEN=          # empty: npm run reef passes OPENROUTER_API_KEY
```

Restart `npm run reef` and the web app, then rebuild the index. Vectors from two models cannot be compared, so this is needed after every change of model:

```sh
npm run index -- --rebuild
```

This sends the text of every message, thread, record and document to OpenRouter. Reef connects directly and ignores proxy settings. Behind a proxy, run `npm run embedding-relay` and set `REEF_EMBED_URL=http://127.0.0.1:8788`.

Without these settings Reef uses `local/hash-v1`, which counts words. The "Semantic" match is then not a neural model and does not understand paraphrases.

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
| Agent | Nine tools. Those that search or count use the same requests |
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

The scripted agent was adjusted while looking at these same questions, so its score is optimistic. There is no held-out set. In this data the local embeddings add little: plain text match does as well as hybrid. Neural embeddings have not been evaluated. [eval/RESULTS.md](eval/RESULTS.md) has every category, mode, latency and wrong answer.

A chat model answered three samples of 40 questions on free OpenRouter models and local embeddings: 33, 40 and 40 correct. The prompt and the grading were corrected after the first sample, and the samples overlap. In the last one every answer with a source cited it, and an answer took 5.9 s (p50) or 15.9 s (p95), nearly all of it spent waiting for the model. [eval/RESULTS-live.md](eval/RESULTS-live.md) has the last sample.

**In the interface.** The scenario suite plays 73 journeys in a browser and checks each against the app database: search, filters, threads, documents, citations, memory, the agent, permissions and hard cases.

| | Live mode, 20,000 messages | Demo mode, 20,000 | Demo mode, 200,000 |
| --- | --- | --- | --- |
| Correct | 70 of 73 (67 to 71 in seven runs) | 71 of 73 | 69 of 73 |
| Agent answer, p50 / p95 | 5.5 s / 19.4 s | 72 ms / 270 ms | 110 ms / 928 ms |
| Search, filter or list, p50 / p95 | 250 ms / 712 ms | 202 ms / 594 ms | 361 ms / 2.2 s |
| Post and index a message, p50 / p95 | 62 ms / 83 ms | 49 ms / 78 ms | 37 ms / 81 ms |

In live mode nearly all of the wait is the model, Reef takes 40 ms of the median answer. Two scenarios fail everywhere because they ask for a paraphrase, which local embeddings cannot match. The app was improved after reading failures of these same scenarios, so the scores are optimistic. [demo/RESULTS.md](demo/RESULTS.md) has every scenario and run.

## Limits

- Shoal has no sign-in. The person menu sets who is looking, and the API trusts it. Do not put real data in it or expose it to a network.
- Neural embeddings were tested with a stand-in for the provider only. The free embedding models on OpenRouter did not answer on 2026-12-22 and 2026-12-23.
- With models, a posted message is searchable at once, but a decision without a marker such as "Decision:" reaches the memory a few seconds later, after the model has read it.
- If Reef is down when someone replies in a thread, the next `npm run index` adds the reply but not the updated thread. `npm run index -- --rebuild` does.
- There are no edits, deletions, reactions, unread marks or live updates from other people.
- Only Chromium was tested.
- With 200,000 messages a hybrid search takes 0.9 s (p50) or 1.4 s (p95), because finding 2 below forces one query per channel. 121 of 142 answers are correct ([eval/RESULTS-full.md](eval/RESULTS-full.md)). The Reef database is then 2.6 GB.

## Reef findings

[REEF-FINDINGS.md](REEF-FINDINGS.md) lists 28 problems that Shoal ran into, with requests and times for 20,000 and 200,000 messages. The five that matter most:

1. Requests that overlap slow each other down. Four people together get less than a thirtieth of what one person gets, and Reef keeps working for clients that have left.
2. A permission filter turns text search into a full scan once a query matches many rows: 1.1 s instead of 10 ms, and 10.5 s instead of 33 ms on the large set.
3. A second filter turns off the fast path of a single one.
4. Counting or sorting the messages that contain a word reads every text.
5. One request cannot return results and their counts.

Shoal works around them: it asks one year at a time and one channel at a time, cancels requests nobody waits for, drops question words, and counts the matches itself. Results were correct in all 223 comparisons with SQL and with Reef's own scans.

## Design system

The web app uses [Nafiz Design System](https://github.com/fuadnafiz98/nafiz-design-system). Its `@workspace/ui` package is copied unchanged into `packages/ui` from [revision `49ba808`](https://github.com/fuadnafiz98/nafiz-design-system/tree/49ba8081eb9b03226da79e345ae1c7d0775fc54f/packages/ui).

It has no Markdown renderer, date range field, channel or lock icon, or style for highlighted search words. Shoal uses its own small text renderer built from system components, two date inputs, a `#` character, and a `mark` with the system's muted warning color.
