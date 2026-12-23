/** Turns the measurements of the stored runs into RESULTS.md. */
import type { Timing } from "./driver";
import { type Chapter, chapters } from "./scenarios";

export interface Outcome { id: string; chapter: string; title: string; ask: string; viewer: string; outcome: string; expectsNothing: boolean; correct: boolean; problems: string[]; timings: Timing[] }
export interface Run { startedAt: string; mode: "demo" | "live"; embedModel: string; messages: number; outcomes: Outcome[] }

/** The file name of a run, so that runs in another mode or scale stay next to it. */
export const runName = ({ mode, messages }: Run): string => `${mode}-${messages > 100_000 ? "full" : "small"}`;
const runTitle = ({ mode, messages }: Run): string => `${mode === "live" ? "Live" : "Demo"} mode, ${messages.toLocaleString("en")} messages`;

export const ms = (value: number): string => value >= 1_000 ? `${(value / 1_000).toFixed(2)} s` : `${Math.round(value)} ms`;

export function percentile(values: number[], share: number): number {
  const sorted = values.toSorted((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.ceil(sorted.length * share) - 1)] ?? 0;
}

export const table = (head: string[], rows: string[][]) => [head, head.map(() => "---"), ...rows].map(row => `| ${row.join(" | ")} |`).join("\n");
export const cell = (text: string) => text.replaceAll("|", "\\|").replaceAll("\n", " ");
const isAnswer = (timing: Timing) => timing.agent !== undefined;
const both = (values: number[]) => `${ms(percentile(values, 0.5))} / ${ms(percentile(values, 0.95))}`;
const timingsOf = (outcomes: Outcome[]) => outcomes.flatMap(item => item.timings);

const kinds: [string, (timing: Timing) => boolean][] = [
  ["Agent answers", isAnswer],
  ["Searches, filters and lists", timing => !isAnswer(timing) && !timing.help && timing.reef.length > 0 && !timing.action.startsWith("Post")],
  ["Help for unsure searches", timing => timing.help !== undefined],
  ["Posting a message", timing => timing.action.startsWith("Post")],
];

/** Response times per kind of wait, p50 and p95. */
export const responseTimes = (outcomes: Outcome[]): [string, string][] => kinds.map(([name, belongs]) => [name, both(timingsOf(outcomes).filter(belongs).map(timing => timing.doneMs))]);

/** Who wrote the answers: each model, or the scripted agent, with the number of answers. */
export function writers(outcomes: Outcome[]): string {
  const counts = new Map<string, number>();
  for (const { agent } of timingsOf(outcomes)) if (agent) counts.set(agent.model ?? "scripted agent, no model", (counts.get(agent.model ?? "scripted agent, no model") ?? 0) + 1);
  return [...counts].map(([name, count]) => `${name} (${count} answers)`).join(", ");
}

/** Correct answers and waiting times per chapter. */
export function scores(outcomes: Outcome[]): string[][] {
  const row = (name: string, items: Outcome[]) => {
    const waits = timingsOf(items).map(timing => timing.doneMs);
    return [name, `${items.filter(item => item.correct).length} of ${items.length}`, ms(percentile(waits, 0.5)), ms(percentile(waits, 0.95))];
  };
  const used = [...new Set(outcomes.map(item => item.chapter))];
  return [["Chapter", "Correct", "Wait p50", "Wait p95"], ...used.map(chapter => row(chapter, outcomes.filter(item => item.chapter === chapter))), row("All", outcomes)];
}

function latency(outcomes: Outcome[]): string {
  const groups = kinds.map(([name, belongs]) => [name, timingsOf(outcomes).filter(belongs)] as const).filter(([, items]) => items.length);
  return table(["What", "Waits", "First part p50 / p95", "Complete p50 / p95", "Reef p50 / p95", "Model p50 / p95"], groups.map(([name, items]) =>
    [name, String(items.length), both(items.map(item => item.firstMs)), both(items.map(item => item.doneMs)), both(items.map(item => item.reefMs)),
      items.some(item => item.agent?.model) ? both(items.map(item => item.agent?.modelMs ?? 0)) : ""]));
}

