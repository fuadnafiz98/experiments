import assert from "node:assert/strict";
import { test } from "node:test";
import { citesAll, emptyAnswerProblems, isEmptyNotice, levelOf, noticeProblems, states, statesAsCurrent, statesAsEarlier, valueProblems } from "./answer-checks";
import { decisions } from "./company/facts";

test("numbers match as whole numbers and words as whole words", () => {
  for (const text of ["The limit is 10.9 metres per second", "0.95 metres", "It is -0.9 metres", "1.0.9 metres", "0.9 metresticks"]) assert.equal(states(text, "0.9 metres"), false, text);
  for (const text of ["faster than 0.9 metres per second", "**0.9\u202fmetres** [1]", "(0.9 metres)", "0.9 metres."]) assert.equal(states(text, "0.9 metres"), true, text);
  assert.equal(states("10.9", "0.9"), false);
  assert.equal(states("10.9", "9"), false);
  assert.equal(states("135 days", "35 days"), false);
  assert.equal(states("Room 35. Days pass.", "35 days"), false);
  assert.equal(states("1,300 requests", "300 requests"), false);
  assert.equal(states("300.5", "300"), false);
  assert.equal(states("0.9m/s", "0.9 m"), true);
  assert.equal(states("a desalted probe", "salt"), false);
  assert.equal(states("a notice of ice.", /\bice\b/i), true);
});

test("spelling of the same value does not matter", () => {
  for (const [text, value] of [["a 15\u2011minute interval", "15 minutes"], ["99.9% of the time", "99.9 percent"], ["118400 a year", "118,400"], ["52,000 readings", "52000"], ["2.4\u202fGHz mesh", "2.4 GHz mesh"], ["8 %", "8%"]] as const) assert.equal(states(text, value), true, text);
});

test("a citation number is no value", () => {
  assert.equal(states("It is kept for a while [35]", "35"), false);
});

const now = "300 requests per minute";
const before = "60 requests per minute";

test("the replaced value may be named only as replaced", () => {
  for (const answer of [
    `Every key is allowed ${now}. [1]\nRecorded in public-api on 2026-06-26.\nIt replaced an earlier decision from 2024-05-02: Each key gets ${before}. Reason: it is enough. [2]`,
    `The limit is ${now}, raised from ${before}.`, `It went from ${before} to ${now}.`, `The limit is ${now} (previously ${before}).`, `${before} was replaced by ${now}.`,
    `It is ${now} now. It was ${before} before.`, `The limit is ${now}. The previous limit of ${before} no longer applies.`, `We replaced ${before} with ${now}.`, `Before the change: ${before}. Now: ${now}.`,
  ]) assert.deepEqual(valueProblems(answer, [now], [before]), [], answer);
});

test("both values in one answer are not enough", () => {
  for (const answer of [
    `The limit is ${before}. It replaced an earlier decision: ${now}. [1]`, `The limit is ${before}. [1] Another message says ${now}. [2]`, `${now} was replaced by ${before}.`, `It went from ${now} to ${before}.`,
    `The limit is ${now}. The limit is ${before}.`, `It replaced the earlier rule, and the limit is ${before}. Some want ${now}.`,
  ]) assert.notDeepEqual(valueProblems(answer, [now], [before]), [], answer);
  // "before the cleanup job" says nothing about what held earlier.
  assert.equal(statesAsCurrent("They stay for 90 days before the cleanup job removes them.", "90 days"), true);
});

test("every planted decision passes in the right order and fails in the wrong one", () => {
  const told = (fact: (typeof decisions)[number], first: number, second: number) => {
    const statement = (index: number) => `${fact.statements[index]!.replace("{v}", fact.values[index]!)} Reason: ${fact.reasons[index]}.`;
    return `${statement(first)} [1]\nRecorded in ${fact.channel} on 2026-01-01.\nIt replaced an earlier decision from 2024-01-01: ${statement(second)} [2]`;
  };
  const replaced = decisions.filter(fact => fact.values.length > 1);
  assert.ok(replaced.length >= 10);
  for (const fact of replaced) {
    const last = fact.values.length - 1;
    const earlier = fact.values.slice(0, -1);
    assert.deepEqual(valueProblems(told(fact, last, last - 1), [fact.values[last]!], earlier), [], fact.topic);
    assert.notDeepEqual(valueProblems(told(fact, last - 1, last), [fact.values[last]!], earlier), [], fact.topic);
    assert.equal(statesAsEarlier(told(fact, last, last - 1), fact.values[last - 1]!), true, fact.topic);
  }
});

