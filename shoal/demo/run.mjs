/**
 * Runs the scenarios in a browser against a running Shoal: npm run demo
 * It writes results/<mode>-<scale>.json, and RESULTS.md with all stored runs side by side.
 *
 *   --record        also films the run and writes shoal-walkthrough.mp4 (needs ffmpeg). With --suite realistic it plays the
 *                   journeys listed in film.ts, and writes shoal-realistic.mp4, or shoal-realistic-scripted.mp4 in demo mode
 *   --speed 1.3     how much faster than real time the film plays, 1 for real time
 *   --only a,b      scenario ids or chapter names. Results then go to results/partial.json only
 *   --pace 4        seconds to rest after an answer of a chat model, because free models limit requests per minute
 *   --out folder    where results and video go, default demo/
 *   --suite realistic   plays the journeys of realistic.ts: people who are unsure, misspell and misremember. Results go to
 *                   results/realistic-<mode>-<label>.json and RESULTS-realistic.md
 *   --label final   name of a run of the realistic suite, so that a first and a later run stay next to each other
 *   --shots folder  saves the page as it is at the end of each journey, to judge the checks by eye
 *   --sample        only the journeys chosen for chat models beforehand, because free models limit requests per day
 *
 * SHOAL_URL is the address of the app, SHOAL_DB its database. Scenarios post messages, so use a generated database.
 * Playwright must be installed globally.
 */
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { parseArgs } from "node:util";
import { register } from "tsx/esm/api";

register();
const { Facts } = await import("./facts.ts");
const { Shoal } = await import("./driver.ts");
const { Overlay } = await import("./overlay.ts");
const { report, responseTimes, runName, scores, verdict, writers } = await import("./report.ts");
const { realisticReport } = await import("./report-realistic.ts");
const { exposed } = await import("./exposed.ts");
const { signIn } = await import("../scripts/sign-in.mjs");

const { values } = parseArgs({ options: { suite: { type: "string", default: "scenarios" }, label: { type: "string", default: "final" }, sample: { type: "boolean", default: false }, record: { type: "boolean", default: false }, only: { type: "string" }, pace: { type: "string", default: "4" }, speed: { type: "string", default: "1.3" }, shots: { type: "string" }, out: { type: "string", default: import.meta.dirname } } });
const realistic = values.suite === "realistic" ? await import("./realistic-suite.ts") : null;
if (!realistic && values.suite !== "scenarios") throw new Error("--suite is scenarios or realistic");
const regular = await import("./scenarios.ts");
const { scenarios } = realistic ?? regular;
const Check = realistic?.JourneyCheck ?? regular.Check;
const chapters = realistic ? [...new Set(scenarios.map(scenario => scenario.chapter))] : regular.chapters;
const film = realistic && values.record ? await import("./film.ts") : null;
if (film && values.label === "final") values.label = "film";
const base = process.env.SHOAL_URL ?? "http://127.0.0.1:3000";
const out = path.resolve(values.out);
const wanted = values.only?.split(",").map(item => item.trim());
const chosen = scenarios.filter(scenario => !values.sample || scenario.live).filter(scenario => wanted || !film || film.filmed.includes(scenario.id)).filter(scenario => !wanted || wanted.includes(scenario.id) || wanted.includes(scenario.chapter));
if (!chosen.length) throw new Error(`--only matches nothing. Ids: ${scenarios.map(scenario => scenario.id).join(", ")}`);

const facts = new Facts(path.resolve(process.env.SHOAL_DB || path.join(import.meta.dirname, "../data/shoal.db")));
const ownWords = realistic?.requireOwnWords(facts);
// Only an administrator may read the state of the index.
const { mode, embedModel } = await signIn(base, facts.admin).then(({ headers }) => fetch(`${base}/api/index/status`, { headers })).then(response => {
  if (!response.ok) throw new Error(`The state of the index cannot be read: status ${response.status}`);
  return response.json();
});
const { chromium } = createRequire(path.join(execFileSync("npm", ["root", "-g"], { encoding: "utf8" }).trim(), "/"))("playwright");

