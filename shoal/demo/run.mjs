/**
 * Runs the scenarios in a browser against a running Shoal: npm run demo
 * It writes results/<mode>-<scale>.json, and RESULTS.md with all stored runs side by side.
 *
 *   --record        also films the run and writes shoal-walkthrough.mp4 (needs ffmpeg)
 *   --speed 1.3     how much faster than real time the film plays, 1 for real time
 *   --only a,b      scenario ids or chapter names. Results then go to results/partial.json only
 *   --pace 4        seconds to rest after an answer of a chat model, because free models limit requests per minute
 *   --out folder    where results and video go, default demo/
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
const { scenarios, chapters, Check } = await import("./scenarios.ts");
const { Facts } = await import("./facts.ts");
const { Shoal } = await import("./driver.ts");
const { Overlay } = await import("./overlay.ts");
const { report, responseTimes, runName, scores, verdict, writers } = await import("./report.ts");
const { exposed } = await import("./exposed.ts");

const { values } = parseArgs({ options: { record: { type: "boolean", default: false }, only: { type: "string" }, pace: { type: "string", default: "4" }, speed: { type: "string", default: "1.3" }, out: { type: "string", default: import.meta.dirname } } });
const base = process.env.SHOAL_URL ?? "http://127.0.0.1:3000";
const out = path.resolve(values.out);
const wanted = values.only?.split(",").map(item => item.trim());
const chosen = scenarios.filter(scenario => !wanted || wanted.includes(scenario.id) || wanted.includes(scenario.chapter));
if (!chosen.length) throw new Error(`--only matches nothing. Ids: ${scenarios.map(scenario => scenario.id).join(", ")}`);

const facts = new Facts(path.resolve(process.env.SHOAL_DB || path.join(import.meta.dirname, "../data/shoal.db")));
const { mode, embedModel } = await fetch(`${base}/api/index/status`).then(response => response.json());
const { chromium } = createRequire(path.join(execFileSync("npm", ["root", "-g"], { encoding: "utf8" }).trim(), "/"))("playwright");

mkdirSync(out, { recursive: true });
const films = path.join(out, "recording");
const browser = await chromium.launch();
const size = { width: 1440, height: 900 };
const context = await browser.newContext({ viewport: size, colorScheme: "light", locale: "en-GB", ...(values.record ? { recordVideo: { dir: films, size } } : {}) });
const page = await context.newPage();
const errors = [];
page.on("pageerror", error => errors.push(String(error)));
page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
const overlay = values.record ? new Overlay(Number(values.speed)) : null;
const shoal = await Shoal.open(page, base, overlay);

const run = { startedAt: new Date().toISOString(), mode, embedModel, messages: facts.one("SELECT COUNT(*) AS n FROM messages").n, outcomes: [] };
await overlay?.title("Shoal: a team chat on Reef", [
  `${chosen.length} scenarios in the real app with ${run.messages.toLocaleString("en")} generated messages.`,
  "Channels, search, filters, threads, documents, company memory, the agent, permissions and hard cases.",
  mode === "live" ? "The agent answers with a free chat model from OpenRouter." : "The agent follows scripted rules, without a model.",
  ...(values.speed === "1" ? [] : [`This film plays at ${values.speed} times speed. Every time it shows was measured in real time.`]),
  "The strip above shows each question, the response time, the time spent in Reef, and whether the result is correct.",
]);
for (const chapter of chapters) {
  const items = chosen.filter(scenario => scenario.chapter === chapter);
  if (items.length) await overlay?.chapter(chapter, items.length);
  for (const scenario of items) await play(scenario);
}

async function play({ run: journey, viewer, ...scenario }) {
  const check = new Check();
  const person = viewer?.(facts) ?? facts.admin;
  shoal.begin();
  await overlay?.scenario({ ...scenario, title: `${scenario.chapter}: ${scenario.title}. Viewing as ${person}` });
  try {
    await shoal.viewAs(person);
    await journey(shoal, facts, check);
  } catch (error) {
    check.ok(false, `The journey stopped: ${error.message.split("\n").slice(0, 2).join(" ")}`);
  }
  const outcome = { ...scenario, expectsNothing: Boolean(scenario.expectsNothing), viewer: person, correct: !check.problems.length, problems: check.problems, timings: shoal.timings };
  run.outcomes.push(outcome);
  const longest = Math.max(0, ...outcome.timings.map(timing => timing.doneMs));
  console.log(`${outcome.correct ? "ok   " : "WRONG"} ${scenario.id.padEnd(24)} ${String(Math.round(longest)).padStart(6)} ms${check.problems.map(problem => `\n        ${problem.slice(0, 260)}`).join("")}`);
  await overlay?.verdict(verdict(outcome), check.problems[0]);
  await shoal.look(outcome.correct ? 1_600 : 2_600);
  if (outcome.timings.some(timing => timing.agent?.model)) await page.waitForTimeout(Math.max(0, Number(values.pace) * 1_000 - (overlay ? 2_500 : 0)));
  if (check.problems.some(problem => problem.startsWith("The journey stopped"))) await shoal.visit("/");
}

const correct = run.outcomes.filter(outcome => outcome.correct).length;
const times = responseTimes(run.outcomes).filter(([, waits]) => !waits.startsWith("0 ms")).map(([name, waits]) => `${name} ${waits}`).join(", ");
await overlay?.table(`${correct} of ${run.outcomes.length} scenarios correct`, [
  `Response time p50 / p95: ${times}`, `Answers by ${writers(run.outcomes) || "nobody, no question was asked"}`,
  `Embeddings ${embedModel}, which count words. ${run.messages.toLocaleString("en")} messages.`,
], scores(run.outcomes), 14_000);
await overlay?.table("What this exposed in Reef", ["Measured request by request. Shoal avoids some of them, see REEF-FINDINGS.md."], exposed, 16_000);
await context.close();
await browser.close();
const results = path.join(out, "results");
mkdirSync(results, { recursive: true });
writeFileSync(path.join(results, `${wanted ? "partial" : runName(run)}.json`), `${JSON.stringify(run, null, 1)}\n`);
const stored = ["live-small", "demo-small", "live-full", "demo-full"].map(name => path.join(results, `${name}.json`)).filter(file => existsSync(file));
if (!wanted) writeFileSync(path.join(out, "RESULTS.md"), `${report(stored.map(file => JSON.parse(readFileSync(file, "utf8"))))}\n${readFileSync(path.join(import.meta.dirname, "live-runs.md"), "utf8")}`);
if (values.record) {
  const film = path.join(out, "shoal-walkthrough.mp4");
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-i", await page.video().path(), "-vf", `setpts=PTS/${Number(values.speed)}`, "-r", "25", "-c:v", "libx264", "-preset", "medium", "-crf", "23", "-pix_fmt", "yuv420p", "-movflags", "+faststart", film]);
  rmSync(films, { recursive: true });
  console.log(`Recorded ${film}`);
}
if (errors.length) console.log(`Browser errors:\n${[...new Set(errors)].join("\n")}`);
console.log(`${correct} of ${run.outcomes.length} correct`);
process.exitCode = correct === run.outcomes.length ? 0 : 1;
