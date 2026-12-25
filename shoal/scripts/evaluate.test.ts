import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import type { DatabaseSync } from "node:sqlite";
import type { AgentAnswer } from "../apps/web/lib/contract";
import { openDatabase, transaction } from "../apps/web/lib/db";
import { answerProblems } from "./answer-checks";
import { generateCompany, type GroundTruth } from "./company/generate";
import { saveCompany } from "./company/save";
import type { Evaluation, QuestionResult } from "./evaluate";
import { grade, type LiveQuestion, type LiveResult } from "./evaluate-live";
import { liveReport } from "./evaluate-live-report";
import { report } from "./evaluate-report";

let folder: string;
let db: DatabaseSync;
const company = generateCompany(7, "small");
before(() => {
  folder = mkdtempSync(path.join(tmpdir(), "shoal-evaluate-"));
  db = openDatabase(path.join(folder, "shoal.db"));
  transaction(db, () => saveCompany(db, company));
});
after(() => { db.close(); rmSync(folder, { recursive: true, force: true }); });

const row = <T>(sql: string, ...values: string[]) => db.prepare(sql).get(...values) as T;
const citing = (text: string, ids: string[]): AgentAnswer => ({
  answer: text, steps: [{ tool: "search", reef: [] }],
  citations: ids.map((id, index) => ({ n: index + 1, scope: "messages", quote: "", ...row<object>("SELECT id, channel_id AS channelId, thread_id AS threadId FROM messages WHERE id = ?", id) })),
} as unknown as AgentAnswer);
const question = (truth: GroundTruth) => truth as unknown as LiveQuestion;

test("a live answer cites the source itself or only its thread", () => {
  const replies = (id: string) => row<{ id: string; thread: string } | undefined>("SELECT other.id, other.thread_id AS thread FROM messages m JOIN messages other ON other.thread_id = m.thread_id AND other.id <> m.id WHERE m.id = ?", id);
  const truth = company.groundTruth.find(item => item.category === "superseded decision" && replies(item.sources[0]!))!;
  const [source] = truth.sources;
  const text = `${truth.expected.join(". ")}.`;
  assert.deepEqual(grade(db, question(truth), citing(text, [source!])), { problems: [], cited: true, threadCited: true });
  assert.deepEqual(grade(db, question(truth), citing(text, [replies(source!)!.id])), { problems: [], cited: false, threadCited: true });
});

test("a live answer to a question without an answer has to say so and nothing else", () => {
  const nothing = { ...question(company.groundTruth[0]!), expected: [], forbidden: [], sources: [] };
  assert.deepEqual(grade(db, nothing, citing("I could not find that in the channels you can read.", [])).problems, []);
  assert.notDeepEqual(grade(db, nothing, citing("There is no doubt: the budget is 40,000 euros.", [])).problems, []);
});

test("an answer without its source is not correct", () => {
  assert.deepEqual(answerProblems({ answer: "It is 35 days.", citations: [{ id: "m9" }] }, { expected: ["35 days"], sources: ["m9"] }), []);
  assert.deepEqual(answerProblems({ answer: "It is 35 days.", citations: [{ id: "m2" }] }, { expected: ["35 days"], sources: ["m9"] }), ["does not cite the source m9"]);
  // A count has no source.
  assert.deepEqual(answerProblems({ answer: "There are 81.", citations: [] }, { expected: ["81"], sources: [] }), []);
  const live = { ...question(company.groundTruth[0]!), problems: [], cited: false, threadCited: true, failure: null, answer: { ...citing("x", []), tookMs: 1, mode: "live", model: "m", modelCalls: [], timing: { modelMs: 1, reefMs: 1, firstTextMs: 1 } } } as unknown as LiveResult;
  const text = liveReport({ date: "2026-12-24", messages: 1, models: ["m"], embedding: "e", wanted: 2, seed: 1, results: [live, { ...live, cited: true }] });
  assert.match(text, /^1\/2 \(50%\) of the answers are correct/m);
  assert.match(text, /Right values without their source/);
});

const latency = { p50: 1, p95: 1 };
test("both reports give the thing itself and its thread apart", () => {
  const item: QuestionResult = {
    id: "q1", category: "document", question: "Which speed?", retrieval: (["hybrid", "text", "semantic"] as const).flatMap(mode => (["messages", "memory", "documents"] as const).map(scope => ({ scope, mode, rank: 1, exactRank: 9, ms: 1 }))),
    answerCorrect: false, problems: ["does not say \"0.9\""], sourceCited: false, leaked: false, memberCorrect: null, answer: "10.9", tools: [], agentMs: 1,
  };
  const evaluation = { date: "2026-12-24", messages: 1, embedding: "local/hash-v1", latency: new Proxy({}, { get: () => latency }), storage: { documents: 1, indexSeconds: 1, appBytes: 1, reefBytes: 1 }, questions: [item] } as unknown as Evaluation;
  const text = report(evaluation);
  assert.match(text, /Hit@5 \| Hit@10 \| Thread@5/);
  assert.match(text, /The answer does not say "0\.9"/);
  const live = { ...question(company.groundTruth[0]!), problems: [], cited: false, threadCited: true, answer: { ...citing("x", []), tookMs: 1, mode: "live", model: "m", modelCalls: [], timing: { modelMs: 1, reefMs: 1, firstTextMs: 1 } }, failure: null } as unknown as LiveResult;
  assert.match(liveReport({ date: "2026-12-24", messages: 1, models: ["m"], embedding: "e", wanted: 1, seed: 1, results: [live] }), /Source cited \| Thread cited/);
});