mkdirSync(out, { recursive: true });
if (values.shots) mkdirSync(values.shots, { recursive: true });
const films = path.join(out, "recording");
const browser = await chromium.launch();
const size = { width: 1440, height: 900 };
const context = await browser.newContext({ viewport: size, colorScheme: "light", locale: "en-GB", ...(values.record ? { recordVideo: { dir: films, size } } : {}) });
const page = await context.newPage();
const errors = [];
page.on("pageerror", error => errors.push(String(error)));
page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
/** What the key has used so far in USD, so that a run can say what it cost. Null without a key or in demo mode. */
async function spent() {
  if (mode !== "live" || !process.env.OPENROUTER_API_KEY) return null;
  const response = await fetch("https://openrouter.ai/api/v1/key", { headers: { Authorization: `Bearer ${process.env.OPENROUTER_API_KEY}` } }).catch(() => null);
  return response?.ok ? (await response.json()).data.usage : null;
}
const spentBefore = await spent();
/** The first of the configured models. The others only answer when it fails. */
const chatModel = mode === "live" ? process.env.SHOAL_CHAT_MODELS?.split(",")[0].trim() || (await import("../apps/web/lib/model.ts")).freeModels[0] : null;
const overlay = values.record ? new Overlay(Number(values.speed), chatModel) : null;
const shoal = await Shoal.open(page, base, overlay);

const run = { startedAt: new Date().toISOString(), mode, embedModel, messages: facts.one("SELECT COUNT(*) AS n FROM messages").n, ...(ownWords ? { ownWords, label: values.label } : {}), outcomes: [] };
await overlay?.title(realistic ? "Shoal: finding things you only half remember" : "Shoal: a team chat on Reef", [
  `${chosen.length} ${realistic ? "journeys" : "scenarios"} in the real app with ${run.messages.toLocaleString("en")} generated messages.`,
  realistic ? "People who are vague, misspell, or remember the wrong person, year or channel. Hardly any word they type is in what they look for."
    : "Channels, search, filters, threads, documents, company memory, the agent, permissions and hard cases.",
  mode === "live" ? `The chat model ${chatModel} answers for the agent and writes further searches for people who find nothing.` : `The agent follows scripted rules, without a chat model.${film ? " The scores with a chat model, from earlier runs, are at the end." : ""}`,
  ...(film ? [`Search compares meaning with ${embedModel}. ${scenarios.length - chosen.length} of the ${scenarios.length} journeys are left out for length, none of them because it fails.`] : []),
  ...(values.speed === "1" ? [] : [`This film plays at ${values.speed} times speed. Every time it shows was measured in real time.`]),
  film ? "The strip above shows who asks, what they type, each wait split into Reef, embedding and model, what helped, and the verdict." : "The strip above shows each question, the response time, the time spent in Reef, and whether the result is correct.",
]);
for (const chapter of chapters) {
  const items = chosen.filter(scenario => scenario.chapter === chapter);
  if (items.length) await overlay?.chapter(chapter, items.length);
  for (const scenario of items) await play(scenario);
}

async function play({ run: journey, viewer, ...scenario }) {
  const check = new Check();
  let found;
  const person = viewer?.(facts) ?? facts.admin;
  shoal.begin();
  await overlay?.scenario({ ...scenario, title: `${scenario.chapter}: ${scenario.title}. Viewing as ${person}` });
  try {
    await shoal.viewAs(person);
    found = await journey(shoal, facts, check);
  } catch (error) {
    check.ok(false, `The journey stopped: ${error.message.split("\n").slice(0, 2).join(" ")}`);
  }
  const outcome = { ...scenario, expectsNothing: Boolean(scenario.expectsNothing), viewer: person, correct: !check.problems.length, problems: check.problems, timings: shoal.timings, ...(realistic ? { ...found, plain: await realistic.plainSearch(scenario.id, facts, base) } : {}) };
  run.outcomes.push(outcome);
  if (values.shots) await page.screenshot({ path: path.join(values.shots, `${scenario.id}.png`) });
  const longest = Math.max(0, ...outcome.timings.map(timing => timing.doneMs));
  console.log(`${outcome.correct ? "ok   " : "WRONG"} ${scenario.id.padEnd(24)} ${String(Math.round(longest)).padStart(6)} ms${check.problems.map(problem => `\n        ${problem.slice(0, 260)}`).join("")}`);
  await overlay?.verdict(film ? film.filmVerdict(outcome) : verdict(outcome), check.problems[0], film?.helped(outcome));
  await shoal.look(outcome.correct ? film ? 2_800 : 1_600 : film ? 4_000 : 2_600);
  if (outcome.correct && film?.opensSource.has(scenario.id)) {
    await shoal.openSource(1);
    await shoal.markedPassage();
    await shoal.look(4_000);
  }
  // Only now, because the relay remembers a text, and the journey would then wait less than a person does.
  const sides = await film?.comparison(scenario.id, facts, base);
  if (sides) await overlay.sides(sides.text, sides.columns, 9_000);
  if (outcome.timings.some(timing => timing.agent?.model)) await page.waitForTimeout(Math.max(0, Number(values.pace) * 1_000 - (overlay ? 2_500 : 0)));
  if (check.problems.some(problem => problem.startsWith("The journey stopped"))) await shoal.visit("/");
}

