/**
 * Repeats the measured findings of REEF-FINDINGS.md that need no writes: npm run findings
 * The numbers are the numbers of that file. scripts/reef-probes-writes.ts repeats 7, 13, 15 and 16, scripts/reef-probes-errors.ts 16 to 22.
 */
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import { reef } from "../apps/web/lib/reef";
import type { Query } from "../apps/web/lib/scoped";
import { and, database, describeError, measure, messages, percentile, readable, viewerId } from "./reef-probes-shared";

const base = { limit: 20, include_attributes: false } as const;
const bm25 = (text: string, filters?: Filter): Query => ({ ...base, rank_by: ["text", "BM25", text], filters });
const count = (attribute: string, filters: Filter): Query => ({ aggregate_by: { count: ["Count"] }, group_by: [attribute], limit: 1_000, filters });
const sentence = "The build server looks fine again when the signal is weak and nobody knows why the photo upload failed";
const hasWord = and(readable, ["text", "ContainsAllTokens", "photos"]);

await measure("-", "warm-up", messages, bm25("gateway"));

const newest: Query = { ...base, rank_by: ["ts", "desc"], filters: readable };
for (const people of [1, 2, 4, 8]) {
  const times: number[] = [];
  const started = performance.now();
  await Promise.all(Array.from({ length: people }, async () => {
    while (performance.now() - started < 5_000) {
      const asked = performance.now();
      await reef().namespace(messages).query(newest).then(() => times.push(performance.now() - asked), error => console.log(describeError(error)));
    }
  }));
  const perSecond = times.length / ((performance.now() - started) / 1_000);
  console.log(`1  newest 20 messages, ${people} at a time: ${perSecond.toFixed(1)} answers per second, p50 ${percentile(times, 0.5).toFixed(0)} ms`);
}

await measure("2", "BM25 of a sentence, no filter", messages, bm25(sentence));
await measure("2", "the same with the permission filter", messages, bm25(sentence, readable));
await measure("3", "one person's messages", messages, bm25(sentence, ["author_id", "Eq", viewerId]));
await measure("3", "the same condition inside And", messages, bm25(sentence, and(["author_id", "Eq", viewerId])));
await measure("3", "the same inside And with one month", messages, bm25(sentence, and(["author_id", "Eq", viewerId], ["month", "Eq", "2025-04"])));
await measure("4", "every match of a word by BM25", messages, { ...bm25("photos", readable), limit: 10_000 });
await measure("4", "newest messages with the word", messages, { ...base, rank_by: ["ts", "desc"], filters: hasWord });
await measure("4", "messages with the word per channel", messages, count("channel_id", hasWord));
await measure("8", "BM25 with the last word as a prefix", messages, { ...base, rank_by: ["text", "BM25", "barome", { last_as_prefix: true }] });
await measure("6", "vector search, limit 10", messages, { ...base, limit: 10, rank_by: ["text", "ANN", ["Embed", "password"]], filters: readable });
await measure("6", "vector search, limit 100", messages, { ...base, limit: 100, rank_by: ["text", "ANN", ["Embed", "password"]], filters: readable });
await measure("9", "BM25", messages, bm25("Saltmere", readable));
await measure("9", "BM25 with Highlight", messages, { ...bm25("Saltmere", readable), compute_attributes: { snippet: ["Highlight", "text"] } });
await measure("10", "BM25, one message per thread", messages, { ...bm25("photos", readable), limit: { total: 20, per: { attributes: ["thread_id"], limit: 1 } } });
await measure("12", "four counts of a word in one multi-query", messages, ["channel_id", "author_id", "month", "kind"].map(attribute => count(attribute, hasWord)));
await measure("14", "messages per person", messages, count("author_id", readable));
/** What the search page counts beside its filters. */
const facets = { queries: [{ ...count("channel_id", readable), group_by: ["channel_id", "kind"] }, { ...count("author_id", readable), group_by: ["author_id", "month"], limit: 10_000 }] };
type Several = Parameters<ReturnType<ReturnType<typeof reef>["namespace"]>["multiQuery"]>[0];
for (const left of [0, 1, 5]) {
  for (let i = 0; i < left; i++) {
    const page = new AbortController();
    reef().namespace(messages).multiQuery(facets as Several, { signal: page.signal }).catch(() => undefined);
    setTimeout(() => page.abort(), 50);
  }
  await new Promise(resolve => setTimeout(resolve, 100));
  const asked = performance.now();
  await reef().namespace(messages).query(bm25("photos", readable)).catch(error => console.log(describeError(error)));
  console.log(`1  BM25 of a word after ${left} counts whose client disconnected: ${(performance.now() - asked).toFixed(0)} ms`);
}
database.close();
