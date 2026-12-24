/**
 * Builds a hard scenario set from the corpus. The same seed gives the same bytes.
 *   node --import tsx scripts/hard2-build.ts --check                           compares eval/hard2 with what the builder makes, and changes nothing
 *   node --import tsx scripts/hard2-build.ts --seed 4173 --out eval/hard3      another set: the same nine kinds, another company and its own wording
 *   node --import tsx scripts/hard2-build.ts --out eval/hard3 --check          the same comparison for that one, with the seed that it names
 * The wording of another set is eval/hard3-private/wording.ts, which is not in git. eval/hard3/wording.sha256 has its SHA-256. Without that
 * file --check can only compare the set with its own SHA-256, says so, and ends with status 2.
 * A set that was played is never built again, and neither is one whose scenarios.json exists. Nothing of a new set is printed but its
 * SHA-256 and the number of scenarios.
 */
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { parseArgs } from "node:util";
import { Random } from "./company/random";
import { attacks } from "./hard2-attacks";
import { Corpus, sha256 } from "./hard2-corpus";
import { crossDocument, crossYear, type Draft, multiStep, vague, wrongPremise } from "./hard2-find";
import { load } from "./hard2-load";
import { operators } from "./hard2-operators";
import { folder, folderOf, history, readSet, typedIn } from "./hard2-set";
import { InventedWords } from "./hard2-steps";
import { kinds, type Scenario, type ScenarioSet } from "./hard2-types";
import { frozenWording, type Wording } from "./hard2-wording";
import { writes } from "./hard2-writes";

const frozenSeed = 7;
/** Fewer than this in a kind says little about it. */
const fewest = 12;

export function buildSets(seed = frozenSeed, wording = frozenWording, name = "hard2"): { measured: ScenarioSet; smoke: ScenarioSet } {
  const corpus = new Corpus(seed, "small");
  // Each kind draws from its own source, so that a change in one leaves the others as they are.
  const from = <T>(source: number, make: () => T): T => { corpus.random = new Random(20261224 + source + (seed === frozenSeed ? 0 : seed * 100)); return make(); };
  const leaving = from(0, () => corpus.random.pick(corpus.outsiders()));
  const invented = new InventedWords(corpus, wording.syllables);
  const drafts: Draft<Scenario>[] = [
    multiStep, crossYear, crossDocument, vague, wrongPremise, () => attacks(corpus, invented, wording), () => operators(corpus, invented, wording), () => writes(corpus, invented, leaving, wording), () => load(corpus, invented, leaving, wording),
  ].flatMap((make, index) => from(index + 1, () => make(corpus, wording)) as Draft<Scenario>[]);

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
    measured: { version: 1, name, corpus: facts, scenarios: numbered(drafts.filter(({ smoke }) => !smoke), "h") },
    smoke: { version: 1, name: `${name}-smoke`, corpus: facts, scenarios: numbered(drafts.filter(({ smoke }) => smoke), "smoke-") },
  };
}

export type MakeWording = (isTaken: (text: string) => boolean) => Wording;
const wordingFile = (name: string): string => path.join(`${folderOf(name)}-private`, "wording.ts");
/** The wording of a set after eval/hard2, or null where it is not at hand. With `sum` it has to be the file of that SHA-256. */
export async function wordingOf(name: string, sum?: string): Promise<MakeWording | null> {
  const file = wordingFile(name);
  if (!existsSync(file)) return null;
  if (sum && sha256(readFileSync(file, "utf8")) !== sum) throw new Error(`The wording of ${name} is not the one that its set was built from. Its SHA-256 differs.`);
  return (await import(pathToFileURL(file).href) as { wording: MakeWording }).wording;
}
/** The SHA-256 of the wording that a stored set was built from. */
export const wordingSum = (name: string): string => readFileSync(path.join(folderOf(name), "wording.sha256"), "utf8").slice(0, 64);

/** A set after eval/hard2. It types nothing that `before` types, the sets that exist already. */
export function buildFresh(seed: number, name: string, before: ScenarioSet[], wording: MakeWording): ScenarioSet {
  if (seed === frozenSeed) throw new Error(`Seed ${frozenSeed} is the company of eval/hard2. A new set needs another one.`);
  const typed = new Set(before.flatMap(typedIn));
  const { measured, smoke } = buildSets(seed, wording(text => typed.has(text)), name);
  const again = typedIn(measured).filter(text => typed.has(text));
  if (again.length) throw new Error(`An earlier set types this too: ${again.join(" / ")}`);
  for (const kind of kinds) {
    const count = measured.scenarios.filter(scenario => scenario.kind === kind).length;
    if (count < fewest) throw new Error(`Only ${count} scenarios of the kind "${kind}" fit the company of seed ${seed}, and ${fewest} are needed. Choose another seed.`);
  }
  if (smoke.scenarios.length) throw new Error("The scenarios for the runner belong to eval/hard2 only.");
  return measured;
}

