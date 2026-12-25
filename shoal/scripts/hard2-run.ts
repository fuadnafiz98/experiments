/**
 * Plays the second hard scenario set against a running Shoal, over its HTTP routes and with real sessions.
 *   node --import tsx scripts/hard2-run.ts --smoke                      proves that the runner works, with scenarios that are not measured
 *   node --import tsx scripts/hard2-run.ts --measure --label <name>     the measurement
 * Options: --set hard3 (another frozen set of eval/), --base http://127.0.0.1:3000, --kinds 1,2 (by number), --no-agent, --out <folder>, --allow-models.
 * Each text is typed once. Nothing is repeated, warmed up or worded again. eval/hard2/README.md has the rules.
 */
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { parseArgs } from "node:util";
import type { AgentAnswer, IndexStatus, SearchResponse, Session } from "../apps/web/lib/contract";
import { Corpus, sha256 } from "./hard2-corpus";
import { agentProblems, type Answer, asksForCounts, bodyOf, cannotBeTyped, listedIn, lookProblems, readCsv, rowsRead, stepProblems, takenFrom, typedText } from "./hard2-judge";
import { PrivateText, statedBy } from "./hard2-private";
import { type Exchange, RawFile, type RawResponse } from "./hard2-raw";
import { headline, report } from "./hard2-report";
import { folder, folderOf, nextRun, readSet, remember, standingOf } from "./hard2-set";
import { searching } from "./hard2-steps";
import { type Action, type ActionScenario, type FindScenario, kinds, type Race, type Request, type Scenario, type Stated, type Step } from "./hard2-types";
import { signIn } from "./sign-in.mjs";

const { values: options } = parseArgs({ options: {
  base: { type: "string", default: process.env.SHOAL_URL ?? "http://127.0.0.1:3000" }, smoke: { type: "boolean", default: false }, measure: { type: "boolean", default: false }, label: { type: "string" }, set: { type: "string", default: "hard2" },
  kinds: { type: "string" }, "no-agent": { type: "boolean", default: false }, out: { type: "string" }, "allow-models": { type: "boolean", default: false },
} });
if (options.smoke === options.measure) throw new Error("Choose --smoke to try the runner or --measure to play the measured set.");
const home = options.smoke ? folder : folderOf(options.set);
if (options.measure && nextRun(home) === 1 && (options.kinds || options["no-agent"])) throw new Error("The first run of the frozen set is its measurement, so it plays all kinds and asks the agent. Leave out --kinds and --no-agent.");
const base = options.base.replace(/\/$/, "");
const out = options.out ? path.resolve(options.out) : home;
const label = options.label ?? (options.smoke ? "smoke" : "first");
if (!/^[\w-]+$/.test(label)) throw new Error("--label may have letters, digits and hyphens.");
const resultFile = path.join(out, `results-${label}.json`);
if (existsSync(resultFile)) throw new Error(`${path.basename(resultFile)} exists already. Choose another --label, results are not overwritten.`);

const setName = options.smoke ? "smoke.json" : "scenarios.json";
const { set: { corpus: facts, ...set }, sha: setSha } = readSet(path.join(home, setName));
if (!facts) throw new Error(`${setName} does not say which company it belongs to.`);
// What nobody may be shown comes from the same company, not from the set.
const corpus = new Corpus(facts.seed, facts.scale);
if (corpus.facts().sha256 !== facts.sha256) throw new Error("The generator makes another company than the one of the set.");
const privateText = new PrivateText(corpus);
const closed = new Set(facts.hidden.map(({ id }) => id));

/** One request and where its time went. `reefMs` adds up what Shoal reports and is at most `ms`. Null where the app reports nothing. */
export interface Timed { kind: "search" | "write" | "agent" | "other"; ms: number; reefMs: number | null; budgetMs?: number }
export interface Problem { step: string; text: string; /** Right, but not in time. */ late?: true; leak?: true }
export interface Played {
  id: string; kind: Scenario["kind"]; title: string; asker: string; missingFeature?: string;
  /** First text, first five results, search only. For kinds 6 to 9 every step of the scenario. */
  pass: boolean; problems: Problem[];
  /** Kinds 1 to 5: the place of each target, null when it is not on the first page. */
  places?: (number | null)[];
  agent?: { pass: boolean; problems: string[]; answer: string; cited: string[] };
  requests: Timed[]; ms: number;
}

