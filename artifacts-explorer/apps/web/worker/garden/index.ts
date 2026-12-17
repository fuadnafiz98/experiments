/**
 * Memory Garden's Worker side: the demo sign-in, the read proxy with
 * per-user rules, and the write path. A write mints a short-lived
 * repo-scoped token with the binding, hands it to the local agent runner for
 * one git job, then revokes it. The browser never sees a token.
 *
 * Everything here is off unless GARDEN_RUNNER_URL is set, which only the
 * local Vite dev and preview servers do.
 */
import { createArtifactsClient, type ArtifactsClient } from "@cloudflare/artifacts";
import { createArtifactsHandler, createBindingTransport, type ArtifactsWorkerBinding } from "@cloudflare/artifacts/server";
import { analyzeHistory, type HealthReport, type HistoryCommit } from "../../shared/garden/health.ts";
import type { RunnerJob, RunnerResult } from "../../shared/garden/jobs.ts";
import {
  analyzeMemory,
  buildIndex,
  formatDoc,
  isStrategy,
  parseDoc,
  planDream,
  relativeLink,
  searchIndex,
  STRATEGIES,
  type MemoryFiles,
  type MemoryIndex,
  type MemoryReport,
} from "../../shared/garden/memory.ts";
import { mistakeTextFor, nextSession, seedRepos, STARTER_REPO, starterFiles, type SeedCommit } from "../../shared/garden/seed.ts";
import {
  accessTo,
  GARDEN_NAMESPACES,
  gardenUsers,
  isGardenNamespace,
  isGardenUserId,
  namespacesFor,
  type GardenNamespace,
  type GardenUserId,
} from "../../shared/garden/users.ts";
import { activityLog, type ActivityEntry, type NewActivity } from "./activity.ts";
import { wordLessons } from "./claude.ts";
import { gardenRepoFilter, gardenRules } from "./rules.ts";

export const GARDEN_BASE_PATH = "/api/garden/artifacts";
const COOKIE = "garden_user";
const TOKEN_TTL_SECONDS = 300;
const MAX_FILE_BYTES = 256 * 1024;

type Ctx = ExecutionContext;

/* ------------------------------------------------------------------------ */
/* Setup                                                                     */
/* ------------------------------------------------------------------------ */

export function gardenEnabled(env: Env): boolean {
  return Boolean(env.GARDEN_RUNNER_URL);
}

function bindingsOf(env: Env): Record<GardenNamespace, ArtifactsWorkerBinding> {
  return {
    "memory-maya": env.MEMORY_MAYA as unknown as ArtifactsWorkerBinding,
    "memory-sam": env.MEMORY_SAM as unknown as ArtifactsWorkerBinding,
    "memory-priya": env.MEMORY_PRIYA as unknown as ArtifactsWorkerBinding,
  };
}

/** The raw binding, for the calls the SDK leaves to it: create, tokens, info. */
function rawBinding(env: Env, namespace: GardenNamespace) {
  return { "memory-maya": env.MEMORY_MAYA, "memory-sam": env.MEMORY_SAM, "memory-priya": env.MEMORY_PRIYA }[namespace];
}

export function gardenUser(request: Request): GardenUserId | null {
  const value = new RegExp(`(?:^|;\\s*)${COOKIE}=([^;]+)`).exec(request.headers.get("cookie") ?? "")?.[1];
  return isGardenUserId(value) ? value : null;
}

// One client and one handler per binding set, built once so their caches survive requests.
const clients = new WeakMap<object, ArtifactsClient>();
const handlers = new WeakMap<object, (request: Request) => Promise<Response>>();

function serverClient(env: Env): ArtifactsClient {
  let client = clients.get(env.MEMORY_MAYA);
  if (!client) {
    client = createArtifactsClient({ transport: createBindingTransport({ namespaces: bindingsOf(env) }) });
    clients.set(env.MEMORY_MAYA, client);
  }
  return client;
}

function proxy(env: Env) {
  let handler = handlers.get(env.MEMORY_MAYA);
  if (!handler) {
    handler = createArtifactsHandler({
      namespaces: bindingsOf(env),
      basePath: GARDEN_BASE_PATH,
      authorize: gardenRules(gardenUser),
      filterRepos: gardenRepoFilter(gardenUser),
      // "Create from template" imports a public repository; only GitHub is allowed.
      allowTemplateUrl: { hosts: ["github.com"] },
    });
    handlers.set(env.MEMORY_MAYA, handler);
  }
  return handler;
}

