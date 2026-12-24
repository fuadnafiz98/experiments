/**
 * Searches for 60 things by their gist, with queries that share no word with them, and for the known questions with typing errors:
 * npm run eval:paraphrases -- [--label neural]
 * Then it measures how long a search takes when the embedding model has not seen its text before.
 */
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { parseArgs } from "node:util";
import type { ReefCall, SearchHit, SearchRequest, SearchScope } from "../apps/web/lib/contract";
import { openDatabase } from "../apps/web/lib/db";
import { queryWords } from "../apps/web/lib/highlight";
import { embeddingModel, messageNamespace, singleNamespace, textAttribute } from "../apps/web/lib/namespaces";
import { matchesOf, scopedQuery, viewerFor } from "../apps/web/lib/scoped";
import { search } from "../apps/web/lib/search";
import { message } from "../apps/web/lib/store";
import { Random } from "./company/random";
import { loadEnvironment } from "./environment";
import { groundTruth } from "./grading";
import { pickTargets, sharedWords } from "./paraphrase-targets";

export type SearchMode = SearchRequest["mode"];
export interface SearchOutcome { set: "paraphrase" | "typing errors"; scope: SearchScope; id: string; query: string; mode: SearchMode; /** Of the thing or another message of its thread. */ rank: number | null; /** Of the thing itself. */ exactRank: number | null; ms: number; embeddingMs: number; embeddingCalls: number }
export interface SearchTime { scope: SearchScope; mode: SearchMode; ms: number; embeddingMs: number; embeddingCalls: number }
export interface ParaphraseEvaluation { label: string; date: string; embedding: string; outcomes: SearchOutcome[]; times: SearchTime[] }

const viewerId = "p1";
const targetSeed = 7;
const modes: SearchMode[] = ["text", "semantic", "hybrid"];

loadEnvironment();
const { values } = parseArgs({ options: { label: { type: "string", default: "neural" } } });
const db = openDatabase();
const folder = path.resolve(import.meta.dirname, "../eval");
const queries = new Map((JSON.parse(readFileSync(path.join(folder, "paraphrases.json"), "utf8")) as { scope: SearchScope; id: string; query: string }[]).map(item => [withoutPassage(item), item.query]));
const targets = pickTargets(db, viewerId, targetSeed);
const outcomes: SearchOutcome[] = [];
const times: SearchTime[] = [];

for (const target of targets) {
  const query = queries.get(withoutPassage(target));
  if (!query) throw new Error(`eval/paraphrases.json has no query for ${target.id}. It belongs to the small company with the default seed.`);
  const shared = sharedWords(query, target.text);
  if (shared.length) throw new Error(`"${query}" shares ${shared.join(", ")} with ${target.id}`);
  await checkWithReef(target.scope, target.id, target.year, query);
}
console.log(`${targets.length} queries share no word with their target, by Shoal's stems and by Reef's text index`);

for (const target of targets) {
  const thread = target.scope === "messages" ? message(db, target.id)?.threadId : null;
  const id = withoutPassage(target);
  await searchAll("paraphrase", viewerId, target.scope, id, queries.get(withoutPassage(target))!, hit => hit.id === id, hit => !!thread && hit.threadId === thread);
}

const random = new Random(targetSeed);
for (const truth of groundTruth(db).filter(item => !["count", "private fact", "document"].includes(item.category))) {
  const threads = truth.sources.map(source => message(db, source)?.threadId);
  await searchAll("typing errors", truth.viewerId, "messages", truth.id, withTypingErrors(truth.question, random), hit => truth.sources.includes(hit.id), hit => hit.threadId !== null && threads.includes(hit.threadId));
}

const questions = groundTruth(db).filter(item => item.category !== "count").slice(0, 100);
for (const scope of ["messages", "threads", "memory", "documents"] as const) {
  for (const truth of questions) {
    for (const mode of modes) {
      // Punctuation changes the text for the embedding model, so nothing on the way can remember it, but not the words.
      const query = `${truth.question} ${Array.from({ length: 10 }, () => ".!?,;"[Math.floor(Math.random() * 5)]).join("")}`;
      const response = await search(db, viewerFor(db, viewerId), { query, scope, mode, sort: "relevance", limit: 20 }, { facets: false, correct: false });
      times.push({ scope, mode, ms: response.tookMs, ...embeddingOf(response.reef) });
    }
  }
}

