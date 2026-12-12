// Shared helpers for the comparison driver: servers, process stats, raw
// stream reads, statistics.
import { spawn, execFileSync, type ChildProcess } from "node:child_process";
import { existsSync, readFileSync, readdirSync, rmSync, mkdirSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

export const HERE = fileURLToPath(new URL(".", import.meta.url));
export const COMPARE = resolve(HERE, "..");
export const REPO = resolve(COMPARE, "..", "..");
export const EVE_APP = join(COMPARE, "eve-app");
export const PY_APP = join(COMPARE, "eve-python-app");
export const SCRATCH = process.env.COMPARE_SCRATCH ?? join(COMPARE, ".scratch");
export const TOKEN = "bench-token";
export const PG_URL = process.env.COMPARE_PG_URL ?? "postgresql://postgres:pg@localhost:5432/postgres";
export const PG_CONTAINER = process.env.COMPARE_PG_CONTAINER ?? "pg";

export const now = () => performance.now();
export const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export interface ConfigDef {
  readonly name: string;
  readonly side: "eve" | "eve-python";
  readonly store: "sqlite" | "postgres";
  readonly port: number;
  readonly how: string;
}

export const CONFIGS: Record<string, ConfigDef> = {
  "eve-sqlite": {
    name: "eve-sqlite",
    side: "eve",
    store: "sqlite",
    port: 4301,
    how: "eve build + eve start, local Workflow world (SQLite file .eve/.workflow-data/world.db)",
  },
  "eve-python-sqlite": {
    name: "eve-python-sqlite",
    side: "eve-python",
    store: "sqlite",
    port: 4302,
    how: "eve-python dev (uvicorn, SQLite file .eve-python/dev.db)",
  },
  "eve-python-postgres": {
    name: "eve-python-postgres",
    side: "eve-python",
    store: "postgres",
    port: 4303,
    how: "eve-python start (uvicorn, Postgres 16 in Docker)",
  },
  "eve-postgres": {
    name: "eve-postgres",
    side: "eve",
    store: "postgres",
    port: 4304,
    how: "eve build + eve start, @workflow/world-postgres (Postgres 16 in Docker)",
  },
};

export const toolLog = (cfg: ConfigDef) => join(SCRATCH, `${cfg.name}.tool-log.ndjson`);

function psql(sql: string, db = "postgres") {
  execFileSync("docker", ["exec", PG_CONTAINER, "psql", "-q", "-U", "postgres", "-d", db, "-c", sql], {
    stdio: "pipe",
  });
}

const EVE_PG_DB = "eveworld";
const eveWorldUrl = () => PG_URL.replace(/\/[^/]*$/, `/${EVE_PG_DB}`);

/** Wipes the config's stored state so each run starts empty. */
export function resetState(cfg: ConfigDef) {
  mkdirSync(SCRATCH, { recursive: true });
  rmSync(toolLog(cfg), { force: true });
  if (cfg.side === "eve") {
    rmSync(join(EVE_APP, ".eve", ".workflow-data"), { recursive: true, force: true });
    if (cfg.store === "postgres") {
      psql(`DROP DATABASE IF EXISTS ${EVE_PG_DB} WITH (FORCE)`);
      psql(`CREATE DATABASE ${EVE_PG_DB}`);
      execFileSync(process.execPath, [join(EVE_APP, "node_modules", "@workflow", "world-postgres", "bin", "setup.js")], {
        cwd: EVE_APP,
        env: { ...process.env, WORKFLOW_POSTGRES_URL: eveWorldUrl() },
        stdio: "pipe",
      });
    }
  } else if (cfg.store === "sqlite") {
    rmSync(join(PY_APP, ".eve-python"), { recursive: true, force: true });
  } else {
    psql("DROP SCHEMA IF EXISTS eve CASCADE");
  }
}

/** Builds the eve app for the config's world (the build records the world). */
export function buildEve(cfg: ConfigDef) {
  execFileSync(process.execPath, [join(EVE_APP, "node_modules", "eve", "bin", "eve.js"), "build"], {
    cwd: EVE_APP,
    env: { ...process.env, EVE_BENCH_WORLD: cfg.store === "postgres" ? "postgres" : "local" },
    stdio: "pipe",
  });
}

export interface Server {
  readonly cfg: ConfigDef;
  readonly base: string;
  proc: ChildProcess;
  pid: number;
  startedMs: number;
}

function serverEnv(cfg: ConfigDef): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = {
    ...process.env,
    EVE_API_TOKEN: TOKEN,
    BENCH_TOOL_LOG: toolLog(cfg),
  };
  if (cfg.side === "eve" && cfg.store === "postgres") {
    env.WORKFLOW_POSTGRES_URL = eveWorldUrl();
  }
  if (cfg.side === "eve-python" && cfg.store === "postgres") env.EVE_DATABASE_URL = PG_URL;
  return env;
}

