# Company brain

A company brain that runs on your machine. Documents from a fictional materials company, Northvale Materials, are turned into a knowledge graph with [cognee](https://github.com/topoteretes/cognee), stored in [LanceDB](https://lancedb.com), put on a timeline with [Graphiti](https://github.com/getzep/graphiti), and answered by an agent on a local [Ollama](https://ollama.com) model. Every answer only uses the documents the person asking may read, and the interface shows exactly which departments were searched and which were not.

![The home page with system status, the pipeline and guided tours](../docs/screenshots/company-brain-home.png)

Demo videos recorded from the running app: [setup](docs/demo/1-setup.mp4), [permissions](docs/demo/2-permissions.mp4), [exploring the graph, timeline, search lab, ontology and uploads](docs/demo/3-explore.mp4), [the worst-case data set](docs/demo/4-worst-case.mp4), [a full review of every page in light and dark mode](docs/demo/5-full-review.mp4) and [Ask the experts](docs/demo/6-ask-the-experts.mp4). They use the offline stand-in model described under Tests, so the answer text is rough.

## What you can try

| Page | What it shows |
| --- | --- |
| Home | Model and storage status, one-click setup of the sample company, guided tours |
| Ask the brain | An agent on Ollama with three tools (knowledge graph, timeline, read document). Live steps, cited sources, departments it could not search, 1–5 ratings stored as cognee feedback, and memory consolidation with `cognee.improve` |
| Ask the experts | Finds the people who know, then searches what each of them knows: three company-wide indexes in parallel, fused people ranking, parallel search of each person's own index, final rerank and answer. A second tab shows every index, what is loaded, deletion of one person's data, and the scale test |
| Compare access | One question asked as two people side by side |
| Knowledge graph | Entities from every department you can read, and the entities shared between departments |
| Timeline | Graphiti facts with the dates they were true, including facts later documents closed |
| Search lab | Every cognee search type (graph completion, RAG, chain of thought, decomposition, temporal, Cypher, natural language to Cypher, chunks, lexical, summaries, graph report…) run with the acting person's permissions |
| Sources | Datasets, documents, where LanceDB and the graph files live, uploads of files or whole folders, and server-side folder imports for thousands of files |
| Ontology | The OWL ontology given to `cognify`, and how many extracted entities it grounded |
| Access | Who can read what and why (role or direct grant), editable role and person grants, and an audit log of every read and refusal |

Use **Acting as** at the bottom of the sidebar to switch between the ten people. Their roles come from [`corpus/access.yaml`](corpus/access.yaml).

For current status, known limits and next steps, see [HANDOFF.md](HANDOFF.md).

## How it works

- **cognee** stores each department as a dataset. With `ENABLE_BACKEND_ACCESS_CONTROL=true`, cognee gives every dataset its own LanceDB database and its own Ladybug graph file, and checks a user's read permission before opening them. People, roles and grants are real cognee users, tenant roles and ACL entries.
- **Ontology**: [`ontology/materials.ttl`](ontology/materials.ttl) (45 classes, 14 relations, 49 named individuals) is passed to `cognify`, so the same supplier, alloy or customer in different departments becomes one node.
- **Graphiti** runs on embedded FalkorDB. Each document is an episode dated by the first date it mentions; each department is its own Graphiti group, filtered by the same permissions.
- **Agent**: FastAPI streams the agent's steps over server-sent events. The first step always searches the knowledge graph; the model may then search the timeline or open a document. Search results are merged passages (LanceDB) and graph context (Ladybug) from every readable department.
- **Memory**: each question and answer is saved to a cognee session; ratings are cognee feedback; *Consolidate memory* runs `cognee.improve` into the person's private memory dataset.

The corpus (29 documents in nine departments) is written so that answers need several documents: a fatigue failure traced from a customer complaint through a quality report, a supplier change, a process spec and a cost-of-quality report, an export-licence risk spanning supply chain, sales and legal, and a safety incident.

![The knowledge graph with Plant Duisburg, an entity shared by every department, selected](../docs/screenshots/company-brain-graph.png)

## Run it

You need [Ollama](https://ollama.com), [uv](https://docs.astral.sh/uv/) and Node.js 22 or newer.

```sh
ollama pull llama3.1:8b
ollama pull nomic-embed-text
# A larger context window helps entity extraction. Restart Ollama with:
OLLAMA_CONTEXT_LENGTH=16384 ollama serve

cd company-brain/backend
uv sync
uv run uvicorn app.main:app --port 8000

# In a second terminal
cd company-brain
npm install
npm run dev
```

Open http://localhost:5173 and press **Load the sample company**. Extraction on an 8B model takes several minutes; the timeline adds more. For a single process, run `npm run build` once and open http://localhost:8000 instead.

Settings go in `backend/.env` (all optional):

| Variable | Default |
| --- | --- |
| `OLLAMA_URL` | `http://localhost:11434` |
| `CHAT_MODEL` | `llama3.1:8b` (any Ollama model with tool calling, such as `qwen2.5:14b`) |
| `EMBEDDING_MODEL` / `EMBEDDING_DIMENSIONS` | `nomic-embed-text:latest` / `768` |
| `BRAIN_DATA_DIR` | `backend/.brain` (LanceDB, Ladybug, SQLite, FalkorDB and uploads) |
| `BRAIN_CORPUS_DIR` / `BRAIN_ONTOLOGY_FILE` | `corpus` / `ontology/materials.ttl` |
| `SHOW_WITHHELD_SOURCES` | `true`: name departments that look relevant but the person cannot read (never their content) |
| `ALLOW_CYPHER_QUERY` | `true`: enables the Cypher search types in the search lab |

To load your own company, replace `corpus/` (one folder per dataset) and `corpus/access.yaml`, or add folders from the Sources page.

## Ask the experts

This page follows the search design Delphi describes in turbopuffer's case study: millions of tiny per-person indexes that sit idle until asked, next to a few large indexes that are always in use. Here it is built with LanceDB and Ollama only.

- **One index per person.** [`corpus/minds.yaml`](corpus/minds.yaml) lists 15 people with a bio, themes, work history and a few notes. Each person gets their own LanceDB table with their notes and every passage from a document that names them. Documents that name almost everyone (the org chart, the overview) are left out. A table is only files on disk, so an idle person costs disk space and no memory: 17–56 KB each here, about 21 KB for one with up to ten documents in the scale test. A table is opened when someone asks that person and closed again when the cache needs room.
- **Three company-wide indexes, always loaded.** *Content and themes*, *people and bios* and *work history*. A question searches all three at once. Each search runs a vector search and a keyword search inside LanceDB and fuses them by rank with its own weights: 70% keyword for people, because names match on words, and an even split for the other two. Each index ranks people by their best three passages, fetching enough rows that a passage stored once per person it names cannot crowd others out. The three lists of people are merged with reciprocal rank fusion; work history counts 70%, and a person matched on meaning alone, with no words in common with the question, counts 30%. Once a company-wide index passes 10,000 rows it also gets a vector index (IVF-PQ).
- **Fan-out and rerank.** The best-matching people's own indexes are searched at the same time with the same query vector. Searches use LanceDB's async API, so they run in parallel inside LanceDB instead of waiting on each other in Python. All passages are then reranked together by meaning, shared words and how well the person matched, and the local model answers with citations.
- **Embeddings.** Ollama embeds the question once per search, with nomic-embed-text's `search_query:` and `search_document:` prefixes. At build time each distinct passage is embedded once, even when it is stored in several people's indexes.
- **Grounded answers.** If the passages found share no topic word with the question, the model is not asked and the page says so. After the model answers, its citations are checked: numbers that point at no passage are removed, sentences without a citation are counted, and the page lists whose passages the answer actually drew on.
- **New documents without a rebuild.** Uploads and folder imports finish by updating the expert index: only added, changed or removed documents are read and embedded, and only the people they name and the content index are rewritten. Every other person's table is left as it is. The Indexes tab shows documents that are not indexed yet, with an Update button.
- **Permissions.** Every search is filtered to the departments the asking person can read, before ranking. What a person's index holds from other departments is shown as fixed totals per department, the same for every question, so the totals say nothing about which hidden passages match.
- **Deleting a person.** One action removes their own index, their notes and their profile, themes and work history rows from the company-wide indexes. It then rewrites the files and removes old table versions, so that text is gone from disk. Company documents that mention them stay in their departments and in other people's indexes. Rebuilds leave the person out until an executive restores them. Only the person or an executive can delete, and both actions are audited.

Settings: `MINDS_URI` (a folder by default; an `s3://` URI keeps the indexes on S3, MinIO or R2), `MINDS_CACHE_SIZE` (how many personal indexes stay loaded, 64 by default) and `MINDS_EMBEDDING_MODEL` (defaults to `EMBEDDING_MODEL`; Delphi uses `bge-m3`, which is on Ollama: `ollama pull bge-m3`, then rebuild the expert index). If the model changes, the page asks for a rebuild instead of searching with mismatched vectors.

**Search quality.** [`corpus/minds-eval.yaml`](corpus/minds-eval.yaml) holds 30 questions with the people who should be found, including one asked as a salesperson and one off-topic question that should get no answer. [`devtools/mind_eval.py`](backend/devtools/mind_eval.py) asks them through the running app and reports how often the right person is chosen first and among the four searched, mean reciprocal rank, how often each company-wide index finds them alone, and whether off-topic questions are declined. The Indexes tab shows the result from [`docs/minds-eval.json`](docs/minds-eval.json). With the offline stand-in model, ranking people by their best three passages and weighting the indexes raised "chosen first" from 76% to 86% and mean reciprocal rank from 0.85 to 0.91, with the right person among the four searched for every question. The stand-in's embeddings are word hashes, so these numbers measure keyword matching; run `uv run python devtools/mind_eval.py --out .brain/minds-eval.json` with Ollama models for real ones.

**Scale test.** [`devtools/mind_scale_test.py`](backend/devtools/mind_scale_test.py) builds 10,000 personal indexes with a long tail of sizes (median 4 documents, largest 4,888; 408,344 in all) next to a 200,000-row company-wide index. It uses the app's table layout and search code with 768-dimension vectors, the size nomic-embed-text produces. The vectors are random, so it measures storage and speed, not answer quality. With `--drop-caches` the operating system's file cache is emptied before every first search, so those numbers include reading from disk. Results on this container's local SSD ([`docs/minds-scale.json`](docs/minds-scale.json)):

| | Median | 95th percentile |
| --- | --- | --- |
| Company-wide index, 200,000 rows, with a department filter | 34 ms | 48 ms |
| Personal index, first search, file cache emptied | 9.6 ms | 13 ms |
| Personal index, next search | 5.3 ms | 7.4 ms |
| Eight personal indexes at once, file cache emptied | 42 ms | 60 ms |

A personal index with one document takes 12.7 KB on disk, and one with up to ten takes about 21 KB. Creating one takes 9.7 ms. The 10,000 indexes take 1.4 GB and the company-wide index 0.66 GB. Run it with `uv run python devtools/mind_scale_test.py --minds 10000 --drop-caches --out .brain/minds-scale.json`; the page reads the result from there. On object storage a first search costs a few round trips instead of a local disk read, so expect it to be slower.

## Tests

```sh
cd company-brain/backend
uv run pytest -q
```

The test runs the whole pipeline (cognee add, cognify with the ontology, LanceDB, Ladybug and permissions) against [`devtools/offline_model_server.py`](backend/devtools/offline_model_server.py), a small stand-in for the Ollama API that answers with fixed, rough text. It needs no Ollama and no network, and checks permissions and plumbing rather than answer quality. For Ask the experts it also checks the search-quality floor on the eval questions, that no person ever sees text, departments or answers from departments they cannot read (every person against a third of the eval questions), that deleting and restoring work, and that a new upload updates only the people it names. The screenshots above were taken with the same stand-in.

## Stress-test the interface

[`fixtures/worst-case`](fixtures/worst-case) is a second company built to break the layout: long and very short names, names in Polish, Vietnamese, Chinese and Arabic, an emoji, a person with no roles, one-document departments, long file names, and text that looks like HTML or Markdown. Run it in a second backend and switch to it from the interface:

```sh
cd company-brain/backend
BRAIN_DATA_DIR=.brain-worst BRAIN_CORPUS_DIR=../fixtures/worst-case uv run uvicorn app.main:app --port 8001
BRAIN_DATA_DIR=.brain-empty uv run uvicorn app.main:app --port 8002   # an empty brain
```

With `npm run dev`, a switch at the bottom right picks **Demo data**, **Worst case** or **Empty**, and the choice stays in the URL as `?data=worst`. The switch only exists in development builds. Load the worst case from its home page like the sample company.

## Design system

The interface uses the [Nafiz Design System](https://github.com/fuadnafiz98/nafiz-design-system), vendored in `packages/ui` at revision `49ba8081eb9b03226da79e345ae1c7d0775fc54f`. The interface stays monochrome and uses colour only where it carries meaning, after Vercel's Geist approach: each department has one colour used as a dot, node fill or thin accent on every page; citations, links and keyboard focus are blue; status keeps the design system's green, amber and red. These accent tokens (`info`, `dept-1` to `dept-10`) live in [`apps/web/src/styles/app.css`](apps/web/src/styles/app.css) because the design system has no categorical palette yet; they follow its naming so they can move upstream unchanged. The design system has no graph view, so the knowledge graph is a small SVG force layout in [`apps/web/src/pages/graph.tsx`](apps/web/src/pages/graph.tsx) drawn with the system's tokens.
