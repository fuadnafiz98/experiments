/** What administrators can ask about the index and start on it. None of it returns a text. */
import type { DatabaseSync } from "node:sqlite";
import { record } from "./audit";
import { exportNamespaces, makeBackup, makeIncrementalBackup } from "./backups";
import { capabilities } from "./capabilities";
import type { Id, NamespacePage, NamespaceStatus, QueryExplanation, SearchScope, StoredNamespace } from "./contract";
import { searchWords } from "./highlight";
import { rankedText } from "./query-syntax";
import { namespacesOf } from "./index-schema";
import { messageNamespace, sandboxNamespace, scopeOf, textAttribute } from "./namespaces";
import { type OperationKind, type Progress, startOperation } from "./operations";
import { rebuildIndex } from "./rebuild";
import { readingWithVectors } from "./providers";
import { reef } from "./reef";
import { RequestError } from "./route";
import { routeOf, routes } from "./routing";
import { scopedVectors, viewerFilter, viewerFor, within } from "./scoped";
import { searchTyped } from "./search";
import { understand } from "./search-box";
import { publicChannelIds, yearsIn } from "./store";

const once = { maxRetries: 0 } as const;

type Metadata = Awaited<ReturnType<ReturnType<ReturnType<typeof reef>["namespace"]>["metadata"]>> & { branching?: { parent: string } };

export const namespaceStatus = (namespace: string, metadata: Metadata): NamespaceStatus => ({
  namespace, documents: metadata.approx_row_count, bytes: metadata.approx_logical_bytes, indexStatus: metadata.index.status,
  // The released Reef only says how many bytes are left.
  waitingRows: "unindexed_rows" in metadata.index ? metadata.index.unindexed_rows : null,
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

const liveParts = async (db: DatabaseSync): Promise<string[]> =>
  [...new Set((await liveNamespaces(db)).flatMap(name => { const { open, sealed } = routeOf(db, name); return [open, ...sealed ? [sealed] : []]; }))];

/** On the global object, because Next.js loads this module once per bundle. */
const shared = globalThis as { shoalHintedAt?: number };
/** People open the search more often than an index falls out of memory. */
const hintEveryMs = 30_000;

/**
 * Tells Reef that somebody is about to search, so that it loads the index while they type. Nobody waits for it. The released Reef reads
 * every row before it answers a hint and keeps others waiting meanwhile, so it gets none.
 */
export async function hintWarm(db: DatabaseSync): Promise<boolean> {
  if (Date.now() - (shared.shoalHintedAt ?? 0) < hintEveryMs) return false;
  shared.shoalHintedAt = Date.now();
  try {
    if (!(await capabilities()).fromIndex) return false;
    await Promise.all((await liveParts(db)).map(name => reef().namespace(name).hintCacheWarm({}, once)));
    return true;
  } catch (error) {
    // The search that follows says what is wrong.
    console.error("Reef was not told to warm up", error instanceof Error ? error.message : error);
    return false;
  }
}

/** Asks Reef to read every live namespace into memory, so that the first search of the day is not a slow one. */
export async function warmIndex(db: DatabaseSync, report: (progress: Progress) => void): Promise<Record<string, unknown>> {
  const names = await liveParts(db);
  const milliseconds: Record<string, number> = {};
  report({ total: names.length, done: 0 });
  for (const [index, name] of names.entries()) {
    report({ stage: `Reading ${name}`, done: index });
    const started = performance.now();
    await reef().namespace(name).hintCacheWarm({}, once);
    milliseconds[name] = Math.round(performance.now() - started);
  }
  report({ stage: "", done: names.length });
  // A newer Reef answers at once and goes on in the background, so the times say nothing.
  return (await capabilities()).fromIndex ? { accepted: names.length } : { milliseconds };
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

/**
 * How Reef runs a search, as somebody typed it: the search is run again for the person who asks, and a newer Reef says for each of its
 * requests how it found the rows, and why it read all of them if it did. The released one only has a plan for the general case. That
 * is asked for as the search itself would be: with the same reading of what was typed, only the channels that are left of those the
 * person can read, and only the namespaces that have something of them. A search that nothing can match has no plan.
 */
export async function explainSearch(db: DatabaseSync, personId: Id, { query, scope }: { query: string; scope: SearchScope }): Promise<QueryExplanation & { notices: string[] }> {
  const viewer = { ...viewerFor(db, personId), explains: true };
  const typed = { query, scope, mode: "hybrid", sort: "relevance", limit: 20 } as const;
  const { request, impossible } = understand(db, viewer, typed);
  const reader = within(viewer, request.channelIds);
  const text = rankedText(request.query, request.conditions);
  const attribute = textAttribute[scope];
  const words = searchWords(text).join(" ") || text;
  const plans: QueryExplanation["plans"] = [];
  const publicIds = publicChannelIds(db);
  const years = new Set(yearsIn(db, reader.channelIds).map(messageNamespace));
  if (!impossible && words && reader.channelIds.length && !(await capabilities()).fromIndex) for (const name of await namespacesOf(db, scope)) {
    if (scope === "messages" && !years.has(name)) continue;
    const { open, sealed } = routeOf(db, name);
    const inOpen = sealed ? reader.channelIds.filter(id => publicIds.has(id)) : reader.channelIds;
    const inSealed = sealed ? reader.channelIds.filter(id => !publicIds.has(id)) : [];
    for (const [part, channelIds] of [[open, inOpen], [sealed, inSealed]] as const) {
      if (!part || !channelIds.length) continue;
      // A plan has no rows, so there is nothing to check afterwards.
      const filters = viewerFilter({ ...reader, channelIds });
      const explain = async (request: string, rank: ["BM25", string] | ["ANN", ["Embed", string]]) => {
        const { plan_text: plan } = await reef().namespace(part).explainQuery({ rank_by: [attribute, ...rank] as never, limit: 20, filters }, once);
        plans.push({ namespace: part, request, plan: plan ?? "Reef gave no plan." });
      };
      await explain("Words", ["BM25", words]);
      await explain("Meaning", ["ANN", ["Embed", text]]);
    }
  }
  const { reef: calls, tookMs, notices = [] } = await searchTyped(db, viewer, typed, { facets: false, correct: false, wordsInstead: true });
  return { plans, reef: calls, tookMs, notices };
}

export type AdministratorWork = Exclude<OperationKind, "schema">;

export function startWork(db: DatabaseSync, personId: Id, kind: AdministratorWork): { operation: number; finished: Promise<void> } {
  const work = {
    rebuild: { label: "Rebuild the index", run: async (report: (progress: Progress) => void) => ({ ...await rebuildIndex(db, report) }) },
    warm: { label: "Load the index into memory", run: (report: (progress: Progress) => void) => warmIndex(db, report) },
    recall: { label: "Measure recall", run: (report: (progress: Progress) => void) => measureRecall(db, personId, report) },
    backup: { label: "Back up", run: async (report: (progress: Progress) => void) => { const made = await makeBackup(db, report); record(db, personId, "backup made", null, { bytes: Number(made.bytes) }); return made; } },
    incremental: { label: "Back up what is new", run: async (report: (progress: Progress) => void) => { const made = await makeIncrementalBackup(db, report); record(db, personId, "incremental backup made", null, { bytes: made.newBytes }); return { ...made }; } },
    export: { label: "Export the namespaces", run: async (report: (progress: Progress) => void) => { const made = await exportNamespaces(db, report); record(db, personId, "index exported", null, { bytes: made.bytes }); return { ...made }; } },
  }[kind];
  const { id, finished } = startOperation(db, { kind, label: work.label, personId }, work.run);
  return { operation: id, finished };
}
