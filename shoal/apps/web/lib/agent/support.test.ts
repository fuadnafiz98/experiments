import assert from "node:assert/strict";
import { test } from "node:test";
import type { Rarity } from "../closeness";
import { goesOn, isStatement, nextSearch, states, subjectOf, supportFor } from "./support";

const rarity: Rarity = { texts: 5_000, frequencies: new Map(Object.entries({ pump: 40, valve: 12, office: 400, clos: 200, suppli: 9, alder: 6, brok: 60 })) };
const supports = (question: string, text: string, topic?: string) => supportFor(question, rarity, new Set(["mira"]))(text, topic);

test("words that only ask are no part of the subject", () => {
  assert.equal(subjectOf("Which supplier did we choose?"), "Which supplier did we ?");
  assert.equal(subjectOf("What happened?"), "What happened?");
});

test("a text supports an answer when it has most of the subject and every name in it", () => {
  assert.equal(supports("Which valve goes into the pump?", "The brass valve fits each pump."), true);
  assert.equal(supports("When does the office get a trampoline and a harpist?", "The office opens at eight."), false);
  assert.equal(supports("What does Alder cost?", "A visit to Alder Creek costs two hours."), false, "another name");
  assert.equal(supports("What does Alder cost?", "Alder costs 40 euros."), true);
  assert.equal(supports("Did Mira replace the pump valve?", "The pump valve was replaced by Tarek."), true, "somebody may remember the wrong person");
  assert.equal(supports("What price was agreed for the pump valve?", "The pump valve is stuck."), false, "says nothing about money");
  assert.equal(supports("How long do we store pump recordings in total?", "They stay for a year.", "pump recordings"), true, "names the topic");
});

test("the next search joins the names of the first result with what is still open", () => {
  const question = "Who supplies the valve that broke in the pump house?";
  const first = "The pump house stopped because the valve, a Corvane K-90, broke.";
  const next = nextSearch(question, [{ text: first }], rarity)!;
  assert.deepEqual(next.missing, ["supplies"]);
  assert.ok(next.names.includes("corvane"));
  assert.match(next.query, /corvane.*supplies/);
  assert.equal(goesOn(next, question, "Corvane parts are supplied by Tolland Metals."), true);
  assert.equal(goesOn(next, question, "Tolland supplies our coffee."), false);
  assert.equal(nextSearch("Which valve broke?", [{ text: first }], rarity), null, "nothing is open");
});

test("questions and hearsay are no facts", () => {
  assert.equal(isStatement("The valve holds 6 bar."), true);
  assert.equal(isStatement("Does the valve hold 6 bar?"), false);
  assert.equal(isStatement("I heard the valve holds 9 bar."), false);
});

test("a source without any number of the claim does not state it", () => {
  assert.equal(states("The order was 12,500 euros.", "It cost 12500 euros"), true);
  assert.equal(states("The order was late.", "It cost 12,500 euros"), false);
  assert.equal(states("Sixteen valves.", "There are 16 valves"), true, "small numbers may be words");
  assert.equal(states("2026 03 14 We agreed.", "They agreed on 14 March 2026"), true);
});
