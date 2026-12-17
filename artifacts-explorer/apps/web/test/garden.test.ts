import { describe, expect, test } from "vitest";
import { createArtifactsHandler } from "@cloudflare/artifacts/server";
import { createMockArtifactsTransport } from "@cloudflare/artifacts/mock";
import { assertLocal, handleJob } from "../agent-runner/runner.ts";
import { analyzeHistory, CHURN_LIMIT, type HistoryCommit } from "../shared/garden/health.ts";
import { analyzeMemory, applyPlan, buildIndex, linksIn, planDream, resolveLink, searchIndex, STRATEGIES, type Strategy } from "../shared/garden/memory.ts";
import { filesAfter, nextSession, seedRepos, starterFiles, workspaceSpecs } from "../shared/garden/seed.ts";
import { accessTo, isGardenUserId, type GardenUserId } from "../shared/garden/users.ts";
import { gardenRepoFilter, gardenRules } from "../worker/garden/rules.ts";

const repos = seedRepos();
const checkout = repos.find((repo) => repo.repo === "checkout-app")!;
const checkoutFiles = filesAfter(checkout.main);

describe("seed data", () => {
  test("three workspaces with about thirty sessions each, a known-good tag and messy dream branches", () => {
    expect(repos.map((repo) => `${repo.namespace}/${repo.repo}`)).toEqual(["memory-maya/checkout-app", "memory-sam/docs-site", "memory-priya/data-pipeline"]);
    for (const repo of repos) {
      const files = filesAfter(repo.main);
      expect(Object.keys(files).filter((path) => path.startsWith("sessions/")).length).toBe(30);
      expect(repo.tags[0]?.name).toBe("known-good");
    }
    expect(repos.filter((repo) => repo.branches.some((branch) => branch.name.startsWith("dream/")))).toHaveLength(2);
  });

  test("is deterministic", () => {
    expect(JSON.stringify(seedRepos())).toBe(JSON.stringify(repos));
  });

  test("plants duplicates, a contradiction, stale items and repeated mistakes", () => {
    const report = analyzeMemory(checkoutFiles);
    expect(report.duplicates.map((group) => group.key)).toEqual(expect.arrayContaining(["package-manager"]));
    expect(report.contradictions.map((group) => group.key)).toContain("payments-provider");
    expect(report.stale.length).toBeGreaterThan(0);
    expect(report.repeatedMistakes.find((item) => item.tag === "wrong-package-manager")?.sessions.length).toBeGreaterThanOrEqual(3);
  });

  test("a new session continues the numbering and writes its log", () => {
    const spec = workspaceSpecs[0]!;
    const commit = nextSession(spec, checkoutFiles, "builder-agent", "2026-12-17");
    expect(commit.message).toMatch(/^session 31:/);
    expect(Object.keys(commit.writes)).toContain("sessions/s-31.md");
  });

  test("the starter template has the memory folders", () => {
    const paths = Object.keys(starterFiles("Maya Chen"));
    expect(paths).toEqual(expect.arrayContaining(["README.md"]));
    expect(paths.some((path) => path.startsWith("facts/"))).toBe(true);
  });
});

describe("links and index", () => {
  test("resolves relative Markdown links between memory files", () => {
    expect(resolveLink("lessons/a.md", "../facts/b.md")).toBe("facts/b.md");
    expect(resolveLink("lessons/a.md", "https://example.com")).toBeNull();
    expect(linksIn("lessons/a.md", "See [b](../facts/b.md) and [c](c.md).")).toEqual(["facts/b.md", "lessons/c.md"]);
  });

  test("indexes every file and the links between them, and searches it", () => {
    const index = buildIndex(checkoutFiles);
    expect(index.nodes).toHaveLength(Object.keys(checkoutFiles).length);
    expect(index.edges.length).toBeGreaterThan(10);
    for (const edge of index.edges) expect(checkoutFiles[edge.to]).toBeDefined();
    const hits = searchIndex(index, "payments");
    expect(hits[0]?.node.path).toMatch(/payment/);
  });
});

