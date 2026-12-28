import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import type { NamespaceMultiQueryParams, NamespaceMultiQueryResponse } from "@turbopuffer/turbopuffer/resources/namespaces";
import type { DatabaseSync } from "node:sqlite";
import { capabilities } from "./capabilities";
import type { Id, ReefCall, SearchScope } from "./contract";
import { scopeOf } from "./namespaces";
import { completed } from "./app-query";
import { currentRows } from "./index-writes";
import { waitingIn, waits } from "./outdated";
import { measured, queryBackoff, withBackoff } from "./reef";
import type { Range } from "./highlight";
import type { Ranked } from "./rank";
import { indexedFacts, indexedTexts, isAdministrator, searchedChannelIds, textStatistics } from "./store";

/**
 * Who asks, the channels they may read and search, and a signal that ends when they stop waiting.
 * Archived channels are not among `channelIds`.
 */
export interface Viewer { db: DatabaseSync; personId: Id; isAdministrator: boolean; channelIds: Id[]; signal?: AbortSignal; explains?: boolean }
export type Query = NamespaceMultiQueryParams.Query;
export type Result = NamespaceMultiQueryResponse.Result;

export const viewerFor = (db: DatabaseSync, personId: Id, signal?: AbortSignal): Viewer => ({ db, personId, isAdministrator: isAdministrator(db, personId), channelIds: [...searchedChannelIds(db, personId)], signal });

/**
 * Returns the channels of a viewer that they may still read.
 * An answer of the agent takes a while, and somebody can leave a channel or archive it meanwhile.
 */
export function readableNow(viewer: Viewer): Set<Id> {
  const now = new Set(searchedChannelIds(viewer.db, viewer.personId));
  return new Set(viewer.channelIds.filter(id => now.has(id)));
}

/** Returns the same person, limited to some of the channels they may read. */
export const within = (viewer: Viewer, channelIds: Id[] | undefined): Viewer =>
  channelIds?.length ? { ...viewer, channelIds: viewer.channelIds.filter(id => channelIds.includes(id)) } : viewer;

/**
 * Runs queries with the permissions of a person and checks every row and group that comes back against the app database.
 * No content of a query to Reef may reach a person except through this file, so a hidden channel stays hidden even if the index ignored
 * the filter. With `channels`, each query reads only the channel at its position. `onHidden` is called when Reef counted something that
 * the person cannot read, which means that its other counts may be wrong too. Rows whose write waits are read from the app database when
 * Reef has answered, so a row that moves during the request counts for its new channel only.
 */
export async function scopedQuery(calls: ReefCall[], viewer: Viewer, namespace: string, queries: Query[], channels?: Id[], onHidden?: () => void): Promise<Result[]> {
  if (!viewer.channelIds.length) return queries.map(query => query.rank_by ? { rows: [] } : { aggregation_groups: [] });
  const permitted = queries.map((query, index) => ({ ...query, filters: withViewer(channels ? [channels[index]] : viewer.channelIds, query.filters as Filter | undefined) }));
  const waiting = waitingIn(viewer.db, namespace);
  const scoped = waiting.without.length ? permitted.map(query => loadsAllMatches(query) ? query : { ...query, filters: ["And", [query.filters, ...waiting.without]] as Filter }) : permitted;
  const description = channels ? `${describeQuery(queries[0])} in each of ${channels.length} channels`
    : [queries.map(describeQuery).join(" + "), `filters ${describeFilter(permitted[0].filters)}`].join(", ");
  const person = personOf(viewer);
  const read = (results: Result[]) => {
    const { value, rows } = checked(viewer, namespace, results);
    if (results.some(({ aggregation_groups: groups }, index) => (groups?.length ?? 0) > (value[index]!.aggregation_groups?.length ?? 0))) onHidden?.();
    if (!waiting.ids.size) return { value, rows };
    const readable = [...readableNow(viewer)];
    const isUnchanged = waitingIn(viewer.db, namespace) === waiting;
    const current = isUnchanged ? waiting : { ...waiting, rows: currentRows(viewer.db, namespace, [...waiting.ids]) };
    return { rows, value: value.map((result, index) => completed(viewer.db, scopeOf(namespace), namespace, { ...permitted[index]!, filters: ["And", [permitted[index]!.filters, ["channel_id", "In", readable]]] as Filter }, result, current, viewer.channelIds)) };
  };
  if (scoped.length === 1) {
    return withBackoff(() => measured(calls, { namespace, operation: "query", description }, ns => ns.query(scoped[0], { signal: viewer.signal }), result => read([result]), person), queryBackoff);
  }
  return withBackoff(() => measured(calls, { namespace, operation: "multi_query", description }, ns => ns.multiQuery({ queries: scoped }, { signal: viewer.signal }), result => read(result.results), person), queryBackoff);
}

