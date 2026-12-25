/** What search still shows while Reef has not heard of a change yet, and whether encryption changes the order. Against a real Reef. */
import assert from "node:assert/strict";
import type { DatabaseSync } from "node:sqlite";
import { after, before, test } from "node:test";
import { Evidence } from "./agent/evidence";
import { runAgent } from "./agent";
import { type AgentContext, runTool, ToolInputError } from "./agent/tools";
import { applyRemoval, changeChannel } from "./channels";
import type { SearchRequest, SearchResponse } from "./contract";
import { editMessage, markThread, moveThreadTo, pinMessage, postMessage, removeMessage } from "./post";
import { drainQueue, exclusively } from "./queue";
import { reef } from "./reef";
import { viewerFor } from "./scoped";
import { countMessages, search, searchTyped } from "./search";
import { exportSearch } from "./search-export";
import * as store from "./store";
import { indexAll, smallCompany, startRealReef, withoutReef } from "./testing/real-reef";

const skip = withoutReef;
let real: Awaited<ReturnType<typeof startRealReef>>;
before(async () => { if (!skip) real = await startRealReef(); });
after(async () => { delete process.env.SHOAL_PRIVATE_KEY_NAME; if (!skip) await real.stop(); });

const lanes = ["shoal-messages-2024", "shoal-messages-2025", `shoal-messages-${new Date().getUTCFullYear()}`, "shoal-threads", "shoal-decisions", "shoal-documents"];

async function company(key?: string, fill?: (db: DatabaseSync) => void): Promise<DatabaseSync> {
  if (key) process.env.SHOAL_PRIVATE_KEY_NAME = key; else delete process.env.SHOAL_PRIVATE_KEY_NAME;
  for await (const { id } of reef().namespaces()) await reef().namespace(id).deleteAll();
  const db = smallCompany();
  fill?.(db);
  await indexAll(db);
  return db;
}

/** Runs a change while no write reaches Reef, then `check` while they wait, and again after all of them were sent. */
async function whileWaiting(db: DatabaseSync, change: () => Promise<unknown>, check: () => Promise<void>): Promise<void> {
  let release = () => {};
  const held = new Promise<void>(resolve => { release = resolve; });
  for (const lane of lanes) void exclusively(db, lane, () => held);
  try {
    await change();
    assert.ok((db.prepare("SELECT COUNT(*) AS n FROM index_jobs").get() as { n: number }).n > 0, "the index has not heard of it");
    await check();
  } finally { release(); }
  assert.equal(await drainQueue(db, 10_000), 0);
  await check();
}

const everything = { facets: true, correct: true, wordsInstead: true, forPage: true };
const ask = (db: DatabaseSync, person: string, query: string, change: Partial<SearchRequest> = {}): Promise<SearchResponse> =>
  searchTyped(db, viewerFor(db, person), { query, scope: "messages", mode: "hybrid", sort: "relevance", ...change }, everything);

/** Every way to see messages, each with the ids it shows and the number it counts. */
async function seen(db: DatabaseSync, person: string, query: string): Promise<Record<string, { ids: string[]; total: number }>> {
  const found: Record<string, { ids: string[]; total: number }> = {};
  for (const text of [query, ""]) for (const change of [{}, { mode: "text" }, { mode: "semantic" }, { sort: "newest" }, { sort: "decisions" }, { onePerThread: true }] satisfies Partial<SearchRequest>[]) {
    const { hits, total, facets } = await ask(db, person, text, { limit: 100, ...change });
    const ids = hits.map(({ id }) => id).sort();
    const counted = facets.map(({ values }) => values.reduce((sum, { count }) => sum + count, 0));
    // A search by meaning has no total.
    assert.ok(counted.every(count => count === (total ?? counted[0])), `${text} ${JSON.stringify(change)}: ${counted} and ${total}`);
    found[`"${text}" ${JSON.stringify(change)}`] = { ids, total: total ?? counted[0]! };
  }
  const { rows } = await exportSearch(db, person, { query, scope: "messages", mode: "hybrid", sort: "relevance" });
  found.export = { ids: rows.map(({ id }) => id).sort(), total: rows.length };
  for (const by of ["channel", "author", "month"] as const) found[`count by ${by}`] = { ids: [], total: (await countMessages(db, viewerFor(db, person), by, {})).counts.reduce((sum, { count }) => sum + count, 0) };
  return found;
}

