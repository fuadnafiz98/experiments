/** The official SDK pointed at Reef. Every request goes through `measured`, which records it for the UI. */
import { APIConnectionError, Turbopuffer } from "@turbopuffer/turbopuffer";
import type { Namespace } from "@turbopuffer/turbopuffer/resources/namespaces";
import type { Id, ReefCall } from "./contract";
import { openedDatabase } from "./db";
import { embeddingModel, localEmbeddingModel } from "./namespaces";
import { emptyWhileWaiting, readParts } from "./parts";
import { routeOf } from "./routing";

const recentLimit = 50;
/** By person, because the requests of one say what they looked for. Requests of scripts belong to nobody and are not kept. */
const recent = new Map<Id, ReefCall[]>();
let shared: Turbopuffer | undefined;

export const reefUrl = () => process.env.REEF_URL?.trim() || "http://127.0.0.1:8787";

/** Reef's server closes a connection that was idle for five seconds. Shoal gives it up before that, so that no request goes into a closed one. */
const idleMs = 3_000;

export function reef(): Turbopuffer {
  shared ??= new Turbopuffer({ baseURL: reefUrl(), apiKey: process.env.REEF_API_KEY?.trim() || "missing-key", timeout: 60_000, maxRetries: 0, idleTimeout: idleMs });
  return shared;
}

/** The latest requests that Shoal made for one person, newest first. */
export const recentCalls = (personId: Id): ReefCall[] => [...recent.get(personId) ?? []];

interface Outcome { performance?: { server_total_ms?: number; exhaustive_search_count?: number; embedding_ms?: number } }

/** Where to read a namespace of Shoal. A rebuild may have moved it, and private channels can have an encrypted part of their own. */
function namespaceToRead(name: string): Namespace {
  const db = openedDatabase();
  if (!db) return reef().namespace(name);
  const { open, sealed } = routeOf(db, name);
  const namespace = sealed ? readParts(db, reef().namespace(open), reef().namespace(sealed)) : reef().namespace(open);
  return emptyWhileWaiting(namespace, () => db.prepare("SELECT 1 FROM index_jobs WHERE lane = ?").get(name) !== undefined);
}

/**
 * Queries that Shoal sends at the same time, of all people together. Reef is one Python process. Queries that run side by side there
 * slow each other down so much that eight people get their results three times faster when one follows the other, and Reef turns
 * queries away when many wait. Next to a neural model a query mostly waits for the provider, so some may run together.
 * SHOAL_REEF_QUERIES changes it.
 */
const queriesTogether = () => Math.max(1, Number(process.env.SHOAL_REEF_QUERIES) || (embeddingModel() === localEmbeddingModel ? 1 : 4));
/** After this time the next query goes on beside one that takes long. */
const patienceMs = 2_000;
/** On the global object, because Next.js loads this module once per bundle. */
const line = globalThis as { shoalLine?: { running: number; waiting: (() => void)[] } };

async function inLine<T>(run: () => Promise<T>): Promise<T> {
  const state = line.shoalLine ??= { running: 0, waiting: [] };
  if (state.running < queriesTogether()) state.running++;
  else await new Promise<void>(resolve => state.waiting.push(resolve));
  let isLeft = false;
  // Whoever leaves hands its place to the next in line.
  const leave = () => { if (isLeft) return; isLeft = true; const next = state.waiting.shift(); if (next) next(); else state.running--; };
  const timer = setTimeout(leave, patienceMs);
  try { return await run(); } finally { clearTimeout(timer); leave(); }
}

/** Runs one SDK call and appends its description and timing to `calls`. `read` turns the answer into what the caller may use, and counts that. */
export async function measured<T, Value>(
  calls: ReefCall[],
  call: Pick<ReefCall, "namespace" | "operation" | "description">,
  run: (namespace: Namespace) => Promise<T>,
  read: (result: T) => { value: Value; rows: number },
  /** Who the request is for. `showsWork` tells them how many rows Reef read, which can include rows they may not read. */
  person?: { id: Id; showsWork: boolean },
): Promise<Value> {
  let started = performance.now();
  const send = () => { started = performance.now(); return run(namespaceToRead(call.namespace)); };
  const result = await (call.operation === "write" ? send() : inLine(send));
  const clientMs = Math.round((performance.now() - started) * 10) / 10;
  const timing = (result as Outcome).performance;
  const { value, rows } = read(result);
  const entry: ReefCall = {
    ...call,
    rows,
    clientMs,
    serverMs: timing?.server_total_ms ?? null,
    exhaustiveSearchCount: person?.showsWork === false ? null : timing?.exhaustive_search_count ?? null,
    ...(timing?.embedding_ms === undefined ? {} : { embeddingMs: timing.embedding_ms }),
  };
  calls.push(entry);
  if (person) recent.set(person.id, [entry, ...recent.get(person.id) ?? []].slice(0, recentLimit));
  return value;
}

interface Backoff { attempts: number; baseMs: number; isTransient: (error: unknown) => boolean }

const statusOf = (error: unknown) => (error as { status?: number }).status;

/** The connection ended before an answer came, as when the server closes an idle one at the moment a request goes out. */
function wasCutOff(error: unknown): boolean {
  for (let cause = error; cause instanceof Error; cause = cause.cause) if (["UND_ERR_SOCKET", "ECONNRESET", "EPIPE"].includes((cause as NodeJS.ErrnoException).code ?? "")) return true;
  return false;
}

/** Queries retry when Reef has no free slot or the connection was cut, because reading twice does no harm. A 503 means the query ran out of time and would do so again. */
export const queryBackoff: Backoff = { attempts: 4, baseMs: 100, isTransient: error => statusOf(error) === 429 || wasCutOff(error) };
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
