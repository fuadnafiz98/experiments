/**
 * Measures searches of Shoal on two versions of Reef, one after the other, with the same company:
 *
 *   node --import tsx scripts/compare-reefs.ts --folder <empty folder> --other <folder of the other Reef> [--rounds 40] [--seconds 40] [--only released|improved]
 *
 * It starts each Reef itself (SHOAL_REEF_DIR for the second), indexes a copy of the app database at SHOAL_DB and calls the search of the
 * app directly, without a web server. The first Reef is the one of the repository. It prints a table and writes the numbers to
 * <folder>/results.json.
 */
import { spawn } from "node:child_process";
import { copyFileSync, mkdirSync, openSync, readFileSync, writeFileSync } from "node:fs";
import { createServer, type AddressInfo } from "node:net";
import { loadavg } from "node:os";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { parseArgs } from "node:util";
import { capabilities } from "../apps/web/lib/capabilities";
import type { ReefCall, SearchRequest } from "../apps/web/lib/contract";
import { databasePath, openDatabase, useDatabase } from "../apps/web/lib/db";
import { indexTarget, indexTargets } from "../apps/web/lib/indexer";
import { postMessage } from "../apps/web/lib/post";
import { drainQueue } from "../apps/web/lib/queue";
import { viewerFor } from "../apps/web/lib/scoped";
import { countMessages, searchTyped } from "../apps/web/lib/search";
import * as store from "../apps/web/lib/store";
import { loadEnvironment } from "./environment";

loadEnvironment();
const root = path.resolve(import.meta.dirname, "..");
const { values } = parseArgs({ options: { folder: { type: "string" }, other: { type: "string" }, rounds: { type: "string", default: "40" }, seconds: { type: "string", default: "40" }, only: { type: "string" }, measure: { type: "string" } } });
if (!values.folder) throw new Error("--folder names an empty folder for the databases.");
const folder = path.resolve(values.folder);

const words = ["gateway", "battery", "calibration", "invoice", "sensor", "firmware", "dashboard", "customer", "password", "release"];
const texts = ["gateway restarts after firmware update", "battery drains too fast", "who owns the billing service", "calibration of the river sensor", "customer cannot upload photos", "password policy decision", "release date of the dashboard", "alerts arrive too late"];
type Ask = (personId: string, round: number) => Promise<ReefCall[]>;
type Shape = "word" | "hybrid" | "filtered" | "one per thread" | "newest" | "count";
interface Numbers { p50: number; p95: number; searches: number; requests: number }
interface Results { reef: "released" | "improved"; load: number[]; messages: number; alone: Record<Shape, Numbers>; together: Record<Shape, Numbers>; posts: Omit<Numbers, "requests">; failures: number; perSecond: number }

const at = (sorted: number[], share: number) => Math.round((sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * share))] ?? 0) * 10) / 10;
const summary = (taken: { ms: number; requests: number }[]): Numbers => {
  const times = taken.map(({ ms }) => ms).sort((a, b) => a - b);
  return { p50: at(times, 0.5), p95: at(times, 0.95), searches: taken.length, requests: Math.round(taken.reduce((sum, { requests }) => sum + requests, 0) / Math.max(1, taken.length) * 10) / 10 };
};

async function measure(reef: Results["reef"]): Promise<Results> {
  const db = openDatabase(databasePath());
  useDatabase(db);
  for (const target of indexTargets(db)) await indexTarget(db, target, () => {});
  await capabilities();
  const people = store.people(db).slice(0, 8).map(({ id }) => id);
  const channelsOf = new Map(people.map(id => [id, store.channels(db, id).filter(({ kind }) => kind === "public").toSorted((a, b) => b.messageCount - a.messageCount)]));
  // What the search page sends.
  const page = async (personId: string, request: Partial<SearchRequest>) =>
    (await searchTyped(db, viewerFor(db, personId), { query: "", scope: "messages", mode: "hybrid", sort: "relevance", limit: 20, ...request }, { facets: true, correct: true, wordsInstead: true, forPage: true })).reef;
  const word = (round: number) => words[round % words.length]!;
  const text = (round: number) => texts[round % texts.length]!;
  const shapes: Record<Shape, Ask> = {
    word: (person, round) => page(person, { query: word(round), mode: "text" }),
    hybrid: (person, round) => page(person, { query: text(round) }),
    filtered: (person, round) => page(person, { query: text(round), channelIds: channelsOf.get(person)!.slice(round % 3, round % 3 + 2).map(({ id }) => id), kinds: ["message", "problem"], from: "2025-03-01" }),
    "one per thread": (person, round) => page(person, { query: word(round), mode: "text", onePerThread: true }),
    newest: (person, round) => page(person, { query: word(round), mode: "text", sort: "newest" }),
    count: async (person, round) => (await countMessages(db, viewerFor(db, person), "author", {}, word(round))).reef,
  };
  const names = Object.keys(shapes) as Shape[];
  const load = [loadavg()[0]!];
  const timed = async (run: () => Promise<ReefCall[]>) => { const started = performance.now(); const calls = await run(); return { ms: performance.now() - started, requests: calls.length }; };

  const alone = {} as Results["alone"];
  for (const name of names) {
    for (let round = 0; round < 5; round++) await shapes[name](people[1]!, round);
    const taken = [];
    for (let round = 0; round < Number(values.rounds); round++) taken.push(await timed(() => shapes[name](people[1]!, round)));
    alone[name] = summary(taken);
  }
  load.push(loadavg()[0]!);

  const taken = Object.fromEntries(names.map(name => [name, []])) as unknown as Record<Shape, { ms: number; requests: number }[]>;
  const posts: { ms: number; requests: number }[] = [];
  let failures = 0;
  const seconds = Number(values.seconds);
  const end = Date.now() + seconds * 1_000;
  const attempt = async (list: { ms: number; requests: number }[], run: () => Promise<ReefCall[]>) => { try { list.push(await timed(run)); } catch (error) { failures++; console.error(error instanceof Error ? error.message : error); } };
  await Promise.all([
    ...people.map(async (person, index) => { for (let round = index; Date.now() < end; round++) { const name = names[round % names.length]!; await attempt(taken[name], () => shapes[name](person, round)); } }),
    ...people.slice(0, 2).map(async person => {
      const channelId = channelsOf.get(person)![0]!.id;
      for (let round = 0; Date.now() < end; round++) {
        await attempt(posts, async () => (await postMessage(db, { channelId, authorId: person, text: `The ${word(round)} was checked again, nothing new in round ${round}.`, threadId: null })).reef);
        await new Promise(resolve => setTimeout(resolve, 1_000));
      }
    }),
  ]);
  load.push(loadavg()[0]!);
  await drainQueue(db, 30_000);
  const together = Object.fromEntries(names.map(name => [name, summary(taken[name])])) as Results["together"];
  const { requests: _requests, ...posted } = summary(posts);
  const messages = Number(db.prepare("SELECT COUNT(*) AS n FROM messages").get()!.n);
  db.close();
  return { reef, load: load.map(value => Math.round(value * 10) / 10), messages, alone, together, posts: posted, failures, perSecond: Math.round(names.reduce((sum, name) => sum + taken[name].length, 0) / seconds * 10) / 10 };
}

