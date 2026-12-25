import { MockLanguageModelV4 } from "ai/test";
import assert from "node:assert/strict";
import { after, afterEach, before, beforeEach, test } from "node:test";
import { runAgent } from "./agent";
import type { SearchHit, SearchRequest, SearchScope } from "./contract";
import { closestWords } from "./highlight";
import { documentChunks } from "./namespaces";
import { readSearches, rewriterFor } from "./rewrite";
import { viewerFor } from "./scoped";
import { search, searchTyped } from "./search";
import { closest, searchHelp } from "./search-help";
import * as store from "./store";
import { testDatabase } from "./testing/company";
import { type RecordedQuery, startFakeReef } from "./testing/fake-reef";

const { db, company } = testDatabase();
const secret = company.groundTruth.find(item => item.category === "private fact")!;
const outsider = secret.viewerId;
let fake: Awaited<ReturnType<typeof startFakeReef>>;
/** What the vectors of a namespace find: ids with their distances. */
let near: Record<string, [id: string, distance: number][]> = {};

const ts = "2025-01-01T00:00:00Z";
const rows = ({ namespace, query }: RecordedQuery) => {
  if (query.rank_by?.[1] === "ANN") return (near[namespace] ?? []).map(([id, $dist]) => ({ id, $dist, ts }));
  // The agent reads all records of the topics it found.
  const topics = JSON.stringify(query.filters).includes('"topic"') ? company.memory.filter(item => near[namespace]?.some(([id]) => company.memory.find(other => other.id === id)?.topic === item.topic)) : [];
  return topics.toSorted((a, b) => b.ts.localeCompare(a.ts)).map(({ id }) => ({ id, $dist: 0, ts }));
};
before(async () => { fake = await startFakeReef({ rows }); });
after(() => fake.stop());
beforeEach(() => { process.env.REEF_EMBED_MODEL = "openai/text-embedding-3-small"; near = {}; fake.queries.length = 0; });
afterEach(() => { delete process.env.REEF_EMBED_MODEL; });

const hit = (scope: SearchScope, id: string, distance: number | null): SearchHit => ({ scope, id, distance, channelId: "c1", authorId: null, ts: "", title: id, snippet: "", threadId: null, kind: null, score: 0 });
const record = (topic: string, status = "resolved") => company.memory.find(item => item.topic === topic && item.status === status)!;
const request: SearchRequest = { query: "something about passwords", scope: "messages", mode: "hybrid", sort: "relevance" };
const viewer = () => viewerFor(db, outsider);

test("help shows the decision that holds today before the one it replaced", () => {
  const old: SearchHit = { ...hit("memory", "r-1", 0.3), title: "desk policy", kind: "decision", replaced: true };
  const now: SearchHit = { ...hit("memory", "r-2", 0.4), title: "desk policy", kind: "decision" };
  assert.deepEqual(closest([[old, hit("memory", "r-3", 0.35), now]]).map(({ id }) => id), ["r-2", "r-3", "r-1"]);
  assert.deepEqual(closest([[old, hit("memory", "r-3", 0.35)]]).map(({ id }) => id), ["r-1", "r-3"]);
});

test("help keeps close hits only and shows a message and its record once", () => {
  const hits = closest([[hit("messages", "m1", 0.4), hit("messages", "m2", 0.9), hit("messages", "m3", null)], [hit("memory", "r-m1", 0.5), hit("memory", "r-m4", 0.3)]]);
  assert.deepEqual(hits.map(({ scope, id }) => `${scope} ${id}`), ["memory r-m4", "memory r-m1"]);
});

test("a search tells whether words match, only the meaning, or nothing", async () => {
  const found = record("password policy");
  const fitAt = async (query: string, distance: number) => {
    near["shoal-decisions"] = [[found.id, distance]];
    return (await search(db, viewer(), { ...request, query, scope: "memory" }, { facets: false, correct: false })).fit;
  };
  assert.equal(await fitAt("secret phrase to sign in", 0.4), "meaning");
  assert.equal(await fitAt("swimming lessons", 0.8), "weak");
});

