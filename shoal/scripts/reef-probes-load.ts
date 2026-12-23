/**
 * Lets 1, 4, 16 and 32 people search at the same time: node --import tsx scripts/reef-probes-load.ts [--out file]
 * After the end of a round it waits for the requests that are still running, so the slow ones are counted as well.
 * REEF_PID, the process id of Reef, adds its memory and processor use (Linux only).
 */
import { readFileSync } from "node:fs";
import { reef } from "../apps/web/lib/reef";
import type { Query } from "../apps/web/lib/scoped";
import { and, describeError, finish, percentile, readable, round } from "./reef-probes-shared";

const years = ["2024", "2025", "2026"].map(year => `shoal-messages-${year}`);
const words = ["photos", "gateway", "Saltmere", "customer", "barometer", "ticket", "turbidity", "status page", "export job", "relay mast"];
const pick = (n: number) => words[n % words.length]!;
/** What people do in a chat, in roughly this mix: search a word, the newest of a channel, count, open memory, search documents. */
const kinds: ((n: number) => [string, string, Query])[] = [
  n => ["BM25 of a word", years[n % 3]!, { rank_by: ["text", "BM25", pick(n)], limit: 20, filters: readable, include_attributes: false }],
  n => ["BM25 of two words", years[n % 3]!, { rank_by: ["text", "BM25", `${pick(n)} ${pick(n + 3)}`], limit: 20, filters: readable, include_attributes: false }],
  n => ["newest messages", years[n % 3]!, { rank_by: ["ts", "desc"], limit: 20, filters: readable, include_attributes: false }],
  n => ["count per channel", years[n % 3]!, { aggregate_by: { count: ["Count"] }, group_by: ["channel_id"], limit: 100, filters: and(readable, ["kind", "Eq", "message"]) }],
  n => ["memory search", "shoal-decisions", { rank_by: ["statement", "BM25", pick(n)], limit: 20, filters: readable, include_attributes: false }],
  n => ["document search", "shoal-documents", { rank_by: ["text", "BM25", pick(n)], limit: 20, filters: readable, include_attributes: false }],
];

const pid = process.env.REEF_PID;
function processUse(): { residentMb: number; cpuSeconds: number } | null {
  if (!pid) return null;
  const fields = readFileSync(`/proc/${pid}/stat`, "utf8").split(") ")[1]!.split(" ");
  const resident = Number(readFileSync(`/proc/${pid}/status`, "utf8").match(/VmRSS:\s+(\d+)/)![1]);
  return { residentMb: Math.round(resident / 1024), cpuSeconds: (Number(fields[11]) + Number(fields[12])) / 100 };
}

const results: unknown[] = [];
/** The kinds that Reef answers from an index at every scale, to tell its own limit from the cost of the scans. */
const cheap = kinds.filter((_, i) => [0, 2, 4].includes(i));
for (const [mix, chosen] of [["cheap requests only", cheap], ["everything", kinds]] as const) for (const people of [1, 4, 16, 32]) {
  const seconds = 15;
  const end = performance.now() + seconds * 1_000;
  const times: { kind: string; ms: number }[] = [];
  const errors = new Map<string, number>();
  const before = processUse();
  let peakMb = before?.residentMb ?? 0;
  const watch = setInterval(() => { peakMb = Math.max(peakMb, processUse()?.residentMb ?? 0); }, 250);
  let n = 0;
  await Promise.all(Array.from({ length: people }, async () => {
    while (performance.now() < end) {
      const [kind, namespace, query] = chosen[n % chosen.length]!(n++);
      const started = performance.now();
      try {
        await reef().namespace(namespace).query(query);
        times.push({ kind, ms: performance.now() - started });
      } catch (error) {
        const text = describeError(error).slice(0, 90);
        errors.set(text, (errors.get(text) ?? 0) + 1);
        await new Promise(resolve => setTimeout(resolve, 50));
      }
    }
  }));
  clearInterval(watch);
  const after = processUse();
  const all = times.map(item => item.ms);
  const result = {
    mix, people, answered: all.length, perSecond: round(all.length / seconds), p50: round(percentile(all, 0.5)), p95: round(percentile(all, 0.95)), max: round(Math.max(...all)), errors: Object.fromEntries(errors),
    byKind: Object.fromEntries(chosen.map(kind => kind(0)[0]).map(kind => [kind, round(percentile(times.filter(item => item.kind === kind).map(item => item.ms), 0.95))])),
    process: before && after ? { peakMb, coresUsed: round((after.cpuSeconds - before.cpuSeconds) / seconds) } : null,
  };
  results.push(result);
  console.log(JSON.stringify(result));
}
finish(results);
