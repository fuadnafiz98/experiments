/** What a wrong index can do: it ignores the permission filter and returns rows, counts and texts of a channel the person cannot read. */
import assert from "node:assert/strict";
import { after, afterEach, before, test } from "node:test";
import { Evidence } from "./agent/evidence";
import { type AgentContext, runTool, type ToolName } from "./agent/tools";
import type { SearchRequest } from "./contract";
import type { MarkedMessage } from "./extract";
import { listMemory } from "./memory";
import { recentCalls } from "./reef";
import { viewerFor } from "./scoped";
import { countMessages, respelled, search, searchTyped } from "./search";
import { exportSearch, toCsv, toJson } from "./search-export";
import { searchHelp } from "./search-help";
import * as store from "./store";
import { testDatabase } from "./testing/company";
import { type RecordedQuery, startFakeReef } from "./testing/fake-reef";

const { db, company } = testDatabase();
const secret = company.groundTruth.find(item => item.category === "private fact")!;
const outsider = secret.viewerId;
const hidden = company.channels.find(channel => channel.id === store.message(db, secret.sources[0]!)!.channelId)!;
const member = hidden.memberIds.find(id => id !== outsider)!;
const readableMessages = company.messages.filter(message => message.channelId === "c1" && message.ts.startsWith("2025")).slice(0, 3);

/** Occurs in the hidden channel only. */
const hiddenWord = "zebrafinch";
const planted: MarkedMessage = { id: "m-hidden", channelId: hidden.id, authorId: member, ts: "2025-05-05T10:00:00.000Z", text: `The ${hiddenWord} budget is approved.`, threadId: "m-hidden", isRoot: true, replyCount: 0, kind: "decision", topic: hiddenWord, documentId: null };
store.insertMessage(db, planted);
store.saveThread(db, { id: planted.id, channelId: hidden.id, startedTs: planted.ts, lastTs: planted.ts, messageCount: 1, participants: [member], summary: planted.text, status: "resolved" });
store.saveMemory(db, { id: "r-m-hidden", kind: "decision", statement: planted.text, status: "resolved", channelId: hidden.id, threadId: planted.id, ownerId: member, ts: planted.ts, topic: hiddenWord, sourceMessageId: planted.id });
db.prepare("INSERT INTO documents (id, channel_id, author_id, ts, title, body) VALUES (?, ?, ?, ?, ?, ?)").run("dhidden", hidden.id, member, planted.ts, hiddenWord, planted.text);

/** A number that nothing else in an answer has. */
const hiddenCount = 77_777;
const ids: Record<string, { hidden: string; open: string[] }> = {
  "shoal-threads": { hidden: planted.id, open: company.threads.filter(thread => thread.channelId === "c1").slice(0, 3).map(({ id }) => id) },
  "shoal-decisions": { hidden: "r-m-hidden", open: company.memory.filter(record => store.canRead(db, outsider, record.channelId)).slice(0, 3).map(({ id }) => id) },
  "shoal-documents": { hidden: "dhidden-0", open: company.documents.filter(document => store.canRead(db, outsider, document.channelId)).slice(0, 3).map(({ id }) => `${id}-0`) },
};
const idsOf = (namespace: string) => ids[namespace] ?? { hidden: planted.id, open: namespace.endsWith("2025") ? readableMessages.map(({ id }) => id) : [] };
/** The attributes are wrong as well: also rows that may be read claim to be from the hidden channel. */
const lies = { channel_id: hidden.id, author_id: hiddenWord, owner_id: hiddenWord, kind: hiddenWord, status: hiddenWord, month: hiddenWord, topic: hiddenWord, document_id: hiddenWord, conversation_id: planted.id, pinned: true, has_document: true, text: planted.text, summary: planted.text, statement: planted.text, ts: planted.ts, last_ts: planted.ts };
const rows = ({ namespace }: RecordedQuery) => {
  const { hidden: wrong, open } = idsOf(namespace);
  // It also sends the hidden text as a match to be marked, for every row.
  const highlight = [{ text: planted.text, fragment_range: [0, planted.text.length], match_ranges: [[0, 40]], array_index: 0 }];
  return [wrong, ...open].map((id, index) => ({ ...lies, id, $dist: 0.1 + index / 10, words: highlight, similar: highlight }));
};
const groups = ({ query }: RecordedQuery) => {
  const group = (values: Record<string, string>, count: number) => ({ ...Object.fromEntries(query.group_by!.map(field => [field, values[field]])), count });
  return [
    group({ channel_id: hidden.id, author_id: member, owner_id: member, month: "2025-05", kind: "decision", status: "resolved", conversation_id: planted.id }, hiddenCount),
    { author_id: member, owner_id: member, month: "2025-05", kind: "decision", status: "resolved", count: hiddenCount },
    group({ channel_id: "c1", author_id: hiddenWord, owner_id: hiddenWord, month: hiddenWord, kind: hiddenWord, status: hiddenWord }, hiddenCount),
    group({ channel_id: "c1", author_id: "p2", owner_id: "p2", month: "2025-01", kind: "message", status: "open", conversation_id: readableMessages[0]!.id }, 2),
  ];
};

