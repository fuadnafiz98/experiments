import assert from "node:assert/strict";
import { test } from "node:test";
import { evidenceFor, type Rarity, weakNotice } from "./closeness";

/** 10,000 texts, in which a few words are ordinary and all others are rare. */
const rarity = (frequencies: Record<string, number>): Rarity => ({ frequencies: new Map(Object.entries(frequencies)), texts: 10_000 });
const ordinary = rarity({ team: 900, office: 700, meet: 800, lantern: 3, parade: 0, invoic: 400, amber: 2, kettle: 4, wobbl: 5 });
const isWeak = (query: string, text: string, known?: ReadonlySet<string>) => evidenceFor(query, ordinary, known)(text).isWeak;

test("a text that shares only an ordinary word with the search is weak", () => {
  assert.equal(isWeak("lantern parade of the team", "The team eats at noon."), true);
  assert.equal(isWeak("lantern parade of the team", "The parade was cancelled."), false, "the rarest word weighs most");
  assert.equal(isWeak("lantern", "Anything"), false, "one word is all there is");
});

test("most of the words, a number, a name, a phrase or two rare words are evidence", () => {
  const query = "office invoice 48,250 for the team meeting parade";
  assert.equal(isWeak(query, "The office got it."), true);
  assert.equal(isWeak(query, "We paid 48,250 in the end."), false);
  assert.equal(isWeak("does Lantern invoice the office team parade", "Ask Lantern."), false, "a name");
  assert.equal(isWeak("lantern invoice office team parade meeting", "The office invoice is here."), true, "a pair of ordinary words is none");
  assert.equal(isWeak("the amber kettle in our office wobbled at the parade", "An amber light, and a kettle."), false, "two rare words");
  assert.equal(isWeak("which team meeting has the lantern parade office", "Which team is in the office for the meeting parade?"), false, "most of the words, though all are ordinary");
});

test("the notice names what nothing has and what the results share instead", () => {
  const notice = weakNotice("lantern parade of the team", ordinary, ["The team eats at noon.", "A new team."]);
  assert.match(notice, /^Nothing here matches “parade” or “lantern” from this search\./);
  assert.match(notice, /only share “team” with it/);
});