describe("dreaming", () => {
  test.each(Object.keys(STRATEGIES) as Strategy[])("%s strategy is deterministic and leaves fewer problems", (strategy) => {
    const plan = planDream(checkoutFiles, strategy, "2026-12-17");
    expect(JSON.stringify(planDream(checkoutFiles, strategy, "2026-12-17"))).toBe(JSON.stringify(plan));
    const after = analyzeMemory(applyPlan(checkoutFiles, plan));
    const before = analyzeMemory(checkoutFiles);
    expect(after.duplicates.length).toBeLessThan(before.duplicates.length);
    expect(plan.steps.at(-1)?.writes["dreams/2026-12-17.md"]).toBeTruthy();
  });

  test("balanced resolves contradictions and promotes repeated mistakes to lessons", () => {
    const plan = planDream(checkoutFiles, "balanced", "2026-12-17");
    const after = analyzeMemory(applyPlan(checkoutFiles, plan));
    expect(after.contradictions).toHaveLength(0);
    expect(after.stale).toHaveLength(0);
    expect(plan.promoted.length).toBeGreaterThan(0);
    expect(after.repeatedMistakes.every((item) => item.hasLesson)).toBe(true);
  });

  test("merges leave no broken links", () => {
    const after = applyPlan(checkoutFiles, planDream(checkoutFiles, "aggressive", "2026-12-17"));
    for (const edge of buildIndex(after).edges) expect(after[edge.to]).toBeDefined();
  });

  test("aggressive keeps only the last ten session logs", () => {
    const after = applyPlan(checkoutFiles, planDream(checkoutFiles, "aggressive", "2026-12-17"));
    expect(Object.keys(after).filter((path) => /^sessions\/s-\d+\.md$/.test(path))).toHaveLength(10);
    expect(after["sessions/archive.md"]).toBeTruthy();
  });
});

describe("memory health", () => {
  const commit = (hash: string, files: HistoryCommit["files"], message = `session ${hash}`): HistoryCommit => ({ hash, message, date: "2026-11-01", files });
  const fact = (value: string) => `---\nkind: fact\nkey: build-command\nvalue: ${value}\n---\n# Build\n`;

  test("finds churn, reverted lessons and flip-flopping values", () => {
    const history: HistoryCommit[] = [
      commit("a", [{ path: "facts/build.md", status: "added", before: "", after: fact("pnpm build") }]),
      ...["pnpm turbo", "pnpm build", "pnpm turbo", "pnpm build"].map((value, index) =>
        commit(`b${index}`, [{ path: "facts/build.md", status: "modified", before: "", after: fact(value) }]),
      ),
      commit("c", [{ path: "lessons/x.md", status: "added", before: "", after: "# X" }]),
      commit("d", [{ path: "lessons/x.md", status: "deleted", before: "# X", after: "" }], "session d: remove lesson"),
    ];
    const report = analyzeHistory(history);
    expect(report.churn[0]).toMatchObject({ path: "facts/build.md", changes: 5, rewrites: 4 });
    expect(report.churn[0]!.rewrites).toBeGreaterThanOrEqual(CHURN_LIMIT);
    expect(report.revertedLessons).toEqual([expect.objectContaining({ path: "lessons/x.md", added: "c", removed: "d" })]);
    expect(report.valueChanges.find((entry) => entry.key === "build-command")?.flipFlop).toBe(true);
  });
});

