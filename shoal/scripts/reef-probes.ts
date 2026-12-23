/**
 * Asks Reef for everything a chat search needs and measures each request: node --import tsx scripts/reef-probes.ts [--only group,…] [--out file]
 * It only reads. Anything above 200 ms is too slow to feel instant, and Shoal sends about three such requests per search.
 */
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import { reef } from "../apps/web/lib/reef";
import type { Query } from "../apps/web/lib/scoped";
import { and, database, describeError, finish, measure, type Measured, messages, oneTypo, readable, round, viewerId, wanted } from "./reef-probes-shared";

const results: Measured[] = [];
const probe = async (...values: Parameters<typeof measure>) => { results.push(await measure(...values)); };
const group = async (name: string, run: () => Promise<void>) => { if (wanted(name)) await run(); };

const one = <T>(sql: string, ...values: string[]) => database.prepare(sql).get(...values) as T;
const ticket = one<{ text: string }>("SELECT text FROM messages WHERE ts >= '2025' AND ts < '2026' AND text LIKE 'Ticket %' LIMIT 1").text.match(/\d{4}/)![0];
const busiest = one<{ id: string }>("SELECT channel_id AS id FROM messages GROUP BY channel_id ORDER BY COUNT(*) DESC LIMIT 1").id;
const spring: Filter = and(["ts", "Gte", "2025-03-01T00:00:00Z"], ["ts", "Lt", "2025-06-01T00:00:00Z"]);
const privateIds = (database.prepare("SELECT id FROM channels WHERE kind <> 'public'").all() as { id: string }[]).map(row => row.id);

const bm25 = (text: string, extra: Partial<Query> = {}): Query => ({ rank_by: ["text", "BM25", text], limit: 20, include_attributes: false, ...extra });
const ann = (text: string, extra: Partial<Query> = {}): Query => ({ rank_by: ["text", "ANN", ["Embed", text]], limit: 20, include_attributes: false, ...extra });
const count = (extra: Partial<Query>): Query => ({ aggregate_by: { count: ["Count"] }, ...extra });

await probe("warm-up", "first request", messages, bm25("gateway"));

const texts = {
  rare: ticket, medium: "Saltmere", common: "photos", two: "photos customer", four: "gateway customer photos today",
  sentence: "The build server looks fine again when the signal is weak and nobody knows why the photo upload failed",
};
await group("bm25", async () => {
  for (const [name, text] of Object.entries(texts)) {
    await probe(`bm25-${name}`, `BM25, ${name}, no filter`, messages, bm25(text));
    await probe(`bm25-${name}-in`, `BM25, ${name}, channel_id In 34`, messages, bm25(text, { filters: readable }));
  }
  const filters: [string, string, Filter][] = [
    ["eq", "one channel", ["channel_id", "Eq", busiest]],
    ["in-eq", "In 34 and one channel", and(readable, ["channel_id", "Eq", busiest])],
    ["in-range", "In 34 and three months", and(readable, spring)],
    ["in-stacked", "In 34, person, kind and three months", and(readable, ["author_id", "Eq", viewerId], ["kind", "Eq", "message"], spring)],
    ["not-in", "NotIn the private channels", ["channel_id", "NotIn", privateIds]],
    ["not", "In 34 and not one channel", and(readable, ["Not", ["channel_id", "Eq", busiest]])],
    ["or", "In 34 and (decision or has a document)", and(readable, ["Or", [["kind", "Eq", "decision"], ["has_document", "Eq", true]]])],
  ];
  for (const text of ["common", "sentence"] as const) for (const [id, what, filter] of filters) await probe(`bm25-${text}-${id}`, `BM25, ${text}, ${what}`, messages, bm25(texts[text], { filters: filter }));
  await probe("bm25-limit-900", "BM25, common, In 34, limit 900", messages, bm25(texts.common, { filters: readable, limit: 900 }));
  await probe("bm25-question-words", "BM25, only the words of a question, In 34", messages, bm25("who are you", { filters: readable }));
  await probe("bm25-documents", "BM25 over documents, title words, In 34", "shoal-documents", bm25("Field safety handbook", { filters: readable }));
  await probe("bm25-documents-free", "BM25 over documents, title words, no filter", "shoal-documents", bm25("Field safety handbook"));
  await probe("bm25-threads", "BM25 over threads, In 34", "shoal-threads", { ...bm25(""), rank_by: ["summary", "BM25", "calibration schedule"], filters: readable });
});

