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

/** The number of rows per write, because Reef embeds at most 256 texts at once by default. */
export const batchRows = 256;
const patchedRows = 50_000;

/**
 * The person a write is for and the channel they wrote in.
 * They are told only how many rows of that channel were written, because a new record can change others in channels that they may not
 * read.
 */
export interface Asker { id: Id; channelId: Id | null }
type Write = Omit<NamespaceWriteParams, "namespace">;

const placeholder = (): number[] => Array.from({ length: Number(process.env.REEF_EMBED_DIMS) || 512 }, (_, index) => index ? 0 : 1);

const withheld = (scope: SearchScope, rows: Row[], open: Set<Id>): Row[] =>
  embedsPrivateText() ? rows : rows.map(row => open.has(String(row.channel_id)) ? row : { ...row, [`embed_${textAttribute[scope]}`]: placeholder() });

export async function namespaceExists(name: string): Promise<boolean> {
  return (await reef().namespaces({ prefix: name })).namespaces.some(namespace => namespace.id === name);
}

/**
 * Creates both parts of a namespace without rows.
 * Reef takes the key only at that moment, and searches ask both parts even if only one has rows. Whether private channels get an encrypted
 * part is decided at the first write and stays so until a rebuild.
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

async function prepared(db: DatabaseSync, name: string): Promise<Route> {
  const known = storedRoute(db, name);
  if (known) return known;
  const route: Route = { open: name, sealed: sealedKeyName() && !await namespaceExists(name) ? sealedName(name) : null };
  if (route.sealed) await createParts(db, scopeOf(name), route);
  saveRoute(db, name, route);
  return route;
}

/** Creates an empty namespace, so that searches find nothing instead of reporting a missing index. */
export const createEmpty = async (db: DatabaseSync, name: string): Promise<void> => createParts(db, scopeOf(name), await prepared(db, name));

const parts = (route: Route) => [{ name: route.open, sealed: false }, ...route.sealed ? [{ name: route.sealed, sealed: true }] : []];

async function send(calls: ReefCall[], name: string, target: { name: string; sealed: boolean }, write: Write, what: { description: string; rows: number }, asker?: Asker, live = true): Promise<NamespaceWriteResponse> {
  const params: Write = target.sealed ? { ...write, create_namespace: false } : write;
  // Upstream fix: `write` of the SDK has six retries of its own, whatever the client says.
  const run = () => reef().namespace(target.name).write(params, { maxRetries: 0 });
  if (!live) return run();
  return measured(calls, { namespace: name, operation: "write", description: what.description }, run, result => ({ value: result, rows: what.rows }), asker && { id: asker.id, showsWork: false });
}

const notOlder: Filter = ["Or", [["revision", "Lte", { $ref_new: "revision" }], ["revision", "Eq", null]]];
const hasRevision = (scope: SearchScope) => scope === "messages" || scope === "memory";

async function upsertInto(db: DatabaseSync, calls: ReefCall[], name: string, route: Route, rows: Row[], asker: Asker | undefined, live: boolean, moved = false): Promise<void> {
  const scope = scopeOf(name);
  const open = store.publicChannelIds(db);
  for (const part of parts(route)) {
    const own = route.sealed ? rows.filter(row => open.has(String(row.channel_id)) !== part.sealed) : rows;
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

async function everywhere(db: DatabaseSync, name: string, work: (route: Route, live: boolean) => Promise<void>): Promise<void> {
  await work(await prepared(db, name), true);
  const build = buildOf(db, name);
  if (build) await work(build, false);
}

/**
 * Writes rows into a namespace, and into the copy that a rebuild is filling.
 * Build the rows from the app database right before the call, so that older rows never replace newer ones. Reef embeds every text that
 * comes without a vector, so text that must not reach the embedding model gets a vector without meaning.
 */
export const upsertRows = (db: DatabaseSync, name: string, rows: Row[], calls: ReefCall[] = [], asker?: Asker, moved = false): Promise<void> =>
  rows.length ? everywhere(db, name, (route, live) => upsertInto(db, calls, name, route, rows, asker, live, moved)) : Promise.resolve();

export const upsertIntoBuild = (db: DatabaseSync, name: string, build: Route, rows: Row[]): Promise<void> => upsertInto(db, [], name, build, rows, undefined, false);

/**
 * Returns the rows that the app has for these ids now, as they belong into the index.
 * What was removed, archived or never existed is missing.
 */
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

/** One thing that Reef has to be told, which names rows and never carries their texts. */
export type Work =
  | { type: "rows"; ids: Id[]; moved?: boolean }
  | { type: "attributes"; ids: Id[]; attributes: string[] }
  | { type: "channel name"; channelId: Id; month: string }
  | { type: "thread channel"; threadId: Id }
  | { type: "documents moved"; documentIds: Id[]; moved: boolean }
  | { type: "delete"; filter: Filter; channelId?: Id }
  | { type: "drop"; namespaces: string[] };

export async function runWork(db: DatabaseSync, name: string, work: Work, calls: ReefCall[], asker?: Asker): Promise<void> {
  if (work.type === "drop") {
    for (const old of work.namespaces) if (await namespaceExists(old)) await reef().namespace(old).deleteAll();
    return;
  }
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

async function toAllParts(db: DatabaseSync, calls: ReefCall[], name: string, write: Write, what: { description: string; rows: number }, asker?: Asker): Promise<void> {
  await everywhere(db, name, async (route, live) => { for (const part of parts(route)) await ignoringMissing(() => send(calls, name, part, write, what, asker, live)); });
}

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
      for (let left = true; left;) {
        const answer = await send(calls, name, part, { patch_by_filter: { filters, patch }, patch_by_filter_allow_partial: true }, { description: `patch ${attributes} by filter`, rows: 0 }, asker, live);
        left = answer.rows_remaining === true && answer.rows_affected >= patchedRows;
        const last = calls.at(-1);
        if (live && last) last.rows = answer.rows_affected;
      }
    });
  });
}

/** Groups the ids of messages by the namespace that holds them. */
export function byYear(db: DatabaseSync, ids: Id[], known: ReadonlyMap<Id, string> = new Map()): Map<string, Id[]> {
  const found = new Map<string, Id[]>();
  const messages = store.messagesByIds(db, ids);
  for (const id of ids) {
    const ts = known.get(id) ?? messages.get(id)?.ts;
    if (ts) found.set(messageNamespace(ts), [...found.get(messageNamespace(ts)) ?? [], id]);
  }
  return found;
}
