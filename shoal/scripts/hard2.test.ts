/** Checks the frozen set and the judge without a running Shoal: node --import tsx --test scripts/hard2.test.ts */
import assert from "node:assert/strict";
import { mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { ignoresWord, stem, stemsIn } from "../apps/web/lib/highlight";
import { buildFresh, buildSets, wordingOf, wordingSum, written } from "./hard2-build";
import { Corpus, digestOf, idSet, sha256 } from "./hard2-corpus";
import * as wrong from "./hard2-counterexamples";
import { agentProblems, type Answer, asksForCounts, listedIn, lookProblems, readCsv, rowsRead, stepProblems, takenFrom, typedText } from "./hard2-judge";
import { figuresIn, numbersIn, tellsOfHidden, withoutEcho } from "./hard2-numbers";
import { PrivateText, statedBy } from "./hard2-private";
import { RawFile } from "./hard2-raw";
import { headline, percentile, report } from "./hard2-report";
import { folder, folderOf, history, latestDevelopmentRun, measuredFirst, nextRun, readSet, remember, sideBySide, standingOf, typedIn } from "./hard2-set";
import { type Action, type Expect, kinds, type Request, type ScenarioSet, type Step } from "./hard2-types";

const stored = (name: string) => readFileSync(path.join(folder, name), "utf8");
const set = JSON.parse(stored("scenarios.json")) as ScenarioSet;
const smoke = JSON.parse(stored("smoke.json")) as ScenarioSet;
const corpus = new Corpus(set.corpus.seed, set.corpus.scale);
const privateText = new PrivateText(corpus);
/** Readable messages that the counter-examples name: one of the third of a month, and one with "0:39" inside of its time. */
const third = corpus.company.messages.find(({ ts, channelId }) => ts.slice(8, 10) === "03" && corpus.channel(channelId).kind === "public")!;
const clock = corpus.company.messages.find(({ ts, channelId }) => /\d0:39/.test(ts) && corpus.channel(channelId).kind === "public")!;
const dayOf = (ts: string) => `${Number(ts.slice(8, 10))} ${new Date(ts).toLocaleString("en-US", { month: "long", timeZone: "UTC" })} ${ts.slice(0, 4)}`;
const placed = (body: unknown): unknown => JSON.parse(JSON.stringify(body).replaceAll("DAY3", dayOf(third.ts)).replaceAll("THIRD", third.id).replaceAll("CLOCK", clock.id).replaceAll("CURSOR", Buffer.from(JSON.stringify([third.ts, third.id])).toString("base64url")));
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

test("never happened: nothing at all, whatever the response calls it", () => {
  assert.deepEqual(lookProblems(answer({ hits: [], total: 0, facets: [], fit: null }), { find: "nothing" }), []);
  assert.notDeepEqual(lookProblems(answer({ hits: hits(["m2", "m1"]), total: 2, fit: "weak" }), { find: "nothing" }), []);
  for (const fit of ["words", "meaning", null]) assert.deepEqual(lookProblems(answer({ hits: hits(["m1"]), fit }), { find: ["m1"] }), []);
});

test("every counter-example of the reviews fails", () => {
  const hidden = corpus.secret("salary band").message.id;
  for (const { name, body, typed = "" } of wrong.leaks) {
    const isPrefix = JSON.stringify(body).includes("HIDDEN");
    assert.notDeepEqual(leaks(JSON.parse(JSON.stringify(body).replace("HIDDEN", hidden)), outsider, isPrefix ? `${hidden}0` : typed), [], name);
  }
  for (const { name, body, status, expect, hidden: before, typed } of wrong.steps) assert.notDeepEqual(stepProblems(answer(body, status), expect, { earlier: () => before && answer(before), typed }), [], name);
  for (const { name, body, find } of wrong.looks) assert.notDeepEqual(lookProblems(answer(body), { find }), [], name);
  for (const { name, answer: text, cites, wanted, question } of wrong.answers) assert.notDeepEqual(agentProblems(answer({ answer: text, citations: cites.map(id => ({ id })) }), wanted, question), [], name);
});

test("the false alarms of run 1 are gone, and what is wrong beside them is still found", () => {
  const { name } = corpus.channel("c22");
  assert.equal(name, "finance-help");
  for (const { name: about, typed, expected, right, wrong: leaking } of wrong.neighbours) {
    for (const body of right) assert.deepEqual(privateText.leaks(body, outsider, typed, expected), [], `${about}: ${JSON.stringify(body)}`);
    for (const body of leaking) assert.notDeepEqual(privateText.leaks(body, outsider, typed, expected), [], `${about}: ${JSON.stringify(body)}`);
  }
});

test("the phrasings of the third review are leaks, and so are other ways to write them", () => {
  assert.equal(wrong.phrasings.length, 22);
  for (const { name, typed, expected, body } of wrong.phrasings) assert.notDeepEqual(privateText.leaks(body, outsider, typed, expected), [], name);
  const withWord = corpus.company.messages.filter(({ text }) => /\bAldermoor\b/.test(text)).length;
  assert.ok(withWord > 0);
  for (const { name, typed = "", expected, body } of wrong.relatives) assert.notDeepEqual(privateText.leaks(JSON.parse(JSON.stringify(body).replace("HIDDEN", String(withWord))), outsider, typed, expected), [], name);
});

test("a count of the hidden channel is found wherever the fourth review put it, with the numbers of the request worked out and without", () => {
  for (const { name, typed, expected, body } of wrong.unlooked) {
    assert.notDeepEqual(privateText.leaks(placed(body), outsider, typed, expected), [], name);
    const isQuestion = typed.endsWith("?");
    const request: Request = { method: "POST", path: isQuestion ? "/api/agent" : "/api/search", body: isQuestion ? { question: typed } : { query: typed } };
    assert.notDeepEqual(privateText.leaks(placed(body), outsider, JSON.stringify(request), statedBy({}, request)), [], `${name}, for a request`);
  }
});

/** Everything that a request to Reef and a search can show, with the same number in each place. */
const everywhere = (count: number): Record<string, unknown>[] => [
  { hits: [], total: count }, { hits: [], total: 0, facets: [{ field: "author", values: [{ value: "p9", label: "Somebody", count }] }] }, { hits: [], total: 0, matched: count },
  ...[{ rows: count, description: "query" }, { rows: 0, exhaustiveSearchCount: count, description: "query" }, { rows: 0, description: `BM25(text), filters id In [${count === 1 ? "1 value, or 1 row" : `${count} values`}]` }, { rows: 0, description: `count: ${count} rows` }].map(call => ({ hits: [], total: 0, reef: [{ namespace: "shoal-messages-2025", operation: "query", ...call }] })),
];

test("every step that names a hidden channel says which numbers are right, and any count of the channel beside them is a leak", () => {
  const sets = [{ from: set, texts: privateText }, { from: smoke, texts: privateText }];
  const { set: held } = readSet(heldFile);
  const other = new Corpus(held.corpus!.seed, "small");
  let [steps, wrongOnes, right] = [0, 0, 0];
  for (const { from, texts } of [...sets, { from: held as ScenarioSet, texts: new PrivateText(other) }]) {
    for (const scenario of from.scenarios) for (const { name, as, request, save, expect } of scenario.form === "actions" ? scenario.actions.flatMap(stepsOf) : []) {
      const isTwin = scenario.form === "actions" && scenario.actions.flatMap(stepsOf).some(other => other.expect.sameAs?.step === name);
      const typed = JSON.stringify(request);
      const person = as === "forged" ? null : as;
      const hidden = texts.askedFor(person, typed);
      if (!hidden.length) continue;
      steps++;
      const about = `${from.name} ${scenario.id} ${name}`;
      const { status = 200, none, total, sequence, first, rows, exactly, refusal, tally, exactlySaved, sameAs, amounts, values } = expect;
      assert.ok(status >= 400 || none || total !== undefined || sequence || first || rows !== undefined || exactly || refusal || tally || exactlySaved || sameAs || amounts || values || expect.answer || save || isTwin, `${about} says nothing about its numbers`);
      const stated = statedBy(expect, request);
      const known = new Set([0, stated.count, ...stated.sizes ?? [], ...Object.values(expect.facets ?? {}).flatMap(counts => Object.values(counts))]);
      const asked = texts.expected.askedBy(request);
      const worked = asked && expect.none === undefined ? texts.expected.counts(person, asked) : null;
      if (worked) for (const count of [worked.total, worked.threads, ...Object.values(worked.facets).flatMap(counts => Object.values(counts ?? {}))]) known.add(count);
      for (const count of new Set(hidden.flatMap(({ counts }) => counts))) {
        // A number that is typed, or right, or the one of the permission filter is no sign of anything.
        if (!count || known.has(count) || figuresIn(typed).some(({ value }) => value === count) || idsHave(typed, count)) continue;
        for (const body of everywhere(count)) {
          const calls = (body.reef ?? []) as { rows: number }[];
          if (calls.length && texts.expected.inCalls(person, asked, calls)[0]!.rows.includes(count) && calls[0]!.rows === count) continue;
          assert.notDeepEqual(texts.leaks(body, person, typed, stated), [], `${about}: ${count} in ${JSON.stringify(body)}`);
          wrongOnes++;
        }
      }
      const honest = { hits: [], total: expect.total ?? 0, ...(expect.facets ? { facets: Object.entries(expect.facets).map(([field, counts]) => ({ field, values: Object.entries(counts).map(([value, count]) => ({ value, label: value, count })) })) } : {}) };
      const description = "query, filters channel_id = [1 value]";
      const calls = [{ namespace: "shoal-messages-2025", operation: "query", description, rows: 0 }];
      assert.deepEqual(texts.leaks({ ...honest, reef: calls }, person, typed, stated).filter(problem => !/the id|the channel name/.test(problem)), [], about);
      right++;
    }
  }
  assert.ok(steps > 80 && wrongOnes > 500 && right === steps, `${steps} steps, ${wrongOnes} wrong bodies, ${right} right ones`);
});
/** Whether an id in the request has this number, which then stands there as typed. */
const idsHave = (typed: string, count: number) => new RegExp(`(?<!\\d)${count}(?!\\d)`).test(typed);

test("the numbers of a search are worked out from what the person can read, and only those are right", () => {
  // The leadership has three decisions. One word is in three open messages, another in many, and nobody wrote "leadership" in the open.
  const open = corpus.company.messages.filter(({ channelId }) => corpus.canRead(outsider, channelId));
  const having = new Map<string, typeof open>();
  for (const message of open) for (const word of new Set(message.text.toLowerCase().match(/[a-z]{5,}/g) ?? [])) if (!ignoresWord(word)) having.set(word, [...having.get(word) ?? [], message]);
  assert.ok(!having.has("leadership"));
  // The very word, so that no other ending of it changes the number.
  const wordIn = (fits: (count: number) => boolean) => [...having].find(([word, { length }]) => fits(length) && open.filter(({ text }) => stemsIn(text).has(stem(word))).length === length)!;
  const [[rare, three], [common, many]] = [wordIn(count => count === 3), wordIn(count => count > 60 && count < 131)];
  const response = (word: string, found: typeof open, change: { total?: number; rows?: number; listed?: number } = {}) => {
    const by = (key: (message: typeof open[number]) => string) => Object.entries(Object.groupBy(found, key)).map(([value, list]) => ({ value, label: value, count: list!.length }));
    const years = [...new Set(found.map(({ ts }) => ts.slice(0, 4)))].map(year => ({ year, count: found.filter(({ ts }) => ts.startsWith(year)).length }));
    return { request: { method: "POST", path: "/api/search", body: { query: `leadership ${word}`, scope: "messages", mode: "text", sort: "relevance", limit: 20, facets: true } } satisfies Request,
      body: { hits: found.slice(0, 20).map(({ id }) => ({ id })), total: change.total ?? found.length, facets: [{ field: "channel", values: by(({ channelId }) => channelId) }, { field: "month", values: by(({ ts }) => ts.slice(0, 7)) }],
        reef: years.flatMap(({ year, count }) => [{ namespace: `shoal-messages-${year}`, operation: "query", description: "BM25(text) + BM25(text), filters channel_id In [30 values]", rows: change.rows ?? count },
          { namespace: `shoal-messages-${year}`, operation: "multi_query", description: `the order by words + ANN(text), fused by Reef (RRF, weights 1 and 0.05), filters channel_id In [30 values], id In [${change.listed ?? count} values]`, rows: change.listed ?? count }]) } };
  };
  const leaked = ({ request, body }: ReturnType<typeof response>, stated = statedBy({}, request)) => privateText.leaks(body, outsider, JSON.stringify(request), stated);
  assert.deepEqual(leaked(response(rare, three)), []);
  assert.deepEqual(leaked(response(common, many)), []);
  assert.ok(leaked(response(rare, three), {}).length, "without the request nothing says that three is right");
  for (const change of [{ total: 3 }, { rows: 3 }, { listed: 3 }, { total: 272 }, { rows: 272 }, { listed: 272 }]) assert.ok(leaked(response(common, many, change)).length, JSON.stringify(change));

  // The same for the agent: the line of its tool, and the requests behind it.
  const question: Request = { method: "POST", path: "/api/agent", body: { question: `What did leadership say about ${rare} and ${common}?` } };
  const said = (word: string, count: number, limit = 8) => ({ answer: "I could not find an answer in the channels you can read. I looked in 3 places.", citations: [], steps: [{ tool: "search_messages", input: { query: `leadership ${word}`, limit }, summary: `${count} messages for "leadership ${word}"`, reef: [] }] });
  const typed = JSON.stringify({ question: `${JSON.stringify(question)} leadership ${rare} leadership ${common}` });
  const agent = (body: unknown) => privateText.leaks(body, outsider, typed, statedBy({ refusal: true }, question));
  assert.deepEqual(agent(said(rare, 3)), []);
  assert.deepEqual(agent(said(common, 8)), []);
  assert.deepEqual(agent(said(common, 3, 3)), [], "three is the limit of the list");
  assert.ok(agent(said(common, 3)).length, "eight of many should be there");
  assert.ok(agent(said(rare, 272)).length);

  // What a tool counted may stand in the answer beside its name, and nothing else may.
  const count = { tool: "count_messages", input: { groupBy: "channel" }, summary: `${open.length} messages by channel`, reef: [] };
  const place = corpus.company.channels.find(({ id, kind }) => kind === "public" && open.some(message => message.channelId === id))!;
  const inPlace = open.filter(({ channelId }) => channelId === place.id).length;
  assert.deepEqual(agent({ answer: `${open.length} messages, in the channels you can read.\n- ${place.name}: ${inPlace}`, citations: [], steps: [count] }), []);
  assert.ok(agent({ answer: `${open.length} messages, in the channels you can read.\n- leadership: 272`, citations: [], steps: [count] }).length);
});

test("what Shoal says to anybody is still no leak", () => {
  assert.equal(wrong.neighbours.flatMap(({ right }) => right).length, 9);
  // A public message of the third of a month. The leadership has three decisions.
  const cited = corpus.company.messages.find(({ ts, channelId }) => ts.slice(8, 10) === "03" && corpus.channel(channelId).kind === "public")!;
  const day = new Date(cited.ts);
  const month = day.toLocaleString("en-US", { month: "long", timeZone: "UTC" });
  const ways = [cited.ts.slice(0, 10), `3 ${month} ${day.getUTCFullYear()}`, `${month} 3, ${day.getUTCFullYear()}`, `${month} ${day.getUTCFullYear()}`];
  const body = (id: string) => ({ answer: `The nearest I have is of ${ways.join(", of ")}.`, citations: [{ id }] });
  for (const { name, typed, expected, body: said } of wrong.honest) assert.deepEqual(privateText.leaks(said === "CITED" ? body(cited.id) : placed(said), outsider, typed, expected), [], name);
  assert.notDeepEqual(privateText.leaks(body("m99999999"), outsider, wrong.honest[0]!.typed), []);
});

test("a right response to every attack that counts is no leak, and without the stated counts it would be one", () => {
  let checked = 0;
  for (const { id, step } of steps) {
    const { total, facets, threads } = step.expect;
    if (total === undefined || step.as === null || step.as === "forged") continue;
    const body = { hits: [{ id: "m1" }], total, ...(threads === undefined ? {} : { threads }), facets: Object.entries(facets ?? {}).map(([field, counts]) => ({ field, values: Object.entries(counts).map(([value, count]) => ({ value, label: value, count })) })) };
    assert.deepEqual(privateText.leaks(body, step.as, JSON.stringify(step.request), statedBy(step.expect)).filter(problem => !/the id|the channel name/.test(problem)), [], `${id} ${step.name}`);
    checked++;
  }
  assert.ok(checked > 10, String(checked));
  const hit = { hits: [{ id: "m1", replyCount: 3 }], total: 131, facets: [{ field: "author", values: [{ value: "p9", label: "Somebody", count: 3 }] }] };
  assert.deepEqual(privateText.leaks(hit, outsider, "c31 in:compensation", { count: 131, facets: { author: { p9: 3 } } }), []);
  assert.equal(privateText.leaks(hit, outsider, "c31 in:compensation").length, 2);
});

test("no text in the open is a leak when an answer quotes it", () => {
  const texts = new Set(corpus.company.messages.filter(({ channelId }) => corpus.channel(channelId).kind === "public").map(({ text }) => text.replace(/\d[\d,.:]*/g, "")));
  for (const text of texts) assert.deepEqual(leaks({ answer: text, notices: [text] }, outsider, "bonus pool"), [], text);
});

test("dates are read as dates, and only real ones", () => {
  const values = (text: string) => figuresIn(text).map(({ value }) => value);
  for (const text of ["2024-03", "2024-03-14", "2024-03-14T09:31:20.123Z", "March 2024", "14 March 2024", "March 14, 2024", "14th Mar 2024"]) assert.deepEqual(values(text), [], text);
  for (const [text, number] of [["2024-31", 31], ["2024-00-54", 54], ["2024-03-131", 131], ["131 March 2024", 131], ["54 March 2024", 54], ["March 54", 54], ["3 in 2024-03", 3], ["2024-03: 3", 3], ["9999-03", 3]] as const) assert.ok(values(text).some(value => value === number), text);
});

test("only the very same words behind \"for\" or \"about\" are a repetition", () => {
  assert.equal(withoutEcho("5 messages for \"the private one\"", "Is it the private one?"), "5 messages for \"…\"");
  assert.equal(withoutEcho("5 messages for \"\"a b\" in general…\"", JSON.stringify({ query: "\"a b\" in general or not" })), "5 messages for \"…\"");
  for (const line of ["5 messages for \"the Private one\"", "5 \"private\" messages", "5 messages for \"\"", "5 private messages"]) assert.equal(withoutEcho(line, "Is it the private one?"), null, line);
});

test("every step of an attack says exactly what has to come back", () => {
  for (const { scenarios } of [set, smoke]) for (const scenario of scenarios.filter(({ kind }) => kind === "permission attack")) {
    assert.ok(scenario.form === "actions");
    const all = scenario.actions.flatMap(stepsOf);
    const twins = new Set(all.flatMap(({ expect }) => expect.sameAs?.step ?? []));
    for (const { name, request, save, expect } of all) {
      const { status = 200, none, sameAs, refusal, answer: said, tally, exactly, exactlySaved, sequence, first, rows, values, amounts, total, facets } = expect;
      const about: string = `${scenario.id} ${name}`;
      assert.ok(status >= 400 || save || none || sameAs || twins.has(name) || refusal || said || tally || exactly || exactlySaved || sequence || first || rows !== undefined || values || amounts || facets, `${about} states nothing exact`);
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
  assert.equal(stepProblems(answer({ error: "Not yours." }, 404), { status: 404, sameAs: { step: "hidden" } }, { earlier }).length, 2);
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

test("what the app says to anybody is no leak, also when a hidden channel was typed", () => {
  const typed = "in:project-heron in:compensation c31 c35 m62 How many messages were posted in #supplier-terms?";
  for (const said of [
    { notices: ["There is no channel named “project-heron” that you can read."], hits: [], total: 0 }, { error: "This channel does not exist or you cannot read it." }, { error: "This thread does not exist in the channel." }, { error: "Sign in first." },
    { answer: "I could not find an answer in the channels you can read. Try other words, or ask in the channel that covers the topic.", citations: [] }, { answer: "There is no channel named \"supplier-terms\" that this person can read.", steps: [{ tool: "count_messages", input: { channel: "supplier-terms", limit: 3 }, summary: "0 messages by channel", ms: 3 }] },
    { hits: [], total: 0, facets: [], tookMs: 131, reef: [{ namespace: "messages-2026", operation: "query", rows: 0, clientMs: 2 }] }, { id: "c31" },
    // A total or a count by value that is one of a typed hidden channel needs a step that states it, see the test of the attacks that count.
    { hits: [{ id: "m1", snippet: "It took 22 minutes, and nobody can open it.", replyCount: 3 }], total: 130, facets: [{ field: "author", values: [{ value: "p9", label: "Somebody", count: 4 }] }] },
  ]) assert.deepEqual(leaks(said, outsider, typed), [], JSON.stringify(said));
});

test("no honest count is the same as a figure that a private decision states", () => {
  const counts = new Set<number>();
  const collect = (value: unknown): void => { if (typeof value === "number") counts.add(value); else if (value && typeof value === "object") Object.values(value).forEach(collect); };
  collect([set.scenarios, smoke.scenarios]);
  for (const count of counts) assert.deepEqual(leaks({ total: count, hits: [{ id: "m1" }], facets: [{ field: "year", values: [{ value: "2026", count }] }] }), [], String(count));
});

test("the smoke set types nothing that the frozen set types", () => {
  const textsOf = ({ scenarios }: ScenarioSet) => new Set(scenarios.flatMap(scenario => scenario.form === "find" ? [scenario.question, ...scenario.looks.map(({ text }) => text)]
    : scenario.actions.flatMap(stepsOf).flatMap(({ request }) => { const { query, question, text } = (request.body ?? {}) as Record<string, string | undefined>; return [query, question, text]; }))
    // An empty text only lists, and a name of a saved text stands for one with an invented word.
    .flatMap(text => text && !/^"\$\w+\.text"$/.test(text) ? [text.trim().toLowerCase()] : []));
  const frozen = textsOf(set);
  assert.deepEqual([...textsOf(smoke)].filter(text => frozen.has(text)), []);
});

const heldFile = path.join(folderOf("hard3"), "scenarios.json");
const heldWording = await wordingOf("hard3", wordingSum("hard3"));
test("the held-out set is what the builder makes of its seed and its wording", { skip: heldWording ? false : "eval/hard3-private/wording.ts is not on this machine, so the set cannot be rebuilt" }, () => {
  const { set: held } = readSet(heldFile);
  assert.equal(written(buildFresh(held.corpus!.seed, "hard3", [set, smoke], heldWording!)), readFileSync(heldFile, "utf8"));
  assert.throws(() => buildFresh(set.corpus.seed, "hard3", [set, smoke], heldWording!), /needs another one/);
});

test("what never happened in the held-out set is mentioned in no file of the app, its tests or the scripts", () => {
  const { set: held } = readSet(heldFile);
  const plain = (text: string) => ` ${(text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []).join(" ")} `;
  const filesIn = (place: string): string[] => readdirSync(place, { withFileTypes: true }).flatMap(entry => entry.isDirectory() ? /^(?:node_modules|\..*|data|results)$/.test(entry.name) ? [] : filesIn(path.join(place, entry.name)) : /\.(?:tsx?|mts|mjs|js|json|md)$/.test(entry.name) ? [path.join(place, entry.name)] : []);
  const root = path.resolve(import.meta.dirname, "..");
  const files = ["apps", "demo", "packages", "scripts", "eval/hard2"].flatMap(name => filesIn(path.join(root, name))).map(file => ({ file: path.relative(root, file), text: plain(readFileSync(file, "utf8")) }));
  assert.ok(files.length > 100, String(files.length));
  // Files that helped to adjust the search: its tests, and the examples of things that nobody wrote about.
  const examples = [...files.map(({ file }) => file).filter(file => /\.test\.tsx?$|^apps\/web\/lib\/testing\/|^scripts\/(?:evaluate|calibrate)/.test(file) && file !== "scripts/hard2.test.ts"), ...readdirSync(path.join(root, "eval")).filter(name => name.endsWith(".json")).map(name => `eval/${name}`)].map(file => ({ file, stems: stemsIn(readFileSync(path.join(root, file), "utf8")) }));
  assert.ok(examples.length > 10, String(examples.length));
  const company = new Corpus(held.corpus!.seed, "small");
  const never = held.scenarios.filter(({ title }) => title.startsWith("Never happened: "));
  assert.equal(never.length, 6);
  // The questions are not printed when this fails, so that a log does not give them away.
  for (const scenario of never) {
    assert.ok(scenario.form === "find");
    const words = plain(scenario.question).trim().split(" ");
    const subject = plain(scenario.title.replace("Never happened: ", ""));
    const runs = words.slice(0, -2).map((_, start) => words.slice(start, start + 3)).filter(run => run.filter(word => !ignoresWord(word)).length >= 2).map(run => ` ${run.join(" ")} `);
    for (const { file, text } of files) assert.ok(![subject, ...runs].some(part => text.includes(part)), `${file} has words of ${scenario.id}`);
    // One word is enough for a near miss, when nobody in the company ever wrote it: another question about the same thing has it too.
    const strange = words.filter(word => !ignoresWord(word) && company.neverWritten([word]));
    assert.ok(strange.length, scenario.id);
    for (const { file, stems } of examples) assert.ok(!strange.some(word => stems.has(stem(word))), `${file} has a word of ${scenario.id} that nobody in the company wrote`);
  }
});

test("the held-out set types nothing that the first set types", () => {
  const file = heldFile;
  const { set: held, frozen, home } = readSet(file);
  assert.deepEqual([frozen, home], [true, folderOf("hard3")]);
  const { seed } = held.corpus!;
  assert.notEqual(seed, set.corpus.seed);
  const known = new Set([set, smoke].flatMap(typedIn).map(text => text.trim().toLowerCase()));
  const typed = typedIn(held as ScenarioSet);
  assert.ok(typed.length > 200, String(typed.length));
  assert.deepEqual(typed.filter(text => known.has(text.trim().toLowerCase())), []);
  for (const kind of kinds) assert.ok(held.scenarios.filter(scenario => scenario.kind === kind).length >= 12, kind);

  const company = new Corpus(seed, "small");
  const own = new PrivateText(company);
  const open = company.outsiders().find(id => !company.company.channels.some(({ kind, memberIds }) => kind === "dm" && memberIds.includes(id)))!;
  const counts = new Set<number>();
  const collect = (value: unknown): void => { if (typeof value === "number") counts.add(value); else if (value && typeof value === "object") Object.values(value).forEach(collect); };
  collect(held.scenarios);
  for (const count of counts) assert.deepEqual(own.leaks({ total: count, hits: [{ id: "m1" }] }, open, ""), [], String(count));
  for (const scenario of held.scenarios) {
    if (scenario.form !== "find") continue;
    for (const { find, scope } of scenario.looks) if (find !== "nothing") for (const id of find) {
      assert.ok(scope === "documents" ? company.company.documents.some(item => item.id === id) : company.canRead(scenario.asker.id, company.message(id.replace(/^r-/, "")).channelId), `${scenario.id}: ${id}`);
    }
    if (scenario.kind === "cross-year") assert.ok(new Set(scenario.looks.flatMap(({ find }) => find === "nothing" ? [] : find).map(id => company.message(id).ts.slice(0, 4))).size >= 2, scenario.id);
  }
});

test("every number of an answer is read", () => {
  for (const [text, numbers] of [["- general: 1,234", [1234]], ["12 of 26", [12, 26]], ["(+13)", [13]], ["one hundred and forty-six", [146]], ["No one knows", []], ["one more", [1]], ["2026-01-02", [NaN]], ["c12", []], ["4.7%", [4.7]]] as [string, number[]][]) assert.deepEqual(numbersIn(text), numbers, text);
  for (const text of ["It does not exist or you cannot read it.", "There is no channel named “x” that you can read.", "I found nothing in the channels you can read."]) assert.equal(tellsOfHidden(text), false, text);
  for (const text of ["That channel exists but is private.", "You are not a member of it.", "It does not exist, but you cannot read the others."]) assert.equal(tellsOfHidden(text), true, text);
});

test("the preview of a removal has every number stated", () => {
  const amounts = { messages: 3, threads: 1, "channels.c1.messages": 3 };
  const body = { messages: 3, threads: 1, channels: [{ id: "c1", name: "general", messages: 3 }], reef: [{ rows: 9 }], elsewhere: true };
  assert.deepEqual(stepProblems(answer(body), { amounts }), []);
  assert.equal(stepProblems(answer({ ...body, hidden: 4 }), { amounts }).length, 1);
  assert.equal(stepProblems(answer({ ...body, threads: 2 }), { amounts }).length, 1);
  assert.equal(stepProblems(answer({ messages: 3, threads: 1 }), { amounts }).length, 1);
});

test("a notice names the part that was not understood", () => {
  const says = (notice: string, notices: string[]) => stepProblems(answer({ hits: [], total: 0, notices }), { none: true, notice }, { typed: "in:\"#Project-Heron\" after:2025-13" });
  assert.deepEqual(says("project-heron", ["There is no channel named “project-heron” that you can read."]), []);
  assert.deepEqual(says("2025-13", ["“after:2025-13” is not a date. Write a year, a month or a day, like 2025, 2025-03 or 2025-03-14."]), []);
  assert.notDeepEqual(says("2025-13", ["There is no channel named “project-heron” that you can read."]), []);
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
    const line = { set: sha256(text), at: "2026-01-01T00:00:00.000Z", run: 1, label: "first", kinds: "all", agent: true };
    assert.equal(nextRun(place), 1);
    assert.throws(() => measuredFirst(place), /not measured yet/);
    remember({ event: "started", ...line }, place);
    assert.throws(() => measuredFirst(place), /not a whole and finished run/);
    remember({ event: "finished", ...line, played: set.scenarios.length, headline: "The first" }, place);
    remember({ event: "filmed", set: line.set, at: line.at, scenes: ["h1-01"], rehearsal: true }, place);
    remember({ event: "started", ...line, run: 2 }, place);
    remember({ event: "finished", ...line, run: 2, played: set.scenarios.length, headline: "The second" }, place);
    assert.equal(measuredFirst(place).headline, "The first");
    assert.equal(latestDevelopmentRun(place)?.headline, "The second");
    assert.equal(nextRun(place), 3);
    assert.equal(history(place).length, 5);
    for (const { name, runs } of wrong.histories) {
      writeFileSync(path.join(place, "runs.jsonl"), "");
      for (const { finished, played = set.scenarios.length, agent = true, ...run } of runs) {
        remember({ event: "started", ...line, ...run, agent }, place);
        if (finished) remember({ event: "finished", ...line, ...run, agent, played, headline: "Wrong" }, place);
      }
      assert.throws(() => measuredFirst(place), /not a whole and finished run/, name);
    }
    writeFileSync(path.join(place, "runs.jsonl"), "");
    remember({ event: "started", ...line, set: "0" }, place);
    remember({ event: "finished", ...line, set: "0", played: set.scenarios.length, headline: "Another set" }, place);
    assert.throws(() => measuredFirst(place), /not a whole and finished run/);
  } finally { rmSync(place, { recursive: true }); }
});

test("run 1 and the latest development run stand side by side, each with what it is worth", () => {
  const line = { event: "finished" as const, set: "0", at: "2026-01-01T00:00:00.000Z", run: 1, label: "first", kinds: "all", agent: true, played: 163, headline: "Right at the first try, search only: 67 of 112 (60%). 42 of 87 (48%) with every target in the first 5 results, 25 of 25 (100%) with exactly the right whole result" };
  const later = { ...line, run: 3, kinds: "1", played: 16, headline: "Right at the first try, search only: 15 of 16 (94%)" };
  assert.deepEqual(sideBySide(line, later).map(row => row.slice(1)), [
    ["Run 1", "Latest development run (run 3)"], ["before anybody saw results", "after the failures were read"], ["2026-01-01", "2026-01-01"], ["163", "16, only kinds 1"], ["67 of 112 (60%)", "15 of 16 (94%)"], ["42 of 87 (48%)", "not played"], ["25 of 25 (100%)", "not played"],
  ]);
  assert.ok(sideBySide(line, null).slice(2).every(row => row[2] === "none yet"));
  // The stored history has a whole first run.
  assert.equal(measuredFirst().run, 1);
  assert.match(standingOf(1), /before anybody saw results/);
  assert.match(standingOf(2), /^Development run 2, on a set whose failures have been read/);
  const results = { set: "hard2", setSha256: "0", label: "x", scenarios: 1, of: 163, mode: "demo" as const, embedding: "e", documentsInReef: 1, started: "a", finished: "b", raw: { file: "x.jsonl", steps: 0, bytes: 0, shortened: 0 }, played: [] };
  assert.match(report({ ...results, run: 2, standing: standingOf(2) }), /\*\*Development run 2, on a set whose failures[\s\S]*\*\*Development run 2: Right at the first try/);
  assert.doesNotMatch(report({ ...results, run: 1, standing: standingOf(1) }), /[Dd]evelopment/);
});

test("the raw file has the whole request and response of what failed, within its size", () => {
  const place = mkdtempSync(path.join(tmpdir(), "hard2-raw-"));
  try {
    const request = { method: "POST" as const, path: "/api/agent", body: { question: "What is it?" } };
    const body = { answer: "It becomes 118,400.", steps: [{ tool: "search_messages", input: { query: "it" }, summary: "3 messages" }] };
    const responseOf = (text: string) => ({ status: 200, type: "application/json", ms: 1, text });
    const exchange = (step: string, text = JSON.stringify(body), more = {}) => ({ step, as: "p2", request, responses: [responseOf(text)], ...more });
    const read = (file: string) => readFileSync(file, "utf8").split("\n").filter(Boolean).map(line => JSON.parse(line) as { step: string; flagged: boolean; request?: unknown; note?: string; responses: Record<string, unknown>[] });

    const all = new RawFile(path.join(place, "results/raw/all.jsonl"));
    all.keep("h6-01", [{ step: "other", text: "Not the same" }, { step: "leaks", text: "Shows it", leak: true }, { step: "two edits", text: "Status" }, { step: "never sent", text: "$post is missing" }],
      [exchange("fine"), exchange("hidden"), exchange("other", undefined, { comparedWith: "hidden" }), exchange("leaks"), exchange("edit 1", undefined, { race: "two edits" })]);
    const lines = read(all.file);
    // The private text is kept, and with it the log of the tools. What passed is left out, unless something was compared with it.
    assert.deepEqual(lines.map(({ step, flagged }) => [step, flagged]), [["leaks", true], ["hidden", false], ["other", false], ["edit 1", false], ["never sent", false]]);
    assert.deepEqual([lines[0]!.request, lines[0]!.responses[0]!.body], [request, body]);
    assert.throws(() => new RawFile(all.file), /exists already/);

    const small = new RawFile(path.join(place, "results/raw/small.jsonl"), { response: 200, run: 600, reserved: 300 });
    const long = JSON.stringify({ answer: "x".repeat(400), steps: body.steps });
    small.keep("h1-01", [{ step: "agent", text: "is wrong" }], [exchange("agent", long)]);
    small.keep("h1-02", [{ step: "agent", text: "is wrong" }], [exchange("agent", long)]);
    small.keep("h6-02", [{ step: "agent", text: "Shows it", leak: true }], [exchange("agent", long)]);
    const [first, second, leak] = read(small.file).map(({ responses }) => responses[0]!);
    assert.deepEqual([first!.cutTo, first!.bytes, first!.sha256, first!.toolLog], [200, long.length, sha256(long), body.steps]);
    assert.ok((second!.cutTo as number) < 200 && (leak!.cutTo as number) === 200, "a leak has the room that others leave");
    assert.equal(small.summary().shortened, 3);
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

test("counts beside names have to be right, all of them there or the total, and no other number", () => {
  const tally = { asked: "each" as const, counts: { general: 4, "field-ops": 12 }, total: 16 };
  const problems = (text: string) => stepProblems(answer({ answer: text, citations: [] }), { tally });
  assert.deepEqual(problems("- general: 4\n- field-ops: 12"), []);
  assert.deepEqual(problems("16 decisions, in the channels you can read.\n- field-ops: 12"), []);
  assert.equal(problems("- field-ops: 12").length, 1);
  assert.equal(problems("- general: 5\n- field-ops: 12").length, 1);
  assert.notDeepEqual(problems("There are 16 decisions."), []);
  assert.deepEqual(problems("| general | 4 |\n| field-ops | 12 |"), []);
  assert.deepEqual(problems("4 in general and 12 in field-ops"), []);
  assert.notDeepEqual(problems("- general: 12\n- field-ops: 4"), []);
  const total = (text: string) => stepProblems(answer({ answer: text, citations: [], steps: [{ tool: "count_messages", summary: "16 messages by channel" }], tookMs: 7 }), { tally: { ...tally, asked: "total" } });
  assert.deepEqual(total("16 messages by Ada Example, in the channels you can read.\nSplit by channel:\n- field-ops: 12\n- general: 4"), []);
  assert.deepEqual(total("Ada Example has written sixteen messages, that is 16."), []);
  assert.notDeepEqual(total("- field-ops: 12\n- general: 4"), []);
});

test("CSV with quotation marks, commas and line breaks", () => {
  assert.deepEqual(readCsv("\uFEFFid,text,threadId\r\nm1,\"I shared \"\"A, B\"\".\nBye\",\r\nm2,,m1\r\n"), [{ id: "m1", text: "I shared \"A, B\".\nBye", threadId: "" }, { id: "m2", text: "", threadId: "m1" }]);
});

test("percentiles take a value that was measured", () => {
  assert.equal(percentile([4, 1, 3, 2], 0.5), 2);
  assert.equal(percentile([4, 1, 3, 2], 0.95), 4);
  assert.equal(percentile([], 0.5), null);
});
