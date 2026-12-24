/**
 * Does help find what the search itself does not? Somebody types each description of the evaluation half (evaluate-split.ts) once and looks at
 * the same number of things either way: the first results, or the help and the results below it. Only the described thing itself counts;
 * another message of its thread is reported apart. Vectors only, no chat model: npm run eval:help
 */
import { writeFileSync } from "node:fs";
import path from "node:path";
import { runAgent } from "../apps/web/lib/agent";
import type { SearchHit, SearchRequest, SearchScope } from "../apps/web/lib/contract";
import { database } from "../apps/web/lib/db";
import { embeddingModel } from "../apps/web/lib/namespaces";
import { viewerFor } from "../apps/web/lib/scoped";
import { farness, measuresMeaning, search } from "../apps/web/lib/search";
import { searchHelp } from "../apps/web/lib/search-help";
import * as store from "../apps/web/lib/store";
import { type Level, levelOf } from "./answer-checks";
import { loadEnvironment } from "./environment";
import { type Description, descriptions, limitsProblem, readCalibration, splitDescriptions, splitSeed, unrelatedTexts, viewed } from "./evaluate-split";

const viewerId = "p1";
const looksAt = [5, 10] as const;

loadEnvironment();
if (!measuresMeaning()) throw new Error("The local model only counts words. Set an embedding model first.");
const limitOf = (scope: SearchScope) => -farness({ scope, distance: 0 })!;
const problem = limitsProblem({ messages: limitOf("messages"), memory: limitOf("memory"), documents: limitOf("documents") }, embeddingModel(), readCalibration());
if (problem) throw new Error(`The limits for "close" must come from the calibration half. ${problem}`);

const db = database();
const viewer = viewerFor(db, viewerId);
const { evaluation } = splitDescriptions(descriptions(), unrelatedTexts, splitSeed);

/** A message and the record made from it are the same thing in two scopes. */
function targetOf({ scope, id }: Description): { exact: Set<string>; conversation: Set<string> } {
  if (scope === "documents") return { exact: new Set([id.split("-")[0]!]), conversation: new Set() };
  const source = id.replace(/^r-/, "");
  const thread = scope === "threads" ? id : store.message(db, source)?.threadId;
  const messages = thread ? (db.prepare("SELECT id FROM messages WHERE id = ? OR thread_id = ?").all(thread, thread) as { id: string }[]).flatMap(row => [row.id, `r-${row.id}`]) : [];
  return { exact: new Set(scope === "threads" ? [id] : [source, `r-${source}`]), conversation: new Set(messages) };
}

/** Searches where the described thing is, which favours the search without help. */
async function look(query: string, scope: SearchScope): Promise<{ results: string[]; help: string[]; offered: boolean; searchMs: number; helpMs: number | null }> {
  const request: SearchRequest = { query, scope, mode: "hybrid", sort: "relevance", limit: 20 };
  const plain = await search(db, viewer, request, { facets: true, correct: true });
  const help = plain.fit === "words" ? null : await searchHelp(db, viewer, request, { rewriter: null, rewrite: false });
  const ids = (hits: SearchHit[]) => hits.map(hit => hit.id);
  return { results: ids(plain.hits), help: ids(help?.hits ?? []), offered: Boolean(help?.hits.length), searchMs: plain.tookMs, helpMs: help?.tookMs ?? null };
}

interface Outcome { id: string; scope: SearchScope; query: string; without: Record<number, Level | null>; with: Record<number, Level | null>; agent: Level | null; sure: boolean; searchMs: number; helpMs: number | null }
const outcomes: Outcome[] = [];
for (const item of evaluation.descriptions) {
  const target = targetOf(item);
  const { results, help, searchMs, helpMs } = await look(item.query, item.scope);
  const levels = (shown: string[]) => Object.fromEntries(looksAt.map(count => [count, levelOf(viewed(results, shown, count), target)]));
  const { answer, citations } = await runAgent(db, { question: item.query, viewerId }, { mode: "demo" });
  outcomes.push({ id: item.id, scope: item.scope, query: item.query, without: levels([]), with: levels(help), agent: levelOf(citations.map(({ id }) => id), target), sure: !answer.startsWith("I found nothing close"), searchMs, helpMs });
}
let offeredForNothing = 0;
for (const text of evaluation.unrelated) if ((await look(text, "messages")).offered) offeredForNothing++;

const { limits } = readCalibration()!;
writeFileSync(path.resolve(import.meta.dirname, "../eval/results-help.json"), `{\n"seed": ${splitSeed}, "embedding": ${JSON.stringify(embeddingModel())}, "limits": ${JSON.stringify(limits)}, "unrelated": ${evaluation.unrelated.length}, "offeredForNothing": ${offeredForNothing},\n"outcomes": [\n${outcomes.map(item => JSON.stringify(item)).join(",\n")}\n]\n}\n`);

const count = (test: (item: Outcome) => boolean) => outcomes.filter(test).length;
console.log(`${outcomes.length} descriptions that did not set the limits, split with seed ${splitSeed}.`);
for (const items of looksAt) {
  const say = (field: "without" | "with") => `${count(item => item[field][items] === "exact")}, with other messages of the thread ${count(item => item[field][items] !== null)}`;
  console.log(`Looking at ${items} things: the described thing is there without help for ${say("without")}; with help for ${say("with")}. Help brought it for ${count(item => item.with[items] === "exact" && item.without[items] !== "exact")} and pushed it out for ${count(item => item.with[items] !== "exact" && item.without[items] === "exact")}.`);
}
console.log(`The scripted agent cites the thing itself for ${count(item => item.agent === "exact")}, for ${count(item => item.agent === "exact" && item.sure)} without a reservation.`);
console.log(`Help offered something for ${offeredForNothing} of ${evaluation.unrelated.length} texts about nothing.`);
db.close();