export function pythonBin() {
  const p = join(REPO, ".venv", "bin", "python");
  if (!existsSync(p)) throw new Error(`no ${p}: run 'uv sync' in ${REPO}`);
  return p;
}

/** Starts the server in its own process group and waits for /health. */
export async function startServer(cfg: ConfigDef, logName = cfg.name): Promise<Server> {
  const base = `http://127.0.0.1:${cfg.port}`;
  const [cmd, args, cwd] =
    cfg.side === "eve"
      ? [process.execPath, [join(EVE_APP, "node_modules", "eve", "bin", "eve.js"), "start", "--host", "127.0.0.1", "--port", String(cfg.port)], EVE_APP]
      : [pythonBin(), [join(PY_APP, "serve.py"), cfg.store === "sqlite" ? "dev" : "start", ".", "--port", String(cfg.port)], PY_APP];
  const { openSync } = await import("node:fs");
  const out = openSync(join(SCRATCH, `${logName}.server.log`), "a");
  const t0 = now();
  const proc = spawn(cmd, args as string[], { cwd, env: serverEnv(cfg), detached: true, stdio: ["ignore", out, out] });
  const server: Server = { cfg, base, proc, pid: proc.pid!, startedMs: 0 };
  for (;;) {
    if (proc.exitCode !== null) throw new Error(`${cfg.name} exited with ${proc.exitCode}; see ${SCRATCH}/${logName}.server.log`);
    try {
      const r = await fetch(`${base}/eve/v1/health`);
      if (r.ok) break;
    } catch {}
    if (now() - t0 > 60_000) throw new Error(`${cfg.name} did not become healthy`);
    await sleep(25);
  }
  server.startedMs = now() - t0;
  return server;
}

/** kill -9 the whole process group (the server and any worker children). */
export function kill9(server: Server) {
  try {
    process.kill(-server.pid, "SIGKILL");
  } catch {}
}

export async function stopServer(server: Server) {
  try {
    process.kill(-server.pid, "SIGTERM");
  } catch {}
  const t0 = now();
  while (server.proc.exitCode === null && server.proc.signalCode === null && now() - t0 < 5000) await sleep(50);
  kill9(server);
  await sleep(200);
}

// ---- process stats ----

const CLK = 100;
const PAGE = 4096;

function children(): Map<number, number[]> {
  const kids = new Map<number, number[]>();
  for (const d of readdirSync("/proc")) {
    if (!/^\d+$/.test(d)) continue;
    try {
      const stat = readFileSync(`/proc/${d}/stat`, "utf8");
      const ppid = Number(stat.slice(stat.lastIndexOf(")") + 2).split(" ")[1]);
      const list = kids.get(ppid) ?? [];
      list.push(Number(d));
      kids.set(ppid, list);
    } catch {}
  }
  return kids;
}

export function tree(pid: number): number[] {
  const kids = children();
  const out: number[] = [];
  const stack = [pid];
  while (stack.length) {
    const p = stack.pop()!;
    out.push(p);
    stack.push(...(kids.get(p) ?? []));
  }
  return out;
}

/** CPU seconds and RSS bytes summed over the server's process tree. */
export function treeStats(pid: number): { cpuS: number; rss: number; procs: number } {
  let ticks = 0;
  let rss = 0;
  let procs = 0;
  for (const p of tree(pid)) {
    try {
      const stat = readFileSync(`/proc/${p}/stat`, "utf8");
      const f = stat.slice(stat.lastIndexOf(")") + 2).split(" ");
      ticks += Number(f[11]) + Number(f[12]);
      rss += Number(f[21]) * PAGE;
      procs++;
    } catch {}
  }
  return { cpuS: ticks / CLK, rss, procs };
}

