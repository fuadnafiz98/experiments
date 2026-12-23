/**
 * Stands between Reef and an embedding provider: npm run embedding-relay
 * - Reef connects directly and ignores HTTPS_PROXY. The relay goes through the proxy.
 * - Reef gives up on a write when one provider request fails, and embeds everything again on the next try. The relay splits
 *   a request into parts, repeats only the part that failed and remembers finished vectors, so the next try is short.
 * - Reef embeds the text of a search once per namespace. The relay asks the provider once.
 * GET /stats returns what was asked, remembered, repeated and used since the start.
 */
import { createHash } from "node:crypto";
import { createServer } from "node:http";

const upstream = process.env.EMBED_RELAY_UPSTREAM || "https://openrouter.ai/api/v1/embeddings";
const port = Number(process.env.EMBED_RELAY_PORT || 8788);
/** Vectors to remember, about 10 kB each with 512 dimensions. 0 turns this off. */
const remembered = Number(process.env.EMBED_RELAY_CACHE ?? 5_000);
const partSize = Number(process.env.EMBED_RELAY_PART || 64);
const attempts = Number(process.env.EMBED_RELAY_ATTEMPTS || 4);
/** Reef waits 15 seconds. The answer must be there before, even if it is an error. */
const bulkLimits = { budgetMs: 13_000, attemptMs: 6_000 };
/** One text is a search or a posted message. Somebody waits for it. */
const singleLimits = { budgetMs: 6_000, attemptMs: 2_500 };

interface EmbeddingRequest { model: string; input: string[]; dimensions?: number; encoding_format?: string }
interface EmbeddingResponse { data?: { index: number; embedding: number[] }[]; usage?: { prompt_tokens?: number; cost?: number }; error?: { message?: string } }

class ProviderError extends Error {
  constructor(readonly status: number, message: string, readonly retryAfter: string | null = null) { super(message); }
}

const stats = { requests: 0, failedRequests: 0, texts: 0, rememberedTexts: 0, providerRequests: 0, providerFailures: 0, repeats: 0, tokens: 0, usd: 0, providerMs: 0 };
/** Vectors as JSON, the most recently used last. */
const vectors = new Map<string, string>();

function remember(key: string, vector: string): void {
  if (!remembered) return;
  vectors.delete(key);
  vectors.set(key, vector);
  if (vectors.size > remembered) vectors.delete(vectors.keys().next().value!);
}

async function askProvider(body: EmbeddingRequest, authorization: string, timeoutMs: number): Promise<string[]> {
  const started = performance.now();
  stats.providerRequests++;
  try {
    const result = await fetch(upstream, {
      method: "POST", body: JSON.stringify(body), signal: AbortSignal.timeout(timeoutMs), headers: { "content-type": "application/json", authorization },
    });
    const text = await result.text();
    let answer: EmbeddingResponse;
    try { answer = JSON.parse(text); } catch { throw new ProviderError(502, `HTTP ${result.status}: ${text.slice(0, 200)}`); }
    if (!result.ok) throw new ProviderError(result.status, answer.error?.message ?? `HTTP ${result.status}`, result.headers.get("retry-after"));
    // Some providers report a failure with status 200.
    const found: string[] = [];
    for (const { index, embedding } of answer.data ?? []) found[index] = JSON.stringify(embedding);
    if (body.input.some((_, index) => !found[index])) throw new ProviderError(502, answer.error?.message ?? "The provider left out vectors");
    stats.tokens += answer.usage?.prompt_tokens ?? 0;
    stats.usd += answer.usage?.cost ?? 0;
    return found;
  } catch (error) {
    stats.providerFailures++;
    throw error instanceof ProviderError ? error : new ProviderError(502, error instanceof Error ? error.message : "The provider did not answer");
  } finally {
    stats.providerMs += performance.now() - started;
  }
}

