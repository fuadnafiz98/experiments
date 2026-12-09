# WAG Coding Workspace

This is a TypeScript coding workspace with a Next.js App Router frontend, Vercel AI SDK streaming, and an Effect backend. It includes a starter repository, a file inspector, a change approval queue, and an authorization activity log.

## Run locally

Requires Node.js 24 and npm.

```sh
npm ci
npm run dev
```

Open http://localhost:3000 for the walkthrough or go directly to http://localhost:3000/workspace. The demo needs no provider key. In the workspace, choose **Write a test**, open **Changes**, expand the proposal, then select **Apply**. The new file appears in **Files**. **Activity** shows the grant and token events alongside file actions.

For live responses, copy `.env.example` to `apps/web/.env.local` and set `OPENROUTER_API_KEY` to your OpenRouter key. The server calls OpenRouter through its Vercel AI SDK provider. The model picker offers [OpenRouter’s free router](https://openrouter.ai/openrouter/free) and selected free models that support tool calls. Set `WORKSPACE_MODEL` to an ID from the [allowlist](apps/web/lib/free-models.ts) to change the default. The server rejects models outside that list and requests zero-priced inference. OpenRouter applies availability and rate limits to free models. Keep the key server-side. With the key unset, or with `WORKSPACE_MODE=demo`, the workspace uses scripted responses.

## Publish the demo

[Deploy the public demo on Render](https://render.com/deploy?repo=https%3A%2F%2Fgithub.com%2Ffuadnafiz98%2Fexperiments). The [root Blueprint](../render.yaml) installs locked dependencies, runs tests, builds the app, and checks `/api/health`. It runs in demo mode, so visitors can try WAG and edit review without a provider key. Share the HTTPS URL Render assigns after deployment.

Run one Node.js instance. Workspace data, authorization keys, and replay records live in memory, so a restart, redeploy, or free-plan idle shutdown resets active workspaces. Render's free plan can take time to wake up. An always-on plan avoids idle shutdowns. For another Node.js host, use `npm ci --include=dev && npm test && npm run build` and `npm start`. Next.js honors the host's `PORT`. Set `WORKSPACE_ORIGIN` to the public HTTPS URL when using a custom domain or a host other than Render.

To let visitors try the live free models, set `OPENROUTER_API_KEY` as a host secret and remove `WORKSPACE_MODE=demo`. Visitors share the OpenRouter account’s free-model rate limits.

### Cloudflare

[Cloudflare Containers](https://developers.cloudflare.com/containers/) can run a containerized Node.js build and require a Workers Paid plan. Keep session requests on one container instance because authorization keys, replay records, and workspaces are process-local. Deploying the app directly to Workers would require moving this state into a service such as [Durable Objects](https://developers.cloudflare.com/durable-objects/). You can also host the existing Node.js build and put a Cloudflare-managed domain in front of it.

## Monorepo

| Package | Responsibility |
| --- | --- |
| `apps/web` | React `useChat` client, AI SDK response stream and model tools, Next.js API routes |
| `packages/workload` | ES256 grant signing, JWT bearer exchange, replay protection, resource authorization |
| `packages/workspace` | Effect file tools, edit proposals, review, and audit events |

## Design system

The web app uses [Nafiz Design System](https://github.com/fuadnafiz98/nafiz-design-system). The upstream `@workspace/ui` package is copied into `packages/ui` from [revision `49ba808`](https://github.com/fuadnafiz98/nafiz-design-system/tree/49ba8081eb9b03226da79e345ae1c7d0775fc54f/packages/ui). The message composer uses the system’s input group and textarea. Change review uses the unified diff recipe from the system’s documentation.

## Authorization flow

The workspace server acts as both the platform issuer and the demo authorization server. The server assigns every workspace workload a random opaque subject. For a tool call, the server signs a 60-second grant with issuer, subject, both authorization server audience values, issue and expiry times, and a unique JWT ID. The authorization server pins the demo issuer's key, validates the grant, checks the requested resource and scope, and consumes the JWT ID once. It returns a 120-second resource-bound access token. File tools check the token subject, audience and scope against the current policy. The browser receives audit events and public identity details. Signing keys, grants, access tokens, and the Gateway key stay server-side.

- `GET /.well-known/openid-configuration` publishes issuer and key discovery.
- `GET /.well-known/jwks.json` publishes the grant verification key.
- `GET /.well-known/oauth-authorization-server/oauth` advertises the JWT bearer grant.
- `POST /oauth/token` accepts the RFC 7523 form parameters `grant_type`, `assertion`, `resource` and optional `scope`.

The resource is `<WORKSPACE_ORIGIN>/api/workspace`. Browser file inspection is scoped to the owner's session cookie. Agent file access uses workload authorization in-process. Model tools can list and read workspace files and queue full file replacements. The reviewer applies edits separately, with a fresh write grant and a stale-file check.

This is a private, single-process reference implementation of the [WAG draft](https://datatracker.ietf.org/doc/draft-carleton-workload-authz-grant/). Session workspaces, policies, replay records, and keys are in memory. Server restarts reset them. Chat sessions live in the current browser tab. The workspace uses an isolated virtual file map and has no terminal, remote repository integration, or external MCP connector. Production deployments would need durable shared state and signing keys, application authentication, and issuer trust configuration for any federated tenant.

## Verify

```sh
npm run typecheck
npm test
npm run build
```
