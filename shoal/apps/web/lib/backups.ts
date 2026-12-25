/** Copies of both databases, and exports of the index. They run commands of Reef, so they need Reef on this machine. */
import { spawn } from "node:child_process";
import { chmodSync, existsSync, mkdirSync, readdirSync, renameSync, rmSync, statSync } from "node:fs";
import path from "node:path";
import type { DatabaseSync } from "node:sqlite";
import { databasePath } from "./db";
import { sandboxNamespace } from "./namespaces";
import { OperationError, type Progress } from "./operations";
import { hasReefCommand, reefFolder, reefPython } from "./reef-folder";
import { routes } from "./routing";

/** The checkout of Reef that Shoal uses, when Reef runs on this machine from its own database file. Its API has no request for a backup. */
export function localReef(): { python: string; folder: string; database: string } | null {
  const data = path.dirname(databasePath());
  const folder = reefFolder();
  const database = path.resolve(process.env.REEF_DB || path.join(data, "reef.sqlite3"));
  if (!folder || !existsSync(database)) return null;
  return { folder, database, python: reefPython(folder) };
}

export const backupFolder = (): string => process.env.SHOAL_BACKUPS ? path.resolve(process.env.SHOAL_BACKUPS) : path.join(path.dirname(databasePath()), "backups");

function requireLocal(command?: string): { python: string; folder: string; database: string } {
  const local = localReef();
  if (!local) throw new OperationError("Reef does not run from a database file on this machine. Make the backup where it runs.");
  if (command && !hasReefCommand(local.folder, command)) throw new OperationError("This version of Reef has no command for it.");
  return local;
}

/** Whether the Reef on this machine has a command. The released one has only the full backup. */
export const canRun = (command: string): boolean => { const local = localReef(); return local !== null && hasReefCommand(local.folder, command); };

/** Copies the app database and Reef's into a new folder. Both copies are consistent, and people can go on writing. */
export async function makeBackup(db: DatabaseSync, report: (progress: Progress) => void): Promise<Record<string, unknown>> {
  const local = requireLocal();
  const name = new Date().toISOString().replace(/[:.]/g, "-");
  const folder = path.join(backupFolder(), name);
  // The app database has the passphrases as hashes and everything that was ever written, so nobody else on the machine may read it.
  mkdirSync(`${folder}.partial`, { recursive: true, mode: 0o700 });
  try {
    report({ total: 2, done: 0, stage: "Copying the app database" });
    db.prepare("VACUUM INTO ?").run(path.join(`${folder}.partial`, "shoal.db"));
    report({ done: 1, stage: "Copying and checking the Reef database" });
    await run(local.python, ["-m", "reef.backup", "--output", path.join(`${folder}.partial`, "reef.sqlite3")], local.folder, { REEF_DB: local.database });
    renameSync(`${folder}.partial`, folder);
  } catch (error) {
    rmSync(`${folder}.partial`, { recursive: true, force: true });
    throw error;
  }
  report({ done: 2, stage: "" });
  return { name, bytes: readdirSync(folder).reduce((sum, file) => sum + statSync(path.join(folder, file)).size, 0) };
}

/** Runs a command of Reef and returns what it printed. */
function run(command: string, values: string[], cwd: string, environment: Record<string, string>): Promise<string> {
  return new Promise((resolve, reject) => {
    const child = spawn(command, values, { cwd, env: { ...process.env, ...environment }, stdio: ["ignore", "pipe", "pipe"] });
    let printed = "";
    let problem = "";
    child.stdout.on("data", (chunk: Buffer) => { printed = (printed + chunk.toString()).slice(-10_000); });
    child.stderr.on("data", (chunk: Buffer) => { problem = (problem + chunk.toString()).slice(-2_000); });
    child.on("error", reject);
    child.on("exit", code => {
      if (code === 0) return resolve(printed);
      console.error("A command of Reef failed", problem);
      reject(new OperationError("Reef's command failed. The log of the web app has the reason."));
    });
  });
}

