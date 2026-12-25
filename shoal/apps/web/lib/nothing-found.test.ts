/**
 * When a search says that it found nothing. The rule is measured on the sample company: on its messages with a ranking by words that is
 * computed here, and on its records with a real Reef, which also tells whether the memory page keeps to phrases.
 */
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { onlyNearest } from "./closeness";
import { useDatabase } from "./db";
import { indexedWords, queryWords, searchWords, stem } from "./highlight";
import { indexTarget, indexTargets } from "./indexer";
import { listMemory } from "./memory";
import { singleNamespace } from "./namespaces";
import { viewerFor } from "./scoped";
import { searchTyped } from "./search";
import * as store from "./store";
import { absent, present } from "./testing/closeness-examples";
import { testDatabase } from "./testing/company";
import { startRealReef, withoutReef } from "./testing/real-reef";

const { db, company } = testDatabase();
const personId = "p1";
const names = new Set(company.people.flatMap(({ name }) => queryWords(name).map(stem)));

/** What a ranking by words puts first, and in how many texts each word is. */
const readable = new Set(store.readableChannelIds(db, personId));
const messages = company.messages.filter(({ channelId }) => readable.has(channelId));
const lengths: number[] = [];
const postings = new Map<string, Map<number, number>>();
for (const [index, { text }] of messages.entries()) {
  const words = indexedWords(text).map(stem);
  lengths.push(words.length);
  for (const word of words) {
    if (!postings.has(word)) postings.set(word, new Map());
    postings.get(word)!.set(index, (postings.get(word)!.get(index) ?? 0) + 1);
  }
}
const mean = lengths.reduce((sum, length) => sum + length, 0) / lengths.length;

function look(query: string) {
  const scores = new Map<number, number>();
  const frequencies = new Map<string, number>();
  for (const word of new Set(searchWords(query).map(stem))) {
    const found = postings.get(word) ?? new Map<number, number>();
    frequencies.set(word, found.size);
    const weight = Math.log1p((messages.length - found.size + 0.5) / (found.size + 0.5));
    for (const [index, times] of found) scores.set(index, (scores.get(index) ?? 0) + weight * times * 2.2 / (times + 1.2 * (0.25 + 0.75 * lengths[index]! / mean)));
  }
  const first = [...scores].sort((a, b) => b[1] - a[1]).slice(0, 50).map(([index]) => messages[index]!);
  return { first, nothing: !first.length || onlyNearest(query, { frequencies, texts: messages.length }, names, first.map(({ text }) => text)) };
}

/** Of the searches that show what was looked for among the first five, those that would show nothing instead. */
function hiddenAmong(searches: { query: string; ids: string[] }[]) {
  const seen = searches.map(({ query, ids }) => ({ query, ids, ...look(query) })).filter(({ first, ids }) => first.slice(0, 5).some(({ id }) => ids.includes(id)));
  return { seen: seen.length, hidden: seen.filter(({ nothing }) => nothing).map(({ query }) => query) };
}

test("searches for what never happened mostly find nothing", () => {
  const missed = absent.filter(query => !look(query).nothing);
  assert.ok(missed.length <= 9, `${missed.length} of ${absent.length} still show results: ${missed.join("; ")}`);
});

test("known questions and vague searches still show what they found", () => {
  const questions = hiddenAmong(company.groundTruth.filter(({ category }) => !["count", "private fact", "document"].includes(category)).map(({ question, sources }) => ({ query: question, ids: sources })));
  assert.ok(questions.seen >= 55 && questions.hidden.length <= 4, `${questions.hidden.length} of ${questions.seen}: ${questions.hidden.join("; ")}`);
  const vague = hiddenAmong(present.map(({ topic, query }) => ({ query, ids: store.topicMessages(db, topic).map(({ id }) => id) })));
  assert.ok(vague.seen >= 65 && vague.hidden.length <= 6, `${vague.hidden.length} of ${vague.seen}: ${vague.hidden.join("; ")}`);
});

test("a search of one or two known words is never empty", () => {
  for (const topic of new Set(company.memory.map(({ topic }) => topic))) {
    const words = queryWords(topic).filter(word => postings.has(stem(word)));
    for (const query of [...words, words.slice(0, 2).join(" ")]) if (query) assert.equal(look(query).nothing, false, query);
  }
});

let real: Awaited<ReturnType<typeof startRealReef>> | undefined;
before(async () => {
  if (withoutReef) return;
  real = await startRealReef();
  useDatabase(db);
  for (const target of indexTargets(db)) if (target.namespace === singleNamespace.memory) await indexTarget(db, target, () => {});
});
after(() => real?.stop());

