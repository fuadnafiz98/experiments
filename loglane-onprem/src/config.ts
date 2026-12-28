import { join, resolve } from "node:path";

export type Config = ReturnType<typeof loadConfig>;

const SIZE = /^\d+(\.\d+)?\s?(MB|GB|MiB|GiB)$/;

type Env = Record<string, string | undefined>;

function whole(env: Env, name: string, fallback: number, min: number, max: number): number {
  const text = env[name];
  if (!text) return fallback;
  const value = Number(text);
  if (!Number.isInteger(value) || value < min || value > max) throw new Error(`${name} must be a whole number from ${min} to ${max}`);
  return value;
}

function origin(text: string): string {
  const url = URL.canParse(text) ? new URL(text) : null;
  if (!url || !["http:", "https:"].includes(url.protocol) || url.pathname !== "/" || url.search) throw new Error("PUBLIC_URL must be an address such as https://loglane.example.com");
  return url.origin;
}

export function loadConfig(env: Env) {
  const dataDir = resolve(env.DATA_DIR || "data");
  const port = whole(env, "PORT", 8080, 1, 65535);
  const publicUrl = origin(env.PUBLIC_URL || `http://localhost:${port}`);
  const memoryLimit = env.DUCKDB_MEMORY_LIMIT || "256MB";
  if (!SIZE.test(memoryLimit)) throw new Error("DUCKDB_MEMORY_LIMIT must be a size such as 256MB");
  const checkpointThreshold = env.DUCKDB_CHECKPOINT_THRESHOLD || "128MB";
  if (!SIZE.test(checkpointThreshold)) throw new Error("DUCKDB_CHECKPOINT_THRESHOLD must be a size such as 128MB");
  if (Boolean(env.SMTP_URL) !== Boolean(env.EMAIL_FROM)) throw new Error("Set both SMTP_URL and EMAIL_FROM, or neither");
  return {
    port,
    host: env.HOST || "0.0.0.0",
    publicUrl,
    trustProxy: env.TRUST_PROXY === "true",
    dataDir,
    distDir: resolve(env.DIST_DIR || join(import.meta.dirname, "../dist")),
    retentionDays: whole(env, "RETENTION_DAYS", 30, 2, 36_500),
    v8Flags: env.WORKERD_V8_FLAGS ?? "--max-semi-space-size=4",
    smtpUrl: env.SMTP_URL,
    emailFrom: env.EMAIL_FROM,
    outboundHosts: env.OUTBOUND_HOSTS === undefined ? null : env.OUTBOUND_HOSTS.split(",").map((host) => host.trim().toLowerCase()).filter(Boolean),
    store: {
      path: join(dataDir, "events.duckdb"),
      memoryLimit,
      checkpointThreshold,
      threads: whole(env, "DUCKDB_THREADS", 2, 1, 256),
      readers: whole(env, "QUERY_CONCURRENCY", 2, 1, 32),
      queryTimeoutMs: 25_000,
    },
    secrets: Object.fromEntries(
      ["LOGLANE_SESSION_SECRET", "GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"].flatMap((name) => (env[name] ? [[name, env[name] as string]] : [])),
    ),
  };
}