/* ------------------------------------------------------------------------ */
/* Helpers                                                                   */
/* ------------------------------------------------------------------------ */

const json = (body: unknown, status = 200) => Response.json(body, { status, headers: { "cache-control": "private, no-store" } });
const today = () => new Date().toISOString().slice(0, 10);

class HttpError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function log(ctx: Ctx, entry: NewActivity): Promise<ActivityEntry> {
  // RPC typing cannot see through `unknown` in `detail`; the shape is ActivityEntry.
  return (await activityLog(ctx.exports).add(entry)) as unknown as ActivityEntry;
}

/** Checks access to a repository, logs refusals, and returns the signed-in user. */
async function requireAccess(request: Request, ctx: Ctx, namespace: string, repo: string, level: "read" | "write"): Promise<GardenUserId> {
  const user = gardenUser(request);
  if (!user) throw new HttpError(401, "Sign in as a demo user first.");
  const access = isGardenNamespace(namespace) ? accessTo(user, namespace, repo) : null;
  if (!access || (level === "write" && access !== "write")) {
    const message = !access ? `${gardenUsers[user].name} has no access to ${namespace}/${repo}` : `${gardenUsers[user].name} can only read ${namespace}/${repo}`;
    await log(ctx, { kind: "denied", namespace, repo, user, summary: message, detail: { level } });
    throw new HttpError(403, message);
  }
  return user;
}

async function readFiles(client: ArtifactsClient, namespace: string, repo: string, ref: string): Promise<MemoryFiles> {
  const paths = (await client.listFilePaths(namespace, repo, { ref })).filter((path) => /\.(md|json)$/.test(path));
  const files: MemoryFiles = {};
  for (let i = 0; i < paths.length; i += 8) {
    await Promise.all(
      paths.slice(i, i + 8).map(async (path) => {
        files[path] = await client.getFileText(namespace, repo, { ref, path, maxBytes: MAX_FILE_BYTES });
      }),
    );
  }
  return files;
}

async function headOf(client: ArtifactsClient, namespace: string, repo: string, ref = "HEAD"): Promise<string> {
  const page = await client.listCommits(namespace, repo, { ref, limit: 1 });
  const hash = page.items[0]?.hash;
  if (!hash) throw new HttpError(404, `${namespace}/${repo} has no commits yet.`);
  return hash;
}

async function callRunner(env: Env, remote: string, token: string, job: RunnerJob): Promise<RunnerResult> {
  try {
    const response = await fetch(`${env.GARDEN_RUNNER_URL}/jobs`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ remote, token, job }),
    });
    if (!response.ok) return { ok: false, log: [], error: `Agent runner answered ${response.status}` };
    return (await response.json()) as RunnerResult;
  } catch (error) {
    return { ok: false, log: [], error: `Agent runner unreachable at ${env.GARDEN_RUNNER_URL}: ${String(error)}` };
  }
}

interface AgentJob {
  user: string;
  namespace: GardenNamespace;
  repo: string;
  purpose: string;
  job: RunnerJob;
}

/**
 * The write path: mint a write token scoped to one repository for five
 * minutes, run one git job with it, revoke it, and log all three steps.
 */
