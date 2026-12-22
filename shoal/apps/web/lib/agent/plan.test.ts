import assert from "node:assert/strict";
import { test } from "node:test";
import { bestSentence, coverage, type Intent, type Plan, planQuestion } from "./plan";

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
  ["In #support: which languages come first?", "lookup", { channel: "support", query: "which languages come first?" }],
];

for (const [question, intent, expected = {}] of cases) {
  test(`plans "${question}"`, () => {
    const plan = planQuestion(question, people, channels);
    assert.equal(plan.intent, intent);
    for (const [key, value] of Object.entries(expected)) assert.equal(plan[key as keyof Plan], value, key);
  });
}

test("coverage ignores word endings and filler", () => {
  assert.equal(coverage("How are the readings stored?", "we store each reading"), 1);
  assert.equal(coverage("password length", "nothing here"), 0);
  assert.equal(bestSentence("sleep current", "First one. The sleep current is low. Last one."), "The sleep current is low.");
});
