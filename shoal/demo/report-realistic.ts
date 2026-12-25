/** Turns the stored runs of the realistic suite into RESULTS-realistic.md. The text about the method is in realistic-method.md. */
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import type { Level } from "../scripts/answer-checks";
import type { Timing } from "./driver";
import { type FoundBy, looksAt, type Reached } from "./realistic";
import type { PlainSearch } from "./realistic-suite";
import { cell, ms, type Outcome, percentile, remeasure, type Run, table } from "./report";
import { checksVersion } from "./scenarios";

export interface JourneyOutcome extends Outcome { foundBy?: FoundBy | null; attempt?: number; reached?: Reached | null; startsAt?: string; plain?: PlainSearch | null }
export interface JourneyRun extends Omit<Run, "outcomes"> { label: string; corrected?: string; /** What a run with a chat model cost, by the provider's own count. */ usd?: number; ownWords: { texts: number; words: number; withoutSharedWord: number }; outcomes: JourneyOutcome[] }

const both = (values: number[]) => values.length ? `${ms(percentile(values, 0.5))} / ${ms(percentile(values, 0.95))}` : "";
const embeddingMs = ({ reef }: Timing) => reef.reduce((sum, call) => sum + (call.embeddingMs ?? 0), 0);
const modelMs = ({ agent, help }: Timing) => agent?.modelMs ?? help?.modelMs ?? 0;

const ways = ["search", "help", "agent"] as const;
type Way = (typeof ways)[number];
type Levels = Record<Way, Level | null>;

const better = (a: Level | null, b: Level | null): Level | null => a === "exact" || b === "exact" ? "exact" : a ?? b;
const judgedNow = (item: JourneyOutcome) => item.checks === checksVersion;
const inSight = (rank: number | null | undefined) => typeof rank === "number" && rank <= looksAt;

/**
 * What the first typed text had found after each step. Null when the journey looks for no single thing. Each step includes the ones
 * before it, because the person had them on screen. Somebody who starts at the agent sees neither the search nor the help: what they
 * would have shown is asked for beside the journey, and says nothing about the answer. The agent then counts only by its own answer.
 */
export function steps(item: JourneyOutcome): Levels | null {
  const { reached, plain } = item;
  if (!reached && !plain) return null;
  const search = reached ? reached.search : inSight(plain!.hybrid) ? "exact" : inSight(plain!.hybridConversation) ? "conversation" : null;
  const help = better(search, reached ? reached.help : plain!.help ?? null);
  return { search, help, agent: reached ? better(help, reached.agent) : item.correct ? "exact" : null };
}

const range = (values: number[]) => Math.min(...values) === Math.max(...values) ? String(values[0]) : `${Math.min(...values)} to ${Math.max(...values)}`;

/** One table line per way to start, with the lowest and highest count when there are several runs. */
export function threeNumbers(runs: JourneyRun[]): string {
  const row = (name: string, belongs: (item: JourneyOutcome) => boolean): string[] => {
    const perRun = runs.map(run => run.outcomes.filter(belongs).flatMap(item => steps(item) ?? []));
    const count = (way: Way, levels: Level[]) => range(perRun.map(items => items.filter(item => item[way] !== null && levels.includes(item[way])).length));
    return [name, range(perRun.map(items => items.length)), ...ways.flatMap(way => [count(way, ["exact"]), count(way, ["exact", "conversation"])])];
  };
  return table(["Person starts at", "Journeys", "Search only", "Conversation", "Then with help", "Conversation", "Then via the agent", "Conversation"], [
    row("Search, quick search or memory page", item => Boolean(item.reached)), row("Agent", item => !item.reached), row("All", () => true),
  ]);
}

const others = (runs: JourneyRun[]): string => {
  const chapters = [...new Set(runs.flatMap(run => run.outcomes.filter(item => !steps(item)).map(item => item.chapter)))];
  return table(["Journeys that look for no single thing", "Journeys", "Correct"], chapters.map(chapter => {
    const perRun = runs.map(run => run.outcomes.filter(item => item.chapter === chapter && !steps(item)));
    return [chapter, range(perRun.map(items => items.length)), range(perRun.map(items => items.filter(item => item.correct).length))];
  }));
};

