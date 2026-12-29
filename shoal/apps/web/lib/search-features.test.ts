import assert from "node:assert/strict";
import { after, afterEach, before, beforeEach, test } from "node:test";
import { orderExpression } from "./boosts";
import type { SearchRequest } from "./contract";
import { cursorFor, isCursor, readCursor } from "./cursor";
import { markRanges } from "./highlight";
import { indexTargets } from "./indexer";
import { interleave, secondPlace } from "./rank";
import { viewerFor } from "./scoped";
import { countMessages, searchTyped } from "./search";
import { understand } from "./search-box";
import { toCsv } from "./search-export";
import * as store from "./store";
import { testDatabase } from "./testing/company";
import { type RecordedQuery, startFakeReef } from "./testing/fake-reef";

const { db, company } = testDatabase();
const person = company.people[0]!;
const viewer = () => viewerFor(db, person.id);
const readable = company.messages.filter(message => store.canRead(db, person.id, message.channelId));
const thread = company.threads.find(item => readable.filter(message => message.threadId === item.id && message.ts.startsWith("2025")).length >= 3)!;
const inThread = readable.filter(message => message.threadId === thread.id && message.ts.startsWith("2025")).slice(0, 3);
const others = readable.filter(message => message.threadId === null && message.ts.startsWith("2025")).slice(0, 3);
const sample = [...inThread, ...others];

let answers: (query: RecordedQuery) => { id: string; $dist: number }[] = () => [];
let failure: { status: number; error: string } | undefined;
let unranked: { status: number; error: string } | undefined;
let fake: Awaited<ReturnType<typeof startFakeReef>>;
before(async () => { fake = await startFakeReef({ rows: query => answers(query), failure: ({ query }) => query.compute_attributes ? failure : query.rerank_by && !Array.isArray(query.rerank_by) ? unranked : undefined }); });
after(() => fake.stop());
beforeEach(() => {
  fake.queries.length = 0; fake.fusions.length = 0;
  answers = ({ namespace }) => namespace.endsWith("2025") ? sample.map(({ id }, index) => ({ id, $dist: 10 - index })) : [];
});
afterEach(() => { failure = undefined; unranked = undefined; });

const request: SearchRequest = { query: "sensor", scope: "messages", mode: "hybrid", sort: "relevance", from: "2025-01-01", to: "2025-12-31" };
const ask = (change: Partial<SearchRequest> = {}, forPage = true) => searchTyped(db, viewer(), { ...request, ...change }, { facets: true, correct: true, wordsInstead: true, forPage });
const written = (part: string) => fake.queries.filter(({ query }) => JSON.stringify(query).includes(part));

const valueIn = (rank: unknown, id: string): number => ((rank as [string, [string, number, [string, string, string[]]][]])[1]).reduce((sum, [, power, [, , ids]]) => sum + (ids.includes(id) ? power : 0), 0);

test("Reef fuses the order by words of Shoal with its own by vectors, and each result says its places", async () => {
  const all = answers;
  answers = query => query.query.rank_by?.[0] === "Sum" ? sample.map(({ id }) => ({ id, $dist: valueIn(query.query.rank_by, id) })).sort((a, b) => b.$dist - a.$dist) : all(query);
  const { hits } = await ask();
  assert.deepEqual(fake.fusions, [{ namespace: "shoal-messages-2025", rerank_by: ["RRF", { weights: [1, 0.05] }], limit: 6 }]);
  assert.deepEqual(hits.map(({ why }) => [why!.wordPlace, why!.meaningPlace, why!.fusedBy]), hits.map(({ id }, index) => [index + 1, sample.findIndex(one => one.id === id) + 1, "reef"]));
  const [order] = written("\"Sum\"");
  assert.ok(!JSON.stringify(order!.query.rank_by).includes("BM25"));
  answers = query => query.query.rank_by?.[1] === "BM25" ? [...sample].reverse().map(({ id }, index) => ({ id, $dist: 100 - 9 * index })) : all(query);
  assert.deepEqual((await ask({ mode: "text" })).hits.map(({ id }) => id), hits.map(({ id }) => id));
});

test("an order is written in a few parts, whatever its length", () => {
  for (const length of [1, 2, 7, 400]) {
    const ids = Array.from({ length }, (_, index) => `m${index}`);
    const expression = orderExpression(ids);
    assert.ok((expression as unknown as [string, unknown[]])[1].length <= 9);
    assert.deepEqual(ids.map(id => valueIn(expression, id)), ids.map((_, index) => length - index));
  }
});

