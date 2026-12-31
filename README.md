# Experiments

## [Reef](reef/)

Self-host vector, full-text and hybrid search with a turbopuffer-compatible HTTP API. Try the official Python SDK against a persistent SQLite database or run the indexed Blowfish deployment.

![Reef returns ranked results for vector, text and hybrid search](docs/screenshots/reef.png)

## [Shoal](shoal/)

A team chat with search, a record of past decisions and an agent that answers with sources, all served by Reef through the turbopuffer SDK. It comes with a generated company and runs without an API key, or with OpenRouter models. [Watch how both are set up and used](shoal/demo/shoal-setup-and-walkthrough.mp4), see the [results](shoal/demo/RESULTS-realistic.md), or read [what it exposed in Reef](shoal/REEF-FINDINGS.md).

![Shoal search with filters, highlighted results and the requests sent to Reef](docs/screenshots/shoal-search.png)

![The Shoal agent answering a question with its steps and sources](docs/screenshots/shoal-agent.png)

## [Blood Graphics](blood-graphics/)

Thirty-five real-time scenes to tap, stir and break: a metal test lab, a wing that searches for its best shape, a finite element stress solver, a crash stop, a press that stretches sheet metal until it tears, plates that carve themselves into light parts, Al-Mg-Si alloys, bars that ring like real elements, a machine that turns a bar into a shaft, a milling machine, a turbine shaft, a glowing bay, crystals, soap films, smoke, flames, planets, galaxies and more. The simulations are written in Blood, run as WebAssembly in a worker, and are drawn with WebGL 2 shaders. [Open the site](https://viz.fuadnafiz98.com) or [explore every scene](https://viz.fuadnafiz98.com/explore).

![A loaded aluminium plate coloured by stress, highest beside its hole, with a graph against theory](docs/screenshots/blood-graphics-solver.jpg)

![An aluminium bar folding under a falling hammer, with its load curve](docs/screenshots/blood-graphics-lab.jpg)

## [Dither Garden](dither-orchid/)

Play with a blooming orchid, a fluttering butterfly and a drifting jellyfish. Adjust the dither and playback speed, save a frame or [watch the film](dither-orchid/public/garden.mp4).

![Dither Garden playground with the orchid selected](docs/screenshots/dither-orchid.png)

## [WAG Coding Workspace](wag-coding-workspace/)

A web workspace for exploring a TypeScript project, asking a coding agent for edits, and reviewing changes before applying them. Agent access uses short-lived, scoped Workload Authorization Grants (WAG). It runs as a scripted demo or connects to free OpenRouter models for live responses. See the [deployment instructions](wag-coding-workspace/#publish-on-cloudflare-free) to share it.

![The home page with an introduction to Workload Authorization Grants and the first walkthrough step](docs/screenshots/coding-agent-home.png)

![A proposed TypeScript test open in the change review panel](wag-coding-workspace/apps/web/public/guide/review-a-change.png)

## [Company brain](company-brain/)

A local company brain for a fictional materials company: cognee builds a knowledge graph in LanceDB, grounded in a materials ontology, Graphiti tracks how facts change over time, and an agent on a local Ollama model answers questions using only the departments the person asking may read. The interface shows who can read what, what each answer searched, and every cognee search type.

![The company brain home page with system status and guided tours](docs/screenshots/company-brain-home.png)

![Compare access: the same question answered for a sales director and for the CFO](docs/screenshots/company-brain-compare.png)

## [Freehand Playground](freehand-playground/)

Run Microsoft’s Freehand harness against a small Python project. Watch its Bash commands and test output, then inspect the final files and diff.

![Freehand Playground landing page and getting-started guide](docs/screenshots/freehand-home.png)

![A completed Freehand run showing its code diff](docs/screenshots/freehand-run.png)

## [Model Atlas](model-atlas/)

Explore GPT-2 or local SafeTensors matrices and flip individual bits in a temporary copy of a weight.

![Weight Studio showing a GPT-2 embedding row](docs/screenshots/model-atlas-studio.png)

![Three.js sphere of GPT-2 tensors](docs/screenshots/model-atlas-gallery.png)

![A particle wave built from GPT-2 weights](docs/screenshots/model-atlas-waves.png)

## [Page Index Playground](page-index-playground/)

Compare PageIndex with dense and hybrid RAG, inspect source citations, and run a [240-case benchmark](page-index-playground/enterprise/) across PDFs, spreadsheets, and CSVs. The original playground also supports Qdrant and Chroma.

![Page Index Playground showing the five-document benchmark and side-by-side evidence](docs/screenshots/page-index-playground.png)

![Document RAG Workbench comparing four retrievers on a six-file calculation](docs/screenshots/page-index-workbench.png)

## [Blood Sync](blood-sync/)

Try collaborative editing and a multiplayer game backed by a durable room log, then measure delivery latency with the [10,000-connection lab](blood-sync/HANDOFF.md).

![Two-pane Pixelroom journal with a synced document and connected writer](blood-sync/studio.png)
