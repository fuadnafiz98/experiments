/**
 * The only path from Shoal to a Reef query, and the place of both permission checks. It adds the viewer's channel filter, so no
 * caller can leave it out. Then it checks every row and group that comes back against the app database, so nothing of a channel
 * the viewer cannot read goes further, even if the index ignored the filter. Of a row only its id and score are taken from Reef.
 * Rows whose write still waits in the queue are answered from the app database instead, under the same filter.
 */
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import type { NamespaceMultiQueryParams, NamespaceMultiQueryResponse } from "@turbopuffer/turbopuffer/resources/namespaces";
import type { DatabaseSync } from "node:sqlite";
import type { Id, ReefCall, SearchScope } from "./contract";
import { scopeOf } from "./namespaces";
import { completed } from "./app-query";
import { waitingIn, waits } from "./outdated";
import { measured, queryBackoff, withBackoff } from "./reef";
import { type Range, stem, stemsIn } from "./highlight";
import { mergeByScore, type Ranked } from "./rank";
import { indexedFacts, indexedTexts, isAdministrator, searchedChannelIds, textStatistics } from "./store";

/** Who asks, the channels they may read and search, and a signal that ends when they stop waiting. Archived channels are not among them. */
export interface Viewer { db: DatabaseSync; personId: Id; isAdministrator: boolean; channelIds: Id[]; signal?: AbortSignal }
export type Query = NamespaceMultiQueryParams.Query;
export type Result = NamespaceMultiQueryResponse.Result;

export const viewerFor = (db: DatabaseSync, personId: Id, signal?: AbortSignal): Viewer => ({ db, personId, isAdministrator: isAdministrator(db, personId), channelIds: [...searchedChannelIds(db, personId)], signal });

/**
 * The channels of a viewer that they may still read. An answer of the agent takes a while, and somebody can leave a channel or
 * archive it meanwhile.
 */
export function readableNow(viewer: Viewer): Set<Id> {
  const now = new Set(searchedChannelIds(viewer.db, viewer.personId));
  return new Set(viewer.channelIds.filter(id => now.has(id)));
}

/** The same person, limited to some of the channels they may read. */
export const within = (viewer: Viewer, channelIds: Id[] | undefined): Viewer =>
  channelIds?.length ? { ...viewer, channelIds: viewer.channelIds.filter(id => channelIds.includes(id)) } : viewer;

/**
 * With `channels`, each query reads only the channel at its position. Reef is not asked about rows whose write waits, except in rankings
 * by words that load all matches: another condition makes those slow, and the rows are dropped from the answer anyway.
 */
export async function scopedQuery(calls: ReefCall[], viewer: Viewer, namespace: string, queries: Query[], channels?: Id[]): Promise<Result[]> {
  if (!viewer.channelIds.length) return queries.map(query => query.rank_by ? { rows: [] } : { aggregation_groups: [] });
  const permitted = queries.map((query, index) => ({ ...query, filters: withViewer(channels ? [channels[index]] : viewer.channelIds, query.filters as Filter | undefined) }));
  const waiting = waitingIn(viewer.db, namespace);
  const scoped = waiting.without.length ? permitted.map(query => loadsAllMatches(query) ? query : { ...query, filters: ["And", [query.filters, ...waiting.without]] as Filter }) : permitted;
  // What waits can be in channels that this person cannot read, so it is not part of the description.
  const description = channels ? `${describeQuery(queries[0])} in each of ${channels.length} channels`
    : [queries.map(describeQuery).join(" + "), `filters ${describeFilter(permitted[0].filters)}`].join(", ");
  const person = { id: viewer.personId, showsWork: viewer.isAdministrator };
  const read = (results: Result[]) => {
    const { value, rows } = checked(viewer, namespace, results);
    if (!waiting.ids.size) return { value, rows };
    // The permissions count as they are now, also for what the app adds itself.
    const readable = [...readableNow(viewer)];
    return { rows, value: value.map((result, index) => completed(viewer.db, scopeOf(namespace), namespace, { ...permitted[index]!, filters: ["And", [permitted[index]!.filters, ["channel_id", "In", readable]]] as Filter }, result, waiting, viewer.channelIds)) };
  };
  if (scoped.length === 1) {
    return withBackoff(() => measured(calls, { namespace, operation: "query", description }, ns => ns.query(scoped[0], { signal: viewer.signal }), result => read([result]), person), queryBackoff);
  }
  return withBackoff(() => measured(calls, { namespace, operation: "multi_query", description }, ns => ns.multiQuery({ queries: scoped }, { signal: viewer.signal }), result => read(result.results), person), queryBackoff);
}

/** The most rows Reef returns. */
export const mostRows = 10_000;
const loadsAllMatches = ({ rank_by: rank, limit }: Query): boolean => Array.isArray(rank) && rank[1] === "BM25" && limit === mostRows;

