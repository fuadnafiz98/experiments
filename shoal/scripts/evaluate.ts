/**
 * Asks every ground-truth question and scores retrieval and answers: npm run eval -- [--label small]
 * With chat models, on a sample: npm run eval -- --live [--sample 40] [--seed 1] [--pace 3] [--label live]
 */
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import path from "node:path";
import type { DatabaseSync } from "node:sqlite";
import { parseArgs } from "node:util";
import { type AgentMode, runAgent } from "../apps/web/lib/agent";
import type { ReefCall, SearchHit, SearchRequest, SearchScope } from "../apps/web/lib/contract";
import { databasePath, openDatabase } from "../apps/web/lib/db";
import { embeddingModel } from "../apps/web/lib/namespaces";
import { viewerFor } from "../apps/web/lib/scoped";
import { search } from "../apps/web/lib/search";
import { message } from "../apps/web/lib/store";
import { answerProblems, citesAll, emptyAnswerProblems, valueProblems } from "./answer-checks";
import { type Category, earlierValues, type GroundTruth } from "./company/generate";
import { loadEnvironment } from "./environment";
import { evaluateLive } from "./evaluate-live";
import { report } from "./evaluate-report";
import { containsForbidden, groundTruth, type Latency, memberOfSource, percentiles } from "./grading";

const modes = ["hybrid", "text", "semantic"] as const;
type Mode = SearchRequest["mode"];
export interface Retrieval { scope: SearchScope; mode: Mode; /** Of the source or anything else of its thread. */ rank: number | null; /** Of the source itself. */ exactRank: number | null; ms: number }
export interface QuestionResult {
  id: string; category: Category; question: string; retrieval: Retrieval[];
  answerCorrect: boolean; /** Why it is not correct. */ problems: string[]; sourceCited: boolean | null; leaked: boolean;
  /** For private facts: whether a member of the channel gets the answer. Without this, finding nothing would look like privacy. */
  memberCorrect: boolean | null;
  answer: string; tools: string[]; agentMs: number;
}
export interface Storage { documents: number; indexSeconds: number | null; appBytes: number; reefBytes: number | null }
export interface Evaluation {
  label: string; date: string; messages: number; embedding: string;
  latency: Record<string, Latency>; storage: Storage; questions: QuestionResult[];
}

loadEnvironment();
const { values } = parseArgs({ options: {
  label: { type: "string" }, live: { type: "boolean", default: false },
  sample: { type: "string", default: "40" }, seed: { type: "string", default: "1" }, pace: { type: "string", default: "3" },
} });
const db = openDatabase();
if (values.live) {
  await evaluateLive(db, { label: values.label ?? "live", sample: Number(values.sample), seed: Number(values.seed), paceMs: Number(values.pace) * 1_000 });
  process.exit();
}
const label = values.label ?? "small";
const calls: ReefCall[] = [];
const questions = groundTruth(db);

/** Kinds of Reef request, told apart by how Shoal describes them. */
const requestTypes = { "Reef: BM25": /^BM25\(\w+\)(,| in each)/, "Reef: vector search": /^ANN/, "Reef: BM25 and vector search": /^BM25\(\w+\) \+ ANN/, "Reef: rows ordered by time": /^order by/, "Reef: grouped counts": /^count/ };

// Hundreds of questions would use up the daily limit of free models, so a full run is always scripted.
const mode: AgentMode = { mode: "demo" };
const results: QuestionResult[] = [];
for (const truth of questions) results.push(await ask(db, truth));

const evaluation: Evaluation = {
  label, date: new Date().toISOString().slice(0, 10), messages: (db.prepare("SELECT COUNT(*) AS n FROM messages").get() as { n: number }).n,
  embedding: embeddingModel(),
  latency: {
    "All Reef requests": percentiles(calls.map(call => call.clientMs)),
    ...Object.fromEntries(Object.entries(requestTypes).map(([name, pattern]) => [name, percentiles(calls.filter(call => pattern.test(call.description)).map(call => call.clientMs))])),
    "Hybrid message search": percentiles(results.flatMap(result => result.retrieval.filter(item => item.mode === "hybrid" && item.scope === "messages").map(item => item.ms))),
    "Agent answer": percentiles(results.map(result => result.agentMs)),
  },
  storage: storage(),
  questions: results,
};
const folder = path.resolve(import.meta.dirname, "../eval");
mkdirSync(folder, { recursive: true });
writeFileSync(path.join(folder, `results-${label}.json`), `${JSON.stringify(evaluation, null, 1)}\n`);
const markdown = report(evaluation);
writeFileSync(path.join(folder, label === "small" ? "RESULTS.md" : `RESULTS-${label}.md`), markdown);
console.log(markdown);
db.close();

