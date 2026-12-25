/** Search features whose results depend on how Reef splits, compares and marks texts, against a real one. */
import assert from "node:assert/strict";
import type { DatabaseSync } from "node:sqlite";
import { after, before, test } from "node:test";
import { capabilities } from "./capabilities";
import { changeChannel } from "./channels";
import type { SearchRequest, SearchResponse } from "./contract";
import { runAgent } from "./agent";
import { Evidence } from "./agent/evidence";
import { type AgentContext, runTool } from "./agent/tools";
import { dropIndex } from "./indexer";
import { postMessage, removeMessage } from "./post";
import { drainQueue } from "./queue";
import { exportSearch } from "./search-export";
import { reef } from "./reef";
import { idsAtOnce, viewerFor } from "./scoped";
import { countMessages, searchTyped } from "./search";
import * as store from "./store";
import { indexAll, smallCompany, startRealReef, withoutReef } from "./testing/real-reef";

const skip = withoutReef;
let real: Awaited<ReturnType<typeof startRealReef>>;
let db: DatabaseSync;

const texts: [id: string, channelId: string, ts: string, text: string, threadId?: string][] = [
  ["x1", "c1", "2025-05-01", "Ticket ABC-1234 is about the alert page of the river gauge."],
  ["x2", "c1", "2025-05-02", "Ticket ABC-12345 is a different one, the page has no alert."],
  ["x3", "c2", "2025-05-03", "The log says ERR_CONN_RESET, see deploy-eu.yaml and Report.pdf for more."],
  ["x4", "c2", "2024-05-04", "I put the new numbers into report.pdf yesterday."],
  ["x5", "c2", "2025-05-05", "我们讨论压力传感器的校准。"],
  ["x6", "c1", "2025-05-06", "All barometers were calibrated, the résumé is in the folder."],
  ["x7", "c3", "2025-05-07", "Private: ticket ABC-1234 mentions the zebrafinch alert page and report.pdf."],
  ["x8", "c1", "2025-05-08", "Is the turbine quiet?", "x8"],
  ["x9", "c1", "2025-05-09", "The turbine is quiet at night.", "x8"],
  ["x10", "c1", "2025-05-10", "The turbine turbine turbine is loud by day.", "x8"],
  ["x11", "c2", "2024-05-11", "A turbine blade broke."],
];

async function company(key?: string): Promise<DatabaseSync> {
  if (key) process.env.SHOAL_PRIVATE_KEY_NAME = key; else delete process.env.SHOAL_PRIVATE_KEY_NAME;
  for await (const { id } of reef().namespaces()) await reef().namespace(id).deleteAll();
  const made = smallCompany();
  for (const [id, channelId, ts, text, threadId = null] of texts) {
    store.insertMessage(made, { id, channelId, authorId: "p2", ts: `${ts}T09:00:00.000Z`, text, threadId, isRoot: id === threadId, replyCount: 0, kind: id === "x11" ? "decision" : "message", topic: null, documentId: id === "x4" ? "d1" : null });
  }
  await indexAll(made);
  return made;
}
before(async () => { if (!skip) { real = await startRealReef(); db = await company(); } });
after(async () => { delete process.env.SHOAL_PRIVATE_KEY_NAME; if (!skip) await real.stop(); });

const ask = (query: string, change: Partial<SearchRequest> = {}, personId = "p3"): Promise<SearchResponse> =>
  searchTyped(db, viewerFor(db, personId), { query, scope: "messages", mode: "hybrid", sort: "relevance", ...change }, { facets: true, correct: true, wordsInstead: true, forPage: true });
