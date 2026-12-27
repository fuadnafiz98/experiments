import assert from "node:assert/strict";
import type { DatabaseSync } from "node:sqlite";
import { after, before, test } from "node:test";
import { capabilities, forgetCapabilities, reefMetrics } from "./capabilities";
import type { ReefCall, SearchRequest, SearchResponse } from "./contract";
import { postMessage } from "./post";
import { reef } from "./reef";
import { matchesOf, type Query, scopedQuery, viewerFor } from "./scoped";
import { countMessages, searchTyped } from "./search";
import * as store from "./store";
import { indexAll, smallCompany, startRealReef, withoutReef } from "./testing/real-reef";

const skip = withoutReef;
let real: Awaited<ReturnType<typeof startRealReef>>;
let db: DatabaseSync;

const words = ["gauge", "battery", "gateway", "coffee", "invoice", "probe", "river", "alarm"];

async function company(key?: string): Promise<DatabaseSync> {
  if (key) process.env.SHOAL_PRIVATE_KEY_NAME = key; else delete process.env.SHOAL_PRIVATE_KEY_NAME;
  for await (const { id } of reef().namespaces()) await reef().namespace(id).deleteAll();
  const made = smallCompany();
  for (let i = 0; i < 400; i++) {
    const [a, b, c] = [words[i % 8]!, words[(i * 3 + 1) % 8]!, words[(i * i) % 7]!];
    const threadId = i % 4 === 3 ? null : `k${i - i % 4}`;
    const ts = `${2024 + i % 3}-${String(1 + i % 12).padStart(2, "0")}-${String(1 + i % 28).padStart(2, "0")}T10:00:00.000Z`;
    store.insertMessage(made, { id: `k${i}`, channelId: `c${1 + Math.floor(i / 4) % 4}`, authorId: `p${1 + i % 3}`, ts, text: `The ${a} and the ${b} were checked, then ${c} number ${i % 50}.`, threadId, isRoot: threadId === `k${i}`, replyCount: 0, kind: i % 9 === 0 ? "decision" : "message", topic: null, documentId: null });
  }
  await indexAll(made);
  return made;
}
before(async () => { if (!skip) { real = await startRealReef(); db = await company(); } });
after(async () => { delete process.env.SHOAL_PRIVATE_KEY_NAME; delete process.env.SHOAL_REEF_FEATURES; if (!skip) await real.stop(); });

const ask = (request: Partial<SearchRequest>, personId = "p3"): Promise<SearchResponse> =>
  searchTyped(db, viewerFor(db, personId), { query: "", scope: "messages", mode: "hybrid", sort: "relevance", ...request }, { facets: true, correct: true, wordsInstead: true, forPage: true });

async function asReleased<T>(run: () => Promise<T>): Promise<T> {
  process.env.SHOAL_REEF_FEATURES = "released";
  try { return await run(); } finally { delete process.env.SHOAL_REEF_FEATURES; }
}
const answerOf = ({ reef: _reef, tookMs: _tookMs, rerankMs: _rerankMs, hits, ...rest }: SearchResponse) =>
  ({ ...rest, hits: hits.map(hit => hit.score > 1e11 ? { ...hit, score: 0 } : hit) });

const requests: Partial<SearchRequest>[] = [
  ...["gauge", "coffee battery", "\"the gauge\"", "gauge -battery", "-battery", "the and", "gaugee", "+probe +river", "ga*", "zzz", ""].flatMap(query =>
    (["relevance", "newest"] as const).map(sort => ({ query, sort }))),
  { query: "gauge", sort: "oldest" }, { query: "gauge", sort: "newest", onePerThread: true }, { query: "gauge", onePerThread: true }, { sort: "oldest", onePerThread: true },
  { query: "gauge", channelIds: ["c1"] }, { query: "gauge battery", channelIds: ["c1"], kinds: ["decision"] }, { query: "gauge", authorIds: ["p1"], sort: "newest" },
  { query: "gauge", sort: "newest", from: "2025-01-01", to: "2025-12-31" }, { query: "gauge", mode: "text", limit: 5, offset: 5, sort: "newest" }, { query: "probe", sort: "decisions" },
  { query: "probe", scope: "documents" }, { query: "probe", scope: "documents", sort: "newest" }, { query: "river probes", scope: "threads" }, { query: "gauge", mode: "semantic" }, { query: "gauge", mode: "semantic", sort: "newest", kinds: ["decision"] },
];

