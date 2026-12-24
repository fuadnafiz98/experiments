import { convertArrayToReadableStream, MockLanguageModelV4 } from "ai/test";
import assert from "node:assert/strict";
import { after, afterEach, before, test } from "node:test";
import { runAgent } from "./agent";
import { indexTarget, indexTargets } from "./indexer";
import { mayGoToProvider } from "./providers";
import { postMessage } from "./post";
import { rewriterFor } from "./rewrite";
import { viewerFor } from "./scoped";
import * as store from "./store";
import { testDatabase } from "./testing/company";
import { startFakeReef } from "./testing/fake-reef";

type StreamPart = Awaited<ReturnType<MockLanguageModelV4["doStream"]>>["stream"] extends ReadableStream<infer Part> ? Part : never;

const { db, company } = testDatabase();
const hidden = company.channels.find(channel => channel.name === "compensation")!;
const member = hidden.memberIds[0]!;
const secret = company.memory.find(record => record.channelId === hidden.id)!;
let fake: Awaited<ReturnType<typeof startFakeReef>>;
before(async () => { fake = await startFakeReef({ rows: ({ namespace }) => namespace === "shoal-decisions" ? [{ id: secret.id, $dist: 0.1 }] : [] }); });
after(() => fake.stop());
afterEach(() => { delete process.env.REEF_EMBED_MODEL; delete process.env.REEF_EMBED_DIMS; delete process.env.SHOAL_PRIVATE_TEXT_TO_PROVIDERS; });

type Written = { id: string; channel_id: string; embed_text?: number[]; embed_statement?: number[] };
const written = () => fake.writes.splice(0).flatMap(({ body }) => body.upsert_rows as Written[]);

test("private text is written with a vector of its own, so that Reef does not send it to a provider", async () => {
  process.env.REEF_EMBED_MODEL = "openai/text-embedding-3-small";
  process.env.REEF_EMBED_DIMS = "8";
  const post = async (channelId: string) => {
    await postMessage(db, { channelId, authorId: member, text: "Decision: we raise the band.", threadId: null });
    return written().filter(row => row.channel_id === channelId);
  };
  const inPrivate = await post(hidden.id);
  assert.equal(inPrivate.length, 2);
  for (const row of inPrivate) assert.deepEqual(row.embed_text ?? row.embed_statement, [1, 0, 0, 0, 0, 0, 0, 0]);
  for (const row of await post("c1")) assert.equal(row.embed_text ?? row.embed_statement, undefined);
  process.env.SHOAL_PRIVATE_TEXT_TO_PROVIDERS = "1";
  for (const row of await post(hidden.id)) assert.equal(row.embed_text ?? row.embed_statement, undefined);
  delete process.env.SHOAL_PRIVATE_TEXT_TO_PROVIDERS;
  delete process.env.REEF_EMBED_MODEL;
  for (const row of await post(hidden.id)) assert.equal(row.embed_text ?? row.embed_statement, undefined, "the local model sends nothing anywhere");
});

test("the bulk index withholds the same rows", async () => {
  process.env.REEF_EMBED_MODEL = "openai/text-embedding-3-small";
  const open = store.publicChannelIds(db);
  const target = indexTargets(db).find(({ scope }) => scope === "memory")!;
  await indexTarget(db, target, () => {});
  const rows = written();
  assert.ok(rows.some(row => !open.has(row.channel_id)));
  for (const row of rows) assert.equal(row.embed_statement !== undefined, !open.has(row.channel_id));
});

/**
 * Reef may have a neural model although Shoal has none configured. It embeds with the model that the schema of the write names, or
 * refuses the write when the index was built with another one, so rows without a vector must always come with the local model.
 */
