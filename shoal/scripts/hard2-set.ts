/** Reads a stored scenario set, and keeps the history of the frozen one: who may play it, and that they did. The runner and the film share it. */
import { appendFileSync, existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { sha256 } from "./hard2-corpus";
import type { FindScenario, Scenario, ScenarioSet } from "./hard2-types";

export const folder = path.resolve(import.meta.dirname, "../eval/hard2");

/** A line of runs.jsonl. "started" is written before the first scenario, so that a run that was stopped is known too. */
export type RunLine = { set: string; at: string } & (
  | { event: "started"; run: number; label: string; kinds: string }
  | { event: "finished"; run: number; label: string; kinds: string; played: number; headline: string }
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
 * The first measured run of the stored frozen set, all kinds, played to its end. The film may not show a frozen scenario before that,
 * because whoever watches or rehearses it has seen it.
 */
export function measuredFirst(from = folder): Extract<RunLine, { event: "finished" }> {
  const sha = sha256(readFileSync(path.join(from, "scenarios.json"), "utf8"));
  const line = history(from).find((item): item is Extract<RunLine, { event: "finished" }> => item.event === "finished" && item.kinds === "all" && item.set === sha);
  if (!line) throw new Error("The frozen set was not measured yet. The first run belongs to scripts/hard2-run.ts --measure with all kinds, and eval/hard2/runs.jsonl has to hold it before a film or a rehearsal plays any of these scenarios.");
  return line;
}

export const canBeTyped = (scenario: Scenario): scenario is FindScenario => scenario.form === "find";
