/** Long work for administrators: it runs in the background of the web app, and its progress is kept in the app database. */
import type { DatabaseSync } from "node:sqlite";
import type { Id, Operation } from "./contract";
import { describeError, RequestError } from "./route";

export type OperationKind = "rebuild" | "backup" | "incremental" | "export" | "schema" | "recall" | "warm";
export interface Progress { stage?: string; done?: number; total?: number }
type Report = (progress: Progress) => void;

const shared = globalThis as { shoalOperations?: Set<number> };
const running = (): Set<number> => shared.shoalOperations ??= new Set();
const columns = "id, kind, label, state, stage, done, total, started AS startedMs, finished AS finishedMs, error, result";

/** Starts work and returns at once. Two of the same kind at the same time would only get in each other's way. */
export function startOperation(db: DatabaseSync, { kind, label, personId }: { kind: OperationKind; label: string; personId: Id | null }, work: (report: Report) => Promise<Record<string, unknown> | void>): { id: number; finished: Promise<void> } {
  if (operations(db).some(operation => operation.kind === kind && operation.state === "running")) throw new RequestError(409, "This is running already. Its progress is in the list of operations.");
  const id = Number(db.prepare("INSERT INTO operations (kind, label, person_id, state, started) VALUES (?, ?, ?, 'running', ?)").run(kind, label, personId, Date.now()).lastInsertRowid);
  running().add(id);
  const update = db.prepare("UPDATE operations SET stage = COALESCE(?, stage), done = COALESCE(?, done), total = COALESCE(?, total) WHERE id = ?");
  const finish = (state: Operation["state"], error: string | null, result: Record<string, unknown> | null) => {
    running().delete(id);
    if (db.isOpen) db.prepare("UPDATE operations SET state = ?, finished = ?, error = ?, result = ? WHERE id = ?").run(state, Date.now(), error, result && JSON.stringify(result), id);
  };
  const finished = Promise.resolve().then(() => work(({ stage, done, total }) => { update.run(stage ?? null, done ?? null, total ?? null, id); }))
    .then(result => finish("done", null, result ?? null), (error: unknown) => {
      console.error(`${label} failed`, error);
      finish("failed", error instanceof OperationError ? error.message : describeError(error).message, null);
    });
  return { id, finished };
}

/** A failure whose message was written for the person who reads the list. */
export class OperationError extends Error {}

export function operations(db: DatabaseSync, limit = 20): Operation[] {
  return (db.prepare(`SELECT ${columns} FROM operations ORDER BY id DESC LIMIT ?`).all(limit) as unknown as (Omit<Operation, "result"> & { result: string | null })[])
    .map(({ result, ...row }) => ({ ...row, result: result ? JSON.parse(result) as Record<string, unknown> : null }));
}

/** Work that was running when the app stopped. A rebuild goes on from where it was when it is started again. */
export function markInterrupted(db: DatabaseSync): void {
  db.prepare("UPDATE operations SET state = 'interrupted', finished = ? WHERE state = 'running' AND id NOT IN (SELECT value FROM json_each(?))").run(Date.now(), JSON.stringify([...running()]));
}

export const lastFinished = (db: DatabaseSync, kind: OperationKind): number | null =>
  (db.prepare("SELECT MAX(finished) AS at FROM operations WHERE kind = ? AND state = 'done'").get(kind) as { at: number | null }).at;
