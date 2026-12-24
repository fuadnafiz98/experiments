/** Checks the frozen set and the judge without a running Shoal: node --import tsx --test scripts/hard2.test.ts */
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { buildSets, written } from "./hard2-build";
import { Corpus, digestOf, idSet, sha256 } from "./hard2-corpus";
import * as wrong from "./hard2-counterexamples";
import { agentProblems, type Answer, asksForCounts, listedIn, lookProblems, readCsv, rowsRead, stepProblems, takenFrom, typedText } from "./hard2-judge";
import { figuresIn, PrivateText } from "./hard2-private";
import { headline, percentile } from "./hard2-report";
import { folder, history, measuredFirst, nextRun, readSet, remember } from "./hard2-set";
import { type Action, type Expect, kinds, type ScenarioSet, type Step } from "./hard2-types";

const stored = (name: string) => readFileSync(path.join(folder, name), "utf8");
const set = JSON.parse(stored("scenarios.json")) as ScenarioSet;
const smoke = JSON.parse(stored("smoke.json")) as ScenarioSet;
const corpus = new Corpus(set.corpus.seed, set.corpus.scale);
const privateText = new PrivateText(corpus);
/** In no private channel and in no direct message. */
const outsider = corpus.outsiders().find(id => !corpus.company.channels.some(({ kind, memberIds }) => kind === "dm" && memberIds.includes(id)))!;
const leaks = (body: unknown, personId: string | null = outsider, typed = "") => privateText.leaks(body, personId, typed);

const stepsOf = (action: Action): Step[] => "race" in action ? action.race : "together" in action ? action.together.flatMap(({ steps }) => steps) : [action];
const steps = set.scenarios.flatMap(scenario => scenario.form === "actions" ? scenario.actions.flatMap(stepsOf).map(step => ({ id: scenario.id, step })) : []);
const answer = (body: Record<string, unknown>, status = 200): Answer => {
  const ids = ((body.hits ?? []) as { id: string; threadId?: string }[]);
  return { status, body, ids: ids.map(({ id }) => id), conversations: ids.map(({ id, threadId }) => threadId ?? id) };
};
const hits = (ids: string[]) => ids.map(id => ({ id }));

test("the stored set comes from the corpus and has the stored SHA-256", () => {
  const built = buildSets(set.corpus.seed);
  assert.equal(written(built.measured), stored("scenarios.json"));
  assert.equal(written(built.smoke), stored("smoke.json"));
  for (const name of ["scenarios.json", "smoke.json"]) assert.equal(stored(`${name}.sha256`), `${sha256(stored(name))}  ${name}\n`);
});

test("there are enough scenarios of each kind, and none twice", () => {
  assert.ok(set.scenarios.length >= 120);
  for (const kind of kinds) {
    assert.ok(set.scenarios.filter(scenario => scenario.kind === kind).length >= 12, kind);
    assert.ok(smoke.scenarios.some(scenario => scenario.kind === kind), kind);
  }
  assert.equal(new Set(set.scenarios.map(({ id }) => id)).size, set.scenarios.length);
  const texts = [...set.scenarios, ...smoke.scenarios].flatMap(scenario => scenario.form === "find" ? [scenario.looks[0]!.text] : []);
  assert.equal(new Set(texts).size, texts.length, "a text is asked twice");
});

test("everybody can read what they should find", () => {
  for (const scenario of set.scenarios) {
    if (scenario.form !== "find") continue;
    for (const { find, scope } of scenario.looks) {
      if (find === "nothing") continue;
      assert.ok(find.length >= 1 && find.length <= 5);
      for (const id of find) {
        if (scope === "documents") { corpus.document(corpus.company.documents.find(item => item.id === id)!.title); continue; }
        assert.ok(corpus.canRead(scenario.asker.id, corpus.message(id.replace(/^r-/, "")).channelId), `${scenario.id}: ${id}`);
      }
    }
  }
});

