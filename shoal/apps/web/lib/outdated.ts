/**
 * Rows that Reef still has although they were removed or moved: the writes about them wait in the queue. Shoal drops them from every
 * list by itself. A count comes from Reef alone, so the query has to leave them out. A failed write counts as waiting.
 */
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import type { DatabaseSync } from "node:sqlite";
import { channelSettings } from "./changes";
import type { Id } from "./contract";
import type { Work } from "./index-writes";
import { scopeOf } from "./namespaces";
import { searchable } from "./store";

/** Conditions that every query of the namespace needs until the queue is empty. */
export function withoutOutdated(db: DatabaseSync, namespace: string): Filter[] {
  const jobs = db.prepare("SELECT work FROM index_jobs WHERE lane = ? ORDER BY id").all(namespace) as { work: string }[];
  if (!jobs.length) return [];
  const scope = scopeOf(namespace);
  const ids = new Set<Id>();
  const filters: Filter[] = [];
  const isGone = db.prepare(`SELECT value AS id FROM json_each(?) WHERE value NOT IN (SELECT id FROM ${scope} WHERE ${searchable[scope]})`);
  for (const { work: saved } of jobs) {
    const work = JSON.parse(saved) as Work;
    if (work.type === "rows") for (const id of work.moved ? work.ids : (isGone.all(JSON.stringify(work.ids)) as { id: Id }[]).map(row => row.id)) ids.add(id);
    else if (work.type === "thread channel") filters.push(["Not", scope === "threads" ? ["id", "Eq", work.threadId] : ["Or", [["thread_id", "Eq", work.threadId], ["id", "Eq", work.threadId]]]]);
    else if (work.type === "documents moved") for (const id of work.documentIds) ids.add(id);
    // A channel that is back keeps its rows, see `runWork`.
    else if (work.type === "delete" && !(work.channelId !== undefined && channelSettings(db, work.channelId)?.archivedTs === null)) filters.push(["Not", work.filter]);
  }
  return ids.size ? [[scope === "documents" ? "document_id" : "id", "NotIn", [...ids]], ...filters] : filters;
}
