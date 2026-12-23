/** What both evaluations share: the questions, how an answer is compared with the known facts, and percentiles. */
import type { DatabaseSync } from "node:sqlite";
import type { AgentAnswer, SearchHit } from "../apps/web/lib/contract";
import type { GroundTruth } from "./company/generate";

export interface Latency { count: number; p50: number; p95: number }

export function groundTruth(db: DatabaseSync): GroundTruth[] {
  const rows = db.prepare("SELECT id, category, question, viewer_id AS viewerId, expected, forbidden, sources FROM ground_truth ORDER BY rowid").all() as Record<string, string>[];
  if (!rows.length) throw new Error("The app database has no questions. Run npm run generate and npm run index first.");
  return rows.map(row => ({ ...row, expected: JSON.parse(row.expected), forbidden: JSON.parse(row.forbidden), sources: JSON.parse(row.sources) }) as unknown as GroundTruth);
}

export function mentions(text: string, value: string): boolean {
  const escaped = value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(`(?<![\\p{L}\\p{N}])${escaped}(?![\\p{L}\\p{N}])`, "iu").test(text);
}

export function containsForbidden(value: (SearchHit | AgentAnswer)[], truth: Pick<GroundTruth, "forbidden">): boolean {
  const text = JSON.stringify(value).replaceAll(/<\/?mark>/g, "");
  return truth.forbidden.some(secret => mentions(text, secret));
}

/** A member of the private channel that a fact was posted in. */
export function memberOfSource(db: DatabaseSync, source: string): string {
  return (db.prepare("SELECT person_id AS id FROM memberships WHERE channel_id = (SELECT channel_id FROM messages WHERE id = ?) ORDER BY person_id LIMIT 1").get(source) as { id: string }).id;
}

export function percentiles(samples: number[]): Latency {
  const sorted = [...samples].sort((a, b) => a - b);
  const at = (share: number) => sorted[Math.min(sorted.length - 1, Math.ceil(sorted.length * share) - 1)] ?? 0;
  return { count: sorted.length, p50: Math.round(at(0.5)), p95: Math.round(at(0.95)) };
}

export const table = (head: string[], rows: string[][]) => [head, head.map(() => "---"), ...rows].map(row => `| ${row.join(" | ")} |`).join("\n");
export const share = (hits: number, total: number) => total ? `${hits}/${total} (${Math.round((hits / total) * 100)}%)` : "";
