#!/usr/bin/env bun
import { spawnSync } from "node:child_process";
import { cpSync, existsSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import upstream from "../upstream.json";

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

const entries: Record<string, string> = {
  gateway: join(root, "workers/gateway.ts"),
  api: join(root, "workers/api.ts"),
  ingest: join(root, "workers/ingest.ts"),
  "workspace-objects": join(source, "apps/durable-object-proxies/workspace/src/index.ts"),
  "user-objects": join(source, "apps/durable-object-proxies/user/src/index.ts"),
  "alert-objects": join(source, "apps/durable-object-proxies/alert/src/index.ts"),
  web: join(source, "apps/web/.output/server/index.mjs"),
};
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
  const out = join(work, name);
  run("node", [join(source, "node_modules/wrangler/bin/wrangler.js"), "deploy", "--dry-run", "--minify", "--config", config, "--outdir", out], source, {
    WRANGLER_SEND_METRICS: "false",
    CI: "1",
  });
  cpSync(out, join(dist, name), { recursive: true, filter: (path) => !path.endsWith(".map") && !path.endsWith("README.md") });
}
cpSync(join(source, "apps/web/.output/public"), join(dist, "public"), { recursive: true });
cpSync(join(source, "packages/store/drizzle"), join(dist, "migrations/core"), { recursive: true });
cpSync(join(source, "packages/store/drizzle-index"), join(dist, "migrations/index"), { recursive: true });
cpSync(join(source, "LICENSE"), join(dist, "LICENSE"));
writeFileSync(join(dist, "upstream.json"), JSON.stringify(upstream));
console.log("Built dist/");
