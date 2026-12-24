/** Reads a stored scenario set, and keeps the history of each frozen one: who may play it, and that they did. The runner and the film share it. */
import { appendFileSync, existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { sha256 } from "./hard2-corpus";
import type { FindScenario, Scenario, ScenarioSet, Step } from "./hard2-types";

export const folder = path.resolve(import.meta.dirname, "../eval/hard2");
/** The folder of a frozen set by its name: eval/hard2, eval/hard3 and so on. */
export const folderOf = (name: string): string => { if (!/^hard\d+$/.test(name)) throw new Error("A frozen set is named like hard2 or hard3."); return path.resolve(folder, "..", name); };
const frozenFolders = (): string[] => readdirSync(path.dirname(folder)).filter(name => /^hard\d+$/.test(name)).sort().map(folderOf).filter(place => existsSync(path.join(place, "scenarios.json")));

/**
 * What the numbers of a run are worth. Only run 1 was made before anybody had seen a result. Whoever plays the set again has read its
 * failures, and may have changed Shoal or the judge because of them.
 */
export const standingOf = (run: number): string => run === 1
  ? "Run 1, the only run made before anybody saw results"
  : `Development run ${run}, on a set whose failures have been read. Its numbers are no measurement of something unseen`;

/** A line of runs.jsonl. "started" is written before the first scenario, so that a run that was stopped is known too. */
export type RunLine = { set: string; at: string } & (
  /** `agent` is false when the run left the agent out. */
  | { event: "started"; run: number; label: string; kinds: string; agent: boolean }
  | { event: "finished"; run: number; label: string; kinds: string; agent: boolean; played: number; headline: string; /** See standingOf. Run 1 of hard2 is older than this field. */ standing?: string }
  /** The recorder has no run number, because a film measures nothing. */
  | { event: "filmed"; scenes: string[]; rehearsal: boolean }
);

export interface ReadSet<Kind extends Scenario> { set: Omit<ScenarioSet, "scenarios" | "corpus" | "name"> & { name: string; scenarios: Kind[]; corpus?: ScenarioSet["corpus"] }; sha: string; /** It is a frozen set, or has a text of one. */ frozen: boolean; /** The folder of that set, with its history. */ home: string | null }

const textsOf = (scenarios: Scenario[]): string[] => scenarios.flatMap(scenario => scenario.form === "find" ? [scenario.question, ...scenario.looks.map(({ text }) => text)] : [scenario.id + scenario.title]);

/**
 * Every text that a set types or asks, for telling whether another set has it too. Left out are texts of operators alone, such as
 * "in:support", because there is only one way to type them, and names of saved responses, such as "$winner.text".
 */
export function typedIn({ scenarios }: ScenarioSet): string[] {
  const texts = new Set<string>();
  const ofStep = ({ request: { path: address, body } }: Step) => {
    const { query, question } = (body ?? {}) as { query?: string; question?: string };
    if (/search|agent|explain/.test(address)) for (const text of [query, question]) if (text && !text.includes("$") && text.replace(/\b(?:in|from|has|after|before):(?:"[^"]*"|\S+)/g, "").trim()) texts.add(text);
  };
  for (const scenario of scenarios) {
    if (scenario.form === "find") { texts.add(scenario.question); for (const { text } of scenario.looks) if (!text.startsWith("{") && !/^(?:(?:from|has):(?:"[^"]*"|\S+)\s*)+$/.test(text)) texts.add(text); continue; }
    for (const action of scenario.actions) {
      if ("together" in action) action.together.forEach(({ steps }) => steps.forEach(ofStep));
      else if ("race" in action) action.race.forEach(ofStep);
      else ofStep(action);
    }
  }
  return [...texts];
}

/** Refuses a set that is not the one of its SHA-256 file. A copy of frozen scenarios under another name counts as frozen. */
export function readSet<Kind extends Scenario = Scenario>(file: string): ReadSet<Kind> {
  const text = readFileSync(file, "utf8");
  const sums = `${file}.sha256`;
  if (!existsSync(sums)) throw new Error(`${path.basename(file)} has no SHA-256 file beside it.`);
  const sha = sha256(text);
  if (readFileSync(sums, "utf8").slice(0, 64) !== sha) throw new Error(`${path.basename(file)} is not the set that was frozen. Its SHA-256 differs.`);
  const set = JSON.parse(text) as ReadSet<Kind>["set"];
  if (set.version !== 1 || !Array.isArray(set.scenarios) || !set.scenarios.length) throw new Error(`${path.basename(file)} needs version 1 and a list of scenarios.`);
  const known = frozenFolders().map(place => ({ place, stored: JSON.parse(readFileSync(path.join(place, "scenarios.json"), "utf8")) as ScenarioSet }));
  const texts = new Set(textsOf(set.scenarios));
  // Two sets can have a title in common, so the file itself and its name come first.
  const home = (known.find(({ place }) => path.join(place, "scenarios.json") === path.resolve(file)) ?? known.find(({ stored }) => stored.name === set.name) ?? known.find(({ stored }) => textsOf(stored.scenarios).some(item => texts.has(item))))?.place ?? null;
  return { set, sha, frozen: home !== null, home };
}

export function history(from = folder): RunLine[] {
  const file = path.join(from, "runs.jsonl");
  return existsSync(file) ? readFileSync(file, "utf8").split("\n").filter(Boolean).map(line => JSON.parse(line) as RunLine) : [];
}
export const remember = (line: RunLine, from = folder): void => appendFileSync(path.join(from, "runs.jsonl"), `${JSON.stringify(line)}\n`);

/** The number of the next measured run. */
export const nextRun = (from = folder): number => history(from).filter(({ event }) => event === "started").length + 1;

/**
 * The measurement of the stored frozen set: run 1, with all kinds and the agent, played to its end. The film may not show a frozen
 * scenario before that, because whoever watches or rehearses it has seen it. When run 1 was only a part or was stopped, a later whole run
 * is no measurement of something unseen, so it does not open the set for the film either.
 */
export function measuredFirst(from = folder): Extract<RunLine, { event: "finished" }> {
  const text = readFileSync(path.join(from, "scenarios.json"), "utf8");
  const sha = sha256(text);
  const lines = history(from);
  const first = lines.find(({ event }) => event !== "filmed");
  if (!first) throw new Error("The frozen set was not measured yet. The first run belongs to scripts/hard2-run.ts --measure with all kinds, and runs.jsonl of the set has to hold it before a film or a rehearsal plays any of these scenarios.");
  const isWhole = (line: RunLine) => line.event !== "filmed" && line.run === 1 && line.set === sha && line.kinds === "all" && line.agent;
  const ends = lines.filter((line): line is Extract<RunLine, { event: "finished" }> => line.event === "finished" && line.run === 1);
  const [end] = ends;
  if (first.event !== "started" || !isWhole(first) || ends.length !== 1 || !isWhole(end!) || end!.label !== first.label || end!.played !== (JSON.parse(text) as ScenarioSet).scenarios.length) {
    throw new Error("Run 1 of the frozen set is not a whole and finished run of this very set. It was a part, was stopped or played another set. Later runs are no measurement, so no film may present one as such. Freeze another set and measure that one first.");
  }
  return end!;
}

type Finished = Extract<RunLine, { event: "finished" }>;
/** The last finished run after the first one, of the set as it is stored now. */
export function latestDevelopmentRun(from = folder): Finished | null {
  const sha = sha256(readFileSync(path.join(from, "scenarios.json"), "utf8"));
  return history(from).filter((line): line is Finished => line.event === "finished" && line.run > 1 && line.set === sha).at(-1) ?? null;
}

/** Run 1 and the latest development run beside each other, for the last card of the film. The first row has the names of the columns. */
export function sideBySide(first: Finished, latest: Finished | null): string[][] {
  const part = ({ headline }: Finished, pattern: RegExp) => pattern.exec(headline)?.[1] ?? "not played";
  const row = (name: string, cell: (run: Finished) => string) => [name, cell(first), latest ? cell(latest) : "none yet"];
  const share = "(\\d+ of \\d+ \\(\\d+%\\))";
  return [
    ["", "Run 1", latest ? `Latest development run (run ${latest.run})` : "Latest development run"],
    ["Made", "before anybody saw results", "after the failures were read"],
    row("Date", ({ at }) => at.slice(0, 10)),
    row("Scenarios", ({ played, kinds, agent }) => `${played}${kinds === "all" ? "" : `, only kinds ${kinds}`}${agent ? "" : ", without the agent"}`),
    row("Right at the first try, search only", run => part(run, new RegExp(`search only: ${share}`))),
    row("Every target in the first 5 results", run => part(run, new RegExp(`${share} with every target`))),
    row("Exactly the right whole result", run => part(run, new RegExp(`${share} with exactly`))),
  ];
}

export const canBeTyped = (scenario: Scenario): scenario is FindScenario => scenario.form === "find";