const freePort = () => new Promise<number>(resolve => { const server = createServer().listen(0, "127.0.0.1", () => { const { port } = server.address() as AddressInfo; server.close(() => resolve(port)); }); });

async function runOn(reef: Results["reef"], reefFolder: string | undefined): Promise<Results> {
  const own = path.join(folder, reef);
  mkdirSync(own, { recursive: true });
  const { SHOAL_REEF_DIR: _inherited, ...inherited } = process.env;
  const env = {
    ...inherited, ...(reefFolder ? { SHOAL_REEF_DIR: path.resolve(reefFolder) } : {}), SHOAL_DB: path.join(own, "shoal.db"), REEF_DB: path.join(own, "reef.sqlite3"), REEF_URL: `http://127.0.0.1:${await freePort()}`,
    REEF_EMBED_URL: "", REEF_EMBED_MODEL: "", SHOAL_MODE: "demo",
  };
  const log = openSync(path.join(own, "reef.log"), "a");
  const script = (name: string, ...more: string[]) => ["--disable-warning=ExperimentalWarning", "--import", "tsx", path.join(root, "scripts", name), ...more];
  const server = spawn(process.execPath, script("reef.ts"), { cwd: root, env, stdio: ["ignore", log, log] });
  const stopped = new Promise(resolve => server.once("exit", resolve));
  try {
    for (let i = 0; !await fetch(`${env.REEF_URL}/v1/namespaces`, { headers: { Authorization: `Bearer ${process.env.REEF_API_KEY}` } }).then(({ ok }) => ok, () => false); i++) {
      if (i > 300) throw new Error("Reef did not start.");
      await new Promise(resolve => setTimeout(resolve, 200));
    }
    const code = await new Promise(resolve => spawn(process.execPath, script("compare-reefs.ts", "--folder", folder, "--rounds", values.rounds, "--seconds", values.seconds, "--measure", reef), { cwd: root, env, stdio: "inherit" }).on("exit", resolve));
    if (code !== 0) throw new Error(`Measuring the ${reef} Reef failed.`);
  } finally {
    server.kill("SIGTERM");
    await stopped;
  }
  return JSON.parse(readFileSync(path.join(own, "results.json"), "utf8")) as Results;
}

if (values.measure === "released" || values.measure === "improved") {
  writeFileSync(path.join(folder, values.measure, "results.json"), JSON.stringify(await measure(values.measure)));
} else {
  // With the setting of SHOAL_REEF_QUERIES, how many requests Shoal sends at a time can be tried out on one of them.
  if (!values.other) throw new Error("--other names the folder of the Reef to compare with.");
  const source = new DatabaseSync(databasePath());
  source.exec("PRAGMA wal_checkpoint(TRUNCATE)");
  source.close();
  const results: Results[] = [];
  for (const [reef, other] of [["released", undefined], ["improved", values.other]] as const) {
    if (values.only && values.only !== reef) continue;
    mkdirSync(path.join(folder, reef), { recursive: true });
    copyFileSync(databasePath(), path.join(folder, reef, "shoal.db"));
    results.push(await runOn(reef, other));
  }
  writeFileSync(path.join(folder, "results.json"), JSON.stringify(results, null, 2));
  const [before = results[0]!, after = before] = results;
  const cell = ({ p50, p95 }: { p50: number; p95: number }) => `${Math.round(p50)} / ${Math.round(p95)}`;
  console.log("| Search | Alone, released | Alone, improved | 8 people, released | 8 people, improved | Requests, released | Requests, improved |\n| --- | --- | --- | --- | --- | --- | --- |");
  for (const name of Object.keys(before.alone) as Shape[]) console.log(`| ${name} | ${cell(before.alone[name])} | ${cell(after.alone[name])} | ${cell(before.together[name])} | ${cell(after.together[name])} | ${before.alone[name].requests} | ${after.alone[name].requests} |`);
  console.log(`| a post | | | ${cell(before.posts)} | ${cell(after.posts)} | | |`);
  for (const { reef, load, messages, failures, perSecond } of results) console.log(`${reef}: ${messages} messages at the end, ${perSecond} searches per second together, ${failures} failures, load average ${load.join(", ")} (before, between, after)`);
}
