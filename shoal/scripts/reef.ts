/** Starts Reef from ../reef, or from SHOAL_REEF_DIR, with the settings in apps/web/.env.local: npm run reef */
import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { reefUrl } from "../apps/web/lib/reef";
import { reefFolder, reefPython } from "../apps/web/lib/reef-folder";
import { loadEnvironment } from "./environment";

loadEnvironment();
const root = path.resolve(import.meta.dirname, "..");
const folder = reefFolder();
if (!folder) throw new Error("There is no Reef in ../reef. SHOAL_REEF_DIR names the folder of another one.");
const database = path.resolve(process.env.REEF_DB || path.join(root, "data", "reef.sqlite3"));
const python = reefPython(folder);
const { hostname, port } = new URL(reefUrl());

if (!process.env.REEF_API_KEY) throw new Error("Set REEF_API_KEY in apps/web/.env.local first. .env.example shows every setting.");
if (process.env.REEF_EMBED_URL && !process.env.REEF_EMBED_MODEL) throw new Error("REEF_EMBED_URL needs REEF_EMBED_MODEL as well.");

mkdirSync(path.dirname(database), { recursive: true });
console.log(`Reef from ${path.relative(root, folder)} on ${reefUrl()}, database ${database}, embeddings from ${process.env.REEF_EMBED_URL ? process.env.REEF_EMBED_MODEL : "local/hash-v1"}`);

const reef = spawn(python, ["-m", "uvicorn", "reef.api:create_app", "--factory", "--host", hostname, "--port", port || "8787", "--no-access-log"], {
  cwd: folder,
  stdio: "inherit",
  env: {
    ...process.env,
    REEF_DB: database,
    REEF_EMBED_TOKEN: process.env.REEF_EMBED_TOKEN || process.env.OPENROUTER_API_KEY || "",
    // A filter with a misspelled attribute is an error while Shoal is developed, and finds nothing in production. The released Reef knows neither.
    REEF_EXTENSIONS: process.env.REEF_EXTENSIONS ?? (process.env.NODE_ENV === "production" ? "max-distance" : "max-distance,strict-filters"),
    // More threads per query slow a single Reef process down when queries overlap.
    OPENBLAS_NUM_THREADS: process.env.OPENBLAS_NUM_THREADS || "1",
  },
});
reef.on("error", error => {
  console.error(`Could not start ${python}: ${error.message}. Create .venv in the folder of Reef as described in the README, or set REEF_PYTHON.`);
  process.exitCode = 1;
});
reef.on("exit", code => { process.exitCode = code ?? 0; });
for (const signal of ["SIGINT", "SIGTERM"] as const) process.on(signal, () => reef.kill(signal));
