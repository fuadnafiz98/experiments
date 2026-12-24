/**
 * Records one of the two films of demo/film2: npx tsx --tsconfig demo/film2/tsconfig.json scripts/film2-record.mts --film walkthrough
 *
 *   --film walkthrough | journeys   which storyboard to play
 *   --scenarios file   the set of the journeys, see demo/film2/scenario-file.ts. Its SHA-256 has to lie beside it. Default: the stand-in of six.
 *                      A frozen set such as eval/hard2 is refused until run 1 of all kinds is finished in its runs.jsonl, and every film or
 *                      rehearsal of it is written there too. The last card shows run 1 and the latest development run side by side. --check plays nothing and is always possible
 *   --only a,b         ids of scenes or scenarios, in the order of the storyboard
 *   --speed 1.3        how much faster than real time the film plays. The strip shows it, every time in it is real
 *   --out file.mp4     default data/film2/<film>.mp4. The results go next to it as .json
 *   --data folder      the databases, prepared once and copied for every recording. Default data/film2,
 *                      and data/film2-seed-<n> for a set of another company
 *   --app folder       a built apps/web, default the one of this checkout. Run npm run build there first
 *   --stills 6         saves this many pictures of the film next to it, evenly spread
 *   --check            only checks that the scenarios fit the database and that every text fits the strip, plays nothing
 *   --rehearse         plays without filming and without pauses, to see what passes
 *
 * It starts Reef and the web app itself. Without settings both work in demo mode and nothing leaves the machine. For neural embeddings
 * and a chat model set the variables of .env.example in the shell. Prepared data belong to one embedding model, so use another --data
 * for another model. Needs Playwright, installed globally, and ffmpeg.
 */
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { parseArgs } from "node:util";
import type { IndexStatus } from "../apps/web/lib/contract";
import { Shoal } from "../demo/driver";
import { Facts } from "../demo/facts";
import { assemble, browserArguments, Camera } from "../demo/film2/camera";
import { Film, type Outcome, type Scene, textOf } from "../demo/film2/film";
import { journeyScenes } from "../demo/film2/journeys";
import { type ApiId, reefApis } from "../demo/film2/reef-apis";
import { type Journeys, misfits, privateTextOf, readJourneys } from "../demo/film2/scenario-file";
import { Stack } from "../demo/film2/stack";
import { FilmStrip, size } from "../demo/film2/strip";
import { walkthrough } from "../demo/film2/walkthrough";
import { headline } from "./hard2-report";
import { latestDevelopmentRun, measuredFirst, remember, sideBySide, standingOf } from "./hard2-set";
import { signIn } from "./sign-in.mjs";

const root = path.resolve(import.meta.dirname, "..");
const { values } = parseArgs({ options: {
  film: { type: "string" }, scenarios: { type: "string", default: path.join(root, "demo/film2/stand-in.json") }, only: { type: "string" }, speed: { type: "string", default: "1.3" }, out: { type: "string" },
  data: { type: "string" }, app: { type: "string", default: path.join(root, "apps/web") }, stills: { type: "string", default: "0" }, rehearse: { type: "boolean", default: false }, check: { type: "boolean", default: false },
} });
if (values.film !== "walkthrough" && values.film !== "journeys") throw new Error("--film is walkthrough or journeys");
const isWalkthrough = values.film === "walkthrough";
const speed = Number(values.speed);
if (!(speed > 0)) throw new Error("--speed is a number above 0");
const out = path.resolve(values.out ?? path.join(root, "data/film2", `${values.film}.mp4`));
const pictures = `${out.replace(/\.mp4$/, "")}-recording`;
mkdirSync(path.dirname(out), { recursive: true });
const seconds = (ms: number) => ms < 1_000 ? `${Math.round(ms)} ms` : `${(ms / 1_000).toFixed(2)} s`;