test("a misspelled word is put right from every year when Reef finds similar words in its index", { skip }, async t => {
  forgetCapabilities();
  if (!(await capabilities()).patterns) return t.skip("This Reef reads every text for a pattern.");
  store.insertMessage(db, { id: "old1", channelId: "c1", authorId: "p2", ts: "2024-02-03T10:00:00.000Z", text: "The theodolite came back from repair.", threadId: null, isRoot: false, replyCount: 0, kind: "message", topic: null, documentId: null });
  await indexAll(db);
  const { correctedQuery, hits } = await ask({ query: "theodolyte" });
  assert.deepEqual([correctedQuery, hits.map(({ id }) => id)], ["theodolite", ["old1"]]);
  assert.equal((await asReleased(() => ask({ query: "theodolyte" }))).correctedQuery, null, "another Reef is asked about the newest year");
  const calls: ReefCall[] = (await ask({ query: "theodolyte" }, "p1")).reef.filter(({ description }) => description.includes("Fuzzy"));
  assert.ok(calls.length === 3 && calls.every(({ paths }) => !paths?.includes("scan")), JSON.stringify(calls));
});

for (const key of [undefined, "private-channels"]) test(`answers are the same as with the released way${key ? ", with encrypted private channels" : ""}`, { skip }, async t => {
  if (key) { db.close(); db = await company(key); }
  forgetCapabilities();
  if (!(await capabilities()).fromIndex) return t.skip("This Reef is the released one.");
  await postMessage(db, { channelId: "c1", authorId: "p2", text: "A gauge for the coffee probe.", threadId: null });
  await real.halt();
  await postMessage(db, { channelId: "c2", authorId: "p2", text: "Another gauge, and a battery.", threadId: null });
  await real.resume();
  db.prepare("UPDATE index_jobs SET next_attempt = ?").run(Date.now() + 3_600_000);
  for (const personId of ["p3", "p2"]) for (const request of requests) {
    const newer = await ask(request, personId);
    assert.deepEqual(answerOf(newer), answerOf(await asReleased(() => ask(request, personId))), `${personId} ${JSON.stringify(request)}`);
    if (newer.nextCursor) {
      const next = { ...request, cursor: newer.nextCursor };
      assert.deepEqual(answerOf(await ask(next, personId)), answerOf(await asReleased(() => ask(next, personId))), `${personId} page 2 of ${JSON.stringify(request)}`);
    }
  }
  for (const query of ["gauge", "\"checked, then\"", "gauge battery", undefined]) for (const by of ["channel", "month", "author", "kind"] as const) {
    const count = () => countMessages(db, viewerFor(db, "p3"), by, query?.startsWith("\"") ? { conditions: { phrases: ["checked, then"] } } : {}, query?.startsWith("\"") ? "" : query);
    assert.deepEqual((await count()).counts, (await asReleased(count)).counts, `${query} by ${by}`);
  }
});

test("Reef leaves out vectors that are too far away", { skip }, async t => {
  if (!(await capabilities()).maxDistance) return t.skip("This Reef has no limit.");
  const near = async (most?: number) => matchesOf(await scopedQuery([], viewerFor(db, "p3"), "shoal-messages-2025", [{ rank_by: ["text", "ANN", ["Embed", "gauge battery"]], limit: 50, include_attributes: false, ...most === undefined ? {} : { max_distance: most } } as Query]));
  const all = await near();
  const limit = all[10]!.score;
  const close = await near(limit);
  assert.ok(close.length > 0 && close.length < all.length);
  assert.deepEqual(close.map(({ id }) => id), all.filter(({ score }) => score <= limit).map(({ id }) => id));
});

const rowsOf = (calls: ReefCall[]) => calls.reduce((sum, { rows }) => sum + rows, 0);

test("a list by time loads its page and the counts, not every match", { skip }, async t => {
  if (!(await capabilities()).fromIndex) return t.skip("This Reef is the released one.");
  const request: Partial<SearchRequest> = { query: "gauge", sort: "newest", limit: 5 };
  const newer = await ask(request);
  const calls = newer.reef.map(({ description }) => description).join("\n");
  assert.doesNotMatch(calls, /BM25/);
  assert.match(calls, /order by ts desc, id asc/);
  assert.match(calls, /count by channel_id/);
  assert.ok(newer.reef.every(call => call.paths === undefined && call.exhaustiveSearchCount === null));
  const own = await ask(request, "p1");
  assert.ok(own.reef.every(call => call.paths?.length));
  assert.ok(rowsOf(newer.reef) > 0);
});

test("what Reef can do is asked once, and again after it went away", { skip }, async t => {
  if (!(await reefMetrics())?.includes("reef_query_plans_total")) {
    forgetCapabilities();
    assert.deepEqual(await capabilities(), { fromIndex: false, maxDistance: false, patterns: false });
    return t.skip("This Reef is the released one.");
  }
  forgetCapabilities();
  const { patterns, ...rest } = await capabilities();
  assert.deepEqual([rest, typeof patterns], [{ fromIndex: true, maxDistance: true }, "boolean"]);
  assert.equal(await capabilities(), await capabilities());
  await real.halt();
  assert.equal((await capabilities()).fromIndex, true, "remembered");
  await assert.rejects(ask({ query: "gauge" }));
  assert.equal((await capabilities()).fromIndex, false, "nobody answers");
  await real.resume();
  assert.equal((await capabilities()).fromIndex, true);
});
