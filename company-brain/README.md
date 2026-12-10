# Company brain

A company brain that runs on your machine. Documents from a fictional materials company, Northvale Materials, are turned into a knowledge graph with [cognee](https://github.com/topoteretes/cognee), stored in [LanceDB](https://lancedb.com), put on a timeline with [Graphiti](https://github.com/getzep/graphiti), and answered by an agent on a local [Ollama](https://ollama.com) model. Every answer only uses the documents the person asking may read, and the interface shows exactly which departments were searched and which were not.

![The home page with system status, the pipeline and guided tours](../docs/screenshots/company-brain-home.png)

Demo videos recorded from the running app: [setup](docs/demo/1-setup.mp4), [permissions](docs/demo/2-permissions.mp4), [exploring the graph, timeline, search lab, ontology and uploads](docs/demo/3-explore.mp4) [the worst-case data set](docs/demo/4-worst-case.mp4) and [a full review of every page in light and dark mode](docs/demo/5-full-review.mp4). They use the offline stand-in model described under Tests, so the answer text is rough.

## What you can try

| Page | What it shows |
| --- | --- |
| Home | Model and storage status, one-click setup of the sample company, guided tours |
| Ask the brain | An agent on Ollama with three tools (knowledge graph, timeline, read document). Live steps, cited sources, departments it could not search, 1–5 ratings stored as cognee feedback, and memory consolidation with `cognee.improve` |
| Compare access | One question asked as two people side by side |
| Knowledge graph | Entities from every department you can read, and the entities shared between departments |
| Timeline | Graphiti facts with the dates they were true, including facts later documents closed |
| Search lab | Every cognee search type (graph completion, RAG, chain of thought, decomposition, temporal, Cypher, natural language to Cypher, chunks, lexical, summaries, graph report…) run with the acting person's permissions |
| Sources | Datasets, documents, where LanceDB and the graph files live, uploads of files or whole folders, and server-side folder imports for thousands of files |
| Ontology | The OWL ontology given to `cognify`, and how many extracted entities it grounded |
| Access | Who can read what and why (role or direct grant), editable role and person grants, and an audit log of every read and refusal |

Use **Acting as** at the bottom of the sidebar to switch between the ten people. Their roles come from [`corpus/access.yaml`](corpus/access.yaml).

## How it works

- **cognee** stores each department as a dataset. With `ENABLE_BACKEND_ACCESS_CONTROL=true`, cognee gives every dataset its own LanceDB database and its own Ladybug graph file, and checks a user's read permission before opening them. People, roles and grants are real cognee users, tenant roles and ACL entries.
- **Ontology**: [`ontology/materials.ttl`](ontology/materials.ttl) (45 classes, 14 relations, 49 named individuals) is passed to `cognify`, so the same supplier, alloy or customer in different departments becomes one node.
- **Graphiti** runs on embedded FalkorDB. Each document is an episode dated by the first date it mentions; each department is its own Graphiti group, filtered by the same permissions.
- **Agent**: FastAPI streams the agent's steps over server-sent events. The first step always searches the knowledge graph; the model may then search the timeline or open a document. Search results are merged passages (LanceDB) and graph context (Ladybug) from every readable department.
- **Memory**: each question and answer is saved to a cognee session; ratings are cognee feedback; *Consolidate memory* runs `cognee.improve` into the person's private memory dataset.

The corpus (29 documents in nine departments) is written so that answers need several documents: a fatigue failure traced from a customer complaint through a quality report, a supplier change, a process spec and a cost-of-quality report, an export-licence risk spanning supply chain, sales and legal, and a safety incident.

![The knowledge graph with an entity shared by five departments selected](../docs/screenshots/company-brain-graph.png)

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

## Tests

```sh
cd company-brain/backend
uv run pytest -q
```

The test runs the whole pipeline (cognee add, cognify with the ontology, LanceDB, Ladybug and permissions) against [`devtools/offline_model_server.py`](backend/devtools/offline_model_server.py), a small stand-in for the Ollama API that answers with fixed, rough text. It needs no Ollama and no network, and checks permissions and plumbing rather than answer quality. The screenshots above were taken with the same stand-in.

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
