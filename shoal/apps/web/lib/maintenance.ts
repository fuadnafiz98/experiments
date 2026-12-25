/** What the web app does by itself: it sends what the queue still holds, loads the index into memory and applies retention rules. */
import { applyRetention } from "./channels";
import { database } from "./db";
import { warmIndex } from "./index-admin";
import { markInterrupted, startOperation } from "./operations";
import { resumeQueue } from "./queue";

/** A script may have added jobs, and one process does not hear of the other's. */
const queueEveryMs = 15_000;
const retentionEveryMs = 6 * 3_600_000;

const shared = globalThis as { shoalMaintenance?: boolean };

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
  // Reef may start after the web app. Then the button on the Index page does it.
  startOperation(db, { kind: "warm", label: "Load the index into memory at the start", personId: null }, report => warmIndex(db, report));
}