const statements = () => company.memory.filter(({ channelId }) => readable.has(channelId)).map(({ id, topic, statement }) => ({ id, words: ` ${indexedWords(`${topic}: ${statement}`).join(" ")} ` }));

test("the memory page keeps to a phrase in quotes like the search page", { skip: withoutReef }, async () => {
  const viewer = viewerFor(db, personId);
  for (const phrase of ["flood alerts", "field app", "pressure sensors", "alert escalation"]) {
    const wanted = statements().filter(({ words }) => words.includes(` ${phrase} `)).map(({ id }) => id).sort();
    assert.ok(wanted.length > 0 && wanted.length < 100, `${phrase}: ${wanted.length}`);
    for (const q of [`"${phrase}"`, `“${phrase}” the customer`]) {
      const { records, total, withheld } = await listMemory(db, viewer, { q });
      const found = records.map(({ id }) => id).sort();
      assert.ok(wanted.every(id => found.includes(id)), `${q} finds all`);
      for (const { id, topic, statement } of records) assert.match(` ${indexedWords(`${topic}: ${statement}`).map(stem).join(" ")} `, new RegExp(` ${phrase.split(" ").map(stem).join(" ")} `), `${q}: ${id}`);
      const page = await searchTyped(db, viewer, { query: q, scope: "memory", mode: "hybrid", sort: "relevance", limit: 500 }, { facets: true, correct: true });
      assert.deepEqual([found, total, withheld], [page.hits.map(({ id }) => id).sort(), page.total, undefined], q);
    }
  }
  assert.deepEqual((await listMemory(db, viewer, { q: "\"alerts flood\"" })).records, [], "the words in another order");
});

test("the memory page finds nothing for what never happened, and the nearest records on request", { skip: withoutReef }, async () => {
  const viewer = viewerFor(db, personId);
  const q = "tattoo policy for engineers and their horses";
  const { records, total, withheld, notices } = await listMemory(db, viewer, { q });
  assert.deepEqual([records, total, withheld, notices?.length], [[], 0, true, 1]);
  const nearest = await listMemory(db, viewer, { q, nearest: true });
  assert.ok(nearest.records.length > 0 && nearest.total === nearest.records.length && !nearest.withheld);
});

test("vague and misspelled searches in memory still show the record", { skip: withoutReef }, async t => {
  const viewer = viewerFor(db, personId);
  let seen = 0;
  const hidden: string[] = [];
  for (const { topic, query } of present) {
    const { records } = await listMemory(db, viewer, { q: query, nearest: true });
    if (!records.slice(0, 5).some(record => record.topic === topic)) continue;
    seen++;
    if ((await listMemory(db, viewer, { q: query })).withheld) hidden.push(query);
  }
  const missed: string[] = [];
  for (const q of absent) if (!(await listMemory(db, viewer, { q })).withheld) missed.push(q);
  t.diagnostic(`hidden ${hidden.length} of ${seen}: ${hidden.join("; ")}`);
  const typing = { seen: 0, hidden: [] as string[], corrected: 0 };
  for (const { question, sources, category } of company.groundTruth) {
    if (["count", "private fact", "document"].includes(category)) continue;
    // A letter is missing in the two longest words.
    const words = queryWords(question).filter(word => word.length >= 6 && !/\d/.test(word)).sort((a, b) => b.length - a.length).slice(0, 2);
    const q = words.reduce((text, word) => text.replace(new RegExp(word, "i"), word.slice(0, 3) + word.slice(4)), question);
    const isIt = (records: { id: string }[]) => records.slice(0, 5).some(({ id }) => sources.includes(id.replace(/^r-/, "")));
    const { records, withheld, correctedQuery } = await listMemory(db, viewer, { q });
    if (correctedQuery && isIt(records)) typing.corrected++;
    if (!isIt((await listMemory(db, viewer, { q, nearest: true })).records)) continue;
    typing.seen++;
    if (withheld) typing.hidden.push(q);
  }
  t.diagnostic(`typing errors: ${typing.hidden.length} of ${typing.seen} hidden, ${typing.corrected} corrected: ${typing.hidden.join("; ")}`);
  t.diagnostic(`still shown ${missed.length} of ${absent.length}: ${missed.join("; ")}`);
  assert.ok(seen >= 75 && hidden.length <= 10, "known records");
  assert.ok(typing.seen >= 80 && typing.hidden.length <= 20 && typing.corrected >= 40, "typing errors");
  assert.ok(missed.length <= 20, "what never happened");
});