async function runAgentJob(env: Env, ctx: Ctx, { user, namespace, repo, purpose, job }: AgentJob): Promise<RunnerResult> {
  using handle = await rawBinding(env, namespace).get(repo);
  const info = await handle.info();
  const token = await handle.createToken("write", TOKEN_TTL_SECONDS);
  await log(ctx, {
    kind: "token.minted",
    namespace,
    repo,
    user,
    summary: `Write token minted for ${purpose}`,
    detail: { tokenId: token.id, scope: token.scope, ttlSeconds: TOKEN_TTL_SECONDS, expiresAt: token.expiresAt, purpose },
  });
  let result: RunnerResult;
  try {
    result = await callRunner(env, info.remote, token.plaintext, job);
  } finally {
    const revoked = await handle.revokeToken(token.id).catch(() => false);
    await log(ctx, { kind: "token.revoked", namespace, repo, user, summary: `Token ${token.id} revoked after the job`, detail: { tokenId: token.id, revoked } });
  }
  serverClient(env).forgetRefs(namespace, repo);
  await log(ctx, {
    kind: "job",
    namespace,
    repo,
    user,
    summary: result.ok ? `${purpose}: pushed ${result.head?.slice(0, 7) ?? ""}` : `${purpose} failed`,
    detail: { purpose, ok: result.ok, head: result.head, error: result.error, commands: result.log },
  });
  // Rebuild the index for the new head in the background.
  ctx.waitUntil(memoryIndex(env, namespace, repo).catch(() => undefined));
  if (!result.ok) throw new HttpError(502, result.error ?? "The agent job failed.");
  return result;
}

async function ensureRepo(env: Env, namespace: GardenNamespace, repo: string, description: string): Promise<boolean> {
  try {
    await rawBinding(env, namespace).create(repo, { description });
    return true;
  } catch (error) {
    if ((error as { code?: string }).code === "ALREADY_EXISTS" || /exists/i.test(String(error))) return false;
    throw error;
  }
}

/* ------------------------------------------------------------------------ */
/* Index, health and scorecard (computed in the Worker on the binding)       */
/* ------------------------------------------------------------------------ */

interface IndexResult {
  head: string;
  index: MemoryIndex;
  report: MemoryReport;
  builtAt: string;
}

const indexCache = new Map<string, IndexResult>();
const healthCache = new Map<string, HealthReport>();
/** A commit's diff never changes, so after a write only the new commits are read. */
const historyCache = new Map<string, HistoryCommit>();

async function memoryIndex(env: Env, namespace: string, repo: string, ref = "HEAD"): Promise<IndexResult> {
  const client = serverClient(env);
  const head = await headOf(client, namespace, repo, ref);
  const key = `${namespace}/${repo}@${head}`;
  const cached = indexCache.get(key);
  if (cached) return cached;
  const files = await readFiles(client, namespace, repo, head);
  const result = { head, index: buildIndex(files), report: analyzeMemory(files), builtAt: new Date().toISOString() };
  indexCache.set(key, result);
  if (indexCache.size > 60) indexCache.delete(indexCache.keys().next().value!);
  return result;
}

async function memoryHealth(env: Env, namespace: string, repo: string): Promise<{ head: string; health: HealthReport }> {
  const client = serverClient(env);
  const head = await headOf(client, namespace, repo);
  const key = `${namespace}/${repo}@${head}`;
  let health = healthCache.get(key);
  if (!health) {
    const commits = [];
    for (let offset = 0; offset < 300; offset += 100) {
      const page = await client.listCommits(namespace, repo, { ref: head, limit: 100, offset });
      commits.push(...page.items);
      if (!page.hasMore) break;
    }
    const ordered = [...commits].reverse();
    const missing = ordered.filter((commit) => !historyCache.has(`${namespace}/${repo}@${commit.hash}`));
    for (let i = 0; i < missing.length; i += 8) {
      const diffs = await Promise.all(missing.slice(i, i + 8).map((commit) => client.getCommitDiff(namespace, repo, commit.hash)));
      for (const diff of diffs) {
        historyCache.set(`${namespace}/${repo}@${diff.commit.hash}`, {
          hash: diff.commit.hash,
          message: diff.commit.message,
          date: diff.commit.authoredAt,
          files: diff.files.map((file) => ({ path: file.path, status: file.status, before: file.oldFile.contents, after: file.newFile.contents })),
        });
      }
    }
    const history = ordered.map((commit) => historyCache.get(`${namespace}/${repo}@${commit.hash}`)!);
    health = analyzeHistory(history);
    healthCache.set(key, health);
  }
  return { head, health };
}

/* ------------------------------------------------------------------------ */
/* Actions                                                                   */
/* ------------------------------------------------------------------------ */

function commitsFromPlan(steps: Array<{ message: string; writes: Record<string, string | null> }>, author: string, date: string): SeedCommit[] {
  return steps.map((step) => ({ message: step.message, writes: step.writes, author, date }));
}