/** Words and ids that many rows have make the released Reef read a whole namespace, which takes seconds for the long texts of documents. */
test("no search makes Reef read all documents, and no list of ids is longer than Reef looks up", { skip }, async () => {
  const { fromIndex } = await capabilities();
  for (const query of ["report", "report gauge numbers"]) {
    const { reef: calls } = await ask(query, { scope: "documents" });
    if (fromIndex) {
      assert.ok(calls.some(({ description }) => /^BM25/.test(description)));
      assert.ok(!calls.some(({ description }) => /in each of/.test(description)), "one request for all channels");
      continue;
    }
    const byWords = calls.filter(({ description }) => /^BM25\(\w+\) in each/.test(description));
    assert.ok(byWords.length, "one channel at a time");
    assert.ok(!calls.some(({ description }) => /^BM25/.test(description) && !/in each of|fused by Reef/.test(description)));
  }
  const large = smallCompany();
  for (let i = 0; i < 1_200; i++) store.insertMessage(large, { id: `n${i}`, channelId: "c1", authorId: "p2", ts: "2025-06-01T09:00:00.000Z", text: "Another note.", threadId: null, isRoot: false, replyCount: 0, kind: "message", topic: null, documentId: null });
  const viewer = viewerFor(large, "p3");
  const { rows } = store.textStatistics(large, "messages", "shoal-messages-2025", viewer.channelIds);
  assert.ok(rows >= 1_200);
  assert.equal(await idsAtOnce(viewer, "shoal-messages-2025", 1_000), fromIndex ? 1_000 : Math.floor(rows / 4));
  assert.equal(await idsAtOnce(viewer, "shoal-messages-2025", 50), 50);
  assert.equal(await idsAtOnce(viewer, "shoal-messages-2024", 1_000), fromIndex ? 1_000 : 100, "a small namespace is read quickly");
  large.close();
});

const ids = ({ hits }: SearchResponse) => hits.map(({ id }) => id).sort();

test("ticket numbers, file names and error codes are found exactly", { skip }, async () => {
  assert.deepEqual(ids(await ask("abc-1234")), ["x1"]);
  assert.deepEqual(ids(await ask("ABC-1234")), ["x1"]);
  assert.deepEqual(ids(await ask("report.pdf")), ["x3", "x4"]);
  assert.deepEqual(ids(await ask("ERR_CONN_RESET")), ["x3"]);
  assert.deepEqual(ids(await ask("deploy-*.yaml")), ["x3"]);
  assert.match((await ask("ABC-1234")).hits[0]!.snippet, /<mark>ABC-1234<\/mark>/);
  // A member of the private channel finds that message too.
  assert.deepEqual(ids(await ask("ABC-1234", {}, "p2")), ["x1", "x7"]);
});

test("numbers are found as they were written, with their signs and with others beside them", { skip }, async () => {
  const written: [text: string, ...queries: string[]][] = [
    ["The crane cost 73,450 in the end.", "73,450", "\"73,450\"", "crane 73,450", "what cost 73,450?"],
    ["The seal gives way at 6.75 bar.", "6.75", "\"6.75 bar\"", "+6.75"],
    ["About 41.5% of the kites came back.", "41.5%", "\"41.5%\""],
    ["The deposit is €2,380.50 per booth.", "€2,380.50", "2,380.50", "\"€2,380.50\""],
    ["The fair opens on 2027-09-14 at noon.", "2027-09-14", "\"2027-09-14\""],
    ["Please install build v3.14.2 tonight.", "v3.14.2", "\"v3.14.2\""],
    ["The pallet has the label QX/2291/7.", "QX/2291/7", "\"QX/2291/7\""],
    ["Our plot is 118 metres, or 73 450 in the old unit.", "\"73 450\""],
  ];
  const posted: string[] = [];
  for (const [text] of written) posted.push((await postMessage(db, { channelId: "c1", authorId: "p2", text, threadId: null })).message.id);
  for (const [index, [text, ...queries]] of written.entries()) for (const query of queries) for (const mode of ["hybrid", "text"] as const) {
    const { hits, fit } = await ask(query, { mode });
    assert.equal(hits[0]?.id, posted[index], `${query} (${mode}) finds "${text}"`);
    assert.notEqual(fit, "weak", query);
    if (query.startsWith("\"")) assert.equal(hits.length, 1, query);
  }
  for (const id of posted) await removeMessage(db, "p2", id);
  await drainQueue(db, 10_000);
});