// Before anything starts: is it the set that it says, and may it be seen already?
const journeys = isWalkthrough ? null : readJourneys(path.resolve(values.scenarios));
const measured = journeys?.home && !values.check ? measuredFirst(journeys.home) : null;
const developed = measured && latestDevelopmentRun(journeys!.home!);
const seed = journeys?.seed ?? 7;

/** The film types texts of a set that was measured before, so its score is worth no more than that of a development run. */
const seenBefore = "This film plays a set whose failures have been read. Its score is a development figure, no measurement of something unseen.";

console.log("Starting Reef and the web app");
const stack = await Stack.start({ data: path.resolve(values.data ?? path.join(root, "data", seed === 7 ? "film2" : `film2-seed-${seed}`)), app: path.resolve(values.app), seed });
const { chromium } = createRequire(path.join(execFileSync("npm", ["root", "-g"], { encoding: "utf8" }).trim(), "/"))("playwright");
const browser = await chromium.launch({ args: browserArguments });
let failed = true;
try {
  failed = await record();
} finally {
  await browser.close();
  await stack.stop();
}
process.exitCode = failed ? 1 : 0;

async function record(): Promise<boolean> {
  const facts = new Facts(stack.database);
  const status = await signIn(stack.base, facts.admin).then(({ headers }) => fetch(`${stack.base}/api/index/status`, { headers })).then(response => response.json()) as IndexStatus;
  const isNeural = !status.embedModel.startsWith("local/"), isLive = status.mode === "live";
  console.log(`${isLive ? "Live" : "Demo"} mode, embeddings ${status.embedModel}`);

  const wrong = journeys ? misfits(journeys.scenarios, facts) : [];
  if (wrong.length) throw new Error(`The scenarios do not fit:\n${wrong.join("\n")}`);
  const storyboard = journeys ? journeyScenes(journeys.scenarios, facts, privateTextOf(facts, journeys.seed)) : walkthrough;
  const wanted = values.only?.split(",").map(id => id.trim());
  const unknown = wanted?.filter(id => !storyboard.some(scene => scene.id === id)) ?? [];
  if (unknown.length) throw new Error(`Unknown: ${unknown.join(", ")}. There are ${storyboard.map(({ id }) => id).join(", ")}`);
  const possible = ({ needs }: Scene) => !needs || (needs === "neural" ? isNeural : isLive);
  const chosen = storyboard.filter(({ id }) => !wanted || wanted.includes(id));
  const scenes = chosen.filter(possible), leftOut = chosen.filter(scene => !possible(scene));
  const alone = scenes.filter(({ after }) => after && !scenes.some(({ id }) => id === after));
  if (alone.length) throw new Error(`These go on from another scene, so add it to --only: ${alone.map(({ id, after }) => `${id} needs ${after}`).join(", ")}`);
  if (!scenes.length) throw new Error("Nothing can be played with these settings.");

  const context = await browser.newContext({ viewport: size, deviceScaleFactor: 2, colorScheme: "light", locale: "en-GB", acceptDownloads: true });
  const page = await context.newPage();
  const errors = new Set<string>();
  page.on("pageerror", (error: Error) => errors.add(String(error)));
  const strip = new FilmStrip((from, to) => stack.tap.between(from, to), !isNeural);
  const shoal = await Shoal.open(page, stack.base, strip, { onSignInPage: true });
  if (values.rehearse) shoal.look = async () => undefined;

  const tooLong: string[] = [];
  for (const [index, scene] of scenes.entries()) for (const problem of await strip.tryText({ ...textOf(scene, index + 1, scenes.length), progress: 0 })) tooLong.push(`${scene.id}: ${problem}`);
  if (tooLong.length) throw new Error(`These texts do not fit the strip:\n${tooLong.join("\n")}`);
  if (values.check) { console.log(`${scenes.length} scenes, every text fits`); await context.close(); return false; }

  if (journeys?.home) remember({ event: "filmed", set: journeys.sha, at: new Date().toISOString(), scenes: scenes.map(({ id }) => id), rehearsal: values.rehearse }, journeys.home);
  const camera = new Camera(pictures);
  const film = new Film(shoal, strip, stack, facts, camera, speed);
  const pause = (ms: number) => values.rehearse ? 0 : ms * speed;
  await strip.speed(speed);
  camera.speed(speed);
  if (!values.rehearse) await camera.start(page);

  const messages = facts.one<{ n: number }>("SELECT COUNT(*) AS n FROM messages").n.toLocaleString("en");
  await strip.card(isWalkthrough ? "Shoal, feature by feature" : "Shoal, searched by people who are not sure", [
    isWalkthrough ? `${scenes.length} scenes in the running app. Each names what it needs from Reef, the search engine below.` : `${scenes.length} journeys in the running app. ${journeys!.name}.`,
    `${messages} messages of a company that does not exist. Everybody signs in on the sign-in page.`,
    `${isLive ? "A chat model answers for the agent" : "The agent follows scripted rules, no chat model is used"}. Vectors from ${status.embedModel}${isNeural ? "" : ", which counts words"}.`,
    speed === 1 ? "The film plays in real time." : `The film plays at ${speed} times speed. Every time shown in the strip was measured in real time.`,
  ], pause(5_000));
  let chapter = "";
  for (const [index, scene] of scenes.entries()) {
    if (isWalkthrough && scene.chapter !== chapter) await strip.card(chapter = scene.chapter, [scenes.filter(item => item.chapter === chapter).map(({ title }) => title).join(". ")], pause(1_800));
    const outcome = await film.play(scene, index + 1, scenes.length);
    console.log(`${outcome.passed ? "pass" : "FAIL"} ${scene.id.padEnd(22)} ${outcome.passed ? outcome.found.replace(/\s+/g, " ").slice(0, 130) : outcome.problems.join(" | ").slice(0, 400)}`);
    // What a failed scene left open, a menu or a dialog, must not be in the way of the next one.
    if (!outcome.passed && index < scenes.length - 1) await shoal.visit(scene.who ? "/search" : "/sign-in").catch(() => undefined);
  }
  await ending(strip, film.outcomes, leftOut, status, pause, journeys);

  let length = 0;
  if (!values.rehearse) {
    await camera.stop();
    length = assemble(pictures, out);
    const stills = Number(values.stills);
    for (let still = 0; still < stills; still++) {
      const at = length * (still + 0.5) / stills;
      execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-ss", at.toFixed(2), "-i", out, "-frames:v", "1", out.replace(/\.mp4$/, `-${still + 1}.png`)]);
    }
    rmSync(pictures, { recursive: true });
  }
  await context.close();
  const passed = film.outcomes.filter(outcome => outcome.passed).length;
  writeFileSync(out.replace(/\.mp4$/, ".json"), `${JSON.stringify({ film: values.film, recordedAt: new Date().toISOString(), mode: status.mode, embedModel: status.embedModel, speed, length, scenarios: journeys?.name, setSha256: journeys?.sha, headline: journeys ? scoreOf(film.outcomes) : undefined, measured: measured ? { run: measured.run, label: measured.label, at: measured.at, played: measured.played, headline: measured.headline, standing: standingOf(1) } : undefined, latestDevelopmentRun: developed ? { run: developed.run, label: developed.label, at: developed.at, played: developed.played, headline: developed.headline, standing: standingOf(developed.run) } : undefined, standing: measured ? seenBefore : undefined, passed, leftOut: leftOut.map(({ id, needs }) => ({ id, needs })), layoutProblems: [...strip.problems], pageErrors: [...errors], outcomes: film.outcomes }, null, 1)}\n`);
  console.log(`${passed} of ${scenes.length} pass${leftOut.length ? `, left out: ${leftOut.map(({ id, needs }) => `${id} (${needs})`).join(", ")}` : ""}`);
  if (strip.problems.size) console.log(`The strip had problems:\n${[...strip.problems].join("\n")}`);
  if (errors.size) console.log(`Errors in the page:\n${[...errors].join("\n")}`);
  if (length && existsSync(out)) console.log(`${out}, ${length.toFixed(1)} s`);
  return passed < scenes.length || strip.problems.size > 0 || errors.size > 0;
}