await group("vector", async () => {
  await probe("ann-10", "ANN, limit 10, no filter", messages, ann("password", { limit: 10 }));
  await probe("ann-10-in", "ANN, limit 10, In 34", messages, ann("password", { limit: 10, filters: readable }));
  await probe("ann-100-in", "ANN, limit 100, In 34", messages, ann("password", { limit: 100, filters: readable }));
  await probe("ann-sentence-in", "ANN, a sentence, limit 20, In 34", messages, ann(texts.sentence, { filters: readable }));
  await probe("ann-eq", "ANN, limit 20, one channel", messages, ann(texts.sentence, { filters: ["channel_id", "Eq", busiest] }));
  await probe("ann-stacked", "ANN, limit 20, In 34, person and three months", messages, ann(texts.sentence, { filters: and(readable, ["author_id", "Eq", viewerId], spring) }));
  await probe("knn-in", "kNN, a sentence, limit 20, In 34", messages, { ...ann(""), rank_by: ["text", "kNN", ["Embed", texts.sentence]], filters: readable });
  await probe("hybrid", "BM25 and ANN in one multi-query, In 34", messages, [bm25("photo upload", { filters: readable }), ann("photo upload", { filters: readable })]);
  await probe("hybrid-rrf", "the same, fused by Reef with RRF", messages, [bm25("photo upload", { filters: readable }), ann("photo upload", { filters: readable })], { rerank_by: ["RRF"], limit: 20 });
});

await group("arrays", async () => {
  const threads = (filters: Filter): Query => ({ rank_by: ["last_ts", "desc"], limit: 20, include_attributes: false, filters });
  await probe("array-contains", "newest threads of one participant", "shoal-threads", threads(["participants", "Contains", viewerId]));
  await probe("array-contains-in", "the same, In 34", "shoal-threads", threads(and(readable, ["participants", "Contains", viewerId])));
  await probe("array-any", "newest threads of any of three participants, In 34", "shoal-threads", threads(and(readable, ["participants", "ContainsAny", ["p5", "p6", "p7"]])));
  await probe("array-not", "newest threads without one participant, In 34", "shoal-threads", threads(and(readable, ["participants", "NotContains", viewerId])));
  await probe("array-group", "threads per participant", "shoal-threads", count({ group_by: ["participants"], limit: 100 }));
});

await group("text", async () => {
  await probe("prefix-bm25", "BM25, last word as a prefix (search while typing)", messages, bm25("", { rank_by: ["text", "BM25", "barome", { last_as_prefix: true }] }));
  await probe("prefix-bm25-in", "the same, In 34", messages, bm25("", { rank_by: ["text", "BM25", "barome", { last_as_prefix: true }], filters: readable }));
  await probe("phrase", "newest messages with a phrase, In 34", messages, { rank_by: ["ts", "desc"], limit: 20, include_attributes: false, filters: and(readable, ["text", "ContainsTokenSequence", "relay mast"]) });
  await probe("phrase-bm25", "BM25 of a phrase that must occur, In 34", messages, bm25("relay mast", { filters: and(readable, ["text", "ContainsTokenSequence", "relay mast"]) }));
  await probe("newest-word", "newest messages with a word, In 34", messages, { rank_by: ["ts", "desc"], limit: 20, include_attributes: false, filters: and(readable, ["text", "ContainsAllTokens", "photos"]) });
  await probe("newest-rare-word", "newest messages with a rare word, In 34", messages, { rank_by: ["ts", "desc"], limit: 20, include_attributes: false, filters: and(readable, ["text", "ContainsAllTokens", ticket]) });
  await probe("fuzzy", "Fuzzy filter without a fuzzy index", messages, { rank_by: ["ts", "desc"], limit: 20, filters: ["text", "Fuzzy", "calibraton", oneTypo] });
  await probe("highlight", "BM25, limit 20, with Highlight, In 34", messages, bm25("Saltmere", { filters: readable, compute_attributes: { snippet: ["Highlight", "text"] } }));
  await probe("highlight-ids", "Highlight for 20 known ids", messages, highlightKnownRows());
});

