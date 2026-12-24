/** The company memory: decisions, problems, solutions, questions and ideas taken from conversation. */
import type { DatabaseSync } from "node:sqlite";
import type { Degraded, Facet, Id, MemoryRecord, ReefCall } from "./contract";
import type { MemoryKind } from "./extract";
import type { Viewer } from "./scoped";
import { search } from "./search";
import { memoryByIds } from "./store";

export interface MemoryQuery { kind?: MemoryKind; status?: MemoryRecord["status"]; channelId?: Id; ownerId?: Id; from?: string; to?: string; q?: string }

const pageSize = 500;

export async function listMemory(db: DatabaseSync, viewer: Viewer, { kind, status, channelId, ownerId, from, to, q = "" }: MemoryQuery): Promise<{ records: MemoryRecord[]; total: number | null; facets: Facet[]; degraded: Degraded | null; reef: ReefCall[] }> {
  const { hits, total, facets, degraded, reef } = await search(db, viewer, {
    query: q, scope: "memory", mode: "hybrid", sort: q.trim() ? "relevance" : "newest", limit: pageSize, from, to,
    authorIds: ownerId ? [ownerId] : undefined,
    channelIds: channelId ? [channelId] : undefined, kinds: kind ? [kind] : undefined, statuses: status ? [status] : undefined,
  });
  const records = memoryByIds(db, hits.map(hit => hit.id));
  return { records: hits.flatMap(hit => records.get(hit.id) ?? []), total, facets, degraded, reef };
}
