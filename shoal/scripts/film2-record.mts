import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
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
import { chapters, closing, recordSession, setupScenes } from "../demo/film2/setup";
import { type Journeys, misfits, privateTextOf, readJourneys } from "../demo/film2/scenario-file";
import { Stack } from "../demo/film2/stack";
import { size } from "../demo/film2/size";
import { FilmStrip } from "../demo/film2/strip";
import { walkthrough } from "../demo/film2/walkthrough";
import { headline } from "./hard2-report";
import { latestDevelopmentRun, measuredFirst, remember, sideBySide, standingOf } from "./hard2-set";
import { signIn } from "./sign-in.mjs";

const root = path.resolve(import.meta.dirname, "..");
const { values } = parseArgs({ options: {
  film: { type: "string" }, scenarios: { type: "string", default: path.join(root, "demo/film2/stand-in.json") }, only: { type: "string" }, speed: { type: "string" }, out: { type: "string" },
  data: { type: "string" }, app: { type: "string", default: path.join(root, "apps/web") }, stills: { type: "string", default: "0" }, rehearse: { type: "boolean", default: false }, check: { type: "boolean", default: false },
} });
if (values.film !== "setup" && values.film !== "walkthrough" && values.film !== "journeys") throw new Error("--film is setup, walkthrough or journeys");
const isWalkthrough = values.film === "walkthrough", isSetup = values.film === "setup";
const speed = Number(values.speed ?? (isSetup ? "1" : "1.3"));
if (!(speed > 0)) throw new Error("--speed is a number above 0");
const out = path.resolve(values.out ?? (isSetup ? path.join(root, "demo/shoal-setup-and-walkthrough.mp4") : path.join(root, "data/film2", `${values.film}.mp4`)));
const pictures = `${out.replace(/\.mp4$/, "")}-recording`;
mkdirSync(path.dirname(out), { recursive: true });
const seconds = (ms: number) => ms < 1_000 ? `${Math.round(ms)} ms` : `${(ms / 1_000).toFixed(2)} s`;

const journeys = isWalkthrough || isSetup ? null : readJourneys(path.resolve(values.scenarios));
const measured = journeys?.home && !values.check ? measuredFirst(journeys.home) : null;
const developed = measured && latestDevelopmentRun(journeys!.home!);
const seed = journeys?.seed ?? 7;

const seenBefore = "This film plays a set whose failures have been read. Its score is a development figure, no measurement of something unseen.";

