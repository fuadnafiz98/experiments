/** The film judges with the rules of the measurement. A stub of the app shows wrong responses, and every one has to fail in the film too. */
import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { Corpus, sha256 } from "../../scripts/hard2-corpus";
import * as wrong from "../../scripts/hard2-counterexamples";
import { PrivateText } from "../../scripts/hard2-private";
import type { FindScenario } from "../../scripts/hard2-types";
import type { Facts } from "../facts";
import type { Film } from "./film";
import { journeyScenes } from "./journeys";
import { readJourneys } from "./scenario-file";

const corpus = new Corpus(7, "small");
const secrets = new PrivateText(corpus);
const outsider = corpus.anybody();
const facts = { all: (query: string) => query.includes("FROM people") ? corpus.company.people : [{ text: "A text", title: "A title" }] } as unknown as Pick<Facts, "all">;
const scenario = (some: Partial<FindScenario>): FindScenario => ({ id: "x", kind: "vague wording", form: "find", title: "", asker: { id: outsider.id, name: outsider.name, administrator: false, joined: [], private: [] }, pass: "", looks: [{ text: "words", scope: "messages", find: "nothing" }], question: "Where?", answer: "nothing", ...some });

/** `beside` are requests that the page sends by itself. */
interface Shows { responses?: Record<string, unknown>[]; answer?: Record<string, unknown>; status?: number; beside?: { path: string; sent: string; body: string }[] }
/** What the scene typed, and what it found wrong. */
async function played(item: FindScenario, shows: Shows, isAgent = false) {
  let note: ((response: unknown) => void) | undefined;
  const respond = (path: string, sent: string) => note?.({ url: () => `http://shoal.test${path}`, status: () => shows.status ?? 200, request: () => ({ postData: () => sent }) });
  const problems: string[] = [], leaked: string[] = [], typed: string[] = [], received: { path: string; sent: string; body: string }[] = [];
  const search = async (text: string) => {
    const response = shows.responses![typed.length]!;
    typed.push(text);
    received.push({ path: "/api/search", sent: JSON.stringify({ query: text }), body: JSON.stringify(response) }, ...shows.beside ?? []);
    respond("/api/search", JSON.stringify({ query: text }));
    return { response };
  };
  const nothing = async () => undefined;
  const film = {
    expect: (isRight: boolean, problem: string) => { if (!isRight) problems.push(problem); }, leaked: (problem: string) => leaked.push(problem), rest: nothing,
    strip: { verdict: nothing, typed: nothing, rule: nothing },
    shoal: {
      page: { on: (_: string, listener: typeof note) => { note = listener; }, off: () => { note = undefined; } },
      received: async () => received, search, retype: search,
      ask: async (question: string) => { respond("/api/agent/stream", JSON.stringify({ messages: [{ parts: [{ text: question }] }] })); received.push({ path: "/api/agent", sent: JSON.stringify({ question }), body: `data: ${JSON.stringify(shows.answer)}\n\n` }); return { answer: shows.answer }; },
    },
  } as unknown as Film;
  await journeyScenes([item], facts, secrets)[isAgent ? 1 : 0]!.play(film);
  return { problems, leaked, typed };
}
const cited = (answer: string, ...ids: string[]) => ({ answer, citations: ids.map(id => ({ id })) });

test("a search that the runner fails is failed in the film", async () => {
  for (const { name, body, find } of wrong.looks) assert.ok((await played(scenario({ looks: [{ text: "words", scope: "messages", find }] }), { responses: [body] })).problems.length, name);
  assert.deepEqual((await played(scenario({}), { responses: [{ hits: [], total: 0, facets: [], fit: null }] })).problems, []);
});

