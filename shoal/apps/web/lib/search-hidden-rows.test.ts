/**
 * What somebody gets must not depend on channels they cannot read, not even on how often those use an ordinary word. The same company
 * is indexed twice in a real Reef, with and without further messages in its private channel, and an outsider asks both.
 */
import assert from "node:assert/strict";
import type { DatabaseSync } from "node:sqlite";
import { after, before, test } from "node:test";
import { runAgent } from "./agent";
import type { SearchRequest } from "./contract";
import { indexTerms } from "./index-words";
import { editMessage, postMessage } from "./post";
import { drainQueue, exclusively } from "./queue";
import { recentCalls, reef } from "./reef";
import { viewerFor } from "./scoped";
import { countMessages, searchTyped } from "./search";
import { exportSearch } from "./search-export";
import { searchHelp } from "./search-help";
import * as store from "./store";
import { indexAll, smallCompany, startRealReef, withoutReef } from "./testing/real-reef";

const skip = withoutReef;
let real: Awaited<ReturnType<typeof startRealReef>>;
before(async () => { if (!skip) real = await startRealReef(); });
after(async () => { delete process.env.SHOAL_PRIVATE_KEY_NAME; if (!skip) await real.stop(); });

const outsider = "p3";
/** Messages of 2025 in public channels. Their words are as common as the hidden ones make them seem. */
const open = [
  "The harbour crane needs a new cable before winter", "Winter tyres for the van are in the shed", "Someone left the shed open again", "The cable of the winch is too short for the harbour",
  "Paint for the shed arrives with the van", "Our crane operator is on holiday in winter", "The harbour master asked for the paint list", "Short list of spare parts for the winch and the crane",
];
const hidden = ["The winter paint list for the harbour is a secret", "Crane and winch, crane and van", "Shed shed shed", "The harbour cable, the harbour paint and a very long list of other things about the winter that nobody outside needs to know"];

const say = (db: DatabaseSync, id: string, channelId: string, ts: string, text: string) =>
  store.insertMessage(db, { id, channelId, authorId: "p2", ts, text, threadId: null, isRoot: false, replyCount: 0, kind: "message", topic: null, documentId: null });

async function company(extra: number, key?: string): Promise<DatabaseSync> {
  if (key) process.env.SHOAL_PRIVATE_KEY_NAME = key; else delete process.env.SHOAL_PRIVATE_KEY_NAME;
  for await (const { id } of reef().namespaces()) await reef().namespace(id).deleteAll();
  const db = smallCompany();
  for (let i = 0; i < 60; i++) say(db, `o${i}`, i % 3 ? "c1" : "c2", `2025-0${1 + i % 9}-${10 + i % 17}T09:00:00.000Z`, `${open[i % open.length]}${i % 4 ? "" : ", says the report"}, entry ${"abcdefghijklmnop"[i % 16]}${i}.`);
  for (let i = 0; i < extra; i++) say(db, `h${i}`, "c3", `2025-0${1 + i % 9}-20T09:00:00.000Z`, `${hidden[i % hidden.length]}.`);
  if (extra) {
    // A year in which only the hidden channel was used, and hidden rows in the other namespaces.
    say(db, "h-old", "c3", "2019-05-01T09:00:00.000Z", "The first winter with the crane.");
    say(db, "h-new", "c4", "2027-05-01T09:00:00.000Z", "The last winter with the crane.");
    db.prepare("INSERT INTO documents (id, channel_id, author_id, ts, title, body) VALUES ('d2', 'c3', 'p1', '2025-03-01T09:00:00.000Z', 'Harbour probes', 'River probes measure the harbour, the water and the river level.')").run();
    store.saveMemory(db, { id: "r-h0", kind: "decision", statement: "The crane gets paint in winter.", status: "resolved", channelId: "c3", threadId: null, ownerId: "p1", ts: "2025-03-01T09:00:00.000Z", topic: "crane paint", sourceMessageId: "h0" });
  }
  store.saveMemory(db, { id: "r-o1", kind: "decision", statement: "The van gets winter tyres in October.", status: "resolved", channelId: "c1", threadId: null, ownerId: "p2", ts: "2025-03-01T09:00:00.000Z", topic: "winter tyres", sourceMessageId: "o1" });
  store.saveMemory(db, { id: "r-o2", kind: "decision", statement: "The crane gets a new cable every winter.", status: "resolved", channelId: "c1", threadId: null, ownerId: "p2", ts: "2025-04-01T09:00:00.000Z", topic: "crane cable", sourceMessageId: "o0" });
  await indexAll(db);
  return db;
}

const queries = ["winter", "harbour paint list", "crane winch van shed", "who painted the harbour crane in winter", "opera tickets for the crane operator", "short cable report harbour", "\"spare parts\" crane", "+harbour paint", "shed -van", "cran*", "harbor pain", "river probes", ""];
const variants: Partial<SearchRequest>[] = [{}, { mode: "text" }, { mode: "semantic" }, { sort: "newest" }, { sort: "decisions" }, { onePerThread: true }, { rerank: true }, { channelIds: ["c1"] }, { scope: "threads" }, { scope: "memory" }, { scope: "documents" }];
const questions = ["Who paints the crane?", "What was decided about the winter tyres?", "How many messages are about the harbour?", "Who knows about the winch?", "When does the opera begin in the shed?", "How many messages were posted per year?"];

