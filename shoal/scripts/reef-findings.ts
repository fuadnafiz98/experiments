/** Repeats the slow Reef requests from the README against the small index: npm run findings */
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import { openDatabase } from "../apps/web/lib/db";
import { reef } from "../apps/web/lib/reef";
import type { Query } from "../apps/web/lib/scoped";
import { people, readableChannelIds } from "../apps/web/lib/store";
import { loadEnvironment } from "./environment";

loadEnvironment();
const db = openDatabase();
const readable: Filter = ["channel_id", "In", readableChannelIds(db, people(db)[0].id)];
db.close();

const messages = "shoal-messages-2025";
const question = "Who should I ask about the bootloader?";
const hasWord: Filter = ["text", "ContainsAnyToken", "gateway"];
const count = (attribute: string): Query => ({ aggregate_by: { count: ["Count"] }, group_by: [attribute], limit: 1_000, filters: hasWord });

async function run(namespace: string, queries: Query[]): Promise<{ ms: number; examined: number }> {
  const started = performance.now();
  const { performance: timing } = queries.length === 1 ? await reef().namespace(namespace).query(queries[0]) : await reef().namespace(namespace).multiQuery({ queries });
  return { ms: performance.now() - started, examined: timing.exhaustive_search_count };
}

async function report(name: string, namespace: string, ...queries: Query[]): Promise<void> {
  const runs = [await run(namespace, queries), await run(namespace, queries), await run(namespace, queries)].sort((a, b) => a.ms - b.ms);
  console.log(`${name.padEnd(58)} ${runs[1].ms.toFixed(0).padStart(6)} ms  ${runs[1].examined} rows examined`);
}

await run(messages, [{ rank_by: ["text", "BM25", "gateway"], limit: 1 }]);
await report("1  BM25, common word, no filter", messages, { rank_by: ["text", "BM25", question], limit: 10 });
await report("1  the same with the permission filter", messages, { rank_by: ["text", "BM25", question], limit: 10, filters: readable });
await report("3  vector search, limit 10", messages, { rank_by: ["text", "ANN", ["Embed", "password"]], limit: 10 });
await report("3  vector search, limit 60", messages, { rank_by: ["text", "ANN", ["Embed", "password"]], limit: 60 });
await report("4  every match by BM25", messages, { rank_by: ["text", "BM25", "gateway"], limit: 900, include_attributes: false });
await report("4  grouped count with ContainsAnyToken", messages, count("channel_id"));
await report("5  four of those in one multi-query", messages, ...["channel_id", "author_id", "month", "kind"].map(count));
await report("6  BM25", messages, { rank_by: ["text", "BM25", "gateway"], limit: 20 });
await report("6  BM25 with Highlight", messages, { rank_by: ["text", "BM25", "gateway"], limit: 20, compute_attributes: { snippet: ["Highlight", "text"] } });
await report("7  BM25 over documents", "shoal-documents", { rank_by: ["text", "BM25", "connectors"], limit: 10, include_attributes: false });
await report("7  the same, one passage per document", "shoal-documents", {
  rank_by: ["text", "BM25", "connectors"], limit: { total: 10, per: { attributes: ["document_id"], limit: 1 } }, include_attributes: false,
});

const years = ["2024", "2025", "2026"].map(year => `shoal-messages-${year}`);
const scan: Query[] = [{ rank_by: ["text", "BM25", question], limit: 10, filters: readable }];
let started = performance.now();
for (const namespace of years) await run(namespace, scan);
const inSequence = performance.now() - started;
started = performance.now();
await Promise.all(years.map(namespace => run(namespace, scan)));
console.log(`2  three scans: ${(inSequence / 1_000).toFixed(1)} s in sequence, ${((performance.now() - started) / 1_000).toFixed(1)} s together`);
