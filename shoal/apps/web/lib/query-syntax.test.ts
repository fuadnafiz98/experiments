import assert from "node:assert/strict";
import { test } from "node:test";
import { namesIn, searchWords, snippet, stem, termsOf, wordShare } from "./highlight";
import { conditionFilters, identifierPattern, isAnchored, leavesOut, parseQuery, periodOf, rankedText, requiresText } from "./query-syntax";

test("operators are taken out of the words", () => {
  const parsed = parseQuery("budget \"alert page\" barom* +pump +valve red|blue from:\"Quill Coppergate\" in:#general before:2025-03 after:2024 has:document plan");
  assert.equal(parsed.words, "budget plan");
  assert.deepEqual([parsed.phrases, parsed.prefixes, parsed.all, parsed.any], [["alert page"], ["barom"], ["pump", "valve"], [["red", "blue"]]]);
  assert.deepEqual([parsed.from, parsed.in, parsed.before, parsed.after, parsed.has], [["Quill Coppergate"], ["#general"], ["2025-03"], ["2024"], ["document"]]);
});

test("ordinary text stays as it is", () => {
  for (const text of ["Which office is going to close?", "salary band", "gateway \" ] }\"", "price is 31.20 each", "e.g. the v2.4 update", "a * b", "note: call back", "well-known issue", "https://example.com/a"]) {
    const { words, patterns, prefixes, phrases } = parseQuery(text);
    assert.deepEqual([patterns, prefixes, phrases], [[], [], []], text);
    assert.ok(words.length > 0, text);
  }
});

test("names are recognised by their shape", () => {
  const shapes = Object.fromEntries(["ABC-1234", "abc-1234", "report.pdf", "ERR_CONN_RESET", "E1042", "0x8007", "covid", "Q3", "node.js", "USA", "co-op", "mid-2025"].map(text => [text, identifierPattern(text)?.operator ?? null]));
  assert.deepEqual(shapes, { "ABC-1234": "Regex", "abc-1234": "Regex", "report.pdf": "IGlob", ERR_CONN_RESET: "Glob", E1042: "Glob", "0x8007": "IGlob", covid: null, Q3: null, "node.js": "IGlob", USA: null, "co-op": null, "mid-2025": null });
  const ticket = new RegExp(identifierPattern("ABC-1234")!.value.replace("(?i)", ""), "i");
  assert.deepEqual(["see abc-1234.", "ABC-12345", "XABC-1234"].map(text => ticket.test(text)), [true, false, false]);
  assert.deepEqual(parseQuery("(see ABC-1234, please)").patterns.map(({ typed }) => typed), ["ABC-1234"]);
});

test("a minus leaves out words, phrases and names", () => {
  const { words, phrases, prefixes, without } = parseQuery("pump -valve -\"alert page\" -well-known -report.pdf -deploy-*.yaml \"river gauge\"");
  assert.deepEqual([words, phrases, prefixes, without.words, without.phrases, without.patterns.map(({ typed }) => typed)], ["pump", ["river gauge"], [], ["valve"], ["alert page", "well known"], ["report.pdf", "deploy-*.yaml"]]);
  for (const text of ["minus -40 degrees", "a - b", "a -- b", "git push --force", "a well-known valve", "2024-2025", "semi-\"quoted\""]) assert.equal(leavesOut(parseQuery(text)), false, text);
  assert.deepEqual(parseQuery("pump -in:support -from:\"Some One\"").refused, ["-in:support", "-from:\"Some One\""]);
  assert.deepEqual(conditionFilters("text", parseQuery("pump -valve -the -red -\"alert page\" -ABC-1234")), [
    ["Not", ["text", "Regex", "(?i)\\bABC-1234\\b"]], ["Not", ["text", "Regex", "(?i)\\bthe\\b"]], ["Not", ["text", "ContainsAnyToken", "valve red"]], ["Not", ["text", "ContainsTokenSequence", "alert page"]],
  ]);
  assert.equal(rankedText("pump", parseQuery("pump -valve")), "pump");
  assert.deepEqual([requiresText(parseQuery("pump -valve")), requiresText(parseQuery("+pump -valve"))], [false, true]);
});

test("a star inside a name stands for the rest of it", () => {
  const [pattern] = parseQuery("deploy-*.yaml").patterns;
  const expression = new RegExp(pattern!.value.replace("(?i)", ""), "i");
  assert.deepEqual(["see deploy-eu.yaml", "deploy- eu.yaml", "deploy-eu.yml"].map(text => expression.test(text)), [true, false, false]);
  // Signs of regular expressions are plain text.
  assert.doesNotThrow(() => new RegExp(parseQuery("a(b[c*d.e").patterns[0]!.value.replace("(?i)", "")));
});

