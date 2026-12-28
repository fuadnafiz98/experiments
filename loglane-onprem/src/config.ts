import { randomBytes } from "node:crypto";
import { join, resolve } from "node:path";
import { parseDays } from "./archive.ts";
import { folderTarget, s3Target, type Target } from "./targets.ts";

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

function bytes(env: Env, name: string, fallback: string): number {
  const text = env[name] || fallback;
  if (!SIZE.test(text)) throw new Error(`${name} must be a size such as ${fallback}`);
  const units: Record<string, number> = { MB: 1e6, GB: 1e9, MiB: 2 ** 20, GiB: 2 ** 30 };
  return Number.parseFloat(text) * (units[text.replace(/[\d.\s]/g, "")] as number);
}

function archiveTarget(env: Env): Target | null {
  const text = env.ARCHIVE_URL;
  if (!text) return null;
  if (text.startsWith("/")) return folderTarget(text);
  const match = /^s3:\/\/([a-z0-9][a-z0-9.-]{1,62})\/?(.*?)\/?$/.exec(text);
  if (!match) throw new Error("ARCHIVE_URL must be a folder such as /archive or a bucket such as s3://logs/loglane");
  const [, bucket = "", prefix = ""] = match;
  const { ARCHIVE_ACCESS_KEY_ID: accessKeyId, ARCHIVE_SECRET_ACCESS_KEY: secretAccessKey } = env;
  if (!accessKeyId || !secretAccessKey) throw new Error("Set ARCHIVE_ACCESS_KEY_ID and ARCHIVE_SECRET_ACCESS_KEY for a bucket");
  const region = env.ARCHIVE_S3_REGION || "us-east-1";
  const endpoint = env.ARCHIVE_S3_ENDPOINT || `https://s3.${region}.amazonaws.com`;
  if (!URL.canParse(endpoint) || !/^https?:\/\/[^/?#]+\/?$/.test(endpoint)) throw new Error("ARCHIVE_S3_ENDPOINT must be an address such as https://minio.example.com");
  return s3Target({ endpoint: new URL(endpoint).origin, bucket, prefix, region, accessKeyId, secretAccessKey });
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
  const archive = archiveTarget(env);
  const restoreDays = parseDays(env.RESTORE_DAYS ?? "");
  if (restoreDays.length && !archive) throw new Error("RESTORE_DAYS needs ARCHIVE_URL");
  const stagingDir = join(dataDir, `archive-${randomBytes(16).toString("hex")}`);
  return {
    port,
    archive,
    restoreDays,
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
      minFreeBytes: bytes(env, "MIN_FREE_DISK", "1GB"),
      ...(archive ? { stagingDir } : {}),
    },
    stagingDir,
    secrets: Object.fromEntries(
      ["LOGLANE_SESSION_SECRET", "GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"].flatMap((name) => (env[name] ? [[name, env[name] as string]] : [])),
    ),
  };
}