let failing: string | undefined;
let fake: Awaited<ReturnType<typeof startFakeReef>>;
const neural = () => { process.env.REEF_EMBED_MODEL = "openai/text-embedding-3-small"; };
before(async () => { fake = await startFakeReef({ rows, groups, failure: ({ query }) => failing && query.rank_by?.[1] === "ANN" ? { status: 502, error: failing } : undefined }); });
after(() => fake.stop());
afterEach(() => { failing = undefined; delete process.env.REEF_EMBED_MODEL; delete process.env.SHOAL_PRIVATE_TEXT_TO_PROVIDERS; });

function assertNothingHidden(answer: unknown, what: string): void {
  const text = JSON.stringify(answer);
  for (const trace of [`"${hidden.id}"`, hidden.name, hiddenWord, String(hiddenCount), planted.id]) assert.ok(!text.includes(trace), `${what} shows ${trace}`);
}

const scopes = ["messages", "threads", "memory", "documents"] as const;
const modes = ["hybrid", "text", "semantic"] as const;

test("results, counts, totals and measurements contain nothing of a hidden channel", async () => {
  const viewer = viewerFor(db, outsider);
  for (const setUp of [() => {}, neural]) {
    setUp();
    for (const scope of scopes) for (const mode of modes) for (const sort of ["relevance", "newest"] as const) for (const query of ["", "budget", "budget plan"]) {
      for (const filters of [{}, { kinds: ["decision"] }, { channelIds: [hidden.id, "c1"] }, { authorIds: ["p2"] }]) {
        const answer = await search(db, viewer, { query, scope, mode, sort, ...filters }, { facets: true, correct: true });
        assertNothingHidden(answer, `${scope} ${mode} ${sort} "${query}" ${JSON.stringify(filters)}`);
      }
    }
  }
});

/** Every feature of the search page, each with a query that Reef answers with rows of the hidden channel. */
const typed: Partial<SearchRequest>[] = [
  { query: "budget" }, { query: "budget", sort: "recent" }, { query: "budget", sort: "decisions" }, { query: "", sort: "decisions" }, { query: "budget", onePerThread: true }, { query: "", onePerThread: true },
  { query: "budget", rerank: true }, { query: "\"budget is approved\"" }, { query: "budg*" }, { query: "+budget +approved" }, { query: "budget|approved" }, { query: "ABC-1234 budget" }, { query: "report.pdf" }, { query: "E1042" }, { query: "deploy-*.yaml" }, { query: "bu*g*t" },
  { query: `budget in:${hidden.name}` }, { query: "budget in:general" }, { query: `from:${store.person(db, member)!.handle}` }, { query: "has:document" }, { query: "after:2025-04 before:2025-06" }, { query: "budget", threadId: planted.id }, { query: "", threadId: planted.id },
];

test("no feature of the search page shows anything of a hidden channel", async () => {
  const viewer = viewerFor(db, outsider);
  for (const setUp of [() => {}, neural]) {
    setUp();
    for (const scope of scopes) for (const change of typed) for (const mode of ["hybrid", "semantic"] as const) {
      const request: SearchRequest = { query: "", scope, mode, sort: "relevance", ...change };
      const what = `${scope} ${mode} ${JSON.stringify(change)}`;
      const answer = await searchTyped(db, viewer, request, { facets: true, correct: true, wordsInstead: true, forPage: true });
      // What somebody typed comes back to them and tells nothing.
      const { notices, ...rest } = answer;
      assertNothingHidden(change.query?.includes("in:") ? rest : { ...rest, notices }, what);
      if (answer.nextCursor) assertNothingHidden(Buffer.from(answer.nextCursor, "base64url").toString(), `the cursor of ${what}`);
    }
  }
});