test("conditions become filters, the cheap ones first", () => {
  const filters = conditionFilters("text", { phrases: ["alert page", "to be"], prefixes: ["barom", "story"], all: ["pump", "the"], any: [["red", "blue"]], patterns: [identifierPattern("ABC-1234")!] });
  assert.deepEqual(filters.map(([, operator, value]) => [operator, value]), [
    ["Regex", "(?i)\\bABC-1234\\b"], ["Regex", "(?i)\\bbarom|[^\\x00-\\x7f]"], ["ContainsAllTokens", "barom"], ["Regex", "(?i)\\bstory|[^\\x00-\\x7f]"], ["ContainsAllTokens", "stor"],
    ["ContainsAllTokens", "pump"], ["ContainsAnyToken", "red blue"], ["ContainsTokenSequence", "alert page"], ["Regex", "(?i)to\\s+be"],
  ]);
  assert.equal(rankedText("budget", { phrases: ["alert page"], all: ["pump"], patterns: parseQuery("ABC-1234 x*yz").patterns }), "budget alert page pump ABC-1234");
});

test("only conditions with a word that the ranking looks for can be checked on its matches", () => {
  assert.deepEqual([{ phrases: ["alert page"] }, { phrases: ["to be"] }, { all: ["pump"] }, { any: [["red", "blue"]] }, { any: [["red", "the"]] }, { prefixes: ["barom"] }, {}].map(isAnchored), [true, false, true, true, false, false, false]);
});

test("names with dots stay in one piece, as in the index", () => assert.deepEqual(namesIn("see report.pdf, 31.20 and done."), ["report.pdf", "31.20"]));

test("numbers, sums, versions and dates are split like in the index", () => {
  const words = (text: string) => searchWords(text);
  assert.deepEqual(words("we sold 7,250 of them"), ["sold", "7,250"], "neither 7 nor 250 is a word of this text");
  assert.deepEqual(words("$3,480.75"), ["3,480.75"]);
  assert.deepEqual(words("€2.310,40"), ["2.310,40"]);
  assert.deepEqual(words("CHF 6'900"), ["chf", "6'900"]);
  assert.deepEqual(words("down 8.25% or 8,25%"), ["down", "8.25", "8,25"]);
  assert.deepEqual(words("v3.12.4 and 3.12.4-rc2"), ["v3.12.4", "3.12.4", "rc2"]);
  assert.deepEqual(words("03.11.2025, 2025-11-03 and 3/11/2025"), ["03.11.2025", "2025", "11", "03", "3"]);
  assert.deepEqual(words("at 09:45"), ["09", "45"]);
  assert.deepEqual(words("BATCH_77 in notes.csv, then 5.kg"), ["batch", "batch_77", "notes", "csv", "notes.csv", "5", "kg"]);
  assert.deepEqual(words("Mira's lamp, it's on and doesn't blink"), ["mira", "lamp", "blink"]);
  assert.deepEqual([stem("1,200"), stem("2200"), stem("lamps")], ["1,200", "2200", "lamp"]);
  assert.ok(isAnchored({ phrases: ["7,250"] }), "the ranking looks for the same word, so its matches hold the phrase");
});

test("a number counts and is marked in one piece", () => {
  assert.deepEqual(termsOf("a crate of 7,250 lamps"), ["crate", "7,250", "lamps"]);
  assert.equal(wordShare("7,250 lamps", "Seven crates: 7 blue, 250 red."), 0);
  assert.equal(wordShare("7,250 lamps", "The lamp costs 7,250."), 1);
  assert.equal(snippet("We paid $7,250, not 7 or 250.", "7,250"), "We paid $<mark>7,250</mark>, not 7 or 250.");
  assert.equal(snippet("See notes.csv for it", "notes"), "See <mark>notes</mark>.csv for it");
});

test("ids with signs between their parts are taken as one name", () => {
  const isName = (text: string) => identifierPattern(text)?.shape === "ticket";
  assert.deepEqual(["PO/2023/0815", "LOT-22-B7", "SN:90417", "Q3/2026", "R&D", "A/B", "UTC+2", "2025-11-03"].map(isName), [true, true, true, false, false, false, false, false]);
  const expression = new RegExp(identifierPattern("PO/2023/0815")!.value.replace("(?i)", ""), "i");
  assert.deepEqual(["paid po/2023/0815.", "PO/2023/08151"].map(text => expression.test(text)), [true, false]);
  assert.deepEqual(parseQuery("pump -batch_77").without.phrases, ["batch_77"]);
});

test("periods begin and end where people expect", () => {
  assert.deepEqual(periodOf("2025"), { start: "2025-01-01T00:00:00.000Z", end: "2026-01-01T00:00:00.000Z" });
  assert.deepEqual(periodOf("2025-12"), { start: "2025-12-01T00:00:00.000Z", end: "2026-01-01T00:00:00.000Z" });
  assert.deepEqual(periodOf("2024-02-29"), { start: "2024-02-29T00:00:00.000Z", end: "2024-03-01T00:00:00.000Z" });
  for (const wrong of ["2025-02-30", "2025-13", "yesterday", "25", "0001"]) assert.equal(periodOf(wrong), null, wrong);
});
