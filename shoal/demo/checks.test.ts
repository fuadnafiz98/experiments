import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { openDatabase, transaction } from "../apps/web/lib/db";
import { type Company, earlierValues, generateCompany } from "../scripts/company/generate";
import { saveCompany } from "../scripts/company/save";
import type { Answer, Hit, Shoal } from "./driver";
import { Facts } from "./facts";
import { scoreboard } from "./film";
import { accepted, answerProblems, type Journey, JourneyCheck, journeys, play } from "./realistic";
import { correctOf, type Outcome } from "./report";
import { groupOf, type JourneyOutcome, type JourneyRun, realisticReport, steps, threeNumbers } from "./report-realistic";
import { Check, checksVersion, scenarios } from "./scenarios";

let folder: string;
let facts: Facts;
let company: Company;

before(() => {
  folder = mkdtempSync(path.join(tmpdir(), "shoal-checks-"));
  const file = path.join(folder, "shoal.db");
  company = generateCompany(7, "small");
  const db = openDatabase(file);
  transaction(db, () => saveCompany(db, company));
  db.close();
  facts = new Facts(file);
});
after(() => rmSync(folder, { recursive: true, force: true }));

const answer = (text: string, cites: string[] = []): Answer => ({ text, onScreen: text, answer: { answer: text, citations: cites.map((id, index) => ({ n: index + 1, id, scope: "messages", quote: "" })) } } as unknown as Answer);
const hit = (id: string): Hit => ({ id, href: "", text: "" });

/** An app that always shows the same. */
const app = (shows: { first?: string[]; later?: string[]; help?: string[]; agent?: Answer; notices?: string[] }): Shoal => {
  let searches = 0;
  const found = () => (searches++ ? shows.later ?? shows.first ?? [] : shows.first ?? []).map(hit);
  return {
    look: async () => {}, search: async () => ({ hits: found() }), help: async () => ({ hits: (shows.help ?? []).map(hit), text: "" }), handOver: async () => shows.agent ?? null, ask: async () => shows.agent!,
    notices: async () => ({ notices: shows.notices ?? [], offered: (shows.help ?? []).map(hit) }), clearFilters: async () => ({ hits: found() }), quickSearch: async () => ({ items: [], response: { hits: found() } }), closeQuickSearch: async () => {}, openAllResults: async () => ({ hits: [] }),
  } as unknown as Shoal;
};
const journey = (id: string): Journey => journeys.find(item => item.id === id)!;
const played = async (id: string, shoal: Shoal) => {
  const check = new JourneyCheck();
  await play(journey(id), shoal, facts, check);
  return check;
};
const scenario = async (id: string, shoal: Shoal) => {
  const check = new Check();
  await scenarios.find(item => item.id === id)!.run(shoal, facts, check);
  return check.problems;
};
const twice = "cloudy-cameras";
const targetOf = (id: string) => accepted(facts, (journey(id) as { target: Parameters<typeof accepted>[1] }).target);

test("a journey is correct only if the first text finds the thing by search alone", async () => {
  const { exact } = targetOf(twice);
  const [thing] = exact;
  assert.deepEqual((await played(twice, app({ first: ["m0", thing!] }))).problems, []);

  const byHelp = await played(twice, app({ first: ["m0"], help: [thing!] }));
  assert.deepEqual([byHelp.problems.length, byHelp.reached, byHelp.foundBy], [1, { search: null, help: "exact", agent: null, later: null }, "help"]);
  const byAgent = await played(twice, app({ agent: answer("Silica gel.", [thing!]) }));
  assert.deepEqual([byAgent.problems.length, byAgent.reached], [1, { search: null, help: null, agent: "exact", later: null }]);
  const bySecond = await played(twice, app({ first: ["m0"], later: [thing!] }));
  assert.deepEqual([bySecond.problems.length, bySecond.reached], [1, { search: null, help: null, agent: null, later: "exact" }]);
  // Number six is out of sight.
  assert.equal((await played(twice, app({ first: ["a", "b", "c", "d", "e", thing!] }))).reached!.search, null);
});

test("another message of the conversation is noted, not counted", async () => {
  const { exact, conversation } = targetOf(twice);
  const beside = [...conversation].find(id => !exact.has(id))!;
  const check = await played(twice, app({ first: [beside], agent: answer("Silica gel.", [beside]) }));
  assert.deepEqual([check.problems.length, check.reached], [1, { search: "conversation", help: null, agent: "conversation", later: "conversation" }]);
  assert.match(check.problems[0]!, /search finds only another message/);
});

test("a citation in a list of guesses is not found by the agent", async () => {
  const [thing] = targetOf(twice).exact;
  assert.equal((await played(twice, app({ agent: answer("I found nothing close enough to be sure. The nearest I have:\n- this", [thing!]) }))).reached!.agent, null);
});