const waits: [string, (timing: Timing) => boolean][] = [
  ["Direct search, filters and lists", timing => !timing.agent && !timing.help],
  ["Help on the search page, counted from the last key", timing => timing.help !== undefined],
  ["Agent answers", timing => timing.agent !== undefined],
];

function latency(outcomes: JourneyOutcome[]): string {
  const timings = outcomes.flatMap(item => item.timings);
  return table(["Wait, p50 / p95", "Samples", "First part", "Complete", "Reef without embedding", "Embedding provider", "Chat model"], waits.map(([name, belongs]) => {
    const items = timings.filter(belongs);
    return [name, String(items.length), both(items.map(item => item.firstMs)), both(items.map(item => item.doneMs)), both(items.map(item => Math.max(0, item.reefMs - embeddingMs(item)))), both(items.map(embeddingMs)), items.some(item => modelMs(item) > 0) ? both(items.map(modelMs)) : "none"];
  }));
}

/** What the chat models were asked and what it cost. */
function modelUse(run: JourneyRun): string {
  const timings = run.outcomes.flatMap(item => item.timings);
  const answers = timings.flatMap(timing => timing.agent ?? []);
  const sum = (count: (agent: NonNullable<Timing["agent"]>) => number) => answers.reduce((total, agent) => total + count(agent), 0);
  const rewritings = timings.filter(timing => timing.help?.model).length;
  const tokens = sum(agent => agent.inputTokens ?? 0);
  return [`${sum(agent => agent.modelCalls)} model calls for ${answers.length} answers, ${sum(agent => agent.failedCalls)} of them failed, and ${rewritings} to write searches.`,
    tokens ? `The answers took ${tokens.toLocaleString("en")} tokens in and ${sum(agent => agent.outputTokens ?? 0).toLocaleString("en")} out.` : "",
    run.usd === undefined ? "" : `The run cost ${run.usd.toFixed(3)} USD, embeddings included.`].filter(Boolean).join(" ");
}

const wrong = ({ outcomes }: JourneyRun): string => outcomes.filter(item => !item.correct).map(item => `- **${item.id}**, ${cell(item.ask)}: ${cell((item.problems[0] ?? "").slice(0, 300))}`).join("\n") || "None.";

function everything(run: JourneyRun): string {
  const shown = (level: Level | null) => level === "exact" ? "found" : level === "conversation" ? "conversation only" : "no";
  return table(["Journey", "Viewer", "Types", "Search only", "Then with help", "Then via the agent"], run.outcomes.map(item => {
    const levels = steps(item);
    return [item.title, item.viewer, cell(item.ask), ...(levels ? ways.map(way => shown(levels[way])) : ["", "", item.correct ? "correct" : "**wrong**"])];
  }));
}

/** Runs of the same version of the app belong together: "final", "final-2" and "final-3". */
export const groupOf = ({ mode, label }: Pick<JourneyRun, "mode" | "label">): string => `${mode} ${label.replace(/-\d+$/, "")}`;

function currentGroup(runs: JourneyRun[]): string {
  const [first] = runs;
  const { mode, label } = first!;
  const models = [...new Set(runs.flatMap(run => run.outcomes.flatMap(item => item.timings.flatMap(timing => timing.agent?.model ?? timing.help?.model ?? []))))];
  return [
    `## ${mode === "live" ? "Live" : "Demo"} mode, ${label.replace(/-\d+$/, "")}`,
    `${runs.length} ${runs.length === 1 ? "run" : "runs"}, ${runs.map(run => run.startedAt.slice(0, 10)).join(", ")}.${models.length ? ` Models: ${models.join(", ")}.` : " No chat model."}${runs.length > 1 ? " Lowest and highest count of the runs." : ""}`,
    `Journeys in which the first typed text had led to the thing itself, and beside it those where at least another message of the conversation was shown. For people who start at the search, each step includes the ones before it. People who start at the agent see neither search nor help. Their first two numbers come from the same text sent to both beside the journey, and the last one counts their correct answers only. The search and the help show ${looksAt} things each.`,
    threeNumbers(runs), others(runs), ...(mode === "live" ? runs.map(modelUse) : []), "### How long it takes", latency(runs.flatMap(run => run.outcomes)),
    ...runs.flatMap((run, index) => [`### Every journey${runs.length > 1 ? `, run ${index + 1}` : ""}`, everything(run), "What is wrong:", wrong(run)]),
  ].join("\n\n");
}

