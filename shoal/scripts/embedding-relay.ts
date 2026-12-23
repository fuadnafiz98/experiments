/**
 * Lets Reef use an embedding provider that is only reachable through a proxy: npm run embedding-relay
 * Reef connects directly and ignores HTTPS_PROXY. This forwards its requests, token included, through the proxy.
 */
import { createServer } from "node:http";

const upstream = process.env.EMBED_RELAY_UPSTREAM || "https://openrouter.ai/api/v1/embeddings";
const port = Number(process.env.EMBED_RELAY_PORT || 8788);

createServer(async (request, response) => {
  const started = performance.now();
  const answer = (status: number, body: string, headers: Record<string, string> = {}) => {
    console.log(`${status} after ${Math.round(performance.now() - started)} ms${status === 200 ? "" : ` ${body.slice(0, 200)}`}`);
    response.writeHead(status, { "content-type": "application/json", ...headers }).end(body);
  };
  const chunks: Buffer[] = [];
  for await (const chunk of request) chunks.push(chunk as Buffer);
  try {
    const result = await fetch(upstream, {
      method: "POST", body: Buffer.concat(chunks), signal: AbortSignal.timeout(60_000),
      headers: { "content-type": "application/json", authorization: request.headers.authorization ?? "" },
    });
    const wait = result.headers.get("retry-after");
    answer(result.status, await result.text(), wait ? { "retry-after": wait } : {});
  } catch (error) {
    answer(502, JSON.stringify({ error: { message: error instanceof Error ? error.message : "The provider did not answer" } }));
  }
}).listen(port, "127.0.0.1", () => console.log(`Embedding relay on http://127.0.0.1:${port} for ${upstream}`));
