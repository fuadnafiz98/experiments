/** Turns a result file into tables. */
import type { Played, Results, Timed } from "./hard2-run";
import { kinds, looksAt } from "./hard2-types";

const share = (right: number, all: number): string => all ? `${right} of ${all} (${Math.round(right / all * 100)}%)` : "none played";
/** The nearest value above the share, so that p95 of few requests is the slowest one. */
export const percentile = (values: number[], part: number): number | null => values.length ? [...values].sort((a, b) => a - b)[Math.max(0, Math.ceil(values.length * part) - 1)]! : null;
const ms = (value: number | null): string => value === null ? "" : value < 10 ? value.toFixed(1) : String(Math.round(value));
const cell = (text: string): string => text.replaceAll("|", "\\|").replace(/\s+/g, " ");

function times(requests: Timed[]): string {
  const split = requests.filter(({ reefMs }) => reefMs !== null);
  const pair = (values: number[]) => `${ms(percentile(values, 0.5))} / ${ms(percentile(values, 0.95))}`;
  return `${requests.length} | ${pair(requests.map(request => request.ms))} | ${split.length ? `${pair(split.map(({ reefMs }) => reefMs!))} | ${pair(split.map(({ ms: whole, reefMs }) => whole - reefMs!))}` : "not reported | not reported"}`;
}

const isLate = ({ problems }: Played): boolean => problems.length > 0 && problems.every(({ late }) => late);

const looksFor = kinds.slice(0, 5) as readonly string[];
/**
 * The number that counts. It joins two rules, so it names both: kinds 1 to 5 need their exact targets among the first five results, and
 * kind 7 needs the whole result to be right. The film shows the same sentence about its own scenes.
 */
export function headline(played: Pick<Played, "kind" | "pass">[]): string {
  const found = played.filter(({ kind }) => looksFor.includes(kind)), whole = played.filter(({ kind }) => kind === "operators and features");
  const right = (items: typeof played) => items.filter(({ pass }) => pass).length;
  const parts = [...(found.length ? [`${share(right(found), found.length)} with every target in the first ${looksAt} results`] : []), ...(whole.length ? [`${share(right(whole), whole.length)} with exactly the right whole result`] : [])];
  return `Right at the first try, search only: ${share(right([...found, ...whole]), found.length + whole.length)}${parts.length > 1 ? `. ${parts.join(", ")}` : ""}`;
}

export function report({ played, ...results }: Results): string {
  const of = (kind: string) => played.filter(item => item.kind === kind);
  const passed = (items: Played[]) => items.filter(({ pass }) => pass).length;
  const actions = (["search", "write", "agent"] as const).flatMap(type => kinds.map(kind => ({ type, kind, requests: of(kind).flatMap(item => item.requests).filter(request => request.kind === type) }))).filter(({ requests }) => requests.length);
  const leaked = played.filter(({ problems }) => problems.some(({ leak }) => leak));
  const failed = played.filter(({ pass, agent }) => !pass || agent?.pass === false);
  return [
    `# ${results.set}: ${results.label}`, "",
    `**${results.standing}.**`, "",
    `${results.scenarios} of ${results.of} scenarios, ${results.started} to ${results.finished}. Agent: ${results.mode}. Embedding: \`${results.embedding}\`. ${results.documentsInReef} documents in Reef. Set: \`${results.setSha256}\`.`, "",
    `**${results.run !== null && results.run > 1 ? `Development run ${results.run}: ` : ""}${headline(played)}.** Kinds 1 to 5 look for something, kind 7 checks whole results.`, "", `Scenarios in which something private was shown: ${leaked.length}.`, "",
    `Whole requests and responses of ${results.raw.steps} failed or flagged steps: \`results/raw/${results.raw.file}\`, on the machine of the run only.${results.raw.shortened ? ` ${results.raw.shortened} responses are cut there, because they are over the size limit.` : ""}`, "",
    "| Kind | First try, search only | Agent, first answer | Right but late |", "| --- | --- | --- | --- |",
    ...kinds.map((kind, index) => {
      const items = of(kind);
      const agents = items.flatMap(({ agent }) => agent ?? []);
      return `| ${index + 1}. ${kind} | ${share(passed(items), items.length)} | ${agents.length ? share(agents.filter(({ pass }) => pass).length, agents.length) : ""} | ${kind === "concurrency" ? items.filter(isLate).length : ""} |`;
    }), "",
    "Kinds 6, 8 and 9 have no first five results. There a scenario passes when every step is right.", "",
    "## Times", "", "Milliseconds, p50 / p95 of single requests, measured by the runner. Reef is the sum of the requests that Shoal reports, at most the whole time, so it is an upper limit where they overlap. The rest is the app and the way to it. Both columns hold only the requests for which Shoal reports Reef times.", "",
    "| Kind | Requests | Whole | Reef | App |", "| --- | --- | --- | --- | --- |", ...actions.map(({ type, kind, requests }) => `| ${kind}, ${type} | ${times(requests)} |`), "",
    "## What failed", "", ...(failed.length ? ["| Scenario | Search or steps | Agent |", "| --- | --- | --- |"] : ["Nothing."]),
    ...failed.map(({ id, title, problems, agent, missingFeature }) => `| ${id} ${cell(title)}${missingFeature ? ` (needs ${missingFeature}, which Shoal does not have)` : ""} | ${cell(problems.slice(0, 3).map(({ step, text }) => `${step}: ${text}`).join("; "))}${problems.length > 3 ? `; and ${problems.length - 3} more` : ""} | ${cell(agent?.problems.slice(0, 3).join("; ") ?? "")} |`), "",
  ].join("\n");
}
