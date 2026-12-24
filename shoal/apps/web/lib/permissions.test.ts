import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { Random } from "../../../scripts/company/random";
import { Evidence } from "./agent/evidence";
import { type AgentContext, runTool, type ToolName, ToolInputError } from "./agent/tools";
import type { SearchRequest } from "./contract";
import { listMemory } from "./memory";
import { viewerFor } from "./scoped";
import { searchTyped } from "./search";
import { exportSearch } from "./search-export";
import * as store from "./store";
import { testDatabase } from "./testing/company";
import { type RecordedQuery, startFakeReef } from "./testing/fake-reef";

const { db, company } = testDatabase();
const random = new Random(99);
let fake: Awaited<ReturnType<typeof startFakeReef>>;

/** A hostile index: it ignores filters and returns arbitrary rows, private ones included. */
const anyRows = ({ namespace }: RecordedQuery) => {
  const ids = namespace === "shoal-threads" ? company.threads.map(item => item.id)
    : namespace === "shoal-decisions" ? company.memory.map(item => item.id)
    : namespace === "shoal-documents" ? company.documents.map(item => `${item.id}-0`)
    : company.messages.map(item => item.id);
  const secret = company.groundTruth.filter(item => item.category === "private fact").flatMap(item => item.sources).map(id => namespace === "shoal-decisions" ? `r-${id}` : id);
  return [...random.sample(ids.slice(0, 500), 12), ...random.sample(secret, 4)].map((id, index) => ({ id, $dist: 1 / (index + 1), ts: "2025-01-01T00:00:00Z", last_ts: "2025-01-01T00:00:00Z" }));
};

before(async () => { fake = await startFakeReef({ rows: anyRows }); });
after(() => fake.stop());

/** The filter must be a top-level conjunct: `X` or `And [X, ...]`. Anywhere else it would not restrict the result. */
function assertScoped(personId: string): void {
  const readable = store.readableChannelIds(db, personId);
  assert.ok(fake.queries.length > 0, "expected at least one Reef query");
  for (const { namespace, query } of fake.queries.splice(0)) {
    const filters = query.filters as [string, unknown[]] | undefined;
    const permission = filters?.[0] === "And" ? filters[1][0] : filters;
    const [field, operator, channels] = permission as [string, string, string | string[]];
    assert.ok(field === "channel_id" && (operator === "In" || operator === "Eq") && [channels].flat().every(id => readable.includes(id)), `query to ${namespace} is not limited to readable channels`);
  }
}

const maybe = <T>(value: () => T): T | undefined => random.chance(0.4) ? value() : undefined;

test("every search query carries the viewer's channels, and unreadable rows never become hits", async () => {
  for (let i = 0; i < 150; i++) {
    const viewer = viewerFor(db, random.pick(company.people).id);
    const request: SearchRequest = {
      query: random.pick(["", "salary band", "Which office is going to close?", "x", "gateway \" ] }", "\"salary band\"", "sala*", "+salary +band", "salary|band", "ABC-1234", "report.pdf", "has:document", "budget after:2024 before:2026-02"]),
      scope: random.pick(["messages", "threads", "memory", "documents"]), mode: random.pick(["hybrid", "text", "semantic"]), sort: random.pick(["relevance", "recent", "decisions", "newest", "oldest"]), onePerThread: random.chance(0.3), rerank: random.chance(0.3),
      // Any channel may be requested, readable or not.
      channelIds: maybe(() => random.sample(company.channels, 3).map(channel => channel.id)), authorIds: maybe(() => [random.pick(company.people).id]),
      from: maybe(() => "2024-06-01"), to: maybe(() => "2025-06-30"), kinds: maybe(() => ["decision"]), limit: random.int(1, 50), offset: random.int(0, 5),
    };
    const { hits } = await searchTyped(db, viewer, request, { facets: true, correct: true, forPage: true });
    // A search in channels that nobody may read asks nothing.
    if (!request.channelIds || request.channelIds.some(id => viewer.channelIds.includes(id))) assertScoped(viewer.personId);
    assert.ok(hits.every(hit => viewer.channelIds.includes(hit.channelId)));
    if (i % 10) continue;
    const names = new Set(viewer.channelIds.map(id => store.channelNames(db).get(id)));
    assert.ok((await exportSearch(db, viewer.personId, request)).rows.every(row => names.has(row.channel)));
    fake.queries.length = 0;
  }
});

test("every agent tool and the memory list are scoped as well", async () => {
  const inputs: { [Name in ToolName]?: object } = {
    search_messages: { query: "salary band" }, search_threads: { query: "budget", sort: "newest" }, search_documents: { query: "power" },
    search_memory: { query: "salary band", relatedOnly: true }, count_messages: { groupBy: "channel" }, who_knows: { topic: "salary" }, timeline: { topic: "office closure" },
  };
  for (const person of random.sample(company.people, 12)) {
    const context: AgentContext = { db, viewer: viewerFor(db, person.id), evidence: new Evidence(), steps: [] };
    const secrets = company.groundTruth.filter(item => item.category === "private fact" && !context.viewer.channelIds.includes(store.message(db, item.sources[0])!.channelId)).flatMap(item => item.forbidden);
    for (const [name, input] of Object.entries(inputs)) {
      const result = JSON.stringify(await runTool(context, name as ToolName, input as never));
      assertScoped(person.id);
      for (const secret of secrets) assert.ok(!result.includes(secret), `${name} returned a private fact`);
    }
    const { records } = await listMemory(db, context.viewer, { q: "price" });
    assertScoped(person.id);
    assert.ok(records.every(record => context.viewer.channelIds.includes(record.channelId)));
  }
});

test("tools answer the same for unreadable and unknown channels, threads and documents", async () => {
  const secret = company.groundTruth.find(item => item.category === "private fact")!;
  const context: AgentContext = { db, viewer: viewerFor(db, secret.viewerId), evidence: new Evidence(), steps: [] };
  const rejection = (name: ToolName, input: object) => runTool(context, name, input as never).then(() => assert.fail("expected a rejection"), (error: Error) => {
    assert.ok(error instanceof ToolInputError);
    return error.message;
  });
  const hidden = store.channelNames(db).get(store.message(db, secret.sources[0])!.channelId)!;
  const message = await rejection("search_messages", { query: "x", channel: hidden });
  assert.equal(message.replace(hidden, "nowhere"), await rejection("search_messages", { query: "x", channel: "nowhere" }));
  assert.equal(await rejection("get_thread", { threadId: secret.sources[0] }), await rejection("get_thread", { threadId: "missing" }));
  assert.equal(await rejection("get_document", { documentId: "d9999" }), "There is no document with this id that this person can read.");
});
