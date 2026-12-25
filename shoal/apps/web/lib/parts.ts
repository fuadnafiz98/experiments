/**
 * Reads a namespace that has an open and an encrypted part as if it were one. Each query goes only to the parts that can hold rows
 * of its channels, and the answers are merged in the order that the query asked for. It adds no permission of its own: the filter
 * comes from scoped.ts, which also checks the merged answer.
 */
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import type { Namespace, NamespaceMultiQueryParams, NamespaceMultiQueryResponse, NamespaceQueryParams, NamespaceQueryResponse, Row } from "@turbopuffer/turbopuffer/resources/namespaces";
import type { DatabaseSync } from "node:sqlite";
import type { Id } from "./contract";
import { publicChannelIds } from "./store";

type Query = NamespaceMultiQueryParams.Query;
type Result = NamespaceMultiQueryResponse.Result;
type Order = [attribute: string, direction: "asc" | "desc"];

/** The channels that a filter allows, or null when it does not say. */
export function channelsIn(filter: Filter | undefined): Id[] | null {
  if (!filter) return null;
  if (filter[0] === "And") return (filter[1] as Filter[]).map(channelsIn).find(found => found !== null) ?? null;
  if (filter[0] !== "channel_id") return null;
  return filter[1] === "In" ? filter[2] as Id[] : filter[1] === "Eq" ? [filter[2] as Id] : null;
}

/** The attributes that rows are ordered by, or null when they are ranked by a score. */
function orderOf({ rank_by: rank }: Query): Order[] | null {
  if (!Array.isArray(rank)) return null;
  const isOrder = (item: unknown): item is Order => Array.isArray(item) && item.length === 2 && (item[1] === "asc" || item[1] === "desc");
  if (isOrder(rank)) return [rank];
  return (rank as unknown[]).every(isOrder) ? rank as unknown as Order[] : null;
}

const limitOf = ({ limit, top_k }: Query): number => typeof limit === "number" ? limit : limit?.total ?? top_k ?? 10;

/** Each part has to return the skipped rows too, and the attributes that decide the order. */
function forOnePart(query: Query): Query {
  if (!query.rank_by) return query;
  const offset = query.offset ?? 0;
  const order = orderOf(query)?.map(([attribute]) => attribute).filter(attribute => attribute !== "id") ?? [];
  const wanted = query.include_attributes;
  const limit = typeof query.limit === "object" ? { ...query.limit, total: limitOf(query) + offset } : limitOf(query) + offset;
  return { ...query, top_k: undefined, limit, offset: undefined, ...(order.length ? { include_attributes: wanted === true ? true : [...new Set([...Array.isArray(wanted) ? wanted : [], ...order])] } : {}) };
}

const compare = (a: unknown, b: unknown): number => a === b ? 0 : a === undefined || a === null ? 1 : b === undefined || b === null ? -1 : a < b ? -1 : 1;

function mergeRows(query: Query, rows: Row[], fused: boolean): Row[] {
  const order = fused ? null : orderOf(query);
  // Vector searches return distances, everything else scores. A reranker replaces distances by scores.
  const nearestFirst = !fused && !(query as { rerank_by?: unknown }).rerank_by && Array.isArray(query.rank_by) && (query.rank_by[1] === "ANN" || query.rank_by[1] === "kNN");
  const difference = (a: Row, b: Row): number => {
    for (const [attribute, direction] of order ?? []) {
      const found = compare(a[attribute], b[attribute]);
      if (found) return direction === "asc" ? found : -found;
    }
    return order ? 0 : (Number(a.$dist) - Number(b.$dist)) * (nearestFirst ? 1 : -1);
  };
  const offset = fused ? 0 : query.offset ?? 0;
  return [...rows].sort((a, b) => difference(a, b) || compare(a.id, b.id)).slice(offset, offset + limitOf(query));
}

export function mergeResults(query: Query, results: Result[], fused = false): Result {
  if (results.length === 1 && !query.offset) return results[0]!;
  // A channel is in one part only, and scoped.ts groups by channel, so no group occurs twice.
  if (query.group_by) return { aggregation_groups: results.flatMap(({ aggregation_groups: groups = [] }) => groups) };
  if (query.aggregate_by) {
    const sums: Record<string, number> = {};
    for (const { aggregations = {} } of results) for (const [name, value] of Object.entries(aggregations)) sums[name] = (sums[name] ?? 0) + Number(value);
    return { aggregations: sums };
  }
  return { rows: mergeRows(query, results.flatMap(({ rows = [] }) => rows), fused) };
}