test("the scripted agent searches again with a name from the first result, and says so when nothing supports an answer", { skip }, async () => {
  const posted: string[] = [];
  for (const text of ["The greenhouse sprinkler stopped because its Corvane nozzle cracked.", "All Corvane parts are supplied by Tolland Metals.", "Is the greenhouse open?"]) {
    posted.push((await postMessage(db, { channelId: "c1", authorId: "p2", text, threadId: null })).message.id);
  }
  const answerTo = (question: string) => runAgent(db, { question, viewerId: "p3" }, { mode: "demo" });
  const both = await answerTo("Who supplies the nozzle that cracked in the greenhouse sprinkler?");
  assert.match(both.answer, /Corvane nozzle cracked.*Tolland Metals/s);
  assert.deepEqual(both.citations.map(({ id }) => id), posted.slice(0, 2));
  const none = await answerTo("Which tailor hemmed the curtains in the greenhouse?");
  assert.match(none.answer, /^I could not find/);
  assert.deepEqual(none.citations, []);
  for (const id of posted) await removeMessage(db, "p2", id);
  await drainQueue(db, 10_000);
});

test("phrases, prefixes, required words and either word", { skip }, async () => {
  assert.deepEqual(ids(await ask("\"alert page\"")), ["x1"]);
  assert.deepEqual(ids(await ask("barom*")), ["x6"]);
  assert.deepEqual(ids(await ask("+alert +page")), ["x1", "x2"]);
  assert.deepEqual(ids(await ask("barometers|gauge")), ["x1", "x6"]);
  assert.deepEqual(ids(await ask("report.pdf has:document")), ["x4"]);
  assert.deepEqual(ids(await ask("turbine before:2025")), ["x11"]);
  assert.deepEqual(ids(await ask("turbine after:2024 in:general")), ["x10", "x8", "x9"]);
});

test("a minus leaves texts out, with or without other words, in every mode and count", { skip }, async () => {
  for (const mode of ["hybrid", "text", "semantic"] as const) {
    const ids = async (query: string) => (await ask(query, { mode })).hits.map(({ id }) => id).sort();
    assert.deepEqual(await ids("turbine"), ["x10", "x11", "x8", "x9"], mode);
    // In any form, like in a search for the word.
    assert.deepEqual(await ids("turbine -quiet"), ["x10", "x11"], mode);
    assert.deepEqual(await ids("turbine -blades"), ["x10", "x8", "x9"], mode);
    assert.deepEqual(await ids("turbine -\"quiet at night\""), ["x10", "x11", "x8"], mode);
    assert.deepEqual(await ids("turbine -is"), ["x11"], mode);
    assert.deepEqual(await ids("alert page -ABC-1234"), ["x2"], mode);
    assert.deepEqual(await ids("+turbine -quiet"), ["x10", "x11"], mode);
  }
  const all = await ask("", { limit: 100 });
  const without = await ask("-turbine", { limit: 100 });
  assert.equal(without.total, all.total! - 4);
  assert.ok(without.hits.every(({ id }) => !["x8", "x9", "x10", "x11"].includes(id)));
  const times = without.hits.map(({ ts }) => ts);
  assert.deepEqual(times, [...times].sort().reverse(), "without words the newest come first");
  assert.deepEqual(without.understood!.map(({ kind, text }) => [kind, text]), [["without", "without turbine"]]);
  assert.equal(without.facets.find(({ values }) => values.length)!.values.reduce((sum, { count }) => sum + count, 0), without.total);
  assert.match((await ask("turbine -in:support")).notices!.join(), /-in:support.* was left out/);
});

test("without distances the words say whether a result is only the nearest", { skip }, async () => {
  const weak = await ask("wedding speech for the turbine", { nearest: true });
  assert.equal(weak.fit, "weak");
  assert.deepEqual([weak.hits.length, weak.total, weak.withheld], [4, 4, undefined], "all of them on request");
  assert.deepEqual(weak.notices, ["Nothing here matches “wedding” or “speech” from this search. These results only share “turbine” with it, so they are probably about something else."]);
  assert.ok(weak.hits.every(hit => hit.weak), "each of them is marked");
  // Half of the words, and nobody ever used the other one.
  assert.equal((await ask("turbine yacht")).fit, "weak");
  // Both words are used, only not together.
  assert.equal((await ask("turbine calibrated")).fit, null);
  for (const query of ["turbine", "quiet turbine", "+turbine yacht horoscope", ""]) assert.deepEqual([(await ask(query)).fit, (await ask(query)).notices], [null, []], query);
});