async function freeBranchName(client: ArtifactsClient, namespace: string, repo: string, base: string): Promise<string> {
  const refs = await client.listRefs(namespace, repo);
  const taken = new Set(refs.branches.map((branch) => branch.name));
  if (!taken.has(base)) return base;
  for (let n = 2; ; n++) if (!taken.has(`${base}-${n}`)) return `${base}-${n}`;
}

async function freeRepoName(client: ArtifactsClient, namespace: string, base: string): Promise<string> {
  for (let n = 1; n < 50; n++) {
    const name = n === 1 ? base : `${base}-${n}`;
    try {
      await client.getRepo(namespace, name);
    } catch (error) {
      if ((error as { isNotFound?: boolean }).isNotFound) return name;
      throw error;
    }
  }
  throw new HttpError(409, "Too many forks with this name.");
}

async function dream(env: Env, ctx: Ctx, user: GardenUserId, namespace: GardenNamespace, repo: string, body: Record<string, unknown>) {
  const strategy = isStrategy(body.strategy) ? body.strategy : "balanced";
  const client = serverClient(env);
  const date = today();
  const head = await headOf(client, namespace, repo);
  let plan = planDream(await readFiles(client, namespace, repo, head), strategy, date);
  let claude: { worded: number; error?: string } | null = null;
  if (env.ANTHROPIC_API_KEY) {
    const result = await wordLessons(env.ANTHROPIC_API_KEY, plan);
    plan = result.plan;
    claude = { worded: result.worded, error: result.error };
  }
  const branch = await freeBranchName(client, namespace, repo, `dream/${date}`);
  const result = await runAgentJob(env, ctx, {
    user,
    namespace,
    repo,
    purpose: `dream (${strategy}) on ${branch}`,
    job: { kind: "commit", base: "main", branch, commits: commitsFromPlan(plan.steps, "dream-agent", date) },
  });
  return { branch, base: head, head: result.head, strategy, claude, plan: summarize(plan), commands: result.log };
}

function summarize(plan: ReturnType<typeof planDream>) {
  return {
    strategy: plan.strategy,
    steps: plan.steps.map((step) => step.message.split("\n")[0]),
    merged: plan.merged,
    resolved: plan.resolved,
    promoted: plan.promoted,
    dropped: plan.dropped,
    archived: plan.archived,
  };
}

async function experiment(env: Env, ctx: Ctx, user: GardenUserId, namespace: GardenNamespace, repo: string, body: Record<string, unknown>) {
  const strategy = isStrategy(body.strategy) ? body.strategy : "aggressive";
  const client = serverClient(env);
  const base = repo.split("--")[0]!;
  const forkPoint = await headOf(client, namespace, repo);
  const name = await freeRepoName(client, namespace, `${base}--${strategy}`);
  // The SDK's forkRepo on the binding. Artifacts copies every branch for now; defaultBranchOnly is accepted but has no effect yet.
  await client.forkRepo(namespace, repo, { name, description: `${STRATEGIES[strategy].label} consolidation of ${repo}`, defaultBranchOnly: true });
  await log(ctx, { kind: "fork", namespace, repo: name, user, summary: `Forked ${repo} to ${name}`, detail: { source: repo, forkPoint, strategy } });
  const plan = planDream(await readFiles(client, namespace, name, forkPoint), strategy, today());
  const result = await runAgentJob(env, ctx, {
    user,
    namespace,
    repo: name,
    purpose: `${strategy} consolidation on the fork`,
    job: { kind: "commit", base: "main", branch: "main", commits: commitsFromPlan(plan.steps, "experiment-agent", today()) },
  });
  const summary = summarize(plan);
  await log(ctx, {
    kind: "experiment",
    namespace,
    repo,
    user,
    summary: `${STRATEGIES[strategy].label} experiment in ${name}`,
    detail: { fork: name, forkPoint, head: result.head, ...summary },
  });
  return { fork: name, forkPoint, head: result.head, plan: summary, commands: result.log };
}

