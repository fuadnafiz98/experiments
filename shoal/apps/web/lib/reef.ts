/** The official SDK pointed at Reef. Every request goes through `measured`, which records it for the UI. */
import { APIConnectionError, Turbopuffer } from "@turbopuffer/turbopuffer";
import type { Namespace } from "@turbopuffer/turbopuffer/resources/namespaces";
import { forgetCapabilities } from "./capabilities";
import type { Id, ReefCall } from "./contract";
import { openedDatabase } from "./db";
import { embeddingModel, localEmbeddingModel } from "./namespaces";
import { emptyWhileWaiting, readParts, withQueries } from "./parts";
import { reefUrl } from "./reef-url";
import { routeOf } from "./routing";

const recentLimit = 50;
/** By person, because the requests of one say what they looked for. Requests of scripts belong to nobody and are not kept. */
const recent = new Map<Id, ReefCall[]>();
let shared: Turbopuffer | undefined;

export { reefUrl };

/** Reef's server closes a connection that was idle for five seconds. Shoal gives it up before that, so that no request goes into a closed one. */
const idleMs = 3_000;

export function reef(): Turbopuffer {
  shared ??= new Turbopuffer({ baseURL: reefUrl(), apiKey: process.env.REEF_API_KEY?.trim() || "missing-key", timeout: 60_000, maxRetries: 0, idleTimeout: idleMs });
  return shared;
}

/** The latest requests that Shoal made for one person, newest first. */
export const recentCalls = (personId: Id): ReefCall[] => [...recent.get(personId) ?? []];

interface Outcome { performance?: { server_total_ms?: number; exhaustive_search_count?: number; embedding_ms?: number } }

/** How Reef found the answers of one request. A request to a namespace with an encrypted part becomes two. */
interface Work { paths: string[]; explain: (() => Promise<string>)[] }

/** Notes the path that Reef names in the header of each answer, and how to ask for the whole plan of the same query. */
function noting(id: string, work: Work): Namespace {
  const namespace = reef().namespace(id);
  const note = async <T>(sent: { withResponse: () => Promise<{ data: T; response: Response }> }, body: unknown): Promise<T> => {
    const { data, response } = await sent.withResponse();
    work.paths.push(...response.headers.get("x-reef-plan")?.split(",") ?? []);
    work.explain.push(() => namespace.explainQuery(body as never).then(({ plan_text: text }) => text ?? "", () => "Reef gave no plan."));
    const warning = response.headers.get("x-reef-warnings");
    if (warning && process.env.NODE_ENV !== "production") console.warn(`Reef warns about a query on ${id}: ${warning}`);
    return data;
  };
  return withQueries(namespace, {
    query: ((query, options) => note(namespace.query(query, options), query)) as Namespace["query"],
    multiQuery: ((params, options) => note(namespace.multiQuery(params, options), params)) as Namespace["multiQuery"],
  });
}

/** Where to read a namespace of Shoal. A rebuild may have moved it, and private channels can have an encrypted part of their own. */
function namespaceToRead(name: string, work: Work): Namespace {
  const db = openedDatabase();
  const part = (id: string) => noting(id, work);
  if (!db) return part(name);
  const { open, sealed } = routeOf(db, name);
  const namespace = sealed ? readParts(db, part(open), part(sealed)) : part(open);
  return emptyWhileWaiting(namespace, () => db.prepare("SELECT 1 FROM index_jobs WHERE lane = ?").get(name) !== undefined);
}

/**
 * Queries that Shoal sends at the same time, of all people together. Reef is one Python process. In the released one, queries that run
 * side by side slow each other down so much that eight people get their results three times faster when one follows the other, and
 * Reef turns queries away when many wait. Next to a neural model a query mostly waits for the provider, so some may run together.
 * A Reef that works from its index lets queries in in order, but two at a time still get no more done than one, and four get half as
 * much: long lists of matches slow each other down. So it is asked the same way. SHOAL_REEF_QUERIES changes it.
 */
const queriesTogether = () => Math.max(1, Number(process.env.SHOAL_REEF_QUERIES) || (embeddingModel() !== localEmbeddingModel ? 4 : 1));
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
  /** Who the request is for. `showsWork` tells them how many rows Reef read and on which path. Both can depend on rows they may not read, so without a person nobody is told. */
  person?: { id: Id; showsWork: boolean; explains?: boolean },
): Promise<Value> {
  let started = performance.now();
  const showsWork = person?.showsWork === true;
  let clientMs = 0;
  const work: Work = { paths: [], explain: [] };
  const send = async () => { started = performance.now(); const answer = await run(namespaceToRead(call.namespace, work)); clientMs = Math.round((performance.now() - started) * 10) / 10; return answer; };
  const result = await (call.operation === "write" ? send() : inLine(send)).catch((error: unknown) => {
    if (error instanceof APIConnectionError) forgetCapabilities();
    throw error;
  });
  const timing = (result as Outcome).performance;
  const plans: string[] = [];
  // The released Reef describes a scan for every query, whatever it does.
  if (person?.explains && showsWork && work.paths.length) for (const explain of work.explain) plans.push(await explain());
  const { value, rows } = read(result);
  const entry: ReefCall = {
    ...call,
    rows,
    clientMs,
    serverMs: timing?.server_total_ms ?? null,
    exhaustiveSearchCount: showsWork ? timing?.exhaustive_search_count ?? null : null,
    ...(showsWork && work.paths.length ? { paths: work.paths } : {}),
    ...(plans.length ? { plans } : {}),
    ...(timing?.embedding_ms === undefined ? {} : { embeddingMs: timing.embedding_ms }),
  };
  note(calls, entry, person?.id);
  return value;
}

/** Requests of work that runs side by side, until they have their place in the list of the search. */
const apart = new WeakMap<ReefCall[], { entry: ReefCall; personId?: Id }[]>();

function note(calls: ReefCall[], entry: ReefCall, personId?: Id): void {
  calls.push(entry);
  const own = apart.get(calls);
  if (own) own.push({ entry, personId });
  else if (personId) recent.set(personId, [entry, ...recent.get(personId) ?? []].slice(0, recentLimit));
}

/**
 * Runs work side by side. Each part notes its requests in a list of its own, and those are joined in the order of the parts. In the order
 * in which the answers came, the list would tell how long each request took, and with that something about rows that a person cannot read.
 */
export async function sideBySide<Part, T>(calls: ReefCall[], parts: Part[], work: (part: Part, index: number, calls: ReefCall[]) => Promise<T>): Promise<T[]> {
  const lists = parts.map((): ReefCall[] => []);
  for (const list of lists) apart.set(list, []);
  try {
    return await Promise.all(parts.map((part, index) => work(part, index, lists[index]!)));
  } finally {
    for (const list of lists) for (const { entry, personId } of apart.get(list)!) note(calls, entry, personId);
  }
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