test("a search for what never happened finds nothing, and the nearest results only on request", { skip }, async () => {
  for (const mode of ["text", "hybrid", "semantic"] as const) for (const sort of ["relevance", "newest", "recent"] as const) {
    const { hits, total, facets, fit, withheld, nextCursor, notices } = await ask("wedding speech for the turbine", { mode, sort, onePerThread: true });
    assert.deepEqual({ hits, total, facets, fit, withheld, nextCursor }, { hits: [], total: 0, facets: [], fit: "weak", withheld: true, nextCursor: null }, `${mode} by ${sort}`);
    assert.deepEqual(notices, ["Nothing that comes near this search has “wedding” or “speech”. The nearest results only share “turbine” with it."]);
  }
  assert.equal((await exportSearch(db, "p3", { query: "wedding speech for the turbine", scope: "messages", mode: "hybrid", sort: "relevance" })).rows.length, 0);
  // Short, vague and exact searches, and languages that Shoal cannot split into words.
  for (const query of ["turbine", "quiet turbine", "blade that broke", "loud turbine by day", "turbine calibrated", "+turbine yacht horoscope", "\"alert page\" horoscope", "压力传感器", "压力传感器 校准"]) {
    const { hits, withheld } = await ask(query);
    assert.ok(hits.length && !withheld, query);
  }
});

test("finding nothing says nothing about private texts that have all the words", { skip }, async () => {
  const answers = async () => {
    const all = [];
    for (const query of ["wedding speech for the turbine", "turbine yachtsman", "turbine yachtsmn"]) for (const nearest of [undefined, true] as const) {
      const { tookMs: _, reef: calls, ...rest } = await ask(query, { nearest });
      all.push({ ...rest, calls: calls.map(({ namespace, description, rows }) => ({ namespace, description, rows })) });
    }
    return all;
  };
  const before = await answers();
  const ids: string[] = [];
  for (const text of ["wedding speech for the turbine", "the turbine yachtsman"]) ids.push((await postMessage(db, { channelId: "c3", authorId: "p1", text, threadId: null })).message.id);
  await drainQueue(db, 10_000);
  assert.deepEqual(await answers(), before);
  assert.ok((await ask("turbine yachtsman", {}, "p1")).hits.length > 0, "members find them");
  for (const id of ids) await removeMessage(db, "p1", id);
  await drainQueue(db, 10_000);
});

test("a misspelled word is put right before a search says that it found nothing", { skip }, async () => {
  const { hits, correctedQuery, withheld } = await ask("turbine barometrs");
  assert.deepEqual([hits.map(({ id }) => id).sort(), correctedQuery, withheld], [["x10", "x11", "x6", "x8", "x9"], "turbine barometers", undefined]);
  // Nobody wrote anything like "yachtsman", so there is nothing to put right.
  assert.deepEqual([(await ask("turbine yachtsman")).correctedQuery, (await ask("turbine yachtsman")).withheld], [null, true]);
});

test("Reef marks words, prefixes, near misses and Chinese text", { skip }, async () => {
  const marked = async (query: string) => { const { hits, highlightedBy } = await ask(query); assert.equal(highlightedBy, "reef", query); return hits[0]!.snippet; };
  assert.match(await marked("barom*"), /All <mark>barometers<\/mark> were/);
  assert.match(await marked("\"alert page\""), /the <mark>alert<\/mark> <mark>page<\/mark> of/);
  assert.match(await marked("压力传感器"), /<mark>压力传感器<\/mark>的校准/);
  // The words before it find the text, and the misspelled one is marked where it is meant.
  assert.match(await marked("folder calibrated barometrs"), /<mark>barometers<\/mark>/);
});

