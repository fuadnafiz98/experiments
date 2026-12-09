# Coding Agent Workspace

This is a TypeScript coding workspace with a Next.js App Router frontend, Vercel AI SDK streaming, and an Effect backend. It includes a starter repository, a file inspector, a change approval queue, and an authorization activity log.

## Run locally

Requires Node.js 24 and npm.

```sh
npm ci
npm run dev
```

Open http://localhost:3000 for the walkthrough or go directly to http://localhost:3000/workspace. The demo needs no provider key. In the workspace, choose **Write a test**, open **Changes**, expand the proposal, then select **Apply**. The new file appears in **Files**. **Activity** shows the grant and token events alongside file actions.

For live model responses, copy `.env.example` to `apps/web/.env.local` and set `AI_GATEWAY_API_KEY` to a Vercel AI Gateway key. `WORKSPACE_MODEL` chooses the Gateway model. Keep the key server-side. Set `WORKSPACE_ORIGIN` to the canonical HTTPS origin when running behind a preview or proxy.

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
