# Experiments

## [Artifacts Explorer](artifacts-explorer/)

Browse Cloudflare Artifacts Git repositories with the Artifacts SDK and the Kumo Artifacts block. Compare an agent's attempts branch by branch, and test the Worker's read-only access policy. It runs on fixtures with no account.

![Artifacts Explorer comparing two agent branches](docs/screenshots/artifacts-explorer-compare.png)

![Access checks in Worker fixture mode](docs/screenshots/artifacts-explorer-access.png)

## [Memory Garden](artifacts-explorer/#memory-garden)

Agent memory kept as git repositories in Cloudflare Artifacts, on a second page of Artifacts Explorer. Agents write through git with short-lived tokens the Worker mints. Play through sessions, review a nightly "dream" consolidation before merging it, compare forks, annotate mistakes for the next agent, and roll back to a known-good tag. It runs against the local Artifacts simulator. [Watch the annotated tour](docs/videos/memory-garden-tour.mp4) (3 minutes).

![Memory Garden reviewing a dream branch before it is merged](docs/screenshots/memory-garden-dream.png)

![Memory Garden health view](docs/screenshots/memory-garden-health.png)

## [Dither Garden](dither-orchid/)

Play with a blooming orchid, a fluttering butterfly and a drifting jellyfish. Adjust the dither and playback speed, save a frame or [watch the film](dither-orchid/public/garden.mp4).

![Dither Garden playground with the orchid selected](docs/screenshots/dither-orchid.png)

## [WAG Coding Workspace](wag-coding-workspace/)

A web workspace for exploring a TypeScript project, asking a coding agent for edits, and reviewing changes before applying them. Agent access uses short-lived, scoped Workload Authorization Grants (WAG). It runs as a scripted demo or connects to free OpenRouter models for live responses. See the [deployment instructions](wag-coding-workspace/#publish-on-cloudflare-free) to share it.

![The home page with an introduction to Workload Authorization Grants and the first walkthrough step](docs/screenshots/coding-agent-home.png)

![A proposed TypeScript test open in the change review panel](wag-coding-workspace/apps/web/public/guide/review-a-change.png)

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
