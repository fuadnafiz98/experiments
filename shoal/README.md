# Shoal

Shoal is a team chat with channels, threads, direct messages and shared documents. You can search years of conversation, browse the decisions and problems found in it, and ask an agent that answers with sources. It is built to exercise [Reef](../reef/), a self-hosted search engine with a turbopuffer-compatible API: every search, filter count and agent answer goes through the official turbopuffer TypeScript SDK pointed at Reef.

The company, its people and all messages are generated. Nothing in the data is real.

[Watch the video](demo/shoal-setup-and-walkthrough.mp4) (8 min 3 s): first what is new, then both programs are installed, filled, used and tested, see [Video](#video).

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

Choose any name on the sign-in page. Everybody in the generated company has the passphrase `shoal-sample`. The sign-in page shows it until somebody gets their own.

Things to try:

- Open a thread, post a message, then search for a word from it. It is found right away.
- Open the question mark in the search box. `"pressure sensor" in:support after:2025`, `calib*`, `from:me`, `has:document` and names such as `ABC-1234` all work. A minus leaves something out: `pump -valve`, `-"alert page"`, `-report.pdf`. A name with one wrong letter after `from:` or `in:` stands for the person or channel it resembles, and the page says so. Sort by decisions first, show one result per thread, or export the results.
- Edit, pin or react to a message, mark a thread as resolved, or move it to another channel. The search follows at once.
- As an administrator, open "Channels and data" to archive or delete, and "Index" to look after Reef.
- Search for `gateway firmware`, switch between the kinds of match and choose a channel. The panel on the right lists each request to Reef with its time.
- Ask the agent "What is the public API rate limit, and why did it change?", open its steps and follow a source.
- Sign in as Quill Coppergate and ask "What is the top of the senior engineer salary band?". Then sign out and ask the same as someone else. The answer is in a private channel.

| Command | What it does |
| --- | --- |
| `npm run reef` | Starts Reef from `../reef` with the settings in `apps/web/.env.local`. `SHOAL_REEF_DIR` names another folder, see [Another Reef](#another-reef) |
| `npm run setup` | Generates the app database and rebuilds the index |
| `npm run generate -- --scale full` | Writes 200,000 messages instead of 20,000. Run `npm run index -- --rebuild` afterwards |
| `npm run passphrases -- <handle>` | Gives a person a new random passphrase and prints it once. `-- --everyone` does it for all, `-- --sample` gives `shoal-sample` to those without one |
| `npm run index` | Continues an unfinished index run. `-- --rebuild` starts over, and search is incomplete until it ends. `-- --without-downtime` fills copies and switches to them at the end. Stop the web app first, or use the button on the Index page |
| `npm run dev`, `npm run build`, `npm start` | The web app |
| `npm test`, `npm run typecheck` | Unit tests and types. Some tests start a Reef of their own, and are skipped without Reef and its Python environment (`SHOAL_REEF_DIR` names another Reef, `REEF_PYTHON` another Python). `SHOAL_REQUIRE_REEF=1` makes them fail instead, for continuous integration |
| `npm run eval` | Asks 142 questions with known answers and writes [eval/RESULTS.md](eval/RESULTS.md) |
| `npm run eval -- --live` | Asks chat models a sample of 40 questions and writes [eval/RESULTS-live.md](eval/RESULTS-live.md). About 130 model requests |
| `npm run eval:paraphrases` | Searches for 60 things by their gist and for 103 questions with typing errors, and times searches. `npm run eval:compare` writes [eval/RESULTS-neural.md](eval/RESULTS-neural.md) from its results |
| `npm run eval:closeness`, `npm run eval:help` | The first sets up to which distance a text counts as close, with one half of the descriptions. The second compares search with and without help on the other half. Both need a neural model |
| `npm run embedding-relay` | Connects Reef to an embedding provider, see [Semantic search](#semantic-search) |
| `npm run e2e` | Browser checks against the running app and Reef. It posts messages. Start the app with `SHOAL_MODE=demo`, since four checks expect the words of the scripted agent. Needs a global Playwright; `SHOAL_URL` sets the address. `node apps/web/scripts/e2e-search.mjs` checks the search page in more depth |
| `npm run e2e:writes` | Browser checks of edits, removals and the index, after `npm run build`. It starts its own Reef and web app with a temporary company |
| `npm run findings` | Repeats the slow Reef requests of [REEF-FINDINGS.md](REEF-FINDINGS.md) |
| `npm run demo` | Plays 73 scenarios in a browser against the running app, checks them and writes [demo/RESULTS.md](demo/RESULTS.md). `-- --record` also films them. It posts messages, so use a fresh index |
| `npm run demo -- --suite realistic` | Plays 54 journeys of people who are vague, misspell or remember wrongly, and writes [demo/RESULTS-realistic.md](demo/RESULTS-realistic.md). Needs a neural model |
| `npx tsx --tsconfig demo/film2/tsconfig.json scripts/film2-record.mts --film setup` | Records the [video](#video) again, after `npm run build`. `--film walkthrough` plays one scene for each feature, and `--film journeys` plays people who search. Both write to `data/film2`, and `--speed 1` makes them play in real time. The head of the script lists the options. Needs a global Playwright and ffmpeg |

## Run it with models

Two parts use models, and each works without the other. Both are configured in `apps/web/.env.local`, see [Settings](#settings).

**Agent.** Set `OPENROUTER_API_KEY` and restart the web app. A chat model then chooses the tools and writes the answers. It also classifies new messages and summarizes their threads. `SHOAL_CHAT_MODELS` lists the models to try, in order. Without it Shoal uses five free ones. When a model is rate limited, fails or sends nothing, the next one takes over, and the answer names the model that wrote it. If none answers, the agent says why. `SHOAL_DEMO_FALLBACK=1` lets the scripted agent answer then, marked as such. `SHOAL_MODE=demo` turns models off again.

Behind an HTTPS proxy start the web app and the scripts with `NODE_USE_ENV_PROXY=1`.

**Embeddings.** They make search understand other words. See the next section.

### What is sent to the providers

With models, text leaves your machine. Two providers can be involved, and each sees different things:

- **The chat model** gets each question to the agent with the messages, records and documents that the agent reads for it, each new message with its thread, and each uncertain search with the names and topics of channels.
- **The embedding model** gets the text of everything that is indexed, every new message and every search.

Private channels and direct messages are left out of all this by default. The consequences:

- The agent answers from public channels only, also for members of a private channel, and says so. In a private channel it cannot be asked.
- Search finds private messages by their words, but not by their meaning.
- What somebody types into the search or asks the agent is always sent, whatever it is about.

`SHOAL_PRIVATE_TEXT_TO_PROVIDERS=1` allows it. **The text of private channels and direct messages is then sent to the configured chat and embedding providers.** Rebuild the index after changing this with a neural model, `npm run index -- --rebuild`, because the vectors of private text are missing or no longer wanted. What a provider has already received cannot be taken back.

In demo mode without `REEF_EMBED_URL` nothing is sent anywhere.

## Settings

Copy [.env.example](.env.example) to `apps/web/.env.local`. The web app, the scripts and `npm run reef` all read that one file. The example holds what you need for the demo; add a line for any other setting. Variables marked "shell" are set in the shell instead.

| Variable | Default | Meaning |
| --- | --- | --- |
| `REEF_URL` | `http://127.0.0.1:8787` | Address of Reef. `npm run reef` starts it there |
| `REEF_API_KEY` | `local-development-key` in the example | Key of Reef. `npm run reef` starts it with this key. Any value works for local use |
| `REEF_PYTHON` | `.venv/bin/python` in Reef's folder, then `python3` | Python with Reef's requirements installed |
| `SHOAL_REEF_DIR` | `../reef` | Folder of the Reef that scripts and tests start, see [Another Reef](#another-reef) |
| `SHOAL_REEF_FEATURES` | unset | `released` treats any Reef like the released one. Otherwise Shoal asks Reef what it can do |
| `REEF_EXTENSIONS` | `max-distance,strict-filters`; `max-distance` in production | Extensions that `npm run reef` turns on in a newer Reef, separated by commas |
| `SHOAL_REQUIRE_REEF` (shell) | unset | `1` makes tests that need a Reef fail without one instead of being skipped: `SHOAL_REQUIRE_REEF=1 npm test` |
| `SHOAL_DB`, `REEF_DB` | `data/shoal.db`, `data/reef.sqlite3` | Database files |
| `SHOAL_FAN_OUT` | `3` | How many year namespaces a search asks at the same time |
| `SHOAL_BACKUPS` | `backups` beside the app database | Folder for backups from the Index page |
| `SHOAL_SESSION_SECRET` | a random one, kept in `session-secret` beside the app database | Key that signs sessions, at least 32 characters |
| `SHOAL_PRIVATE_TEXT_TO_PROVIDERS` | unset | `1` sends private text to the providers, see [What is sent to the providers](#what-is-sent-to-the-providers) |
| `REEF_KEYS_FILE`, `SHOAL_PRIVATE_KEY_NAME` | unset | Key file outside the repository, read by Reef, and the name of the key in it, see [Encrypt private channels](#encrypt-private-channels) |
| `OPENROUTER_API_KEY` | unset | Key for the chat models. Without it Shoal runs in demo mode: a scripted agent and no model calls |
| `SHOAL_CHAT_MODELS` | five free models, listed in `apps/web/lib/model.ts` | OpenRouter models that support tool calling, separated by commas. The first is used, the others take over when it is busy or broken. Free models have a daily limit |
| `SHOAL_CHAT_URL` | unset: OpenRouter | Address of another OpenAI-compatible chat server, up to `/v1`, such as Ollama or `llama-server`. Needs `SHOAL_CHAT_MODELS`, and turns on the live agent without `OPENROUTER_API_KEY` |
| `SHOAL_RERANK_MODEL` | `local/lexical-v1` | Model that compares the best 50 results once more when a search asks for it. Another one must be known to Reef, through `REEF_RERANK_URL` and `REEF_RERANK_MODEL` in the same file, and reads no private text unless `SHOAL_PRIVATE_TEXT_TO_PROVIDERS` allows it |
| `SHOAL_CHAT_KEY` | unset | Key for the server at `SHOAL_CHAT_URL`. The OpenRouter key is never sent there |
| `SHOAL_ANSWER_SECONDS` | `120` | The longest an answer may take |
| `SHOAL_DEMO_FALLBACK` | unset | `1` lets the scripted agent answer when no model does. Such answers say so |
| `SHOAL_MODE` | unset | `demo` turns model calls off even with a key |
| `NODE_USE_ENV_PROXY` (shell) | unset | `1` makes Node.js use `HTTPS_PROXY`: `NODE_USE_ENV_PROXY=1 npm run dev` |
| `REEF_EMBED_URL`, `REEF_EMBED_MODEL`, `REEF_EMBED_DIMS` | unset: `local/hash-v1`, which counts words | Embedding endpoint, model and dimensions, see [Semantic search](#semantic-search) |
| `REEF_EMBED_TOKEN` | the value of `OPENROUTER_API_KEY` | Key that `npm run reef` uses for the embedding endpoint |
| `EMBED_RELAY_PORT` (shell) | `8788` | Port of the embedding relay |
| `EMBED_RELAY_UPSTREAM` (shell) | OpenRouter | Endpoint that the relay asks |
| `EMBED_RELAY_CACHE` (shell) | `5000` | Vectors that the relay remembers; `0` turns this off |
| `EMBED_RELAY_PART` (shell) | `64` | Texts per request to the provider |
| `EMBED_RELAY_ATTEMPTS` (shell) | `4` | How often the relay tries a request |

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

This sends the text of every message, thread, record and document in public channels to the provider, and later every search and every new message there. Private channels need [a setting](#what-is-sent-to-the-providers). The key also turns on the live agent. `SHOAL_MODE=demo` keeps the agent scripted.

**The relay** is a small server between Reef and the provider. Reef can also ask the provider itself (`REEF_EMBED_URL=https://openrouter.ai/api/v1/embeddings`), but then a failed request repeats a whole write. The relay goes through an HTTPS proxy, repeats only the part that failed, and remembers 5,000 vectors. Half of the generated messages are copies of others, and a search over three years asks for the same text three times. `curl http://127.0.0.1:8788` shows how much was asked and used. If the provider or the relay is down, search goes on with words alone and says so.

**What it changes.** Measured on 20,000 messages with the relay, hybrid search:

| | Word count | Neural |
| --- | --- | --- |
| 60 things described without one of their words, the thing or its conversation among the first five | 4 (7%) | 51 (85%) |
| 103 questions with two typing errors, source or its thread among the first five messages | 44 (43%) | 78 (76%) |
| The same questions without errors | 70 (68%) | 88 (85%) |
| Hybrid message search across three years, p50 / p95 | 211 / 307 ms | 810 / 986 ms |

About 340 ms of the 810 are the wait for the embedding model. Posting a message waits for it too: 316 ms (p50 of 20) until it can be found. A search with the same text is faster, because the relay still has the vector. [eval/RESULTS-neural.md](eval/RESULTS-neural.md) has every scope and mode, and what is still missed. The ranking was adjusted while looking at these searches, so the hybrid numbers are optimistic, and the 60 descriptions also set the limits for "close".

### Models on your own machine

Nothing leaves your machine when both models run on it. Start [llama.cpp](https://github.com/ggml-org/llama.cpp) servers for embeddings (see [Automatic embeddings and reranking](../reef/README.md#automatic-embeddings-and-reranking)) and for chat. The chat model has to support tool calls:

```sh
llama-server -m qwen3.5-4b.gguf --alias qwen3.5-4b --jinja --reasoning-budget 0 -c 16384 -np 1 --port 8093
```

`--reasoning-budget 0` turns off the long reasoning before each answer. Then put this into `apps/web/.env.local`, start Reef without the relay, and rebuild the index:

```sh
REEF_EMBED_URL=http://127.0.0.1:8091/v1/embeddings
REEF_EMBED_MODEL=qwen3-embedding-0.6b
REEF_EMBED_DIMS=1024
REEF_EMBED_MAX_INPUTS=32
REEF_EMBED_TIMEOUT_SECONDS=60
REEF_EMBED_MODELS='{"qwen3-embedding-0.6b":{"default_dims":1024,"default_dtype":"f32","dtypes":["f16","f32"],"max_input_bytes":8192,"query_template":{"prefix":"Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:"}}}'
SHOAL_CHAT_URL=http://127.0.0.1:8093/v1
SHOAL_CHAT_MODELS=qwen3.5-4b
```

A chat model that sends nothing for 40 seconds counts as failed. A prompt of the agent has up to 6,000 tokens, so the server has to read at least 150 tokens a second, which processors alone did not reach here (75).

Measured on 2026-12-28 on a laptop with an 8 GB GPU that other programs used too, with `Qwen3-Embedding-0.6B` and `qwen3.5:4b`, both with their layers on the processors, while the GPU helped to read long prompts:

| Hybrid search, thing or its conversation among the first five | `text-embedding-3-small` | `Qwen3-Embedding-0.6B` |
| --- | --- | --- |
| 60 things described without one of their words | 51 (85%) | 42 (70%) |
| 103 questions with two typing errors | 78 (76%) | 71 (69%) |

The ranking and the limits for "close" were set with the paid model, which favours it. Indexing 24,729 documents took 8 minutes.

Reranking the best 50 results with `Qwen3-Reranker-0.6B` (`SHOAL_RERANK_MODEL`) on the same index, measured on 2026-12-29:

| Hybrid search, thing or its conversation | Not reranked | Reranked |
| --- | --- | --- |
| 60 things described without one of their words: first | 25 | 33 |
| Among the first five | 42 | 42 |
| 103 questions with two typing errors: first | 47 | 62 |
| Among the first five | 71 | 82 |
| Median time of a search | 56 ms | 476 ms |

The agent on `qwen3.5:4b`, with all layers on the GPU, answered all 166 questions of the evaluation on 2026-12-29. By its strict rules 139 answers (84%) are correct, and 130 of 135 cite their source. No private fact reached somebody outside its channel. Of the 27 wrong ones, 15 say that they found nothing, which is right, but then describe unrelated results, which the rules refuse. An answer took 2.2 seconds at the median and 6.9 seconds at the 95th percentile, and its first word 1.2 seconds. For this run private text was allowed to go to the local models, with `SHOAL_PRIVATE_TEXT_TO_PROVIDERS=1`. Without it a member of a private channel gets no answer about it from the agent, which the evaluation counts as wrong. Details are in `eval/RESULTS-all-local.md`.

`llama-server` keeps up to 8 GB of earlier prompts in memory. In a container with less, start it with `--cache-ram 1024`, or it is stopped in the middle of an answer.

## When you are not sure what you are looking for

With a neural model Shoal helps when the words do not match, or when filters may hide what you mean:

- **Maybe you mean.** Below the search box the closest records and documents appear, from every channel you can read and without your filters. A misspelled word is corrected there. The normal results are on screen before.
- **Also searched for.** With a chat model, your text is also put into two to four concrete searches once you stop typing. The page shows them, and you can continue with one.
- **Superseded.** A decision that was replaced later is marked in the results, and the help shows the current one first.
- **Nothing close found.** The search page and the quick search say so when the results are only the nearest there are. With a neural model the distance decides. Without one the words do: if no result on the first page has more than a third of your main words, or not more than half and nobody ever used the others, the page says so. When nothing speaks for any of the 50 best results, the list is empty and has a button for the nearest results. The memory page does the same. The notice warns too often rather than too rarely: of 103 questions with a known source it speaks up for 19 among messages, and for 4 of those the source is among the first ten.
- **Ask the agent** hands the same text to the agent, from the search page, the quick search and the memory page. The agent searches by meaning before it answers, says what it took you to mean, corrects a wrong person, date or reason with its source, and asks back only when several different things fit equally well.

Without a chat model the scripted agent does the same with vectors and rules. It cannot take a rambling question apart.

54 journeys play this in a browser. Hardly a word that people type in them occurs in what they look for. Three numbers are kept apart: what the first typed text finds by search alone, then with the help, then with the agent. In 45 of the journeys people look for one thing.

How often the thing itself is found is not known in any of the three ways. The stored runs show a weaker number: hybrid search alone has the thing or another message of its conversation among the first five for 29 of 45 (30 before the changes to the app), and with words only for 5 (6 before). Earlier scores for whole journeys are withdrawn, because they counted a journey as correct whichever way led there. An earlier comparison of search with and without help is withdrawn too: it compared five results with ten, and used the same descriptions that had set the limits for "close". Those descriptions are now split in two halves, recorded in [eval/paraphrase-split.json](eval/paraphrase-split.json).

The app was improved after reading failures of the 54, and the history of the repository cannot show that the journeys were written before that. Any score on them is optimistic. Direct results take 0.9 s (p50). Help is complete after 1.6 s without a chat model and 5.3 s with `google/gemini-3.1-flash-lite`, an agent answer after 1.1 s and 2.1 s (p95 7.9 s). A run with this model costs 0.04 to 0.05 USD. [demo/RESULTS-realistic.md](demo/RESULTS-realistic.md) has every journey.

## Video

[demo/shoal-setup-and-walkthrough.mp4](demo/shoal-setup-and-walkthrough.mp4) has six chapters, the newest things first:

1. **New: Shoal on models of your own.** The embedding model on the Index page, a reranking model that moves the right message to the first place, and the agent with a local chat model.
2. **New in Reef: before and now.** The version of commit 6b3ad2e and the current one get the same requests: a text too long for the embedding model, a query without `rank_by`, Dutch word forms and parts of Chinese words, recall on any vector column, and phrases in 40,000 documents.
3. **Build and set up.** A real terminal: installing Reef and Shoal, starting Reef, `npm run setup`, `npm run build` and `npm start`.
4. **What Reef holds.** Namespaces, document counts, the schema of the messages, and the check of every index.
5. **Using Shoal.** People ask in vague and misspelt words, filter, open messages, a thread, a decision and a document, and ask the agent. A private channel stays hidden from somebody outside it. The strip above the app shows the time and the requests to Reef for each answer.
6. **How it is tested.** Tests that run to their end, and two cards with measured numbers and where they come from.

The numbers on the last card were measured apart from the film and are kept in `demo/film2/measured.json`. The 6,067 requests of `npm run verify:scope` are compared against a stand-in for Reef, not against Reef itself.

In chapters 1, 2 and 5 every model runs on the machine that made the film: `qwen3.5-4b` answers for the agent, the vectors come from `Qwen3-Embedding-0.6B`, and `Qwen3-Reranker-0.6B` orders results again. The questions were chosen for the film, so they do not measure how often a search succeeds. Chapters 3, 4 and 6 are in stand-in mode, where no model is asked and the vectors count words. The terminal scenes leave out long waits, and the times on screen are the real ones.

One command records it again. It copies the repository, runs the commands of chapters 2, 3, 4 and 6 in a real shell, and then films the app. It needs the history of this repository for chapter 2, `jq`, `curl` 8, ffmpeg, a font with Chinese characters, free ports 3000, 8787, 8790 and 8791, and models at the addresses in `demo/film2/setup-session.ts`:

```sh
npx tsx --tsconfig demo/film2/tsconfig.json scripts/film2-record.mts --film setup
```

The terminal session is kept in `data/film2/session.json` and used again until you delete it. For chapters 1 and 5, set the variables of [Semantic search](#semantic-search), `SHOAL_CHAT_URL` and `SHOAL_RERANK_MODEL`. Without them the agent is scripted, the vectors count words, chapter 1 is left out, and the cards say so.

## Another Reef

`SHOAL_REEF_DIR` is the folder of the Reef that every script and test starts, `../reef` if it is not set. Shoal works with the released Reef and with newer ones. It asks once what Reef can do, and again after the connection broke:

- A Reef that counts, sorts and marks words from its index (it has `reef_query_plans_total` in `/metrics`) gets fewer and shorter requests: one list per word with the permission filter instead of one per channel, counts and lists by time from Reef instead of from all matches, and one result per thread with `limit.per`.
- A Reef that finds similar words and patterns in its index is asked for the spelling of a word in every year, and not only in the newest one. Searches for ticket numbers, file names and `calib*ed` are faster there without any setting.
- With `REEF_EXTENSIONS=max-distance` Reef leaves out results that are too far away by itself. `npm run reef` turns this on, and `strict-filters` too unless `NODE_ENV=production`, so that a misspelled attribute is an error during development. A Reef without these extensions ignores the setting.
- `SHOAL_REEF_FEATURES=released` makes Shoal treat any Reef like the released one.

Administrators see the path that a newer Reef took next to each request, and the whole plan with "Explain a search". The Index page shows rows that are not in the index yet, and the recall that Reef samples from real searches if you turned that on. Signing in or opening the search asks Reef to load the index.

**What it changes.** The released Reef and a later one (commit 37b8b9d), each with the same company, one after the other on four cores that other programs used too. Times are for a whole search in ms, p50 / p95. "Together" is eight people who search without a pause for 40 seconds while two others post a message each second.

| 200,000 messages | Alone, released | Alone, newer | Together, released | Together, newer | Requests per search |
| --- | --- | --- | --- | --- | --- |
| One word | 4,226 / 5,854 | 86 / 872 | 5,738 / 6,070 | 662 / 1,291 | 14.7, newer 5.7 |
| Hybrid, demo vectors | 5,364 / 7,073 | 378 / 1,865 | 7,436 / 12,104 | 1,391 / 2,491 | 17.8, newer 8.8 |
| Channels, kinds and dates chosen | 3,321 / 5,352 | 374 / 1,089 | 10,426 / 13,685 | 2,990 / 4,703 | 14.7, newer 8.7 |
| One result per thread | 4,015 / 5,079 | 51 / 502 | 5,625 / 7,283 | 715 / 1,603 | 14.7, newer 5.7 |
| Newest first | 2,733 / 4,047 | 111 / 316 | 5,927 / 7,167 | 1,751 / 3,892 | 14, newer 7.1 |
| Count by author | 489 / 834 | 35 / 92 | 5,676 / 6,366 | 799 / 1,197 | 12, newer 3 |
| Posting a message | | | 25 / 71 | 40 / 79 | |
| Searches per second | | | 1.4 | 5.7 | |

| 20,000 messages | Alone, released | Alone, newer | Together, released | Together, newer | Requests per search |
| --- | --- | --- | --- | --- | --- |
| One word | 366 / 479 | 41 / 90 | 298 / 430 | 324 / 464 | 5.7, newer 5.7 |
| Hybrid, demo vectors | 496 / 724 | 136 / 299 | 669 / 933 | 598 / 1,001 | 9, newer 9 |
| Channels, kinds and dates chosen | 227 / 544 | 237 / 324 | 1,265 / 1,679 | 1,310 / 1,828 | 8.6, newer 8.6 |
| One result per thread | 388 / 471 | 41 / 86 | 271 / 445 | 289 / 551 | 5.7, newer 5.7 |
| Newest first | 263 / 418 | 57 / 87 | 277 / 420 | 982 / 1,520 | 4.9, newer 7.1 |
| Count by author | 23 / 55 | 20 / 33 | 306 / 483 | 277 / 484 | 3, newer 3 |
| Posting a message | | | 30 / 58 | 35 / 83 | |
| Searches per second | | | 15.5 | 12.5 | |

- With 20,000 messages and many people the newer Reef is no gain, and lists by time are slower: Shoal asks Reef for their counts, where it used to count a short list of matches itself. With 200,000 messages that is what makes them fast.
- The gain alone with 20,000 messages comes mostly from marking the words. Shoal lets Reef do that only while at most two searches run, so it is gone when eight people search.
- Load average before, between and after: 3.1, 4.3 and 5.3 (released) and 5.6, 5.5 and 6.0 (newer) with 20,000 messages, 6.5, 2.7 and 3.2 and 5.9, 6.3 and 6.0 with 200,000. The newer one had the busier machine, and two runs of the same thing differed by up to a quarter.
- One run each, 40 searches of a kind alone, 20 with 200,000 messages, so p95 is the second slowest or the slowest. Eight or ten different texts repeat, which helps the caches of both. A search still sends one request per year and step.
- The times are without the web server and the browser. Demo vectors say nothing about a neural model, where the provider takes most of the time.

`node --import tsx scripts/compare-reefs.ts --folder <empty folder> --other <folder of the other Reef>` repeats it with the company in `SHOAL_DB`. The larger one needs 6 GB of disk.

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
| Channel | Upserts with embeddings generated by Reef. A posted message is written while you wait. Edits are written on the condition that Reef has no newer version. Reactions, pins, "resolved" and moved threads patch single attributes, so nothing is embedded again |
| Search | BM25 with stemming, vector search from text, `In` and date range filters, grouped counts, ordering by time, rank fusion, boosts, one result per thread, highlights, phrase, prefix, regex and glob filters, reranking |
| Memory | The same over records, with filters for kind, status, owner and date. The agent writes proposed records to a branch of the namespace, and accepting one copies it to the memory |
| Channels and data | Patch by filter for a new channel name, delete by filter for removals |
| Agent | Ten tools, one of which searches records, documents and messages by meaning at once. Those that search or count use the same requests |
| Index | Namespace list with prefix and pages, metadata, schema changes, `explain_query`, recall, cache warming, and a rebuild in branches, or in encrypted copies (`copy_from_namespace`) when a key was added. The time of recent requests |

[ARCHITECTURE.md](ARCHITECTURE.md) describes the parts, ranking and API.

## Look after messages and the index

**Changing messages.** Authors edit and delete their messages. If somebody changed a message after you opened the editor, your text is not saved: you see the new version and decide. The same holds for replacing a decision.

**Saved, indexing.** A post is stored in SQLite first and then written to Reef. If Reef is busy or away, everybody can read the message, it is marked "Saved, indexing", and the write is repeated until it lands, also after a restart. Shoal waits as long as Reef's answer asks for.

**Channels and data** is a page for administrators. Every removal first counts what would go, and is recorded with the person, the time and the numbers, never with texts:

- Rename a channel, or archive it. An archived channel can still be read, but takes no posts. It is out of the search, the counts and the agent's answers as soon as the request returns, also while Reef still removes its rows. Restoring indexes it again.
- Delete a channel, or what one person wrote in the channels that the administrator can read. People can delete all of their own messages from the menu with their name, wherever those are. Documents they shared stay.
- Keep messages of a channel for a number of days only. A thread goes as a whole, once its last reply is old enough. The rule is applied at the start and every six hours while the app runs.

Files that somebody exported from the search and backups made earlier keep what was removed later. Delete them separately.

**Moving a thread.** Whoever started a public thread, or an administrator, can move it. Into a private channel only an administrator can move it if somebody who wrote in it is not a member there, because that person could no longer read their own words. The move is recorded.

**Index** shows the state of Reef and has buttons to load the index into memory (which also happens at the start), measure recall, back up and rebuild. A rebuild writes to copies while people go on searching the old index, then switches over. Rows whose text did not change keep their vectors. It took about two minutes for 24,000 rows on a busy machine. "Attributes" shows what Reef can do with each attribute and changes it for all namespaces of a kind. What Shoal's own searches need cannot be switched off. Recall is measured with the channels of the administrator, and not in encrypted namespaces, where Reef always does a full scan. "Explain a search" runs a pasted search as you and shows its requests and Reef's plan.

A backup copies both databases to `data/backups`, or to `SHOAL_BACKUPS`. It works only where Reef runs from its database file on the same machine. The folder is readable by its owner only.

With a Reef that has the commands, there are two more buttons:

- **Back up what is new** stores only what changed since the last time, in `incremental`, and keeps the last 48. It is made of chunks, so a single file cannot be copied back. To restore, stop both programs, run `python -m reef.chunkstore restore <manifest> --output <new file>` in Reef's folder with a file from `incremental/manifests`, point `REEF_DB` to the new file, and copy the app database of the same time from `incremental/app`.
- **Export** writes each namespace to a file of rows with vectors. Encrypted namespaces are left out, because the file would hold their texts in the clear. `python -m reef.export load <name> --input <file>` loads such a file into another Reef.

### After an update

Older databases get the new columns by themselves. The index needs `npm run index -- --rebuild` once, because its schema has new attributes.

### Encrypt private channels

Private channels and direct messages can live in namespaces that Reef encrypts with your own key:

1. Make a key file outside the repository, readable only by you. It is a JSON object with the name of each key and 32 random bytes in base64:
   `(umask 077; node -e 'console.log(JSON.stringify({ "private-channels": require("node:crypto").randomBytes(32).toString("base64") }))' > ~/shoal-keys.json)`
2. Set `REEF_KEYS_FILE` to its absolute path and `SHOAL_PRIVATE_KEY_NAME=private-channels` in `apps/web/.env.local`.
3. Restart Reef and Shoal, then rebuild the index. Reef can only encrypt a namespace when it creates it, so the setting has no effect on what is there. The rebuild copies the rows into the encrypted namespaces with their vectors, so nothing is embedded again.

What this costs and what it does not hide:

- Reef builds no index for encrypted namespaces, neither for words nor vectors nor filters. Every search reads all their rows. That is fine for a few hundred private messages a year and slow for many thousands.
- Reef scores each namespace by itself, so the places of open and encrypted messages cannot be compared. For people who read both, Shoal computes the scores itself. The order is then the same as without encryption.
- Namespace names, row ids, the schema and sizes stay readable in Reef's database.
- `data/shoal.db` holds the same messages and is not encrypted by Shoal. Use an encrypted disk for it. That is also true for its backups.
- Old copies of Reef's database from before the change still hold the rows in the clear.
- Without the key file Reef cannot read these rows. The index can be rebuilt from the app database.

## Permissions

**Who is asking.** People sign in with a passphrase, of which SQLite keeps a salted hash. The session is a signed cookie that scripts of the page cannot read. It lasts seven days, until sign-out, or until the passphrase changes. The API takes the person from this cookie and from nothing else, and answers 401 without it. After five wrong passphrases a person has to wait five minutes.

**What they may see.** [`scoped.ts`](apps/web/lib/scoped.ts) is the only path from a query to what a person sees, and checks twice. (The index maintenance in `rebuild.ts` and `index-admin.ts` asks Reef directly, for ids, text hashes, query plans and a recall figure.) It adds `channel_id In <channels this person can read>` as a required condition, without archived channels, and leaves out rows whose removal or move Reef has not carried out yet. Then it compares everything that comes back with SQLite: rows of other channels and removed messages are dropped, and so are counts that are not from a readable channel. Texts, names and words for spelling corrections come from SQLite and never from the index. A wrong answer from Reef therefore shows nothing of a private channel. Tests play such an answer. The order of results, their scores and the notice about weak results count only texts that the person can read, and the same question gives the same response whether private channels hold more messages or not. A test compares both byte for byte, without the times.

**Formal model.** [`proofs/Scope.lean`](proofs/README.md) has 48 theorems about these rules, and `npm run verify:scope` checks them and compares the model with `scoped.ts`. It needs Lean 4.8.0 on the path (or `LEAN`) and is not part of `npm test`. The models are proven in Lean or checked exhaustively within stated bounds by the TLA+ model checker TLC, and the code is checked against the models on generated traces. This is not a machine-checked proof of the Python or TypeScript source.

**Administrators** see two more pages, the index and channels and data. They cannot read private channels they are not a member of, and cannot rename, archive or delete those. What a person wrote in such channels stays when an administrator removes their messages. The page always says that there may be some. Recent requests are their own.

To use Shoal with a real team:

1. Fill the app database with your people and channels. There is no page for this, and `npm run generate` replaces the database.
2. Run `npm run passphrases -- --everyone` and hand the passphrases out. The sample passphrase is public, and it keeps working for everybody who was not given a new one, also when the sign-in page no longer shows it.
3. Put an HTTPS proxy in front that sets `X-Forwarded-Proto`, and `X-Forwarded-Host` if it changes the host. The app listens on 127.0.0.1 only, and the cookie is then sent over HTTPS only.
4. Keep Reef and the `data` folder private. Whoever reaches Reef with its key reads everything. The folder holds the key that signs sessions, unless `SHOAL_SESSION_SECRET` is set.

## Evaluation

The generator plants facts and writes down the questions they answer. These are the results of demo mode with 20,001 messages:

| Measured | Result |
| --- | --- |
| Private facts that showed up for one person outside the channel | 0 of 13. A sample, not a proof |
| Source or its thread among the first five, message search, hybrid / text / semantic | 68% / 65% / 45% of 103 questions |
| Source or its thread among the first five, memory search, hybrid / text / semantic | 94% / 94% / 89% of 103 questions |
| One Reef request, p50 / p95 | 12 ms / 34 ms |
| Hybrid message search across three years, p50 / p95 | 215 ms / 333 ms |
| Indexing | 23,982 documents in 15 to 19 seconds |
| Reef database | 268 MB, for an app database of 7 MB |

An earlier score of the scripted agent is withdrawn: a value counted as given when it was part of another number or named beside the replaced one, and somebody outside a private channel could get unrelated content instead of "not found". The agent was adjusted while looking at these same questions, so any score is optimistic. There is no held-out set. An answer now also has to cite the very source, as in the scenarios below. The scores for answers are taken out of the files in `eval/`, their times and ranks hold. In this data the local embeddings add little: plain text match does as well as hybrid. Neural embeddings add a lot, see [Semantic search](#semantic-search). [eval/RESULTS.md](eval/RESULTS.md) has every category, mode and latency, and the answers that were wrong by the earlier checks already.

A chat model answered three samples of 40 questions on free OpenRouter models and local embeddings. There is no score by the stricter checks. The prompt and the grading were corrected after the first sample, and the samples overlap. In the last one an answer took 5.9 s (p50) or 15.9 s (p95), nearly all of it spent waiting for the model. [eval/RESULTS-live.md](eval/RESULTS-live.md) has the last sample.

**In the interface.** The scenario suite plays 73 journeys in a browser and checks each against the app database: search, filters, threads, documents, citations, memory, the agent, permissions and hard cases.

| | Live mode, 20,000 messages | Demo mode, 20,000 | Demo mode, 200,000 |
| --- | --- | --- | --- |
| 33 scenarios whose checks have not changed since, correct | 31 | 31 | 30 |
| Agent answer, p50 / p95 | 5.5 s / 19.4 s | 72 ms / 270 ms | 110 ms / 928 ms |
| Search, filter or list, p50 / p95 | 250 ms / 712 ms | 202 ms / 594 ms | 361 ms / 2.2 s |
| Post and index a message, p50 / p95 | 62 ms / 83 ms | 49 ms / 78 ms | 37 ms / 81 ms |

In live mode nearly all of the wait is the model, Reef takes 40 ms of the median answer. Two scenarios fail in all three runs because they ask for a paraphrase, which local embeddings cannot match. The app was improved after reading failures of these same scenarios, so the scores are optimistic. An answer of the agent now has to cite the very message or document that holds each fact, and saying that nothing was found needs a statement without any content or citation. A page has to contain whole words instead of parts of them. [demo/RESULTS.md](demo/RESULTS.md) has every scenario and run.

## Limits

- Shoal is for one team. There is no page to add people, change a passphrase or add channels, no single sign-on and no second factor.
- The sign-in page lists the names of all people to anybody who can open it. Somebody who knows a name can lock that person out of signing in for five minutes at a time. Attempts are counted in memory, so a restart forgets them.
- The time a search takes depends a little on private messages too, because Reef reads them before it drops them. Shoal shows how many rows Reef read to administrators only.
- Neural embeddings were measured with one model and 20,000 messages only. The free embedding models on OpenRouter did not answer on 2026-12-22 and 2026-12-23.
- Search results mark a decision that was replaced, but the older one can still stand first.
- Sorting by date uses the matched words only, also with neural embeddings. A vague description needs the order "Most relevant".
- With models, a posted message is searchable at once, but a decision without a marker such as "Decision:" reaches the memory a few seconds later, after the model has read it.
- There are no unread marks or live updates from other people. Changes of others appear after a reload.
- The queue of writes belongs to one process, so run one web app per app database, and no `npm run index` beside it.
- Two channels can have the same name if an administrator picks the name of a private channel that they cannot see. Shoal does not refuse it, because that would tell them that the channel exists. `in:` then finds both for whoever can read both.
- A message that is sent twice, for example again after a lost connection, is two messages.
- Excluding a word without searching for another, such as `-pump` alone, reads every text: one to two seconds for a year of 7,000 messages.
- Another precision of the vectors takes effect with the next rebuild, because Reef cannot change it in a namespace.
- Only Chromium was tested.
- With 200,000 messages and the released Reef a hybrid search took 0.9 s (p50) or 1.4 s (p95) before the last changes to the search. Years with more than 10,000 readable messages still need one query per channel (finding 2 below). [eval/RESULTS-full.md](eval/RESULTS-full.md) has the times. The Reef database is then 2.6 GB.
- With the released Reef, eight people who search at the same moment while two post wait 0.9 to 1.2 s (p50) and 1.4 to 2.0 s (p95) with 20,000 messages, at a load average of 1.4 to 5 on four cores, and 1.3 to 1.4 s and 2.1 to 2.3 s at 7. Alone a search takes 0.5 to 0.6 s. Reef answers one query at a time well and several badly, so more people wait longer.
- Without a neural model Shoal compares words. It marks results that share only ordinary words with a search, but about a quarter of the searches for things that never happened still find something that looks related, and the scripted agent does not understand other words for the same thing: it says "not found" for some questions that have an answer.

## Reef findings

[REEF-FINDINGS.md](REEF-FINDINGS.md) lists 52 problems that Shoal ran into with the released Reef, with requests and times for 20,000 and 200,000 messages, and says which of them a newer Reef solves. The five that matter most:

1. Requests that overlap slow each other down. Four people together get less than a thirtieth of what one person gets, and Reef keeps working for clients that have left.
2. A permission filter turns text search into a full scan once a query matches many rows: 1.1 s instead of 10 ms, and 10.5 s instead of 33 ms on the large set.
3. A second filter turns off the fast path of a single one.
4. Counting or sorting the messages that contain a word reads every text.
5. One request cannot return results and their counts.

A newer Reef solves the second to the fourth, and [Another Reef](#another-reef) has the times. The first one is smaller there and still counts.

Shoal works around them: it sends one query at a time and one word per query, cancels requests nobody waits for, drops question words, counts the matches itself where Reef cannot do it from its index, and computes the BM25 scores itself, because those of Reef count texts that the person cannot read (finding 51). With its own embedding model, which counts words, Reef orders the best 400 text matches a second time and merges that order with the one by words, which Shoal sends along, with reciprocal rank fusion (`rerank_by: ["RRF"]` with weights, 1 for words and 0.05 for vectors). This finds nothing that the words did not find. Next to a neural model, which does add results by meaning, Shoal merges the lists itself, because the weight of a text match then depends on how much of the query it covers. Results were correct in all 223 comparisons with SQL and with Reef's own scans.

## Design system

The web app uses [Nafiz Design System](https://github.com/fuadnafiz98/nafiz-design-system). Its `@workspace/ui` package is copied unchanged into `packages/ui` from [revision `49ba808`](https://github.com/fuadnafiz98/nafiz-design-system/tree/49ba8081eb9b03226da79e345ae1c7d0775fc54f/packages/ui).

It has no Markdown renderer, date range field, channel or lock icon, or style for highlighted search words. Shoal uses its own small text renderer built from system components, two date inputs, a `#` character, and a `mark` with the system's muted warning color.