/** Every stored run side by side. */
function comparison(runs: Run[]): string {
  const cells = (run: Run, chapter: Chapter) => {
    const row = scores(run.outcomes).find(([name]) => name === chapter);
    return row ? `${row[1]}, ${row[2]} / ${row[3]}` : "";
  };
  const all = (run: Run) => scores(run.outcomes).at(-1)!;
  return table(["Correct, wait p50 / p95", ...runs.map(runTitle)], [
    ...chapters.map(chapter => [chapter, ...runs.map(run => cells(run, chapter))]),
    ["All", ...runs.map(run => `${all(run)[1]}, ${all(run)[2]} / ${all(run)[3]}`)],
    ...kinds.map(([name], index) => [`${name}, p50 / p95 only`, ...runs.map(run => responseTimes(run.outcomes)[index]![1])]),
    ["Answers written by", ...runs.map(run => writers(run.outcomes))],
    ["Embeddings", ...runs.map(run => run.embedModel)],
    ["Run on", ...runs.map(run => run.startedAt.slice(0, 10))],
  ]);
}

function slowest(outcomes: Outcome[]): string {
  return outcomes.flatMap(item => item.timings.map(timing => ({ id: item.id, ...timing }))).toSorted((a, b) => b.doneMs - a.doneMs).slice(0, 10).map((item, index) => {
    const calls = item.reef.toSorted((a, b) => b.clientMs - a.clientMs).slice(0, 3).map(call => `   - \`${call.namespace}\`, ${ms(call.clientMs)}, ${call.exhaustiveSearchCount ?? "unknown"} rows examined: ${call.description}`);
    return [`${index + 1}. ${ms(item.doneMs)}, of which Reef ${ms(item.reefMs)} in ${item.reef.length} requests: ${cell(item.action)} (\`${item.id}\`)`, ...calls].join("\n");
  }).join("\n");
}

/** The runs side by side, then each with its slowest waits, wrong results and scenarios. */
export function report(runs: Run[]): string {
  return `# Scenario results

${Math.max(...runs.map(run => run.outcomes.length))} journeys through the real interface, each checked against the app database. Written by \`npm run demo\`.

A wait lasts from the last key or click until the complete result is on screen. The search box waits 250 ms after the last key before it searches, which is included. Reef time is the sum of the server times that Reef reported for the requests behind one wait. Live mode asks a chat model, demo mode follows scripted rules. An answer in live mode that no model could give is counted under the scripted agent.

${comparison(runs)}

${runs.map(section).join("\n")}`;
}

function section(run: Run): string {
  const wrong = run.outcomes.filter(item => !item.correct);
  return `## ${runTitle(run)}

${latency(run.outcomes)}

### Slowest waits

${slowest(run.outcomes)}

### Wrong

${wrong.length ? wrong.map(item => `- \`${item.id}\`, ${item.title}. Asked: "${cell(item.ask)}". Expected: ${cell(item.outcome)}.\n${item.problems.map(problem => `  - ${cell(problem)}`).join("\n")}`).join("\n") : "Nothing."}

### Every scenario

${table(["Scenario", "Asked", "Result", "Longest wait", "Reef", "Answered by"], run.outcomes.map(item => {
    const longest = item.timings.toSorted((a, b) => b.doneMs - a.doneMs)[0];
    const answered = item.timings.some(isAnswer) ? writers([item]).replace(/ \(\d+ answers\)/g, "") : "";
    return [`\`${item.id}\``, cell(item.ask), verdict(item), longest ? ms(longest.doneMs) : "", longest ? ms(longest.reefMs) : "", answered];
  }))}
`;
}

export const verdict = ({ correct, expectsNothing }: Pick<Outcome, "correct" | "expectsNothing">): string => correct ? expectsNothing ? "nothing found, as expected" : "correct" : "wrong";
