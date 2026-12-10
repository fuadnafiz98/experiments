# Experiments

## [WAG Coding Workspace](wag-coding-workspace/)

A web workspace for exploring a TypeScript project, asking a coding agent for edits, and reviewing changes before applying them. Agent access uses short-lived, scoped Workload Authorization Grants (WAG). It runs as a scripted demo or connects to free OpenRouter models for live responses. See the [deployment instructions](wag-coding-workspace/#publish-on-cloudflare-free) to share it.

![The home page with an introduction to Workload Authorization Grants and the first walkthrough step](docs/screenshots/coding-agent-home.png)

![A proposed TypeScript test open in the change review panel](wag-coding-workspace/apps/web/public/guide/review-a-change.png)

## [Company brain](company-brain/)

A local company brain for a fictional materials company: cognee builds a knowledge graph in LanceDB, grounded in a materials ontology, Graphiti tracks how facts change over time, and an agent on a local Ollama model answers questions using only the departments the person asking may read. The interface shows who can read what, what each answer searched, and every cognee search type.

![The company brain home page with system status and guided tours](docs/screenshots/company-brain-home.png)

![Compare access: the same question answered for a sales director and for the CFO](docs/screenshots/company-brain-compare.png)
