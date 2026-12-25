/**
 * Every write to Reef. The rows are built from the app database when they are sent, never earlier, so a write that had to wait
 * carries what is true by then.
 */
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import type { NamespaceWriteParams, NamespaceWriteResponse, Row } from "@turbopuffer/turbopuffer/resources/namespaces";
import type { DatabaseSync } from "node:sqlite";
import { channelSettings, messageFacts, storedThreads } from "./changes";
import type { Id, ReefCall, SearchScope } from "./contract";
import { schemaFor } from "./index-options";
import { documentRows, memoryRow, messageNamespace, messageRow, sandboxNamespace, scopeOf, textAttribute, threadRow } from "./namespaces";
import { embedsPrivateText } from "./providers";
import { measured, reef } from "./reef";
import { buildOf, type Route, saveRoute, sealedKeyName, sealedName, storedRoute } from "./routing";
import * as store from "./store";

/** Reef embeds at most 256 texts per write by default. */
export const batchRows = 256;
/** The most rows that Reef changes in one patch by filter. */
const patchedRows = 50_000;

/** Who a write is for. They are told how many rows of their own channel it had, because a new record can change others in channels that they may not read. */
export interface Asker { id: Id; channelId: Id | null }
type Write = Omit<NamespaceWriteParams, "namespace">;

/**
 * Reef embeds every text that comes without a vector. Text that must not reach the embedding model therefore gets this one, which
 * means nothing. Vector searches leave those channels out (`readingWithVectors`), words find their text as before.
 */
const placeholder = (): number[] => Array.from({ length: Number(process.env.REEF_EMBED_DIMS) || 512 }, (_, index) => index ? 0 : 1);

const withheld = (scope: SearchScope, rows: Row[], open: Set<Id>): Row[] =>
  embedsPrivateText() ? rows : rows.map(row => open.has(String(row.channel_id)) ? row : { ...row, [`embed_${textAttribute[scope]}`]: placeholder() });

export async function namespaceExists(name: string): Promise<boolean> {
  return (await reef().namespaces({ prefix: name })).namespaces.some(namespace => namespace.id === name);
}

/**
 * Creates both parts of a namespace without rows. Reef takes the key only at that moment, so the first private row must not find the
 * encrypted part missing, and searches ask both parts even if only one has rows.
 */
export async function createParts(db: DatabaseSync, scope: SearchScope, { open, sealed }: Route): Promise<void> {
  const key = sealedKeyName();
  for (const name of [open, ...sealed ? [sealed] : []]) {
    if (await namespaceExists(name)) continue;
    await reef().namespace(name).write({
      create_namespace: true, distance_metric: "cosine_distance", schema: { id: "string", ...schemaFor(db, scope) }, ...(name === sealed && key ? { encryption: { mode: "customer-managed", key_name: key } } : {}),
    }, { maxRetries: 0 });
  }
}

/** The first write to a namespace decides whether private channels get an encrypted part. An index that exists already stays as it is until it is rebuilt. */
async function prepared(db: DatabaseSync, name: string): Promise<Route> {
  const known = storedRoute(db, name);
  if (known) return known;
  const route: Route = { open: name, sealed: sealedKeyName() && !await namespaceExists(name) ? sealedName(name) : null };
  if (route.sealed) await createParts(db, scopeOf(name), route);
  saveRoute(db, name, route);
  return route;
}

/** An empty namespace is found empty. A missing one is reported as a missing index. */
export const createEmpty = async (db: DatabaseSync, name: string): Promise<void> => createParts(db, scopeOf(name), await prepared(db, name));

const parts = (route: Route) => [{ name: route.open, sealed: false }, ...route.sealed ? [{ name: route.sealed, sealed: true }] : []];

/** Sends a write to one part. The part of a rebuild in progress gets it too, but only the live one is shown to people. */
async function send(calls: ReefCall[], name: string, target: { name: string; sealed: boolean }, write: Write, what: { description: string; rows: number }, asker?: Asker, live = true): Promise<NamespaceWriteResponse> {
  // An encrypted namespace that is gone must not come back as an open one.
  const params: Write = target.sealed ? { ...write, create_namespace: false } : write;
  // `write` has six retries of its own, whatever the client says. The queue knows better when to try again.
  const run = () => reef().namespace(target.name).write(params, { maxRetries: 0 });
  if (!live) return run();
  return measured(calls, { namespace: name, operation: "write", description: what.description }, run, result => ({ value: result, rows: what.rows }), asker && { id: asker.id, showsWork: false });
}

/** Older rows never replace newer ones, also when two processes write at the same time or a repeated request arrives late. */
const notOlder: Filter = ["Or", [["revision", "Lte", { $ref_new: "revision" }], ["revision", "Eq", null]]];
const hasRevision = (scope: SearchScope) => scope === "messages" || scope === "memory";

