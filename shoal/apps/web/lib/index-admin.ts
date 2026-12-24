/** What administrators can ask about the index and start on it. None of it returns a text. */
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, readdirSync, renameSync, rmSync, statSync } from "node:fs";
import path from "node:path";
import type { DatabaseSync } from "node:sqlite";
import { record } from "./audit";
import type { Id, NamespacePage, NamespaceStatus, QueryExplanation, SearchScope, StoredNamespace } from "./contract";
import { databasePath } from "./db";
import { searchWords } from "./highlight";
import { namespacesOf } from "./index-schema";
import { sandboxNamespace, scopeOf, textAttribute } from "./namespaces";
import { OperationError, type Progress, startOperation } from "./operations";
import { rebuildIndex } from "./rebuild";
import { readingWithVectors } from "./providers";
import { reef } from "./reef";
import { RequestError } from "./route";
import { routeOf, routes } from "./routing";
import { scopedVectors, viewerFilter, viewerFor } from "./scoped";
import { search } from "./search";
import { publicChannelIds } from "./store";

const once = { maxRetries: 0 } as const;

type Metadata = Awaited<ReturnType<ReturnType<ReturnType<typeof reef>["namespace"]>["metadata"]>> & { branching?: { parent: string } };

export const namespaceStatus = (namespace: string, metadata: Metadata): NamespaceStatus => ({
  namespace, documents: metadata.approx_row_count, bytes: metadata.approx_logical_bytes, indexStatus: metadata.index.status,
  lastWriteMs: metadata.last_write_at ? Date.parse(metadata.last_write_at) : null,
});

/** One page of the namespaces in Reef whose name starts with `prefix`, each with its size and what Shoal uses it for. */
export async function listNamespaces(db: DatabaseSync, { prefix = "shoal-", cursor, pageSize = 10 }: { prefix?: string; cursor?: string; pageSize?: number }): Promise<NamespacePage> {
  if (!prefix.startsWith("shoal-")) throw new RequestError(400, "The namespaces of Shoal start with shoal-.");
  const page = await reef().namespaces({ prefix, cursor, page_size: pageSize }, once);
  const uses = new Map<string, Pick<StoredNamespace, "use" | "holds">>();
  const known = routes(db);
  for (const { name, open, sealed } of known) {
    uses.set(open, { use: name === sandboxNamespace ? "sandbox" : "live", holds: name });
    if (sealed) uses.set(sealed, { use: name === sandboxNamespace ? "sandbox" : "live, encrypted", holds: name });
  }
  for (const { name, open, sealed } of db.prepare("SELECT name, open, sealed FROM index_builds").all() as { name: string; open: string; sealed: string | null }[]) for (const part of [open, sealed]) if (part) uses.set(part, { use: "being built", holds: name });
  const replaced = new Set((db.prepare("SELECT value FROM index_jobs, json_each(index_jobs.work, '$.namespaces')").all() as { value: string }[]).map(({ value }) => value));
  const useOf = (name: string): Pick<StoredNamespace, "use" | "holds"> => {
    if (uses.has(name)) return uses.get(name)!;
    if (replaced.has(name)) return { use: "replaced", holds: "" };
    // An index from before Shoal kept a list of its namespaces.
    try { return known.some(({ name: listed }) => listed === name) ? { use: "replaced", holds: "" } : { use: "live", holds: (scopeOf(name), name) }; } catch { return { use: "unknown", holds: "" }; }
  };
  const namespaces: StoredNamespace[] = [];
  for (const { id } of page.namespaces) {
    // It may have been deleted since the list was read.
    const metadata = await reef().namespace(id).metadata({}, once).catch(error => { if ((error as { status?: number }).status === 404) return null; throw error; }) as Metadata | null;
    if (metadata) namespaces.push({ ...namespaceStatus(id, metadata), ...useOf(id), parent: metadata.branching?.parent ?? null });
  }
  return { namespaces, nextCursor: page.next_cursor ?? null };
}

const liveNamespaces = async (db: DatabaseSync): Promise<string[]> => {
  const names: string[] = [];
  for (const scope of ["messages", "threads", "memory", "documents"] as const) names.push(...await namespacesOf(db, scope));
  return names;
};

/** Asks Reef to read every live namespace into memory, so that the first search of the day is not a slow one. */
export async function warmIndex(db: DatabaseSync, report: (progress: Progress) => void): Promise<Record<string, unknown>> {
  const names = [...new Set((await liveNamespaces(db)).flatMap(name => { const { open, sealed } = routeOf(db, name); return [open, ...sealed ? [sealed] : []]; }))];
  const milliseconds: Record<string, number> = {};
  report({ total: names.length, done: 0 });
  for (const [index, name] of names.entries()) {
    report({ stage: `Reading ${name}`, done: index });
    const started = performance.now();
    await reef().namespace(name).hintCacheWarm({}, once);
    milliseconds[name] = Math.round(performance.now() - started);
  }
  report({ stage: "", done: names.length });
  return { milliseconds };
}

/** Rows whose vectors are looked up again, per namespace. */
const recallSamples = 10;
const recallDepth = 10;

/**
 * How many of the ten nearest rows a vector search finds, compared with a full scan. Reef draws samples itself only from an
 * attribute named "vector". Shoal's vectors are generated and named after their text, so it takes some and asks about each, with the
 * filter that searches have. Encrypted namespaces are left out: Reef has no vector index for them and always does a full scan.
 */
