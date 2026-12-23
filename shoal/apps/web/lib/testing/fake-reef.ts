/** A stand-in for Reef that records every request, so tests can check what Shoal asks for. */
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { gunzipSync } from "node:zlib";

export interface RecordedQuery { namespace: string; query: { filters?: unknown; rank_by?: unknown[]; aggregate_by?: unknown; group_by?: string[]; limit?: number } }

interface Options {
  /** Rows for a ranked query. */
  rows: (query: RecordedQuery) => { id: string; $dist: number; ts?: string; last_ts?: string }[];
}

export async function startFakeReef({ rows }: Options) {
  const queries: RecordedQuery[] = [];
  const writes: { namespace: string; body: Record<string, unknown> }[] = [];
  const answer = (recorded: RecordedQuery) => {
    queries.push(recorded);
    if (recorded.query.group_by) return { aggregation_groups: [Object.fromEntries([...recorded.query.group_by.map(field => [field, field === "month" ? "2025-01" : "c1"]), ["count", 1]])] };
    if (recorded.query.aggregate_by) return { aggregations: { count: 1 } };
    return { rows: rows(recorded) };
  };
  const server = createServer((request, response) => {
    const chunks: Buffer[] = [];
    request.on("data", (chunk: Buffer) => chunks.push(chunk));
    request.on("end", () => {
      const raw = Buffer.concat(chunks);
      const body = raw.length ? JSON.parse((request.headers["content-encoding"] === "gzip" ? gunzipSync(raw) : raw).toString()) : {};
      const [, namespace, action] = request.url!.match(/\/namespaces\/([^/?]+)(?:\/([^?]+))?/)!;
      const performance = { server_total_ms: 1, exhaustive_search_count: 0 };
      let result: object;
      if (action !== "query") {
        writes.push({ namespace, body });
        result = { status: "OK", rows_affected: 1, performance };
      } else if (body.queries) {
        result = { results: (body.queries as RecordedQuery["query"][]).map(query => answer({ namespace, query })), performance };
      } else {
        result = { ...answer({ namespace, query: body }), performance };
      }
      response.setHeader("content-type", "application/json");
      response.end(JSON.stringify(result));
    });
  });
  await new Promise<void>(resolve => server.listen(0, "127.0.0.1", resolve));
  process.env.REEF_URL = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  process.env.REEF_API_KEY = "test-key";
  // Whoever runs the tests may have a neural model configured for the real one.
  delete process.env.REEF_EMBED_MODEL;
  return { queries, writes, stop: () => { server.closeAllConnections(); server.close(); } };
}
