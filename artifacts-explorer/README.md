# Artifacts Explorer

Browse [Cloudflare Artifacts](https://developers.cloudflare.com/artifacts/) repositories with the [`@cloudflare/artifacts`](https://www.npmjs.com/package/@cloudflare/artifacts) SDK and the Kumo Artifacts block. The app is a React and TypeScript single-page app built with Vite, served by a Cloudflare Worker. The Worker proxies Artifacts behind a read-only `authorize` policy.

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

## Run locally

Requires Node.js 22.23+ or 24.22+, npm, and Git 2.32+ for the local Artifacts simulator.

```sh
npm ci
npm run dev
```

Open http://localhost:5173. The Vite plugin runs the Worker in workerd. The binding uses the local Artifacts simulator (`dev: { remote: false }`), so local development never reaches your Cloudflare account. The simulator keeps data in `apps/web/.cloudflare/` and allows one running process per namespace, so stop `dev` before running `preview`.

## Checks

```sh
npm run typecheck      # generates binding types with `cf workers types`, then tsc
npm test               # Vitest: authorize rules, loader adapter, Access token checks
npm run build
npm run deploy:check   # build, then `cf deploy --dry-run` (no upload)
```

With `npm run dev` or `npm run preview` running, run the browser smoke test. It covers browsing, file previews, branch changes, history, compare, sign-in and refused requests. Set `SMOKE_URL` when the server is not on port 5173, for example `SMOKE_URL=http://localhost:4173` for `preview`.

```sh
npm run smoke
```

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
- The client bundle is about 1.3 MB (420 kB gzipped) because the browser fixture ships the SDK mock and Effect. Shiki languages load on demand.
