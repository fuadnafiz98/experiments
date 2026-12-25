import assert from "node:assert/strict";
import { test } from "node:test";
import { channelsNamed } from "./channels";
import { bestSentence, coverage, type Intent, type Plan, planQuestion, splitQuestions } from "./plan";

const people = [{ name: "Orla Quillon" }];
const channels = ["support", "general", "field-ops"];

const cases: [question: string, intent: Intent, expected?: Partial<Plan>][] = [
  ["How many messages were posted in #support in 2025?", "count", { channel: "support", from: "2025-01-01", to: "2025-12-31", groupBy: "channel" }],
  ["How many messages has Orla Quillon written in 2024?", "count", { author: "Orla Quillon" }],
  ["How many problems were recorded in 2026?", "count", { kind: "problem" }],
  ["What was the busiest month in #general?", "count", { groupBy: "month", channel: "general" }],
  ["How many messages per person mention about calibration?", "count", { groupBy: "author" }],
  ["How many days a week are people expected at the office?", "lookup"],
  ["In #support: which questions are still open?", "list", { channel: "support", kind: "question", status: "open", query: "" }],
  ["What ideas have people suggested about alerts?", "list", { kind: "idea", status: undefined, query: "alerts" }],
  ["What was decided here recently?", "list", { kind: "decision" }],
  ["What was decided about the password policy?", "lookup"],
  ["Who knows most about batteries?", "experts"],
  ["Show me the history of the password policy", "timeline"],
  ["Summarize the latest discussions in #field-ops", "recent", { channel: "field-ops" }],
  ["How did we fix gateways that kept restarting?", "problem"],
  ["Who owns the billing service?", "owner"],
  ["What is the default sampling interval for river probes?", "lookup"],
  ["How many messages about Saltmere per month in 2025?", "count", { groupBy: "month", query: "Saltmere", from: "2025-01-01" }],
  ["How many messages about gateways per channel?", "count", { groupBy: "channel", query: "gateways" }],
  ["How many messages were posted in #secret-plans in 2025?", "count", { channel: "secret-plans" }],
  ["What happened with the gateway radio between 2024-01-01 and 2024-12-31?", "recent", { from: "2024-01-01", to: "2024-12-31", query: "What happened with the gateway radio ?" }],
  ["How many messages say \"alert page\" per month?", "count", { groupBy: "month", query: "" }],
  ["In #support: which languages come first?", "lookup", { channel: "support", query: "which languages come first?" }],
];

for (const [question, intent, expected = {}] of cases) {
  test(`plans "${question}"`, () => {
    const plan = planQuestion(question, people, channels);
    assert.equal(plan.intent, intent);
    for (const [key, value] of Object.entries(expected)) assert.equal(plan[key as keyof Plan], value, key);
  });
}

test("quotations and names of things have to occur as written", () => {
  assert.deepEqual(planQuestion("How many messages say \"alert page\"?", people, channels).exact, ["alert page"]);
  assert.deepEqual(planQuestion("What do we know about ABC-1234 and report.pdf?", people, channels).exact, ["ABC-1234", "report.pdf"]);
  assert.deepEqual(planQuestion("Which office is going to close?", people, channels).exact, []);
});

test("coverage ignores word endings and filler", () => {
  assert.equal(coverage("How are the readings stored?", "we store each reading"), 1);
  assert.equal(coverage("password length", "nothing here"), 0);
  assert.equal(bestSentence("sleep current", "First one. The sleep current is low. Last one."), "The sleep current is low.");
});

test("two subjects are two questions, one subject with two aspects is one", () => {
  assert.deepEqual(splitQuestions("Who owns the ingestion pipeline, and what cleared the ingestion backlog?"), ["Who owns the ingestion pipeline", "what cleared the ingestion backlog?"]);
  assert.equal(splitQuestions("What is the public API rate limit, and what was it before?").length, 1);
  assert.deepEqual(splitQuestions("Hi! Could you please tell me how long a customer trial runs, and why? Thank you!"), ["how long a customer trial runs, and why?"]);
});

test("a channel is named as a whole or not at all", () => {
  const readable = ["security", "support", "field-ops", "general", "Orla Quillon and Tom Reed"];
  const named = (question: string) => channelsNamed(question, readable).map(({ name, channel }) => [name, channel ?? null]);
  for (const [question, expected] of [
    ["How many messages are in #security?", [["security", "security"]]], ["How many messages are in #Security, please", [["security", "security"]]],
    ["How many messages are in #security-incidents?", [["security-incidents", null]]], ["How many messages are in #security_x?", [["security_x", null]]], ["what is in #sec", [["sec", null]]],
    ["how many messages in support?", [["support", "support"]]], ["How many posts were made in the field ops channel?", [["field ops", "field-ops"]]], ["Who wrote in the leadership channel?", [["leadership", null]]],
    ["What is new in the channel called leadership?", [["leadership", null]]], ["In support: which languages come first?", [["support", "support"]]], ["In Orla Quillon and Tom Reed: when do we meet?", [["orla quillon and tom reed", "Orla Quillon and Tom Reed"]]],
    ["Is #482 fixed?", []], ["What happened in 2025 in the busiest channel?", []], ["How many messages in general mention rain?", []], ["In short: who owns billing?", []], ["In 2025: who owned billing?", []], ["How deep is the water in the drainage channel?", []],
    ["How many messages were written in mid-March?", []], ["Which messages in the same channel mention it?", []], ["See https://example.com/page#section-two", []], ["How many messages per channel?", []], ["In which channel did messages about rain appear?", []],
  ] as [string, (string | null)[][]][]) assert.deepEqual(named(question), expected, question);
});
