/**
 * What Reef still has to be told. A change is saved in the app database together with a job, then sent. When Reef is busy, full or
 * away, the job waits and is sent again, also after a restart. Nobody loses a message, it is only found later.
 *
 * Jobs of one namespace run one after the other, and so does background work of all of them. Between two namespaces the order does not
 * matter, because each job reads the state of the app when it runs.
 */
import { APIConnectionError } from "@turbopuffer/turbopuffer";
import type { DatabaseSync } from "node:sqlite";
import { knownCapabilities } from "./capabilities";
import type { ReefCall } from "./contract";
import { type Asker, batchRows, runWork, type Work } from "./index-writes";
import { sandboxNamespace, singleNamespace } from "./namespaces";
import { storedRoute } from "./routing";

interface Job { id: number; priority: number; lane: string; work: string; personId: string | null; channelId: string | null; attempts: number }

/** What a person waits for goes before work that touches many rows. */
const urgent = 0;
const inBackground = 1;

interface Watcher { calls: ReefCall[]; settle: () => void }
interface State { tails: Map<string, Promise<unknown>>; active: Set<string>; timers: Map<string, NodeJS.Timeout>; watchers: Map<number, Watcher>; sending: Set<number>; background: Promise<unknown> }

/** On the global object, because Next.js loads this module once per bundle. */
const shared = globalThis as { shoalQueues?: WeakMap<DatabaseSync, State> };
function stateOf(db: DatabaseSync): State {
  shared.shoalQueues ??= new WeakMap();
  const found = shared.shoalQueues.get(db) ?? { tails: new Map(), active: new Set(), timers: new Map(), watchers: new Map(), sending: new Set(), background: Promise.resolve() };
  shared.shoalQueues.set(db, found);
  return found;
}

/** Runs work that must not overlap with other writes to the same namespace. */
export function exclusively<T>(db: DatabaseSync, lane: string, work: () => Promise<T>): Promise<T> {
  const { tails } = stateOf(db);
  const next = (tails.get(lane) ?? Promise.resolve()).then(work, work);
  tails.set(lane, next.catch(() => {}));
  return next;
}

export interface Request { lane: string; work: Work; asker?: Asker; background?: boolean; notBefore?: number }

/** Saves jobs. Call it in the transaction that changes the app, so that neither exists without the other. */
export function enqueue(db: DatabaseSync, requests: Request[]): number[] {
  const { sending } = stateOf(db);
  const insert = db.prepare("INSERT INTO index_jobs (lane, priority, work, person_id, channel_id, created, next_attempt) VALUES (?, ?, ?, ?, ?, ?, ?)");
  // The sandbox of the agent is a copy of the memory. What is removed or changed in one must not stay in the other.
  const hasSandbox = storedRoute(db, sandboxNamespace) !== undefined;
  const all = requests.flatMap(request => hasSandbox && request.lane === singleNamespace.memory ? [request, { ...request, lane: sandboxNamespace, asker: undefined }] : [request]);
  return all.flatMap(({ lane, work, asker, background = false, notBefore = 0 }) => {
    const priority = background ? inBackground : urgent;
    if (work.type === "rows") {
      if (!work.ids.length) return [];
      // The rows are read when the job runs, so one job can stand for several changes.
      const open = db.prepare("SELECT id, work FROM index_jobs WHERE lane = ? AND priority = ? AND person_id IS ? AND channel_id IS ? AND attempts = 0 AND failed = 0 ORDER BY id DESC LIMIT 1")
        .get(lane, priority, asker?.id ?? null, asker?.channelId ?? null) as { id: number; work: string } | undefined;
      const waiting = open && !sending.has(open.id) ? JSON.parse(open.work) as Work : undefined;
      if (open && waiting?.type === "rows" && waiting.moved === work.moved) {
        const ids = [...new Set([...waiting.ids, ...work.ids])];
        if (ids.length <= batchRows) {
          db.prepare("UPDATE index_jobs SET work = ? WHERE id = ?").run(JSON.stringify({ ...waiting, ids }), open.id);
          return [open.id];
        }
      }
    }
    const pieces: Work[] = work.type === "rows" || work.type === "attributes"
      ? Array.from({ length: Math.ceil(work.ids.length / batchRows) }, (_, index) => ({ ...work, ids: work.ids.slice(index * batchRows, (index + 1) * batchRows) })) : [work];
    return pieces.map(piece => Number(insert.run(lane, priority, JSON.stringify(piece), asker?.id ?? null, asker?.channelId ?? null, Date.now(), notBefore).lastInsertRowid));
  });
}

