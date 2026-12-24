import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { bestLimit, descriptions, limitsProblem, recordOf, splitDescriptions, splitSeed, unrelatedTexts, viewed } from "./evaluate-split";

const all = descriptions();
const split = splitDescriptions(all, unrelatedTexts, splitSeed);

test("no description, topic or text is in both halves, and none is lost", () => {
  const { calibration, evaluation } = split;
  assert.equal(calibration.descriptions.length + evaluation.descriptions.length, all.length);
  for (const field of ["id", "topic", "query"] as const) assert.deepEqual(calibration.descriptions.filter(item => evaluation.descriptions.some(other => other[field] === item[field])), [], field);
  assert.deepEqual(calibration.unrelated.filter(text => evaluation.unrelated.includes(text)), []);
  for (const scope of ["messages", "threads", "memory", "documents"]) assert.equal(calibration.descriptions.filter(item => item.scope === scope).length, evaluation.descriptions.filter(item => item.scope === scope).length, scope);
});

test("the recorded split is the one the scripts use", () => {
  assert.deepEqual(JSON.parse(readFileSync(path.resolve(import.meta.dirname, "../eval/paraphrase-split.json"), "utf8")), recordOf(split));
  assert.notDeepEqual(recordOf(splitDescriptions(all, unrelatedTexts, splitSeed + 1)), recordOf(split));
});

test("a limit lets the wanted in and keeps the unwanted out", () => {
  assert.equal(bestLimit([0.3, 0.41], [0.6, 0.7]), 0.41);
  assert.equal(bestLimit([0.3, 0.4, 0.8], [0.6, 0.7]), 0.4);
  assert.throws(() => bestLimit([], [0.5]));
});

test("the comparison refuses limits that were not set by the calibration half", () => {
  const limits = { messages: 0.5, memory: 0.6, documents: 0.4 };
  const calibration = { seed: splitSeed, embedding: "some/model", limits };
  assert.equal(limitsProblem(limits, "some/model", calibration), null);
  assert.match(limitsProblem({ ...limits, memory: 0.61 }, "some/model", calibration)!, /memory \(0.61 instead of 0.6\)/);
  assert.match(limitsProblem(limits, "some/model", null)!, /missing/);
  assert.match(limitsProblem(limits, "other/model", calibration)!, /another/);
  assert.match(limitsProblem(limits, "some/model", { ...calibration, seed: 1 })!, /another/);
});

test("both sides look at the same number of things", () => {
  const results = ["m1", "m2", "m3", "m4", "m5", "m6"];
  assert.deepEqual(viewed(results, [], 5), ["m1", "m2", "m3", "m4", "m5"]);
  // Help takes the place of results, it does not come on top.
  assert.deepEqual(viewed(results, ["r-m9", "m2"], 5), ["r-m9", "m2", "m1", "m3", "m4"]);
});
