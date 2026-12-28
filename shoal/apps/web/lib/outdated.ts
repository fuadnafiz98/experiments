import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import type { Row } from "@turbopuffer/turbopuffer/resources/namespaces";
import type { DatabaseSync } from "node:sqlite";
import type { Id, SearchScope } from "./contract";
import { currentRows, type Work } from "./index-writes";
import { scopeOf } from "./namespaces";
import { unlessChanged } from "./store";

export interface Waiting {
  ids: ReadonlySet<Id>;
  rows: Row[];
  without: Filter[];
}

const listedIds = 100;

const nothing: Waiting = { ids: new Set(), rows: [], without: [] };
const unused = new Set(["reactions", "reaction_count", "channel_name"]);

/**
 * Returns the writes that wait for one namespace, failed ones included.
 * Shoal leaves these rows out of what Reef answers and answers for them itself.
 */
export const waitingIn = (db: DatabaseSync, namespace: string): Waiting => unlessChanged(db, `waiting in ${namespace}`, () => read(db, namespace));

function read(db: DatabaseSync, namespace: string): Waiting {
  const jobs = db.prepare("SELECT work FROM index_jobs WHERE lane = ? ORDER BY id").all(namespace) as { work: string }[];
  if (!jobs.length) return nothing;
  const scope = scopeOf(namespace);
  const changed = new Set<Id>();
  const moved = new Set<Id>();
  const removed: Filter[] = [];
  for (const { work: saved } of jobs) {
    const work = JSON.parse(saved) as Work;
    if (work.type === "rows" || (work.type === "attributes" && !work.attributes.every(attribute => unused.has(attribute)))) for (const id of work.ids) { changed.add(id); if (work.type === "rows" && work.moved) moved.add(id); }
    else if (work.type === "thread channel") for (const id of rowsOfThread(db, scope, namespace, work.threadId)) { changed.add(id); moved.add(id); }
    else if (work.type === "documents moved") for (const id of work.documentIds) changed.add(id);
    else if (work.type === "delete" && work.channelId === undefined) removed.push(["Not", work.filter]);
  }
  const { channels, others } = changed.size > listedIds && scope !== "documents" ? byChannel(db, scope, namespace, changed, moved) : { channels: [], others: [...changed] };
  const all = channels.length ? [...changed, ...rowsOfChannels(db, scope, namespace, channels)] : others;
  const rows = all.length ? currentRows(db, namespace, all) : [];
  return {
    ids: new Set([...all, ...rows.map(({ id }) => String(id))]), rows,
    without: [
      ...(others.length ? [[scope === "documents" ? "document_id" : "id", "NotIn", others] as Filter] : []),
      ...(channels.length ? [["Not", ["channel_id", "In", channels]] as Filter] : []), ...removed,
    ],
  };
}

function byChannel(db: DatabaseSync, scope: SearchScope, namespace: string, changed: ReadonlySet<Id>, moved: ReadonlySet<Id>): { channels: Id[]; others: Id[] } {
  const found = db.prepare(`SELECT id, channel_id AS channelId FROM ${scope} WHERE id IN (SELECT value FROM json_each(?))`).all(JSON.stringify([...changed])) as { id: Id; channelId: Id }[];
  const channels = [...Map.groupBy(found, ({ channelId }) => channelId)].filter(([, rows]) => rows.length > listedIds).map(([id]) => id);
  const covered = new Set(rowsOfChannels(db, scope, namespace, channels));
  return { channels, others: [...changed].filter(id => !covered.has(id) || moved.has(id)) };
}

const rowsOfChannels = (db: DatabaseSync, scope: SearchScope, namespace: string, channels: Id[]): Id[] =>
  (db.prepare(`SELECT id FROM ${scope} WHERE channel_id IN (SELECT value FROM json_each(?)) ${scope === "messages" ? "AND ts >= ? AND ts < ?" : ""}`).all(JSON.stringify(channels), ...(scope === "messages" ? [namespace.slice(-4), String(Number(namespace.slice(-4)) + 1)] : [])) as { id: Id }[]).map(({ id }) => id);

const rowsOfThread = (db: DatabaseSync, scope: SearchScope, namespace: string, threadId: Id): Id[] => scope === "threads" ? [threadId]
  : (db.prepare("SELECT id FROM messages WHERE (thread_id = ? OR id = ?) AND substr(ts, 1, 4) = ?").all(threadId, threadId, namespace.slice(-4)) as { id: Id }[]).map(({ id }) => id);

/** Whether the write about a row still waits. */
export const waits = ({ ids }: Waiting, scope: SearchScope, id: Id): boolean => ids.has(id) || (scope === "documents" && ids.has(id.split("-")[0]!));