test("next to vectors a search finds nothing only when the closest text is beyond the limit too", async () => {
  const found = record("password policy");
  const at = async (distance: number, change: Partial<SearchRequest> = {}) => {
    near["shoal-decisions"] = [[found.id, distance]];
    const { hits, total, withheld } = await searchTyped(db, viewer(), { ...request, query: "swimming lessons", scope: "memory", ...change }, { facets: false, correct: false });
    return [hits.length, total, withheld];
  };
  for (const mode of ["hybrid", "semantic"] as const) {
    assert.deepEqual(await at(0.59, { mode }), [1, null, undefined], mode);
    assert.deepEqual(await at(0.61, { mode }), [0, 0, true], mode);
    assert.deepEqual(await at(0.61, { mode, nearest: true }), [1, null, undefined], mode);
  }
});

test("help ignores the filters of the search, never the permissions", async () => {
  const hidden = `r-${secret.sources[0]}`;
  const found = record("password policy");
  near["shoal-decisions"] = [[hidden, 0.1], [found.id, 0.4]];
  const help = await searchHelp(db, viewer(), { ...request, channelIds: ["c1"], from: "2020-01-01", to: "2020-12-31" }, { rewriter: null, rewrite: false });
  assert.deepEqual(help.hits.map(({ id }) => id), [found.id]);
  assert.equal(help.withoutFilters, true);
  const readable = store.readableChannelIds(db, outsider);
  for (const { query } of fake.queries) {
    const filters = query.filters as [string, unknown[]];
    const [field, , channels] = (filters[0] === "And" ? filters[1][0] : filters) as [string, string, string[]];
    assert.equal(field, "channel_id");
    assert.deepEqual(new Set([channels].flat()), new Set(readable));
    assert.ok(!JSON.stringify(filters).includes("2020-"));
  }
});

test("help leaves out what the search left out, in every search it makes", async () => {
  const conditions = { without: { words: ["rotation"], phrases: [], patterns: [] } };
  near["shoal-decisions"] = [[record("password policy").id, 0.4]];
  const rewriter = async () => ({ searches: ["minimum password length"], model: "test/model", modelMs: 5 });
  await searchHelp(db, viewer(), { ...request, conditions }, { rewriter, rewrite: true });
  const compared = fake.queries.filter(({ query }) => query.rank_by?.[1] === "ANN");
  assert.ok(compared.length >= 4);
  for (const { query } of compared) assert.match(JSON.stringify(query.filters), /\["Not",\["[a-z]+","ContainsAnyToken","rotation"\]\]/);
});

test("help needs vectors that know meanings", async () => {
  delete process.env.REEF_EMBED_MODEL;
  const help = await searchHelp(db, viewer(), request, { rewriter: null, rewrite: false });
  assert.deepEqual([help.hits, fake.queries], [[], []]);
});

test("help runs the searches of the model and says which", async () => {
  const found = record("password policy");
  near["shoal-decisions"] = [[found.id, 0.4]];
  const rewriter = async () => ({ searches: ["minimum password length"], model: "test/model", modelMs: 5 });
  const without = await searchHelp(db, viewer(), request, { rewriter, rewrite: false });
  assert.deepEqual([without.modelAvailable, without.searches], [true, []]);
  const help = await searchHelp(db, viewer(), request, { rewriter, rewrite: true });
  assert.deepEqual(help.searches, [{ query: "minimum password length", by: "model" }]);
  assert.equal(help.model, "test/model");
  assert.ok(fake.queries.some(({ query }) => JSON.stringify(query.rank_by).includes("minimum password length")));
});

test("help goes on without the model when it fails", async () => {
  near["shoal-decisions"] = [[record("password policy").id, 0.4]];
  const help = await searchHelp(db, viewer(), request, { rewriter: async () => { throw new Error("busy"); }, rewrite: true });
  assert.equal(help.hits.length, 1);
  assert.deepEqual(help.searches, []);
});

