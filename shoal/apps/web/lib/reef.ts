/** The official SDK pointed at Reef. Every request goes through `measured`, which records it for the UI. */
import { APIConnectionError, Turbopuffer } from "@turbopuffer/turbopuffer";
import type { Namespace } from "@turbopuffer/turbopuffer/resources/namespaces";
import type { ReefCall } from "./contract";

const recentLimit = 50;
const recent: ReefCall[] = [];
let shared: Turbopuffer | undefined;

export const reefUrl = () => process.env.REEF_URL?.trim() || "http://127.0.0.1:8787";

export function reef(): Turbopuffer {
  shared ??= new Turbopuffer({ baseURL: reefUrl(), apiKey: process.env.REEF_API_KEY?.trim() || "missing-key", timeout: 60_000, maxRetries: 0 });
  return shared;
}

export const recentCalls = (): ReefCall[] => [...recent];

interface Outcome { performance?: { server_total_ms?: number; exhaustive_search_count?: number; embedding_ms?: number } }

/** Runs one SDK call and appends its description and timing to `calls`. */
export async function measured<T>(
  calls: ReefCall[],
  call: Pick<ReefCall, "namespace" | "operation" | "description">,
  run: (namespace: Namespace) => Promise<T>,
  countRows: (result: T) => number,
): Promise<T> {
  const started = performance.now();
  const result = await run(reef().namespace(call.namespace));
  const timing = (result as Outcome).performance;
  const entry: ReefCall = {
    ...call,
    rows: countRows(result),
    clientMs: Math.round((performance.now() - started) * 10) / 10,
    serverMs: timing?.server_total_ms ?? null,
    exhaustiveSearchCount: timing?.exhaustive_search_count ?? null,
    ...(timing?.embedding_ms === undefined ? {} : { embeddingMs: timing.embedding_ms }),
  };
  calls.push(entry);
  recent.unshift(entry);
  recent.length = Math.min(recent.length, recentLimit);
  return result;
}

interface Backoff { attempts: number; baseMs: number; isTransient: (error: unknown) => boolean }

const statusOf = (error: unknown) => (error as { status?: number }).status;

/** Queries retry only when Reef has no free slot. A 503 means the query ran out of time and would do so again. */
export const queryBackoff: Backoff = { attempts: 4, baseMs: 100, isTransient: error => statusOf(error) === 429 };
/** Bulk writes are idempotent and nobody waits for them, so they outlast a busy or restarting Reef. */
export const bulkBackoff: Backoff = { attempts: 8, baseMs: 250, isTransient: error => error instanceof APIConnectionError || [429, 502, 503].includes(statusOf(error) ?? 0) };

/** The SDK's own retries are off, because they do not tell these cases apart. */
export async function withBackoff<T>(run: () => Promise<T>, { attempts, baseMs, isTransient }: Backoff): Promise<T> {
  for (let attempt = 1; ; attempt++) {
    try {
      return await run();
    } catch (error) {
      if (attempt >= attempts || !isTransient(error)) throw error;
      await new Promise(resolve => setTimeout(resolve, baseMs * 2 ** (attempt - 1) * (0.5 + Math.random() / 2)));
    }
  }
}