async function correction(env: Env, ctx: Ctx, user: GardenUserId, namespace: GardenNamespace, repo: string, body: Record<string, unknown>) {
  const note = typeof body.note === "string" ? body.note.trim().slice(0, 2000) : "";
  const prompt = typeof body.prompt === "string" ? body.prompt.slice(0, 20_000) : "";
  const citations = Array.isArray(body.citations) ? body.citations.filter((item): item is { path: string; citation: string } => typeof item?.path === "string" && typeof item?.citation === "string").slice(0, 20) : [];
  if (!note || !prompt || !citations.length) throw new HttpError(400, "A correction needs a note, a prompt and at least one selection.");
  const client = serverClient(env);
  const head = await headOf(client, namespace, repo);
  const files = await readFiles(client, namespace, repo, head);
  const date = today();
  const existing = Object.keys(files).filter((path) => path.startsWith(`corrections/${date}`)).length;
  const path = `corrections/${date}-${existing + 1}.md`;
  const writes: Record<string, string | null> = {
    [path]: formatDoc(
      { kind: "correction", date, by: gardenUsers[user].name, cites: citations.map((item) => item.citation).join(" ") },
      `# Correction from ${gardenUsers[user].name}\n\n${note}\n\n## What the next agent receives\n\n${prompt}\n`,
    ),
  };
  for (const target of new Set(citations.map((item) => item.path))) {
    const text = files[target];
    if (!text) continue;
    const { meta, body: docBody } = parseDoc(text);
    const line = `\n> Correction (${date}): ${note.split("\n")[0]} See [${path}](${relativeLink(target, path)}).\n`;
    writes[target] = Object.keys(meta).length ? formatDoc(meta, `${docBody.trimEnd()}\n${line}`) : `${text.trimEnd()}\n${line}`;
  }
  const result = await runAgentJob(env, ctx, {
    user,
    namespace,
    repo,
    purpose: "retro correction",
    job: { kind: "commit", base: "main", branch: "main", commits: [{ message: `retro: correction from ${gardenUsers[user].name}\n\n${note}\n\nCites: ${citations.map((item) => item.citation).join(", ")}`, writes, author: gardenUsers[user].name, date }] },
  });
  return { path, head: result.head, commands: result.log };
}

async function seed(env: Env, ctx: Ctx) {
  const results: Array<{ namespace: string; repo: string; created: boolean; head?: string }> = [];
  for (const repo of seedRepos()) {
    const created = await ensureRepo(env, repo.namespace, repo.repo, repo.description);
    const result = await runAgentJob(env, ctx, {
      user: "seed",
      namespace: repo.namespace,
      repo: repo.repo,
      purpose: "seed history",
      job: { kind: "seed", main: repo.main, tags: repo.tags, branches: repo.branches },
    });
    results.push({ namespace: repo.namespace, repo: repo.repo, created, head: result.head });
  }
  for (const namespace of GARDEN_NAMESPACES) {
    const owner = Object.values(gardenUsers).find((user) => `memory-${user.id}` === namespace)!.name;
    const created = await ensureRepo(env, namespace, STARTER_REPO, "Template for new workspace memory");
    const result = await runAgentJob(env, ctx, {
      user: "seed",
      namespace,
      repo: STARTER_REPO,
      purpose: "seed starter template",
      job: { kind: "seed", main: [{ message: "template: starter memory", date: "2026-10-30", author: owner, writes: starterFiles(owner) }], tags: [], branches: [] },
    });
    results.push({ namespace, repo: STARTER_REPO, created, head: result.head });
  }
  await log(ctx, { kind: "seed", namespace: "*", repo: "*", user: null, summary: `Seeded ${results.length} repositories`, detail: { results } });
  return { results };
}

