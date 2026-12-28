import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { gunzipSync } from "node:zlib";

export interface RecordedQuery { namespace: string; query: { max_distance?: number; filters?: unknown; rank_by?: unknown[]; aggregate_by?: unknown; group_by?: string[]; limit?: number | { total: number; per?: object }; compute_attributes?: Record<string, unknown[]>; rerank_by?: unknown; include_attributes?: unknown } }

interface Options {
  rows: (query: RecordedQuery) => ({ id: string; $dist: number } & Record<string, unknown>)[];
  groups?: (query: RecordedQuery) => Record<string, unknown>[];
  failure?: (query: RecordedQuery) => { status: number; error: string } | undefined;
  writeFailure?: (write: { namespace: string; body: Record<string, unknown> }) => { status: number; error: string; headers?: Record<string, string> } | undefined;
  fromIndex?: boolean;
  namespaces?: string[];
  patterns?: "up-to-date" | "updating";
}

class Failure extends Error {
  constructor(readonly status: number, message: string, readonly headers: Record<string, string> = {}) { super(message); }
}

/** Starts a stand-in for Reef that records every request, so that tests can check what Shoal asks for. */
export async function startFakeReef({ rows, groups, failure, writeFailure, fromIndex, namespaces = [], patterns }: Options) {
  const queries: RecordedQuery[] = [];
  const writes: { namespace: string; body: Record<string, unknown> }[] = [];
  const fusions: { namespace: string; rerank_by: unknown; limit: unknown }[] = [];
  const answer = (recorded: RecordedQuery) => {
    queries.push(recorded);
    const failed = failure?.(recorded);
    if (failed) throw new Failure(failed.status, failed.error);
    if (recorded.query.group_by && groups) return { aggregation_groups: groups(recorded) };
    if (recorded.query.group_by) return { aggregation_groups: [Object.fromEntries([...recorded.query.group_by.map(field => [field, field === "month" ? "2025-01" : "c1"]), ["count", 1]])] };
    if (recorded.query.aggregate_by) return { aggregations: { count: 1 } };
    return { rows: rows(recorded) };
  };
  const fuse = (results: { rows?: ReturnType<Options["rows"]> }[], weights: number[], limit: number) => {
    const scores = new Map<string, number>();
    results.forEach(({ rows = [] }, list) => rows.forEach(({ id }, index) => scores.set(id, (scores.get(id) ?? 0) + (weights[list] ?? 1) / (60 + index + 1))));
    const known = new Map(results.flatMap(({ rows = [] }) => rows.map(row => [row.id, row] as const)));
    return { rows: [...scores].sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1)).slice(0, limit).map(([id, $dist]) => ({ ...known.get(id)!, $dist })) };
  };
  const server = createServer((request, response) => {
    const chunks: Buffer[] = [];
    request.on("data", (chunk: Buffer) => chunks.push(chunk));
    request.on("end", () => {
      const raw = Buffer.concat(chunks);
      const body = raw.length ? JSON.parse((request.headers["content-encoding"] === "gzip" ? gunzipSync(raw) : raw).toString()) : {};
      const [, namespace, action] = request.url!.match(/\/namespaces\/([^/?]+)(?:\/([^?]+))?/) ?? [];
      if (request.url === "/metrics") { response.end(fromIndex ? "reef_query_plans_total 0\n" : ""); return; }
      if (!namespace) {
        const prefix = new URL(request.url!, "http://localhost").searchParams.get("prefix") ?? "";
        response.setHeader("content-type", "application/json");
        response.end(JSON.stringify({ namespaces: namespaces.filter(id => id.startsWith(prefix)).map(id => ({ id })) }));
        return;
      }
      const performance = { server_total_ms: 1, exhaustive_search_count: 0 };
      let result: object;
      response.setHeader("content-type", "application/json");
      try {
        if (action === "metadata") {
          result = { schema: patterns ? { text: { type: "string", regex: true } } : {}, index: { status: patterns } };
        } else if (action !== "query") {
          const failed = writeFailure?.({ namespace, body });
          if (failed) throw new Failure(failed.status, failed.error, failed.headers);
          writes.push({ namespace, body });
          result = { status: "OK", rows_affected: 1, performance };
        } else if (body.queries) {
          const results = (body.queries as RecordedQuery["query"][]).map(query => answer({ namespace, query }));
          fusions.push(...(body.rerank_by ? [{ namespace, rerank_by: body.rerank_by, limit: body.limit }] : []));
          result = { results: body.rerank_by ? [fuse(results as Parameters<typeof fuse>[0], body.rerank_by[1]?.weights ?? [], body.limit?.total ?? body.limit)] : results, performance };
        } else {
          if (patterns) response.setHeader("x-reef-plan", patterns === "up-to-date" ? "candidates" : "scan");
          result = { ...answer({ namespace, query: body }), performance };
        }
      } catch (error) {
        if (!(error instanceof Failure)) throw error;
        response.statusCode = error.status;
        for (const [name, value] of Object.entries(error.headers)) response.setHeader(name, value);
        result = { status: "error", error: error.message };
      }
      response.end(JSON.stringify(result));
    });
  });
  await new Promise<void>(resolve => server.listen(0, "127.0.0.1", resolve));
  process.env.REEF_URL = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  process.env.REEF_API_KEY = "test-key";
  delete process.env.REEF_EMBED_MODEL;
  return { queries, fusions, writes, stop: () => { server.closeAllConnections(); server.close(); } };
}
