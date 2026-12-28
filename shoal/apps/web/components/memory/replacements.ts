import type { Id, MemoryRecord } from "../../lib/contract";

export interface Replacements { replacedBy: Map<Id, MemoryRecord>; replaces: Map<Id, MemoryRecord> }

/**
 * Links each superseded decision to the one that replaced it.
 * Records do not name their successor, so it is the next later decision on the same topic. The same record may be passed more than once.
 */
export function linkReplacements(records: MemoryRecord[]): Replacements {
  const replacedBy = new Map<Id, MemoryRecord>();
  const replaces = new Map<Id, MemoryRecord>();
  const decisions = [...new Map(records.map((record) => [record.id, record])).values()].filter((record) => record.kind === "decision").sort((a, b) => a.ts.localeCompare(b.ts));
  decisions.forEach((record, index) => {
    if (record.status !== "superseded") return;
    const next = decisions.slice(index + 1).find((candidate) => candidate.topic === record.topic && candidate.ts > record.ts);
    if (!next) return;
    replacedBy.set(record.id, next);
    replaces.set(next.id, record);
  });
  return { replacedBy, replaces };
}
