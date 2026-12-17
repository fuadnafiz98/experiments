/**
 * The local agent runner: a tiny HTTP server that the Vite dev and preview
 * servers start next to the Worker. The Artifacts binding has no method that
 * writes files, so agents write the way any git client does: clone, commit,
 * push. The Worker sends a job with a short-lived repo-scoped token it just
 * minted; the runner uses the token for that job only and never stores it.
 *
 * It accepts only the simulator's loopback remotes, so it cannot be pointed
 * at a real account.
 */
import { execFile } from "node:child_process";
import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import { createServer, type Server } from "node:http";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { promisify } from "node:util";
import type { RunnerJob, RunnerRequest, RunnerResult } from "../shared/garden/jobs.ts";
import type { SeedCommit } from "../shared/garden/seed.ts";

const run = promisify(execFile);
export const RUNNER_PORT = Number(process.env.GARDEN_RUNNER_PORT ?? 5199);

class Git {
  readonly log: string[] = [];
  constructor(
    readonly dir: string,
    private readonly token: string,
  ) {}

  /** Runs git; network commands get the token as a one-off header. */
  async run(args: string[], options: { network?: boolean; env?: Record<string, string>; allowFail?: boolean } = {}) {
    const auth = options.network ? ["-c", `http.extraHeader=Authorization: Bearer ${this.token}`, "-c", "push.negotiate=false"] : [];
    this.log.push(`git ${args.join(" ")}`);
    try {
      const { stdout } = await run("git", [...auth, ...args], {
        cwd: this.dir,
        env: { ...process.env, GIT_TERMINAL_PROMPT: "0", GIT_CONFIG_NOSYSTEM: "1", ...options.env },
        maxBuffer: 16 * 1024 * 1024,
      });
      return { ok: true, stdout: stdout.trim(), stderr: "" };
    } catch (error) {
      const stderr = String((error as { stderr?: string }).stderr ?? error).replaceAll(this.token, "<token>");
      if (!options.allowFail) throw new Error(stderr.trim().split("\n").slice(-3).join("\n"));
      return { ok: false, stdout: "", stderr };
    }
  }
}

function identity(author: string, date: string, minute: number): Record<string, string> {
  const email = `${author.toLowerCase().replace(/[^a-z0-9]+/g, ".")}@memory-garden.local`;
  const when = `${date}T09:${String(minute % 60).padStart(2, "0")}:00Z`;
  return {
    GIT_AUTHOR_NAME: author,
    GIT_AUTHOR_EMAIL: email,
    GIT_AUTHOR_DATE: when,
    GIT_COMMITTER_NAME: author,
    GIT_COMMITTER_EMAIL: email,
    GIT_COMMITTER_DATE: when,
  };
}

async function applyCommit(git: Git, commit: SeedCommit, minute: number) {
  for (const [path, text] of Object.entries(commit.writes)) {
    if (path.includes("..") || path.startsWith("/")) throw new Error(`Refusing path ${path}`);
    if (text === null) await git.run(["rm", "-q", "--ignore-unmatch", "--", path]);
    else {
      await mkdir(dirname(join(git.dir, path)), { recursive: true });
      await writeFile(join(git.dir, path), text);
      await git.run(["add", "--", path]);
    }
  }
  await git.run(["commit", "-q", "--allow-empty", "-m", commit.message], { env: identity(commit.author, commit.date, minute) });
}

async function fetchAll(git: Git) {
  await git.run(["fetch", "-q", "origin", "+refs/heads/*:refs/remotes/origin/*", "+refs/tags/*:refs/tags/*"], { network: true });
}

async function head(git: Git) {
  return (await git.run(["rev-parse", "HEAD"])).stdout;
}

