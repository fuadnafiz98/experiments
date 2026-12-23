/** Turns the stored runs of the realistic suite into RESULTS-realistic.md. */
import type { Timing } from "./driver";
import type { FoundBy } from "./realistic";
import type { PlainSearch } from "./realistic-suite";
import { cell, type Outcome, percentile, ms, type Run, table } from "./report";

export interface JourneyOutcome extends Outcome { foundBy?: FoundBy | null; attempt?: number; plain?: PlainSearch | null }
export interface JourneyRun extends Omit<Run, "outcomes"> { label: string; corrected?: string; /** What a run with a chat model cost, by the provider's own count. */ usd?: number; ownWords: { texts: number; words: number; withoutSharedWord: number }; outcomes: JourneyOutcome[] }

const both = (values: number[]) => values.length ? `${ms(percentile(values, 0.5))} / ${ms(percentile(values, 0.95))}` : "";
const right = (items: JourneyOutcome[]) => `${items.filter(item => item.correct).length} of ${items.length}`;
const embeddingMs = ({ reef }: Timing) => reef.reduce((sum, call) => sum + (call.embeddingMs ?? 0), 0);
const modelMs = ({ agent, help }: Timing) => agent?.modelMs ?? help?.modelMs ?? 0;
const looksAt = 5;

/** `beside` are further runs of the same journeys to compare with. */
function byCategory(first: JourneyRun, final: JourneyRun, beside: [string, JourneyRun][] = []): string {
  const ids = new Set(final.outcomes.map(item => item.id));
  const before = first.outcomes.filter(item => ids.has(item.id));
  const row = (name: string, belongs: (item: JourneyOutcome) => boolean) => [name, right(before.filter(belongs)), right(final.outcomes.filter(belongs)), ...beside.map(([, run]) => right(run.outcomes.filter(belongs)))];
  return table(["Category", "First run", "Final", ...beside.map(([name]) => name)], [...[...new Set(final.outcomes.map(item => item.chapter))].map(chapter => row(chapter, item => item.chapter === chapter)), row("All", () => true)]);
}

const waits: [string, (timing: Timing) => boolean][] = [
  ["Direct search, filters and lists", timing => !timing.agent && !timing.help],
  ["Help on the search page, counted from the last key", timing => timing.help !== undefined],
  ["Agent answers", timing => timing.agent !== undefined],
];

function latency({ outcomes }: JourneyRun): string {
  const timings = outcomes.flatMap(item => item.timings);
  return table(["Wait, p50 / p95", "Samples", "First part", "Complete", "Reef without embedding", "Embedding provider", "Chat model"], waits.map(([name, belongs]) => {
    const items = timings.filter(belongs);
    return [name, String(items.length), both(items.map(item => item.firstMs)), both(items.map(item => item.doneMs)), both(items.map(item => Math.max(0, item.reefMs - embeddingMs(item)))), both(items.map(embeddingMs)), items.some(item => modelMs(item) > 0) ? both(items.map(modelMs)) : "none"];
  }));
}

/** What a search with the first typed text would have shown by itself, against what the person got in the end. */
function assistance(run: JourneyRun): string {
  const withTarget = run.outcomes.filter(item => item.plain);
  const inSight = (rank: number | null | undefined) => typeof rank === "number" && rank <= looksAt;
  const missed = withTarget.filter(item => !inSight(item.plain!.hybrid));
  const rescued = missed.filter(item => item.correct);
  const by = (who: FoundBy) => run.outcomes.filter(item => item.correct && item.foundBy === who).length;
  return [
    `${withTarget.length} journeys look for one thing. The first text that the person types, sent once to the plain search, shows it among the first ${looksAt} results for ${withTarget.filter(item => inSight(item.plain!.text)).length} with word matching and for ${withTarget.length - missed.length} with hybrid search.`,
    `Of the ${missed.length} that hybrid search alone misses, ${rescued.length} end well. That is ${Math.round(rescued.length / withTarget.length * 100)} % of these journeys in which something beyond the first direct search found the answer: ${rescued.filter(item => item.foundBy === "help").length} by help on the page, ${rescued.filter(item => item.foundBy === "agent").length} by the agent, ${rescued.filter(item => item.foundBy === "search").length} by another try or without the filters.`,
    `Over all correct journeys with a target, ${by("search")} were found by the search itself, ${by("help")} by help on the page and ${by("agent")} by the agent, most of which were asked there from the start.`,
  ].join("\n\n");
}