const statusOf = (error: unknown): number => (error as { status?: number }).status ?? 0;

/** How long Reef asks to wait, in milliseconds. */
export function retryHint(error: unknown): number | null {
  const headers = (error as { headers?: Headers }).headers;
  if (!headers?.get) return null;
  const milliseconds = Number.parseFloat(headers.get("retry-after-ms") ?? "");
  if (milliseconds >= 0) return milliseconds;
  const after = headers.get("retry-after");
  if (!after) return null;
  const seconds = Number(after);
  const wait = Number.isNaN(seconds) ? Date.parse(after) - Date.now() : seconds * 1000;
  return wait >= 0 ? wait : null;
}

/** When to send again, or null when the same request would fail again. A full disk needs somebody to make room, so it is asked rarely. */
export function retryDelay(error: unknown, attempts: number): number | null {
  const status = statusOf(error);
  const growing = (base: number) => Math.min(60_000, base * 2 ** Math.min(attempts, 10));
  if (status === 507) return Math.max(30_000, retryHint(error) ?? 0);
  if (status === 429 || status === 502 || status === 503) return Math.min(300_000, retryHint(error) ?? growing(status === 429 ? 200 : 1_000));
  return error instanceof APIConnectionError ? growing(2_000) : null;
}

function describeProblem(error: unknown): string {
  const status = statusOf(error);
  if (status === 507) return "The disk of Reef is full.";
  if (status === 429) return "Reef takes no more writes at the moment.";
  if (status === 502) return "The embedding model does not answer.";
  if (status === 503) return "Reef is overloaded.";
  if (error instanceof APIConnectionError) return "Reef does not answer.";
  return `Reef refused the write (status ${status || "unknown"}).`;
}

/**
 * Background work of all namespaces goes one after the other. Reef has one writer for all of them, and SQLite does not queue who waits
 * for it: with several large writes at a time, some wait for 15 seconds, fail with "database is locked", and so does what a person posts.
 */
function inBackgroundLine<T>(state: State, run: () => Promise<T>): Promise<T> {
  const next = state.background.then(run, run);
  state.background = next.catch(() => {});
  return next;
}

/** Sends the due jobs of one namespace, then sleeps until the next one is due. */
function work(db: DatabaseSync, lane: string): void {
  const state = stateOf(db);
  if (state.active.has(lane)) return;
  state.active.add(lane);
  clearTimeout(state.timers.get(lane));
  state.timers.delete(lane);
  void (async () => {
    const due = db.prepare("SELECT id, priority, lane, work, person_id AS personId, channel_id AS channelId, attempts FROM index_jobs WHERE lane = ? AND failed = 0 AND next_attempt <= ? ORDER BY priority, id LIMIT 1");
    while (await exclusively(db, lane, async () => {
      const next = () => db.isOpen ? due.get(lane, Date.now()) as unknown as Job | undefined : undefined;
      const send = async (job: Job | undefined) => {
        if (job) await attempt(db, state, job);
        return job !== undefined;
      };
      const job = next();
      // Somebody may have posted while it waited for its turn, which then goes first.
      return job?.priority === inBackground ? inBackgroundLine(state, () => send(next())) : send(job);
    }));
  })().catch(error => console.error("The queue of index writes stopped", error)).finally(() => {
    state.active.delete(lane);
    if (!db.isOpen) return;
    const { next } = db.prepare("SELECT MIN(next_attempt) AS next FROM index_jobs WHERE lane = ? AND failed = 0").get(lane) as { next: number | null };
    if (next !== null) state.timers.set(lane, setTimeout(() => work(db, lane), Math.max(5, next - Date.now())).unref());
  });
}