describe("Memory Garden rule map through createArtifactsHandler", () => {
  const repoOf = (readme: string) => ({ commits: [{ message: "init", files: { "README.md": readme } }] });
  const transport = createMockArtifactsTransport({
    includeDefaultData: false,
    repos: {
      "memory-maya": { "checkout-app": repoOf("# Checkout"), "starter-memory": repoOf("# Starter") },
      "memory-sam": { "docs-site": repoOf("# Docs") },
      "memory-priya": { "data-pipeline": repoOf("# Pipeline") },
    },
    latencyMs: 0,
  });
  const lookup = (request: Request) => {
    const user = request.headers.get("x-user");
    return isGardenUserId(user) ? user : null;
  };
  const handler = createArtifactsHandler({ transport, basePath: "/api/garden/artifacts", authorize: gardenRules(lookup), filterRepos: gardenRepoFilter(lookup) });
  async function call(user: GardenUserId | null, method: string, path: string, body?: unknown) {
    const headers = new Headers();
    if (user) headers.set("x-user", user);
    if (body) headers.set("content-type", "application/json");
    const response = await handler(new Request(`https://app.test/api/garden/artifacts${path}`, { method, headers, body: body ? JSON.stringify(body) : undefined }));
    return { status: response.status, json: (await response.json().catch(() => null)) as { result?: unknown } | null };
  }

  test("grants match the users table", () => {
    expect(accessTo("maya", "memory-maya", "checkout-app")).toBe("write");
    expect(accessTo("sam", "memory-maya", "checkout-app")).toBe("read");
    expect(accessTo("sam", "memory-maya", "starter-memory")).toBeNull();
    expect(accessTo("priya", "memory-maya", "checkout-app")).toBeNull();
  });

  test("refuses everything without a session", async () => {
    expect((await call(null, "GET", "/namespaces/memory-maya/repos/checkout-app/_sdk/refs")).status).toBe(401);
  });

  test("reads follow the grants; lists are filtered", async () => {
    expect((await call("maya", "GET", "/namespaces/memory-maya/repos/checkout-app/_sdk/refs")).status).toBe(200);
    expect((await call("sam", "GET", "/namespaces/memory-maya/repos/checkout-app/_sdk/refs")).status).toBe(200);
    expect((await call("priya", "GET", "/namespaces/memory-maya/repos/checkout-app/_sdk/refs")).status).toBe(403);
    expect((await call("maya", "GET", "/namespaces/memory-priya/repos")).status).toBe(403);
    const list = await call("sam", "GET", "/namespaces/memory-maya/repos");
    expect((list.json?.result as Array<{ name: string }>).map((repo) => repo.name)).toEqual(["checkout-app"]);
  });

  test("a read-only user cannot fork, and nobody mints tokens, deletes or lists namespaces", async () => {
    expect((await call("sam", "POST", "/namespaces/memory-maya/repos/checkout-app/fork", { name: "copy" })).status).toBe(403);
    expect((await call("maya", "POST", "/namespaces/memory-maya/tokens", { repo: "checkout-app", scope: "write", ttl: 300 })).status).toBe(403);
    expect((await call("maya", "DELETE", "/namespaces/memory-maya/repos/checkout-app")).status).toBe(403);
    expect((await call("maya", "GET", "/namespaces")).status).toBe(403);
  });

  test("a writer can fork a workspace in their namespace, with a valid name", async () => {
    // The SDK handler rejects an invalid name with 400 before the rule map's own name check.
    expect((await call("maya", "POST", "/namespaces/memory-maya/repos/starter-memory/fork", { name: "Bad Name" })).status).toBeGreaterThanOrEqual(400);
    const fork = await call("maya", "POST", "/namespaces/memory-maya/repos/starter-memory/fork", { name: "mobile-app" });
    expect(fork.status).toBeLessThan(300);
  });
});

describe("agent runner", () => {
  test("only pushes to the local simulator", () => {
    expect(() => assertLocal("http://127.0.0.1:5173/git/memory-maya/checkout-app.git")).not.toThrow();
    expect(() => assertLocal("http://localhost:8787/git/memory-maya/checkout-app.git")).not.toThrow();
    expect(() => assertLocal("https://example.artifacts.cloudflare.net/git/memory-maya/checkout-app.git")).toThrow();
    expect(() => assertLocal("http://10.0.0.5/git/x.git")).toThrow();
  });

  test("refuses a remote job without running git against it", async () => {
    const result = await handleJob({ remote: "https://github.com/acme/x.git", token: "secret", job: { kind: "delete-branch", branch: "dream/x" } });
    expect(result.ok).toBe(false);
    expect(JSON.stringify(result)).not.toContain("secret");
  });
});
