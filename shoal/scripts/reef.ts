/** Starts Reef from ../reef with the settings in apps/web/.env.local: npm run reef */
import { spawn } from "node:child_process";
import { existsSync, mkdirSync } from "node:fs";
import path from "node:path";
import { reefUrl } from "../apps/web/lib/reef";
import { loadEnvironment } from "./environment";

loadEnvironment();
const root = path.resolve(import.meta.dirname, "..");
const folder = path.resolve(root, "../reef");
const database = path.resolve(process.env.REEF_DB || path.join(root, "data", "reef.sqlite3"));
const virtualEnvironment = path.join(folder, ".venv", "bin", "python");
const python = process.env.REEF_PYTHON || (existsSync(virtualEnvironment) ? virtualEnvironment : "python3");
const { hostname, port } = new URL(reefUrl());

if (!process.env.REEF_API_KEY) throw new Error("Set REEF_API_KEY in apps/web/.env.local first. .env.example shows every setting.");
if (process.env.REEF_EMBED_URL && !process.env.REEF_EMBED_MODEL) throw new Error("REEF_EMBED_URL needs REEF_EMBED_MODEL as well.");

mkdirSync(path.dirname(database), { recursive: true });
console.log(`Reef on ${reefUrl()}, database ${database}, embeddings from ${process.env.REEF_EMBED_URL ? process.env.REEF_EMBED_MODEL : "local/hash-v1"}`);

const reef = spawn(python, ["-m", "uvicorn", "reef.api:create_app", "--factory", "--host", hostname, "--port", port || "8787", "--no-access-log"], {
  cwd: folder,
  stdio: "inherit",
  env: {
    ...process.env,
    REEF_DB: database,
    REEF_EMBED_TOKEN: process.env.REEF_EMBED_TOKEN || process.env.OPENROUTER_API_KEY || "",
    // More threads per query slow a single Reef process down when queries overlap.
    OPENBLAS_NUM_THREADS: process.env.OPENBLAS_NUM_THREADS || "1",
  },
});
reef.on("error", error => {
  console.error(`Could not start ${python}: ${error.message}. Create reef/.venv as described in the README, or set REEF_PYTHON.`);
  process.exitCode = 1;
});
reef.on("exit", code => { process.exitCode = code ?? 0; });
for (const signal of ["SIGINT", "SIGTERM"] as const) process.on(signal, () => reef.kill(signal));