async function runJob(git: Git, job: RunnerJob): Promise<Omit<RunnerResult, "log">> {
  switch (job.kind) {
    case "seed": {
      const hashes: string[] = [];
      for (const [index, commit] of job.main.entries()) {
        await applyCommit(git, commit, index);
        hashes.push(await head(git));
      }
      for (const tag of job.tags) await git.run(["tag", "-f", tag.name, hashes[tag.at]!]);
      for (const branch of job.branches) {
        await git.run(["checkout", "-q", "-b", branch.name, hashes[branch.from]!]);
        for (const [index, commit] of branch.commits.entries()) await applyCommit(git, commit, 40 + index);
      }
      await git.run(["checkout", "-q", "main"]);
      const refs = ["+main:main", ...job.branches.map((b) => `+${b.name}:${b.name}`), ...job.tags.map((t) => `+refs/tags/${t.name}:refs/tags/${t.name}`)];
      await git.run(["push", "-q", "origin", ...refs], { network: true });
      return { ok: true, head: hashes.at(-1) };
    }
    case "commit": {
      await fetchAll(git);
      await git.run(["checkout", "-q", "-B", job.branch, `origin/${job.base}`]);
      for (const [index, commit] of job.commits.entries()) await applyCommit(git, commit, index);
      await git.run(["push", "-q", "origin", `${job.branch}:${job.branch}`], { network: true });
      return { ok: true, head: await head(git) };
    }
    case "merge": {
      await fetchAll(git);
      await git.run(["checkout", "-q", "-B", job.into, `origin/${job.into}`]);
      await git.run(["merge", "-q", "--no-ff", "-m", job.message, `origin/${job.branch}`], { env: identity(job.author, job.date, 59) });
      await git.run(["push", "-q", "origin", `${job.into}:${job.into}`, `:${job.branch}`], { network: true });
      return { ok: true, head: await head(git) };
    }
    case "delete-branch": {
      await git.run(["push", "-q", "origin", `:${job.branch}`], { network: true });
      return { ok: true };
    }
    case "tag": {
      await fetchAll(git);
      const ref = job.ref.startsWith("refs/") || /^[0-9a-f]{40}$/.test(job.ref) ? job.ref : `origin/${job.ref}`;
      await git.run(["tag", "-f", job.name, ref]);
      await git.run(["push", "-q", "-f", "origin", `refs/tags/${job.name}:refs/tags/${job.name}`], { network: true });
      return { ok: true, head: (await git.run(["rev-parse", `${job.name}^{commit}`])).stdout };
    }
    case "rollback": {
      await fetchAll(git);
      await git.run(["checkout", "-q", "-B", job.branch, `origin/${job.branch}`]);
      await git.run(["read-tree", "-u", "--reset", `refs/tags/${job.tag}`]);
      await git.run(["commit", "-q", "--allow-empty", "-m", job.message], { env: identity(job.author, job.date, 58) });
      await git.run(["push", "-q", "origin", `${job.branch}:${job.branch}`], { network: true });
      return { ok: true, head: await head(git) };
    }
    case "probe-push": {
      assertLocal(job.remote);
      await git.run(["commit", "-q", "--allow-empty", "-m", "probe"], { env: identity("access-check", "2026-12-17", 0) });
      const result = await git.run(["push", job.remote, "HEAD:refs/heads/probe"], { network: true, allowFail: true });
      const status = Number(/\b(40[134])\b/.exec(result.stderr)?.[1] ?? (result.ok ? 200 : 401));
      return { ok: result.ok, status, error: result.ok ? undefined : result.stderr.trim().split("\n").slice(-2).join(" ") };
    }
  }
}

export function assertLocal(remote: string) {
  const url = new URL(remote);
  if (url.protocol !== "http:" || !["127.0.0.1", "localhost"].includes(url.hostname) || !url.pathname.startsWith("/git/")) {
    throw new Error("The agent runner only pushes to the local Artifacts simulator.");
  }
}

export async function handleJob(request: RunnerRequest): Promise<RunnerResult> {
  const dir = await mkdtemp(join(tmpdir(), "memory-garden-"));
  const git = new Git(dir, request.token);
  try {
    assertLocal(request.remote);
    await git.run(["init", "-q", "-b", "main"]);
    await git.run(["remote", "add", "origin", request.remote]);
    const result = await runJob(git, request.job);
    return { ...result, log: git.log };
  } catch (error) {
    return { ok: false, log: git.log, error: error instanceof Error ? error.message : String(error) };
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
}

// Kept on globalThis: when Vite restarts after a config change it loads a fresh
// copy of this module, and the old copy's server must be closed first.
const SLOT = Symbol.for("memory-garden-agent-runner");
const slot = globalThis as unknown as Record<symbol, Server | undefined>;

function createRunnerServer(): Server {
  return createServer((req, res) => {
    if (req.method !== "POST" || req.url !== "/jobs") {
      res.writeHead(404).end();
      return;
    }
    const chunks: Buffer[] = [];
    req.on("data", (chunk: Buffer) => chunks.push(chunk));
    req.on("end", () => {
      let body: RunnerRequest;
      try {
        body = JSON.parse(Buffer.concat(chunks).toString("utf8")) as RunnerRequest;
      } catch {
        res.writeHead(400).end();
        return;
      }
      handleJob(body).then((result) => {
        res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify(result));
      });
    });
  });
}

/** Starts the runner on loopback only, replacing one an earlier copy of this module started. */
export function startRunner(log: (message: string) => void = console.log): () => void {
  const previous = slot[SLOT];
  const server = createRunnerServer();
  slot[SLOT] = server;
  server.on("error", (error) => log(`Memory Garden agent runner did not start: ${error.message}`));
  const listen = () => server.listen(RUNNER_PORT, "127.0.0.1", () => log(`Memory Garden agent runner listening on http://127.0.0.1:${RUNNER_PORT}`));
  if (previous?.listening) {
    previous.closeAllConnections();
    previous.close(() => listen());
  } else {
    listen();
  }
  // Stops this server only, so a late close from an old Vite server cannot stop its replacement.
  return () => {
    if (slot[SLOT] === server) stopRunner();
  };
}

export function stopRunner(): void {
  const server = slot[SLOT];
  if (!server) return;
  server.closeAllConnections();
  server.close();
  slot[SLOT] = undefined;
}
