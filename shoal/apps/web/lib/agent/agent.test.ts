import { convertArrayToReadableStream, MockLanguageModelV4 } from "ai/test";
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { readUIMessageStream } from "ai";
import type { AgentRequest } from "../contract";
import { testDatabase } from "../testing/company";
import { type RecordedQuery, startFakeReef } from "../testing/fake-reef";
import { type AgentMessage, type AgentMode, runAgent, streamAgent } from ".";
import { maxSteps } from "./live";

const { db, company } = testDatabase();
const viewerId = company.people[0].id;
let fake: Awaited<ReturnType<typeof startFakeReef>>;
let wanted: string[] = [];

const rows = ({ namespace }: RecordedQuery) => namespace === "shoal-decisions" ? wanted.map((id, index) => ({ id, $dist: 1 / (index + 1), ts: "2025-01-01T00:00:00Z" })) : [];
before(async () => { fake = await startFakeReef({ rows }); });
after(() => fake.stop());

/** The index returns the records of one topic, as a good search would. */
const indexTopic = (topic: string) => { wanted = company.memory.filter(record => record.topic === topic).sort((a, b) => b.ts.localeCompare(a.ts)).map(record => record.id); };

type DoStream = MockLanguageModelV4["doStream"];
type Prompt = Parameters<DoStream>[0];
type StreamPart = Awaited<ReturnType<DoStream>>["stream"] extends ReadableStream<infer Part> ? Part : never;

const usage = { inputTokens: { total: 1, noCache: 1, cacheRead: 0, cacheWrite: 0 }, outputTokens: { total: 1, text: 1, reasoning: 0 } };
const finish = (unified: "stop" | "tool-calls"): StreamPart => ({ type: "finish", usage, finishReason: { unified, raw: unified } });
const say = (text: string): StreamPart[] => [{ type: "text-start", id: "1" }, { type: "text-delta", id: "1", delta: text }, { type: "text-end", id: "1" }, finish("stop")];
const call = (toolName: string, input: object, id = "call"): StreamPart[] => [{ type: "tool-call", toolCallId: id, toolName, input: JSON.stringify(input) }, finish("tool-calls")];

function scripted(next: (step: number, prompt: Prompt) => StreamPart[]) {
  const prompts: Prompt[] = [];
  const model = new MockLanguageModelV4({
    doStream: async options => {
      prompts.push(options);
      return { stream: convertArrayToReadableStream(next(prompts.length, options)) };
    },
  });
  const mode: AgentMode = { mode: "live", model, modelId: "test/model" };
  return { mode, prompts };
}

const request = (question: string): AgentRequest => ({ question, viewerId });

test("live mode runs the requested tool, returns its result to the model and keeps only cited sources", async () => {
  indexTopic("password policy");
  const { mode, prompts } = scripted(step => step === 1 ? call("search_memory", { query: "password length" }) : say("It is 16 characters [1]."));
  const deltas: string[] = [];
  const answer = await runAgent(db, { ...request("How long must passwords be?"), history: [{ role: "user", text: "Hello" }, { role: "assistant", text: "Hi" }] }, mode, { onText: delta => deltas.push(delta) });
  assert.equal(answer.answer, "It is 16 characters [1].");
  assert.equal(deltas.join(""), answer.answer);
  assert.equal(answer.mode, "live");
  assert.equal(answer.model, "test/model");
  assert.deepEqual(answer.steps.map(step => step.tool), ["search_memory"]);
  assert.equal(answer.citations.length, 1);
  assert.match(answer.citations[0].quote, /16 characters/);
  assert.deepEqual(prompts[0].prompt.map(message => message.role), ["system", "user", "assistant", "user"]);
  const toolMessage = JSON.stringify(prompts[1].prompt.at(-1));
  assert.match(toolMessage, /16 characters/);
  assert.match(toolMessage, /"citation":1/);
});

