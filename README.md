# Experiments

## [WAG Coding Workspace](wag-coding-workspace/)

A web workspace for exploring a TypeScript project, asking a coding agent for edits, and reviewing changes before applying them. Agent access uses short-lived, scoped Workload Authorization Grants (WAG). It runs as a scripted demo or connects to free OpenRouter models for live responses. See the [deployment instructions](wag-coding-workspace/#publish-on-cloudflare-free) to share it.

![The home page with an introduction to Workload Authorization Grants and the first walkthrough step](docs/screenshots/coding-agent-home.png)

![A proposed TypeScript test open in the change review panel](wag-coding-workspace/apps/web/public/guide/review-a-change.png)

## [Freehand Playground](freehand-playground/)

Run Microsoft’s Freehand harness against a small Python project. Watch its Bash commands and test output, then inspect the final files and diff.

![Freehand Playground landing page and getting-started guide](docs/screenshots/freehand-home.png)

![A completed Freehand run showing its code diff](docs/screenshots/freehand-run.png)

## [mcpfs Playground](mcpfs-playground/)

Mount 1,853 MCP tools from 53 sample services as one folder with OpenAI’s mcpfs. Run the same tasks through mcpfs, a tool-search gateway, and an all-tools gateway with OpenRouter, Ollama, or an offline example, and compare their token use.

![The overview compares the context each mode sends for catalogs of 1,853 to 18,530 tools](docs/screenshots/mcpfs-home.png)

![Context window meters and per-request charts: the all-tools gateway fills 90% of a 200k window on every request, while mcpfs stays under 1,000 tokens](docs/screenshots/mcpfs-playground.png)

## [Model Atlas](model-atlas/)

Follow one token through attention, then explore the architecture and exact values of local model checkpoints.

![An interactive diagram shows how attention weights combine value vectors](docs/screenshots/model-atlas-attention-mix.png)

![The matrix inspector displays an exact float and its four file bytes](docs/screenshots/model-atlas-exact-cell.png)