const data = path.resolve(values.data ?? path.join(root, "data", seed === 7 ? "film2" : `film2-seed-${seed}`));
mkdirSync(data, { recursive: true });
const session = isSetup ? await recordSession(path.dirname(root), data) : {};
console.log("Starting Reef and the web app");
const stack = await Stack.start({ data, app: path.resolve(values.app), seed });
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
  const storyboard = journeys ? journeyScenes(journeys.scenarios, facts, privateTextOf(facts, journeys.seed)) : isSetup ? setupScenes(session) : walkthrough;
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
  const film = new Film(shoal, strip, stack, facts);
  film.isQuick = values.rehearse;
  const pause = (ms: number) => values.rehearse ? 0 : ms * speed;
  await strip.speed(speed);
  camera.speed(speed);
  const messages = facts.one<{ n: number }>("SELECT COUNT(*) AS n FROM messages").n.toLocaleString("en");
  const opening = (ms: number) => isSetup ? strip.card("Reef and Shoal, from the first command to daily use", [
    "Reef is a search server that speaks the HTTP API of turbopuffer. Shoal is a team chat whose search and agent run on it.",
    `The company in it does not exist: ${messages} messages, all generated. The film shows ${scenes.length} scenes in ${chapters.length} chapters.`,
    "Every time on screen was measured. Terminal scenes leave out long waits, and everything else plays in real time.",
  ], ms) : strip.card(isWalkthrough ? "Shoal, feature by feature" : "Shoal, searched by people who are not sure", [
    isWalkthrough ? `${scenes.length} scenes in the running app. Each names what it needs from Reef, the search engine below.` : `${scenes.length} journeys in the running app. ${journeys!.name}.`,
    `${messages} messages of a company that does not exist. Everybody signs in on the sign-in page.`,
    `${isLive ? "A chat model answers for the agent" : "The agent follows scripted rules, no chat model is used"}. Vectors from ${status.embedModel}${isNeural ? "" : ", which counts words"}.`,
    speed === 1 ? "The film plays in real time." : `The film plays at ${speed} times speed. Every time shown in the strip was measured in real time.`,
  ], ms);
  await opening(values.rehearse ? 0 : 200);
  if (!values.rehearse) await camera.start(page);
  const startedAt = Date.now();
  await opening(pause(isSetup ? 6_500 : 5_000));
  let chapter = "";
  const begun: { title: string; at: number }[] = [];
  for (const [index, scene] of scenes.entries()) {
    if (isSetup && scene.chapter !== chapter) {
      const { title, sentence, mode } = chapters.find(({ title }) => title.endsWith(` ${scene.chapter}`))!;
      chapter = scene.chapter;
      begun.push({ title, at: (Date.now() - startedAt) / 1_000 / speed });
      await strip.card(title, [sentence, mode(isLive, status.embedModel)], pause(4_500));
    }
    if (isWalkthrough && scene.chapter !== chapter) await strip.card(chapter = scene.chapter, [scenes.filter(item => item.chapter === chapter).map(({ title }) => title).join(". ")], pause(1_800));
    const outcome = await film.play(scene, index + 1, scenes.length);
    console.log(`${outcome.passed ? "pass" : "FAIL"} ${scene.id.padEnd(22)} ${outcome.passed ? outcome.found.replace(/\s+/g, " ").slice(0, 130) : outcome.problems.join(" | ").slice(0, 400)}`);
    if (!outcome.passed && index < scenes.length - 1) await shoal.visit(scene.who ? "/search" : "/sign-in").catch(() => undefined);
  }
  if (isSetup) {
    const { checks, times } = closing(session, readFileSync(path.join(root, "../reef/docs/COMPAT-ROUNDS.md"), "utf8"));
    begun.push({ title: "Measured numbers", at: (Date.now() - startedAt) / 1_000 / speed });
    await strip.card("What was checked", [], pause(8_000), checks);
    await strip.card("What the new index changed", [`Times are from ${times.source}. Searches became faster, and building the index became slower.`, "Still open: a pattern inside Not reads every text, and so does a pattern without three known letters in a row."], pause(9_000), times.rows);
  } else await ending(strip, film.outcomes, leftOut, status, pause, journeys);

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
  writeFileSync(out.replace(/\.mp4$/, ".json"), `${JSON.stringify({ film: values.film, chapters: begun, recordedAt: new Date().toISOString(), mode: status.mode, embedModel: status.embedModel, speed, length, scenarios: journeys?.name, setSha256: journeys?.sha, headline: journeys ? scoreOf(film.outcomes) : undefined, measured: measured ? { run: measured.run, label: measured.label, at: measured.at, played: measured.played, headline: measured.headline, standing: standingOf(1) } : undefined, latestDevelopmentRun: developed ? { run: developed.run, label: developed.label, at: developed.at, played: developed.played, headline: developed.headline, standing: standingOf(developed.run) } : undefined, standing: measured ? seenBefore : undefined, passed, leftOut: leftOut.map(({ id, needs }) => ({ id, needs })), layoutProblems: [...strip.problems], pageErrors: [...errors], outcomes: film.outcomes }, null, 1)}\n`);
  console.log(`${passed} of ${scenes.length} pass${leftOut.length ? `, left out: ${leftOut.map(({ id, needs }) => `${id} (${needs})`).join(", ")}` : ""}`);
  if (strip.problems.size) console.log(`The strip had problems:\n${[...strip.problems].join("\n")}`);
  if (errors.size) console.log(`Errors in the page:\n${[...errors].join("\n")}`);
  if (length && existsSync(out)) console.log(`${out}, ${length.toFixed(1)} s`);
  return passed < scenes.length || strip.problems.size > 0 || errors.size > 0;
}

function scoreOf(outcomes: Outcome[]): string {
  const searches = outcomes.filter(({ isAgent }) => !isAgent);
  return searches.length ? headline(searches.map(({ id, kind, passed }) => ({ kind: kind!, pass: passed && !outcomes.some(other => other.id === `${id}-agent` && other.leaked) }))) : "The film has no searches, only answers of the agent";
}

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