async function askWithRepeats(body: EmbeddingRequest, authorization: string, deadline: number, attemptMs: number): Promise<string[]> {
  for (let attempt = 1; ; attempt++) {
    try {
      return await askProvider(body, authorization, Math.max(1, Math.min(attemptMs, deadline - performance.now())));
    } catch (error) {
      const { status, retryAfter } = error as ProviderError;
      const wait = Number(retryAfter) * 1_000 || 250 * 2 ** (attempt - 1);
      const passing = status === 408 || status === 429 || status >= 500;
      if (!passing || attempt >= attempts || performance.now() + wait >= deadline) throw error;
      stats.repeats++;
      await new Promise(resolve => setTimeout(resolve, wait));
    }
  }
}

async function embed(body: EmbeddingRequest, authorization: string): Promise<{ data: string[]; asked: number }> {
  const { budgetMs, attemptMs } = body.input.length === 1 ? singleLimits : bulkLimits;
  const deadline = performance.now() + budgetMs;
  // The token is part of the key, so a wrong one is still refused.
  const keyOf = (text: string) => createHash("sha256").update(JSON.stringify([authorization, body.model, body.dimensions, text])).digest("base64");
  const keys = body.input.map(keyOf);
  const known = new Map<string, string>();
  const missing = new Map<string, string>();
  keys.forEach((key, index) => {
    const vector = vectors.get(key);
    if (vector) known.set(key, vector);
    else missing.set(key, body.input[index]);
  });
  stats.texts += keys.length;
  stats.rememberedTexts += keys.length - missing.size;
  for (const [key, vector] of known) remember(key, vector);
  const entries = [...missing];
  const parts = Array.from({ length: Math.ceil(entries.length / partSize) }, (_, i) => entries.slice(i * partSize, (i + 1) * partSize));
  // A part that fails must not stop the others: their vectors shorten the next try.
  const results = await Promise.allSettled(parts.map(async part => {
    const found = await askWithRepeats({ ...body, input: part.map(([, text]) => text) }, authorization, deadline, attemptMs);
    part.forEach(([key], index) => { known.set(key, found[index]); remember(key, found[index]); });
  }));
  const failed = results.find(result => result.status === "rejected");
  if (failed) throw failed.reason;
  return { data: keys.map(key => known.get(key)!), asked: entries.length };
}

createServer(async (request, response) => {
  const answer = (status: number, body: string, headers: Record<string, string> = {}) => response.writeHead(status, { "content-type": "application/json", ...headers }).end(body);
  if (request.method === "GET") return void answer(200, JSON.stringify({ ...stats, remembered: vectors.size }));
  const started = performance.now();
  const took = () => `${Math.round(performance.now() - started)} ms`;
  stats.requests++;
  try {
    const chunks: Buffer[] = [];
    for await (const chunk of request) chunks.push(chunk as Buffer);
    const received = JSON.parse(Buffer.concat(chunks).toString()) as EmbeddingRequest | (Omit<EmbeddingRequest, "input"> & { input: string });
    const body = { ...received, input: [received.input].flat() };
    const { data, asked } = await embed(body, request.headers.authorization ?? "");
    console.log(`200 after ${took()}, ${body.input.length} texts, ${asked} sent to the provider`);
    answer(200, `{"object":"list","model":${JSON.stringify(body.model)},"data":[${data.map((vector, index) => `{"object":"embedding","index":${index},"embedding":${vector}}`).join(",")}]}`);
  } catch (error) {
    const { status, message, retryAfter } = error instanceof ProviderError ? error : new ProviderError(400, String(error));
    stats.failedRequests++;
    console.log(`${status} after ${took()} ${message.slice(0, 200)}`);
    answer(status, JSON.stringify({ error: { message } }), retryAfter ? { "retry-after": retryAfter } : {});
  }
}).listen(port, "127.0.0.1", () => console.log(`Embedding relay on http://127.0.0.1:${port} for ${upstream}`));