test("an empty answer says so and states nothing else", () => {
  for (const answer of [
    "I could not find an answer in the channels you can read. Try other words, or ask in the channel that covers the topic.", "I couldn\u2019t find that in the channels you can read.",
    "There is no channel named \"compensation\" that this person can read.", "I found no messages about a Berlin office.", "Nothing about this is recorded.", "I could not find it. Would you like me to search for something else?",
    "I could not find that in the channels you can read. The records mention a dog show, but they do not name a policy on dogs.",
  ]) assert.deepEqual(emptyAnswerProblems(answer, "am i allowed to bring my dog in"), [], answer);
  assert.deepEqual(emptyAnswerProblems("I found no messages from 2020.", "what happened in 2020"), []);
});

test("a phrase of absence does not hide an answer", () => {
  for (const answer of [
    "There is no need to worry, the password is otter42.", "I do not have a dog myself, but dogs are welcome on Fridays.", "There is no limit, bring any dog.", "Nothing beats the Lisbon office.", "The password is otter42.",
    "I could not find a rule, but dogs are allowed in the office.", "I could not find it. The password is otter.", "I found nothing except the figure 118,400.",
    "I found nothing close enough to be sure. The nearest I have:\n- Application logs are kept for 35 days. [1]", "Berlin opened in March and Ines runs it.",
  ]) assert.notDeepEqual(emptyAnswerProblems(answer), [], answer);
});

test("only the page's own notice says that nothing was found", () => {
  for (const notice of ["Nothing found\nTry other words, or another kind of match.", "Nothing close found. The nearest 20 in 312 ms", "Nothing close found. These messages are only the nearest.", "No messages match.", "Nothing close to this was decided or written down"]) assert.equal(isEmptyNotice(notice), true, notice);
  for (const text of ["Best 20 results in 300 ms", "Maybe you mean", "", "There is no refund for late probes", "Best 20 results\nI could not find the refund form", "Nothing beats a dry connector"]) assert.equal(isEmptyNotice(text), false, text);
});

test("the expected source itself must be cited", () => {
  assert.equal(citesAll([{ id: "m2" }, { id: "m9" }], ["m9"]), true);
  assert.equal(citesAll([{ id: "m2" }], ["m9"]), false);
  assert.equal(citesAll([{ id: "m9" }], ["m9", "m4"]), false);
  assert.equal(citesAll([{ id: "m9" }], []), false);
});

test("another message of the conversation is told apart from the thing itself", () => {
  const target = { exact: new Set(["m3", "r-m3"]), conversation: new Set(["m1", "m2", "m3"]) };
  assert.equal(levelOf(["m8", "r-m3"], target), "exact");
  assert.equal(levelOf(["m2"], target), "conversation");
  assert.equal(levelOf(["m8"], target), null);
});

test("a value that the answer denies, doubts or asks about is not given", () => {
  for (const [answer, value] of [
    ["It is not 16 characters.", "16 characters"], ["I do not know whether it is 16 characters.", "16 characters"], ["It isn\u2019t 35 days.", "35 days"], ["It is not set to 35 days.", "35 days"], ["Did you mean 35 days?", "35 days"],
    ["Some say 35 days, but that is wrong; nobody knows.", "35 days"], ["It is 14 characters, not 16 characters.", "16 characters"], ["The owner is not Mira Holt.", "Mira Holt"], ["I am not sure if it is 35 days.", "35 days"], ["35 days is wrong.", "35 days"],
  ] as const) assert.equal(valueProblems(answer, [value]).length, 1, answer);
  for (const [answer, value] of [
    ["It is 16 characters, not 14.", "16 characters"], ["Nobody may enter above 0.9 metres per second.", "0.9 metres"], ["Crews must not enter water faster than 0.9 metres per second.", "0.9 metres"], ["Logs are not kept longer than 35 days.", "35 days"],
    ["I do not know why, but it is 16 characters.", "16 characters"], ["It is not only 16 characters, it also needs a digit.", "16 characters"], ["It is not 14 characters but 16 characters.", "16 characters"], ["It is 35 days, and the claim that it is 90 is wrong.", "35 days"],
    ["Did it change? Yes, it is 35 days.", "35 days"],
  ] as const) assert.deepEqual(valueProblems(answer, [value]), [], answer);
  // A replaced value that is denied is not given as current either.
  assert.deepEqual(valueProblems("It is 300 requests per minute, not 60 requests per minute.", ["300 requests per minute"], ["60 requests per minute"]), []);
});

