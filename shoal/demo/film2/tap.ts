/**
 * Sits between Shoal and Reef while a film is recorded. It passes every request on unchanged, and notes which API it used and how long
 * Reef needed. So the strip shows what Reef really answered, also for work whose answer in the app does not list its requests.
 */
import http from "node:http";
import { brotliDecompressSync, gunzipSync, inflateSync, zstdDecompressSync } from "node:zlib";
import { type ApiId, apisIn } from "./reef-apis";

/** Times are milliseconds since 1970, like `performance.timeOrigin + performance.now()` in the browser. */
export interface Passed { startedAt: number; endedAt: number; method: string; path: string; status: number; apis: ApiId[]; embeddingMs: number; /** How Reef found the rows, from the plan that it names in its answer. */ paths: string[] }

export interface ReefUse {
  /** Time in which at least one request was with Reef, without the time that Reef waited for the embedding model. */
  reefMs: number; embeddingMs: number; requests: number; apis: ApiId[]; paths: string[];
  /** Each endpoint with its number of requests, most used first. */
  endpoints: [string, number][];
}

const unpack: Record<string, (data: Buffer) => Buffer> = { gzip: gunzipSync, br: brotliDecompressSync, deflate: inflateSync, zstd: zstdDecompressSync };

function readJson(data: Buffer, encoding: string | undefined): unknown {
  try {
    return JSON.parse((unpack[encoding ?? ""]?.(data) ?? data).toString());
  } catch {
    return null;
  }
}

const now = () => performance.timeOrigin + performance.now();
const collect = async (stream: AsyncIterable<Buffer>) => { const parts: Buffer[] = []; for await (const part of stream) parts.push(part); return Buffer.concat(parts); };

export class Tap {
  readonly passed: Passed[] = [];
  private readonly server = http.createServer((incoming, answer) => void this.pass(incoming, answer).catch(() => answer.destroy()));
  private readonly agent = new http.Agent({ keepAlive: true });

  constructor(private readonly target: string) {}

  listen = (port: number): Promise<void> => new Promise((resolve, reject) => { this.server.once("error", reject); this.server.listen(port, "127.0.0.1", resolve); });
  close = (): void => { this.server.closeAllConnections(); this.server.close(); this.agent.destroy(); };

  private async pass(incoming: http.IncomingMessage, answer: http.ServerResponse): Promise<void> {
    const startedAt = now();
    const sent = await collect(incoming);
    const url = new URL(incoming.url!, this.target);
    const reply = await new Promise<http.IncomingMessage>((resolve, reject) => {
      const request = http.request(url, { method: incoming.method, headers: { ...incoming.headers, host: url.host }, agent: this.agent }, resolve);
      request.on("error", reject);
      // When Shoal gives up on a request, Reef has to notice it as it would without the tap.
      answer.on("close", () => { if (!answer.writableFinished) request.destroy(); });
      request.end(sent);
    });
    const received = await collect(reply);
    const endedAt = now();
    answer.writeHead(reply.statusCode!, reply.headers).end(received);
    const timing = (readJson(received, reply.headers["content-encoding"]) as { performance?: { embedding_ms?: number } } | null)?.performance;
    const request = { method: incoming.method!, path: decodeURIComponent(url.pathname), body: readJson(sent, incoming.headers["content-encoding"]) };
    this.passed.push({ startedAt, endedAt, method: request.method, path: request.path, status: reply.statusCode!, apis: apisIn(request), embeddingMs: timing?.embedding_ms ?? 0,
      paths: String(reply.headers["x-reef-plan"] ?? "").split(",").map(path => path.trim()).filter(Boolean) });
  }

  /** What Reef did between two moments. */
  between(from: number, to: number): ReefUse {
    const mine = this.passed.filter(item => item.startedAt >= from && item.startedAt <= to).sort((a, b) => a.startedAt - b.startedAt);
    let busy = 0, until = from;
    for (const { startedAt, endedAt } of mine) {
      busy += Math.max(0, Math.min(endedAt, to) - Math.max(startedAt, until));
      until = Math.max(until, endedAt);
    }
    // Several requests report the same shared wait for the embedding model, so the longest one counts and not their sum.
    const embeddingMs = Math.min(busy, Math.max(0, ...mine.map(item => item.embeddingMs)));
    const endpoints = new Map<string, number>();
    for (const { method, path } of mine) {
      const name = `${method} ${path.replace(/^(\/v\d\/namespaces\/)[^/]+/, "$1…")}`;
      endpoints.set(name, (endpoints.get(name) ?? 0) + 1);
    }
    return { reefMs: busy - embeddingMs, embeddingMs, requests: mine.length, apis: [...new Set(mine.flatMap(item => item.apis))], paths: [...new Set(mine.flatMap(item => item.paths))].sort(), endpoints: [...endpoints].sort((a, b) => b[1] - a[1]) };
  }
}