test("the model sees only channels that the person can read, and its answer is remembered", async () => {
  const hidden = store.channelNames(db).get(store.message(db, secret.sources[0])!.channelId)!;
  const prompts: string[] = [];
  const model = new MockLanguageModelV4({
    modelId: "test/rewriting",
    doGenerate: async ({ prompt }) => {
      prompts.push(JSON.stringify(prompt));
      return { content: [{ type: "text", text: "1. password length rule\n- sign-in requirements" }], finishReason: { unified: "stop", raw: "stop" }, usage: { inputTokens: { total: 1, noCache: 1, cacheRead: 0, cacheWrite: 0 }, outputTokens: { total: 1, text: 1, reasoning: 0 } }, warnings: [] };
    },
  });
  const rewrite = rewriterFor(db, viewer(), [model]);
  const first = await rewrite("how long must the secret thing be");
  assert.deepEqual(first.searches, ["password length rule", "sign-in requirements"]);
  assert.deepEqual((await rewrite("how long must the secret thing be")).searches, first.searches);
  assert.equal(prompts.length, 1);
  assert.ok(prompts[0].includes("#general") && !prompts[0].includes(`#${hidden}`));
});

test("searches are read from whatever list a model writes", () => {
  assert.deepEqual(readSearches("Searches:\n1. \"probe housing material\"\n* probe housing material\n\n• corrosion of metal\nwhat broke", "What broke"), ["probe housing material", "corrosion of metal"]);
  assert.equal(readSearches("one\ntwo\nthree\nfour\nfive\nsix", "").length, 4);
});

test("a spelling is corrected but not completed when asked", () => {
  const texts = ["the barometer needs calibration"];
  assert.deepEqual(closestWords(["barome", "calibraton"], texts, { complete: false }), ["barome", "calibration"]);
  assert.deepEqual(closestWords(["barome"], texts), ["barometer"]);
});

test("a heading stays with its paragraph and no text is lost", () => {
  const body = `# Title\n\n## First\n\n${"a ".repeat(290)}\n\n## Second\n\n${"b ".repeat(290)}`;
  const chunks = documentChunks(body);
  assert.deepEqual(chunks.map(chunk => chunk.slice(0, 9)), ["# Title\n\n", "## Second"]);
  assert.equal(chunks.join("\n\n"), body);
});

const ask = (question: string, history: { role: "user" | "assistant"; text: string }[] = []) => runAgent(db, { question, viewerId: outsider, history }, { mode: "demo" });

test("the scripted agent finds a subject by meaning and corrects who and when", async () => {
  const current = record("password policy");
  near["shoal-decisions"] = [[current.id, 0.4]];
  const wrong = company.people.find(person => person.id !== current.ownerId && company.people.filter(other => other.name.split(" ")[0] === person.name.split(" ")[0]).length === 1 && !company.memory.some(item => item.topic === current.topic && (item.ownerId === person.id || item.statement.includes(person.name))))!;
  const { answer, citations } = await ask(`didnt ${wrong.name.split(" ")[0]!.toLowerCase()} say in 1999 or 2031 how to sign in`);
  assert.match(answer, /I take this to be about password policy/);
  assert.ok(answer.includes(`I found nothing that connects ${wrong.name} with it.`));
  assert.match(answer, /This was not in 2031, but on \d{4}-/);
  assert.equal(citations[0].id, current.sourceMessageId);
});

test("the scripted agent gives the earlier decision when a follow-up asks for it", async () => {
  near["shoal-decisions"] = [[record("password policy").id, 0.4]];
  const { answer } = await ask("no the earlier one", [{ role: "user", text: "how do we sign in" }, { role: "assistant", text: "16." }]);
  assert.match(answer, /Before the change: .*10 characters/);
});

test("the scripted agent asks which one is meant only when several are equally close", async () => {
  const [one, other] = [record("password policy"), record("probe housing")];
  near["shoal-decisions"] = [[one.id, 0.4], [other.id, 0.41]];
  assert.match((await ask("that thing")).answer, /several things:[^]*Which one do you mean\?$/);
  near["shoal-decisions"] = [[one.id, 0.4], [other.id, 0.5]];
  assert.doesNotMatch((await ask("that thing")).answer, /\?$/);
});

test("the scripted agent says that it is not sure when nothing is close", async () => {
  near["shoal-decisions"] = [[record("password policy").id, 0.65]];
  assert.match((await ask("that thing")).answer, /^I found nothing close enough to be sure/);
  near["shoal-decisions"] = [[record("password policy").id, 0.9]];
  assert.match((await ask("that thing")).answer, /could not find/);
});