test("a file of results has nothing of a hidden channel", async () => {
  for (const scope of scopes) for (const change of typed) {
    if (change.query?.includes("in:")) continue;
    const found = await exportSearch(db, outsider, { query: "", scope, mode: "hybrid", sort: "relevance", ...change });
    assertNothingHidden([toCsv(found.rows), toJson(found)], `the file for ${scope} ${JSON.stringify(change)}`);
  }
});

test("a file ends where a membership ends, also while it is written", async () => {
  const request: SearchRequest = { query: "", scope: "messages", mode: "hybrid", sort: "newest", from: "2025-01-01", to: "2025-12-31" };
  assert.ok((await exportSearch(db, member, request)).rows.some(({ id }) => id === planted.id));
  const kept = fake.queries.length;
  const leave = db.prepare("DELETE FROM memberships WHERE channel_id = ? AND person_id = ?");
  const running = exportSearch(db, member, request);
  leave.run(hidden.id, member);
  try {
    assertNothingHidden((await running).rows, "the file");
    assert.ok(fake.queries.length > kept);
  } finally { db.prepare("INSERT INTO memberships (channel_id, person_id) VALUES (?, ?)").run(hidden.id, member); }
});

test("counts of a text search are counts of the rows that may be read", async () => {
  const request: SearchRequest = { query: "budget", scope: "messages", mode: "text", sort: "relevance" };
  const { total, facets, hits, reef } = await search(db, viewerFor(db, outsider), request);
  assert.equal(total, readableMessages.length);
  assert.equal(hits.length, readableMessages.length);
  assert.deepEqual(facets.find(({ field }) => field === "channel")!.values, [{ value: "c1", label: "general", count: readableMessages.length }]);
  assert.equal(reef.reduce((sum, call) => sum + call.rows, 0), readableMessages.length);
});

test("without a text, each facet counts every readable group once", async () => {
  const { facets } = await search(db, viewerFor(db, outsider), { query: "", scope: "threads", mode: "text", sort: "newest" });
  // The group of c1 with values that do not exist still belongs to c1, so only its values are left out.
  const values = Object.fromEntries(facets.map(({ field, values: found }) => [field, found.map(({ value, count }) => [value, count])]));
  assert.deepEqual({ author: values.author, year: values.year, kind: values.kind }, { author: [["p2", 2]], year: [["2025", 2]], kind: [["open", 2]] });
  assert.deepEqual(values.channel!.map(([value]) => value), ["c1"]);
});

test("every count asks for the channel, so that it can be checked", async () => {
  fake.queries.length = 0;
  const viewer = viewerFor(db, outsider);
  for (const by of ["channel", "author", "month", "year", "kind"] as const) {
    const { counts } = await countMessages(db, viewer, by, {});
    // The wrong group of c1 is part of the count of c1. It is not from a hidden channel.
    if (by !== "channel") assertNothingHidden(counts, `the count by ${by}`);
    assert.ok(!counts.some(({ value }) => value === hidden.id));
    assertNothingHidden((await countMessages(db, viewer, by, {}, "budget")).counts, `the count by ${by} with a text`);
  }
  for (const { query } of fake.queries) if (query.group_by) assert.ok(query.group_by.includes("channel_id"));
});

test("spelling is never corrected to a word of a hidden channel", async () => {
  const typo = "zebrafinhc";
  assert.equal(await respelled([], viewerFor(db, outsider), "zebrafinc"), null);
  assert.equal(await respelled([], viewerFor(db, member), "zebrafinc"), hiddenWord);
  assertNothingHidden(await search(db, viewerFor(db, outsider), { query: typo, scope: "memory", mode: "text", sort: "relevance" }, { facets: true, correct: true }), "the corrected search");
});

test("help and the memory list show nothing of a hidden channel", async () => {
  neural();
  const viewer = viewerFor(db, outsider);
  const help = await searchHelp(db, viewer, { query: "zebrafinc", scope: "messages", mode: "hybrid", sort: "relevance", channelIds: ["c1"] }, { rewriter: null, rewrite: false });
  assert.ok(help.hits.length > 0);
  assertNothingHidden(help, "the help");
  assertNothingHidden(await listMemory(db, viewer, { q: "budget" }), "the memory list");
});