export async function measureRecall(db: DatabaseSync, personId: Id, report: (progress: Progress) => void): Promise<Record<string, unknown>> {
  const viewer = readingWithVectors(viewerFor(db, personId));
  const publicIds = publicChannelIds(db);
  const names = await liveNamespaces(db);
  const recall: Record<string, number | null> = {};
  report({ total: names.length, done: 0 });
  for (const [index, name] of names.entries()) {
    report({ stage: `Comparing ${name} with a full scan`, done: index });
    const { open, sealed } = routeOf(db, name);
    const reader = sealed ? { ...viewer, channelIds: viewer.channelIds.filter(id => publicIds.has(id)) } : viewer;
    const attribute = `embed_${textAttribute[scopeOf(name)]}`;
    const vectors = await scopedVectors([], reader, name, attribute, recallSamples);
    let sum = 0;
    // By default the SDK asks for an operation and looks a second later whether it is done. Reef needs milliseconds.
    for (const vector of vectors) sum += (await reef().namespace(open).recall({ num: 1, top_k: recallDepth, rank_by: [attribute, "ANN", vector], filters: viewerFilter(reader) }, { ...once, headers: { prefer: null } })).avg_recall;
    recall[name] = vectors.length ? sum / vectors.length : null;
  }
  report({ stage: "", done: names.length });
  return { recall, samples: recallSamples, depth: recallDepth };
}

/** How Reef runs a search: its plan for each request, and the same search really run for the person who asks. */
export async function explainSearch(db: DatabaseSync, personId: Id, { query, scope }: { query: string; scope: SearchScope }): Promise<QueryExplanation> {
  const viewer = viewerFor(db, personId);
  // A plan has no rows, so there is nothing to check afterwards.
  const filters = viewerFilter(viewer);
  const attribute = textAttribute[scope];
  const words = searchWords(query).join(" ") || query;
  const plans: QueryExplanation["plans"] = [];
  for (const name of await namespacesOf(db, scope)) {
    const { open, sealed } = routeOf(db, name);
    for (const part of [open, ...sealed ? [sealed] : []]) {
      const explain = async (request: string, rank: ["BM25", string] | ["ANN", ["Embed", string]]) => {
        const { plan_text: plan } = await reef().namespace(part).explainQuery({ rank_by: [attribute, ...rank] as never, limit: 20, filters }, once);
        plans.push({ namespace: part, request, plan: plan ?? "Reef gave no plan." });
      };
      await explain("Words", ["BM25", words]);
      await explain("Meaning", ["ANN", ["Embed", query]]);
    }
  }
  const { reef: calls, tookMs } = await search(db, viewer, { query, scope, mode: "hybrid", sort: "relevance", limit: 20 }, { facets: false, correct: false, wordsInstead: true });
  return { plans, reef: calls, tookMs };
}

/** The checkout of Reef next to Shoal, when Reef runs on this machine from its own database file. Its API has no request for a backup. */
export function localReef(): { python: string; folder: string; database: string } | null {
  const data = path.dirname(databasePath());
  const root = path.dirname(data);
  const folder = [path.resolve(root, "../reef"), path.resolve(process.cwd(), "../reef"), path.resolve(process.cwd(), "../../../reef")].find(candidate => existsSync(path.join(candidate, "reef", "backup.py")));
  const database = path.resolve(process.env.REEF_DB || path.join(data, "reef.sqlite3"));
  if (!folder || !existsSync(database)) return null;
  const virtual = path.join(folder, ".venv", "bin", "python");
  return { folder, database, python: process.env.REEF_PYTHON || (existsSync(virtual) ? virtual : "python3") };
}

export const backupFolder = (): string => process.env.SHOAL_BACKUPS ? path.resolve(process.env.SHOAL_BACKUPS) : path.join(path.dirname(databasePath()), "backups");

/** Copies the app database and Reef's into a new folder. Both copies are consistent, and people can go on writing. */
export async function makeBackup(db: DatabaseSync, report: (progress: Progress) => void): Promise<Record<string, unknown>> {
  const local = localReef();
  if (!local) throw new OperationError("Reef does not run from a database file on this machine. Make the backup where it runs.");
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

function run(command: string, values: string[], cwd: string, environment: Record<string, string>): Promise<void> {
  return new Promise((resolve, reject) => {
    const child = spawn(command, values, { cwd, env: { ...process.env, ...environment }, stdio: ["ignore", "ignore", "pipe"] });
    let problem = "";
    child.stderr.on("data", (chunk: Buffer) => { problem = (problem + chunk.toString()).slice(-2_000); });
    child.on("error", reject);
    child.on("exit", code => {
      if (code === 0) return resolve();
      console.error("The backup of Reef failed", problem);
      reject(new OperationError("Reef's backup command failed. The log of the web app has the reason."));
    });
  });
}

export type AdministratorWork = "rebuild" | "backup" | "recall" | "warm";

export function startWork(db: DatabaseSync, personId: Id, kind: AdministratorWork): { operation: number; finished: Promise<void> } {
  const work = {
    rebuild: { label: "Rebuild the index", run: async (report: (progress: Progress) => void) => ({ ...await rebuildIndex(db, report) }) },
    warm: { label: "Load the index into memory", run: (report: (progress: Progress) => void) => warmIndex(db, report) },
    recall: { label: "Measure recall", run: (report: (progress: Progress) => void) => measureRecall(db, personId, report) },
    backup: { label: "Back up", run: async (report: (progress: Progress) => void) => { const made = await makeBackup(db, report); record(db, personId, "backup made", null, { bytes: Number(made.bytes) }); return made; } },
  }[kind];
  const { id, finished } = startOperation(db, { kind, label: work.label, personId }, work.run);
  return { operation: id, finished };
}