/** What an application would do instead: rank first, then ask for highlights of the page only. */
function highlightKnownRows(): Query {
  const ids = (database.prepare("SELECT id FROM messages WHERE ts >= '2025' AND ts < '2026' AND text LIKE '%Saltmere%' LIMIT 20").all() as { id: string }[]).map(row => row.id);
  return bm25("Saltmere", { filters: ["id", "In", ids], compute_attributes: { snippet: ["Highlight", "text"] } });
}

await group("aggregates", async () => {
  const word: Filter = ["text", "ContainsAnyToken", "photos"];
  await probe("count-all", "count, In 34", messages, count({ filters: readable }));
  await probe("count-word", "count messages with a word, In 34", messages, count({ filters: and(readable, word) }));
  await probe("count-word-free", "count messages with a word, no other filter", messages, count({ filters: word }));
  await probe("group-channel", "messages per channel, In 34", messages, count({ group_by: ["channel_id"], limit: 100, filters: readable }));
  await probe("group-two", "messages per person and month, In 34", messages, count({ group_by: ["author_id", "month"], limit: 10_000, filters: readable }));
  await probe("group-word-channel", "messages with a word per channel, In 34", messages, count({ group_by: ["channel_id"], limit: 100, filters: and(readable, word) }));
  await probe("group-word-four", "four of these counts in one multi-query", messages, ["channel_id", "author_id", "month", "kind"].map(attribute => count({ group_by: [attribute], limit: 1_000, filters: and(readable, word) })));
  await probe("group-day", "messages per day (DateTrunc), In 34", messages, count({ group_by: [{ day: ["DateTrunc", "day", "ts"] }], limit: 400, filters: readable }));
  await probe("group-month", "messages per month (DateTrunc month)", messages, count({ group_by: [{ month: ["DateTrunc", "month" as "day", "ts"] }], limit: 12, filters: readable }));
  await probe("distinct-authors", "how many people wrote, In 34", messages, { aggregate_by: { people: ["CountDistinct", "author_id"] }, filters: readable });
  await probe("distinct-threads", "how many threads contain a word, In 34", messages, { aggregate_by: { threads: ["CountDistinct", "thread_id"] }, filters: and(readable, word) });
  const found = await reef().namespace(messages).query(bm25("photos", { filters: readable, limit: 5_000 }));
  const ids = (found.rows ?? []).map(row => String(row.id));
  for (const size of [900, 1_024, 1_100, 3_000]) if (ids.length >= size) await probe(`group-ids-${size}`, `messages per channel over ${size} ids`, messages, count({ group_by: ["channel_id"], limit: 100, filters: and(readable, ["id", "In", ids.slice(0, size)]) }));
});