/** The messages that this person may find, from the app database alone. */
const findable = (db: DatabaseSync, person: string, gone: string[]) =>
  (db.prepare("SELECT m.id, m.channel_id AS channelId FROM messages m JOIN channels c ON c.id = m.channel_id WHERE m.removed_ts IS NULL AND c.archived_ts IS NULL").all() as { id: string; channelId: string }[])
    .filter(({ id, channelId }) => store.canRead(db, person, channelId) && !gone.includes(id)).map(({ id }) => id).sort();

async function assertGone(db: DatabaseSync, person: string, query: string, gone: string[]): Promise<void> {
  const wanted = findable(db, person, []);
  assert.ok(gone.every(id => !wanted.includes(id)));
  for (const [way, { ids, total }] of Object.entries(await seen(db, person, query))) {
    assert.deepEqual(ids.filter(id => gone.includes(id)), [], way);
    if (way.startsWith("\"\"") && !way.includes("onePerThread")) assert.deepEqual([ids, total], [wanted, wanted.length], way);
    if (way.startsWith("count")) assert.equal(total, wanted.length, way);
  }
}

/** Every way to search and to count gives exactly what the app database has for this person, whether or not Reef heard of the last change. */
async function assertLikeTheApp(db: DatabaseSync, person: string, word: string): Promise<void> {
  const all = findable(db, person, []);
  const matching = all.filter(id => new RegExp(`\\b${word}`, "i").test(store.message(db, id)!.text));
  const threads = (ids: string[]) => new Set(ids.map(id => store.message(db, id)!.threadId ?? id)).size;
  for (const [way, { ids, total }] of Object.entries(await seen(db, person, word))) {
    if (way.startsWith("count")) assert.equal(total, all.length, `${person} ${way}`);
    else {
      const wanted = way.startsWith("\"\"") ? all : matching;
      if (way.includes("onePerThread")) assert.deepEqual([ids.length, total], [threads(wanted), wanted.length], `${person} ${word} ${way}`);
      else assert.deepEqual([ids, total], [wanted, wanted.length], `${person} ${word} ${way}`);
    }
  }
}

const keys = [undefined, "private-channels"];
const people = ["p1", "p2", "p3"];

test("a new message is found, counted and marked before Reef has it", { skip }, async () => {
  for (const key of keys) {
    const db = await company(key);
    let id = "";
    await whileWaiting(db, async () => { id = (await postMessage(db, { channelId: "c2", authorId: "p3", text: "The customer wants 4,750 zebrafinch stickers.", threadId: null })).message.id; }, async () => {
      for (const person of people) for (const word of ["zebrafinch", "customer"]) await assertLikeTheApp(db, person, word);
      const found = await ask(db, "p3", "zebrafinch stickers for the customer");
      assert.equal(found.hits[0]!.id, id, "it has more of the words than the others");
      assert.match(found.hits[0]!.snippet, /<mark>customer<\/mark>.*<mark>stickers<\/mark>/);
      for (const text of ["\"4,750\"", "4,750", "\"zebrafinch stickers\"", "stick*", "+zebrafinch +stickers", "stickers|labels", "sti*ers", "stickers from:p3 in:support", "stickers -budget"]) assert.deepEqual((await ask(db, "p3", text)).hits.map(hit => hit.id), [id], text);
      for (const text of ["\"750\"", "\"stickers zebrafinch\"", "stickers -customer", "stickers in:general", "stickers before:2025"]) assert.deepEqual((await ask(db, "p3", text)).hits, [], text);
    });
    await whileWaiting(db, () => postMessage(db, { channelId: "c3", authorId: "p1", text: "Zebrafinch again, only for us.", threadId: null }), async () => { for (const person of people) await assertLikeTheApp(db, person, "zebrafinch"); });
    await whileWaiting(db, () => postMessage(db, { channelId: "c1", authorId: "p3", text: "The river rose, so we measure again.", threadId: "m1" }), async () => { for (const person of people) await assertLikeTheApp(db, person, "river"); });
  }
});

test("an edited message is found by its new words only", { skip }, async () => {
  for (const key of keys) {
    const db = await company(key);
    await whileWaiting(db, () => editMessage(db, "p2", "m5", { text: "A customer reports that the turnstile fails.", version: 1 }), async () => {
      for (const person of people) for (const word of ["photo", "turnstile", "customer"]) await assertLikeTheApp(db, person, word);
      assert.match((await ask(db, "p3", "turnstile")).hits[0]!.snippet, /<mark>turnstile<\/mark>/);
    });
  }
});

