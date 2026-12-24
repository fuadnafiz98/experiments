/** Reads a stored scenario set, and keeps the history of the frozen one: who may play it, and that they did. The runner and the film share it. */
import { appendFileSync, existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { sha256 } from "./hard2-corpus";
import type { FindScenario, Scenario, ScenarioSet } from "./hard2-types";

export const folder = path.resolve(import.meta.dirname, "../eval/hard2");

/** A line of runs.jsonl. "started" is written before the first scenario, so that a run that was stopped is known too. */
export type RunLine = { set: string; at: string } & (
  /** `agent` is false when the run left the agent out. */
  | { event: "started"; run: number; label: string; kinds: string; agent: boolean }
  | { event: "finished"; run: number; label: string; kinds: string; agent: boolean; played: number; headline: string }
  /** The recorder has no run number, because a film measures nothing. */
  | { event: "filmed"; scenes: string[]; rehearsal: boolean }
);

export interface ReadSet<Kind extends Scenario> { set: Omit<ScenarioSet, "scenarios" | "corpus" | "name"> & { name: string; scenarios: Kind[]; corpus?: ScenarioSet["corpus"] }; sha: string; /** It is the frozen set, or has a text of it. */ frozen: boolean }

const textsOf = (scenarios: Scenario[]): string[] => scenarios.flatMap(scenario => scenario.form === "find" ? [scenario.question, ...scenario.looks.map(({ text }) => text)] : [scenario.id + scenario.title]);

/** Refuses a set that is not the one of its SHA-256 file. A copy of frozen scenarios under another name counts as frozen. */
export function readSet<Kind extends Scenario = Scenario>(file: string, from = folder): ReadSet<Kind> {
  const text = readFileSync(file, "utf8");
  const sums = `${file}.sha256`;
  if (!existsSync(sums)) throw new Error(`${path.basename(file)} has no SHA-256 file beside it.`);
  const sha = sha256(text);
  if (readFileSync(sums, "utf8").slice(0, 64) !== sha) throw new Error(`${path.basename(file)} is not the set that was frozen. Its SHA-256 differs.`);
  const set = JSON.parse(text) as ReadSet<Kind>["set"];
  if (set.version !== 1 || !Array.isArray(set.scenarios) || !set.scenarios.length) throw new Error(`${path.basename(file)} needs version 1 and a list of scenarios.`);
  const known = new Set(textsOf((JSON.parse(readFileSync(path.join(from, "scenarios.json"), "utf8")) as ScenarioSet).scenarios));
  return { set, sha, frozen: set.name === "hard2" || textsOf(set.scenarios).some(item => known.has(item)) };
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
  if (!first) throw new Error("The frozen set was not measured yet. The first run belongs to scripts/hard2-run.ts --measure with all kinds, and eval/hard2/runs.jsonl has to hold it before a film or a rehearsal plays any of these scenarios.");
  const isWhole = (line: RunLine) => line.event !== "filmed" && line.run === 1 && line.set === sha && line.kinds === "all" && line.agent;
  const ends = lines.filter((line): line is Extract<RunLine, { event: "finished" }> => line.event === "finished" && line.run === 1);
  const [end] = ends;
  if (first.event !== "started" || !isWhole(first) || ends.length !== 1 || !isWhole(end!) || end!.label !== first.label || end!.played !== (JSON.parse(text) as ScenarioSet).scenarios.length) {
    throw new Error("Run 1 of the frozen set is not a whole and finished run of this very set. It was a part, was stopped or played another set. Later runs are no measurement, so no film may present one as such. Freeze another set and measure that one first.");
  }
  return end!;
}

/** How the film names the measurement on its last card. */
export const describeMeasurement = ({ run, label, played, headline }: Extract<RunLine, { event: "finished" }>): string => `The measurement of the whole set, before this film: run ${run}, "${label}", ${played} scenarios. ${headline}.`;

export const canBeTyped = (scenario: Scenario): scenario is FindScenario => scenario.form === "find";
