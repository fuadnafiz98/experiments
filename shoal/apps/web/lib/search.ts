/** Workspace search over the Reef namespaces. */
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import type { DatabaseSync } from "node:sqlite";
import type { Facet, MemoryRecord, ReefCall, SearchHit, SearchRequest, SearchResponse, SearchScope } from "./contract";
import { queryWords, snippet } from "./highlight";
import { embeddingModel, localEmbeddingModel, messageNamespace, singleNamespace, textAttribute, timeAttribute } from "./namespaces";
import { fuse, mergeByScore, type Ranked } from "./rank";
import { type Query, type Result, scopedQuery, type Viewer } from "./scoped";
import * as store from "./store";

/** Reef answers `id In [...]` from an index up to 1,024 ids, so matches stay below that per namespace. */
const textMatches = 900;
const semanticMatches = 100;
/** Reef's local embedding is a word count without stemming or word weights, so it only gets a small say next to BM25. */
const usesLocalEmbeddings = () => embeddingModel() === localEmbeddingModel;
const lexicalNeighbours = 300;
const localNeighbourWeight = 0.3;
/** When sorting by time, text matches need at least this share of the best score to count as a match. */
const timeSortCutoff = 0.5;

const authorAttribute: Record<SearchScope, string> = { messages: "author_id", threads: "author_id", memory: "owner_id", documents: "author_id" };
const kindAttribute: Record<SearchScope, string | null> = { messages: "kind", threads: "status", memory: "kind", documents: null };

/** The API's filters plus the status of memory records. */
export type SearchFilters = Pick<SearchRequest, "channelIds" | "authorIds" | "from" | "to" | "kinds"> & { statuses?: MemoryRecord["status"][] };
type FilteredRequest = SearchRequest & SearchFilters;

const isDateOnly = (value: string) => /^\d{4}-\d{2}-\d{2}$/.test(value);

/** `to` is exclusive, except that a plain date includes the whole day. */
function endOf(to: string): string {
  const end = new Date(to);
  if (isDateOnly(to)) end.setUTCDate(end.getUTCDate() + 1);
  return end.toISOString();
}

export function filtersFor(scope: SearchScope, { channelIds, authorIds, from, to, kinds, statuses }: SearchFilters): Filter[] {
  const filters: Filter[] = [];
  const time = timeAttribute[scope];
  if (channelIds?.length) filters.push(["channel_id", "In", channelIds]);
  if (authorIds?.length) filters.push([authorAttribute[scope], "In", authorIds]);
  if (from) filters.push([time, "Gte", new Date(from).toISOString()]);
  if (to) filters.push([time, "Lt", endOf(to)]);
  const kind = kindAttribute[scope];
  if (kinds?.length && kind) filters.push([kind, "In", kinds]);
  if (statuses?.length && scope === "memory") filters.push(["status", "In", statuses]);
  return filters;
}

export const allOf = (filters: Filter[]): Filter | undefined => filters.length > 1 ? ["And", filters] : filters[0];

/** Messages are split by year, so a date range can skip whole namespaces. */
export function namespacesFor(db: DatabaseSync, scope: SearchScope, { from, to }: SearchFilters): string[] {
  if (scope !== "messages") return [singleNamespace[scope]];
  const range = db.prepare("SELECT MIN(ts) AS first, MAX(ts) AS last FROM messages").get() as { first: string | null; last: string | null };
  if (!range.first || !range.last) return [];
  const first = Math.max(Number(range.first.slice(0, 4)), from ? new Date(from).getUTCFullYear() : 0);
  const last = Math.min(Number(range.last.slice(0, 4)), to ? new Date(Date.parse(endOf(to)) - 1).getUTCFullYear() : Infinity);
  return Array.from({ length: Math.max(0, last - first + 1) }, (_, i) => messageNamespace(String(first + i)));
}

/**
 * Runs work for every namespace. Reef is one Python process, and scans that run side by side take several times longer
 * than one after the other, so the default is one at a time. Raise SHOAL_FAN_OUT for an engine that runs in parallel.
 */
async function fanOut<T>(namespaces: string[], work: (namespace: string) => Promise<T>): Promise<T[]> {
  const width = Math.max(1, Number(process.env.SHOAL_FAN_OUT) || 1);
  const results: T[] = [];
  for (let i = 0; i < namespaces.length; i += width) results.push(...await Promise.all(namespaces.slice(i, i + width).map(work)));
  return results;
}

