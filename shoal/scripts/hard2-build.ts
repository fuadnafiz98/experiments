/**
 * Builds the second hard scenario set from the corpus: node --import tsx scripts/hard2-build.ts [--check]
 * The same seed gives the same bytes. `--check` compares with the stored files and changes nothing. A set that was played is never built again.
 */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { parseArgs } from "node:util";
import { Random } from "./company/random";
import { attacks } from "./hard2-attacks";
import { Corpus, sha256 } from "./hard2-corpus";
import { crossDocument, crossYear, type Draft, multiStep, vague, wrongPremise } from "./hard2-find";
import { load } from "./hard2-load";
import { operators } from "./hard2-operators";
import { folder } from "./hard2-set";
import { InventedWords } from "./hard2-steps";
import { kinds, type Scenario, type ScenarioSet } from "./hard2-types";
import { writes } from "./hard2-writes";

export function buildSets(seed = 7): { measured: ScenarioSet; smoke: ScenarioSet } {
  const corpus = new Corpus(seed, "small");
  // Each kind draws from its own source, so that a change in one leaves the others as they are.
  const from = <T>(source: number, make: () => T): T => { corpus.random = new Random(20261224 + source); return make(); };
  const leaving = from(0, () => corpus.random.pick(corpus.outsiders()));
  const invented = new InventedWords(corpus);
  const drafts: Draft<Scenario>[] = [
    multiStep, crossYear, crossDocument, vague, wrongPremise, () => attacks(corpus, invented), () => operators(corpus, invented), () => writes(corpus, invented, leaving), () => load(corpus, invented, leaving),
  ].flatMap((make, index) => from(index + 1, () => make(corpus)) as Draft<Scenario>[]);

  const numbered = (some: Draft<Scenario>[], prefix: string): Scenario[] => {
    const counts = new Map<string, number>();
    return some.map(({ smoke: _smoke, ...scenario }) => {
      const number = (counts.get(scenario.kind) ?? 0) + 1;
      counts.set(scenario.kind, number);
      return { id: `${prefix}${kinds.indexOf(scenario.kind) + 1}-${String(number).padStart(2, "0")}`, ...scenario } as Scenario;
    });
  };
  const facts = corpus.facts();
  return {
    measured: { version: 1, name: "hard2", corpus: facts, scenarios: numbered(drafts.filter(({ smoke }) => !smoke), "h") },
    smoke: { version: 1, name: "hard2-smoke", corpus: facts, scenarios: numbered(drafts.filter(({ smoke }) => smoke), "smoke-") },
  };
}

/** One scenario on each line, so that a difference is readable. */
export const written = ({ scenarios, ...rest }: ScenarioSet): string => `${JSON.stringify(rest).slice(0, -1)},"scenarios":[\n${scenarios.map(scenario => JSON.stringify(scenario)).join(",\n")}\n]}\n`;

if (process.argv[1] === import.meta.filename) {
  const { values } = parseArgs({ options: { check: { type: "boolean", default: false } } });
  const sets = buildSets();
  let different = false;
  const files: [string, string][] = [["scenarios.json", written(sets.measured)], ["smoke.json", written(sets.smoke)]];
  mkdirSync(folder, { recursive: true });
  for (const [name, text] of files) {
    const file = path.join(folder, name);
    const sum = `${sha256(text)}  ${name}\n`;
    if (values.check) {
      const same = existsSync(file) && readFileSync(file, "utf8") === text && readFileSync(`${file}.sha256`, "utf8") === sum;
      different ||= !same;
      console.log(`${name}: ${same ? "the same" : "DIFFERENT"}`);
    } else {
      writeFileSync(file, text);
      writeFileSync(`${file}.sha256`, sum);
      console.log(`${name}: ${sum.slice(0, 64)}`);
    }
  }
  for (const kind of kinds) console.log(`  ${kind}: ${sets.measured.scenarios.filter(scenario => scenario.kind === kind).length}, for the runner ${sets.smoke.scenarios.filter(scenario => scenario.kind === kind).length}`);
  if (different) process.exitCode = 1;
}
