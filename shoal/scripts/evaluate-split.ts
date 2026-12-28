import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import type { SearchScope } from "../apps/web/lib/contract";
import { Random } from "./company/random";

export interface Description { scope: SearchScope; id: string; topic: string; query: string }
export interface Half { descriptions: Description[]; unrelated: string[] }
export interface Split { seed: number; calibration: Half; evaluation: Half }

export const splitSeed = 20261224;
const folder = path.resolve(import.meta.dirname, "../eval");

/** Lists things that nobody in the company ever wrote about. */
export const unrelatedTexts = [
  "swimming lessons for toddlers", "visa for a trip to japan", "who won the football on saturday", "guitar strings", "can i pay with bitcoin", "gym membership discount",
  "how do i renew my passport", "the elevator music is too loud", "dentist recommendation", "stock options vesting", "wedding speech ideas", "quantum computing course",
  "how to train a neural network to paint", "lost my cat yesterday", "horoscope for leo", "is the canteen serving sushi", "company yacht", "tax on inherited houses",
  "new logo for the baseball team", "opera tickets", "sick note for the school", "electric car charging tariff", "movie night popcorn", "translate the contract into greek",
];

export const descriptions = (): Description[] => JSON.parse(readFileSync(path.join(folder, "paraphrases.json"), "utf8")) as Description[];

/**
 * Splits the descriptions and the unrelated texts into a calibration half and an evaluation half.
 * Descriptions are split per kind. Each is about another topic, so the halves share none.
 */
export function splitDescriptions(all: Description[], unrelated: string[], seed: number): Split {
  const random = new Random(seed);
  const calibrates = new Set<unknown>([...Map.groupBy(all, item => item.scope).values(), unrelated].flatMap((group: (Description | string)[]) => random.sample(group, Math.floor(group.length / 2))));
  const half = (chosen: boolean): Half => ({ descriptions: all.filter(item => calibrates.has(item) === chosen), unrelated: unrelated.filter(item => calibrates.has(item) === chosen) });
  return { seed, calibration: half(true), evaluation: half(false) };
}

/** Returns the split as it is recorded in eval/paraphrase-split.json. */
export const recordOf = ({ seed, calibration, evaluation }: Split) => {
  const names = ({ descriptions: items, unrelated }: Half) => ({ descriptions: items.map(({ scope, id }) => `${scope} ${id}`), unrelated });
  return { seed, calibration: names(calibration), evaluation: names(evaluation) };
};

export type Limits = Record<Exclude<SearchScope, "threads">, number>;

/**
 * Returns the limit that separates wanted from unwanted distances best.
 * It has the largest share of wanted distances within it, less the share of unwanted ones. Of equally good limits it is the strictest.
 */
export function bestLimit(wanted: number[], unwanted: number[]): number {
  if (!wanted.length || !unwanted.length) throw new Error("A limit needs distances of both kinds.");
  const within = (values: number[], limit: number) => values.filter(value => value <= limit).length / values.length;
  let best = { limit: 0, gain: -1 };
  for (let step = 20; step <= 90; step++) {
    const gain = within(wanted, step / 100) - within(unwanted, step / 100);
    if (gain > best.gain + 1e-9) best = { limit: step / 100, gain };
  }
  return best.limit;
}

const limitsFile = path.join(folder, "closeness.json");
export interface Calibration { seed: number; embedding: string; limits: Limits }
export const saveCalibration = (calibration: Calibration): void => writeFileSync(limitsFile, `${JSON.stringify(calibration, null, 1)}\n`);
export function readCalibration(): Calibration | null {
  try {
    return JSON.parse(readFileSync(limitsFile, "utf8")) as Calibration;
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return null;
    throw error;
  }
}

/**
 * Returns why the app's limits may not be judged by the evaluation half, or null.
 * It is null when they come from the calibration half alone.
 */
export function limitsProblem(inUse: Limits, embedding: string, calibration: Calibration | null): string | null {
  if (!calibration) return "eval/closeness.json is missing. Run npm run eval:closeness first.";
  if (calibration.seed !== splitSeed || calibration.embedding !== embedding) return "eval/closeness.json belongs to another split or another embedding model. Run npm run eval:closeness again.";
  const different = (Object.keys(calibration.limits) as (keyof Limits)[]).filter(scope => Math.abs(calibration.limits[scope] - inUse[scope]) > 1e-6);
  return different.length ? `closeDistance in apps/web/lib/search.ts differs from eval/closeness.json for ${different.map(scope => `${scope} (${inUse[scope]} instead of ${calibration.limits[scope]})`).join(", ")}.` : null;
}

/** Returns what somebody sees who looks at `count` things. Help stands above the results, and nothing is seen twice. */
export function viewed(results: string[], help: string[], count: number): string[] {
  return [...new Set([...help, ...results])].slice(0, count);
}