interface Matches { ranked: Ranked[]; idsByNamespace: Map<string, string[]>; capped: boolean }

const scored = (result: Result): Ranked[] => (result.rows ?? []).map(row => ({ id: String(row.id), score: Number(row.$dist) }));

type Method = "BM25" | "ANN";

/** The ranked ids of one namespace for each requested method. */
async function rankNamespace(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespace: string, request: FilteredRequest, text: string): Promise<Record<Method, Ranked[]>> {
  const attribute = textAttribute[scope];
  const filters = filtersFor(scope, request);
  const wanted = Math.min(Math.max(semanticMatches, (request.offset ?? 0) + (request.limit ?? 20)), textMatches);
  // Question words match thousands of messages. They blur the ranking and make Reef read the whole namespace.
  const words = queryWords(text).join(" ") || text;
  const bm25: Query = { rank_by: [attribute, "BM25", words], limit: textMatches, filters: allOf(filters), include_attributes: false };
  const ann = (extra: Filter[]): Query => ({ rank_by: [attribute, "ANN", ["Embed", text]], limit: wanted, filters: allOf([...filters, ...extra]), include_attributes: false });

  if (request.mode === "text") {
    const [found] = await scopedQuery(calls, viewer, namespace, [bm25]);
    return { BM25: scored(found), ANN: [] };
  }
  if (usesLocalEmbeddings()) {
    // Reef's local embedding counts words, so rows without a shared word all tie at the largest distance and Reef then
    // reads the whole namespace. Ranking only the text matches gives the same neighbours without those ties.
    const [found] = await scopedQuery(calls, viewer, namespace, [bm25]);
    const matches = scored(found);
    if (!matches.length) return { BM25: [], ANN: [] };
    const [near] = await scopedQuery(calls, viewer, namespace, [ann([onlyIds(matches.slice(0, lexicalNeighbours).map(match => match.id))])]);
    return { BM25: request.mode === "hybrid" ? matches : [], ANN: scored(near) };
  }
  if (request.mode === "semantic") {
    const [near] = await scopedQuery(calls, viewer, namespace, [ann([])]);
    return { BM25: [], ANN: scored(near) };
  }
  const [matches, near] = await scopedQuery(calls, viewer, namespace, [bm25, ann([])]);
  return { BM25: scored(matches), ANN: scored(near) };
}

/** Ranks every namespace, then fuses both methods. Scores of one method are comparable across years. */
async function findMatches(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespaces: string[], request: FilteredRequest, text: string): Promise<Matches> {
  const rankings = await fanOut(namespaces, namespace => rankNamespace(calls, viewer, scope, namespace, request, text));
  const best = Math.max(0, ...rankings.map(ranking => ranking.BM25[0]?.score ?? 0));
  const matching = ({ BM25, ANN }: Record<Method, Ranked[]>): Ranked[] => {
    if (request.sort === "relevance") return [...BM25, ...ANN];
    // Neighbours have no natural cutoff. When sorting by time next to a text ranking they would only add noise.
    return request.mode === "semantic" ? ANN : BM25.filter(item => item.score >= best * timeSortCutoff);
  };
  // A neural model always returns its nearest rows, related or not, so counting them would not count matches.
  const includesNeighbours = request.mode === "semantic" || (request.mode === "hybrid" && request.sort === "relevance" && !usesLocalEmbeddings());
  return {
    ranked: fuse([mergeByScore(rankings.map(ranking => ranking.BM25), "highest"), mergeByScore(rankings.map(ranking => ranking.ANN), "lowest")], [1, usesLocalEmbeddings() ? localNeighbourWeight : 1]),
    idsByNamespace: new Map(namespaces.map((namespace, index) => [namespace, [...new Set(matching(rankings[index]).map(item => item.id))].slice(0, 1_000)])),
    capped: includesNeighbours || rankings.some(ranking => ranking.BM25.length >= textMatches),
  };
}

const onlyIds = (ids: string[]): Filter => ["id", "In", ids];