test("a thread that moved is found in its new channel, by those who can read it", { skip }, async () => {
  for (const key of keys) {
    const db = await company(key);
    for (const channel of ["c2", "c3"]) await whileWaiting(db, () => moveThreadTo(db, "p1", "m1", channel), async () => {
      for (const person of people) await assertLikeTheApp(db, person, "measure");
      for (const scope of ["threads", "documents"] as const) assert.equal((await ask(db, "p2", "probes", { scope })).hits[0]!.channelId, scope === "threads" ? channel : store.sharedDocument(db, "d1")!.channelId);
      assert.deepEqual((await ask(db, "p2", "measure", { channelIds: [channel] })).hits.map(({ id }) => id).sort(), ["m1", "m3"]);
    });
  }
});

test("a restored channel is back in every answer as soon as the request returns, also before its removal was sent", { skip }, async () => {
  // Everybody was looked at above, so here one person without the private channel and one with it are enough.
  const people = ["p2", "p3"];
  for (const key of keys) {
    const db = await company(key);
    for (const channel of key ? ["c3"] : ["c2", "c1"]) {
      const word = { c1: "measure", c2: "photo", c3: "zebrafinch" }[channel]!;
      await whileWaiting(db, async () => { await changeChannel(db, "p1", channel, { archived: true }); await changeChannel(db, "p1", channel, { archived: false }); }, async () => { for (const person of people) await assertLikeTheApp(db, person, word); });
      await changeChannel(db, "p1", channel, { archived: true });
      assert.equal(await drainQueue(db, 10_000), 0);
      await whileWaiting(db, () => changeChannel(db, "p1", channel, { archived: false }), async () => { for (const person of people) await assertLikeTheApp(db, person, word); });
    }
  }
});

test("a pin and the state of a thread count at once", { skip }, async () => {
  const db = await company();
  await whileWaiting(db, () => pinMessage(db, "p1", "m4", true), async () => {
    const [first] = (await ask(db, "p1", "", { sort: "decisions" })).hits;
    assert.deepEqual([first!.id, first!.why!.points.some(({ label }) => label === "Pinned")], ["m4", true]);
  });
  await whileWaiting(db, () => markThread(db, "p1", "m1", "resolved"), async () => assert.deepEqual((await ask(db, "p1", "", { scope: "threads", kinds: ["resolved"] })).hits.map(({ id }) => id), ["m1"]));
});

test("an archived channel is out of every answer as soon as the request returns", { skip }, async () => {
  const db = await company();
  await whileWaiting(db, () => changeChannel(db, "p1", "c2", { archived: true }), async () => {
    for (const person of ["p1", "p3"]) await assertGone(db, person, "photo uploads customer", ["m5", "m6"]);
    const answer = await ask(db, "p1", "photo in:support");
    assert.deepEqual([answer.hits, answer.notices], [[], ["support is archived. Search leaves archived channels out."]]);
    assert.deepEqual((await ask(db, "p1", "photo", { channelIds: ["c2"] })).notices, ["support is archived. Search leaves archived channels out."]);
    assert.equal((await ask(db, "p1", "uplaods")).correctedQuery, null);
    const context: AgentContext = { db, viewer: viewerFor(db, "p1"), evidence: new Evidence(), steps: [] };
    assert.deepEqual(await runTool(context, "search_messages", { query: "photo uploads" }), []);
    await assert.rejects(runTool(context, "search_messages", { query: "photo", channel: "support" }), (error: unknown) => error instanceof ToolInputError && /archived/.test(error.message));
    assert.ok(!/photo uploads/i.test((await runAgent(db, { question: "What do customers report about photo uploads?", viewerId: "p1" }, { mode: "demo" })).answer));
  });
  await changeChannel(db, "p1", "c2", { archived: false });
  assert.equal(await drainQueue(db, 10_000), 0);
  assert.deepEqual((await ask(db, "p1", "photo")).hits.map(({ id }) => id).sort(), ["m5", "m6"]);
});

test("a channel that is archived during an agent's answer is not read any further", { skip }, async () => {
  const db = await company();
  const context: AgentContext = { db, viewer: viewerFor(db, "p1"), evidence: new Evidence(), steps: [] };
  await changeChannel(db, "p1", "c1", { archived: true });
  await assert.rejects(runTool(context, "get_thread", { threadId: "m1" }), ToolInputError);
  await assert.rejects(runTool(context, "get_document", { documentId: "d1" }), ToolInputError);
  assert.deepEqual(await runTool(context, "search_messages", { query: "probes measure" }), []);
});

