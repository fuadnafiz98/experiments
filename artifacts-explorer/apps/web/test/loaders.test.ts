import { describe, expect, test } from "vitest";
import { createArtifactsClient } from "@cloudflare/artifacts";
import { createMockArtifactsTransport } from "@cloudflare/artifacts/mock";
import { AGENT_RUN_REPO, FIXTURE_NAMESPACE, fixtureRepos } from "../shared/fixtures.ts";
import { MAX_FILE_BYTES, createRepositoryLoaders } from "../src/lib/loaders.ts";

const big = "x".repeat(MAX_FILE_BYTES + 1);
const transport = createMockArtifactsTransport({
  latencyMs: 0,
  repos: {
    ...fixtureRepos,
    [FIXTURE_NAMESPACE]: {
      ...fixtureRepos[FIXTURE_NAMESPACE],
      "large-file": { commits: [{ message: "Add a large file", files: { "big.txt": big, "small.txt": "ok\n" } }] },
    },
  },
});
const client = createArtifactsClient({ transport });
const loaders = createRepositoryLoaders(client, { namespace: FIXTURE_NAMESPACE, rawUrls: false });
const signal = new AbortController().signal;
const target = { namespace: "", repo: AGENT_RUN_REPO };

describe("loader adapter on the SDK mock", () => {
  test("repos lists and searches across namespaces", async () => {
    const all = await loaders.repos({ namespaces: [FIXTURE_NAMESPACE], query: "", offset: 0 }, { signal });
    expect(all.items.map((repo) => repo.name)).toContain(AGENT_RUN_REPO);
    const found = await loaders.repos({ namespaces: [], query: "agent-run", offset: 0 }, { signal });
    expect(found.items.map((repo) => repo.name)).toEqual([AGENT_RUN_REPO]);
  });

  test("refs report the real default branch, branches and tags", async () => {
    const refs = await loaders.refs(target, { signal });
    expect(refs.defaultBranch).toBe("main");
    expect(refs.branches.map((branch) => branch.name).sort()).toEqual(["agent/backoff", "agent/idempotency-key", "main"]);
    expect(refs.tags.map((tag) => tag.name).sort()).toEqual(["baseline-39-of-50", "reviewed"]);
  });

  test("tree, paths and file follow the ref", async () => {
    const root = await loaders.tree({ ...target, ref: "", path: "" }, { signal });
    expect(root.map((entry) => entry.name)).toContain("session");
    const onBranch = await loaders.paths({ ...target, ref: "agent/idempotency-key" }, { signal });
    expect(onBranch).toContain("session/api-change.patch");
    const onMain = await loaders.paths({ ...target, ref: "" }, { signal });
    expect(onMain).not.toContain("session/api-change.patch");
    const file = await loaders.file({ ...target, ref: "agent/backoff", path: "src/retry.ts" }, { signal });
    expect(file.file.contents).toContain("baseDelayMs");
    expect(file.url).toBeUndefined();
  });

  test("a folder named as a file is reported as IS_DIRECTORY", async () => {
    await expect(loaders.file({ ...target, ref: "", path: "src" }, { signal })).rejects.toMatchObject({ code: "IS_DIRECTORY" });
  });

  test("files over 4 MiB are refused with a 413", async () => {
    const small = await loaders.file({ namespace: "", repo: "large-file", ref: "", path: "small.txt" }, { signal });
    expect(small.file.contents).toBe("ok\n");
    await expect(loaders.file({ namespace: "", repo: "large-file", ref: "", path: "big.txt" }, { signal })).rejects.toMatchObject({
      status: 413,
    });
  });

  test("commits page with offset, and commit wraps the commit", async () => {
    const first = await loaders.commits({ ...target, ref: "", offset: 0 }, { signal });
    expect(first.items[0]?.message).toMatch(/^Merge the backoff fix/);
    const second = await loaders.commits({ ...target, ref: first.items[0]!.hash, offset: 1 }, { signal });
    expect(second.items[0]?.hash).toBe(first.items[1]?.hash);
    const detail = await loaders.commit({ ...target, hash: first.items[0]!.hash }, { signal });
    expect(detail).toEqual({ commit: expect.objectContaining({ hash: first.items[0]!.hash }) });
  });

  test("compare works from the merge base and by commit", async () => {
    const pr = await loaders.compare!({ ...target, base: "", head: "agent/backoff" }, { signal });
    expect(pr.commits).toHaveLength(2);
    expect(pr.files.map((file) => file.path)).toContain("src/retry.ts");
    const direct = await loaders.compare!({ ...target, base: "baseline-39-of-50", head: "agent/backoff", mode: "commit" }, { signal });
    expect(direct.files.map((file) => file.path)).toContain("test/retry.test.ts");
  });

  test("an aborted signal cancels the read", async () => {
    const controller = new AbortController();
    controller.abort();
    await expect(loaders.refs(target, { signal: controller.signal })).rejects.toMatchObject({ name: "AbortError" });
  });

  test("a 401 is reported to the block as FORBIDDEN", async () => {
    const denied = createArtifactsClient({
      baseUrl: "https://app.test/api/artifacts",
      fetch: async () =>
        Response.json({ success: false, errors: [{ code: 0, message: "Sign in" }], messages: [], result: null }, { status: 401 }),
    });
    const deniedLoaders = createRepositoryLoaders(denied, { namespace: FIXTURE_NAMESPACE, rawUrls: false });
    await expect(deniedLoaders.repo(target, { signal })).rejects.toMatchObject({ code: "FORBIDDEN", message: "Sign in" });
  });
});