/** Access check: a token minted for one repository, used to push to another. */
async function wrongRepoTokenCheck(env: Env, ctx: Ctx, user: GardenUserId) {
  const home = `memory-${user}` as GardenNamespace;
  const own = seedRepos().find((repo) => repo.namespace === home)!.repo;
  using handle = await rawBinding(env, home).get(own);
  using other = await rawBinding(env, home).get(STARTER_REPO);
  const [info, otherInfo] = await Promise.all([handle.info(), other.info()]);
  const token = await handle.createToken("write", 60);
  await log(ctx, { kind: "token.minted", namespace: home, repo: own, user, summary: "Write token minted for the wrong-repository check", detail: { tokenId: token.id, scope: token.scope, ttlSeconds: 60, expiresAt: token.expiresAt, purpose: "access check" } });
  try {
    const result = await callRunner(env, info.remote, token.plaintext, { kind: "probe-push", remote: otherInfo.remote });
    const status = result.status ?? (result.ok ? 200 : 403);
    await log(ctx, {
      kind: result.ok ? "job" : "denied",
      namespace: home,
      repo: STARTER_REPO,
      user,
      summary: result.ok ? "Push with another repository's token was accepted" : `Push with a token for ${own} refused (${status})`,
      detail: { tokenRepo: own, targetRepo: STARTER_REPO, status, error: result.error },
    });
    return { tokenRepo: own, targetRepo: STARTER_REPO, status, refused: !result.ok, message: result.error ?? "accepted" };
  } finally {
    await handle.revokeToken(token.id).catch(() => false);
  }
}

/* ------------------------------------------------------------------------ */
/* Routes                                                                    */
/* ------------------------------------------------------------------------ */

function sessionBody(request: Request, env: Env) {
  const user = gardenUser(request);
  return {
    enabled: gardenEnabled(env),
    user: user ? { ...gardenUsers[user], namespaces: namespacesFor(user) } : null,
    users: Object.values(gardenUsers).map((item) => ({ id: item.id, name: item.name, summary: item.summary })),
    namespaces: GARDEN_NAMESPACES,
    claude: Boolean(env.ANTHROPIC_API_KEY),
    strategies: STRATEGIES,
  };
}

function setSession(request: Request, user: string | null): Response {
  const secure = new URL(request.url).protocol === "https:" ? "; Secure" : "";
  const cookie = user
    ? `${COOKIE}=${user}; Path=/api; Max-Age=86400; HttpOnly; SameSite=Strict${secure}`
    : `${COOKIE}=; Path=/api; Max-Age=0; HttpOnly; SameSite=Strict${secure}`;
  return new Response(null, { status: 204, headers: { "set-cookie": cookie } });
}

function sameOrigin(request: Request): boolean {
  const site = request.headers.get("sec-fetch-site");
  return !site || site === "same-origin";
}

const REPO_ROUTE = /^\/api\/garden\/repos\/([a-z0-9-]+)\/([a-z0-9-]+)\/([a-z-]+)$/;

