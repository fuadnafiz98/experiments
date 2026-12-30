import { randomBytes } from "node:crypto";
import { mkdirSync, readdirSync, readFileSync, rmSync } from "node:fs";
import { join, relative } from "node:path";
import { convertV4MiniflareOptions, Miniflare, type V4WorkerOptions } from "miniflare";
import { Archive } from "./archive.ts";
import { type Config, loadConfig } from "./config.ts";
import { fileService } from "./files.ts";
import { outbound } from "./outbound.ts";
import { DAILY_CRON, untilDaily } from "./schedule.ts";
import { type SendEmail, storeService } from "./service.ts";
import { Store } from "./store.ts";

const WORKER = "loglane";
const ENTRY = "server.js";
const MODULE_TYPES = { js: "ESModule", mjs: "ESModule", sql: "Text", wasm: "CompiledWasm" } as const;

function modules(dir: string) {
  const files = readdirSync(dir, { recursive: true, withFileTypes: true }).filter((entry) => entry.isFile());
  const found = files.flatMap((entry) => {
    const path = join(entry.parentPath, entry.name);
    const type = MODULE_TYPES[entry.name.split(".").at(-1) as keyof typeof MODULE_TYPES];
    return type ? [{ type, path, contents: new Uint8Array(readFileSync(path)) }] : [];
  });
  return found.sort((a, b) => Number(relative(dir, b.path) === ENTRY) - Number(relative(dir, a.path) === ENTRY));
}

async function mailer(config: Config): Promise<SendEmail | null> {
  if (!config.smtpUrl) return null;
  const nodemailer = await import("nodemailer");
  const transport = nodemailer.createTransport(config.smtpUrl);
  return async ({ to, subject, text, html }) => {
    await transport.sendMail({ from: config.emailFrom, to, subject, text, html });
  };
}

function worker(config: Config, store: Store, archive: Archive, sendEmail: SendEmail | null, token: string): V4WorkerOptions {
  const dir = join(config.distDir, "server");
  const object = (name: string) => ({ className: `Durable${name}`, useSQLite: true, unsafeUniqueKey: `loglane-${name.toLowerCase()}-objects-Durable${name}` });
  return {
    name: WORKER,
    compatibilityDate: "2026-11-01",
    compatibilityFlags: ["nodejs_compat"],
    modulesRoot: dir,
    modules: modules(dir),
    outboundService: outbound(store, token, { hosts: config.outboundHosts }),
    unsafeDirectSockets: [{ host: config.host, port: config.port }],
    d1Databases: { DB: "loglane", DO_INDEX: "loglane-do-index" },
    kvNamespaces: { KV: "loglane" },
    r2Buckets: { SNAPSHOTS: "loglane-snapshots", SOURCE_MAPS: "loglane-source-maps", AI_CONTENT: "loglane-ai-content" },
    durableObjects: { DurableWorkspace: object("Workspace"), DurableUser: object("User"), DurableAlert: object("Alert") },
    queueProducers: { INTERNAL_EVENTS: "loglane-internal-events", ALERTS_QUEUE: "loglane-alerts" },
    queueConsumers: {
      "loglane-alerts": { maxBatchSize: 50, maxBatchTimeout: 5, maxRetries: 2 },
      "loglane-internal-events": { maxBatchSize: 100, maxBatchTimeout: 10, maxRetries: 5 },
    },
    serviceBindings: { STORE: storeService(store, archive, sendEmail), FILES: fileService(config.distDir) },
    bindings: {
      PUBLIC_URL: config.publicUrl,
      TRUST_PROXY: String(config.trustProxy),
      HEADER_RULES: JSON.parse(readFileSync(join(config.distDir, "headers.json"), "utf8")),
      LOGLANE_DOMAIN: new URL(config.publicUrl).hostname,
      APP_URL: config.publicUrl,
      INGEST_URL: config.publicUrl,
      CLOUDFLARE_ACCOUNT_ID: "onprem",
      LAKE_BUCKET: "loglane-telemetry",
      TELEMETRY_EVENTS_DATASET: "loglane_telemetry_events",
      AI_SPANS_DATASET: "loglane_ai_spans",
      RECEPTOR_METRICS_DATASET: "loglane_receptor_metrics",
      RETENTION_DAYS: String(config.retentionDays),
      RESTORED_FROM: config.restoreDays[0] ?? "",
      BASIN_SQL_TOKEN: token,
      ANALYTICS_ENGINE_API_TOKEN: token,
      LAKE_CATALOG_TOKEN: token,
      SMTP_ENABLED: String(Boolean(config.smtpUrl)),
      ...config.secrets,
    },
  };
}

async function migrate(mf: Miniflare, binding: string, dir: string): Promise<void> {
  const db = await mf.getD1Database(binding, WORKER);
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
for (const name of readdirSync(config.dataDir)) if (/^archive-[0-9a-f]{32}$/.test(name)) rmSync(join(config.dataDir, name), { recursive: true, force: true });
const store = await Store.open(config.store);
const { version } = JSON.parse(readFileSync(join(config.distDir, "upstream.json"), "utf8")) as { version: string };
const archive = new Archive(store, config.archive, { stagingDir: config.stagingDir, loglane: version, restoreDays: config.restoreDays });
const mf = new Miniflare({
  ...convertV4MiniflareOptions({
    host: "127.0.0.1",
    port: 0,
    cf: false,
    logRequests: false,
    unsafeTriggerHandlers: false,
    unsafeLocalExplorer: false,
    telemetry: { enabled: false },
    workers: [worker(config, store, archive, await mailer(config), randomBytes(32).toString("hex"))],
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

let daily = false;
async function runDaily(): Promise<void> {
  if (daily) return;
  daily = true;
  await archive.archiveDays().catch((error) => console.error("Archiving failed:", error));
  try {
    const api = (await mf.getWorker(WORKER)) as unknown as { scheduled(options: { cron: string; scheduledTime: Date }): Promise<unknown> };
    await api.scheduled({ cron: DAILY_CRON, scheduledTime: new Date() });
    console.log("The daily job ran");
  } catch (error) {
    console.error("The daily job failed:", error);
  }
  daily = false;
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
  archive.restoreDays().catch((error) => console.error("Restoring failed:", error));
} catch (error) {
  console.error("Loglane could not start:", error);
  await stop(1);
}