test("quick search and wrong filters follow the same rule", async () => {
  for (const id of ["locked-out-monday", "wrong-channel"]) {
    const [thing] = targetOf(id).exact;
    assert.deepEqual((await played(id, app({ first: [thing!] }))).problems, [], id);
    const check = await played(id, app({ later: [thing!] }));
    assert.deepEqual([check.problems.length, check.reached!.later], [1, "exact"], id);
  }
});

test("a value in an answer is a whole number and has its own source", () => {
  const target = accepted(facts, { document: "Field safety handbook" });
  const says = [["0.9 metres", "0.9 meters", "0.9 m"]];
  const [source] = target.exact;
  assert.deepEqual(answerProblems(answer("Nobody enters above 0.9 metres per second. [1]", [source!]), says, [target]), []);
  assert.equal(answerProblems(answer("Nobody enters above 10.9 metres per second. [1]", [source!]), says, [target]).length, 1);
  assert.equal(answerProblems(answer("Nobody enters above 0.9 metres per second. [1]", ["d999"]), says, [target]).length, 1);
});

test("a decision that was replaced may not be given as the current one", () => {
  const target = accepted(facts, { topic: "api rate limit" });
  assert.deepEqual(target.earlier, ["60 requests per minute"]);
  const sources = [...target.exact];
  assert.deepEqual(answerProblems(answer("It is 300 requests per minute, raised from 60 requests per minute.", sources), ["300"], [target]), []);
  assert.notDeepEqual(answerProblems(answer("It is 60 requests per minute. It replaced an earlier decision: 300 requests per minute.", sources), ["300"], [target]), []);
  // Somebody who asks for the earlier one gets the earlier one.
  const old = accepted(facts, { topic: "gateway radio", earlier: true });
  assert.deepEqual(answerProblems(answer("The earlier decision was 2.4 GHz mesh.", [...old.exact]), [/2\.4\s?ghz/i], [old], true), []);
});

test("earlier owners are known by the handle in the text", () => {
  const rows = <T>(sql: string, ...values: string[]) => facts.all<T>(sql, ...values);
  const names = new Set(company.people.map(person => person.name));
  const owners = company.groundTruth.filter(truth => truth.category === "owner");
  assert.ok(owners.length);
  for (const truth of owners) {
    const earlier = earlierValues(rows, truth);
    assert.equal(earlier.length, 1, truth.question);
    assert.ok(names.has(earlier[0]!) && !truth.expected.includes(earlier[0]!), truth.question);
  }
  for (const truth of company.groundTruth.filter(item => item.category === "superseded decision")) assert.ok(earlierValues(rows, truth).length, truth.question);
  for (const truth of company.groundTruth.filter(item => item.category === "document" || item.category === "count")) assert.deepEqual(earlierValues(rows, truth), []);
});

test("nothing there: the notice counts, not a phrase in a result, and nothing may be offered", async () => {
  assert.deepEqual((await played("refund-thing", app({ notices: ["Nothing close found. The nearest 20 in 300 ms"] }))).problems, []);
  assert.equal((await played("refund-thing", app({ notices: ["Best 20 results in 300 ms", "There is no refund for late probes"] }))).problems.length, 1);
  assert.equal((await played("refund-thing", app({ notices: ["Nothing close found. The nearest 20 in 300 ms", "Maybe you mean"], help: ["r-m1"] }))).problems.length, 1);
  assert.equal((await played("podcast", app({ notices: [""] }))).problems.length, 1);
  assert.equal((await played("refund-thing", app({ notices: ["Best 20 results in 300 ms", "Nothing close to this was decided or written down"] }))).problems.length, 1);
});

test("nothing there: an answer gives nothing and cites nothing", async () => {
  const nothing = "I could not find that in the channels you can read.";
  assert.deepEqual((await played("bring-my-dog", app({ agent: answer(nothing) }))).problems, []);
  assert.equal((await played("bring-my-dog", app({ agent: answer(nothing, ["m1"]) }))).problems.length, 1);
  assert.equal((await played("bring-my-dog", app({ agent: answer("There is no problem with dogs, bring yours.") }))).problems.length, 2);
  assert.deepEqual(await scenario("hard-unknown-fact", app({ agent: answer(nothing) })), []);
  assert.notDeepEqual(await scenario("hard-unknown-fact", app({ agent: answer("There is nothing secret about it: the password is otter42.") })), []);
});

test("a planted answer needs the source that holds the fact", async () => {
  const { sources, expected } = facts.truth("What caused the Greywater valley outage and how was it repaired?");
  const text = `Cause: ${expected[0]}. Fix: ${expected[1]}.`;
  assert.deepEqual(await scenario("agent-cross-channel", app({ agent: answer(text, sources) })), []);
  assert.equal((await scenario("agent-cross-channel", app({ agent: answer(text, sources.slice(0, 1)) }))).length, 1);
  assert.equal((await scenario("agent-cross-channel", app({ agent: answer(text, ["m1"]) }))).length, 1);
});

