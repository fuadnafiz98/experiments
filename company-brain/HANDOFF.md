# Handoff

Status on 28 December 2026. [README.md](README.md) explains how the app works and every setting; this file covers where the work stands and what to do next.

## In short

The app is complete and works end to end with the sample company. It has only ever run against a stand-in for Ollama, because it was built in a container that cannot download models. Real answer quality, extraction quality and speed are unknown. **The first job is to run it with real models.**

## Built

- Cited answers from an agent that searches only the departments the acting person may read
- Compare access, knowledge graph, timeline, search lab, sources, ontology and access pages
- Ask the experts: one LanceDB table per person, three company-wide indexes, and updates without a rebuild
- A search-quality test set, a scale test and a worst-case data set for the interface
- 13 end-to-end backend tests

## Know before you build on it

- **There is no sign-in.** The backend trusts the `X-Person` request header, treats a missing header as the administrator, and does not limit who may run setup, uploads, reset or access changes. The permissions are enforced for the person named, but anyone who can reach the port can name anyone. Keep it on localhost until sign-in exists.
- **Quality numbers come from the stand-in.** Its embeddings are word hashes, so `docs/minds-eval.json` measures keyword matching. The expert-ranking weights were tuned on the same 30 questions they are scored on.
- **The full pipeline has only processed about 30 documents.** The 10,000-index scale test uses random data and covers Ask the experts storage and search, not cognee or Graphiti.
- **`MINDS_URI=s3://…` has never been run.** Index sizes show as 0 there, and the manifest stays on local disk.
- **One job runs at a time**, and the search locks live in memory. Run a single backend process.
- **Demo videos** in `docs/demo/` show stand-in answers. `6-ask-the-experts.mp4` predates restore, citation checks and the search-quality card.

## Next steps

1. Follow *Run it* in the README with `llama3.1:8b` and `nomic-embed-text`, then load the sample company. Check that extraction finishes, relation names read well (the stand-in produced ones like "boughtby") and answers cite the right documents.
2. From `backend/`, run `uv run python devtools/mind_eval.py --out .brain/minds-eval.json` against the running app. If the results drop, revisit `LEGS`, `LEG_TOP_ROWS` and `VECTOR_ONLY_WEIGHT` in `backend/app/minds.py`. `VECTOR_ONLY_WEIGHT` is 0.3 because meaning is noise in the stand-in; real embeddings probably deserve more.
3. Import a real folder of a few hundred files from the Sources page and time it before trying thousands.
4. Add sign-in before anyone else uses it.
5. Remaining suggestions from the last review: a model-based reranker, faster index builds for very large numbers of people, and a tested object-storage setup.

## Decisions waiting on the owner

- **Colours:** the blue and department colours are defined in `apps/web/src/styles/app.css` because the design system has none. Should they move into the design system repository?
- **Design system gaps:** there is no Markdown component, graph view, sideways-scroll hint for tables or blue badge variant. The app has small versions of each.
- **The other project** meant to be used for the knowledge graph was never received.

## Run without Ollama

The stand-in gives rough, fixed answers, which is enough to work on the interface and permissions.

```sh
cd company-brain/backend
uv sync
uv run python -c "import sys; sys.path.insert(0, 'devtools'); import offline_tokenizer; from pathlib import Path; offline_tokenizer.seed(Path('.brain-offline/hf').resolve())"
uv run python devtools/offline_model_server.py

# In a second terminal
cd company-brain/backend
export OLLAMA_URL=http://localhost:11435 BRAIN_DATA_DIR=.brain-offline/data
export EMBEDDING_TOKENIZER=local/offline-words HF_HOME="$PWD/.brain-offline/hf" HF_HUB_OFFLINE=1
uv run uvicorn app.main:app --port 8000
```

## Where things are

| Path | What it holds |
| --- | --- |
| `backend/app/main.py` | All HTTP routes |
| `backend/app/brain.py`, `agent.py`, `timeline.py` | cognee, the question-answering agent, Graphiti |
| `backend/app/directory.py` | People, roles and grants |
| `backend/app/minds.py` | Ask the experts |
| `apps/web/src/pages/` | One file per page |
| `corpus/` | Sample company, access rules, people profiles and test questions |

The repository's no-comments rule applies here. Put explanations in docstrings or the README.