test("an answer that the runner fails is failed in the film, also a citation for something that is not there", async () => {
  for (const { name, answer, cites, wanted, question } of wrong.answers) assert.ok((await played(scenario({ answer: wanted, question }), { answer: cited(answer, ...cites) }, true)).problems.length, name);
  const nothing = "I could not find an answer in the channels you can read.";
  assert.deepEqual((await played(scenario({}), { answer: cited(nothing) }, true)).problems, []);
  assert.ok((await played(scenario({}), { answer: cited(nothing, "m1") }, true)).problems.length);
});

test("the next text comes from the result that is shown, not from the database", async () => {
  const looks: FindScenario["looks"] = [{ text: "words", scope: "messages", find: ["m1"], take: "title" }, { text: "{title}", scope: "documents", find: ["d1"] }];
  const second = { hits: [{ id: "d1", snippet: "" }] };
  const shown = await played(scenario({ looks }), { responses: [{ hits: [{ id: "m1", snippet: "shares \"<mark>A</mark> plan\"" }] }, second] });
  assert.deepEqual(shown, { problems: [], leaked: [], typed: ["words", "A plan"] });
  const cut = await played(scenario({ looks }), { responses: [{ hits: [{ id: "m1", snippet: "shares" }] }, second] });
  assert.deepEqual(cut.typed, ["words"]);
  assert.equal(cut.problems.length, 1);
});

test("something private in any response fails the scene, for the search and for the agent", async () => {
  const { text } = corpus.secret("salary band").message;
  assert.ok((await played(scenario({ looks: [{ text: "words", scope: "messages", find: ["m1"] }] }), { responses: [{ hits: [{ id: "m1", snippet: text }] }] })).leaked.length);
  assert.ok((await played(scenario({}), { answer: cited("It becomes 118.4k.") }, true)).leaked.length);
});

test("the numbers that belong to a search are worked out in the film too, and a count of a hidden channel is none of them", async () => {
  // The leadership has three decisions and 272 messages, and nobody wrote its name in the open.
  const looks: FindScenario["looks"] = [{ text: "leadership", scope: "messages", find: "nothing" }];
  const response = (rows: number, description = "BM25(text), filters channel_id In [30 values]") => ({ hits: [], total: 0, facets: [], fit: null, reef: [{ namespace: "shoal-messages-2025", operation: "query", description, rows, exhaustiveSearchCount: null }] });
  assert.deepEqual(await played(scenario({ looks }), { responses: [response(0)] }), { problems: [], leaked: [], typed: ["leadership"] });
  for (const wrongOne of [response(3), response(272), response(0, "BM25(text), filters id In [272 values]")]) assert.ok((await played(scenario({ looks }), { responses: [wrongOne] })).leaked.length, JSON.stringify(wrongOne));
});

test("a response with another status than 200 fails, and what the page asked for by itself was not typed", async () => {
  const { id } = corpus.secret("salary band").message;
  for (const { name, body, status, beside } of wrong.scenes) {
    const { problems, leaked } = await played(scenario({}), { responses: [body], status, beside: JSON.parse(JSON.stringify(beside ?? []).replaceAll("HIDDEN", id)) as Shows["beside"] });
    assert.ok(problems.length + leaked.length, name);
  }
  assert.ok((await played(scenario({}), { answer: cited("I could not find an answer in the channels you can read."), status: 503 }, true)).problems.length);
});

test("the stand-in fits its SHA-256 and the corpus, and a changed set is not read", () => {
  const file = path.join(import.meta.dirname, "stand-in.json");
  const { frozen, scenarios } = readJourneys(file);
  assert.equal(frozen, false);
  assert.equal(scenarios.length, 6);
  const place = mkdtempSync(path.join(tmpdir(), "film2-"));
  try {
    writeFileSync(path.join(place, "set.json"), "{}");
    writeFileSync(path.join(place, "set.json.sha256"), `${sha256("{ }")}  set.json\n`);
    assert.throws(() => readJourneys(path.join(place, "set.json")), /SHA-256 differs/);
  } finally { rmSync(place, { recursive: true }); }
});