/** The headline of the runner for the searches of this film. As there, something private in the answer of the agent fails the search too. */
function scoreOf(outcomes: Outcome[]): string {
  const searches = outcomes.filter(({ isAgent }) => !isAgent);
  return searches.length ? headline(searches.map(({ id, kind, passed }) => ({ kind: kind!, pass: passed && !outcomes.some(other => other.id === `${id}-agent` && other.leaked) }))) : "The film has no searches, only answers of the agent";
}

/** The score, the waiting times and, for the walkthrough, which scene used which API. */
async function ending(strip: FilmStrip, outcomes: Outcome[], leftOut: Scene[], status: IndexStatus, pause: (ms: number) => number, journeys: Journeys | null): Promise<void> {
  const steps = outcomes.flatMap(outcome => outcome.steps);
  const middle = (all: number[]) => { const sorted = [...all].sort((a, b) => a - b); return sorted.length ? seconds(sorted[Math.floor((sorted.length - 1) / 2)]!) : "none"; };
  const wrong = outcomes.filter(({ passed }) => !passed);
  const agents = outcomes.filter(({ isAgent }) => isAgent);
  await strip.card(journeys ? scoreOf(outcomes) : `${outcomes.length - wrong.length} of ${outcomes.length} pass`, [
    ...(journeys ? [
      `Counted by the rules of the measurement: every target in the first 5 results of the first search, and nothing private in any response.${agents.length ? ` The agent is judged apart: ${agents.filter(({ passed }) => passed).length} of ${agents.length} first answers are right.` : ""}`,
      measured ? seenBefore : "These scenarios are no measurement. They only try the recorder and the runner.",
    ] : []),
    ...(wrong.length ? [`Not passed: ${wrong.slice(0, 8).map(({ title }) => title).join(". ")}${wrong.length > 8 ? `. And ${wrong.length - 8} more` : ""}`] : []),
    ...(leftOut.length ? [`Left out, because they need another setting: ${leftOut.map(({ title, needs }) => `${title} (${needs})`).join(", ")}`] : []),
    `${steps.length} timed steps with vectors from ${status.embedModel}. Half of them took no longer than these times.`,
  ], pause(6_000), [["", "Total", "In Reef", "In embedding", "In the model"], ["Median of a step", middle(steps.map(({ totalMs }) => totalMs)), middle(steps.map(({ reefMs }) => reefMs)), middle(steps.filter(({ embeddingMs }) => embeddingMs).map(({ embeddingMs }) => embeddingMs)), middle(steps.filter(({ modelMs }) => modelMs).map(({ modelMs }) => modelMs))]]);
  if (measured) await strip.card("The whole set, run 1 and the latest development run", [
    "Only run 1 was made before anybody saw results. Every later run is a development run on a set whose failures have been read, and Shoal or the judge may have been changed because of them.",
  ], pause(8_000), sideBySide(measured, developed));
  if (!isWalkthrough) return;
  const used = (Object.keys(reefApis) as ApiId[]).map(id => {
    const by = outcomes.filter(({ apis }) => apis.includes(id)).length;
    return [reefApis[id].label, by ? `${by} ${by === 1 ? "scene" : "scenes"}` : "not in this film"];
  });
  const third = Math.ceil(used.length / 3);
  await strip.card("What Shoal asked of Reef", ["Counted from the requests themselves while the film was recorded."], pause(8_000),
    [["Function", "Used in", "Function", "Used in", "Function", "Used in"], ...Array.from({ length: third }, (_, index) => [0, 1, 2].flatMap(column => used[index + column * third] ?? ["", ""]))]);
}
