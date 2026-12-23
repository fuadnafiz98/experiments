/** The only path from Shoal to a Reef query. It adds the viewer's channel filter, so no caller can leave it out. */
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import type { NamespaceMultiQueryParams, NamespaceMultiQueryResponse } from "@turbopuffer/turbopuffer/resources/namespaces";
import type { DatabaseSync } from "node:sqlite";
import type { Id, ReefCall } from "./contract";
import { measured, queryBackoff, withBackoff } from "./reef";
import { mergeByScore, type Ranked } from "./rank";
import { readableChannelIds } from "./store";

/** Who asks, what they may read, and a signal that ends when they stop waiting. */
export interface Viewer { personId: Id; channelIds: Id[]; signal?: AbortSignal }
export type Query = NamespaceMultiQueryParams.Query;
export type Result = NamespaceMultiQueryResponse.Result;

export const viewerFor = (db: DatabaseSync, personId: Id, signal?: AbortSignal): Viewer => ({ personId, channelIds: readableChannelIds(db, personId), signal });

/** The same person, limited to some of the channels they may read. */
export const within = (viewer: Viewer, channelIds: Id[] | undefined): Viewer =>
  channelIds?.length ? { ...viewer, channelIds: viewer.channelIds.filter(id => channelIds.includes(id)) } : viewer;

/** With `channels`, each query reads only the channel at its position. */
export async function scopedQuery(calls: ReefCall[], viewer: Viewer, namespace: string, queries: Query[], channels?: Id[]): Promise<Result[]> {
  const scoped = queries.map((query, index) => ({ ...query, filters: withViewer(channels ? [channels[index]] : viewer.channelIds, query.filters as Filter | undefined) }));
  const description = channels ? `${describeQuery(queries[0])} in each of ${channels.length} channels`
    : [queries.map(describeQuery).join(" + "), `filters ${describeFilter(scoped[0].filters)}`].join(", ");
  const rows = (results: Result[]) => results.reduce((sum, result) => sum + (result.rows?.length ?? result.aggregation_groups?.length ?? 1), 0);
  if (scoped.length === 1) {
    return [await withBackoff(() => measured(calls, { namespace, operation: "query", description }, ns => ns.query(scoped[0], { signal: viewer.signal }), result => rows([result])), queryBackoff)];
  }
  const response = await withBackoff(() => measured(calls, { namespace, operation: "multi_query", description }, ns => ns.multiQuery({ queries: scoped }, { signal: viewer.signal }), result => rows(result.results)), queryBackoff);
  return response.results;
}

/** A ranked row with the attributes that were asked for. */
export interface Match extends Ranked { row: Record<string, unknown> }

export const matchesOf = (results: Result[]): Match[] => results.flatMap(({ rows = [] }) => rows.map(row => ({ id: String(row.id), score: Number(row.$dist), row })));

/** Reef accepts at most 16 queries in one request. */
const queriesPerRequest = 16;

/**
 * The rows of one BM25 query, best first. Once words are common, Reef reads the whole namespace for a list of channels, or for
 * a channel with any other condition, but not for a single channel. So several words are asked once per channel, and `keep`
 * applies the other conditions to the rows. Rows and scores are the same, in a fraction of the time.
 */
export async function scopedTextQuery(calls: ReefCall[], viewer: Viewer, namespace: string, query: Query, words: number, keep: (row: Match["row"]) => boolean): Promise<Match[]> {
  if (words < 2 || (viewer.channelIds.length < 2 && !query.filters)) return matchesOf(await scopedQuery(calls, viewer, namespace, [query]));
  const found: Match[] = [];
  for (let i = 0; i < viewer.channelIds.length; i += queriesPerRequest) {
    const channels = viewer.channelIds.slice(i, i + queriesPerRequest);
    found.push(...matchesOf(await scopedQuery(calls, viewer, namespace, channels.map(() => ({ ...query, filters: undefined })), channels)));
  }
  return mergeByScore([found.filter(({ row }) => keep(row))], "highest").slice(0, query.limit as number);
}

function withViewer(channelIds: Id[], filter: Filter | undefined): Filter {
  const permission: Filter = channelIds.length === 1 ? ["channel_id", "Eq", channelIds[0]] : ["channel_id", "In", channelIds];
  return filter ? ["And", [permission, filter]] : permission;
}

function describeQuery(query: Query): string {
  if (query.group_by) return `count by ${[query.group_by].flat().join(", ")}`;
  if (query.aggregate_by) return "count";
  const [field, method] = query.rank_by as [string, string];
  return method === "ANN" || method === "BM25" ? `${method}(${field})` : `order by ${field} ${method}`;
}

const operators: Record<string, string> = { Eq: "=", NotEq: "!=", Gte: ">=", Lt: "<" };

/** The index page shows recent requests to everyone, so values that say what or whom somebody looked up are only counted. */
const shownFields = new Set(["ts", "last_ts", "month", "kind", "status"]);

export function describeFilter(filter: Filter): string {
  if (filter[0] === "And" || filter[0] === "Or") return (filter[1] as Filter[]).map(describeFilter).join(filter[0] === "And" ? ", " : " or ");
  if (filter[0] === "Not") return `not (${describeFilter(filter[1] as Filter)})`;
  const [field, operator, value] = filter as [string, string, unknown];
  const count = Array.isArray(value) ? value.length : 1;
  const shown = count > 4 || !shownFields.has(field) ? `[${count} ${count === 1 ? "value" : "values"}]` : JSON.stringify(value);
  return `${field} ${operators[operator] ?? operator} ${shown}`;
}