async function upsertInto(db: DatabaseSync, calls: ReefCall[], name: string, route: Route, rows: Row[], asker: Asker | undefined, live: boolean, moved = false): Promise<void> {
  const scope = scopeOf(name);
  const open = store.publicChannelIds(db);
  for (const part of parts(route)) {
    const own = route.sealed ? rows.filter(row => open.has(String(row.channel_id)) !== part.sealed) : rows;
    // A thread that moved between a public and a private channel leaves the part it was in.
    const elsewhere = moved && route.sealed ? rows.filter(row => !own.includes(row)).map(({ id }) => id) : [];
    if (elsewhere.length) await send(calls, name, part, { deletes: elsewhere }, { description: `delete ${elsewhere.length} ${scope}`, rows: elsewhere.length }, asker, live);
    for (let i = 0; i < own.length; i += batchRows) {
      const batch = own.slice(i, i + batchRows);
      const counted = asker?.channelId ? batch.filter(row => row.channel_id === asker.channelId).length : batch.length;
      await send(calls, name, part, {
        distance_metric: "cosine_distance", schema: schemaFor(db, scope), upsert_rows: withheld(scope, batch, open), ...(hasRevision(scope) ? { upsert_condition: notOlder } : {}),
      }, { description: `upsert ${counted} ${scope}`, rows: counted }, asker, live);
    }
  }
}

/** The live namespace and, during a rebuild, its successor. */
async function everywhere(db: DatabaseSync, name: string, work: (route: Route, live: boolean) => Promise<void>): Promise<void> {
  await work(await prepared(db, name), true);
  const build = buildOf(db, name);
  if (build) await work(build, false);
}

export const upsertRows = (db: DatabaseSync, name: string, rows: Row[], calls: ReefCall[] = [], asker?: Asker, moved = false): Promise<void> =>
  rows.length ? everywhere(db, name, (route, live) => upsertInto(db, calls, name, route, rows, asker, live, moved)) : Promise.resolve();

export const upsertIntoBuild = (db: DatabaseSync, name: string, build: Route, rows: Row[]): Promise<void> => upsertInto(db, [], name, build, rows, undefined, false);

/** The rows that the app has for these ids now, as they belong into the index. What was removed, archived or never existed is missing. */
export function currentRows(db: DatabaseSync, name: string, ids: Id[]): Row[] {
  const scope = scopeOf(name);
  const listed = JSON.stringify(ids);
  const wanted = scope === "documents" ? ids : (db.prepare(`SELECT id FROM ${scope} WHERE id IN (SELECT value FROM json_each(?)) AND ${name === sandboxNamespace ? "1" : store.searchable[scope]}`).all(listed) as { id: Id }[]).map(({ id }) => id);
  if (scope === "messages") {
    const facts = messageFacts(db, wanted);
    return [...store.messagesByIds(db, wanted).values()].map(message => messageRow(message, facts.get(message.id)));
  }
  if (scope === "threads") return storedThreads(db, wanted).map(threadRow);
  if (scope === "memory") return [...store.memoryByIds(db, wanted).values()].map(memoryRow);
  return wanted.flatMap(id => { const document = store.sharedDocument(db, id); return document && !channelSettings(db, document.channelId)?.archivedTs ? documentRows(document) : []; });
}

/** One thing that Reef has to be told. It names rows and never carries their texts. */
export type Work =
  | { type: "rows"; ids: Id[]; moved?: boolean }
  | { type: "attributes"; ids: Id[]; attributes: string[] }
  /** Writes the present name of a channel into its messages of one month. */
  | { type: "channel name"; channelId: Id; month: string }
  /** Writes the present channel of a thread into its rows. */
  | { type: "thread channel"; threadId: Id }
  /** `moved` says that they may have to go to the encrypted part. Otherwise only their channel changes. */
  | { type: "documents moved"; documentIds: Id[]; moved: boolean }
  /** `channelId` is given when the whole channel leaves the index. Nothing happens if it is back by then. */
  | { type: "delete"; filter: Filter; channelId?: Id }
  | { type: "drop"; namespaces: string[] };