const wrong = ({ outcomes }: JourneyRun): string => outcomes.filter(item => !item.correct).map(item => `- **${item.id}**, ${item.ask}: ${cell(item.problems[0]!.slice(0, 220))}`).join("\n") || "None.";

/** The first run in live mode played fewer journeys than the final one. */
const firstResult = ({ outcomes }: JourneyRun, id: string): string => {
  const outcome = outcomes.find(item => item.id === id);
  return !outcome ? "not played" : outcome.correct ? "correct" : "wrong";
};

function everything(first: JourneyRun, final: JourneyRun): string {
  return table(["Journey", "Viewer", "Types", "First run", "Final", "Found by", "Rank in plain hybrid search"], final.outcomes.map(item => [
    item.title, item.viewer, cell(item.ask), firstResult(first, item.id), item.correct ? "correct" : "**wrong**", item.correct ? item.foundBy ?? "" : "",
    item.plain ? String(item.plain.hybrid ?? "not in 20") : "",
  ]));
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

const sections: { mode: "demo" | "live"; title: string; before: string; labels: [string, string] }[] = [
  { mode: "demo", title: "Demo mode: vectors and scripted rules, no chat model", before: "In the first run, before the app was changed", labels: ["first", "final"] },
  { mode: "live", title: "Live mode: all journeys with a paid chat model", before: "In the first run with this model, before two faults that it exposed were fixed", labels: ["paid-first", "paid-final"] },
  { mode: "live", title: "Live mode: a sample with free chat models", before: "In the first run, before the app was changed", labels: ["first", "final"] },
];

export function realisticReport(runs: JourneyRun[], notes: string): string {
  const parts = sections.flatMap(({ mode, title, before, labels }) => {
    const [first, final] = labels.map(label => runs.find(run => run.mode === mode && run.label === label));
    if (!first || !final) return [];
    const scripted = mode === "live" && runs.find(run => run.mode === "demo" && run.label === "final");
    // The first live run was a smaller part of the sample. Only what both runs played is compared.
    const played = new Set(first.outcomes.map(item => item.id));
    const same = { ...final, outcomes: final.outcomes.filter(item => played.has(item.id)) };
    const models = [...new Set(final.outcomes.flatMap(item => item.timings.flatMap(timing => timing.agent?.model ?? timing.help?.model ?? [])))];
    return [`## ${title}`, `${right(final.outcomes)} journeys end well. ${before}, it was ${right(first.outcomes)}.${models.length ? ` Models: ${models.join(", ")}.` : ""}`,
      ...(mode === "live" ? [`Final run: ${modelUse(final)}`, `First run: ${modelUse(first)}`] : []),
      byCategory(first, same, scripted && scripted.outcomes.length === same.outcomes.length ? [["Scripted agent, final", scripted]] : []), ...(same.outcomes.length < final.outcomes.length ? [`The table compares the ${same.outcomes.length} journeys that both runs played.`] : []),
      "### How long it takes", "Final run.", latency(final), "First run.", latency(first), "### What help and the agent add", assistance(final), "### Still wrong", wrong(final), "### Every journey", everything(first, final)];
  });
  const { ownWords, embedModel, messages } = runs[0]!;
  return `# Results of the realistic journeys

People who are unsure, misspell, ramble, remember the wrong person, year or channel, or look for something that does not exist. Played in a browser with ${messages.toLocaleString("en")} generated messages and embeddings from ${embedModel}.
Written by \`npm run demo -- --suite realistic\` from the runs in \`results/\` and the text in \`realistic-notes.md\`.

The people type ${ownWords.texts} texts with a target, ${ownWords.words} words in total without filler. ${ownWords.withoutSharedWord} texts share no word stem with what they look for, ${ownWords.texts - ownWords.withoutSharedWord} share one, none more. The suite refuses to run otherwise.

${notes.trim()}

${parts.join("\n\n")}
`;
}