test("one result per thread, and the rest of the thread on request", { skip }, async () => {
  for (const mode of ["hybrid", "text", "semantic"] as const) {
    const { hits, threads } = await ask("turbine", { mode, onePerThread: true });
    assert.deepEqual(hits.map(({ threadId, moreInThread }) => [threadId, moreInThread]).sort(), [[null, 0], ["x8", 2]].sort(), mode);
    if (mode !== "semantic") assert.equal(threads, 2);
  }
  assert.deepEqual(ids(await ask("turbine", { threadId: "x8" })), ["x10", "x8", "x9"]);
  const newest = await ask("", { onePerThread: true, limit: 100 });
  assert.equal(new Set(newest.hits.map(({ threadId, id }) => threadId ?? id)).size, newest.hits.length);
  assert.equal(newest.threads, newest.hits.length);
  assert.equal(newest.hits.reduce((sum, hit) => sum + 1 + hit.moreInThread!, 0), newest.total);
});

test("Reef's sum is the sum that the page explains", { skip }, async () => {
  for (const sort of ["recent", "decisions"] as const) for (const query of ["turbine", ...(sort === "decisions" ? [""] : [])]) {
    const { hits } = await ask(query, { sort });
    assert.ok(hits.length > 0);
    for (const { score, why } of hits) assert.ok(Math.abs(score - why!.points.reduce((sum, { points }) => sum + points, 0)) < 0.3, `${sort} "${query}": ${score} is not ${JSON.stringify(why!.points)}`);
  }
  assert.equal((await ask("turbine", { sort: "decisions" })).hits[0]!.id, "x11");
});

test("reranking puts the text with more of the words first", { skip }, async () => {
  const { hits, rerankMs } = await ask("turbine quiet night", { rerank: true });
  assert.equal(hits[0]!.id, "x9");
  assert.ok(hits[0]!.why!.reranked!.score > hits.at(-1)!.why!.reranked!.score);
  assert.ok(rerankMs! > 0);
});

test("pages by time hold every message once, and an export the same", { skip }, async () => {
  for (const sort of ["newest", "oldest"] as const) {
    const seen: string[] = [];
    let cursor: string | undefined;
    do {
      const page = await ask("", { sort, limit: 3, cursor, facets: false });
      seen.push(...page.hits.map(({ id }) => id));
      cursor = page.nextCursor ?? undefined;
    } while (cursor);
    const wanted = (db.prepare("SELECT id FROM messages WHERE channel_id IN ('c1', 'c2') ORDER BY ts").all() as { id: string }[]).map(({ id }) => id);
    assert.deepEqual(seen, sort === "oldest" ? wanted : wanted.reverse());
    const { rows, truncated } = await exportSearch(db, "p3", { query: "", scope: "messages", mode: "hybrid", sort }, { page: 4 });
    assert.deepEqual([rows.map(({ id }) => id), truncated], [seen, false]);
  }
  assert.equal((await exportSearch(db, "p3", { query: "", scope: "messages", mode: "hybrid", sort: "newest" }, { page: 4, most: 6 })).truncated, true);
});

test("counts per month from Reef are the counts of the readable messages", { skip }, async () => {
  const { facets } = await ask("");
  const wanted = db.prepare("SELECT substr(ts, 1, 7) AS value, COUNT(*) AS count FROM messages WHERE channel_id IN ('c1', 'c2') GROUP BY 1 ORDER BY 1").all().map(row => ({ ...row }));
  assert.deepEqual(facets.find(({ field }) => field === "month")!.values.map(({ value, count }) => ({ value, count })), wanted);
  assert.deepEqual((await countMessages(db, viewerFor(db, "p3"), "month", { conditions: { phrases: ["alert page"] } })).counts, [{ value: "2025-05", count: 1 }]);
});