/** Backups that are kept. The pieces that only older ones need are deleted. */
const keptBackups = 48;

export interface IncrementalBackup { name: string; newBytes: number; bytes: number }

/**
 * Adds a backup to the folder `incremental`. Reef's database is cut into pieces there, and a backup writes only those that no earlier one
 * has. The app database is small and is copied whole, under the name of the same backup.
 */
export async function makeIncrementalBackup(db: DatabaseSync, report: (progress: Progress) => void): Promise<IncrementalBackup> {
  const local = requireLocal("chunkstore");
  const folder = path.join(backupFolder(), "incremental");
  const copies = path.join(folder, "app");
  mkdirSync(copies, { recursive: true, mode: 0o700 });
  // Another program may have made the folder.
  chmodSync(folder, 0o700);
  const partial = path.join(copies, "partial.db");
  rmSync(partial, { force: true });
  try {
    report({ total: 2, done: 0, stage: "Copying the app database" });
    // First, because the index may know more than the app, but not less.
    db.prepare("VACUUM INTO ?").run(partial);
    report({ done: 1, stage: "Writing the new pieces of the Reef database" });
    const printed = await run(local.python, ["-m", "reef.chunkstore", "backup", folder], local.folder, { REEF_DB: local.database });
    const [, manifest, bytes] = printed.match(/([^/\\\s]+)\.json: (\d+) bytes/) ?? [];
    if (!manifest) throw new OperationError("Reef did not say what it wrote.");
    renameSync(partial, path.join(copies, `${manifest}.db`));
    await run(local.python, ["-m", "reef.chunkstore", "prune", folder, "--keep", String(keptBackups)], local.folder, { REEF_DB: local.database });
    const kept = new Set(readdirSync(path.join(folder, "manifests")).map(file => path.parse(file).name));
    for (const file of readdirSync(copies)) if (!kept.has(path.parse(file).name)) rmSync(path.join(copies, file));
    report({ done: 2, stage: "" });
    const size = statSync(path.join(copies, `${manifest}.db`)).size;
    return { name: manifest, newBytes: Number(bytes) + size, bytes: statSync(local.database).size + size };
  } finally {
    rmSync(partial, { force: true });
  }
}

export interface IndexExport { name: string; namespaces: number; leftOut: number; bytes: number }

/**
 * Writes every live namespace into a file of its own, one row per line, which Reef can load again under any name. An export has the texts
 * in clear, so encrypted namespaces are left out: whoever chose a key for them does not expect a readable copy.
 */
export async function exportNamespaces(db: DatabaseSync, report: (progress: Progress) => void): Promise<IndexExport> {
  const local = requireLocal("export");
  const live = routes(db).filter(({ name }) => name !== sandboxNamespace);
  if (!live.length) throw new OperationError("Nothing is indexed yet.");
  const name = `export-${new Date().toISOString().replace(/[:.]/g, "-")}`;
  const folder = path.join(backupFolder(), name);
  mkdirSync(`${folder}.partial`, { recursive: true, mode: 0o700 });
  let bytes = 0;
  try {
    report({ total: live.length, done: 0 });
    for (const [index, { open }] of live.entries()) {
      report({ stage: `Writing ${open}`, done: index });
      const file = path.join(`${folder}.partial`, `${open}.ndjson`);
      await run(local.python, ["-m", "reef.export", "dump", "--output", file, open], local.folder, { REEF_DB: local.database });
      chmodSync(file, 0o600);
      bytes += statSync(file).size;
    }
    renameSync(`${folder}.partial`, folder);
  } catch (error) {
    rmSync(`${folder}.partial`, { recursive: true, force: true });
    throw error;
  }
  report({ done: live.length, stage: "" });
  return { name, namespaces: live.length, leftOut: live.filter(({ sealed }) => sealed).length, bytes };
}