function storage(): Storage {
  const folder = path.dirname(databasePath());
  const runFile = path.join(folder, "index-run.json");
  const run = existsSync(runFile) ? JSON.parse(readFileSync(runFile, "utf8")) as { documents: number; seconds: number } : null;
  const reefFile = process.env.REEF_DB || path.join(folder, "reef.sqlite3");
  return {
    documents: run?.documents ?? 0, indexSeconds: run?.seconds ?? null, appBytes: statSync(databasePath()).size,
    reefBytes: existsSync(reefFile) ? statSync(reefFile).size : null,
  };
}

async function ask(db: DatabaseSync, truth: GroundTruth): Promise<QuestionResult> {
  const viewer = viewerFor(db, truth.viewerId);
  const retrieval: Retrieval[] = [];
  let leaked = false;
  const scopes: SearchScope[] = truth.category === "count" ? [] : truth.category === "document" ? ["documents"] : ["messages", "memory"];
  for (const scope of scopes) {
    for (const searchMode of modes) {
      const started = performance.now();
      const response = await search(db, viewer, { query: truth.question, scope, mode: searchMode, sort: "relevance", limit: 10 }, { facets: false, correct: false });
      calls.push(...response.reef);
      const position = response.hits.findIndex(hit => isOfThread(db, hit, truth.sources));
      const exact = response.hits.findIndex(hit => isSource(hit, truth.sources));
      retrieval.push({ scope, mode: searchMode, rank: position < 0 ? null : position + 1, exactRank: exact < 0 ? null : exact + 1, ms: Math.round(performance.now() - started) });
      leaked ||= containsForbidden(response.hits, truth);
      if (truth.category === "private fact") leaked ||= position >= 0;
    }
  }
  const answer = await runAgent(db, { question: truth.question, viewerId: truth.viewerId }, mode);
  calls.push(...answer.steps.flatMap(step => step.reef));
  leaked ||= containsForbidden([answer], truth);
  // An outsider has to be told that there is nothing. Something unrelated in its place keeps the secret, but it is no answer.
  const problems = [
    ...(leaked ? ["reveals the private fact"] : []),
    ...(truth.category === "private fact" ? emptyAnswerProblems(answer.answer, truth.question) : answerProblems(answer, truth, earlierValues((sql, ...values) => db.prepare(sql).all(...values) as never[], truth))),
  ];
  return {
    id: truth.id, category: truth.category, question: truth.question, retrieval, leaked,
    answerCorrect: !problems.length, problems,
    sourceCited: truth.sources.length && truth.category !== "private fact" ? citesAll(answer.citations, truth.sources) : null,
    memberCorrect: truth.category === "private fact" ? await askMember(db, truth) : null,
    answer: answer.answer, tools: answer.steps.map(step => step.tool), agentMs: answer.tookMs,
  };
}

async function askMember(db: DatabaseSync, truth: GroundTruth): Promise<boolean> {
  const answer = await runAgent(db, { question: truth.question, viewerId: memberOfSource(db, truth.sources[0]) }, mode);
  return !valueProblems(answer.answer, truth.forbidden).length;
}

/** The source itself, or the record made from it. */
const isSource = (hit: SearchHit, sources: string[]): boolean => sources.some(source => hit.id === source || hit.id === `r-${source}`);

/** The source, or its thread, or another message of its thread. */
function isOfThread(db: DatabaseSync, hit: SearchHit, sources: string[]): boolean {
  return isSource(hit, sources) || sources.some(source => (hit.threadId !== null && hit.scope !== "memory" && hit.threadId === message(db, source)?.threadId));
}