test("a removed message, a thread moved into a private channel and all messages of a person are gone at once", { skip }, async () => {
  for (const key of [undefined, "private-channels"]) {
    let db = await company(key);
    await whileWaiting(db, () => removeMessage(db, "p2", "m1"), () => assertGone(db, "p3", "river probes measure", ["m1"]));
    await whileWaiting(db, () => removeMessage(db, "p2", "m5"), () => assertGone(db, "p3", "customer photo", ["m5"]));
    db = await company(key);
    await whileWaiting(db, () => moveThreadTo(db, "p1", "m1", "c3"), async () => {
      await assertGone(db, "p3", "river probes measure", ["m1", "m2", "m3"]);
      assert.deepEqual((await ask(db, "p3", "", { scope: "threads" })).total, 0);
    });
    db = await company(key);
    await whileWaiting(db, () => applyRemoval(db, "p1", { kind: "person", personId: "p2" }, 3), () => assertGone(db, "p3", "river customer", ["m1", "m5"]));
  }
});

test("a channel that somebody left is out of the next search", { skip }, async () => {
  const db = await company();
  const viewer = viewerFor(db, "p2");
  assert.equal((await ask(db, "p2", "zebrafinch")).total, 2);
  db.exec("DELETE FROM memberships WHERE person_id = 'p2' AND channel_id = 'c3'");
  await assertGone(db, "p2", "zebrafinch", ["m7"]);
  // Also for a request that began before.
  assert.deepEqual((await search(db, viewer, { query: "zebrafinch", scope: "messages", mode: "text", sort: "relevance" })).hits.map(({ id }) => id), ["m8"]);
});

/** Many public messages with the words of one private message, which has both of them. */
function manyBudgets(db: DatabaseSync): void {
  const say = (id: string, channelId: string, text: string, day: number) => store.insertMessage(db, {
    id, channelId, authorId: "p2", ts: `2025-05-${String(1 + day % 28).padStart(2, "0")}T09:00:00.000Z`, text, threadId: null, isRoot: false, replyCount: 0, kind: "message", topic: null, documentId: null,
  });
  for (let i = 0; i < 12; i++) say(`b${i}`, "c1", `We raise the flag at gate ${i} in the morning.`, i);
  for (let i = 0; i < 12; i++) say(`f${i}`, "c2", `The budget table of week ${i} is in the usual folder.`, i);
  for (let i = 0; i < 300; i++) say(`n${i}`, "c2", `Note ${i} says that nothing else happened in the workshop.`, i);
  say("secret", "c3", "Let us raise the budget for the bridge survey.", 3);
  for (let i = 0; i < 6; i++) say(`p${i}`, "c3", `Can we raise this at the budget meeting number ${i}, or later on in the spring when all of the numbers from the other teams are known to us?`, i);
  say("open", "c1", "Nobody plans to raise the budget this year, says the note about the workshop and the flag.", 4);
}

test("the order is the same whether or not private channels are encrypted", { skip }, async () => {
  const places: Record<string, string[]>[] = [];
  for (const key of [undefined, "private-channels"]) {
    const db = await company(key, manyBudgets);
    const found: Record<string, string[]> = {};
    for (const mode of ["hybrid", "text"] as const) for (const query of ["raise budget", "budget", "raise the budget bridge"]) found[`${mode} ${query}`] = (await ask(db, "p2", query, { mode, limit: 9 })).hits.map(({ id }) => id);
    places.push(found);
  }
  const [open, sealed] = places;
  for (const query of ["raise budget", "raise the budget bridge"]) for (const mode of ["hybrid", "text"]) assert.equal(open![`${mode} ${query}`]![0], "secret");
  assert.deepEqual(sealed, open);
});

test("a text with both words comes before a short one with one of them, whatever the local vectors say", { skip }, async () => {
  const db = await company(undefined, made => {
    const say = (id: string, text: string) => store.insertMessage(made, { id, channelId: "c1", authorId: "p2", ts: "2025-05-01T09:00:00.000Z", text, threadId: null, isRoot: false, replyCount: 0, kind: "message", topic: null, documentId: null });
    say("both", "After the visit on Monday we have to write down which firmware runs on every gateway that is mounted along the northern river, and who has seen it there.");
    for (let i = 0; i < 8; i++) say(`one${i}`, `That explains the gateway ${i}.`);
    for (let i = 0; i < 4; i++) say(`other${i}`, `The gateway number ${i} was painted, cleaned and moved to another shelf in the workshop by somebody who did not say so.`);
  });
  for (const mode of ["hybrid", "text"] as const) assert.equal((await ask(db, "p1", "gateway firmware", { mode })).hits[0]!.id, "both", mode);
});