function checked(viewer: Viewer, namespace: string, results: Result[]) {
  const value = readableOnly(viewer, scopeOf(namespace), results);
  return { value, rows: value.reduce((sum, result) => sum + (result.rows?.length ?? result.aggregation_groups?.length ?? 0), 0) };
}

export interface Fusion {
  /** How much the place in each list counts. */
  weights: number[];
  limit: number;
  /** At most one row for each value of this attribute. */
  onePer?: string;
}

/**
 * Several rankings that Reef merges into one by the places of a row in them (reciprocal rank fusion). The score is the fused one. Rows
 * whose write waits are left out, because only Reef can fuse. The caller puts them in their place.
 */
export async function scopedFusion(calls: ReefCall[], viewer: Viewer, namespace: string, queries: Query[], { weights, limit, onePer }: Fusion): Promise<Match[]> {
  const waiting = waitingIn(viewer.db, namespace);
  const permitted = queries.map(query => ({ ...query, filters: withViewer(viewer.channelIds, query.filters as Filter | undefined) }));
  const scoped = waiting.without.length ? permitted.map(query => ({ ...query, filters: ["And", [query.filters, ...waiting.without]] as Filter })) : permitted;
  const description = `${queries.map(describeQuery).join(" + ")}, fused by Reef (RRF, weights ${weights.join(" and ")})${onePer ? `, one per ${onePer}` : ""}, filters ${describeFilter(permitted[0]!.filters)}`;
  // Reef limits per attribute after the fusion as well. The SDK's type only knows the total.
  const total = (onePer ? { total: limit, per: { attributes: [onePer], limit: 1 } } : limit) as NamespaceMultiQueryParams["limit"];
  const matches = matchesOf(await withBackoff(() => measured(calls, { namespace, operation: "multi_query", description },
    ns => ns.multiQuery({ queries: scoped, rerank_by: ["RRF", { weights }], limit: total }, { signal: viewer.signal }),
    result => checked(viewer, namespace, result.results), { id: viewer.personId, showsWork: viewer.isAdministrator }), queryBackoff));
  return matches.filter(({ id }) => !waits(waiting, scopeOf(namespace), id));
}

/** Whether the write about a row still waits, so that Reef knows it differently or not at all. */
export const isWaiting = (viewer: Viewer, namespace: string, id: Id): boolean => waits(waitingIn(viewer.db, namespace), scopeOf(namespace), id);

interface Fragment { text?: unknown; fragment_range?: unknown; match_ranges?: unknown }

const isRange = (value: unknown, length: number): value is Range =>
  Array.isArray(value) && value.length === 2 && value.every(Number.isInteger) && value[0] >= 0 && value[0] <= value[1] && value[1] <= length;

/**
 * Where Reef found the words, for each name in `highlights`. Reef sends the matched sentences along. They are only compared: a row
 * counts if it may be read and the app database has the same sentence at the same place, and what goes further are positions in the
 * app's own text. Rows whose text differs are left out.
 */
export async function scopedHighlights(calls: ReefCall[], viewer: Viewer, namespace: string, query: Query, highlights: Record<string, unknown[]>): Promise<Map<Id, { text: string; ranges: Record<string, Range[]> }>> {
  const filters = withViewer(viewer.channelIds, query.filters as Filter | undefined);
  const scope = scopeOf(namespace);
  const found = await withBackoff(() => measured(calls, { namespace, operation: "query", description: `mark matches with Highlight, filters ${describeFilter(filters)}` },
    ns => ns.query({ ...query, filters, include_attributes: false, compute_attributes: highlights as Query["compute_attributes"] }, { signal: viewer.signal }),
    result => {
      const allowed = new Set(matchesOf(readableOnly(viewer, scope, [result])).map(({ id }) => id));
      const texts = indexedTexts(viewer.db, scope, [...allowed]);
      const value = new Map((result.rows ?? []).flatMap(row => {
        const id = String(row.id);
        const text = allowed.has(id) ? texts.get(id) : undefined;
        if (text === undefined) return [];
        const ranges: Record<string, Range[]> = {};
        for (const name of Object.keys(highlights)) {
          ranges[name] = [];
          for (const { text: sentence, fragment_range: at, match_ranges: inside } of (Array.isArray(row[name]) ? row[name] : []) as Fragment[]) {
            if (!isRange(at, text.length) || text.slice(...at) !== sentence || !Array.isArray(inside)) return [];
            ranges[name].push(...inside.filter((range): range is Range => isRange(range, text.length)));
          }
        }
        return [[id, { text, ranges }] as const];
      }));
      return { value, rows: value.size };
    }, { id: viewer.personId, showsWork: viewer.isAdministrator }), queryBackoff);
  return found;
}