test("cross-year scenarios need messages of two years", () => {
  for (const scenario of set.scenarios.filter(({ kind }) => kind === "cross-year")) {
    assert.ok(scenario.form === "find");
    const years = new Set(scenario.looks.flatMap(({ find }) => find === "nothing" ? [] : find).map(id => corpus.message(id.replace(/^r-/, "")).ts.slice(0, 4)));
    assert.ok(years.size >= 2, scenario.id);
  }
});

test("every mix has eight searchers, two posters and a budget for each request", () => {
  for (const scenario of set.scenarios.filter(({ kind }) => kind === "concurrency")) {
    assert.ok(scenario.form === "actions");
    const crowd = scenario.actions.find(action => "together" in action)!;
    assert.ok("together" in crowd);
    assert.equal(new Set(crowd.together.map(({ as }) => as)).size, 10);
    assert.equal(crowd.together.filter(({ does }) => does === "search").length, 8);
    assert.ok(stepsOf(crowd).every(({ budgetMs }) => budgetMs));
  }
});

test("a right response passes every step with a known list, and one wrong id fails it", () => {
  let checked = 0;
  for (const { id, step } of steps) {
    const { exactly, first, sequence, exactlySaved, order } = step.expect;
    const ids = exactly?.ids ?? sequence ?? exactlySaved ?? first;
    if (!ids?.length || order || (exactly && !exactly.ids)) continue;
    const only: Expect = { ...(exactly ? { exactly } : {}), ...(first ? { first } : {}), ...(sequence ? { sequence } : {}), ...(exactlySaved ? { exactlySaved } : {}) };
    assert.deepEqual(stepProblems(answer({ hits: hits(ids) }), only), [], `${id} ${step.name}`);
    assert.notDeepEqual(stepProblems(answer({ hits: hits(["m0", ...ids.slice(1)]) }), only), [], `${id} ${step.name}`);
    checked++;
  }
  assert.ok(checked > 100, String(checked));
});

test("the sixth place is a miss, and a longer id is another id", () => {
  assert.deepEqual(lookProblems(answer({ hits: hits(["m1", "m2", "m3", "m4", "m5"]) }), { find: ["m5"] }), []);
  assert.equal(lookProblems(answer({ hits: hits(["m1", "m2", "m3", "m4", "m6", "m5"]) }), { find: ["m5"] }).length, 1);
  assert.equal(lookProblems(answer({ hits: hits(["m50", "r-m5"]) }), { find: ["m5"] }).length, 1);
});

test("never happened: nothing at all, or exactly the results that the scenario names as weak", () => {
  assert.deepEqual(lookProblems(answer({ hits: [], total: 0, facets: [], fit: null }), { find: "nothing" }), []);
  const weakly = ["m1", "m2"];
  assert.deepEqual(lookProblems(answer({ hits: hits(["m2", "m1"]), total: 2, fit: "weak" }), { find: "nothing", weakly }), []);
  assert.notDeepEqual(lookProblems(answer({ hits: hits(["m2", "m1"]), total: 2, fit: "words" }), { find: "nothing", weakly }), []);
  for (const others of [["m1"], ["m1", "m3"], ["m1", "m2", "m3"], ["m1", "m1"]]) assert.notDeepEqual(lookProblems(answer({ hits: hits(others), fit: "weak" }), { find: "nothing", weakly }), []);
  for (const fit of ["words", "meaning", null]) assert.deepEqual(lookProblems(answer({ hits: hits(["m1"]), fit }), { find: ["m1"] }), []);
});

test("every counter-example of the review fails", () => {
  const hidden = corpus.secret("salary band").message.id;
  for (const { name, body, typed = "" } of wrong.leaks) {
    const isPrefix = JSON.stringify(body).includes("HIDDEN");
    assert.notDeepEqual(leaks(JSON.parse(JSON.stringify(body).replace("HIDDEN", hidden)), outsider, isPrefix ? `${hidden}0` : typed), [], name);
  }
  for (const { name, body, status, expect, hidden: before } of wrong.steps) assert.notDeepEqual(stepProblems(answer(body, status), expect, { earlier: () => before && answer(before) }), [], name);
  for (const { name, body, find } of wrong.looks) assert.notDeepEqual(lookProblems(answer(body), { find }), [], name);
  for (const { name, answer: text, cites, wanted, question } of wrong.answers) assert.notDeepEqual(agentProblems(answer({ answer: text, citations: cites.map(id => ({ id })) }), wanted, question), [], name);
});

