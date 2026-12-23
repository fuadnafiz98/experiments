import assert from "node:assert/strict";
import { test } from "node:test";
import { closestWords, snippet } from "./highlight";
import { fuse, mergeByScore } from "./rank";

const list = (...ids: string[]) => ids.map((id, index) => ({ id, score: 10 - index }));

test("fusion adds reciprocal ranks and prefers items found by both lists", () => {
  const fused = fuse([list("a", "b", "c"), list("d", "b")]);
  assert.equal(fused[0].id, "b");
  assert.ok(Math.abs(fused[0].score - 2 / 62) < 1e-12);
  assert.deepEqual(fused.map(item => item.id), ["b", "a", "d", "c"]);
});

test("a weight lowers the influence of a list", () => {
  assert.deepEqual(fuse([list("a", "b"), list("b", "a")], [1, 0.3]).map(item => item.id), ["a", "b"]);
});

test("fusion of one list keeps its order, ties break by id", () => {
  assert.deepEqual(fuse([list("c", "a", "b")]).map(item => item.id), ["c", "a", "b"]);
  assert.deepEqual(fuse([list("z"), list("y")]).map(item => item.id), ["y", "z"]);
  assert.deepEqual(fuse([[], []]), []);
});

test("lists of one ranking function merge by score in either direction", () => {
  const lists = [[{ id: "a", score: 3 }, { id: "b", score: 1 }], [{ id: "c", score: 2 }]];
  assert.deepEqual(mergeByScore(lists, "highest").map(item => item.id), ["a", "c", "b"]);
  assert.deepEqual(mergeByScore(lists, "lowest").map(item => item.id), ["b", "c", "a"]);
});

test("snippets mark word variants and center on the matches", () => {
  assert.equal(snippet("We store raw readings.", "raw reading"), "We store <mark>raw</mark> <mark>readings</mark>.");
  const long = `${"filler words here ".repeat(40)}the sleep current is low ${"more filler ".repeat(40)}`;
  const cut = snippet(long, "sleep current");
  assert.match(cut, /^….*<mark>sleep<\/mark> <mark>current<\/mark>.*…$/);
  assert.ok(cut.length < 290);
});

test("misspelled and unfinished words become words from the texts", () => {
  const texts = ["The calibration rig moved.", "Calibration of the barometer", "The rig is a barometer rig"];
  assert.deepEqual(closestWords(["calibraton", "rigg"], texts), ["calibration", "rig"]);
  assert.deepEqual(closestWords(["barome", "zxqvbn", "rig"], texts), ["barometer", "zxqvbn", "rig"]);
});