/** The rows of a query with the scores that a reranking model gives them for the text. Reef needs the text in the answer for it, and it is dropped here. */
export async function scopedRerank(calls: ReefCall[], viewer: Viewer, namespace: string, query: Query, rerank: { model: string; query: string; attribute: string }): Promise<Match[]> {
  const filters = withViewer(viewer.channelIds, query.filters as Filter | undefined);
  return matchesOf(await withBackoff(() => measured(calls, { namespace, operation: "query", description: `rerank ${query.limit} rows with ${rerank.model}, filters ${describeFilter(filters)}` },
    ns => ns.query({ ...query, filters, include_attributes: [rerank.attribute], rerank_by: rerank }, { signal: viewer.signal }),
    result => checked(viewer, namespace, [result]), { id: viewer.personId, showsWork: viewer.isAdministrator }), queryBackoff));
}

/**
 * Vectors of some rows, to measure searches with. A vector says something about its text, so only those of rows that pass the second
 * check go further, and without the ids.
 */
export async function scopedVectors(calls: ReefCall[], viewer: Viewer, namespace: string, attribute: string, limit: number): Promise<number[][]> {
  const filters = withViewer(viewer.channelIds, undefined);
  return withBackoff(() => measured(calls, { namespace, operation: "query", description: `${limit} vectors to compare, filters ${describeFilter(filters)}` },
    ns => ns.query({ rank_by: ["id", "desc"], limit, filters, include_attributes: [attribute] }, { signal: viewer.signal }),
    result => {
      const allowed = new Set(matchesOf(readableOnly(viewer, scopeOf(namespace), [result])).map(({ id }) => id));
      const value = (result.rows ?? []).filter(row => allowed.has(String(row.id)) && Array.isArray(row[attribute])).map(row => row[attribute] as number[]);
      return { value, rows: value.length };
    }, { id: viewer.personId, showsWork: viewer.isAdministrator }), queryBackoff);
}

/** The filter of every search of this person, for requests about a search that answer without any row. */
export const viewerFilter = (viewer: Viewer): Filter => withViewer(viewer.channelIds, undefined);

/**
 * The second check. Rows get the attributes that the app database has for their id. A group counts only with a readable channel in
 * it, and a count without groups cannot be checked at all, so it is dropped.
 */
function readableOnly(viewer: Viewer, scope: SearchScope, results: Result[]): Result[] {
  const readable = readableNow(viewer);
  const facts = indexedFacts(viewer.db, scope, [...new Set(results.flatMap(({ rows = [] }) => rows.map(row => String(row.id))))]);
  return results.map(({ rows, aggregation_groups: groups }) => ({
    ...(rows ? { rows: rows.flatMap(row => {
      const known = facts.get(String(row.id));
      return known && readable.has(known.channel_id) ? [{ ...known, id: row.id, $dist: row.$dist }] : [];
    }) } : {}),
    ...(groups ? { aggregation_groups: groups.filter(group => readable.has(String(group.channel_id))) } : {}),
  }));
}

/** A ranked row with its attributes from the app database. */
export interface Match extends Ranked { row: Record<string, unknown> }

export const matchesOf = (results: Result[]): Match[] => results.flatMap(({ rows = [] }) => rows.map(row => ({ id: String(row.id), score: Number(row.$dist), row })));

/** Reef accepts at most 16 queries in one request. */
const queriesPerRequest = 16;
/** Reef runs 16 queries of a namespace at a time and turns others away after a moment, so one search must not take all of them. */
const channelsPerRequest = 8;

/**
 * Next to the permission filter Reef reads the whole namespace when more than this share of its rows has a word or is in a list of ids.
 * It counts all rows, so the readable ones are a safe estimate.
 */
const readsAllAbove = 1 / 4;
/** So few rows are read quickly anyway. */
const alwaysListed = 100;

/** How many of `wanted` ids one condition may list, so that Reef looks them up instead of reading everything. */
export const idsAtOnce = (viewer: Viewer, namespace: string, wanted: number): number =>
  Math.min(wanted, Math.max(alwaysListed, Math.floor(textStatistics(viewer.db, scopeOf(namespace), namespace, viewer.channelIds).rows * readsAllAbove)));

/** Rows by words, and in how many texts that this person can read each word is, by its stem. */
export interface WordMatches { matches: Match[]; frequencies: Map<string, number> }

/**
 * The rows that contain each word, one list per word. Reef answers one word from its index alone, whatever the channels, and all
 * words in one request. Several words in one query or any further condition make it read the whole namespace.
 */
export async function scopedWordQueries(calls: ReefCall[], viewer: Viewer, namespace: string, words: string[], queryFor: (word: string) => Query): Promise<{ word: string; found: Match[] }[]> {
  const different = [...new Map(words.map(word => [stem(word.toLowerCase()), word])).values()];
  const lists: { word: string; found: Match[] }[] = [];
  for (let i = 0; i < different.length; i += queriesPerRequest) {
    const group = different.slice(i, i + queriesPerRequest);
    const results = await scopedQuery(calls, viewer, namespace, group.map(word => ({ ...queryFor(word), filters: undefined })));
    group.forEach((word, index) => lists.push({ word, found: matchesOf([results[index]!]) }));
  }
  return lists;
}