test("no agent tool returns anything of a hidden channel, not even in its steps", async () => {
  const inputs: { [Name in ToolName]?: object } = {
    search_by_meaning: { query: "budget" }, search_messages: { query: "budget" }, search_threads: { query: "budget" }, search_documents: { query: "budget" },
    search_memory: { query: "budget", relatedOnly: true }, who_knows: { topic: "budget" }, timeline: { topic: "budget" }, count_messages: { groupBy: "author", query: "budget" },
  };
  const further: [ToolName, object][] = [
    ["search_messages", { query: "budget", exact: ["budget is approved"], onePerThread: true, sort: "decisions" }], ["search_messages", { exact: ["ABC-1234"], hasDocument: true }], ["search_messages", { query: "", onePerThread: true, sort: "recent" }],
    ["search_documents", { allWords: ["budget", "approved"] }], ["search_threads", { exact: ["report.pdf"] }], ["count_messages", { groupBy: "channel", exact: ["budget is approved"] }], ["count_messages", { groupBy: "month", hasDocument: true }],
  ];
  for (const setUp of [() => {}, neural]) {
    setUp();
    const context: AgentContext = { db, viewer: viewerFor(db, outsider), evidence: new Evidence(), steps: [] };
    for (const [name, input] of [...Object.entries(inputs), ...further]) assertNothingHidden(await runTool(context, name as ToolName, input as never), name);
    assertNothingHidden(context.steps, "the steps");
  }
});

test("recent requests belong to the person they were made for", async () => {
  await search(db, viewerFor(db, member), { query: "budget", scope: "memory", mode: "text", sort: "relevance" });
  const before = recentCalls(outsider).length;
  await search(db, viewerFor(db, member), { query: "budget", scope: "documents", mode: "text", sort: "relevance" });
  assert.equal(recentCalls(outsider).length, before);
  assert.equal(recentCalls(member)[0]!.namespace, "shoal-documents");
  assert.deepEqual(recentCalls("nobody"), []);
});

test("only administrators see how many rows Reef read", async () => {
  const examined = async (id: string) => (await search(db, viewerFor(db, id), { query: "budget", scope: "memory", mode: "text", sort: "relevance" })).reef[0]!.exhaustiveSearchCount;
  assert.equal(await examined(company.people.find(person => !person.isAdmin)!.id), null);
  assert.equal(await examined(company.people.find(person => person.isAdmin)!.id), 0);
});

test("a search says when it matched words only", async () => {
  neural();
  failing = "Model request failed";
  const viewer = viewerFor(db, outsider);
  const request: SearchRequest = { query: "budget", scope: "messages", mode: "hybrid", sort: "relevance" };
  const options = { facets: true, correct: true, wordsInstead: true };
  assert.deepEqual((await search(db, viewer, request, options)).degraded, { reason: "embedding_failed" });
  const semantic = await search(db, viewer, { ...request, mode: "semantic", channelIds: ["c1"] }, options);
  assert.deepEqual([semantic.degraded, semantic.hits.length, semantic.total], [{ reason: "embedding_failed" }, 3, 3]);
  assert.deepEqual((await listMemory(db, viewer, { q: "budget" })).degraded, { reason: "embedding_failed" });
  // The agent and the help need distances and handle the failure themselves.
  await assert.rejects(search(db, viewer, { ...request, mode: "semantic" }));
  assert.equal((await search(db, viewer, { ...request, mode: "text" }, options)).degraded, null);
  failing = undefined;
  assert.equal((await search(db, viewer, request, options)).degraded, null);
});

test("vector searches leave private channels out unless their text may go to the provider", async () => {
  neural();
  const viewer = viewerFor(db, member);
  const request: SearchRequest = { query: "budget", scope: "messages", mode: "hybrid", sort: "relevance" };
  const vectorChannels = async (channelIds?: string[]) => {
    fake.queries.length = 0;
    const { degraded, hits } = await search(db, viewer, { ...request, channelIds }, { facets: false, correct: false, wordsInstead: true });
    const channels = fake.queries.filter(({ query }) => query.rank_by?.[1] === "ANN").flatMap(({ query }) => (query.filters as [string, string, string[]])[2]);
    return { degraded, channels: new Set(channels), found: hits.some(({ id }) => id === planted.id) };
  };
  const all = await vectorChannels();
  assert.ok(all.channels.has("c1") && !all.channels.has(hidden.id) && all.found, "the member still finds the message by its words");
  assert.deepEqual(await vectorChannels([hidden.id]), { degraded: { reason: "private_channels" }, channels: new Set(), found: true });
  process.env.SHOAL_PRIVATE_TEXT_TO_PROVIDERS = "1";
  assert.deepEqual(await vectorChannels([hidden.id]), { degraded: null, channels: new Set([hidden.id]), found: true });
});
