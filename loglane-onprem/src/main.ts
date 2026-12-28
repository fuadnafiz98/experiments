import { randomBytes } from "node:crypto";
import { mkdirSync, readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { convertV4MiniflareOptions, Miniflare, type V4WorkerOptions } from "miniflare";
import nodemailer from "nodemailer";
import { type Config, loadConfig } from "./config.ts";
import { outbound } from "./outbound.ts";
import { DAILY_CRON, untilDaily } from "./schedule.ts";
import { type SendEmail, storeService } from "./service.ts";
import { Store } from "./store.ts";

const COMPATIBILITY = { compatibilityDate: "2026-11-01", compatibilityFlags: ["nodejs_compat"] };
const MODULE_TYPES = { js: "ESModule", mjs: "ESModule", sql: "Text", wasm: "CompiledWasm" } as const;

function modules(dir: string) {
  const files = readdirSync(dir, { recursive: true, withFileTypes: true }).filter((entry) => entry.isFile());
  const found = files.flatMap((entry) => {
    const path = join(entry.parentPath, entry.name);
    const type = MODULE_TYPES[entry.name.split(".").at(-1) as keyof typeof MODULE_TYPES];
    return type ? [{ type, path, contents: new Uint8Array(readFileSync(path)) }] : [];
  });
  return found.sort((a, b) => Number(relative(dir, b.path) === "index.js") - Number(relative(dir, a.path) === "index.js"));
}

function mailer(config: Config): SendEmail | null {
  if (!config.smtpUrl) return null;
  const transport = nodemailer.createTransport(config.smtpUrl);
  return async ({ to, subject, text, html }) => {
    await transport.sendMail({ from: config.emailFrom, to, subject, text, html });
  };
}

function workers(config: Config, store: Store, token: string): V4WorkerOptions[] {
  const outboundService = outbound(store, token, { hosts: config.outboundHosts });
  const worker = (name: string) => {
    const dir = join(config.distDir, name);
    return { name: `loglane-${name}`, ...COMPATIBILITY, modulesRoot: dir, modules: modules(dir), outboundService };
  };
  const store_ = storeService(store, mailer(config));
  const objects = (names: string[]) =>
    Object.fromEntries(names.map((name) => [`Durable${name}`, { className: `Durable${name}`, scriptName: `loglane-${name.toLowerCase()}-objects`, useSQLite: true }]));
  const own = (name: string) => ({ [`Durable${name}`]: { className: `Durable${name}`, useSQLite: true } });
  const limit = (id: string, count: number) => ({ namespace_id: id, simple: { limit: count, period: 60 as const } });
  const kvNamespaces = { KV: "loglane" };
  const doIndex = { DO_INDEX: "loglane-do-index" };
  const databases = { DB: "loglane", ...doIndex };

  return [
    {
      ...worker("gateway"),
      bindings: { PUBLIC_URL: config.publicUrl, TRUST_PROXY: String(config.trustProxy) },
      serviceBindings: { WEB: "loglane-web", INGEST: "loglane-ingest", STORE: store_ },
      unsafeDirectSockets: [{ host: config.host, port: config.port }],
    },
    {
      ...worker("api"),
      d1Databases: databases,
      kvNamespaces,
      r2Buckets: { SNAPSHOTS: "loglane-snapshots", SOURCE_MAPS: "loglane-source-maps", AI_CONTENT: "loglane-ai-content" },
      durableObjects: objects(["Workspace", "User", "Alert"]),
      queueProducers: { INTERNAL_EVENTS: "loglane-internal-events" },
      queueConsumers: { "loglane-alerts": { maxBatchSize: 50, maxBatchTimeout: 5, maxRetries: 2 } },
      ratelimits: { LOGIN_RATE_LIMITER: limit("1002", 10), SHARE_RATE_LIMITER: limit("1003", 300), API_RATE_LIMITER: limit("1004", 5000) },
      serviceBindings: { STORE: store_ },
      bindings: {
        LOGLANE_DOMAIN: new URL(config.publicUrl).hostname,
        APP_URL: config.publicUrl,
        INGEST_URL: config.publicUrl,
        CLOUDFLARE_ACCOUNT_ID: "onprem",
        LAKE_BUCKET: "loglane-telemetry",
        TELEMETRY_EVENTS_DATASET: "loglane_telemetry_events",
        AI_SPANS_DATASET: "loglane_ai_spans",
        RECEPTOR_METRICS_DATASET: "loglane_receptor_metrics",
        RETENTION_DAYS: String(config.retentionDays),
        BASIN_SQL_TOKEN: token,
        ANALYTICS_ENGINE_API_TOKEN: token,
        LAKE_CATALOG_TOKEN: token,
        SMTP_ENABLED: String(Boolean(config.smtpUrl)),
        ...config.secrets,
      },
    },
    {
      ...worker("ingest"),
      d1Databases: databases,
      kvNamespaces,
      r2Buckets: { SOURCE_MAPS: "loglane-source-maps", AI_CONTENT: "loglane-ai-content" },
      durableObjects: objects(["Workspace", "Alert"]),
      queueProducers: { INTERNAL_EVENTS: "loglane-internal-events" },
      queueConsumers: { "loglane-internal-events": { maxBatchSize: 100, maxBatchTimeout: 10, maxRetries: 5 } },
      ratelimits: { TOKEN_RATE_LIMITER: limit("1001", 10_000) },
      serviceBindings: { STORE: store_ },
      bindings: { LOGLANE_DOMAIN: new URL(config.publicUrl).hostname },
    },
    {
      ...worker("workspace-objects"),
      durableObjects: own("Workspace"),
      kvNamespaces,
      d1Databases: doIndex,
      bindings: { WORKER_NAME: "loglane-workspace-objects", ...(config.secrets.LOGLANE_SESSION_SECRET ? { LOGLANE_SESSION_SECRET: config.secrets.LOGLANE_SESSION_SECRET } : {}) },
    },
    { ...worker("user-objects"), durableObjects: own("User"), bindings: { WORKER_NAME: "loglane-user-objects" } },
    { ...worker("alert-objects"), durableObjects: own("Alert"), queueProducers: { ALERTS_QUEUE: "loglane-alerts" }, bindings: { WORKER_NAME: "loglane-alert-objects" } },
    { ...worker("web"), assets: { directory: join(config.distDir, "public"), binding: "ASSETS", routerConfig: { has_user_worker: true } }, serviceBindings: { API: "loglane-api" } },
  ];
}

async function migrate(mf: Miniflare, binding: string, dir: string): Promise<void> {
  const db = await mf.getD1Database(binding, "loglane-api");
  await db.prepare("CREATE TABLE IF NOT EXISTS onprem_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)").run();
  const applied = new Set((await db.prepare("SELECT name FROM onprem_migrations").all()).results.map((row: { name: string }) => row.name));
  for (const name of readdirSync(dir).filter((file) => file.endsWith(".sql")).sort()) {
    if (applied.has(name)) continue;
    const statements = readFileSync(join(dir, name), "utf8").split("--> statement-breakpoint").map((sql) => sql.trim()).filter(Boolean);
    await db.batch([...statements.map((sql) => db.prepare(sql)), db.prepare("INSERT INTO onprem_migrations VALUES (?, ?)").bind(name, new Date().toISOString())]);
    console.log(`Applied migration ${binding}/${name}`);
  }
}

const config = loadConfig(process.env);
mkdirSync(config.dataDir, { recursive: true });
process.env.MINIFLARE_WORKERD_V8_FLAGS = config.v8Flags;
const store = await Store.open(config.store);
const mf = new Miniflare({
  ...convertV4MiniflareOptions({
    host: "127.0.0.1",
    port: 0,
    cf: false,
    logRequests: false,
    unsafeTriggerHandlers: false,
    unsafeLocalExplorer: false,
    telemetry: { enabled: false },
    workers: workers(config, store, randomBytes(32).toString("hex")),
  }),
  resourcePersistencePath: join(config.dataDir, "state"),
});

let stopping = false;
async function stop(code: number): Promise<void> {
  if (stopping) return;
  stopping = true;
  await mf.dispose().catch((error) => console.error("Stopping the workers failed:", error));
  await store.close().catch((error) => console.error("Closing the store failed:", error));
  process.exit(code);
}

/** Miniflare exits the process on these signals before the store is closed, so its listeners are replaced. */
function handleStopSignals(): void {
  for (const signal of ["SIGTERM", "SIGINT"] as const) {
    process.removeAllListeners(signal);
    process.on(signal, () => void stop(0));
  }
}
handleStopSignals();

async function runDaily(): Promise<void> {
  try {
    const api = (await mf.getWorker("loglane-api")) as unknown as { scheduled(options: { cron: string; scheduledTime: Date }): Promise<unknown> };
    await api.scheduled({ cron: DAILY_CRON, scheduledTime: new Date() });
    console.log("The daily job ran");
  } catch (error) {
    console.error("The daily job failed:", error);
  }
}
process.on("SIGUSR2", () => void runDaily());

function scheduleDaily(): void {
  setTimeout(() => {
    scheduleDaily();
    void runDaily();
  }, untilDaily(new Date()));
}

try {
  await mf.ready;
  handleStopSignals();
  await migrate(mf, "DB", join(config.distDir, "migrations/core"));
  await migrate(mf, "DO_INDEX", join(config.distDir, "migrations/index"));
  scheduleDaily();
  console.log(`Loglane is ready at ${config.publicUrl}`);
} catch (error) {
  console.error("Loglane could not start:", error);
  await stop(1);
}