test("live mode reports bad tool input to the model instead of failing", async () => {
  const { mode, prompts } = scripted(step => step === 1 ? call("search_messages", { query: "pay", channel: "compensation" }) : say("I could not find it."));
  const answer = await runAgent(db, request("What do people earn?"), mode);
  assert.match(JSON.stringify(prompts[1].prompt.at(-1)), /no channel named/);
  assert.deepEqual(answer.citations, []);
});

test("live mode stops after the step limit and withholds tools from the last step", async () => {
  indexTopic("password policy");
  const { mode, prompts } = scripted((step, prompt) => prompt.toolChoice?.type === "none" ? say("Enough.") : call("timeline", { topic: "password" }, `call-${step}`));
  const answer = await runAgent(db, request("Loop"), mode);
  assert.equal(prompts.length, maxSteps);
  assert.equal(answer.steps.length, maxSteps - 1);
  assert.match(answer.answer, /Enough\.$/);
});

test("live mode surfaces model errors", async () => {
  const { mode } = scripted(() => [{ type: "error", error: new Error("provider down") }]);
  await assert.rejects(runAgent(db, request("Anything"), mode), /provider down/);
});

test("the stream sends steps, text and the full answer as message parts", async () => {
  indexTopic("password policy");
  const stream = streamAgent(db, request("What is the minimum password length for staff accounts?"), { mode: "demo" });
  let last: AgentMessage | undefined;
  for await (const message of readUIMessageStream<AgentMessage>({ stream })) last = message;
  const types = last!.parts.map(part => part.type);
  assert.deepEqual([...new Set(types)], ["data-step", "text", "data-answer"]);
  const answer = last!.parts.find(part => part.type === "data-answer")!.data;
  assert.equal(last!.parts.find(part => part.type === "text")!.text, answer.answer);
});

const demo = (question: string) => runAgent(db, request(question), { mode: "demo" });

test("demo mode gives the current decision and mentions the one it replaced", async () => {
  indexTopic("password policy");
  const answer = await demo("What is the minimum password length for staff accounts?");
  assert.match(answer.answer.split("\n")[0], /16 characters.*\[1\]$/);
  assert.match(answer.answer, /replaced an earlier decision.*10 characters.*\[2\]/s);
  assert.deepEqual(answer.citations.map(citation => citation.n), [1, 2]);
  const current = company.groundTruth.find(truth => truth.question.includes("minimum password length"))!;
  assert.equal(answer.citations[0].id, current.sources[0]);
});

test("demo mode names the current owner", async () => {
  indexTopic("billing service owner");
  const truth = company.groundTruth.find(item => item.question === "Who owns the billing service?")!;
  assert.ok((await demo(truth.question)).answer.startsWith(truth.expected[0]));
});

test("demo mode joins a problem, its cause and a fix from another channel", async () => {
  indexTopic("greywater outage");
  const { answer, steps } = await demo("What caused the Greywater valley outage and how was it repaired?");
  assert.match(answer, /digger cut the fibre/);
  assert.match(answer, /cellular modem/);
  assert.deepEqual(steps.map(step => step.tool), ["search_memory", "search_memory", "get_thread"]);
});

test("demo mode lists the newest threads of a channel without inventing a search text", async () => {
  const { steps } = await demo("Summarize the latest discussions in #field-ops");
  assert.deepEqual(steps[0].input, { query: "", channel: "field-ops", from: undefined, to: undefined, sort: "newest", limit: 5 });
});

test("demo mode lists open questions with their status as a filter", async () => {
  wanted = company.memory.filter(record => record.kind === "question" && record.status === "open").map(record => record.id);
  fake.queries.length = 0;
  const { answer, citations } = await demo("Which questions are still open?");
  assert.ok(answer.startsWith("The newest open questions:"));
  assert.equal(citations.length, Math.min(10, wanted.length));
  const filters = JSON.stringify(fake.queries[0].query.filters);
  assert.ok(filters.includes('["kind","In",["question"]]') && filters.includes('["status","In",["open"]]'));
});

test("demo mode says so when nothing related was found", async () => {
  wanted = [];
  const { answer, citations } = await demo("Who invented the umbrella?");
  assert.match(answer, /could not find/);
  assert.deepEqual(citations, []);
});
