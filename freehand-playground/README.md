# Freehand Playground

An interactive Next.js wrapper for [Microsoft Freehand](https://github.com/microsoft/FreeHand). Pick a task, stream the Bash commands and test output, then inspect the final Python files and diff. The playground uses [Nafiz Design System](https://github.com/fuadnafiz98/nafiz-design-system).

## Run locally

From this directory, with Node.js 24 and Python 3.10+ on macOS, Linux, or WSL2:

```sh
npm ci
python3 -m venv .venv
.venv/bin/python -m pip install -r harness/requirements.txt
npm run dev
```

Open [the landing page](http://localhost:3000), then choose **Open playground → Fix the slug function → Run task**. Expect two initial test failures, followed by three passing tests. Open **Changes** for the diff or **Files** for the result. Each run starts from the original sample.

## Models and execution

Freehand 0.1.5 runs the actual agent loop and Bash commands. **Offline example** supplies scripted model responses and needs no key. Live models can choose among each task's fixed commands, and their behavior can differ from the offline example. Both providers can appear in the model picker at the same time.

### OpenRouter

Copy `.env.example` to `.env.local` and set `FREEHAND_OPENROUTER_API_KEY`, or set the variable in the server environment. Restart Next.js and choose a model under **OpenRouter**. The playground offers free models, and the key stays on the server.

### Ollama

Install [Ollama](https://ollama.com/download) on the same machine as the playground. Start it with `ollama serve` if it isn't already running and pull a tool-capable model, for example:

```sh
ollama pull llama3.2
```

Open or refresh the playground and choose the installed model under **Ollama**. No API key is needed. The playground looks for Ollama at `http://127.0.0.1:11434` by default. Set `FREEHAND_OLLAMA_URL` in `.env.local` if Ollama listens on another local port. Run the playground on your machine to use your local models.

Every run uses a temporary copy of the bundled Python project. The browser selects a fixed task and model. The adapter rejects Bash commands outside that task's allowlist and removes the workspace after the run. The sample fix applies a bundled patch replacement.

The app needs a Node.js host with Python and Bash installed because it launches Freehand as a subprocess. The Cloudflare Workers deployment for the WAG project is separate.
