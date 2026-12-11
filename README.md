# Experiments

## [WAG Coding Workspace](wag-coding-workspace/)

A web workspace for exploring a TypeScript project, asking a coding agent for edits, and reviewing changes before applying them. Agent access uses short-lived, scoped Workload Authorization Grants (WAG). It runs as a scripted demo or connects to free OpenRouter models for live responses. See the [deployment instructions](wag-coding-workspace/#publish-on-cloudflare-free) to share it.

![The home page with an introduction to Workload Authorization Grants and the first walkthrough step](docs/screenshots/coding-agent-home.png)

![A proposed TypeScript test open in the change review panel](wag-coding-workspace/apps/web/public/guide/review-a-change.png)

## [Freehand Playground](freehand-playground/)

Run Microsoft’s Freehand harness against a small Python project. Watch its Bash commands and test output, then inspect the final files and diff.

![Freehand Playground landing page and getting-started guide](docs/screenshots/freehand-home.png)

![A completed Freehand run showing its code diff](docs/screenshots/freehand-run.png)

## [Instant Translate](instant-translate/)

A Chrome extension that translates pages instantly, with Chrome's free on-device translator or with Claude for context-aware wording. It starts with the part on screen and streams each paragraph in as it's ready. Menus, dialogs and tooltips are translated as they appear, and links and formatting keep working.

![A German test page translated into English, including a menu that opened after translation](docs/screenshots/instant-translate-page.png)

![The toolbar popup with the page translated and automatic translation on for the site](docs/screenshots/instant-translate-popup.png)