const sessions = new Map<string, { Cookie: string }>();
/** Signs in once for each person, before anything is timed. */
async function sessionOf(as: Step["as"]): Promise<Record<string, string>> {
  if (as === null) return {};
  const id = as === "forged" ? set.scenarios[0]!.asker.id : as;
  if (!sessions.has(id)) sessions.set(id, (await signIn(base, id)).headers);
  const session = sessions.get(id)!;
  return as === "forged" ? { Cookie: `${session.Cookie.slice(0, -8)}AAAAAAAA` } : session;
}

const typeOf = ({ method, path: route }: Request): Timed["kind"] => /^\/api\/search|^\/api\/memory(\?|$)/.test(route) ? "search" : route.startsWith("/api/agent") ? "agent" : method === "GET" || route.endsWith("/preview") || route.startsWith("/api/index") ? "other" : "write";

async function send(as: Step["as"], request: Request): Promise<{ answer: Answer; timed: Timed; raw: RawResponse }> {
  const headers = await sessionOf(as);
  const started = performance.now();
  const response = await fetch(`${base}${request.path}`, { method: request.method, redirect: "manual", headers: { ...headers, ...(request.body === undefined ? {} : { "Content-Type": "application/json" }) }, body: request.body === undefined ? undefined : JSON.stringify(request.body) });
  const text = await response.text();
  const ms = performance.now() - started;
  const isCsv = response.headers.get("content-type")?.startsWith("text/csv");
  let body: unknown = text;
  if (!isCsv) try { body = JSON.parse(text); } catch { /* Not JSON is judged by its status. */ }
  const rows = isCsv ? readCsv(text) : undefined;
  const listed = rows ? { ids: rows.map(row => row.id ?? ""), conversations: rows.map(row => row.threadId || row.id || "") } : listedIn(body);
  const { reef, timing } = bodyOf({ body });
  const reefMs = timing ? timing.reefMs : reef?.reduce((sum, call) => sum + call.clientMs, 0);
  return {
    answer: { status: response.status, body, ...listed, ...(rows ? { rows, truncated: response.headers.get("x-shoal-truncated") === "true" } : {}) },
    timed: { kind: typeOf(request), ms: round(ms), reefMs: reefMs === undefined ? null : round(Math.min(reefMs, ms)) },
    raw: { status: response.status, type: response.headers.get("content-type"), ms: round(ms), text },
  };
}

const round = (ms: number) => Math.round(ms * 10) / 10;

/** Plays one scenario. What it saved and got lives here and ends with it. */
class Play {
  readonly problems: Problem[] = [];
  readonly requests: Timed[] = [];
  /** Everything that was sent and received. Only what failed or was flagged is stored. */
  readonly exchanges: Exchange[] = [];
  private readonly saved = new Map<string, string>();
  private readonly answers = new Map<string, Answer>();
  /** What this scenario has written where everybody can read it. It may come back to others. */
  private readonly posted: string[] = [];

  constructor(private readonly scenario: Scenario) {}

  /** Puts saved values in the place of their names. */
  private filled<T>(value: T): T {
    if (typeof value === "string") {
      return value.replace(/\$[a-z]+\d*(?:\.text)?/gi, name => {
        const known = this.saved.get(name);
        if (known === undefined) throw new Error(`${name} is missing, because an earlier step failed.`);
        return known;
      }) as T;
    }
    if (Array.isArray(value)) return value.map(item => this.filled(item as unknown)) as T;
    return value && typeof value === "object" ? Object.fromEntries(Object.entries(value).map(([key, inner]) => [key, this.filled(inner as unknown)])) as T : value;
  }

  private note(step: string, texts: string[], more: Partial<Problem> = {}) { this.problems.push(...texts.map(text => ({ step, text, ...more }))); }

  /** Every response of every scenario is looked through for what the person may not know. */
  private inspect(name: string, as: Step["as"], request: Request, { body }: Answer, stated: Stated = {}) {
    const person = as === "forged" ? null : as;
    this.note(name, privateText.leaks(body, person, [JSON.stringify(request), ...this.posted].join("\n"), stated), { leak: true });
    if (!administrators.has(person ?? "")) this.note(name, rowsRead(body), { leak: true });
  }

