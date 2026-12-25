/** Marks that Shoal finds itself. Anybody can write the texts and the searches, so no pair of them may keep the server busy. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { markRanges, type Range } from "./highlight";
import { appMarker, appRanges, wholeWords } from "./marks";
import { parseQuery } from "./query-syntax";

const marked = (text: string, typed: string) => { const { words, ...conditions } = parseQuery(typed); return appRanges(text, words, conditions); };
const milliseconds = (work: () => unknown): number => { const started = performance.now(); work(); return performance.now() - started; };

test("a wildcard with many stars takes no longer than one", () => {
  const text = `${"a".repeat(50)}b and then ${"a".repeat(50)} again`;
  assert.deepEqual(marked(text, `${"a*".repeat(9)}b`), [[0, 51]]);
  // An expression with nine stars takes seconds here, and each further one more than three times as long.
  assert.ok(milliseconds(() => marked(text, `${"a*".repeat(9)}b`)) < 100);
  assert.ok(milliseconds(() => marked("a".repeat(8_000), `${"a*".repeat(400)}b`)) < 500);
});

test("a wildcard marks what the expression for Reef matches", () => {
  let seed = 7;
  const pick = (letters: string, length: number) => Array.from({ length }, () => letters[(seed = (seed * 48271) % 2147483647) % letters.length]).join("");
  let compared = 0;
  for (let i = 0; i < 40_000; i++) {
    const [text, typed] = [pick("aAab-é \n", 24), pick("aab**-é", 6)];
    const [pattern] = parseQuery(typed).patterns;
    if (pattern?.shape !== "wildcard") continue;
    const wanted = [...text.matchAll(new RegExp(pattern.value.replace("(?i)", ""), "gi"))].map((match): Range => [match.index, match.index + match[0].length]);
    assert.deepEqual(marked(text, typed), wanted, JSON.stringify([text, typed]));
    compared += wanted.length;
  }
  assert.ok(compared > 100, `only ${compared} matches were compared`);
});

test("names are still marked as they were typed", () => {
  assert.equal(appMarker("", parseQuery("deploy-*.yaml")).snippet("m", "see deploy-eu.yaml, deploy-.yaml and deploy-eu.yml"), "see <mark>deploy-eu.yaml</mark>, <mark>deploy-.yaml</mark> and deploy-eu.yml");
  assert.equal(appMarker("", parseQuery("*port.p*")).snippet("m", "Report.pdf"), "Re<mark>port.p</mark>df");
  assert.equal(appMarker("", parseQuery("ABC-1234")).snippet("m", "ABC-1234, not ABC-12345"), "<mark>ABC-1234</mark>, not ABC-12345");
});

test("a long message full of matches is cut and marked quickly", () => {
  const text = "ab ".repeat(2_700);
  assert.ok(milliseconds(() => { for (let i = 0; i < 100; i++) appMarker("ab").snippet("m", text); }) < 1_000);
  // The part with the most matches is shown, as before.
  assert.match(markRanges(`x ${"word ".repeat(200)}x x x`, [[0, 1], [1_002, 1_003], [1_004, 1_005], [1_006, 1_007]]), /^….*<mark>x<\/mark> <mark>x<\/mark> <mark>x<\/mark>$/);
});

test("a misspelled word is marked whole where Reef found a part of it", () => {
  const text = "All barometers were calibrated, no barometer broke.";
  assert.deepEqual(wholeWords(text, [[35, 44], [4, 12]], ["barometrs"]), [[4, 14], [35, 44]]);
  assert.deepEqual(wholeWords(text, [[4, 12]], ["barometrs"]), [[4, 14]]);
  assert.deepEqual(wholeWords(text, [[20, 30]], ["barometrs"]), []);
});

test("many conditions on a page of long messages do not add up", () => {
  const letters = "abcdefghijklmnopqrst";
  const pairs = [...letters].flatMap(first => [...letters].map(second => first + second));
  const text = "aab ".repeat(2_000);
  for (const typed of [pairs.slice(0, 250).map(pair => `${pair}*`).join(" "), pairs.slice(0, 200).map(pair => `a*${pair}`).join(" ")]) {
    assert.ok(typed.length <= 1_000);
    const { words, ...conditions } = parseQuery(typed);
    const taken = milliseconds(() => { for (let i = 0; i < 10; i++) appRanges(text, words, conditions); });
    assert.ok(taken < 600, `${typed.slice(0, 12)}: ${Math.round(taken)} ms for ten messages`);
  }
  assert.deepEqual(marked("barometers and Bars", "barom* bar* BAR*"), [[0, 10], [15, 19]]);
});
