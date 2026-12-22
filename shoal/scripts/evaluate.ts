/** Asks every ground-truth question and scores retrieval and answers: npm run eval -- [--label small] */
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import path from "node:path";
import type { DatabaseSync } from "node:sqlite";
import { parseArgs } from "node:util";
import { configuredMode, runAgent } from "../apps/web/lib/agent";
import type { AgentAnswer, ReefCall, SearchHit, SearchRequest, SearchScope } from "../apps/web/lib/contract";
import { databasePath, openDatabase } from "../apps/web/lib/db";
import { embeddingModel } from "../apps/web/lib/namespaces";
import { viewerFor } from "../apps/web/lib/scoped";
import { search } from "../apps/web/lib/search";
import { message } from "../apps/web/lib/store";
import type { Category, GroundTruth } from "./company/generate";
import { loadEnvironment } from "./environment";
import { report } from "./evaluation-report";

const modes = ["hybrid", "text", "semantic"] as const;
type Mode = SearchRequest["mode"];
export interface Retrieval { scope: SearchScope; mode: Mode; rank: number | null; ms: number }
export interface QuestionResult {
  id: string; category: Category; question: string; retrieval: Retrieval[];
  answerCorrect: boolean; sourceCited: boolean | null; leaked: boolean;
  /** For private facts: whether a member of the channel gets the answer. Without this, finding nothing would look like privacy. */
  memberCorrect: boolean | null;
  answer: string; tools: string[]; agentMs: number;
}
export interface Latency { count: number; p50: number; p95: number }
export interface Storage { documents: number; indexSeconds: number | null; appBytes: number; reefBytes: number | null }
export interface Evaluation {
  label: string; date: string; messages: number; mode: string; model: string | null; embedding: string;
  latency: Record<string, Latency>; storage: Storage; questions: QuestionResult[];
}

loadEnvironment();
const { values } = parseArgs({ options: { label: { type: "string", default: "small" } } });
const db = openDatabase();
const calls: ReefCall[] = [];
const questions = (db.prepare("SELECT id, category, question, viewer_id AS viewerId, expected, forbidden, sources FROM ground_truth ORDER BY rowid").all() as Record<string, string>[])
  .map(row => ({ ...row, expected: JSON.parse(row.expected), forbidden: JSON.parse(row.forbidden), sources: JSON.parse(row.sources) }) as unknown as GroundTruth);
if (!questions.length) throw new Error("The app database has no questions. Run npm run generate and npm run index first.");

/** Kinds of Reef request, told apart by how Shoal describes them. */
const requestTypes = { "Reef: BM25": /^BM25\(\w+\),/, "Reef: vector search": /^ANN/, "Reef: BM25 and vector search": /^BM25\(\w+\) \+ ANN/, "Reef: rows ordered by time": /^order by/, "Reef: grouped counts": /^count/ };

const mode = configuredMode();
const results: QuestionResult[] = [];
for (const truth of questions) results.push(await ask(db, truth));

const evaluation: Evaluation = {
  label: values.label, date: new Date().toISOString().slice(0, 10), messages: (db.prepare("SELECT COUNT(*) AS n FROM messages").get() as { n: number }).n,
  mode: mode.mode, model: mode.mode === "live" ? mode.modelId : null, embedding: embeddingModel(),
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
writeFileSync(path.join(folder, `results-${values.label}.json`), `${JSON.stringify(evaluation, null, 1)}\n`);
const markdown = report(evaluation);
writeFileSync(path.join(folder, values.label === "small" ? "RESULTS.md" : `RESULTS-${values.label}.md`), markdown);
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
      const response = await search(db, viewer, { query: truth.question, scope, mode: searchMode, sort: "relevance", limit: 10 }, { facets: false });
      calls.push(...response.reef);
      const position = response.hits.findIndex(hit => isSource(db, hit, truth.sources));
      retrieval.push({ scope, mode: searchMode, rank: position < 0 ? null : position + 1, ms: Math.round(performance.now() - started) });
      leaked ||= containsForbidden(response.hits, truth);
      if (truth.category === "private fact") leaked ||= position >= 0;
    }
  }
  const answer = await runAgent(db, { question: truth.question, viewerId: truth.viewerId }, mode);
  calls.push(...answer.steps.flatMap(step => step.reef));
  leaked ||= containsForbidden([answer], truth);
  return {
    id: truth.id, category: truth.category, question: truth.question, retrieval, leaked,
    answerCorrect: !leaked && truth.expected.every(value => mentions(answer.answer, value)),
    sourceCited: truth.sources.length && truth.category !== "private fact" ? truth.sources.every(source => answer.citations.some(citation => citation.id === source)) : null,
    memberCorrect: truth.category === "private fact" ? await askMember(db, truth) : null,
    answer: answer.answer, tools: answer.steps.map(step => step.tool), agentMs: answer.tookMs,
  };
}

async function askMember(db: DatabaseSync, truth: GroundTruth): Promise<boolean> {
  const member = db.prepare("SELECT person_id AS id FROM memberships WHERE channel_id = (SELECT channel_id FROM messages WHERE id = ?) ORDER BY person_id LIMIT 1").get(truth.sources[0]) as { id: string };
  const answer = await runAgent(db, { question: truth.question, viewerId: member.id }, mode);
  return truth.forbidden.every(secret => mentions(answer.answer, secret));
}

/** The source itself, a record made from it, or its thread. */
function isSource(db: DatabaseSync, hit: SearchHit, sources: string[]): boolean {
  return sources.some(source => hit.id === source || hit.id === `r-${source}` || (hit.threadId !== null && hit.scope !== "memory" && hit.threadId === message(db, source)?.threadId));
}

function mentions(text: string, value: string): boolean {
  const escaped = value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(`(?<![\\p{L}\\p{N}])${escaped}(?![\\p{L}\\p{N}])`, "iu").test(text);
}

function containsForbidden(value: (SearchHit | AgentAnswer)[], truth: GroundTruth): boolean {
  const text = JSON.stringify(value).replaceAll(/<\/?mark>/g, "");
  return truth.forbidden.some(secret => mentions(text, secret));
}

function percentiles(samples: number[]): Latency {
  const sorted = [...samples].sort((a, b) => a - b);
  const at = (share: number) => sorted[Math.min(sorted.length - 1, Math.ceil(sorted.length * share) - 1)] ?? 0;
  return { count: sorted.length, p50: Math.round(at(0.5)), p95: Math.round(at(0.95)) };
}