/** The provider counts a request up to half a minute after it. */
async function readCost(waitMs) {
  if (spentBefore === null) return;
  await page.waitForTimeout(waitMs);
  run.usd = Math.max(0, await spent() - spentBefore);
  console.log(`Cost of the run: ${run.usd.toFixed(4)} USD`);
}
const correct = run.outcomes.filter(outcome => outcome.correct).length;
const times = responseTimes(run.outcomes).filter(([, waits]) => !waits.startsWith("0 ms")).map(([name, waits]) => `${name} ${waits}`).join(", ");
await overlay?.table(`${correct} of ${run.outcomes.length} ${realistic ? "journeys" : "scenarios"} correct`, [
  `Response time p50 / p95: ${times}`, `Answers by ${writers(run.outcomes) || "nobody, no question was asked"}`,
  `Embeddings ${embedModel}${embedModel.startsWith("local/") ? ", which count words" : ""}. ${run.messages.toLocaleString("en")} messages.`,
], scores(run.outcomes), 14_000);
if (film) {
  await overlay.table("All 54 journeys, first run and final", ["Between a first and a final run the app was improved after reading failures, so final scores are optimistic.", film.liveCost()], film.scoreboard(), 14_000);
  await readCost(3_000);
  await overlay.table("How long people wait", ["Stored final runs. Reef without the time it waits for the embedding provider.", ...(run.usd === undefined ? [] : [`The journeys of this film cost ${run.usd.toFixed(3)} USD for the chat model and embeddings.`])], film.waits(), 13_000);
  await overlay.table("Word-count vectors against neural vectors", ["Hybrid search, 20,000 messages, openai/text-embedding-3-small with 512 dimensions."], film.vectors, 13_000);
  await overlay.table("What this exposed in Reef", ["New since the first film. Measured with neural vectors and a chat model, see REEF-FINDINGS.md."], film.newlyExposed, 15_000);
} else await overlay?.table("What this exposed in Reef", ["Measured request by request. Shoal avoids some of them, see REEF-FINDINGS.md."], exposed, 16_000);
if (!film) await readCost(40_000);
await context.close();
await browser.close();
const results = path.join(out, "results");
mkdirSync(results, { recursive: true });
writeFileSync(path.join(results, `${wanted ? "partial" : realistic ? `realistic-${mode}-${values.label}` : runName(run)}.json`), `${JSON.stringify(run, null, 1)}\n`);
const stored = ["live-small", "demo-small", "live-full", "demo-full"].map(name => path.join(results, `${name}.json`)).filter(file => existsSync(file));
if (!wanted && !realistic) writeFileSync(path.join(out, "RESULTS.md"), `${report(stored.map(file => JSON.parse(readFileSync(file, "utf8"))))}\n${readFileSync(path.join(import.meta.dirname, "live-runs.md"), "utf8")}`);
if (!wanted && realistic) {
  const runs = ["demo-first", "demo-final", "live-paid-first", "live-paid-final", "live-first", "live-final"].map(name => path.join(results, `realistic-${name}.json`)).filter(file => existsSync(file)).map(file => JSON.parse(readFileSync(file, "utf8")));
  if (runs.length) writeFileSync(path.join(out, "RESULTS-realistic.md"), realisticReport(runs));
}
if (values.record) {
  const file = path.join(out, !realistic ? "shoal-walkthrough.mp4" : mode === "live" ? "shoal-realistic.mp4" : "shoal-realistic-scripted.mp4");
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-i", await page.video().path(), "-vf", `setpts=PTS/${Number(values.speed)}`, "-r", "25", "-c:v", "libx264", "-preset", "medium", "-crf", "23", "-pix_fmt", "yuv420p", "-movflags", "+faststart", file]);
  rmSync(films, { recursive: true });
  console.log(`Recorded ${file}`);
}
if (errors.length) console.log(`Browser errors:\n${[...new Set(errors)].join("\n")}`);
console.log(`${correct} of ${run.outcomes.length} correct`);
process.exitCode = correct === run.outcomes.length ? 0 : 1;