interface Answer { results: Result[]; performance: NamespaceMultiQueryResponse["performance"]; billing: NamespaceQueryResponse["billing"] }

export function readParts(db: DatabaseSync, open: Namespace, sealed: Namespace): Namespace {
  async function ask(queries: Query[], shared: Omit<NamespaceMultiQueryParams, "queries">, options?: Parameters<Namespace["query"]>[1]): Promise<Answer> {
    const publicIds = publicChannelIds(db);
    const fused = shared.rerank_by !== undefined;
    const needs = (query: Query, isPublic: boolean): boolean => {
      const channels = channelsIn(query.filters as Filter | undefined);
      return !channels || (isPublic && !channels.length) || channels.some(id => publicIds.has(id) === isPublic);
    };
    const found: Result[][] = (fused ? [0] : queries).map(() => []);
    const answers: Pick<Answer, "performance" | "billing">[] = [];
    // One after the other, because requests that overlap slow each other down in a single Reef process.
    for (const [part, isPublic] of [[open, true], [sealed, false]] as const) {
      const asked = fused ? queries.some(query => needs(query, isPublic)) ? queries.map((_, index) => index) : [] : queries.flatMap((query, index) => needs(query, isPublic) ? [index] : []);
      if (!asked.length) continue;
      const wanted = asked.map(index => fused ? queries[index]! : forOnePart(queries[index]!));
      if (wanted.length === 1 && !fused) {
        const answer = await part.query({ ...shared, ...wanted[0] } as NamespaceQueryParams, options);
        found[asked[0]!]!.push(answer);
        answers.push(answer);
      } else {
        const answer = await part.multiQuery({ ...shared, queries: wanted }, options);
        answer.results.forEach((result, index) => found[fused ? 0 : asked[index]!]!.push(result));
        answers.push(answer);
      }
    }
    const [first] = answers;
    const sum = (field: "server_total_ms" | "exhaustive_search_count" | "query_execution_ms") => answers.reduce((total, { performance }) => total + (performance[field] ?? 0), 0);
    const fusedQuery = { ...queries[0], limit: shared.limit ?? limitOf(queries[0]!) } as Query;
    return {
      results: found.map((results, index) => mergeResults(fused ? fusedQuery : queries[index]!, results, fused)), billing: first!.billing,
      performance: { ...first!.performance, server_total_ms: sum("server_total_ms"), query_execution_ms: sum("query_execution_ms"), exhaustive_search_count: sum("exhaustive_search_count") },
    };
  }
  return withQueries(open, {
    async query(query: NamespaceQueryParams, options?: Parameters<Namespace["query"]>[1]) {
      const { results, ...rest } = await ask([query as Query], {}, options);
      return { ...results[0], ...rest };
    },
    async multiQuery({ queries, ...shared }: NamespaceMultiQueryParams, options?: Parameters<Namespace["query"]>[1]) {
      return ask(queries, shared, options);
    },
  } as Queries);
}

export type Queries = Pick<Namespace, "query" | "multiQuery">;
/** The same namespace with other ways to ask it. */
export const withQueries = (namespace: Namespace, queries: Queries): Namespace =>
  new Proxy(namespace, { get: (target, name) => name in queries ? queries[name as keyof Queries] : Reflect.get(target, name) });

const nothing: Omit<NamespaceQueryResponse, "performance" | "billing"> & Result = { aggregation_groups: [], aggregations: {}, rows: [] };
const noWork = { performance: { server_total_ms: 0, exhaustive_search_count: 0 }, billing: {} } as unknown as Pick<NamespaceQueryResponse, "performance" | "billing">;

/**
 * Reads a namespace that does not exist yet as an empty one while its first rows wait in the queue, as they can at the start of a
 * year. Without waiting rows it stays an error, because then somebody has to run the indexing.
 */
export function emptyWhileWaiting(namespace: Namespace, isWaiting: () => boolean): Namespace {
  const orEmpty = async <T>(ask: () => PromiseLike<T>, empty: T): Promise<T> => {
    try {
      return await ask();
    } catch (error) {
      if ((error as { status?: number }).status === 404 && isWaiting()) return empty;
      throw error;
    }
  };
  return withQueries(namespace, {
    query: ((query, options) => orEmpty(() => namespace.query(query, options), { ...nothing, ...noWork })) as Queries["query"],
    multiQuery: ((params, options) => orEmpty(() => namespace.multiQuery(params, options), { results: (params.rerank_by ? [0] : params.queries).map(() => nothing), ...noWork })) as Queries["multiQuery"],
  });
}
