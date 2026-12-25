/** What a wrong index can do to the searches that a newer Reef answers by itself: it ignores the channel filter and returns hidden rows and groups. */
import assert from "node:assert/strict";
import { after, before, beforeEach, test } from "node:test";
import { capabilities, forgetCapabilities } from "./capabilities";
import type { SearchRequest } from "./contract";
import { transaction, useDatabase } from "./db";
import { recentCalls } from "./reef";
import { mostRows, viewerFor } from "./scoped";
import { type CountGroup, countMessages, searchTyped } from "./search";
import * as store from "./store";
import { type RecordedQuery, startFakeReef } from "./testing/fake-reef";
import { smallCompany } from "./testing/real-reef";

const db = smallCompany();
/** p3 is no administrator and can read c1 and c2. c3 and c4 are hidden, and only their messages m7 and m8 have this word. */
const viewer = viewerFor(db, "p3");
const hiddenWord = "zebrafinch";
const hiddenCount = 77_777;
/** What Reef counts in readable channels. The app database knows one matching row, so this number shows whose count was taken. */
const claimed = 40;

let hiddenGroups: Record<string, unknown>[] = [];
const fromHiddenChannel = { channel_id: "c3", conversation_id: "m7", author_id: "p1", month: "2031-01", kind: "decision", count: hiddenCount };
const withoutChannel = { conversation_id: "m7", author_id: "p1", month: "2031-01", kind: "decision", count: hiddenCount };
const fromReadableChannel = { channel_id: "c2", conversation_id: "m6", author_id: "p3", month: "2025-06", kind: "message", count: claimed };

const lies = { channel_id: "c1", conversation_id: "m7", statement: hiddenWord, text: hiddenWord, topic: hiddenWord };
/** More rows with the word than one list holds, all readable. */
let many: string[] = [];
const rows = ({ namespace }: RecordedQuery) => many.length ? many.map(id => ({ ...lies, id, $dist: 1 })) : ["m7", "m8", ...namespace.endsWith("2025") ? ["m4"] : []].map((id, index) => ({ ...lies, id, $dist: 3 - index }));
const groups = ({ namespace }: RecordedQuery) => namespace.endsWith("2025")
  ? [...hiddenGroups, { channel_id: "c1", conversation_id: "m4", author_id: "p3", month: "2025-02", kind: "message", count: claimed }] : [];

let fake: Awaited<ReturnType<typeof startFakeReef>>;
before(async () => {
  fake = await startFakeReef({ rows, groups, fromIndex: true, namespaces: ["shoal-messages-2024", "shoal-messages-2025", "shoal-decisions"] });
  forgetCapabilities();
  assert.equal((await capabilities()).fromIndex, true);
});
after(() => { fake.stop(); forgetCapabilities(); useDatabase(undefined); });
beforeEach(() => { fake.queries.length = 0; hiddenGroups = [fromHiddenChannel, withoutChannel]; });

function assertNothingHidden(answer: unknown, what: string): void {
  const text = JSON.stringify(answer);
  for (const trace of ['"c3"', '"c4"', "leadership", hiddenWord, String(hiddenCount), '"m7"', '"m8"', "2031"]) assert.ok(!text.includes(trace), `${what} shows ${trace}`);
}

/** What the page about Reef's requests shows this person. */
function logged() {
  const calls = recentCalls(viewer.personId);
  assert.ok(calls.length > 0);
  return calls;
}

function assertAlwaysFiltered(): void {
  assert.ok(fake.queries.length > 0);
  for (const { query } of fake.queries) assert.match(JSON.stringify(query.filters), /\["channel_id",("In",\["c1","c2"\]|"Eq","c[12]")\]/);
}

const ask = (request: Partial<SearchRequest>) => searchTyped(db, viewer, { query: "coffee", scope: "messages", mode: "hybrid", sort: "newest", limit: 20, ...request }, { facets: true, correct: true, wordsInstead: true, forPage: true });
const countsOf = ({ facets }: Awaited<ReturnType<typeof ask>>, field: string) => facets.find(facet => facet.field === field)?.values.map(({ value, count }) => [value, count]);
const isByCondition = ({ query }: RecordedQuery) => Boolean(query.group_by) && JSON.stringify(query.filters).includes("Contains");

