/**
 * Chooses the limit in lib/closeness.ts with one half of the examples and measures it with the other. Needs the generated demo company
 * and its index in a running Reef: npx tsx apps/web/scripts/tune-closeness.ts [--list]
 */
import { enoughWeight, evidenceFor } from "../lib/closeness";
import { database } from "../lib/db";
import { queryWords, searchWords, stem } from "../lib/highlight";
import { messageNamespace, textAttribute } from "../lib/namespaces";
import { matchByWords } from "../lib/common-scale";
import { mostRows, viewerFor } from "../lib/scoped";
import { search } from "../lib/search";
import * as store from "../lib/store";
import { absent, halves, present } from "../lib/testing/closeness-examples";

const db = database();
const viewer = viewerFor(db, "p1");
const names = new Set(store.people(db).flatMap(({ name }) => queryWords(name).map(stem)));

interface Judged { query: string; place: number | null; isWeakAt: (limit: number) => boolean }

async function judge(query: string, topic?: string): Promise<Judged> {
  const { hits } = await search(db, viewer, { query, scope: "messages", mode: "hybrid", sort: "relevance", limit: 10 }, { facets: false, correct: false });
  const frequencies = new Map<string, number>();
  let texts = 0;
  for (const year of store.pages.years(db)) {
    const namespace = messageNamespace(year);
    const found = await matchByWords([], viewer, "messages", namespace, searchWords(query), words => ({ rank_by: [textAttribute.messages, "BM25", words.join(" ")], limit: mostRows, include_attributes: false }), () => true);
    for (const [word, count] of found.frequencies) frequencies.set(word, (frequencies.get(word) ?? 0) + count);
    texts += store.textStatistics(db, "messages", namespace, viewer.channelIds).rows;
  }
  const targets = topic === undefined ? [] : store.topicMessages(db, topic).map(({ id }) => id);
  if (topic !== undefined && !targets.length) throw new Error(`No message is about ${topic}.`);
  const place = hits.findIndex(({ id }) => targets.includes(id));
  const found = [...store.indexedTexts(db, "messages", hits.map(({ id }) => id)).values()];
  return { query, place: place < 0 ? null : place + 1, isWeakAt: limit => found.length > 0 && found.every(text => evidenceFor(query, { frequencies, texts }, names, limit)(text).isWeak) };
}

interface Half { present: Judged[]; absent: Judged[] }
const wanted = halves(present);
const unwanted = halves(absent);
const judged = async (half: "tuning" | "heldOut"): Promise<Half> => {
  const result: Half = { present: [], absent: [] };
  for (const { query, topic } of wanted[half]) result.present.push(await judge(query, topic));
  for (const query of unwanted[half]) result.absent.push(await judge(query));
  return result;
};

/** The notice is wrong when what was looked for is among the first five results, and missing when there is nothing to find. */
function measure({ present: known, absent: unknown }: Half, limit: number) {
  const seen = known.filter(({ place }) => place !== null && place <= 5);
  return { seen: seen.length, wrong: seen.filter(one => one.isWeakAt(limit)), unseen: known.length - seen.length, unseenSaid: known.filter(one => !seen.includes(one) && one.isWeakAt(limit)).length, absent: unknown.length, missing: unknown.filter(one => !one.isWeakAt(limit)) };
}

const describe = (name: string, limit: number, { seen, wrong, unseen, unseenSaid, absent: none, missing }: ReturnType<typeof measure>) =>
  console.log(`${name} at ${limit.toFixed(2)}: wrong for ${wrong.length} of ${seen} searches that show their target among the first five, said for ${unseenSaid} of ${unseen} that do not, and for ${none - missing.length} of ${none} about nothing`);

const tuning = await judged("tuning");
const limits = Array.from({ length: 41 }, (_, index) => 0.1 + index / 50);
// A wrong notice is worse than a missing one. Of the limits that do equally well, the one in use is the lowest, which says the least.
const rated = limits.map(limit => ({ limit, ...measure(tuning, limit) })).map(one => ({ ...one, cost: 5 * one.wrong.length + one.missing.length }));
const least = Math.min(...rated.map(({ cost }) => cost));
const best = rated.filter(({ cost }) => cost === least).map(({ limit }) => limit);
for (const { limit, wrong, missing } of rated.filter((_, index) => index % 4 === 0)) console.log(`  limit ${limit.toFixed(2)}: ${wrong.length} wrong, ${missing.length} missing`);
console.log(`best limits on the tuning half: ${best[0]!.toFixed(2)} to ${best.at(-1)!.toFixed(2)}, in use ${enoughWeight}`);
const heldOut = await judged("heldOut");
for (const [name, half] of [["tuning half", tuning], ["held-out half", heldOut]] as const) {
  const result = measure(half, enoughWeight);
  describe(name, enoughWeight, result);
  if (process.argv.includes("--list") && half === tuning) { for (const { query, place } of result.wrong) console.log(`  wrong: ${query} (place ${place})`); for (const { query } of result.missing) console.log(`  missing: ${query}`); }
}
process.exit(0);