export class Sampler {
  #timer: ReturnType<typeof setInterval> | undefined;
  #pid: number;
  samples: { t: number; cpuS: number; rss: number }[] = [];
  constructor(pid: number) {
    this.#pid = pid;
  }
  start(intervalMs = 250) {
    const take = () => this.samples.push({ t: now(), ...treeStats(this.#pid) });
    take();
    this.#timer = setInterval(take, intervalMs);
  }
  stop() {
    clearInterval(this.#timer);
    this.samples.push({ t: now(), ...treeStats(this.#pid) });
    const a = this.samples[0];
    const b = this.samples.at(-1)!;
    const rss = this.samples.map((s) => s.rss);
    return {
      cpuPercent: round((100 * (b.cpuS - a.cpuS)) / ((b.t - a.t) / 1000), 1),
      rssPeakMB: round(Math.max(...rss) / 2 ** 20, 1),
      rssEndMB: round(b.rss / 2 ** 20, 1),
    };
  }
}

// ---- raw stream reads ----

export interface RawLine {
  readonly text: string;
  readonly json: any;
  readonly at: number;
}

/** Reads the NDJSON stream route directly. Yields stored lines only. */
export async function* rawStream(
  base: string,
  sid: string,
  opts: { startIndex?: number; follow?: boolean; signal?: AbortSignal } = {},
): AsyncGenerator<RawLine> {
  const q = new URLSearchParams();
  if (opts.startIndex !== undefined) q.set("startIndex", String(opts.startIndex));
  q.set("follow", String(opts.follow ?? true));
  const res = await fetch(`${base}/eve/v1/session/${sid}/stream?${q}`, {
    headers: { authorization: `Bearer ${TOKEN}` },
    signal: opts.signal,
  });
  if (!res.ok) throw new Error(`stream ${res.status}: ${await res.text()}`);
  const reader = res.body!.getReader();
  const dec = new TextDecoder();
  let buf = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let nl: number;
      while ((nl = buf.indexOf("\n")) >= 0) {
        const text = buf.slice(0, nl);
        buf = buf.slice(nl + 1);
        if (!text.trim()) continue;
        const json = JSON.parse(text);
        if (json && typeof json === "object" && "$eve" in json) {
          if (json.$eve === "stream.ended") return;
          continue;
        }
        yield { text, json, at: now() };
      }
    }
  } finally {
    reader.cancel().catch(() => {});
  }
}

/** The fact types (and progress type) in a stored line. */
export function typesOf(line: any): string[] {
  if (line.facts) return line.facts.map((f: any) => f.type);
  if (line.progress) return [line.progress.type];
  return [];
}

export function factsOf(line: any): any[] {
  return line.facts ?? [];
}

export async function fullStream(base: string, sid: string): Promise<RawLine[]> {
  const out: RawLine[] = [];
  for await (const l of rawStream(base, sid, { startIndex: 0, follow: false })) out.push(l);
  return out;
}

// ---- statistics ----

export function round(x: number, d = 2) {
  const f = 10 ** d;
  return Math.round(x * f) / f;
}

export function stats(xs: number[]) {
  const v = xs.filter((x) => Number.isFinite(x)).sort((a, b) => a - b);
  if (!v.length) return { n: 0 };
  const q = (p: number) => v[Math.min(v.length - 1, Math.ceil((p / 100) * v.length) - 1)];
  const mean = v.reduce((a, b) => a + b, 0) / v.length;
  const sd = Math.sqrt(v.reduce((a, b) => a + (b - mean) ** 2, 0) / Math.max(1, v.length - 1));
  return {
    n: v.length,
    p50: round(q(50)),
    p95: round(q(95)),
    p99: round(q(99)),
    mean: round(mean),
    sd: round(sd),
    min: round(v[0]),
    max: round(v.at(-1)!),
  };
}

/** Least-squares slope and intercept of y over x. */
export function fit(points: [number, number][]) {
  const n = points.length;
  const mx = points.reduce((a, p) => a + p[0], 0) / n;
  const my = points.reduce((a, p) => a + p[1], 0) / n;
  const sxy = points.reduce((a, p) => a + (p[0] - mx) * (p[1] - my), 0);
  const sxx = points.reduce((a, p) => a + (p[0] - mx) ** 2, 0);
  const slope = sxy / sxx;
  return { slope: round(slope, 3), intercept: round(my - slope * mx, 2) };
}

export async function withTimeout<T>(ms: number, what: string, fn: (signal: AbortSignal) => Promise<T>): Promise<T> {
  const ac = new AbortController();
  const timer = setTimeout(() => ac.abort(new Error(`timeout after ${ms} ms: ${what}`)), ms);
  try {
    return await fn(ac.signal);
  } finally {
    clearTimeout(timer);
  }
}