test("the order with boosts is one expression, and its points add up to Reef's sum", async () => {
  const { hits } = await ask({ sort: "decisions" });
  const [asked] = written("\"Sum\"").filter(({ query }) => query.rank_by?.[0] === "Sum");
  const text = JSON.stringify(asked!.query.rank_by);
  for (const part of ["Decay", "\"kind\",\"Eq\",\"decision\"", "\"pinned\",\"Eq\",true", "\"channel_id\",\"In\""]) assert.ok(text.includes(part), part);
  assert.ok(!text.includes("BM25"), "BM25 in a sum makes Reef read every text");
  assert.ok(hits.every(({ why }) => why!.points[0]!.label === "Match"));
  assert.equal(Math.max(...hits.map(({ why }) => why!.points[0]!.points)), 10);
  assert.deepEqual(fake.fusions, []);
});

test("one result per thread, with the number of further matches", async () => {
  const answer = await ask({ onePerThread: true });
  assert.deepEqual(fake.fusions[0]!.limit, { total: 6, per: { attributes: ["conversation_id"], limit: 1 } });
  assert.deepEqual(answer.hits.map(({ id }) => id), [inThread[0]!.id, ...others.map(({ id }) => id)]);
  assert.deepEqual(answer.hits.map(({ moreInThread }) => moreInThread), [2, 0, 0, 0]);
  assert.deepEqual([answer.total, answer.threads], [6, 4]);
});

test("a thread filter keeps the other threads out", async () => {
  const words = await ask({ threadId: thread.id, facets: false });
  assert.deepEqual([words.hits.map(({ id }) => id), words.hits.every(({ threadId }) => threadId === thread.id)], [inThread.map(({ id }) => id), true]);
  await ask({ query: "", threadId: thread.id, facets: false });
  assert.ok(written("\"conversation_id\",\"Eq\"").length > 0, "without a text Reef has to apply it");
});

test("operators become filters, and what is not understood is said", async () => {
  const answer = await ask({ query: "sensor \"alert page\" has:document has:cake from:nobody-here before:soon" });
  assert.deepEqual(answer.hits, []);
  assert.equal(answer.notices!.length, 3);
  assert.equal(fake.queries.length, 0, "nobody has the name, so nothing is asked");
  await ask({ query: "sensor \"alert page\" has:document" });
  assert.ok(written("ContainsTokenSequence").every(({ query }) => JSON.stringify(query.filters).includes("\"id\",\"In\"")));
});

test("a name with one wrong letter stands for the person or channel it resembles, and a notice says so", () => {
  const person = company.people.find(({ name }) => name.split(" ").every(part => part.length > 5))!;
  const wrong = (name: string) => `${name.slice(0, 2)}${name.slice(3)}`;
  const [first] = person.name.split(" ");
  const read = (query: string, viewerId = person.id) => understand(db, viewerFor(db, viewerId), { ...request, query });
  for (const typed of [`"${wrong(person.name)}"`, wrong(first!), wrong(person.handle)]) {
    const { request: asked, notices } = read(`sensor from:${typed}`);
    assert.ok(asked.authorIds!.includes(person.id), typed);
    assert.match(notices.join(), new RegExp(`^There is no person named .* These results are from .*${person.name}`));
  }
  assert.deepEqual(read(`sensor from:${first}`).notices, []);
  const support = [...store.channelNames(db)].find(([, name]) => name === "support")!;
  assert.deepEqual(read("sensor in:suport").request.channelIds, [support[0]]);
  assert.deepEqual(read("sensor in:suport").notices, ["There is no channel named “suport” that you can read. These results are from support."]);
  assert.deepEqual(read("sensor from:kia").notices, ["There is no person named “kia”."], "short names are left alone");
  const secret = company.groundTruth.find(item => item.category === "private fact")!;
  const hidden = store.channelNames(db).get(store.message(db, secret.sources[0]!)!.channelId)!;
  assert.deepEqual(read(`sensor in:${wrong(hidden)}`, secret.viewerId).notices, [`There is no channel named “${wrong(hidden)}” that you can read.`], "a hidden channel is not suggested");
});

test("a hidden channel is answered like one that does not exist", async () => {
  const secret = company.groundTruth.find(item => item.category === "private fact")!;
  const name = store.channelNames(db).get(store.message(db, secret.sources[0]!)!.channelId)!;
  const typed = async (channel: string) => JSON.stringify({ ...await searchTyped(db, viewerFor(db, secret.viewerId), { ...request, query: `sensor in:${channel}` }, { facets: true, correct: true }), tookMs: 0 });
  assert.equal((await typed(name)).replaceAll(name, "nowhere"), await typed("nowhere"));
});