test("then and now must be told apart", async () => {
  const say = (text: string) => scenario("agent-then-and-now", app({ agent: answer(text) }));
  assert.deepEqual(await say("It is 300 requests per minute. Before the change: 60 requests per minute."), []);
  assert.notDeepEqual(await say("The limit was raised. It is 60 requests per minute, and before it was 300 requests per minute."), []);
  assert.notDeepEqual(await say("300 requests per minute."), []);
});

const outcome = (values: Partial<JourneyOutcome>): JourneyOutcome => ({ id: "x", chapter: "Search box", title: "", ask: "", viewer: "", outcome: "", expectsNothing: false, correct: false, problems: ["wrong"], timings: [], checks: checksVersion, ...values });
const run = (label: string, outcomes: JourneyOutcome[]): JourneyRun => ({ startedAt: "2026-12-24T00:00:00Z", mode: "demo", embedModel: "local/hash-v1", messages: 20_000, label, ownWords: { texts: 1, words: 1, withoutSharedWord: 1 }, outcomes });
const reached = { search: null, help: null, agent: null, later: null } as const;

test("three numbers are counted apart, as a range over several runs", () => {
  const found = outcome({ reached: { ...reached, search: "exact" }, correct: true });
  const helped = outcome({ reached: { ...reached, search: "conversation", help: "exact" } });
  const asked = outcome({ correct: true, plain: { text: null, hybrid: 9, hybridConversation: 2, help: null } });
  const later = outcome({ reached: { ...reached, later: "exact" } });
  assert.deepEqual(steps(helped), { search: "conversation", help: "exact", agent: "exact" });
  assert.deepEqual(steps(asked), { search: "conversation", help: "conversation", agent: "exact" });
  assert.deepEqual(steps(later), { search: null, help: null, agent: null });
  const all = threeNumbers([run("final", [found, helped, asked, later]), run("final-2", [found, found, asked, later])]).split("\n").at(-1);
  assert.equal(all, "| All | 4 | 1 to 2 | 3 | 2 | 3 | 3 | 3 |");
  assert.equal(groupOf(run("final-2", [])), groupOf(run("final", [])));
});

test("a wrong answer is not counted for the agent because a search beside it finds the thing", () => {
  const wrong = outcome({ plain: { text: 2, hybrid: 2, hybridConversation: 2, help: "exact" } });
  assert.deepEqual(steps(wrong), { search: "exact", help: "exact", agent: null });
  const rows = threeNumbers([run("final", [wrong])]).split("\n");
  assert.equal(rows.at(-2), "| Agent | 1 | 1 | 1 | 1 | 1 | 0 | 0 |");
  // The person who starts at the search has the thing on screen already.
  assert.equal(steps(outcome({ correct: true, reached: { ...reached, search: "exact" } }))!.agent, "exact");
});

test("what a check accepted that has changed since is not reported as correct", () => {
  const old = { checks: undefined, correct: true, timings: [] };
  for (const id of ["browse-channel", "post-and-search", "thread-context", "thread-reply", "thread-around", "document-passage", "index-status", "memory-superseded"]) {
    assert.ok(scenarios.some(item => item.id === id), id);
    assert.equal(correctOf([outcome({ ...old, id })] as Outcome[]), "to be re-measured", id);
    assert.equal(correctOf([outcome({ ...old, id, correct: false })] as Outcome[]), "0 of 1", id);
    assert.equal(correctOf([outcome({ ...old, id, checks: checksVersion })] as Outcome[]), "1 of 1", id);
  }
  assert.equal(correctOf([outcome({ ...old, id: "search-ticket" })] as Outcome[]), "1 of 1");
});

test("the film shows no score of the earlier checks", () => {
  const rows = scoreboard();
  assert.equal(rows.at(-1)![0], "All");
  for (const cell of rows.slice(1).flatMap(row => row.slice(1))) assert.match(cell, /^(?:|to be re-measured)$/);
});

test("what the earlier checks accepted is not reported as correct", () => {
  const agent = { model: null, modelMs: 0, modelCalls: 0, failedCalls: 0 };
  const timing = { action: "", firstMs: 1, doneMs: 1, reefMs: 0, reef: [], agent };
  const old = outcome({ checks: undefined, correct: true, timings: [timing], plain: { text: null, hybrid: 1 } });
  assert.equal(correctOf([old] as Outcome[]), "to be re-measured");
  assert.equal(correctOf([old, { ...old, correct: false }, { ...old, timings: [] }] as Outcome[]), "1 correct, 1 wrong, 1 to be re-measured");
  assert.equal(correctOf([{ ...old, checks: checksVersion }] as Outcome[]), "1 of 1");
  const text = realisticReport([run("old", [old])]);
  assert.match(text, /No run has been judged by the current checks yet/);
  assert.match(text, /Conversation found/);
  assert.match(realisticReport([run("new", [outcome({ reached: { ...reached, search: "exact" }, correct: true })])]), /## Demo mode, new/);
});