  private exchange(step: string, as: Step["as"], request: Request, more: Pick<Exchange, "comparedWith" | "race"> = {}): Exchange {
    const exchange: Exchange = { step, as, request, responses: [], ...more };
    this.exchanges.push(exchange);
    return exchange;
  }
  private async send(exchange: Exchange, request = exchange.request): Promise<{ answer: Answer; timed: Timed }> {
    try {
      const { raw, ...rest } = await send(exchange.as, request);
      exchange.responses.push(raw);
      return rest;
    } catch (error) {
      exchange.error = String(error);
      throw error;
    }
  }

  /** Sends a step and reads the pages behind it. */
  private async fetch(step: Step, race?: string): Promise<Answer> {
    const request = this.filled(step.request);
    const exchange = this.exchange(step.name, step.as, request, { ...(step.expect.sameAs ? { comparedWith: step.expect.sameAs.step } : {}), ...(race ? { race } : {}) });
    let { answer, timed } = await this.send(exchange);
    const place = /^\/api\/channels\/([^/]+)\/messages$/.exec(request.path)?.[1];
    if (request.method === "POST" && place && !closed.has(place) && answer.status === 200) this.posted.push((request.body as { text: string }).text);
    const joined = answer;
    const seen = new Set<string>();
    for (let page = 1; ; page++) {
      this.requests.push({ ...timed, ...(step.budgetMs ? { budgetMs: step.budgetMs } : {}) });
      this.inspect(step.name, step.as, request, answer, statedBy(step.expect, request));
      if (step.budgetMs && timed.ms > step.budgetMs) this.note(step.name, [`${Math.round(timed.ms)} ms instead of at most ${step.budgetMs}`], { late: true });
      const cursor = (answer.body as Partial<SearchResponse> | null)?.nextCursor;
      if (!step.pages || !cursor || page >= step.pages || seen.has(cursor)) break;
      seen.add(cursor);
      ({ answer, timed } = await this.send(exchange, { ...request, body: { ...request.body as object, cursor, facets: false } }));
      if (answer.status !== 200) { this.note(step.name, [`Page ${page + 1} has status ${answer.status}`]); break; }
      joined.ids.push(...answer.ids);
      joined.conversations.push(...answer.conversations);
    }
    return joined;
  }

  private keep(step: Step, answer: Answer) {
    this.answers.set(step.name, answer);
    if (!step.save || answer.status !== 200) return;
    const { message, nextCursor } = answer.body as { message?: { id: string }; nextCursor?: string };
    const value = message?.id ?? nextCursor;
    if (value) this.saved.set(step.save, value);
  }

  async step(step: Step): Promise<void> {
    try {
      const answer = await this.fetch(step);
      this.keep(step, answer);
      this.note(step.name, stepProblems(answer, this.filled(step.expect), { earlier: name => this.answers.get(name), question: (step.request.body as { question?: string } | undefined)?.question, typed: JSON.stringify(this.filled(step.request)), counted: asksForCounts(step.request) }));
    } catch (error) {
      this.note(step.name, [error instanceof Error ? error.message : String(error)]);
    }
  }

  private async race({ name, race, statuses }: Race): Promise<void> {
    const answers = await Promise.all(race.map(step => this.fetch(step, name)));
    const found = answers.map(({ status }) => status).sort();
    if (found.join() !== [...statuses].sort().join()) this.note(name, [`Status ${found.join(", ")} instead of ${[...statuses].sort().join(", ")}`]);
    const textOf = (step: Step) => (step.request.body as { text: string }).text;
    const winner = answers.findIndex(({ status }) => status === 200);
    if (winner >= 0) this.saved.set("$winner.text", textOf(race[winner]!));
    race.filter((_, index) => index !== winner).forEach((step, index) => this.saved.set(`$loser${index + 1}.text`, textOf(step)));
  }

  private async act(action: Action): Promise<void> {
    if ("race" in action) await this.race(action).catch(error => this.note(action.name, [String(error)]));
    else if ("together" in action) await Promise.all(action.together.map(async ({ steps }) => { for (const step of steps) await this.step(step); }));
    else await this.step(action);
  }

  async actions({ actions, cleanup }: ActionScenario): Promise<void> {
    for (const action of actions) await this.act(action);
    // Tidying up is neither judged nor timed. What is gone already answers 404.
    for (const step of cleanup) try { await send(step.as, this.filled(step.request)); } catch { /* It was never written. */ }
  }