/** Of a run that the earlier checks judged only the ranks of the plain search and the times still say something. */
function withdrawn(runs: JourneyRun[]): string {
  const name = ({ mode, label }: JourneyRun) => `${mode === "live" ? "Live" : "Demo"} mode, ${label}`;
  const plain = (run: JourneyRun) => run.outcomes.flatMap(item => item.plain ?? []);
  const found = (run: JourneyRun, mode: "text" | "hybrid") => `${plain(run).filter(item => inSight(item[mode])).length} of ${plain(run).length}`;
  const largest = runs.reduce((most, run) => run.outcomes.length >= most.outcomes.length ? run : most);
  return [
    "## Runs of 2026-12-23, judged by the earlier checks",
    `The first typed text, sent once to the plain search without filters. It counts if any message of the conversation is among the first ${looksAt}. How often the thing itself is there was not stored.`,
    table(["Run", "Played", "Conversation found, hybrid search", "Conversation found, words only", "The thing itself", "Then with help", "Then via the agent"], runs.map(run => [name(run), `${run.outcomes.length}`, found(run, "hybrid"), found(run, "text"), remeasure, remeasure, remeasure])),
    ...runs.filter(run => run.mode === "live").map(run => `${name(run)}: ${modelUse(run)}`),
    ...runs.flatMap(run => [`### How long it takes, ${name(run)}`, latency(run.outcomes)]),
    `### Every journey, ${name(largest)}`,
    table(["Journey", "Viewer", "Types", "Rank of the conversation in plain hybrid search"], largest.outcomes.map(item => [item.title, item.viewer, cell(item.ask), item.plain ? String(item.plain.hybrid ?? "not in 20") : ""])),
  ].join("\n\n");
}

const results = path.join(import.meta.dirname, "results");

/** Further runs of the same version, stored by `--label final-2` and so on. */
function repeatsOf(runs: JourneyRun[]): JourneyRun[] {
  const known = new Set(runs.map(({ mode, label }) => `${mode}-${label}`));
  return runs.flatMap(({ mode, label }) => Array.from({ length: 9 }, (_, index) => `${mode}-${label}-${index + 2}`).filter(name => !known.has(name)).map(name => path.join(results, `realistic-${name}.json`)))
    .filter(file => existsSync(file)).map(file => JSON.parse(readFileSync(file, "utf8")) as JourneyRun);
}

export function realisticReport(given: JourneyRun[]): string {
  const runs = [...given, ...repeatsOf(given)];
  const current = runs.filter(run => run.outcomes.every(judgedNow));
  const earlier = runs.filter(run => !run.outcomes.every(judgedNow));
  const { ownWords, embedModel, messages } = runs[0]!;
  return `# Results of the realistic journeys

People who are unsure, misspell, ramble, remember the wrong person, year or channel, or look for something that does not exist. Played in a browser with ${messages.toLocaleString("en")} generated messages and embeddings from ${embedModel}.
Written by \`npm run demo -- --suite realistic\` from the runs in \`results/\` and the text in \`realistic-method.md\`.

The people type ${ownWords.texts} texts with a target, ${ownWords.words} words in total without filler. ${ownWords.withoutSharedWord} texts share no word stem with what they look for, ${ownWords.texts - ownWords.withoutSharedWord} share one, none more. The suite refuses to run otherwise.

${current.length ? "" : `**No run has been judged by the current checks yet. How many journeys end well is ${remeasure}.**\n\n`}${readFileSync(path.join(import.meta.dirname, "realistic-method.md"), "utf8").trim()}

${[...[...Map.groupBy(current, groupOf).values()].map(currentGroup), ...(earlier.length ? [withdrawn(earlier)] : [])].join("\n\n")}
`;
}