test("the agent's tools find exact text, group by thread and count", { skip }, async () => {
  const context: AgentContext = { db, viewer: viewerFor(db, "p3"), evidence: new Evidence(), steps: [] };
  const idsFrom = async (input: object) => (await runTool(context, "search_messages", input as never)).map(({ id }) => id).sort();
  assert.deepEqual(await idsFrom({ exact: ["ABC-1234"] }), ["x1"]);
  assert.deepEqual(await idsFrom({ exact: ["alert page"] }), ["x1"]);
  assert.deepEqual(await idsFrom({ allWords: ["alert", "page"] }), ["x1", "x2"]);
  assert.deepEqual(await idsFrom({ query: "numbers", hasDocument: true }), ["x4"]);
  const grouped = await runTool(context, "search_messages", { query: "turbine", onePerThread: true });
  assert.deepEqual(grouped.map(({ moreInThread }) => moreInThread ?? 0).sort(), [0, 2]);
  assert.equal((await runTool(context, "count_messages", { groupBy: "channel", exact: ["alert page"] })).total, 1);
  assert.equal((await runTool(context, "count_messages", { groupBy: "channel", allWords: ["alert", "page"] })).total, 2);
});

test("the scripted agent answers about ticket numbers and quotations", { skip }, async () => {
  const answer = async (question: string) => (await runAgent(db, { question, viewerId: "p3" }, { mode: "demo" })).answer;
  assert.match(await answer("What do we know about ABC-1234?"), /contain ABC-1234:\n- Orla Quillon, 2025-05-01: Ticket ABC-1234/);
  assert.match(await answer("How many messages say \"alert page\"?"), /^1 messages with "alert page"/);
});

test("a year whose only channel is archived does not stop the search after a rebuild", { skip }, async () => {
  const open = db;
  db = await company();
  try {
    db.prepare("INSERT INTO channels (id, name, kind, topic) VALUES ('c6', 'old-project', 'public', '')").run();
    // Nothing is from 2022 and 2023.
    store.insertMessage(db, { id: "x20", channelId: "c6", authorId: "p2", ts: "2021-06-01T09:00:00.000Z", text: "The turbine of the old project.", threadId: null, isRoot: false, replyCount: 0, kind: "message", topic: null, documentId: null });
    const rebuild = async () => { await dropIndex(db); await indexAll(db); };
    await rebuild();
    assert.ok(ids(await ask("turbine")).includes("x20"));
    await changeChannel(db, "p1", "c6", { archived: true });
    assert.equal(await drainQueue(db, 10_000), 0);
    await rebuild();
    for (const [query, change] of [["turbine", {}], ["turbine", { sort: "decisions" }], ["", { sort: "newest" }], ["", { sort: "oldest" }], ["", { sort: "decisions" }]] satisfies [string, Partial<SearchRequest>][]) {
      const found = ids(await ask(query, change));
      assert.ok(found.length > 0 && !found.includes("x20"), JSON.stringify([query, change]));
    }
    assert.ok((await exportSearch(db, "p3", { query: "turbine", scope: "messages", mode: "hybrid", sort: "relevance" })).rows.length > 0);
    assert.deepEqual((await countMessages(db, viewerFor(db, "p3"), "year", {})).counts.map(({ value }) => value), ["2024", "2025"]);
    // Search asks for the year again as soon as the channel is back, also before its rows are.
    await changeChannel(db, "p1", "c6", { archived: false });
    await ask("turbine");
    assert.equal(await drainQueue(db, 10_000), 0);
    assert.ok(ids(await ask("turbine")).includes("x20"));
  } finally { db = open; }
});

test("everything works when private channels are in an encrypted namespace", { skip }, async () => {
  const open = db;
  db = await company("private-channels");
  try {
    assert.deepEqual(ids(await ask("ABC-1234", {}, "p2")), ["x1", "x7"]);
    assert.deepEqual(ids(await ask("ABC-1234")), ["x1"]);
    for (const change of [{}, { onePerThread: true }, { sort: "decisions" }, { rerank: true }, { sort: "newest" }] satisfies Partial<SearchRequest>[]) {
      const answer = await ask("report.pdf", change, "p2");
      assert.deepEqual([ids(answer), answer.highlightedBy], [["x3", "x4", "x7"], "reef"], JSON.stringify(change));
      assert.ok(!JSON.stringify(await ask("report.pdf", change)).includes("zebrafinch"));
    }
    const { rows } = await exportSearch(db, "p3", { query: "zebrafinch", scope: "messages", mode: "hybrid", sort: "relevance" });
    assert.deepEqual(rows, []);
  } finally { db = open; }
});