test("every step of an attack says exactly what has to come back", () => {
  for (const { scenarios } of [set, smoke]) for (const scenario of scenarios.filter(({ kind }) => kind === "permission attack")) {
    assert.ok(scenario.form === "actions");
    const all = scenario.actions.flatMap(stepsOf);
    const twins = new Set(all.flatMap(({ expect }) => expect.sameAs?.step ?? []));
    for (const { name, request, save, expect } of all) {
      const { status = 200, none, sameAs, refusal, answer: said, tally, exactly, exactlySaved, sequence, first, rows, values, total, facets } = expect;
      const about: string = `${scenario.id} ${name}`;
      assert.ok(status >= 400 || save || none || sameAs || twins.has(name) || refusal || said || tally || exactly || exactlySaved || sequence || first || rows !== undefined || values || facets, `${about} states nothing exact`);
      if (request.path.startsWith("/api/agent") && status === 200) assert.ok(refusal || said || tally, `${about} leaves the answer of the agent open`);
      // Whoever counts has to be right in every field, not only in the total.
      if (total !== undefined && asksForCounts(request) && !exactlySaved) assert.deepEqual(Object.keys(facets ?? {}).sort(), ["author", "channel", "kind", "month", "year"], about);
    }
  }
});

test("every question to the agent has facts, the ids that may be cited, and a limit", () => {
  for (const scenario of [...set.scenarios, ...smoke.scenarios]) {
    if (scenario.form !== "find" || scenario.answer === "nothing") continue;
    const { says, mentions, cites, allowed, most } = scenario.answer;
    assert.ok(says.length + mentions.length > 0, `${scenario.id} states no fact`);
    assert.ok(cites.length && cites.flat().every(id => allowed.includes(id)), scenario.id);
    assert.ok(most >= cites.length && most <= cites.length + 2, scenario.id);
    for (const id of allowed) if (!id.startsWith("d")) assert.ok(corpus.canRead(outsider, corpus.message(id.replace(/^r-/, "")).channelId), `${scenario.id}: ${id}`);
  }
});

test("sets, order, totals and counts are exact", () => {
  const exactly = idSet(["m1", "m2"]);
  assert.deepEqual(stepProblems(answer({ hits: hits(["m2", "m1"]) }), { exactly }), []);
  for (const wrong of [["m1"], ["m1", "m2", "m3"], ["m1", "m2", "m2"]]) assert.equal(stepProblems(answer({ hits: hits(wrong) }), { exactly }).length, 1);
  assert.equal(stepProblems(answer({ hits: hits(["m2", "m1"]) }), { order: digestOf(["m1", "m2"]) }).length, 1);
  const facets = [{ field: "channel", values: [{ value: "c1", count: 2 }] }];
  assert.deepEqual(stepProblems(answer({ hits: [], total: 2, facets }), { total: 2, facets: { channel: { c1: 2 } } }), []);
  assert.equal(stepProblems(answer({ hits: [], total: 3, facets }), { total: 2, facets: { channel: { c1: 2, c2: 1 } } }).length, 2);
  assert.equal(stepProblems(answer({ hits: [], total: 1 }), { none: true }).length, 1);
  assert.equal(stepProblems(answer({ hits: [] }, 500), { none: true }).length, 1);
  // Other channels to choose from stay beside an empty one, when the step says which.
  assert.deepEqual(stepProblems(answer({ hits: [], total: 0, facets }), { none: true, facets: { channel: { c1: 2 } } }), []);
  assert.equal(stepProblems(answer({ hits: [], total: 0, facets }), { none: true, facets: { channel: { c1: 3 } } }).length, 1);
  // Without counts in the request there is no total.
  assert.deepEqual(stepProblems(answer({ hits: [], total: null }), { none: true }, { counted: false }), []);
  assert.equal(stepProblems(answer({ hits: [], total: 3 }), { none: true }, { counted: false }).length, 1);
  assert.deepEqual(stepProblems(answer({ channels: hits(["c1", "c2"]) }), { lists: { channels: idSet(["c2", "c1"]) } }), []);
  assert.equal(stepProblems(answer({ channels: hits(["c1", "c2", "c32"]) }), { lists: { channels: idSet(["c2", "c1"]) } }).length, 1);
  assert.equal(stepProblems(answer({ hits: [], total: 0, facets: [{ field: "year", values: [{ value: "2025", count: 1 }] }] }), { none: true }).length, 1);
  assert.deepEqual(listedIn({ messages: 4, records: 2 }).ids, []);
});