const personOf = ({ personId, isAdministrator: showsWork, explains }: Viewer) => ({ id: personId, showsWork, explains });

/** The most rows Reef returns. */
export const mostRows = 10_000;
const loadsAllMatches = ({ rank_by: rank, limit }: Query): boolean => Array.isArray(rank) && rank[1] === "BM25" && limit === mostRows;

function checked(viewer: Viewer, namespace: string, results: Result[]) {
  const value = readableOnly(viewer, scopeOf(namespace), results);
  return { value, rows: value.reduce((sum, result) => sum + (result.rows?.length ?? result.aggregation_groups?.length ?? 0), 0) };
}

export interface Fusion {
  weights: number[];
  limit: number;
  onePer?: string;
}

/**
 * Runs several rankings that Reef merges into one by reciprocal rank fusion, and returns the fused scores.
 * Rows whose write waits are left out, because only Reef can fuse. The caller has to put them in their place.
 */
export async function scopedFusion(calls: ReefCall[], viewer: Viewer, namespace: string, queries: Query[], { weights, limit, onePer }: Fusion): Promise<Match[]> {
  const waiting = waitingIn(viewer.db, namespace);
  const permitted = queries.map(query => ({ ...query, filters: withViewer(viewer.channelIds, query.filters as Filter | undefined) }));
  const scoped = waiting.without.length ? permitted.map(query => ({ ...query, filters: ["And", [query.filters, ...waiting.without]] as Filter })) : permitted;
  const description = `${queries.map(describeQuery).join(" + ")}, fused by Reef (RRF, weights ${weights.join(" and ")})${onePer ? `, one per ${onePer}` : ""}, filters ${describeFilter(permitted[0]!.filters)}`;
  const total = (onePer ? { total: limit, per: { attributes: [onePer], limit: 1 } } : limit) as NamespaceMultiQueryParams["limit"];
  const matches = matchesOf(await withBackoff(() => measured(calls, { namespace, operation: "multi_query", description },
    ns => ns.multiQuery({ queries: scoped, rerank_by: ["RRF", { weights }], limit: total }, { signal: viewer.signal }),
    result => checked(viewer, namespace, result.results), personOf(viewer)), queryBackoff));
  return matches.filter(({ id }) => !waits(waiting, scopeOf(namespace), id));
}

/** Whether the write about a row still waits, so that Reef knows it differently or not at all. */
export const isWaiting = (viewer: Viewer, namespace: string, id: Id): boolean => waits(waitingIn(viewer.db, namespace), scopeOf(namespace), id);

interface Fragment { text?: unknown; fragment_range?: unknown; match_ranges?: unknown }

const isRange = (value: unknown, length: number): value is Range =>
  Array.isArray(value) && value.length === 2 && value.every(Number.isInteger) && value[0] >= 0 && value[0] <= value[1] && value[1] <= length;

/**
 * Returns where Reef found the words, for each name in `highlights`, as positions in the app's own text.
 * The sentences that Reef sends are only compared. A row counts if it may be read and the app database has the same sentence at the same
 * place, and rows whose text differs are left out.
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
    }, personOf(viewer)), queryBackoff);
  return found;
}

/**
 * Returns the rows of a query with the scores that a reranking model gives their text.
 * Reef has to send the text along for this, and it is dropped here.
 */
export async function scopedRerank(calls: ReefCall[], viewer: Viewer, namespace: string, query: Query, rerank: { model: string; query: string; attribute: string }): Promise<Match[]> {
  const filters = withViewer(viewer.channelIds, query.filters as Filter | undefined);
  return matchesOf(await withBackoff(() => measured(calls, { namespace, operation: "query", description: `rerank ${query.limit} rows with ${rerank.model}, filters ${describeFilter(filters)}` },
    ns => ns.query({ ...query, filters, include_attributes: [rerank.attribute], rerank_by: rerank }, { signal: viewer.signal }),
    result => checked(viewer, namespace, [result]), personOf(viewer)), queryBackoff));
}

/**
 * Returns the vectors of some rows, to measure searches with.
 * A vector says something about its text, so only those of rows that pass the permission check are returned, and without the ids.
 */
export async function scopedVectors(calls: ReefCall[], viewer: Viewer, namespace: string, attribute: string, limit: number): Promise<number[][]> {
  const filters = withViewer(viewer.channelIds, undefined);
  return withBackoff(() => measured(calls, { namespace, operation: "query", description: `${limit} vectors to compare, filters ${describeFilter(filters)}` },
    ns => ns.query({ rank_by: ["id", "desc"], limit, filters, include_attributes: [attribute] }, { signal: viewer.signal }),
    result => {
      const allowed = new Set(matchesOf(readableOnly(viewer, scopeOf(namespace), [result])).map(({ id }) => id));
      const value = (result.rows ?? []).filter(row => allowed.has(String(row.id)) && Array.isArray(row[attribute])).map(row => row[attribute] as number[]);
      return { value, rows: value.length };
    }, personOf(viewer)), queryBackoff);
}

