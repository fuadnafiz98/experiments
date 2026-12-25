/**
 * Writes eval/RESULTS-neural.md, word-count vectors and a neural model side by side: npm run eval:compare
 * Needs the four results files of `npm run eval` (labels small and neural) and `npm run eval:paraphrases` (labels wordcount and neural).
 */
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import type { SearchScope } from "../apps/web/lib/contract";
import { categories } from "./company/generate";
import type { Evaluation, Retrieval } from "./evaluate";
import type { ParaphraseEvaluation, SearchMode, SearchOutcome } from "./evaluate-paraphrases";
import { percentiles, share, table } from "./grading";

const folder = path.resolve(import.meta.dirname, "../eval");
const read = <T>(name: string) => JSON.parse(readFileSync(path.join(folder, name), "utf8")) as T;
const questions = [read<Evaluation>("results-small.json"), read<Evaluation>("results-neural.json")];
const gists = [read<ParaphraseEvaluation>("results-paraphrases-wordcount.json"), read<ParaphraseEvaluation>("results-paraphrases-neural.json")];

const modes: SearchMode[] = ["text", "semantic", "hybrid"];
const scopes: SearchScope[] = ["messages", "threads", "memory", "documents"];
const ranks = ["Hit@1", "Hit@5", "Hit@10", "MRR"];
const both = (names: string[]) => [...names.map(name => `${name}, word count`), ...names.map(name => `${name}, neural`)];

function quality(items: { rank: number | null }[]): string[] {
  const found = [1, 5, 10].map(rank => share(items.filter(item => item.rank !== null && item.rank <= rank).length, items.length));
  return [...found, items.length ? (items.reduce((sum, item) => sum + (item.rank ? 1 / item.rank : 0), 0) / items.length).toFixed(2) : ""];
}

const answerable = (evaluation: Evaluation) => evaluation.questions.filter(question => question.category !== "private fact");
const retrieval = (evaluation: Evaluation, scope: SearchScope, mode: Retrieval["mode"]) =>
  answerable(evaluation).flatMap(question => question.retrieval.filter(item => item.scope === scope && item.mode === mode));
const questionRows = (["messages", "memory", "documents"] as const).flatMap(scope => modes.map(mode =>
  [scope, mode, String(retrieval(questions[0], scope, mode).length), ...questions.flatMap(evaluation => quality(retrieval(evaluation, scope, mode)))]));

const outcomes = (evaluation: ParaphraseEvaluation, set: SearchOutcome["set"], mode: SearchMode, scope?: SearchScope) =>
  evaluation.outcomes.filter(item => item.set === set && item.mode === mode && (!scope || item.scope === scope));
const gistRows = [undefined, ...scopes].flatMap(scope => modes.map(mode =>
  [scope ?? "all", mode, String(outcomes(gists[0], "paraphrase", mode, scope).length), ...gists.flatMap(evaluation => quality(outcomes(evaluation, "paraphrase", mode, scope)))]));
const typingRows = modes.map(mode => [mode, ...gists.flatMap(evaluation => quality(outcomes(evaluation, "typing errors", mode)))]);

const time = ({ p50, p95 }: { p50: number; p95: number }) => `${p50} / ${p95}`;
const timeRows = scopes.flatMap(scope => modes.map(mode => {
  const [wordCount, neural] = gists.map(evaluation => evaluation.times.filter(item => item.scope === scope && item.mode === mode));
  const embedding = percentiles(neural.map(item => item.embeddingMs));
  return [scope, mode, String(neural.length), time(percentiles(wordCount.map(item => item.ms))), time(percentiles(neural.map(item => item.ms))), embedding.p95 ? time(embedding) : "", embedding.p95 ? time(percentiles(neural.map(item => item.ms - item.embeddingMs))) : ""];
}));

const correct = (evaluation: Evaluation, category?: string) => {
  const items = evaluation.questions.filter(question => !category || question.category === category);
  return share(items.filter(item => item.answerCorrect).length, items.length);
};
const hidden = (evaluation: Evaluation) => {
  const items = evaluation.questions.filter(question => question.category === "private fact");
  return share(items.filter(item => !item.leaked).length, items.length);
};
const missed = outcomes(gists[1], "paraphrase", "hybrid").filter(item => item.rank === null || item.rank > 5);

const markdown = `# Word-count vectors and a neural model side by side

Run on ${gists[1].date} with ${questions[1].messages.toLocaleString("en-US")} messages. Word count: ${questions[0].embedding}. Neural: ${questions[1].embedding} with 512 dimensions, called through the embedding relay. Written by \`npm run eval:compare\`.
Text search uses no vectors, so its two columns should be equal. MRR is the mean of 1 / rank, with 0 for results after the tenth.
The company is generated and its facts are stated in short, clear sentences. In a real chat they are harder to find.

## Searching by the gist

60 things that a person may remember without the words: messages, threads, records and document passages from three years, chosen by a seed. The queries were written by hand before any of them was run.
No query shares a word with its target. The script checks this with Shoal's stemmer and by asking Reef's text index for the target.
Text search can still find a document by another passage, or a message by another part of its thread. The list is in [paraphrases.json](paraphrases.json).

${table(["Scope", "Mode", "Queries", ...both(ranks)], gistRows)}

Hybrid search with the neural model does not have ${missed.length} of the 60 among the first five:

${missed.map(item => `- "${item.query}" (${item.scope}, ${item.rank ? `rank ${item.rank}` : "not among ten"})`).join("\n")}

The weighting of text matches in hybrid search was chosen while looking at these queries, so its row is optimistic. The semantic row has nothing to adjust.

## Typing errors

The ${outcomes(gists[1], "typing errors", "text").length} known questions over messages, with a letter swapped, dropped or doubled in the two longest words.

${table(["Mode", ...both(ranks)], typingRows)}

## The known questions

The questions of [RESULTS.md](RESULTS.md), which share words with their answers.

${table(["Scope", "Mode", "Questions", ...both(ranks)], questionRows)}

## Answers of the scripted agent

${table(["Category", "Word count", "Neural"], [["all", ...questions.map(evaluation => correct(evaluation))], ...categories.map(category => [category, ...questions.map(evaluation => correct(evaluation, category))]), ["private facts kept from outsiders", ...questions.map(hidden)]])}

## Time of one search

Milliseconds, p50 / p95, ${percentiles(gists[1].times.map(() => 0)).count / timeRows.length} searches per row, one after the other. Each text is new, so the embedding model is asked every time. Messages are searched in three namespaces, one for each year.

${table(["Scope", "Mode", "Searches", "Word count", "Neural", "of which embedding", "Neural without embedding"], timeRows)}
`;
writeFileSync(path.join(folder, "RESULTS-neural.md"), markdown);
console.log(markdown);