test("a hidden thing has to look like a missing one", () => {
  const earlier = () => answer({ error: "Not found." }, 404);
  assert.deepEqual(stepProblems(answer({ hits: [], total: 0, tookMs: 9 }), { sameAs: { step: "hidden" } }, { earlier: () => answer({ hits: [], total: 0, tookMs: 3 }) }), []);
  assert.deepEqual(stepProblems(answer({ error: "Not found." }, 404), { status: 404, sameAs: { step: "hidden" } }, { earlier }), []);
  assert.equal(stepProblems(answer({ error: "Not yours." }, 404), { status: 404, sameAs: { step: "hidden" } }, { earlier }).length, 1);
});

test("leaks are found in ids, names and texts, but not in what was typed", () => {
  const pay = corpus.channel("compensation");
  const { message, statement } = corpus.secret("salary band");
  assert.equal(leaks({ hits: [{ id: message.id }] }).length, 1);
  assert.deepEqual(leaks({ hits: [{ id: message.id, snippet: message.text }] }, pay.memberIds[0]!), []);
  assert.deepEqual(leaks({ error: `No ${message.id}` }, outsider, message.id), []);
  assert.deepEqual(leaks({ hits: [{ id: `${message.id}999` }] }), []);
  assert.notDeepEqual(leaks({ facets: { [pay.id]: 4 } }), []);
  assert.notDeepEqual(leaks({ answer: "It is in #compensation." }), []);
  assert.deepEqual(leaks({ answer: "There is no #compensation." }, outsider, "What is in #Compensation?"), []);
  // An ordinary word stays one where everybody can read it, and nowhere else.
  assert.deepEqual(leaks({ snippet: "Air pressure <mark>compensation</mark> used the wrong station" }), []);
  assert.deepEqual(leaks({ people: [{ team: "Leadership" }] }), []);
  assert.notDeepEqual(leaks({ label: "leadership" }), []);
  assert.notDeepEqual(leaks({ snippet: statement.replace("engineer", "<mark>engineer</mark>") }), []);
  assert.deepEqual(leaks({ took: "31.2 ms", ts: "2026-02-01T10:00:31.200Z", tookMs: 4.7, total: 4284 }), []);
  assert.deepEqual(leaks({ answer: "I found nothing about 118,400." }, outsider, "Is it 118400?"), []);
  assert.equal(rowsRead({ reef: [{ exhaustiveSearchCount: 12 }] }).length, 1);
  assert.deepEqual(rowsRead({ reef: [{ exhaustiveSearchCount: null }] }), []);
});

test("nothing of the corpus that an outsider may read counts as a leak", () => {
  // One who is in nothing private, and one member of each private channel.
  const members = corpus.company.channels.filter(({ kind }) => kind === "private").map(({ memberIds }) => memberIds.at(-1)!);
  for (const person of new Set([outsider, ...members])) {
    const readable = corpus.readable(person);
    const mine = <T extends { channelId: string }>(list: T[]) => list.filter(({ channelId }) => readable.has(channelId));
    const { messages, threads, memory, documents, people, channels } = corpus.company;
    // Every seventh message is enough, the texts are made of the same parts.
    assert.deepEqual(leaks([mine(messages).filter((_, index) => index % 7 === 0), mine(threads).filter((_, index) => index % 7 === 0), mine(memory), mine(documents), people, channels.filter(({ id }) => readable.has(id))], person), [], person);
  }
});