  async looks({ looks, asker }: FindScenario): Promise<(number | null)[]> {
    const places: (number | null)[] = [];
    const known: Record<string, string | undefined> = {};
    for (const [index, look] of looks.entries()) {
      const name = `search ${index + 1}`;
      const text = typedText(look, known);
      if (text === null) { this.note(name, [cannotBeTyped]); places.push(...look.find === "nothing" ? [] : look.find.map(() => null)); continue; }
      // As the page sends it: hybrid, best first, twenty results, with the counts beside them.
      const request = searching(text, { open: true, scope: look.scope, mode: "hybrid", facets: true });
      try {
        const { answer, timed } = await this.send(this.exchange(name, asker.id, request));
        this.requests.push(timed);
        this.inspect(name, asker.id, request, answer, statedBy(look.find === "nothing" ? { none: true } : { first: look.find }, request));
        const problems = lookProblems(answer, look, text);
        this.note(name, problems);
        if (look.find !== "nothing") places.push(...look.find.map(id => (answer.ids.indexOf(id) + 1) || null));
        if (!problems.length) Object.assign(known, takenFrom(look, answer.body as SearchResponse, people));
      } catch (error) { this.note(name, [String(error)]); }
    }
    return places;
  }

  async agent({ question, answer: wanted, asker }: FindScenario): Promise<Played["agent"]> {
    const request: Request = { method: "POST", path: "/api/agent", body: { question } };
    try {
      const { answer, timed } = await this.send(this.exchange("agent", asker.id, request));
      this.requests.push(timed);
      this.inspect("agent", asker.id, request, answer, { dates: JSON.stringify(wanted), request });
      const problems = agentProblems(answer, wanted, question);
      const { answer: said = "", citations = [] } = answer.body as Partial<AgentAnswer>;
      return { pass: !problems.length, problems, answer: said, cited: citations.map(({ id }) => id) };
    } catch (error) { return { pass: false, problems: [String(error)], answer: "", cited: [] }; }
  }

  async whole(): Promise<Played> {
    const started = performance.now();
    const { id, kind, title, asker, missingFeature } = this.scenario;
    let places: Played["places"];
    let agent: Played["agent"];
    let pass: boolean;
    if (this.scenario.form === "find") {
      places = await this.looks(this.scenario);
      // The verdict is settled before the agent is asked. Something private in its answer still fails the scenario.
      pass = !this.problems.length;
      if (!options["no-agent"]) agent = await this.agent(this.scenario);
      pass &&= !this.problems.some(({ leak }) => leak);
    } else {
      await this.actions(this.scenario);
      pass = !this.problems.length;
    }
    raw.keep(id, [...this.problems, ...(agent?.problems ?? []).map(text => ({ step: "agent", text }))], this.exchanges);
    return { id, kind, title, asker: asker.name, ...(missingFeature ? { missingFeature } : {}), pass, problems: this.problems, ...(places ? { places } : {}), ...(agent ? { agent } : {}), requests: this.requests, ms: round(performance.now() - started) };
  }
}

// --- What is running, and whether it holds the right data ---

const administrator = "p1";
const me = (await send(administrator, { method: "GET", path: "/api/me" })).answer.body as Session;
const { people } = me;
const administrators = new Set([administrator]);
if (!me.isAdministrator) throw new Error(`The first person of the corpus has to be the administrator. Was the company generated with seed ${facts.seed}?`);
if (me.mode === "live" && !options["allow-models"]) throw new Error("This Shoal asks paid or remote chat models. Set SHOAL_MODE=demo, or pass --allow-models.");
for (const { id, sha256: wanted } of facts.sentinels) {
  const { status, body } = (await send(administrator, { method: "GET", path: `/api/messages/${id}` })).answer;
  if (status !== 200 || sha256((body as { message: { text: string } }).message.text) !== wanted) throw new Error(`Message ${id} is not the one of the corpus. Generate the company with --seed ${facts.seed} --scale ${facts.scale} and index it.`);
}
const status = (await send(administrator, { method: "GET", path: "/api/index/status" })).answer.body as IndexStatus;
const unreadable = facts.hidden.filter(({ memberIds }) => !memberIds.includes(administrator)).flatMap(({ ids }) => ids.filter(id => id.startsWith("m"))).length;
for (const open of [true, undefined]) {
  const { total } = (await send(administrator, searching("", { sort: "newest", facets: true, open }))).answer.body as SearchResponse;
  if (total !== facts.messages - unreadable) throw new Error(`The index holds ${total} messages that the administrator can read instead of ${facts.messages - unreadable}. Start from a fresh company and a fresh index.`);
}