test("private text without a vector always names the local model, whatever Reef is configured with", async () => {
  for (const [setting, model] of [[undefined, "local/hash-v1"], [" ", "local/hash-v1"], ["openai/text-embedding-3-small", "openai/text-embedding-3-small"]] as const) {
    if (setting !== undefined) process.env.REEF_EMBED_MODEL = setting;
    await postMessage(db, { channelId: hidden.id, authorId: member, text: "Decision: we raise the band.", threadId: null });
    for (const target of indexTargets(db)) await indexTarget(db, target, () => {});
    const writes = fake.writes.splice(0);
    assert.deepEqual(new Set(writes.map(({ namespace }) => namespace.replace(/\d+$/, "year"))), new Set(["shoal-messages-year", "shoal-threads", "shoal-decisions", "shoal-documents"]));
    for (const { namespace, body } of writes) {
      const schema = body.schema as Record<string, { embed?: { model: string } }>;
      const embedded = Object.entries(schema).filter(([, attribute]) => attribute.embed);
      assert.deepEqual(embedded.map(([, { embed }]) => embed!.model), [model], namespace);
      if (model === "local/hash-v1") continue;
      const open = store.publicChannelIds(db);
      const vector = `embed_${embedded[0]![0]}`;
      for (const row of body.upsert_rows as Record<string, unknown>[]) assert.equal(vector in row, !open.has(String(row.channel_id)), `${namespace} ${row.id}`);
    }
  }
});

test("the agent shows a model nothing from private channels", async () => {
  const prompts: string[] = [];
  let calls = 0;
  const usage = { inputTokens: { total: 1, noCache: 1, cacheRead: 0, cacheWrite: 0 }, outputTokens: { total: 1, text: 1, reasoning: 0 } };
  const model = new MockLanguageModelV4({
    modelId: "test/providers",
    doStream: async options => {
      prompts.push(JSON.stringify(options.prompt));
      return { stream: convertArrayToReadableStream<StreamPart>(++calls % 2
        ? [{ type: "tool-call", toolCallId: "1", toolName: "search_memory", input: JSON.stringify({ query: "salary band" }) }, { type: "finish", usage, finishReason: { unified: "tool-calls", raw: "" } }]
        : [{ type: "text-start", id: "1" }, { type: "text-delta", id: "1", delta: "Done." }, { type: "text-end", id: "1" }, { type: "finish", usage, finishReason: { unified: "stop", raw: "" } }]) };
    },
  });
  const ask = () => runAgent(db, { question: "Which salary band?", viewerId: member }, { mode: "live", models: [model], budgetMs: 10_000, demoFallback: false });
  await ask();
  assert.equal(prompts.length, 2);
  assert.ok(prompts.every(prompt => !prompt.includes(secret.statement) && !prompt.includes(hidden.name)));
  process.env.SHOAL_PRIVATE_TEXT_TO_PROVIDERS = "1";
  await ask();
  assert.ok(prompts.at(-1)!.includes(JSON.stringify(secret.statement).slice(1, 20)));
});

test("a model that rewrites a search does not learn the names of private channels", async () => {
  const prompts: string[] = [];
  const model = new MockLanguageModelV4({
    modelId: "test/private-names",
    doGenerate: async ({ prompt }) => {
      prompts.push(JSON.stringify(prompt));
      return { content: [{ type: "text", text: "pay bands" }], finishReason: { unified: "stop", raw: "stop" }, usage: { inputTokens: { total: 1, noCache: 1, cacheRead: 0, cacheWrite: 0 }, outputTokens: { total: 1, text: 1, reasoning: 0 } }, warnings: [] };
    },
  });
  await rewriterFor(db, viewerFor(db, member), [model])("what do we pay");
  assert.ok(prompts[0]!.includes("#general") && !prompts[0]!.includes(`#${hidden.name}`));
});

test("messages of private channels are not read by a model unless allowed", () => {
  assert.equal(mayGoToProvider(db, "c1"), true);
  assert.equal(mayGoToProvider(db, hidden.id), false);
  assert.equal(mayGoToProvider(db, company.channels.find(channel => channel.kind === "dm")!.id), false);
  process.env.SHOAL_PRIVATE_TEXT_TO_PROVIDERS = "1";
  assert.equal(mayGoToProvider(db, hidden.id), true);
});
