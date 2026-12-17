import { describe, expect, test } from "vitest";
import { createArtifactsClient } from "@cloudflare/artifacts";
import { createArtifactsHandler } from "@cloudflare/artifacts/server";
import { createMockArtifactsTransport } from "@cloudflare/artifacts/mock";
import { fixtureRepos } from "../shared/fixtures.ts";
import { parseReaders, readCheck, readOnlyRules, repoFilter, type Viewer } from "../worker/policy.ts";

const viewers: Record<string, Viewer> = {
  maya: { id: "maya", namespace: "acme-agents", repos: ["agent-checkout-app", "agent-run-review"] },
  guest: { id: "guest", namespace: "acme-agents", repos: ["agent-checkout-app"] },
  admin: { id: "admin", namespace: "acme-agents", repos: "*" },
};
const lookup = (request: Request) => viewers[request.headers.get("x-user") ?? ""] ?? null;

const handler = createArtifactsHandler({
  transport: createMockArtifactsTransport({ repos: fixtureRepos, latencyMs: 0 }),
  basePath: "/api/artifacts",
  authorize: readOnlyRules(readCheck(lookup, "Sign in")),
  filterRepos: repoFilter(lookup),
});

async function call(user: string | null, method: string, path: string, body?: unknown) {
  const headers = new Headers();
  if (user) headers.set("x-user", user);
  if (body) headers.set("content-type", "application/json");
  const response = await handler(
    new Request(`https://app.test/api/artifacts${path}`, { method, headers, body: body ? JSON.stringify(body) : undefined }),
  );
  const json = (await response.json().catch(() => null)) as { result?: unknown; errors?: Array<{ message: string }> } | null;
  return { status: response.status, json };
}

const ns = "/namespaces/acme-agents";

describe("read-only policy through createArtifactsHandler", () => {
  test("refuses a request without a session", async () => {
    expect((await call(null, "GET", `${ns}/repos`)).status).toBe(401);
    expect((await call(null, "GET", `${ns}/repos/agent-checkout-app/_sdk/refs`)).status).toBe(401);
  });

  test("lists only the repositories the viewer may read", async () => {
    const maya = await call("maya", "GET", `${ns}/repos`);
    const guest = await call("guest", "GET", `${ns}/repos`);
    const names = (value: unknown) => (value as Array<{ name: string }>).map((repo) => repo.name).sort();
    expect(maya.status).toBe(200);
    expect(names(maya.json?.result)).toEqual(["agent-checkout-app", "agent-run-review"]);
    expect(names(guest.json?.result)).toEqual(["agent-checkout-app"]);
  });

  test("allows every read the browser makes, through the SDK's proxy client", async () => {
    const client = createArtifactsClient({
      baseUrl: "https://app.test/api/artifacts",
      fetch: async (input, init) => {
        const request = new Request(input, init);
        request.headers.set("x-user", "maya");
        return handler(request);
      },
    });
    const repo = "agent-run-review";
    const refs = await client.listRefs("acme-agents", repo);
    expect(refs.defaultBranch).toBe("main");
    expect((await client.getRepo("acme-agents", repo)).name).toBe(repo);
    expect((await client.getTree("acme-agents", repo, { ref: "HEAD", path: "src" })).map((entry) => entry.name)).toEqual(["retry.ts"]);
    expect(await client.listFilePaths("acme-agents", repo, { ref: "refs/heads/agent/backoff" })).toContain("evals/results.csv");
    expect((await client.getFile("acme-agents", repo, { ref: "HEAD", path: "README.md", maxBytes: 4 * 1024 * 1024 })).file.contents).toMatch(
      /^# Agent run review/,
    );
    const log = await client.listCommits("acme-agents", repo, { limit: 2 });
    expect(log.items).toHaveLength(2);
    expect((await client.getCommit("acme-agents", repo, log.items[0]!.hash)).hash).toBe(log.items[0]!.hash);
    const raw = client.getRawFileUrl("acme-agents", repo, { ref: "HEAD", path: "evals/pass-rate.svg" });
    const rawResponse = await handler(new Request(raw!, { headers: { "x-user": "maya" } }));
    expect(rawResponse.status).toBe(200);
    expect(rawResponse.headers.get("content-security-policy")).toContain("sandbox");
  });

  test("refuses a repository outside the viewer's list", async () => {
    const result = await call("guest", "GET", `${ns}/repos/agent-run-review/_sdk/refs`);
    expect(result.status).toBe(403);
    expect(result.json?.errors?.[0]?.message).toBe("No access to acme-agents/agent-run-review");
  });

  test("refuses another namespace, even for a viewer with every repo", async () => {
    expect((await call("admin", "GET", "/namespaces/eu-sandboxes/repos")).status).toBe(403);
  });

  test.each([
    ["delete a repo", "DELETE", `${ns}/repos/agent-checkout-app`, undefined],
    ["create a repo", "POST", `${ns}/repos`, { name: "new-repo" }],
    ["fork a repo", "POST", `${ns}/repos/agent-checkout-app/fork`, { name: "copy" }],
    ["mint a token", "POST", `${ns}/tokens`, { repo: "agent-checkout-app", scope: "read", ttl: 600 }],
    ["list tokens", "GET", `${ns}/repos/agent-checkout-app/tokens`, undefined],
    ["list namespaces", "GET", "/namespaces", undefined],
  ])("refuses to %s for a viewer with every repo", async (_name, method, path, body) => {
    expect((await call("admin", method, path, body)).status).toBe(403);
  });
});

describe("parseReaders", () => {
  test("reads email and repository lists", () => {
    const readers = parseReaders(" Maya@Acme.com = app|docs , lead@acme.com=*, broken, =x");
    expect(readers.get("maya@acme.com")).toEqual(["app", "docs"]);
    expect(readers.get("lead@acme.com")).toBe("*");
    expect(readers.size).toBe(2);
  });

  test("an empty value configures nobody", () => {
    expect(parseReaders("").size).toBe(0);
  });
});
