# mcpfs Playground

Try [OpenAI’s mcpfs](https://github.com/openai/mcpfs) with thousands of MCP tools. The playground mounts 53 sample services (1,853 tools) as one read-only filesystem, then runs the same tasks through mcpfs and two common MCP gateway designs so you can compare how much the model has to read. Models can come from OpenRouter, Ollama, or a built-in offline example. The web app uses [Nafiz Design System](https://github.com/fuadnafiz98/nafiz-design-system).

mcpfs itself is a developer demo and is not production ready. Mount only servers you trust.

## Run locally

mcpfs needs Linux with FUSE 3: `/dev/fuse`, `fusermount3`, and `mountpoint`. On macOS or Windows, use a Linux VM or WSL2 with FUSE. You also need Rust and Cargo, a C compiler, `pkg-config`, OpenSSL headers, Python 3.10+, `jq`, and Node.js 22.18+. On Ubuntu: `sudo apt install fuse3 pkg-config libssl-dev jq`.

From this folder:

```sh
npm run setup   # clones mcpfs at the revision in MCPFS_REVISION, builds it, and installs packages
npm run dev
```

Open [the overview](http://localhost:3000), then choose **Open playground → Mount catalog → Brief an incident → Run task**. The offline example needs no API key and takes a few seconds. Every mode should answer correctly.

The playground shows how each mode fills the model’s context:

- **Context window** puts each mode’s largest request on one shared scale. Pick a 32k, 128k, 200k, or 1M window to see which modes fit.
- **Input per request**, in each mode’s card, stacks every request from three parts: tool definitions, instructions and task, and the conversation so far. Each chart has its own scale. Hover or focus a column for exact counts and the growth since the previous request, or choose **Show as table**. A dashed line marks the window when it is near the chart’s scale.
- **Comparison** adds up the input tokens across the whole run.

Offline runs are paced at half a second per request so you can watch the context grow. The parts are estimated with the o200k_base tokenizer; on live runs the column total is the provider’s count.

**Catalog** lets you browse the mount as the mcpfs agent sees it. Open `tools/list_invoices` to read a tool’s help, or search for `oncall`.

To use the mount from a terminal instead:

```sh
npm run mount                       # stays in the foreground; Ctrl-C or fusermount3 -u .mount/mcp to stop
.mount/mcp/search --tools invoice
.mount/mcp/payments/tools/list_invoices --customer cus_0420 --status open --pretty
cat .mount/mcp/skills/payments/SKILL.md
```

## What it compares

All three modes call the same MCP servers through the mount, so only the way the model finds and calls tools changes.

| Mode | What the model gets |
| --- | --- |
| **mcpfs** | One `shell` tool, run in the mount. The model uses `search`, `ls`, `--help`, pipes, and `jq`. Commands are limited to reading the mount and running mounted tools. |
| **Gateway, tool search** | `search_tools` (keyword search, returns up to 8 full schemas) and `call_tool`. |
| **Gateway, all tools** | Every tool definition from every server in each request, named `server__tool`, as an aggregating gateway does. |

Fixed context per request, measured with `npm run context` (o200k_base tokenizer, system prompt plus tool definitions):

| Tools | Servers | mcpfs | Gateway, tool search | Gateway, all tools |
| --- | --- | --- | --- | --- |
| 1,853 | 53 | 263 | 200 | 179,253 |
| 3,706 | 106 | 263 | 200 | 366,829 |
| 5,559 | 159 | 263 | 200 | 556,258 |
| 9,265 | 265 | 263 | 200 | 936,969 |
| 18,530 | 530 | 263 | 200 | 1,882,261 |

Offline example, 1,853 tools (`npm run bench`). The scripted model gives the all-tools gateway an advantage: it calls the right tool without any discovery step.

| Task | Mode | Turns | Input tokens, whole run |
| --- | --- | --- | --- |
| Find an open invoice | mcpfs | 4 | 1,876 |
| | tool search | 4 | 4,025 |
| | all tools | 3 | 538,292 |
| Brief an incident (3 services) | mcpfs | 6 | 3,452 |
| | tool search | 6 | 9,168 |
| | all tools | 4 | 717,914 |
| Count failed deployments | mcpfs | 4 | 2,853 |
| | tool search | 3 | 3,749 |
| | all tools | 2 | 358,830 |

What this shows, and what it does not:

- **Context stays flat.** mcpfs and tool search cost a few hundred tokens up front at any catalog size. Sending every tool costs about 97 tokens per tool on every turn, and past about 2,000 tools it no longer fits a 200k context.
- **mcpfs output is shapeable.** The agent can pipe a tool’s JSON through `jq` or `grep` before reading it. Tool-search results always come back whole, with full schemas. On larger catalogs `search` lists more matching paths, so the mcpfs advantage over tool search narrows (see the 3,706-tool run below).
- **Resources and skills are files.** `cat skills/payments/SKILL.md` works with no extra protocol support in the agent.
- **Trade-offs.** mcpfs needs an agent with a shell, and Linux FUSE or a VM with virtio-fs. It has no interactive OAuth, prompts, or elicitation. Names are fixed at mount time, so new tools need a remount. Tools that share a name across servers are renamed `tools/server:name` in the merged view. One mount is limited to a 64 MiB catalog, which here is about 3,700 tools.
- **Offline numbers are estimates** from a scripted model. Use OpenRouter or Ollama to measure real models, which may take more turns or fail.

At 3,706 tools (`npm run bench -- --scale 2`): mcpfs 2,092 / 4,012 / 4,680 input tokens per task, tool search 4,025 / 8,790 / 3,809, all tools 1.1M / 1.5M / 734k.

## Models

### OpenRouter

Copy `.env.example` to `.env.local` and set `OPENROUTER_API_KEY`. Restart the app and choose a model under **OpenRouter**. The defaults are free models with tool calling; set `OPENROUTER_MODELS` to a comma-separated list to change them. Live models run one mode at a time.

Expect the all-tools gateway to fail with many providers: 1,853 tool definitions exceed most request and tool-count limits. The playground shows the provider’s error.

### Ollama

Install [Ollama](https://ollama.com/download), start it, and pull a model with tool calling, for example `ollama pull qwen3:8b`. Refresh the playground and choose the model under **Ollama**. The playground uses Ollama’s native chat API at `http://127.0.0.1:11434` (change it with `OLLAMA_URL`) and requests a 32,768-token context (`OLLAMA_NUM_CTX`). When the all-tools list is larger than that, the run shows a warning, because Ollama truncates the prompt.

### Command line

```sh
npm run bench -- --model offline
npm run bench -- --model openrouter:openrouter/free --task incident --verbose
npm run bench -- --model ollama:qwen3:8b --modes mcpfs,search --scale 2
```

The benchmark mounts the catalog if needed, prints a Markdown table, and saves JSON in `results/`.

## FastAPI deep dive

[`fastapi/`](fastapi/) tests mcpfs against real FastAPI apps over HTTP: one exposed with fastapi-mcp, one with the MCP Python SDK 2.x mounted inside FastAPI. 46 pytest checks cover discovery, argument encoding, errors, resource caching, timeouts, bearer tokens, size limits, several servers in one mount, thousands of routes and latency. [`fastapi/REPORT.md`](fastapi/REPORT.md) has the findings and numbers.

## How it is built

| Path | Purpose |
| --- | --- |
| `catalog/services.py` | 53 service definitions and the records the tasks ask about |
| `catalog/server.py` | A standard-library stdio MCP server for one service: tools, resources, and a skill |
| `catalog/mount.py` | Starts `mcpfs-fusefs` with every server. `--scale 2` adds a regional copy of each |
| `lib/agent.ts` | The agent loop and the three modes |
| `lib/models.ts` | OpenRouter (OpenAI-compatible) and Ollama (native) clients |
| `lib/shell.ts` | The mcpfs mode’s command allowlist |
| `app/` | Next.js pages and API routes |

Run `npm test` for the checks: the shell allowlist, each task in each mode, and request formats against local stand-ins for OpenRouter and Ollama.

### Notes on mcpfs 48b359f

- A server that declares the skills extension without `directoryRead` makes discovery panic (`vfs/src/mcp.rs:700`). The sample servers send `"directoryRead": false` to avoid it.
- Three regions (5,559 tools) fail with `catalog exceeds mount byte limit`. The limit is `MAX_CATALOG_BYTES` in `vfs/src/catalog_budget.rs`.