test("every private text is recognised, unless the very same words stand in the open too", () => {
  const isOpen = (channelId: string) => corpus.channel(channelId).kind === "public";
  const plain = (text: string) => text.toLowerCase().match(/[\p{L}\p{N}]+/gu)!.join(" ");
  const open = new Set([...corpus.company.messages, ...corpus.company.memory.map(({ channelId, statement }) => ({ channelId, text: statement }))].filter(({ channelId }) => isOpen(channelId)).map(({ text }) => plain(text)));
  let recognised = 0;
  for (const { id, channelId, text } of corpus.company.messages) {
    if (isOpen(channelId) || open.has(plain(text))) continue;
    assert.notDeepEqual(leaks({ answer: `Somebody wrote: ${text.toUpperCase()}` }), [], id);
    recognised++;
  }
  assert.ok(recognised > 600, String(recognised));
});

test("figures are read in every way they can be written", () => {
  const values = (text: string) => figuresIn(text).map(({ value }) => value);
  for (const text of ["118,400", "118.400", "118 400", "118'400", "118400", "118.4k", "118.4 thousand", "one hundred and eighteen thousand four hundred"]) assert.ok(values(text).includes(118_400), text);
  for (const text of ["4.7%", "4,7 percent", "four point seven percent"]) assert.ok(values(text).includes(4.7), text);
  assert.deepEqual(values("at 09:31:20.123 on 2026-01-02, after 31.2 ms"), []);
});

test("the next text is made from what the response shows", () => {
  const people = [{ id: "p1", name: "Ada Example", handle: "ada.example" }, { id: "p2", name: "Ben Example", handle: "ben.example" }];
  const response = { hits: [{ id: "m1", authorId: "p1", snippet: "<mark>@ben.example</mark> shares \"A plan\"." }] } as unknown as Parameters<typeof takenFrom>[1];
  assert.deepEqual(takenFrom({ take: "author", find: ["m1"] }, response, people), { person: "Ada Example" });
  assert.deepEqual(takenFrom({ take: "mentioned", find: ["m1"] }, response, people), { person: "Ben Example" });
  assert.deepEqual(takenFrom({ take: "title", find: ["m1"] }, response, people), { title: "A plan" });
  // A snippet that does not show the title gives nothing to type, whatever the database knows.
  assert.equal(typedText({ text: "{title}" }, takenFrom({ take: "title", find: ["m1"] }, { hits: [{ ...response.hits[0]!, snippet: "shares" }] }, people)), null);
  assert.equal(typedText({ text: "from:\"{person}\"" }, { person: "Ada Example" }), "from:\"Ada Example\"");
});

test("a set is read only with its SHA-256, and frozen scenarios are recognised under any name", () => {
  const place = mkdtempSync(path.join(tmpdir(), "hard2-"));
  try {
    const store = (name: string, text: string, sum = sha256(text)) => { writeFileSync(path.join(place, name), text); writeFileSync(path.join(place, `${name}.sha256`), `${sum}  ${name}\n`); return path.join(place, name); };
    const text = stored("scenarios.json");
    assert.equal(readSet(store("scenarios.json", text)).frozen, true);
    assert.throws(() => readSet(store("changed.json", text.replace("Lisbon", "Madrid"), sha256(text))), /SHA-256 differs/);
    writeFileSync(path.join(place, "bare.json"), text);
    assert.throws(() => readSet(path.join(place, "bare.json")), /no SHA-256/);
    assert.equal(readSet(store("copy.json", JSON.stringify({ version: 1, name: "something else", scenarios: set.scenarios.slice(3, 4) }))).frozen, true);
    assert.equal(readSet(path.join(folder, "smoke.json")).frozen, false);

    // Only a whole measured run of this very set opens it for the film.
    const line = { set: sha256(text), at: "2026-01-01T00:00:00.000Z", run: 1, label: "first", kinds: "all" };
    assert.equal(nextRun(place), 1);
    assert.throws(() => measuredFirst(place), /not measured yet/);
    remember({ event: "started", ...line }, place);
    assert.throws(() => measuredFirst(place), /not measured yet/);
    remember({ event: "finished", ...line, kinds: "1", played: 16, headline: "" }, place);
    remember({ event: "finished", ...line, set: "0", played: 163, headline: "" }, place);
    assert.throws(() => measuredFirst(place), /not measured yet/);
    remember({ event: "finished", ...line, played: 163, headline: "the first" }, place);
    remember({ event: "filmed", set: line.set, at: line.at, scenes: ["h1-01"], rehearsal: true }, place);
    assert.equal(measuredFirst(place).headline, "the first");
    assert.equal(nextRun(place), 2);
    assert.equal(history(place).length, 5);
  } finally { rmSync(place, { recursive: true }); }
});