async function attempt(db: DatabaseSync, { watchers, sending }: State, job: Job): Promise<void> {
  // Somebody may begin to wait for a job that is on its way already.
  const watcher = () => watchers.get(job.id);
  const calls: ReefCall[] = [];
  sending.add(job.id);
  try {
    await runWork(db, job.lane, JSON.parse(job.work) as Work, calls, job.personId ? { id: job.personId, channelId: job.channelId } : undefined);
    // Another change may have joined this job in another process meanwhile. It then runs once more.
    db.prepare("DELETE FROM index_jobs WHERE id = ? AND work = ?").run(job.id, job.work);
    watcher()?.calls.push(...calls);
    watcher()?.settle();
  } catch (error) {
    if (!db.isOpen) return;
    const delay = retryDelay(error, job.attempts);
    if (delay === null) console.error("Reef refused a write, it is listed on the Index page", error);
    db.prepare("UPDATE index_jobs SET attempts = attempts + 1, next_attempt = ?, failed = ?, error = ? WHERE id = ?").run(Date.now() + (delay ?? 0), Number(delay === null), describeProblem(error), job.id);
    // Whoever waits is told that it takes longer, unless Reef asked for a moment only.
    if (delay === null || delay > 1_000) watcher()?.settle();
  } finally {
    sending.delete(job.id);
  }
}

/**
 * How long somebody who posts waits for the index. Search answers for rows that wait, so this only decides whether the page can say that
 * the index has them. The released Reef can hold a write up for seconds behind a large one. A newer one does large work in short steps.
 */
const patience = (): number => knownCapabilities().fromIndex ? 1_000 : 3_000;

/** Sends jobs now and waits for them, but not longer than `patienceMs`. What is not done by then is sent in the background. */
export async function flush(db: DatabaseSync, ids: number[], patienceMs = patience()): Promise<ReefCall[]> {
  const { watchers } = stateOf(db);
  const calls: ReefCall[] = [];
  const find = db.prepare("SELECT lane FROM index_jobs WHERE id = ? AND failed = 0");
  const lanes = new Set<string>();
  const waits = [...new Set(ids)].flatMap(id => {
    const job = find.get(id) as { lane: string } | undefined;
    if (!job) return [];
    lanes.add(job.lane);
    return [new Promise<void>(resolve => watchers.set(id, { calls, settle: resolve }))];
  });
  for (const lane of lanes) work(db, lane);
  let timer: NodeJS.Timeout | undefined;
  await Promise.race([Promise.all(waits), new Promise(resolve => { timer = setTimeout(resolve, patienceMs); })]);
  clearTimeout(timer);
  for (const id of ids) watchers.delete(id);
  return calls;
}

/** Sends everything that is waiting, for example what was left when the app stopped. */
export function resumeQueue(db: DatabaseSync): void {
  for (const { lane } of db.prepare("SELECT DISTINCT lane FROM index_jobs WHERE failed = 0").all() as { lane: string }[]) work(db, lane);
}

/** Waits until nothing is left but failed jobs. For scripts, which end afterwards. */
export async function drainQueue(db: DatabaseSync, patienceMs: number): Promise<number> {
  const ids = (db.prepare("SELECT id FROM index_jobs WHERE failed = 0").all() as { id: number }[]).map(({ id }) => id);
  await flush(db, ids, patienceMs);
  return queueStatus(db).waiting;
}

export function retryFailed(db: DatabaseSync): void {
  db.prepare("UPDATE index_jobs SET failed = 0, next_attempt = 0, attempts = 0").run();
  resumeQueue(db);
}

export interface QueueStatus { waiting: number; failed: number; oldestMs: number | null; nextAttemptMs: number | null; problem: string | null }

export function queueStatus(db: DatabaseSync): QueueStatus {
  // Old namespaces that wait for their removal are no writes that anybody misses.
  const row = db.prepare("SELECT COALESCE(SUM(failed = 0), 0) AS waiting, COALESCE(SUM(failed), 0) AS failed, MIN(created) AS oldestMs, MIN(CASE WHEN failed = 0 THEN next_attempt END) AS nextAttemptMs FROM index_jobs WHERE lane <> ?").get(removalLane) as unknown as Omit<QueueStatus, "problem">;
  const last = db.prepare("SELECT error FROM index_jobs WHERE error IS NOT NULL ORDER BY failed DESC, id DESC LIMIT 1").get() as { error: string } | undefined;
  return { ...row, problem: last?.error ?? null };
}

/** The lane for namespaces that nobody uses any more. */
export const removalLane = "removed-namespaces";