export async function runWork(db: DatabaseSync, name: string, work: Work, calls: ReefCall[], asker?: Asker): Promise<void> {
  if (work.type === "drop") {
    for (const old of work.namespaces) if (await namespaceExists(old)) await reef().namespace(old).deleteAll();
    return;
  }
  // The sandbox is gone once nothing is left to review, see drafts.ts.
  if (name === sandboxNamespace && !storedRoute(db, name)) return;
  const scope = scopeOf(name);
  switch (work.type) {
    case "rows": {
      const rows = currentRows(db, name, work.ids);
      const found = new Set(rows.map(({ id }) => id));
      const gone = work.ids.filter(id => !found.has(id));
      await upsertRows(db, name, rows, calls, asker, work.moved);
      if (gone.length && scope !== "documents") await toAllParts(db, calls, name, { deletes: gone }, { description: `delete ${gone.length} ${scope}`, rows: gone.length }, asker);
      return;
    }
    case "attributes": {
      const rows = currentRows(db, name, work.ids);
      const patches = rows.map(row => Object.fromEntries(["id", "revision", ...work.attributes].flatMap(attribute => attribute in row ? [[attribute, row[attribute]]] : [])) as Row);
      if (!patches.length) return;
      await toAllParts(db, calls, name, { patch_rows: patches, ...(hasRevision(scope) ? { patch_condition: notOlder } : {}) },
        { description: `patch ${work.attributes.join(", ")} of ${patches.length} ${scope}`, rows: patches.length }, asker);
      return;
    }
    case "channel name": {
      const channel = channelSettings(db, work.channelId);
      if (!channel) return;
      const outdated: Filter = ["Or", [["channel_name", "NotEq", channel.name], ["channel_name", "Eq", null]]];
      await patchWhere(db, calls, name, ["And", [["channel_id", "Eq", work.channelId], ["month", "Eq", work.month], outdated]], { channel_name: channel.name }, asker);
      return;
    }
    case "thread channel": {
      const root = store.message(db, work.threadId);
      const channel = root && channelSettings(db, root.channelId);
      if (!channel) return;
      const own: Filter = scope === "threads" ? ["id", "Eq", work.threadId] : ["Or", [["thread_id", "Eq", work.threadId], ["id", "Eq", work.threadId]]];
      await patchWhere(db, calls, name, own, { channel_id: channel.id, ...(scope === "messages" ? { channel_name: channel.name } : {}) }, asker);
      return;
    }
    case "documents moved": {
      if (work.moved) return upsertRows(db, name, currentRows(db, name, work.documentIds), calls, asker, true);
      for (const id of work.documentIds) {
        const document = store.sharedDocument(db, id);
        if (document) await patchWhere(db, calls, name, ["document_id", "Eq", id], { channel_id: document.channelId }, asker);
      }
      return;
    }
    case "delete": {
      const channel = work.channelId === undefined ? undefined : channelSettings(db, work.channelId);
      if (channel && !channel.archivedTs) return;
      await toAllParts(db, calls, name, { delete_by_filter: work.filter }, { description: `delete ${scope} by filter`, rows: 0 }, asker);
    }
  }
}

/** Rows that a write may concern can be in either part, and a part ignores the ids and filters that it has nothing for. */
async function toAllParts(db: DatabaseSync, calls: ReefCall[], name: string, write: Write, what: { description: string; rows: number }, asker?: Asker): Promise<void> {
  await everywhere(db, name, async (route, live) => { for (const part of parts(route)) await ignoringMissing(() => send(calls, name, part, write, what, asker, live)); });
}

/** Nothing has to be deleted or patched in a namespace that has no rows yet. */
async function ignoringMissing<T>(work: () => Promise<T>): Promise<T | undefined> {
  try {
    return await work();
  } catch (error) {
    if ((error as { status?: number }).status === 404) return undefined;
    throw error;
  }
}

async function patchWhere(db: DatabaseSync, calls: ReefCall[], name: string, filters: Filter, patch: Record<string, string>, asker?: Asker): Promise<void> {
  const attributes = Object.keys(patch).join(", ");
  await everywhere(db, name, async (route, live) => {
    for (const part of parts(route)) await ignoringMissing(async () => {
      // Reef stops after its limit and says that rows are left. The filter then no longer matches those that are done.
      for (let left = true; left;) {
        const answer = await send(calls, name, part, { patch_by_filter: { filters, patch }, patch_by_filter_allow_partial: true }, { description: `patch ${attributes} by filter`, rows: 0 }, asker, live);
        left = answer.rows_remaining === true && answer.rows_affected >= patchedRows;
        const last = calls.at(-1);
        if (live && last) last.rows = answer.rows_affected;
      }
    });
  });
}

/** The namespaces that hold rows of these messages, with the ids in each. */
export function byYear(db: DatabaseSync, ids: Id[], known: ReadonlyMap<Id, string> = new Map()): Map<string, Id[]> {
  const found = new Map<string, Id[]>();
  const messages = store.messagesByIds(db, ids);
  for (const id of ids) {
    const ts = known.get(id) ?? messages.get(id)?.ts;
    if (ts) found.set(messageNamespace(ts), [...found.get(messageNamespace(ts)) ?? [], id]);
  }
  return found;
}