/** One scenario on each line, so that a difference is readable. */
export const written = ({ scenarios, ...rest }: ScenarioSet): string => `${JSON.stringify(rest).slice(0, -1)},"scenarios":[\n${scenarios.map(scenario => JSON.stringify(scenario)).join(",\n")}\n]}\n`;

const read = (file: string): ScenarioSet => JSON.parse(readFileSync(file, "utf8")) as ScenarioSet;

if (process.argv[1] === import.meta.filename) {
  const { values } = parseArgs({ options: { check: { type: "boolean", default: false }, seed: { type: "string" }, out: { type: "string" } } });
  const place = values.out ? path.resolve(values.out) : folder;
  const name = path.basename(place);
  if (folderOf(name) !== place) throw new Error("A set belongs in eval, in a folder named like hard3.");
  const stored = path.join(place, "scenarios.json");
  if (!values.check && existsSync(stored)) throw new Error(`eval/${name} has a frozen set${history(place).length ? ", and it was played" : ""}. It is not built again. Use --check to compare it, or another folder.`);
  let files: [string, string][];
  let sets: ScenarioSet[];
  if (place === folder) {
    if (values.seed && Number(values.seed) !== frozenSeed) throw new Error("eval/hard2 belongs to seed 7. Another seed needs another folder, with --out.");
    const { measured, smoke } = buildSets();
    sets = [measured, smoke];
    files = [["scenarios.json", written(measured)], ["smoke.json", written(smoke)]];
  } else {
    const seed = Number(values.seed ?? (values.check ? read(stored).corpus.seed : NaN));
    if (!Number.isSafeInteger(seed) || seed < 1) throw new Error("A new set needs --seed with a whole number.");
    // Only sets with a smaller number count as earlier, so that a later one does not change what --check builds.
    const number = (set: string) => Number(set.slice(4));
    const before = readdirSync(path.dirname(folder)).filter(other => /^hard\d+$/.test(other) && number(other) < number(name)).flatMap(other => ["scenarios.json", "smoke.json"].map(file => path.join(folderOf(other), file))).filter(existsSync).map(read);
    const wording = await wordingOf(name, values.check ? wordingSum(name) : undefined);
    if (!wording && !values.check) throw new Error(`A new set needs its own wording in eval/${name}-private/wording.ts.`);
    if (!wording) {
      const { sha } = readSet(stored);
      console.log(`NOT REBUILT: the wording of ${name} is not on this machine. scenarios.json has the stored SHA-256 ${sha}, and nothing else was checked.`);
      process.exit(2);
    }
    const measured = buildFresh(seed, name, before, wording);
    sets = [measured];
    files = [["scenarios.json", written(measured)]];
    if (!values.check) { mkdirSync(place, { recursive: true }); writeFileSync(path.join(place, "wording.sha256"), `${sha256(readFileSync(wordingFile(name), "utf8"))}  wording.ts\n`); }
  }
  let different = false;
  if (!values.check) mkdirSync(place, { recursive: true });
  for (const [file, text] of files) {
    const target = path.join(place, file);
    const sum = `${sha256(text)}  ${file}\n`;
    if (values.check) {
      const same = existsSync(target) && readFileSync(target, "utf8") === text && readFileSync(`${target}.sha256`, "utf8") === sum;
      different ||= !same;
      console.log(`${file}: ${same ? "the same" : "DIFFERENT"}`);
    } else {
      writeFileSync(target, text);
      writeFileSync(`${target}.sha256`, sum);
      console.log(`${file}: ${sum.slice(0, 64)}`);
    }
  }
  const [measured, smoke] = sets;
  const count = (set: ScenarioSet, kind: string) => set.scenarios.filter(scenario => scenario.kind === kind).length;
  for (const kind of kinds) console.log(`  ${kind}: ${count(measured!, kind)}${smoke ? `, for the runner ${count(smoke, kind)}` : ""}`);
  if (different) process.exitCode = 1;
}
