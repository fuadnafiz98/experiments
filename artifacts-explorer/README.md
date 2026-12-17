# Artifacts Explorer

Browse [Cloudflare Artifacts](https://developers.cloudflare.com/artifacts/) repositories with the [`@cloudflare/artifacts`](https://www.npmjs.com/package/@cloudflare/artifacts) SDK and the Kumo Artifacts block. The app is a React and TypeScript single-page app built with Vite, served by a Cloudflare Worker. The Worker proxies Artifacts behind a read-only `authorize` policy.

A second page, [Memory Garden](#memory-garden) at `/garden`, uses Artifacts for writing: agent memory that is versioned, reviewable and repairable. It runs only against the local Artifacts simulator.

![The agent-run-review repository comparing agent/backoff with main, next to the Branches panel](../docs/screenshots/artifacts-explorer-compare.png)

## What Artifacts is

Artifacts is a versioned file system that speaks Git. A Worker creates, forks, imports and reads repositories through a binding. Any Git client can clone them over HTTPS with a short-lived, repo-scoped token. Cloudflare built it for agents: one repository per agent session or sandbox, or thousands of forks of one starting point. It went from private beta (April 2026) to general availability on 10 December 2026, including on the Workers Free plan. The SDK and the Kumo block shipped on 17 December 2026.

The SDK adds:

- A Worker proxy, `createArtifactsHandler`, with a rule for each route and method.
- React hooks.
- Loaders for the Kumo block.
- Commit and branch diffs.
- An in-memory mock transport.

Sources: [launch post](https://blog.cloudflare.com/artifacts-git-for-agents-beta/), [GA post](https://blog.cloudflare.com/scaling-artifacts-to-40-million-repos/), [SDK guide](https://developers.cloudflare.com/artifacts/guides/artifacts-sdk/), and the SDK's own `llms.txt` and `docs/`.

## What the demo shows

| Part | Shows |
| --- | --- |
| Repository browser | The Kumo Artifacts block: files, Markdown, CSV, JSON and SVG previews, branch and tag switching, history, commit diffs and Compare. It reads through a typed loader adapter (`apps/web/src/lib/loaders.ts`). |
| Branches | Every branch against the default branch, built directly on the `useRefs` and `useCompareBranches` hooks. |
| Requests | Each call the SDK makes, its status and its timing. |
| Access | Requests the read-only policy must refuse, sent to the Worker, with the expected and actual answers. |
| Setup | How to switch from fixtures to a bound repository. |

The page has three data sources:

- **Browser fixture**: the SDK mock (`createMockArtifactsTransport`) runs in the tab. It needs no server.
- **Worker fixture**: the same mock data behind `createArtifactsHandler` at `/api/fixture/artifacts`. Choose a demo user: Maya may read `agent-checkout-app` and `agent-run-review`; Guest may read only `agent-checkout-app`. The user is a plain cookie, a stand-in for a real session that only selects fake data.
- **Bound repository**: the Worker's `ARTIFACTS` binding at `/api/artifacts`. It refuses every request until Cloudflare Access and a reader list are configured.

The fixtures include the SDK's default `acme-agents/agent-checkout-app` and an `agent-run-review` repository. That repository stores one coding-agent session: a prompt log, the code, eval results, two competing attempts on `agent/*` branches, and tags. Choose a different repository with the picker or with `#repo=<name>` in the URL. The hash follows the block, so any view can be shared as a link.

![Worker fixture signed in as Maya, with access checks answering 200 and 403 as expected](../docs/screenshots/artifacts-explorer-access.png)

## Memory Garden

Open http://localhost:5173/garden, or use the **Memory Garden** link in the Explorer header. Each user workspace has a memory repository: many small Markdown and JSON files in `facts/`, `preferences/`, `lessons/`, `project/decisions/` and `sessions/`, linked to each other. Agents change memory only through git. People review, consolidate, fork and repair it on this page.

[Watch the annotated tour](../docs/videos/memory-garden-tour.mp4): a 3-minute recording of the running app, with a caption for each step.

![Memory Garden reviewing a dream branch before it is merged](../docs/screenshots/memory-garden-dream.png)

| Tab | Shows | Artifacts and SDK features |
| --- | --- | --- |
| Workspaces (left) | Every workspace the user can read. Namespaces without a grant are named, not hidden. New workspaces come from the starter template or a GitHub template. | `useReposAcross`, `filterRepos`, `useForkRepo`, `useCreateFromTemplate` |
| Timeline | One commit per agent session. Scrub or play through them; each step shows the session log, the diff and the memory tree at that commit. | `useCommits` (paged with `loadOlder`), `useCommitDiff`, `useFilePaths`, `useFile` |
| Dream | A scripted, deterministic consolidation writes `dream/<date>`: it merges duplicate facts, keeps the newest value when facts disagree, promotes repeated mistakes to `lessons/` and drops stale items. Review it, open it in the Kumo Compare view, then approve (merge) or discard. A dream that deletes facts without saying where they went is flagged. | `useRefs`, `useCompareBranches`, Kumo compare location |
| Forks | Fork a workspace, run another strategy on the fork, and compare them on a scorecard: files, duplicates removed, lessons added, diff size. | `forkRepo` with `defaultBranchOnly`, `compareCommits` in the Worker |
| Retro | Select lines in a memory file, attach them with a note, and read the prompt the next agent would get. Commit it as a correction that links back from the cited files. | `useCodeSelection`, `useAgentContextTray` |
| Health | Churn (files rewritten again and again), reverted lessons, values that flip back and forth, duplicates, contradictions, stale items, a "last changed" table per folder, and a `known-good` tag with rollback. | `getCommitDiff` over history in the Worker, `useLastChanges`, tags |
| Connections | A graph of memory documents and the links between them, and keyword search. Clicking a document opens it in the Kumo block. The Worker rebuilds the index after each write. | `listFilePaths`, `getFileText` |
| Browse | The Kumo Artifacts block on the workspace, as in the Explorer. | loader adapter |
| Activity | Every token the Worker minted (id, scope, lifetime), the git commands run with it, every push event, and every request this page made. | `createToken`, `revokeToken`, push events |
| Access | Requests the policy must refuse, sent as the current user. | `authorize` rule map |

### How agents write

The Artifacts Worker binding can create, fork, import and read repositories and mint tokens, but it has no method that writes a file or a commit. So agents write with plain git, the way the Artifacts docs describe:

1. A button posts to the Worker, for example `POST /api/garden/repos/memory-maya/checkout-app/dream`.
2. The Worker checks the demo user's grant, mints a write token for that one repository with a 300-second lifetime (`repo.createToken("write", 300)`), and logs the mint.
3. It sends the token and the repository's local remote to the agent runner (`apps/web/agent-runner/runner.ts`). The runner is a small Node server that starts with `npm run dev` on `127.0.0.1:5199`. It commits in a temporary directory and pushes with `http.extraHeader`. It refuses any remote that is not the local simulator.
4. The Worker revokes the token and logs the job. Artifacts sends a `cf.artifacts.repo.pushed` event to the `PushListener` Workflow, which records it. The page sees the event and invalidates `artifactsTags.repo(namespace, repo)`, so every view of that repository re-reads.

Tokens never reach the browser. The proxy at `/api/garden/artifacts` refuses token minting, repository deletion, imports and namespace routes for every user.

### Demo users

| User | Writes | Reads |
| --- | --- | --- |
| Maya Chen | `memory-maya/*` | — |
| Sam Okafor | `memory-sam/*` | `memory-maya/checkout-app` |
| Priya Raman | `memory-priya/*` | `memory-sam/docs-site` |

The demo sign-in is a cookie that names one of these users. It is a stand-in for real auth and only works against the simulator. The Access tab checks, among others: reading while signed out (401), reading another user's memory (403), writing to a read-only workspace (403), minting a token from the browser (403), and pushing with a token minted for a different repository (refused).

### Seed data

On first visit, **Seed demo workspaces** pushes three workspaces (`checkout-app`, `docs-site`, `data-pipeline`) with 30 agent sessions each, written by a script in `apps/web/shared/garden/seed.ts`. The sessions contain deliberate problems for the Dream, Health and Retro tabs to find: duplicate facts, a contradiction, stale items, repeated mistakes, a lesson that was added and then removed, a value that flips back and forth, and an interrupted `dream/*` branch that deletes a fact without merging it. Every workspace also has a `known-good` tag.

### Claude (optional)

The dream is scripted and needs no API key. To have Claude rewrite the wording of promoted lessons, put `ANTHROPIC_API_KEY=...` in `apps/web/.dev.vars`. Without it, the dev server prints a "missing required secrets" warning that you can ignore. This path is untested here, because this environment cannot reach the Anthropic API.

### Limits found while building

- The binding cannot write files or commits, so writes go through git.
- `@cloudflare/artifacts` 0.1 has no shallow fork. Artifacts has a REST-only shallow-fork route that neither the SDK nor the binding wraps. Forks pass `defaultBranchOnly: true`, which Artifacts accepts but does not apply yet, so every branch is copied.
- The local simulator answers a push with another repository's token with 401. The docs say production answers 403.
- The simulator has no ref-list route, so refs are read from git `info/refs`. The SDK does this on its own, and creates a 60-second read token for each such read.
- Push events work locally: Artifacts starts the Workflow for each push.

![Memory Garden health view with churn, reverted lessons and last-changed tables](../docs/screenshots/memory-garden-health.png)

## Run locally

Requires Node.js 22.23+ or 24.22+, npm, and Git 2.32+ for the local Artifacts simulator.

```sh
npm ci
npm run dev
```

Open http://localhost:5173, or http://localhost:5173/garden for Memory Garden. The Vite plugin runs the Worker in workerd. The binding uses the local Artifacts simulator (`dev: { remote: false }`), so local development never reaches your Cloudflare account. The simulator keeps data in `apps/web/.cloudflare/` and allows one running process per namespace, so stop `dev` before running `preview`. Use `npm run preview:garden` to preview the production build with Memory Garden switched on; `npm run build` and `npm run deploy` leave it off. Delete `apps/web/.cloudflare/state` to start over with an empty simulator.

## Checks

```sh
npm run typecheck      # generates binding types with `cf workers types`, then tsc
npm test               # Vitest: authorize rules, loader adapter, Access token checks, Memory Garden model, rules and runner
npm run build
npm run deploy:check   # build, then `cf deploy --dry-run` (no upload)
```

With `npm run dev` or `npm run preview` running, run the browser smoke test. It covers browsing, file previews, branch changes, history, compare, sign-in and refused requests, and every Memory Garden tab as Maya, Sam and Priya. On an empty simulator it seeds the workspaces first, which takes about 20 seconds. Set `SMOKE_URL` when the server is not on port 5173, for example `SMOKE_URL=http://localhost:4173` for `preview`.

```sh
npm run smoke
```

To record the annotated tour again, start `npm run dev` on an empty simulator (delete `apps/web/.cloudflare/state` first), then run `npm run tour:video`. It drives the app with Playwright and writes `docs/videos/memory-garden-tour.mp4` with ffmpeg.

## Use a bound repository

1. In `apps/web/cloudflare.config.ts`, set the binding's `namespace` to yours. It is `default` now, and `ARTIFACTS_NAMESPACE` must match it.
2. Put the Worker's hostname behind a Cloudflare Access application. Note the team domain and the application audience (AUD) tag.
3. Set the reader list. These are public values, read when the config is evaluated, so set them in the shell that builds:

   ```sh
   export ACCESS_TEAM_DOMAIN=acme.cloudflareaccess.com
   export ACCESS_AUD=<application audience tag>
   export ARTIFACTS_READERS="maya@acme.com=agent-checkout-app|docs,lead@acme.com=*"
   ```

4. Check, then deploy:

   ```sh
   npx cf login
   npm run deploy:check
   npm run deploy        # vite build && cf deploy
   ```

5. Open the site, choose **Bound repository** and enter a repository name.

For every request to `/api/artifacts`, the Worker:

- verifies the Access token's signature, issuer, audience and expiry;
- looks up the email in `ARTIFACTS_READERS`;
- checks the namespace and the repository.

It allows GET and HEAD reads only. Writes, token, fork, import, template and namespace routes are refused, and `filterRepos` hides repositories outside the reader's list. No credentials reach the browser: the binding stays in the Worker, and the block gets no clone or token actions. To try a deployed namespace in local development, set `dev: { remote: true }` and sign in with `cf`.

## Design system

The app shell uses [Nafiz Design System](https://github.com/fuadnafiz98/nafiz-design-system). The upstream `@workspace/ui` package is copied into `packages/ui` from [revision `49ba808`](https://github.com/fuadnafiz98/nafiz-design-system/tree/49ba8081eb9b03226da79e345ae1c7d0775fc54f/packages/ui).

The repository browser is the Kumo Artifacts block from `@cloudflare/kumo` 2.22.0, which uses Kumo components and Phosphor icons. It was copied with `npx @cloudflare/kumo add Artifacts` into `apps/web/src/components/kumo/artifacts` and is left unmodified. It is an exception to the repository's one-system rule, made because the demo is about this block.

`src/styles.css` loads the Kumo theme before the Nafiz theme. Where both define a token (radii and the type scale), Nafiz wins, and the block keeps its own `kumo-*` colors.

## Notes

- `@cloudflare/artifacts` is 0.x, so a minor release can change the API. Read `node_modules/@cloudflare/artifacts/llms.txt` before upgrading.
- `getCommit` returns no file list, so the `commit` loader returns `{ commit }`. The optional `commitDiff` and `compare` loaders supply the diffs.
- The block treats only 403 as access denied. The adapter reports a 401 as `FORBIDDEN`, so a signed-out viewer sees "Permission denied" instead of a retry prompt.
- Memory Garden is not part of a deployment: `npm run deploy` builds with `GARDEN_RUNNER_URL` empty, so every Memory Garden route answers 503. A deploy would still create the `GardenActivity` Durable Object and the `memory-garden-push-listener` Workflow, and the three `memory-*` namespace bindings.
- The client bundle is about 1.4 MB (460 kB gzipped) because the browser fixture ships the SDK mock and Effect. Shiki languages load on demand.