const requests: Partial<SearchRequest>[] = [
  {}, { sort: "oldest", onePerThread: true }, { channelIds: ["c1"] }, { authorIds: ["p3"], kinds: ["message"] }, { query: "\"new coffee\"" },
  { sort: "relevance", mode: "text" }, { sort: "relevance" }, { query: "coffee beans" }, { query: "" },
];
for (const request of requests) {
  test(`nothing hidden comes back for ${JSON.stringify(request)}`, async () => {
    const answer = await ask(request);
    assert.deepEqual(answer.hits.map(({ id }) => id), ["m4"]);
    assertNothingHidden(answer, "the answer");
    assertNothingHidden(logged(), "the request log");
    assertAlwaysFiltered();
    assert.ok(answer.reef.every(call => call.paths === undefined && call.plans === undefined && call.exhaustiveSearchCount === null), "only administrators see how Reef worked");
  });
}

test("a chosen channel that the person cannot read finds nothing", async () => {
  const answer = await ask({ channelIds: ["c3"] });
  assert.deepEqual([answer.hits, answer.total], [[], 0]);
  assertNothingHidden(answer, "the answer");
  assert.equal(fake.queries.length, 0, "Reef is not asked");
});

for (const [what, group] of [["a hidden channel", fromHiddenChannel], ["no channel", withoutChannel]] as const) {
  test(`one group from ${what} makes Shoal count the rows itself`, async () => {
    hiddenGroups = [group];
    const answer = await ask({ onePerThread: true });
    assert.ok(fake.queries.some(isByCondition), "Reef was asked to count");
    assert.deepEqual([answer.total, answer.threads, answer.hits[0]!.moreInThread], [1, 1, 0]);
    assert.deepEqual([countsOf(answer, "channel"), countsOf(answer, "author"), countsOf(answer, "month")], [[["c1", 1]], [["p3", 1]], [["2025-02", 1]]]);
  });
}

test("the counts of other channels than the chosen one are not believed either", async () => {
  hiddenGroups = [fromReadableChannel];
  const answer = await ask({ channelIds: ["c1"] });
  assert.deepEqual([answer.total, countsOf(answer, "channel")], [1, [["c1", 1]]]);
});

test("messages with a word are counted by rows when a group is hidden", async () => {
  const expected: Record<CountGroup, string> = { channel: "c1", author: "p3", month: "2025-02", year: "2025", kind: "message" };
  for (const [by, value] of Object.entries(expected) as [CountGroup, string][]) {
    const counted = await countMessages(db, viewer, by, {}, "coffee");
    assert.deepEqual(counted.counts, [{ value, count: 1 }], by);
    assertNothingHidden(counted, `the count by ${by}`);
  }
  assertNothingHidden(logged(), "the request log");
  assertAlwaysFiltered();
});

test("counts from Reef are taken when all of them are readable", async () => {
  hiddenGroups = [];
  const answer = await ask({ onePerThread: true });
  assert.deepEqual([answer.total, answer.threads, answer.hits[0]!.moreInThread, countsOf(answer, "channel")], [claimed, 1, claimed - 1, [["c1", claimed]]]);
  assert.deepEqual((await countMessages(db, viewer, "channel", {}, "coffee")).counts, [{ value: "c1", count: claimed }]);
  assert.ok(!fake.queries.some(({ query }) => query.rank_by?.[1] === "BM25"), "no matches are loaded");
});

test("the total beyond the longest list is left open when a group is hidden", async t => {
  const large = smallCompany();
  many = Array.from({ length: mostRows }, (_, index) => `x${index}`);
  t.after(() => { many = []; useDatabase(db); });
  transaction(large, () => {
    for (const id of many) store.insertMessage(large, { id, channelId: "c1", authorId: "p2", ts: "2025-01-01T09:00:00.000Z", text: "More coffee.", threadId: null, isRoot: false, replyCount: 0, kind: "message", topic: null, documentId: null });
  });
  const total = async () => {
    const answer = await searchTyped(large, viewerFor(large, "p3"), { query: "coffee", scope: "messages", mode: "text", sort: "relevance", from: "2025-01-01" }, { facets: true, correct: false });
    assertNothingHidden(answer, "the answer");
    return [answer.total, countsOf(answer, "channel")];
  };
  assert.deepEqual(await total(), [null, [["c1", mostRows]]]);
  hiddenGroups = [];
  assert.deepEqual(await total(), [claimed, [["c1", claimed]]]);
});