const evaluation: ParaphraseEvaluation = { label: values.label, date: new Date().toISOString().slice(0, 10), embedding: embeddingModel(), outcomes, times };
writeFileSync(path.join(folder, `results-paraphrases-${values.label}.json`), `{\n${Object.entries(evaluation).map(([key, value]) => `"${key}": ${Array.isArray(value) ? `[\n${value.map(item => JSON.stringify(item)).join(",\n")}\n]` : JSON.stringify(value)}`).join(",\n")}\n}\n`);
for (const set of ["paraphrase", "typing errors"] as const) {
  for (const mode of modes) {
    const items = outcomes.filter(item => item.set === set && item.mode === mode);
    const at = (field: "exactRank" | "rank") => [1, 5, 10].map(rank => items.filter(item => item[field] && item[field] <= rank).length).join("/");
    console.log(`${set}, ${mode}: hit@1/5/10 ${at("exactRank")} of ${items.length}, with other messages of the thread ${at("rank")}`);
  }
}
db.close();

/** Which passage holds a fact depends on how documents are split. */
function withoutPassage({ scope, id }: { scope: SearchScope; id: string }): string {
  return scope === "documents" ? id.split("-")[0]! : id;
}

async function searchAll(set: SearchOutcome["set"], viewer: string, scope: SearchScope, id: string, query: string, isTarget: (hit: SearchHit) => boolean, isOfThread: (hit: SearchHit) => boolean): Promise<void> {
  for (const mode of modes) {
    const response = await search(db, viewerFor(db, viewer), { query, scope, mode, sort: "relevance", limit: 10 }, { facets: false, correct: true });
    const rankOf = (test: (hit: SearchHit) => boolean) => (response.hits.findIndex(test) + 1) || null;
    outcomes.push({ set, scope, id, query, mode, rank: rankOf(hit => isTarget(hit) || isOfThread(hit)), exactRank: rankOf(isTarget), ms: response.tookMs, ...embeddingOf(response.reef) });
  }
}

/** What Reef spent on embeddings for one search, and in how many of its requests. */
function embeddingOf(calls: ReefCall[]): Pick<SearchTime, "embeddingMs" | "embeddingCalls"> {
  const waits = calls.flatMap(call => call.embeddingMs ?? []);
  return { embeddingMs: waits.reduce((sum, ms) => sum + ms, 0), embeddingCalls: waits.length };
}

/** Reef stems words by its own rules, so its text index must not connect the query with the target either. */
async function checkWithReef(scope: SearchScope, id: string, year: string, query: string): Promise<void> {
  const calls: ReefCall[] = [];
  const namespace = scope === "messages" ? messageNamespace(year) : singleNamespace[scope];
  const found = matchesOf(await scopedQuery(calls, viewerFor(db, viewerId), namespace, [{ rank_by: [textAttribute[scope], "BM25", queryWords(query).join(" ")], limit: 1, filters: ["id", "Eq", id] }]));
  if (found.length) throw new Error(`Reef finds ${id} by a word of "${query}"`);
}

/** Swaps, drops or doubles a letter in the two longest words, never the first letter. */
function withTypingErrors(text: string, random: Random): string {
  const longest = [...new Set(text.match(/\p{L}{5,}/gu) ?? [])].sort((a, b) => b.length - a.length).slice(0, 2);
  return longest.reduce((result, word) => {
    const at = random.int(1, word.length - 3);
    const wrong = random.pick([word.slice(0, at) + word[at + 1] + word[at] + word.slice(at + 2), word.slice(0, at) + word.slice(at + 1), word.slice(0, at + 1) + word.slice(at)]);
    return result.replace(word, wrong);
  }, text);
}