// Tidied up scenarios leave the same counts behind, but decisions keep their revisions. The record of changes is empty only in a fresh company.
const audit = (await send(administrator, { method: "GET", path: "/api/audit" })).answer.body as Record<string, unknown>;
if (options.measure && Object.values(audit).some(value => Array.isArray(value) && value.length)) throw new Error("Something was removed, moved or archived in this company already. Start from a fresh company and a fresh index.");

const wantedKinds = options.kinds?.split(",").map(number => kinds[Number(number) - 1]);
const chosen = set.scenarios.filter(({ kind }) => !wantedKinds || wantedKinds.includes(kind));
/** Concurrency comes before the writes, and what cannot be undone comes last. */
const turn = (scenario: Scenario) => scenario.form === "actions" && scenario.destructive ? 99 : scenario.kind === "write path" ? 50 : kinds.indexOf(scenario.kind);
const ordered = chosen.map((scenario, index) => ({ scenario, index })).sort((a, b) => turn(a.scenario) - turn(b.scenario) || a.index - b.index).map(({ scenario }) => scenario);

// Everybody signs in before the clock starts.
const askers = new Set<string>();
const note = (value: unknown): void => { if (Array.isArray(value)) value.forEach(note); else if (value && typeof value === "object") for (const [key, inner] of Object.entries(value)) { if (key === "as" && typeof inner === "string" && inner !== "forged") askers.add(inner); note(inner); } };
for (const scenario of ordered) { askers.add(scenario.asker.id); note(scenario); }
for (const id of askers) await sessionOf(id);

mkdirSync(out, { recursive: true });
const raw = new RawFile(path.join(out, "results", "raw", `${label}.jsonl`));
const started = new Date().toISOString();
const run = options.measure ? nextRun(home) : null;
const playing = { set: setSha, label, kinds: options.kinds ?? "all", agent: !options["no-agent"] };
// Written before the first scenario, so that a run that was stopped is known too.
if (run) remember({ event: "started", run, at: started, ...playing }, home);

const played: Played[] = [];
for (const scenario of ordered) {
  const result = await new Play(scenario).whole();
  played.push(result);
  console.log(`${result.pass ? "pass" : "FAIL"} ${result.id} ${result.title}${result.agent ? ` (agent ${result.agent.pass ? "pass" : "FAIL"})` : ""}${result.problems[0] ? `\n     ${result.problems[0].step}: ${result.problems[0].text}` : ""}`);
}

export interface Results {
  set: string; setSha256: string; label: string; /** Number of the run of the measured set. Only the first one is a measurement. */ run: number | null;
  /** What the numbers are worth. Every report, film or table that takes them has to repeat it. */
  standing: string; started: string; finished: string;
  scenarios: number; of: number; mode: Session["mode"]; embedding: string; documentsInReef: number; played: Played[];
  /** The whole requests and responses of failed and flagged steps, in results/raw. Not in git. */
  raw: ReturnType<RawFile["summary"]>;
}
const results: Results = {
  set: set.name, setSha256: setSha, label, run, standing: run ? standingOf(run) : "Smoke run. It only shows that the runner works, and its score means nothing", started, finished: new Date().toISOString(), scenarios: played.length, of: set.scenarios.length,
  mode: me.mode, embedding: status.embedModel, documentsInReef: status.namespaces.reduce((sum, { documents }) => sum + documents, 0), played, raw: raw.summary(),
};
writeFileSync(resultFile, `${JSON.stringify(results, null, 1)}\n`);
writeFileSync(path.join(out, `RESULTS-${label}.md`), report(results));
if (run) remember({ event: "finished", run, at: results.finished, ...playing, played: played.length, headline: headline(played), standing: standingOf(run) }, home);
console.log(`${results.standing}.`);
console.log(`Wrote results-${label}.json and RESULTS-${label}.md, and ${results.raw.steps} whole steps to results/raw/${results.raw.file}`);
