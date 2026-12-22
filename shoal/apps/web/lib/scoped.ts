/** The only path from Shoal to a Reef query. It adds the viewer's channel filter, so no caller can leave it out. */
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import type { NamespaceMultiQueryParams, NamespaceMultiQueryResponse } from "@turbopuffer/turbopuffer/resources/namespaces";
import type { DatabaseSync } from "node:sqlite";
import type { Id, ReefCall } from "./contract";
import { measured, queryBackoff, withBackoff } from "./reef";
import { readableChannelIds } from "./store";

export interface Viewer { personId: Id; channelIds: Id[] }
export type Query = NamespaceMultiQueryParams.Query;
export type Result = NamespaceMultiQueryResponse.Result;

export const viewerFor = (db: DatabaseSync, personId: Id): Viewer => ({ personId, channelIds: readableChannelIds(db, personId) });

export async function scopedQuery(calls: ReefCall[], viewer: Viewer, namespace: string, queries: Query[]): Promise<Result[]> {
  const scoped = queries.map(query => ({ ...query, filters: withViewer(viewer, query.filters as Filter | undefined) }));
  const description = [queries.map(describeQuery).join(" + "), `filters ${describeFilter(scoped[0].filters)}`].join(", ");
  const rows = (results: Result[]) => results.reduce((sum, result) => sum + (result.rows?.length ?? result.aggregation_groups?.length ?? 1), 0);
  if (scoped.length === 1) {
    return [await withBackoff(() => measured(calls, { namespace, operation: "query", description }, ns => ns.query(scoped[0]), result => rows([result])), queryBackoff)];
  }
  const response = await withBackoff(() => measured(calls, { namespace, operation: "multi_query", description }, ns => ns.multiQuery({ queries: scoped }), result => rows(result.results)), queryBackoff);
  return response.results;
}

function withViewer(viewer: Viewer, filter: Filter | undefined): Filter {
  const permission: Filter = ["channel_id", "In", viewer.channelIds];
  return filter ? ["And", [permission, filter]] : permission;
}

function describeQuery(query: Query): string {
  if (query.group_by) return `count by ${[query.group_by].flat().join(", ")}`;
  if (query.aggregate_by) return "count";
  const [field, method] = query.rank_by as [string, string];
  return method === "ANN" || method === "BM25" ? `${method}(${field})` : `order by ${field} ${method}`;
}

const operators: Record<string, string> = { Eq: "=", NotEq: "!=", Gte: ">=", Lt: "<" };

/** The index page shows recent requests to everyone, so values that name what somebody looked up are only counted. */
const countedFields = new Set(["id", "topic"]);

export function describeFilter(filter: Filter): string {
  if (filter[0] === "And" || filter[0] === "Or") return (filter[1] as Filter[]).map(describeFilter).join(filter[0] === "And" ? ", " : " or ");
  if (filter[0] === "Not") return `not (${describeFilter(filter[1] as Filter)})`;
  const [field, operator, value] = filter as [string, string, unknown];
  const shown = Array.isArray(value) && (value.length > 4 || countedFields.has(field)) ? `[${value.length} ${value.length === 1 ? "value" : "values"}]` : JSON.stringify(value);
  return `${field} ${operators[operator] ?? operator} ${shown}`;
}