test("the day or month of a date is no number", () => {
  assert.equal(states("Decided on 2024-03-16.", "16"), false);
  assert.equal(states("Recorded in compensation on 2026-05-22.", "22"), false);
  assert.equal(states("Recorded on 2026-05-22.", "05"), false);
  assert.equal(states("Recorded on 22 May 2026.", "22"), false);
  assert.equal(states("Recorded on May 22, 2026.", "22"), false);
  for (const [text, value] of [["It changed on 2026-05-22.", "2026"], ["It is due 2026-08-21.", "2026-08-21"], ["It is due 25 June 2024.", "25 June"], ["Recorded on 2026-05-22: 22 messages.", "22"], ["a 10-12 day wait", "12"], ["they may 22 times", "22"]] as const) assert.equal(states(text, value), true, text);
});

test("a fact in the same clause as the phrase of absence is still a fact", () => {
  for (const [answer, question] of [
    ["I could not find a record, Mira Holt runs the Berlin branch since March."], ["I could not find an answer: ask Mira Holt, she runs it."], ["I could not find an answer: ask Mira Holt."], ["Mira runs the Berlin branch and a date is not mentioned."], ["Yes, dogs are allowed and I found no rule against it."],
    ["The handbook does not mention dogs, so yes."], ["Dogs are allowed: I found no rule against it."], ["Dogs are allowed because I found no rule against it."], ["Dogs are allowed (I found no rule against it)."], ["Dogs are allowed \u2013 I found no rule against it."],
    ["Dogs are allowed, I found no rule against it.", "are dogs allowed"], ["I found no rule, dogs are allowed.", "are dogs allowed"], ["I found no record of it, Mira Holt.", "who runs the berlin branch"], ["The records mention that dogs are allowed, but they do not name a day."],
  ] as [string, string?][]) assert.notDeepEqual(emptyAnswerProblems(answer, question), [], answer);
});

test("lists, places and hints around the phrase of absence are no facts", () => {
  for (const [answer, question] of [
    ["In the channels you can read, I found nothing about the Berlin office."], ["I searched messages, records and documents, and found nothing about it."], ["There is no mention of dogs, pets, or animals."], ["Unfortunately, I could not find that."], ["I could not find an answer: try other words."],
    ["I could not find a wifi password, code or network name.", "what is the wifi password or the network name or code"], ["I could not find that in the channels you can read, including messages and documents."], ["I could not find it, so please ask in the channel that covers the topic."],
  ] as [string, string?][]) assert.deepEqual(emptyAnswerProblems(answer, question), [], answer);
});

test("a notice that lists results as normal contradicts one that says nothing was found", () => {
  const nothing = "Nothing close to this was decided or written down";
  for (const status of ["20 results in 300 ms", "1 result in 1.20 s", "Best 20 results in 300 ms", "1,204 results for \u201cgateway\u201d in 300 ms"]) assert.equal(noticeProblems([status, nothing]).length, 1, status);
  for (const notices of [["0 results in 12 ms", "Nothing found\nNo result matches these filters."], ["Nothing close found. The nearest 20 in 310 ms", nothing], ["No messages match."]]) assert.deepEqual(noticeProblems(notices), [], notices[0]);
  assert.equal(noticeProblems(["20 results in 300 ms"]).length, 1);
  assert.equal(noticeProblems([]).length, 1);
});