export async function handleGarden(request: Request, env: Env, ctx: Ctx): Promise<Response | null> {
  const url = new URL(request.url);
  const { pathname } = url;
  if (!pathname.startsWith("/api/garden")) return null;

  if (pathname === "/api/garden/session" && request.method === "GET") return json(sessionBody(request, env));

  if (!gardenEnabled(env)) {
    return json({ error: "Memory Garden runs only against the local Artifacts simulator. Start it with npm run dev or npm run preview:garden." }, 503);
  }
  if (request.method !== "GET" && !sameOrigin(request)) return json({ error: "Cross-site request refused" }, 403);

  try {
    if (pathname === GARDEN_BASE_PATH || pathname.startsWith(`${GARDEN_BASE_PATH}/`)) return await proxy(env)(request);

    if (pathname === "/api/garden/session") {
      if (request.method === "DELETE") return setSession(request, null);
      if (request.method === "POST") {
        const body = (await request.json().catch(() => null)) as { user?: unknown } | null;
        if (!isGardenUserId(body?.user)) return json({ error: "Unknown demo user" }, 400);
        return setSession(request, body.user);
      }
    }

    if (pathname === "/api/garden/seed" && request.method === "POST") return json(await seed(env, ctx));

    if (pathname === "/api/garden/activity" && request.method === "GET") {
      const user = gardenUser(request);
      if (!user) throw new HttpError(401, "Sign in as a demo user first.");
      const after = Number(url.searchParams.get("after") ?? 0) || 0;
      const entries = ((await activityLog(ctx.exports).list(after)) as unknown as ActivityEntry[]).filter(
        (entry) => entry.repo === "*" || (isGardenNamespace(entry.namespace) && accessTo(user, entry.namespace, entry.repo) !== null) || entry.user === user,
      );
      return json({ entries });
    }

    if (pathname === "/api/garden/checks/wrong-repo-token" && request.method === "POST") {
      const user = gardenUser(request);
      if (!user) throw new HttpError(401, "Sign in as a demo user first.");
      return json(await wrongRepoTokenCheck(env, ctx, user));
    }

    const match = REPO_ROUTE.exec(pathname);
    if (match) {
      const [, namespace, repo, action] = match as unknown as [string, string, string, string];
      if (request.method === "GET") {
        await requireAccess(request, ctx, namespace, repo, "read");
        if (action === "index") return json(await memoryIndex(env, namespace, repo, url.searchParams.get("ref") || "HEAD"));
        if (action === "search") {
          const result = await memoryIndex(env, namespace, repo);
          return json({ head: result.head, hits: searchIndex(result.index, url.searchParams.get("q") ?? "") });
        }
        if (action === "health") return json(await memoryHealth(env, namespace, repo));
        if (action === "score") {
          const client = serverClient(env);
          const result = await memoryIndex(env, namespace, repo);
          const since = url.searchParams.get("since");
          const diff = since && /^[0-9a-f]{40}$/.test(since) && since !== result.head ? await client.compareCommits(namespace, repo, since, result.head) : null;
          return json({ head: result.head, report: result.report, diff: diff ? diff.stats : { filesChanged: 0, additions: 0, deletions: 0 } });
        }
      }
      if (request.method === "POST") {
        const user = await requireAccess(request, ctx, namespace, repo, "write");
        const ns = namespace as GardenNamespace;
        const body = ((await request.json().catch(() => ({}))) ?? {}) as Record<string, unknown>;
        const branch = typeof body.branch === "string" ? body.branch : "";
        switch (action) {
          case "dream":
            return json(await dream(env, ctx, user, ns, repo, body));
          case "approve": {
            if (!/^dream\/[0-9-]+$/.test(branch)) throw new HttpError(400, "Only dream branches can be approved here.");
            const result = await runAgentJob(env, ctx, { user, namespace: ns, repo, purpose: `merge ${branch}`, job: { kind: "merge", branch, into: "main", message: `Merge ${branch}: approved by ${gardenUsers[user].name}`, author: gardenUsers[user].name, date: today() } });
            return json({ head: result.head, commands: result.log });
          }
          case "discard": {
            if (!/^dream\/[0-9-]+$/.test(branch)) throw new HttpError(400, "Only dream branches can be discarded here.");
            const result = await runAgentJob(env, ctx, { user, namespace: ns, repo, purpose: `discard ${branch}`, job: { kind: "delete-branch", branch } });
            return json({ commands: result.log });
          }
          case "session": {
            const client = serverClient(env);
            const files = await readFiles(client, ns, repo, await headOf(client, ns, repo));
            const commit = nextSession({ mistakeText: mistakeTextFor(repo) }, files, "builder-agent", today());
            const result = await runAgentJob(env, ctx, { user, namespace: ns, repo, purpose: commit.message.split("\n")[0]!, job: { kind: "commit", base: "main", branch: "main", commits: [commit] } });
            return json({ head: result.head, message: commit.message.split("\n")[0], commands: result.log });
          }
          case "correction":
            return json(await correction(env, ctx, user, ns, repo, body));
          case "tag": {
            const result = await runAgentJob(env, ctx, { user, namespace: ns, repo, purpose: "tag known-good", job: { kind: "tag", name: "known-good", ref: "main" } });
            return json({ head: result.head, commands: result.log });
          }
          case "rollback": {
            const result = await runAgentJob(env, ctx, { user, namespace: ns, repo, purpose: "roll back to known-good", job: { kind: "rollback", tag: "known-good", branch: "main", message: `memory: roll back to known-good\n\nRequested by ${gardenUsers[user].name}. History is kept; this commit restores the tagged files.`, author: gardenUsers[user].name, date: today() } });
            return json({ head: result.head, commands: result.log });
          }
          case "experiment":
            return json(await experiment(env, ctx, user, ns, repo, body));
        }
      }
    }
    return json({ error: "Not found" }, 404);
  } catch (error) {
    if (error instanceof HttpError) return json({ error: error.message }, error.status);
    console.error("Memory Garden request failed", error);
    return json({ error: error instanceof Error ? error.message : String(error) }, (error as { status?: number }).status ?? 500);
  }
}