/** Returns the filter of every search of this person, for requests about a search that answer without any row. */
export const viewerFilter = (viewer: Viewer): Filter => withViewer(viewer.channelIds, undefined);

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

const queriesPerRequest = 16;
const channelsPerRequest = 8;

const readsAllAbove = 1 / 4;
const alwaysListed = 100;

/**
 * Returns how many of `wanted` ids one condition may list, so that Reef looks them up instead of reading everything.
 * A newer Reef looks up any number. The released version reads the whole namespace when more than a quarter of its rows are in a list of
 * ids.
 */
export const idsAtOnce = async (viewer: Viewer, namespace: string, wanted: number): Promise<number> =>
  (await capabilities()).fromIndex ? wanted : Math.min(wanted, Math.max(alwaysListed, Math.floor(textStatistics(viewer.db, scopeOf(namespace), namespace, viewer.channelIds).rows * readsAllAbove)));

/**
 * Returns the rows that contain each word, one list per word, which also tells in how many texts each word is.
 * Reef answers a single word from its index alone, but the released version reads the whole namespace for several words in one query or
 * any further condition. Only the rows are taken from Reef. Its scores count rows that this person cannot read, so common-scale.ts
 * computes its own.
 */
export async function scopedWordQueries(calls: ReefCall[], viewer: Viewer, namespace: string, words: string[], queryFor: (words: string[]) => Query): Promise<{ word: string; found: Match[] }[]> {
  const lists: { word: string; found: Match[] }[] = [];
  for (let i = 0; i < words.length; i += queriesPerRequest) {
    const group = words.slice(i, i + queriesPerRequest);
    const results = await scopedQuery(calls, viewer, namespace, group.map(word => ({ ...queryFor([word]), filters: undefined })));
    group.forEach((word, index) => lists.push({ word, found: matchesOf([results[index]!]) }));
  }
  return lists;
}

/**
 * Returns the rows with any of the words, asked once per channel.
 * This is for namespaces where a word can be in more than 10,000 rows, the most that one list has, because a single channel seldom has as
 * many. With one channel in the condition the released Reef also never reads everything (`readsAllAbove`), so it is asked for documents in
 * this way.
 */
export async function scopedChannelQueries(calls: ReefCall[], viewer: Viewer, namespace: string, query: Query): Promise<Match[]> {
  const found: Match[] = [];
  for (let i = 0; i < viewer.channelIds.length; i += channelsPerRequest) {
    const channels = viewer.channelIds.slice(i, i + channelsPerRequest);
    found.push(...matchesOf(await scopedQuery(calls, viewer, namespace, channels.map(() => ({ ...query, filters: undefined })), channels)));
  }
  return found;
}

function withViewer(channelIds: Id[], filter: Filter | undefined): Filter {
  const permission: Filter = channelIds.length === 1 ? ["channel_id", "Eq", channelIds[0]] : ["channel_id", "In", channelIds];
  return filter ? ["And", [permission, filter]] : permission;
}

function describeQuery(query: Query): string {
  if (query.group_by) return `count by ${[query.group_by].flat().join(", ")}`;
  if (query.aggregate_by) return "count";
  const [first] = query.rank_by as unknown[];
  if (first === "Sum") return JSON.stringify(query.rank_by).includes("Decay") ? "order by match and boosts" : "the order by words";
  if (Array.isArray(first)) return `order by ${(query.rank_by as [string, string][]).map(([field, direction]) => `${field} ${direction}`).join(", ")}`;
  const [field, method] = query.rank_by as [string, string];
  const { max_distance: most } = query as { max_distance?: number };
  return method === "ANN" || method === "BM25" ? `${method}(${field})${most === undefined ? "" : ` up to distance ${most}`}` : `order by ${field} ${method}`;
}

const operators: Record<string, string> = { Eq: "=", NotEq: "!=", Gte: ">=", Lt: "<", Gt: ">" };

const shownFields = new Set(["ts", "last_ts", "month", "kind", "status"]);

export function describeFilter(filter: Filter): string {
  if (filter[0] === "And" || filter[0] === "Or") return (filter[1] as Filter[]).map(describeFilter).join(filter[0] === "And" ? ", " : " or ");
  if (filter[0] === "Not") return `not (${describeFilter(filter[1] as Filter)})`;
  const [field, operator, value] = filter as [string, string, unknown];
  const count = Array.isArray(value) ? value.length : 1;
  const shown = count > 4 || !shownFields.has(field) ? `[${count} ${count === 1 ? "value" : "values"}]` : JSON.stringify(value);
  return `${field} ${operators[operator] ?? operator} ${shown}`;
}
