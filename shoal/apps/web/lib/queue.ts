import { APIConnectionError } from "@turbopuffer/turbopuffer";
import type { DatabaseSync } from "node:sqlite";
import { knownCapabilities } from "./capabilities";
import type { ReefCall } from "./contract";
import { type Asker, batchRows, runWork, type Work } from "./index-writes";
import { sandboxNamespace, singleNamespace } from "./namespaces";
import { storedRoute } from "./routing";

interface Job { id: number; priority: number; lane: string; work: string; personId: string | null; channelId: string | null; attempts: number }

const urgent = 0;
const inBackground = 1;

interface Watcher { calls: ReefCall[]; settle: () => void }
interface State { tails: Map<string, Promise<unknown>>; active: Set<string>; timers: Map<string, NodeJS.Timeout>; watchers: Map<number, Watcher>; sending: Set<number>; background: Promise<unknown> }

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

/**
 * Saves jobs for Reef and returns their ids.
 * Call it in the transaction that changes the app, so that neither exists without the other and nothing is lost while Reef is away. Jobs
 * of one namespace run one after the other. So does all background work, because Reef has one writer and SQLite does not queue who waits
 * for it.
 */
export function enqueue(db: DatabaseSync, requests: Request[]): number[] {
  const { sending } = stateOf(db);
  const insert = db.prepare("INSERT INTO index_jobs (lane, priority, work, person_id, channel_id, created, next_attempt) VALUES (?, ?, ?, ?, ?, ?, ?)");
  const hasSandbox = storedRoute(db, sandboxNamespace) !== undefined;
  const all = requests.flatMap(request => hasSandbox && request.lane === singleNamespace.memory ? [request, { ...request, lane: sandboxNamespace, asker: undefined }] : [request]);
  return all.flatMap(({ lane, work, asker, background = false, notBefore = 0 }) => {
    const priority = background ? inBackground : urgent;
    if (work.type === "rows") {
      if (!work.ids.length) return [];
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

/** Returns how long Reef asks to wait, in milliseconds, or null. */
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

/**
 * Returns the milliseconds until a failed request is sent again, or null when it would fail again.
 * A full disk needs somebody to make room, so it is tried rarely. While Reef or a model provider is
 * down, the pause grows even if Reef names a short one, because it always names the same.
 */
export function retryDelay(error: unknown, attempts: number): number | null {
  const status = statusOf(error);
  const growing = (base: number) => Math.min(60_000, base * 2 ** Math.min(attempts, 10));
  if (status === 507) return Math.max(30_000, retryHint(error) ?? 0);
  if (status === 429) return Math.min(300_000, retryHint(error) ?? growing(200));
  if (status === 502 || status === 503) return Math.min(300_000, Math.max(growing(1_000), retryHint(error) ?? 0));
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

function inBackgroundLine<T>(state: State, run: () => Promise<T>): Promise<T> {
  const next = state.background.then(run, run);
  state.background = next.catch(() => {});
  return next;
}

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
  const watcher = () => watchers.get(job.id);
  const calls: ReefCall[] = [];
  sending.add(job.id);
  try {
    await runWork(db, job.lane, JSON.parse(job.work) as Work, calls, job.personId ? { id: job.personId, channelId: job.channelId } : undefined);
    db.prepare("DELETE FROM index_jobs WHERE id = ? AND work = ?").run(job.id, job.work);
    watcher()?.calls.push(...calls);
    watcher()?.settle();
  } catch (error) {
    if (!db.isOpen) return;
    const delay = retryDelay(error, job.attempts);
    if (delay === null) console.error("Reef refused a write, it is listed on the Index page", error);
    db.prepare("UPDATE index_jobs SET attempts = attempts + 1, next_attempt = ?, failed = ?, error = ? WHERE id = ?").run(Date.now() + (delay ?? 0), Number(delay === null), describeProblem(error), job.id);
    if (delay === null || delay > 1_000) watcher()?.settle();
  } finally {
    sending.delete(job.id);
  }
}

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

/** Waits until nothing is left but failed jobs, for scripts that end afterwards. */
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
  const row = db.prepare("SELECT COALESCE(SUM(failed = 0), 0) AS waiting, COALESCE(SUM(failed), 0) AS failed, MIN(created) AS oldestMs, MIN(CASE WHEN failed = 0 THEN next_attempt END) AS nextAttemptMs FROM index_jobs WHERE lane <> ?").get(removalLane) as unknown as Omit<QueueStatus, "problem">;
  const last = db.prepare("SELECT error FROM index_jobs WHERE error IS NOT NULL ORDER BY failed DESC, id DESC LIMIT 1").get() as { error: string } | undefined;
  return { ...row, problem: last?.error ?? null };
}

/** The lane for namespaces that nobody uses any more. */
export const removalLane = "removed-namespaces";
