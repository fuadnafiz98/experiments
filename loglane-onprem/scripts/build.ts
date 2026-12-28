#!/usr/bin/env bun
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { cpSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, extname, join, relative, resolve } from "node:path";
import { gzipSync } from "node:zlib";
import type { FileEntry } from "../src/files.ts";
import type { HeaderRule } from "../workers/gateway.ts";
import upstream from "../upstream.json";

const TYPES: Record<string, string> = {
  ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml",
  ".png": "image/png", ".ico": "image/x-icon", ".webp": "image/webp", ".woff": "font/woff", ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8", ".wasm": "application/wasm",
};

const root = resolve(import.meta.dirname, "..");
const source = join(root, ".upstream");
const dist = join(root, "dist");
const work = join(source, ".onprem-build");

function run(command: string, args: string[], cwd: string, env: Record<string, string> = {}): string {
  const result = spawnSync(command, args, { cwd, env: { ...process.env, ...env }, encoding: "utf8", stdio: ["ignore", "pipe", "inherit"], maxBuffer: 64 * 1024 * 1024 });
  if (result.status !== 0) throw new Error(`${command} ${args.join(" ")} failed\n${result.stdout?.slice(-4000) ?? result.error}`);
  return result.stdout.trim();
}

if (!existsSync(join(source, ".git"))) {
  mkdirSync(source, { recursive: true });
  run("git", ["init", "--quiet"], source);
  run("git", ["remote", "add", "origin", upstream.repository], source);
}
const head = spawnSync("git", ["rev-parse", "--verify", "--quiet", "HEAD"], { cwd: source, encoding: "utf8" }).stdout.trim();
if (head !== upstream.commit) {
  run("git", ["fetch", "--quiet", "--depth", "1", "origin", upstream.commit], source);
  run("git", ["checkout", "--quiet", "--force", upstream.commit], source);
}
if (run("git", ["rev-parse", "HEAD"], source) !== upstream.commit) throw new Error("The Loglane checkout is not at the pinned commit");

console.log(`Installing Loglane ${upstream.version}`);
run("bun", ["install", "--frozen-lockfile"], source);
console.log("Building the web app");
run("bun", ["run", "build"], join(source, "apps/web"), { NUXT_TELEMETRY_DISABLED: "1" });

const entries = { server: join(root, "workers/server.ts"), web: join(source, "apps/web/.output/server/index.mjs") };
rmSync(dist, { recursive: true, force: true });
rmSync(work, { recursive: true, force: true });
mkdirSync(work, { recursive: true });
for (const [name, main] of Object.entries(entries)) {
  console.log(`Bundling ${name}`);
  const config = join(work, `${name}.json`);
  writeFileSync(
    config,
    JSON.stringify({
      name: `loglane-${name}`,
      main,
      compatibility_date: "2026-11-01",
      compatibility_flags: ["nodejs_compat"],
      rules: [{ type: "Text", globs: ["**/*.sql"], fallthrough: true }],
    }),
  );
  run("node", [join(source, "node_modules/wrangler/bin/wrangler.js"), "deploy", "--dry-run", "--minify", "--config", config, "--outdir", join(work, name)], source, {
    WRANGLER_SEND_METRICS: "false",
    CI: "1",
  });
}
cpSync(join(work, "server"), join(dist, "server"), { recursive: true, filter: (path) => !path.endsWith(".map") && !path.endsWith("README.md") });

console.log("Saving the page and its files");
const page = join(work, "index.html");
run("node", [join(root, "scripts/render-page.mjs"), join(source, "node_modules/wrangler/package.json"), join(work, "web/index.js"), page], source);
const output = join(source, "apps/web/.output/public");
const files: Record<string, FileEntry> = {};
function save(path: string, body: Buffer) {
  const gzipped = gzipSync(body, { level: 9 });
  const gzip = gzipped.length < body.length * 0.95;
  const target = join(dist, "files", path);
  mkdirSync(dirname(target), { recursive: true });
  writeFileSync(target, gzip ? gzipped : body);
  files[path] = { type: TYPES[extname(path)] ?? "application/octet-stream", etag: `"${createHash("sha256").update(body).digest("hex").slice(0, 32)}"`, gzip };
}
for (const entry of readdirSync(output, { recursive: true, withFileTypes: true })) {
  const path = join(entry.parentPath, entry.name);
  if (entry.isFile() && entry.name !== "_headers") save(`/${relative(output, path)}`, readFileSync(path));
}
save("/index.html", readFileSync(page));
for (const collection of ["lucide"]) save(`/icons/${collection}.json`, readFileSync(createRequire(join(source, "apps/web/package.json")).resolve(`@iconify-json/${collection}/icons.json`)));
writeFileSync(join(dist, "files.json"), JSON.stringify(files));
const rules: HeaderRule[] = [];
for (const line of readFileSync(join(output, "_headers"), "utf8").split("\n")) {
  if (line.startsWith("/")) rules.push({ path: line.trim(), headers: {} });
  else if (line.includes(":")) (rules.at(-1) as HeaderRule).headers[line.slice(0, line.indexOf(":")).trim().toLowerCase()] = line.slice(line.indexOf(":") + 1).trim();
}
writeFileSync(join(dist, "headers.json"), JSON.stringify(rules));
cpSync(join(source, "packages/store/drizzle"), join(dist, "migrations/core"), { recursive: true });
cpSync(join(source, "packages/store/drizzle-index"), join(dist, "migrations/index"), { recursive: true });
cpSync(join(source, "LICENSE"), join(dist, "LICENSE"));
writeFileSync(join(dist, "upstream.json"), JSON.stringify(upstream));
console.log("Built dist/");