export const frequenciesOf = (lists: { word: string; found: Match[] }[]): Map<string, number> => new Map(lists.map(({ word, found }) => [stem(word.toLowerCase()), found.length]));

/**
 * The rows with any of the words, best first. BM25 adds up what each word is worth, so the sum over one list per word is the score
 * that Reef gives for all words together. `keep` applies the other conditions to the rows.
 *
 * A list ends at 10,000 rows. In a namespace with more readable rows than that, the words are asked together and once per channel,
 * where the conditions of Reef hold and a list is less likely to be cut. So are documents: a passage is long, so a plain word is in a
 * third of them, which makes Reef read them all (`readsAllAbove`). With one channel in the condition it never does.
 */
export async function scopedTextQuery(calls: ReefCall[], viewer: Viewer, namespace: string, words: string[], queryFor: (words: string[]) => Query, keep: (row: Match["row"]) => boolean): Promise<WordMatches> {
  const areLong = scopeOf(namespace) === "documents";
  if (!areLong && textStatistics(viewer.db, scopeOf(namespace), namespace, viewer.channelIds).rows <= mostRows) {
    const lists = await scopedWordQueries(calls, viewer, namespace, words, word => queryFor([word]));
    const sums = new Map<Id, Match>();
    for (const { found } of lists) for (const match of found) sums.set(match.id, { ...match, score: match.score + (sums.get(match.id)?.score ?? 0) });
    return { matches: mergeByScore([[...sums.values()].filter(({ row }) => keep(row))], "highest"), frequencies: frequenciesOf(lists) };
  }
  const query = queryFor(words);
  if (words.length < 2 && !areLong) {
    const matches = matchesOf(await scopedQuery(calls, viewer, namespace, [query]));
    return { matches, frequencies: new Map(words.map(word => [stem(word.toLowerCase()), matches.length])) };
  }
  const found: Match[] = [];
  for (let i = 0; i < viewer.channelIds.length; i += channelsPerRequest) {
    const channels = viewer.channelIds.slice(i, i + channelsPerRequest);
    found.push(...matchesOf(await scopedQuery(calls, viewer, namespace, channels.map(() => ({ ...query, filters: undefined })), channels)));
  }
  const matches = mergeByScore([found.filter(({ row }) => keep(row))], "highest").slice(0, mostRows);
  const texts = [...indexedTexts(viewer.db, scopeOf(namespace), matches.map(({ id }) => id)).values()].map(stemsIn);
  return { matches, frequencies: new Map(words.map(word => stem(word.toLowerCase())).map(word => [word, texts.filter(stems => stems.has(word)).length])) };
}

function withViewer(channelIds: Id[], filter: Filter | undefined): Filter {
  const permission: Filter = channelIds.length === 1 ? ["channel_id", "Eq", channelIds[0]] : ["channel_id", "In", channelIds];
  return filter ? ["And", [permission, filter]] : permission;
}

function describeQuery(query: Query): string {
  if (query.group_by) return `count by ${[query.group_by].flat().join(", ")}`;
  if (query.aggregate_by) return "count";
  const [first] = query.rank_by as unknown[];
  if (first === "Sum") return "order by match and boosts";
  if (Array.isArray(first)) return `order by ${(query.rank_by as [string, string][]).map(([field, direction]) => `${field} ${direction}`).join(", ")}`;
  const [field, method] = query.rank_by as [string, string];
  return method === "ANN" || method === "BM25" ? `${method}(${field})` : `order by ${field} ${method}`;
}

const operators: Record<string, string> = { Eq: "=", NotEq: "!=", Gte: ">=", Lt: "<", Gt: ">" };

/** Descriptions of requests end up in pictures and logs, so values that say what or whom somebody looked up are only counted. */
const shownFields = new Set(["ts", "last_ts", "month", "kind", "status"]);

export function describeFilter(filter: Filter): string {
  if (filter[0] === "And" || filter[0] === "Or") return (filter[1] as Filter[]).map(describeFilter).join(filter[0] === "And" ? ", " : " or ");
  if (filter[0] === "Not") return `not (${describeFilter(filter[1] as Filter)})`;
  const [field, operator, value] = filter as [string, string, unknown];
  const count = Array.isArray(value) ? value.length : 1;
  const shown = count > 4 || !shownFields.has(field) ? `[${count} ${count === 1 ? "value" : "values"}]` : JSON.stringify(value);
  return `${field} ${operators[operator] ?? operator} ${shown}`;
}
