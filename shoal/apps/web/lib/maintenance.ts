import { applyRetention } from "./channels";
import { database } from "./db";
import { warmIndex } from "./index-admin";
import { markInterrupted, startOperation } from "./operations";
import { resumeQueue } from "./queue";

const queueEveryMs = 15_000;
const retentionEveryMs = 6 * 3_600_000;

const shared = globalThis as { shoalMaintenance?: boolean };

/**
 * Starts the background work of the app, once per process.
 * It sends what the queue still holds, loads the index into memory and applies retention rules.
 */
export function startMaintenance(): void {
  if (shared.shoalMaintenance || process.env.NEXT_PUBLIC_SHOAL_FIXTURES === "1") return;
  shared.shoalMaintenance = true;
  const db = database();
  markInterrupted(db);
  resumeQueue(db);
  setInterval(() => resumeQueue(db), queueEveryMs).unref();
  const retain = () => { applyRetention(db).catch(error => console.error("Retention rules were not applied", error)); };
  retain();
  setInterval(retain, retentionEveryMs).unref();
  startOperation(db, { kind: "warm", label: "Load the index into memory at the start", personId: null }, report => warmIndex(db, report));
}