async function orderByTime(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespaces: string[], request: FilteredRequest, matches: Matches | null): Promise<string[]> {
  const time = timeAttribute[scope];
  const direction = request.sort === "oldest" ? "asc" : "desc";
  const end = (request.offset ?? 0) + (request.limit ?? 20);
  const lists = await fanOut(namespaces, async namespace => {
    const ids = matches?.idsByNamespace.get(namespace);
    if (ids && !ids.length) return [];
    const [result] = await scopedQuery(calls, viewer, namespace, [{
      rank_by: [time, direction], limit: end, filters: allOf([...filtersFor(scope, request), ...(ids ? [onlyIds(ids)] : [])]), include_attributes: [time],
    }]);
    return (result.rows ?? []).map(row => ({ id: String(row.id), score: Date.parse(String(row[time])) }));
  });
  return mergeByScore(lists, direction === "asc" ? "lowest" : "highest").map(item => item.id);
}

type FacetField = Facet["field"];
type Group = Record<string, unknown> & { count: number };

/** Counts rows per combination of attributes, one aggregation query per grouping, in every namespace. */
async function countGroups(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespaces: string[], request: SearchFilters, matches: Matches | null, groupings: string[][]): Promise<Group[]> {
  const aggregate: Query["aggregate_by"] = { count: scope === "documents" ? ["CountDistinct", "document_id"] : ["Count"] };
  const groups = await fanOut(namespaces, async namespace => {
    const ids = matches?.idsByNamespace.get(namespace);
    if (ids && !ids.length) return [];
    const filters = allOf([...filtersFor(scope, request), ...(ids ? [onlyIds(ids)] : [])]);
    const results = await scopedQuery(calls, viewer, namespace, groupings.map(group => ({ aggregate_by: aggregate, group_by: group, limit: 10_000, filters })));
    return results.flatMap(result => (result.aggregation_groups ?? []) as Group[]);
  });
  return groups.flat();
}

function sumBy(groups: Group[], attribute: string, valueOf: (raw: string) => string = raw => raw): Map<string, number> {
  const counts = new Map<string, number>();
  for (const group of groups) {
    const raw = group[attribute];
    if (typeof raw === "string") counts.set(valueOf(raw), (counts.get(valueOf(raw)) ?? 0) + group.count);
  }
  return counts;
}

/** Counts by channel, author, year and kind over the rows that match the request. */
async function countFacets(calls: ReefCall[], db: DatabaseSync, viewer: Viewer, scope: SearchScope, namespaces: string[], request: SearchFilters, matches: Matches | null): Promise<Facet[]> {
  const kind = kindAttribute[scope];
  const attributes: [FacetField, string][] = [["channel", "channel_id"], ["author", authorAttribute[scope]], ["year", "month"], ...(kind ? [["kind", kind] as [FacetField, string]] : [])];
  const [channel, author, month, ...rest] = attributes.map(([, attribute]) => attribute);
  // Every grouping reads all matching rows, so fields share one. Over a whole namespace all four together could exceed
  // the 10,000 groups Reef returns, two at a time cannot.
  const groups = await countGroups(calls, viewer, scope, namespaces, request, matches, matches ? [[channel, author, month, ...rest]] : [[channel, ...rest], [author, month]]);

  const labels: Record<FacetField, (value: string) => string> = {
    channel: (names => value => names.get(value) ?? value)(store.channelNames(db)),
    author: (names => value => names.get(value) ?? value)(new Map(store.people(db).map(person => [person.id, person.name]))),
    year: value => value, kind: value => value,
  };
  return attributes.map(([field, attribute]) => {
    const counts = sumBy(groups, attribute, field === "year" ? month => month.slice(0, 4) : undefined);
    const values = [...counts].map(([value, count]) => ({ value, label: labels[field](value), count }));
    return { field, values: values.sort((a, b) => field === "year" ? b.value.localeCompare(a.value) : b.count - a.count || a.label.localeCompare(b.label)) };
  });
}