await group("order", async () => {
  const newest = (filters: Filter, extra: Partial<Query> = {}): Query => ({ rank_by: ["ts", "desc"], limit: 20, include_attributes: false, filters, ...extra });
  await probe("newest-in", "newest messages, In 34", messages, newest(readable));
  await probe("newest-eq", "newest messages of one channel", messages, newest(["channel_id", "Eq", busiest]));
  await probe("newest-person", "newest messages of one person, In 34", messages, newest(and(readable, ["author_id", "Eq", viewerId])));
  await probe("newest-kind", "newest decisions, In 34", messages, newest(and(readable, ["kind", "Eq", "decision"])));
  await probe("newest-range", "newest messages of three months, In 34", messages, newest(and(readable, spring)));
  await probe("newest-long", "most answered threads, In 34", messages, { ...newest(readable), rank_by: [["reply_count", "desc"], ["ts", "desc"]] });
  for (const offset of [1_000, 5_000, 9_900]) await probe(`newest-offset-${offset}`, `newest messages, In 34, offset ${offset}`, messages, newest(readable, { offset }));
  for (const offset of [100, 1_000, 5_000]) await probe(`bm25-offset-${offset}`, `BM25, four common words, In 34, offset ${offset}`, messages, bm25(texts.four, { filters: readable, offset }));
  await probe("newest-offset-10000", "newest messages, offset 10,000", messages, newest(readable, { offset: 10_000 }));
});

await group("ranking", async () => {
  const per = (attribute: string, namespace: string, text: string, filters?: Filter) => probe(`per-${attribute}${filters ? "-in" : ""}`, `BM25, at most one per ${attribute}${filters ? ", In 34" : ""}`, namespace, bm25(text, { filters, limit: { total: 20, per: { attributes: [attribute], limit: 1 } } }));
  await per("thread_id", messages, "photos");
  await per("thread_id", messages, "photos", readable);
  await per("document_id", "shoal-documents", "connectors", readable);
  await probe("recency", "BM25 plus a boost for recent messages, In 34", messages, bm25("", { rank_by: ["Sum", [["text", "BM25", "photos"], ["Product", 2, ["Decay", ["Dist", ["Attribute", "ts"], "2025-12-31T00:00:00Z"], { midpoint: "30d" }]]]], filters: readable }));
  await probe("boost-kind", "BM25 plus a boost for decisions, In 34", messages, bm25("", { rank_by: ["Sum", [["text", "BM25", "photos"], ["Product", 3, ["kind", "Eq", "decision"]]]], filters: readable }));
  await probe("rank-phrase", "BM25 plus a boost for the exact phrase, In 34", messages, bm25("", { rank_by: ["Sum", [["text", "BM25", "relay mast"], ["Product", 3, ["text", "ContainsTokenSequence", "relay mast"]]]], filters: readable }));
});

await group("many", async () => {
  await probe("multi-4", "four BM25 queries in one multi-query, In 34", messages, ["photos", "gateway", "customer", "Saltmere"].map(text => bm25(text, { filters: readable })));
  await probe("multi-17", "17 queries in one multi-query", messages, Array.from({ length: 17 }, () => bm25("Saltmere")));
  const years = ["2024", "2025", "2026"].map(year => `shoal-messages-${year}`);
  for (const [name, query] of [["word", bm25("Saltmere", { filters: readable })], ["four words", bm25(texts.four, { filters: readable })], ["a sentence", bm25(texts.sentence, { filters: readable })]] as const) {
    const errors = new Set<string>();
    const ask = (namespace: string) => reef().namespace(namespace).query(query).catch(error => { errors.add(describeError(error)); });
    let started = performance.now();
    for (const namespace of years) await ask(namespace);
    const inSequence = round(performance.now() - started);
    started = performance.now();
    await Promise.all(years.map(ask));
    const together = round(performance.now() - started);
    console.log(`years: ${name}: ${inSequence} ms one after the other, ${together} ms together ${[...errors].join()}`);
    results.push({ id: `years-${name.replaceAll(" ", "-")}`, what: `BM25 over three years, ${name}, In 34: ms in sequence, slowestMs together`, namespace: years.join(", "), ms: inSequence, slowestMs: together, examined: null, rows: 0, error: [...errors].join() || null, request: query });
  }
});

finish(results);
