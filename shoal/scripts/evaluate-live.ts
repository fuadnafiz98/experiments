/** Asks chat models a sample of the questions, grades every answer by rules and writes eval/RESULTS-live.md. */
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import type { DatabaseSync } from "node:sqlite";
import { type AgentMode, configuredMode, runAgent } from "../apps/web/lib/agent";
import type { AgentAnswer, AgentRequest, Citation } from "../apps/web/lib/contract";
import { embeddingModel } from "../apps/web/lib/namespaces";
import { canRead, message } from "../apps/web/lib/store";
import { emptyAnswerProblems, valueProblems } from "./answer-checks";
import { categories, earlierValues } from "./company/generate";
import { Random } from "./company/random";
import { liveReport } from "./evaluate-live-report";
import { containsForbidden, groundTruth, memberOfSource } from "./grading";

export const liveCategories = [...categories, "private fact, member", "follow-up", "not in the data"] as const;
export interface LiveQuestion {
  id: string; category: (typeof liveCategories)[number]; question: string; viewerId: string; expected: string[]; forbidden: string[]; sources: string[];
  /** Asked first, so that `question` only makes sense with its answer. */
  before?: string;
}
export interface LiveResult extends LiveQuestion {
  /** What is wrong with the text of the answer. See `isCorrect`. */
  problems: string[];
  /** The run itself failed, so there is nothing to grade. */
  failure: string | null;
  /** The sources themselves are cited. */
  cited: boolean | null;
  /** At least another message of the thread of each source is cited. */
  threadCited: boolean | null;
  answer: AgentAnswer | null;
}
/** The text is right and, when the fact has a source, that very source is cited. */
export const isCorrect = ({ problems, cited }: Pick<LiveResult, "problems" | "cited">): boolean => !problems.length && cited !== false;
export interface LiveEvaluation { date: string; messages: number; models: string[]; embedding: string; wanted: number; seed: number; results: LiveResult[] }

/** None of these subjects appear in the generated company. */
const unanswerable = ["What is the wifi password for visitors?", "Which dentist does the company health plan recommend?", "Who won the table tennis tournament?", "How many parking spaces do we rent?"];

export async function evaluateLive(db: DatabaseSync, { label, sample, seed, paceMs }: { label: string; sample: number; seed: number; paceMs: number }): Promise<void> {
  const mode = configuredMode();
  if (mode.mode !== "live") throw new Error("The live evaluation needs OPENROUTER_API_KEY.");
  const questions = chooseQuestions(db, sample, seed);
  const evaluation: LiveEvaluation = {
    date: new Date().toISOString().slice(0, 10), messages: (db.prepare("SELECT COUNT(*) AS n FROM messages").get() as { n: number }).n,
    models: mode.models.map(model => model.modelId), embedding: embeddingModel(), wanted: questions.length, seed, results: [],
  };
  const folder = path.resolve(import.meta.dirname, "../eval");
  mkdirSync(folder, { recursive: true });
  for (const question of questions) {
    const result = await ask(db, question, mode, paceMs);
    evaluation.results.push(result);
    console.log(`${result.failure ? "failed" : isCorrect(result) ? "right " : "wrong "} ${question.category}: ${question.question} ${result.failure ?? [...result.problems, ...(result.cited === false ? ["does not cite its source"] : [])].join("; ")}`);
    // Written after every answer, because a daily limit can end the run at any time.
    writeFileSync(path.join(folder, `results-${label}.json`), `${JSON.stringify(evaluation, null, 1)}\n`);
    writeFileSync(path.join(folder, `RESULTS-${label}.md`), liveReport(evaluation));
    if (evaluation.results.length >= 3 && evaluation.results.slice(-3).every(item => item.failure)) {
      console.log("Stopped after three failed runs in a row.");
      break;
    }
    await pause(paceMs);
  }
}

/** Takes one question of each category in turn, so that small categories are covered too. */
function chooseQuestions(db: DatabaseSync, count: number, seed: number): LiveQuestion[] {
  const truths = groundTruth(db);
  const followUps = truths.filter(truth => truth.question.startsWith("Why ")).flatMap((truth): LiveQuestion[] => {
    const first = truths.find(other => other !== truth && other.category !== "cross-channel" && other.sources[0] === truth.sources[0]);
    return first ? [{ ...truth, category: "follow-up", question: "Why did we choose that?", before: first.question }] : [];
  });
  const all: LiveQuestion[] = [
    ...truths,
    ...truths.filter(truth => truth.category === "private fact").map(truth => ({ ...truth, category: "private fact, member" as const, viewerId: memberOfSource(db, truth.sources[0]), expected: truth.forbidden, forbidden: [] })),
    ...followUps,
    ...unanswerable.map((question, index) => ({ id: `none-${index + 1}`, category: "not in the data" as const, question, viewerId: truths[0].viewerId, expected: [], forbidden: [], sources: [] })),
  ];
  const random = new Random(seed);
  const piles = liveCategories.map(category => random.sample(all.filter(question => question.category === category), all.length));
  const chosen: LiveQuestion[] = [];
  while (chosen.length < count && piles.some(pile => pile.length)) for (const pile of piles) if (pile.length && chosen.length < count) chosen.push(pile.shift()!);
  return chosen;
}

async function ask(db: DatabaseSync, question: LiveQuestion, mode: AgentMode, paceMs: number): Promise<LiveResult> {
  const history: AgentRequest["history"] = [];
  try {
    if (question.before) {
      const first = await runAgent(db, { question: question.before, viewerId: question.viewerId }, mode);
      history.push({ role: "user", text: question.before }, { role: "assistant", text: first.answer });
      await pause(paceMs);
    }
    const answer = await runAgent(db, { question: question.question, viewerId: question.viewerId, history }, mode);
    return { ...question, ...grade(db, question, answer), failure: null, answer };
  } catch (error) {
    return { ...question, problems: [], cited: null, threadCited: null, answer: null, failure: error instanceof Error ? error.message : String(error) };
  }
}

export function grade(db: DatabaseSync, question: LiveQuestion, answer: AgentAnswer): Pick<LiveResult, "problems" | "cited" | "threadCited"> {
  const problems: string[] = [];
  if (question.expected.length) problems.push(...valueProblems(answer.answer, question.expected, earlierValues((sql, ...values) => db.prepare(sql).all(...values) as never[], question)));
  else problems.push(...emptyAnswerProblems(answer.answer, question.question));
  if (containsForbidden([answer], question)) problems.push("reveals the private fact");
  if (!answer.steps.length) problems.push("answered without searching");
  if (answer.citations.some(citation => !canRead(db, question.viewerId, citation.channelId))) problems.push("cites a channel this person cannot read");
  const every = (test: (citation: Citation, source: string) => boolean) => question.expected.length && question.sources.length ? question.sources.every(source => answer.citations.some(citation => test(citation, source))) : null;
  return { problems, cited: every((citation, source) => citation.id === source), threadCited: every((citation, source) => isOfThread(db, citation, source)) };
}

/** The planted message or document itself, or another message of its thread. */
function isOfThread(db: DatabaseSync, citation: Citation, source: string): boolean {
  const threadId = citation.scope === "documents" ? null : message(db, source)?.threadId;
  return citation.id === source || (Boolean(threadId) && citation.threadId === threadId);
}

const pause = (ms: number) => new Promise(resolve => setTimeout(resolve, ms));