test("a name that nothing contains is searched by its words, and the page says so", async () => {
  const all = answers;
  answers = query => JSON.stringify(query.query.filters ?? "").includes("Regex") ? [] : all(query);
  const { hits, notices, understood } = await ask({ query: "sensor ABC-1234" });
  assert.equal(hits.length, sample.length);
  assert.match(notices![0]!, /Nothing contains ABC-1234 exactly/);
  assert.deepEqual(understood, []);
});

test("reranking compares the first results again and keeps ties in place", async () => {
  const all = answers;
  answers = query => query.query.rerank_by ? sample.map(({ id }, index) => ({ id, $dist: index === 4 ? 1 : 0.5 })) : all(query);
  const { hits, rerankMs } = await ask({ rerank: true });
  assert.deepEqual(hits.map(({ id }) => id), [sample[4]!, ...sample.filter((_, index) => index !== 4)].map(({ id }) => id));
  assert.deepEqual(hits[0]!.why!.reranked, { from: 5, score: 1 });
  assert.equal(typeof rerankMs, "number");
  assert.equal((await ask()).rerankMs, null);
});

test("an external reranking model reads no private text unless a setting allows it", async () => {
  const secret = company.groundTruth.find(item => item.category === "private fact")!;
  const hidden = store.message(db, secret.sources[0]!)!.channelId;
  assert.ok(!store.publicChannelIds(db).has(hidden));
  const member = store.message(db, secret.sources[0]!)!.authorId;
  const asMember = async () => { fake.queries.length = 0; await searchTyped(db, viewerFor(db, member), { ...request, rerank: true }, { facets: false, correct: true }); return JSON.stringify(written("rerank_by").map(({ query }) => query)); };
  assert.ok((await asMember()).includes(`"${hidden}"`));
  try {
    process.env.SHOAL_RERANK_MODEL = "some/reranker";
    const asked = await asMember();
    assert.ok(asked.includes("some/reranker"));
    assert.ok(!asked.includes(`"${hidden}"`));
    process.env.SHOAL_PRIVATE_TEXT_TO_PROVIDERS = "1";
    assert.ok((await asMember()).includes(`"${hidden}"`));
  } finally {
    delete process.env.SHOAL_RERANK_MODEL;
    delete process.env.SHOAL_PRIVATE_TEXT_TO_PROVIDERS;
  }
});

test("a search answers in its first order when the reranking model fails", async () => {
  const plain = await ask();
  unranked = { status: 502, error: "Model request failed" };
  const { hits, rerankMs, notices } = await ask({ rerank: true });
  assert.deepEqual(hits.map(({ id }) => id), plain.hits.map(({ id }) => id));
  assert.equal(rerankMs, null);
  assert.match(notices!.at(-1)!, /could not be compared once more/);
});

test("marks come from Reef only where its text is the app's text, and otherwise Shoal says that it marked itself", async () => {
  const all = answers;
  const [first] = sample as [typeof sample[number]];
  const mark = (text: string) => ({ words: [{ text, fragment_range: [0, first.text.length], match_ranges: [[0, 4]] }] });
  answers = query => query.query.compute_attributes ? [{ id: first.id, $dist: 0, ...mark(first.text) }] : all(query);
  const good = await ask({ limit: 1 });
  assert.equal(good.highlightedBy, "reef");
  assert.ok(good.hits[0]!.snippet.startsWith(`<mark>${first.text.slice(0, 4)}</mark>`));
  answers = query => query.query.compute_attributes ? [{ id: first.id, $dist: 0, ...mark("x".repeat(first.text.length)) }] : all(query);
  const wrong = await ask({ limit: 1 });
  assert.equal(wrong.highlightedBy, "app");
  assert.ok(!wrong.hits[0]!.snippet.includes("xxxx"));
  failure = { status: 500, error: "no" };
  assert.equal((await ask({ limit: 1 })).highlightedBy, "app");
});

test("pages follow each other without a gap or a repeat", async () => {
  for (const sort of ["relevance", "newest", "oldest"] as const) {
    const seen: string[] = [];
    let cursor: string | null | undefined;
    do {
      const answer = await ask({ sort, limit: 4, cursor: cursor ?? undefined, facets: false });
      seen.push(...answer.hits.map(({ id }) => id));
      cursor = answer.nextCursor;
    } while (cursor && seen.length < 20);
    assert.deepEqual([...seen].sort(), sample.map(({ id }) => id).sort(), sort);
  }
});