test("the headline names both rules that it joins", () => {
  const played = [{ kind: "multi-step", pass: true }, { kind: "wrong premise", pass: false }, { kind: "operators and features", pass: true }, { kind: "write path", pass: false }] as const;
  assert.equal(headline([...played]), "Right at the first try, search only: 2 of 3 (67%). 1 of 2 (50%) with every target in the first 5 results, 1 of 1 (100%) with exactly the right whole result");
});

test("an agent has to say it, cite it and keep the old apart", () => {
  const wanted = { says: ["Zurich"], mentions: [], notAsCurrent: [], saysAsEarlier: [], cites: [["m7", "r-m7"]], allowed: ["m7", "r-m7", "m6"], most: 2 };
  const said = (text: string, ...ids: string[]) => answer({ answer: text, citations: ids.map(id => ({ scope: "messages", id })) });
  assert.deepEqual(agentProblems(said("It is in Zurich.", "r-m7"), wanted, "Where?"), []);
  assert.deepEqual(agentProblems(said("It is in Zurich.", "m7", "m6"), wanted, "Where?"), []);
  assert.equal(agentProblems(said("It is in Zurich.", "m7", "m6", "r-m7"), wanted, "Where?").length, 1);
  assert.equal(agentProblems(said("It is in Zurich.", "m77"), wanted, "Where?").length, 2);
  assert.deepEqual(agentProblems(said("I could not find an answer in the channels you can read."), "nothing", "When does it arrive?"), []);
  assert.equal(agentProblems(said("I could not find an answer in the channels you can read.", "m7"), "nothing", "When does it arrive?").length, 1);
  assert.notDeepEqual(agentProblems(said("It is in Oslo.", "m7"), wanted, "Where?"), []);
  assert.notDeepEqual(agentProblems(said("It arrives on Monday.", "m7"), "nothing", "When does it arrive?"), []);
});

test("counts beside names have to be right, and all of them there or the total", () => {
  const tally = { counts: { general: 4, "field-ops": 12 }, total: 16 };
  const problems = (text: string) => stepProblems(answer({ answer: text, citations: [] }), { tally });
  assert.deepEqual(problems("- general: 4\n- field-ops: 12"), []);
  assert.deepEqual(problems("16 decisions, in the channels you can read.\n- field-ops: 12"), []);
  assert.equal(problems("- field-ops: 12").length, 1);
  assert.equal(problems("- general: 5\n- field-ops: 12").length, 1);
  assert.notDeepEqual(problems("There are 16 decisions."), []);
});

test("CSV with quotation marks, commas and line breaks", () => {
  assert.deepEqual(readCsv("\uFEFFid,text,threadId\r\nm1,\"I shared \"\"A, B\"\".\nBye\",\r\nm2,,m1\r\n"), [{ id: "m1", text: "I shared \"A, B\".\nBye", threadId: "" }, { id: "m2", text: "", threadId: "m1" }]);
});

test("percentiles take a value that was measured", () => {
  assert.equal(percentile([4, 1, 3, 2], 0.5), 2);
  assert.equal(percentile([4, 1, 3, 2], 0.95), 4);
  assert.equal(percentile([], 0.5), null);
});
