import type { DatabaseSync } from "node:sqlite";
import type { Id, MemoryRecord, SearchResponse } from "./contract";
import type { MemoryKind } from "./extract";
import type { Viewer } from "./scoped";
import { searchTyped } from "./search";
import { memoryByIds } from "./store";

export interface MemoryQuery { kind?: MemoryKind; status?: MemoryRecord["status"]; channelId?: Id; ownerId?: Id; from?: string; to?: string; q?: string; nearest?: boolean }

const pageSize = 500;

export type MemoryList = { records: MemoryRecord[] } & Pick<SearchResponse, "total" | "facets" | "degraded" | "reef" | "correctedQuery" | "notices" | "withheld">;

/** Lists the records of the memory that the person can read. `q` has the same operators as the search page, such as a phrase in quotes. */
export async function listMemory(db: DatabaseSync, viewer: Viewer, { kind, status, channelId, ownerId, from, to, q = "", nearest }: MemoryQuery): Promise<MemoryList> {
  const { hits, total, facets, degraded, reef, correctedQuery, notices, withheld } = await searchTyped(db, viewer, {
    query: q, scope: "memory", mode: "hybrid", sort: q.trim() ? "relevance" : "newest", limit: pageSize, from, to, nearest,
    authorIds: ownerId ? [ownerId] : undefined,
    channelIds: channelId ? [channelId] : undefined, kinds: kind ? [kind] : undefined, statuses: status ? [status] : undefined,
  }, { facets: true, correct: true });
  const records = memoryByIds(db, hits.map(hit => hit.id));
  return { records: hits.flatMap(hit => records.get(hit.id) ?? []), total, facets, degraded, reef, correctedQuery, notices, withheld };
}