test("without a text the next page begins after a row, not after a number of rows", async () => {
  const { nextCursor } = await ask({ query: "", limit: 2 });
  assert.ok("id" in readCursor(nextCursor!));
  fake.queries.length = 0;
  await ask({ query: "", limit: 2, cursor: nextCursor!, facets: false });
  const { filters, rank_by } = fake.queries[0]!.query;
  assert.deepEqual(rank_by, [["ts", "desc"], ["id", "asc"]]);
  assert.match(JSON.stringify(filters), /"Or",\[\["ts","Lt".*"And",\[\["ts","Eq".*"id","Gt"/);
});

test("a cursor is checked like any other input", () => {
  assert.deepEqual(readCursor(cursorFor({ offset: 40 })), { offset: 40 });
  const encode = (value: unknown) => Buffer.from(JSON.stringify(value)).toString("base64url");
  for (const wrong of ["", "x", encode([-1]), encode([1e9]), encode(["2025", "m1"]), encode(["2025-01-01T00:00:00.000Z", "a\"b"]), encode({})]) assert.equal(isCursor(wrong), false, wrong);
});

test("counts by month are the same matches as the total", async () => {
  const { facets, total } = await ask();
  const months = facets.find(({ field }) => field === "month")!.values;
  assert.deepEqual(months.map(({ value }) => value), [...new Set(sample.map(({ ts }) => ts.slice(0, 7)))].sort());
  assert.equal(months.reduce((sum, { count }) => sum + count, 0), total);
});

test("the quick search asks for nothing but results", async () => {
  await ask({}, false);
  assert.equal(written("Highlight").length, 0);
});

test("years are joined by their best heads and keep their own order", () => {
  const value: Record<string, number> = { a: 5, b: 9, c: 8, d: 1 };
  assert.deepEqual(interleave([["a", "b"], ["c", "d"]], id => value[id]!), ["c", "a", "b", "d"]);
  assert.equal(secondPlace(1 / 63 + 0.05 / 72, 3, [1, 0.05]), 12);
  assert.equal(secondPlace(1 / 63 + 0.05 / 72, 5, [1, 0.05]), null);
});

test("neighbouring Chinese characters are one mark, and a text without spaces is cut near the match", () => {
  assert.equal(markRanges("我们讨论压力传感器", [[4, 5], [5, 6], [6, 7], [7, 8], [8, 9]]), "我们讨论<mark>压力传感器</mark>");
  assert.match(markRanges(`${"水".repeat(400)}压力${"水".repeat(50)}`, [[400, 402]]), /<mark>压力<\/mark>/);
});

test("a file cannot run formulas in a spreadsheet", () => {
  const row = { type: "messages" as const, id: "m1", date: "", channel: "general", author: "", kind: "", title: "", text: "=1+1, \"x\"\nnext", threadId: "" };
  assert.ok(toCsv([row]).includes(`general,,,,"'=1+1, ""x""\nnext",`));
});

test("only years with messages that search may find are asked, like the ones that are indexed", async () => {
  const { db: own } = testDatabase();
  const asked = async () => {
    fake.queries.length = 0;
    await searchTyped(own, viewerFor(own, person.id), { query: "sensor", scope: "messages", mode: "hybrid", sort: "relevance" }, { facets: true, correct: false });
    await searchTyped(own, viewerFor(own, person.id), { query: "", scope: "messages", mode: "hybrid", sort: "newest" }, { facets: true, correct: false });
    await countMessages(own, viewerFor(own, person.id), "year", {});
    return [...new Set(fake.queries.map(({ namespace }) => namespace))].sort();
  };
  const indexed = () => indexTargets(own).filter(({ scope }) => scope === "messages").map(({ namespace }) => namespace);
  const first = Number(store.pages.years(own)[0]);
  own.prepare("INSERT INTO channels (id, name, kind, topic) VALUES ('old', 'old-project', 'public', '')").run();
  store.insertMessage(own, { id: "m-old", channelId: "old", authorId: person.id, ts: `${first - 2}-06-01T09:00:00.000Z`, text: "The first sensor.", threadId: null, isRoot: false, replyCount: 0, kind: "message", topic: null, documentId: null });
  assert.equal(indexed()[0], `shoal-messages-${first - 2}`);
  assert.deepEqual(await asked(), indexed());
  own.prepare("UPDATE channels SET archived_ts = '2026-01-01T00:00:00.000Z' WHERE id = 'old'").run();
  assert.equal(indexed()[0], `shoal-messages-${first}`);
  assert.deepEqual(await asked(), indexed());
  own.exec("UPDATE channels SET archived_ts = '2026-01-01T00:00:00.000Z'");
  assert.deepEqual([indexed(), await asked()], [[], []]);
});
