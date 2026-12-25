/** The record of what people removed, archived or changed for others. */
import type { DatabaseSync } from "node:sqlite";
import { channelSettings } from "./changes";
import type { AuditEntry, Id } from "./contract";
import { canRead } from "./store";

export type AuditAction = "message removed" | "thread moved" | "channel renamed" | "channel archived" | "channel restored" | "channel deleted" | "retention changed" | "retention applied"
  | "person's messages removed" | "draft accepted" | "draft discarded" | "decision replaced" | "index option changed" | "backup made"
  | "incremental backup made" | "index exported";

/** Call it in the transaction of the change. `detail` has numbers and settings, never a text that somebody wrote. */
export function record(db: DatabaseSync, personId: Id, action: AuditAction, channelId: Id | null, detail: Record<string, string | number | boolean | null>): void {
  const channel = channelId ? channelSettings(db, channelId) : undefined;
  db.prepare("INSERT INTO audit (ts, person_id, action, channel_id, channel_name, channel_kind, detail) VALUES (?, ?, ?, ?, ?, ?, ?)")
    .run(new Date().toISOString(), personId, action, channelId, channel?.name ?? null, channel?.kind ?? null, JSON.stringify(detail));
}

/**
 * For administrators, newest first. Someone who cannot read a private channel learns that something happened in one, and neither
 * its name nor any number. The person who did it still sees everything.
 */
export function auditEntries(db: DatabaseSync, viewerId: Id, limit = 100): AuditEntry[] {
  const rows = db.prepare("SELECT id, ts, person_id AS personId, action, channel_id AS channelId, channel_name AS channelName, channel_kind AS kind, detail FROM audit ORDER BY id DESC LIMIT ?")
    .all(limit) as unknown as { id: number; ts: string; personId: Id; action: string; channelId: Id | null; channelName: string | null; kind: string | null; detail: string }[];
  return rows.map(({ kind, detail, channelId, channelName, ...entry }) => {
    const mayKnow = channelId === null || entry.personId === viewerId || kind === "public" || canRead(db, viewerId, channelId);
    return mayKnow ? { ...entry, channel: channelId ? { id: channelId, name: channelName ?? "" } : null, hidden: false, detail: JSON.parse(detail) as AuditEntry["detail"] } : { ...entry, channel: null, hidden: true, detail: {} };
  });
}