/** Only how long something took may differ. */
const written = (value: unknown): string => JSON.stringify(value, (key, one: unknown) => ["tookMs", "clientMs", "serverMs", "rerankMs", "embeddingMs", "ms", "timing"].includes(key) ? undefined : one, 1);

/** Everything that the outsider can ask, with the whole answer. */
async function answers(db: DatabaseSync): Promise<Map<string, string>> {
  const found = new Map<string, string>();
  const viewer = () => viewerFor(db, outsider);
  for (const query of queries) for (const change of variants) {
    const request: SearchRequest = { query, scope: "messages", mode: "hybrid", sort: "relevance", limit: 30, ...change };
    found.set(`"${query}" ${JSON.stringify(change)}`, written(await searchTyped(db, viewer(), request, { facets: true, correct: true, wordsInstead: true, forPage: true })));
  }
  for (const question of questions) found.set(question, written(await runAgent(db, { question, viewerId: outsider }, { mode: "demo" })));
  for (const by of ["year", "month", "channel", "author"] as const) for (const query of [undefined, "winter crane"]) found.set(`count by ${by} ${query}`, written(await countMessages(db, viewer(), by, {}, query)));
  found.set("export", written(await exportSearch(db, outsider, { query: "winter paint", scope: "messages", mode: "hybrid", sort: "relevance" })));
  found.set("help", written(await searchHelp(db, viewer(), { query: "opera -winter", scope: "messages", mode: "hybrid", sort: "relevance" }, { rewriter: null, rewrite: false })));
  found.set("log", written(recentCalls(outsider)));
  return found;
}

function assertSame(actual: Map<string, string>, wanted: Map<string, string>, when: string): void {
  assert.equal(actual.size, wanted.size);
  for (const [asked, answer] of wanted) assert.equal(actual.get(asked), answer, `${when}: ${asked}`);
}

for (const key of [undefined, "private-channels"]) {
  test(`an outsider gets the same bytes whatever hidden channels hold${key ? ", also when those are encrypted" : ""}`, { skip }, async () => {
    const without = await answers(await company(0, key));
    assert.ok([...without.values()].some(answer => answer.includes("\"weak\"")), "one of them has the notice");
    const db = await company(40, key);
    assertSame(await answers(db), without, "indexed");
    if (key) return;

    let release = () => {};
    const held = new Promise<void>(resolve => { release = resolve; });
    for (const lane of ["shoal-messages-2025", `shoal-messages-${new Date().getUTCFullYear()}`]) void exclusively(db, lane, () => held);
    try {
      for (let i = 0; i < 5; i++) await postMessage(db, { channelId: "c3", authorId: "p1", text: `Winter paint for the crane, part ${i}.`, threadId: null });
      await editMessage(db, "p2", "h1", { text: "The harbour master and the winch.", version: 1 });
      assertSame(await answers(db), without, "while hidden writes wait");
    } finally { release(); }
    assert.equal(await drainQueue(db, 10_000), 0);
    assertSame(await answers(db), without, "after the writes");
  });
}

test("a person sees only years in which they can find a message, in the log of requests too", { skip }, async () => {
  const db = await company(40);
  const years = async (person: string) => {
    const { reef: calls } = await searchTyped(db, viewerFor(db, person), { query: "winter", scope: "messages", mode: "hybrid", sort: "relevance" }, { facets: true, correct: true });
    return [...new Set(calls.map(({ namespace }) => namespace.slice(-4)))].sort();
  };
  assert.deepEqual([await years("p3"), await years("p2")], [["2024", "2025"], ["2019", "2024", "2025", "2027"]]);
});

test("Shoal's scores put texts into the order of Reef's own", { skip }, async () => {
  const db = await company(0);
  for (const query of ["winter", "harbour paint list", "crane winch van shed", "painted cables reported"]) {
    // Somebody who can read everything, so that both count the same texts.
    const { hits } = await searchTyped(db, viewerFor(db, "p1"), { query, scope: "messages", mode: "text", sort: "relevance", limit: 100, from: "2025-01-01", to: "2025-12-31" }, { facets: false, correct: false });
    const { rows } = await reef().namespace("shoal-messages-2025").query({ rank_by: ["text", "BM25", query], limit: 100 });
    const places = new Map(rows!.map((row, index) => [String(row.id), { index, score: Number(row.$dist) }]));
    assert.deepEqual(hits.map(({ id }) => id).sort(), [...places.keys()].sort(), query);
    // Shoal estimates the mean length, so texts whose scores hardly differ may change places.
    const scores = hits.map(({ id }) => places.get(id)!.score);
    for (let index = 1; index < scores.length; index++) assert.ok(scores[index]! <= Math.min(...scores.slice(0, index)) * 1.03, `${query}: ${scores.slice(0, index + 1).map(score => score.toFixed(3))}`);
  }
});

test("words have the form that Reef gives them", () => {
  assert.deepEqual(indexTerms("The calibrations of 3 gauges, calibrated twice: they were relying on Anna's hopping, dying skies."), ["calibr", "3", "gaug", "calibr", "twice", "were", "reli", "anna", "hop", "die", "sky"]);
  assert.deepEqual(indexTerms("Operational organisations' generosity proceeded succeeding yachts; early news, e.g. résumé 压力 v2.4.1"), ["oper", "organis", "generos", "proceed", "succeed", "yacht", "earli", "news", "e.g", "resume", "压", "力", "v2.4.1"]);
});