/** A snippet runs on one line, where headings would read as part of the next sentence. The title is shown above it. */
const withoutHeadings = (passage: string) => passage.replace(/^#+ .*\n*/gm, "");

/** Loads the rows behind the ids from the app database and turns them into hits, in order. */
function toHits(db: DatabaseSync, viewer: Viewer, scope: SearchScope, ranked: Ranked[], query: string, offset: number, limit: number): SearchHit[] {
  const readable = new Set(viewer.channelIds);
  const names = store.channelNames(db);
  const people = new Map(store.people(db).map(person => [person.id, person.name]));
  const hits: SearchHit[] = [];
  const add = (hit: SearchHit) => { if (readable.has(hit.channelId)) hits.push(hit); };

  if (scope === "documents") {
    // Several chunks of a document can match, the best one represents it.
    const seen = new Set<string>();
    for (const { id, score } of ranked) {
      const [documentId, chunk] = id.split("-");
      if (seen.has(documentId)) continue;
      seen.add(documentId);
      if (seen.size <= offset) continue;
      const found = store.documentChunk(db, documentId, Number(chunk));
      if (found) add({ scope, id: documentId, score, title: found.document.title, snippet: snippet(withoutHeadings(found.text), query), channelId: found.document.channelId, authorId: found.document.authorId, ts: found.document.ts, threadId: null, kind: null });
      if (seen.size === offset + limit) break;
    }
    return hits;
  }

  const page = ranked.slice(offset, offset + limit);
  const ids = page.map(item => item.id);
  if (scope === "messages") {
    const messages = store.messagesByIds(db, ids);
    for (const { id, score } of page) {
      const m = messages.get(id);
      if (m) add({ scope, id, score, title: `${people.get(m.authorId)} in ${names.get(m.channelId)}`, snippet: snippet(m.text, query), channelId: m.channelId, authorId: m.authorId, ts: m.ts, threadId: m.threadId, kind: m.kind });
    }
  } else if (scope === "threads") {
    const roots = store.messagesByIds(db, ids);
    const threads = store.threadsByIds(db, ids);
    for (const { id, score } of page) {
      const thread = threads.get(id);
      const root = roots.get(id);
      if (thread && root) add({ scope, id, score, title: root.text.length > 90 ? `${root.text.slice(0, 89)}…` : root.text, snippet: snippet(thread.summary, query), channelId: thread.channelId, authorId: root.authorId, ts: thread.lastTs, threadId: id, kind: thread.status });
    }
  } else {
    const records = store.memoryByIds(db, ids);
    for (const { id, score } of page) {
      const r = records.get(id);
      if (r) add({ scope, id, score, title: r.topic, snippet: snippet(r.statement, query), channelId: r.channelId, authorId: r.ownerId, ts: r.ts, threadId: r.threadId, kind: r.kind });
    }
  }
  return hits;
}

export interface SearchOptions { facets: boolean }

export async function search(db: DatabaseSync, viewer: Viewer, request: FilteredRequest, { facets: withFacets }: SearchOptions = { facets: true }): Promise<SearchResponse> {
  const started = performance.now();
  const calls: ReefCall[] = [];
  const { scope } = request;
  const query = request.query.trim();
  const offset = request.offset ?? 0;
  const limit = request.limit ?? 20;
  const namespaces = namespacesFor(db, scope, request);
  const matches = query ? await findMatches(calls, viewer, scope, namespaces, request, query) : null;
  const byRelevance = matches !== null && request.sort === "relevance";
  const ranked = byRelevance ? matches.ranked : (await orderByTime(calls, viewer, scope, namespaces, request, matches)).map(id => ({ id, score: 0 }));
  const facets = withFacets ? await countFacets(calls, db, viewer, scope, namespaces, request, matches) : [];
  const total = withFacets && !matches?.capped ? facets[0].values.reduce((sum, value) => sum + value.count, 0) : null;
  return { hits: toHits(db, viewer, scope, ranked, query, offset, limit), total, facets, reef: calls, tookMs: Math.round(performance.now() - started) };
}

export type CountGroup = "channel" | "author" | "month" | "year" | "kind";

/** Message counts per channel, author, month, year or kind. With a query, only messages that match its words well count. */
export async function countMessages(db: DatabaseSync, viewer: Viewer, groupBy: CountGroup, filters: SearchFilters, query?: string): Promise<{ counts: { value: string; count: number }[]; reef: ReefCall[] }> {
  const calls: ReefCall[] = [];
  const namespaces = namespacesFor(db, "messages", filters);
  const matches = query?.trim() ? await findMatches(calls, viewer, "messages", namespaces, { ...filters, query, scope: "messages", mode: "text", sort: "newest" }, query) : null;
  const attribute = { channel: "channel_id", author: "author_id", month: "month", year: "month", kind: "kind" }[groupBy];
  const groups = await countGroups(calls, viewer, "messages", namespaces, filters, matches, [[attribute]]);
  const counts = [...sumBy(groups, attribute, groupBy === "year" ? month => month.slice(0, 4) : undefined)].map(([value, count]) => ({ value, count }));
  const byTime = groupBy === "month" || groupBy === "year";
  return { counts: counts.sort((a, b) => byTime ? a.value.localeCompare(b.value) : b.count - a.count || a.value.localeCompare(b.value)), reef: calls };
}
