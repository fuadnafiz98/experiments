/** Workspace search over the Reef namespaces. */
import { APIError } from "@turbopuffer/turbopuffer";
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import type { DatabaseSync } from "node:sqlite";
import type { Degraded, Facet, Fit, MemoryRecord, ReefCall, SearchHit, SearchRequest, SearchResponse, SearchScope } from "./contract";
import { memoryKinds } from "./extract";
import { closestWords, queryWords, snippet, stem, wordShare } from "./highlight";
import { embeddingModel, localEmbeddingModel, messageNamespace, singleNamespace, textAttribute, timeAttribute } from "./namespaces";
import { fuse, mergeByScore, type Ranked } from "./rank";
import { type Match, matchesOf, type Query, scopedQuery, scopedTextQuery, type Viewer, within } from "./scoped";
import { readingWithVectors } from "./providers";
import * as store from "./store";

/** The most rows Reef returns. The ids of all matches are loaded, because Reef cannot count and rank in one request. */
const textMatches = 10_000;
/** The highest offset the API accepts, plus a page. */
const mostNeighbours = 900;
const semanticMatches = 100;
/** Reef's local embedding is a word count without stemming or word weights, so it only gets a small say next to BM25. */
const usesLocalEmbeddings = () => embeddingModel() === localEmbeddingModel;
const lexicalNeighbours = 300;
const localNeighbourWeight = 0.3;
/**
 * Next to a neural model, a text match counts as much as it covers the query: (words found / words asked) to this power.
 * Someone who describes a thing in other words shares only the filler ("older", "phones") with a hundred messages, and
 * those would push the right one down. Someone who types the exact words still gets the messages that contain them all.
 */
const coveragePower = 3;
/** Text matches whose words are compared with the query, best first. The rest counts as if one word was found. */
const comparedMatches = 300;
/** When sorting by time, matches of several words need at least this share of the best score. A single word is in every match. */
const timeSortCutoff = 0.5;

const authorAttribute: Record<SearchScope, string> = { messages: "author_id", threads: "author_id", memory: "owner_id", documents: "author_id" };
const kindAttribute: Record<SearchScope, string | null> = { messages: "kind", threads: "status", memory: "kind", documents: null };

/** The API's filters plus the status of memory records. */
export type SearchFilters = Pick<SearchRequest, "channelIds" | "authorIds" | "from" | "to" | "kinds"> & { statuses?: MemoryRecord["status"][] };
type FilteredRequest = SearchRequest & SearchFilters & { /** Match words when meaning cannot be compared, instead of failing. */ wordsInstead?: boolean };

const isDateOnly = (value: string) => /^\d{4}-\d{2}-\d{2}$/.test(value);

/** `to` is exclusive, except that a plain date includes the whole day. */
function endOf(to: string): string {
  const end = new Date(to);
  if (isDateOnly(to)) end.setUTCDate(end.getUTCDate() + 1);
  return end.toISOString();
}

/** Conditions besides the channel, which belongs to the viewer. Bounds that every message of a year meets are left out, because each condition slows Reef down. */
function filtersFor(scope: SearchScope, namespace: string, { authorIds, from, to, kinds, statuses }: SearchFilters): Filter[] {
  const filters: Filter[] = [];
  const time = timeAttribute[scope];
  const year = scope === "messages" ? Number(namespace.slice(-4)) : null;
  const start = from && new Date(from).toISOString();
  const end = to && endOf(to);
  if (authorIds?.length) filters.push([authorAttribute[scope], "In", authorIds]);
  if (start && !(year && start <= `${year}-01-01T00:00:00.000Z`)) filters.push([time, "Gte", start]);
  if (end && !(year && end >= `${year + 1}-01-01T00:00:00.000Z`)) filters.push([time, "Lt", end]);
  const kind = kindAttribute[scope];
  if (kinds?.length && kind) filters.push([kind, "In", kinds]);
  if (statuses?.length && scope === "memory") filters.push(["status", "In", statuses]);
  return filters;
}

/** Checks a row against one of the conditions that `filtersFor` makes. */
function meets(row: Match["row"], filter: Filter): boolean {
  const [field, operator, value] = filter as [string, "In" | "Gte" | "Lt", string | string[]];
  if (operator === "In") return value.includes(String(row[field]));
  const distance = Date.parse(String(row[field])) - Date.parse(value as string);
  return operator === "Gte" ? distance >= 0 : distance < 0;
}

const allOf = (filters: Filter[]): Filter | undefined => filters.length > 1 ? ["And", filters] : filters[0];

/** Messages are split by year, so a date range can skip whole namespaces. */
function namespacesFor(db: DatabaseSync, scope: SearchScope, { from, to }: SearchFilters): string[] {
  if (scope !== "messages") return [singleNamespace[scope]];
  const range = db.prepare("SELECT MIN(ts) AS first, MAX(ts) AS last FROM messages").get() as { first: string | null; last: string | null };
  if (!range.first || !range.last) return [];
  const first = Math.max(Number(range.first.slice(0, 4)), from ? new Date(from).getUTCFullYear() : 0);
  const last = Math.min(Number(range.last.slice(0, 4)), to ? new Date(Date.parse(endOf(to)) - 1).getUTCFullYear() : Infinity);
  return Array.from({ length: Math.max(0, last - first + 1) }, (_, i) => messageNamespace(String(first + i)));
}

/**
 * Runs work for every namespace. Reef is one Python process, and scans that run side by side take several times longer
 * than one after the other, so the default is one at a time. Raise SHOAL_FAN_OUT for an engine that runs in parallel.
 */
async function fanOut<T>(namespaces: string[], work: (namespace: string) => Promise<T>): Promise<T[]> {
  const width = Math.max(1, Number(process.env.SHOAL_FAN_OUT) || 1);
  const results: T[] = [];
  for (let i = 0; i < namespaces.length; i += width) results.push(...await Promise.all(namespaces.slice(i, i + width).map(work)));
  return results;
}

/** `rows` are the matches to count and to sort by time. `capped` means that there may be more. */
interface Matches { ranked: Ranked[]; rows: Match[]; capped: boolean; /** Vector distances of a neural model by row id. */ distances: Map<string, number>; /** Why only words were matched. */ degraded: Degraded | null }

type Method = "BM25" | "ANN";

/** Why Reef could not compare meaning, or null for any other error. A 429 is either the provider's or Reef's own, and only the text tells. */
function reasonOf(error: unknown): Degraded | null {
  if (!(error instanceof APIError)) return null;
  if (error.status === 502) return { reason: "embedding_failed" };
  return error.status === 429 ? { reason: /model provider/i.test(error.message) ? "embedding_busy" : "index_busy" } : null;
}

/** The ranked ids of one namespace for each requested method. */
async function rankNamespace(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespace: string, request: FilteredRequest, text: string, provider: { degraded: Degraded | null }): Promise<Record<Method, Match[]>> {
  const attribute = textAttribute[scope];
  const filters = filtersFor(scope, namespace, request);
  // Next to a text ranking the number of neighbours stays the same on every page. Otherwise later pages would rank differently.
  const wanted = request.mode === "semantic" ? Math.min(Math.max(semanticMatches, (request.offset ?? 0) + (request.limit ?? 20)), mostNeighbours) : semanticMatches;
  // Question words match thousands of messages. They blur the ranking and make Reef read the whole namespace.
  const words = queryWords(text);
  const bm25: Query = { rank_by: [attribute, "BM25", words.join(" ") || text], limit: textMatches, filters: allOf(filters), include_attributes: false };
  const matchWords = () => scopedTextQuery(calls, viewer, namespace, bm25, words.length, row => filters.every(filter => meets(row, filter)));
  const ann = (extra: Filter[]): Query => ({ rank_by: [attribute, "ANN", ["Embed", text]], limit: wanted, filters: allOf([...filters, ...extra]), include_attributes: false });

  if (request.mode === "text") return { BM25: await matchWords(), ANN: [] };
  if (usesLocalEmbeddings()) {
    // Reef's local embedding counts words, so rows without a shared word all tie at the largest distance and Reef then
    // reads the whole namespace. Ranking only the text matches gives the same neighbours without those ties.
    const matches = await matchWords();
    if (!matches.length) return { BM25: [], ANN: [] };
    const near = await scopedQuery(calls, viewer, namespace, [ann([onlyIds(matches.slice(0, lexicalNeighbours).map(match => match.id))])]);
    return { BM25: request.mode === "hybrid" ? matches : [], ANN: matchesOf(near) };
  }
  const matches = request.mode === "hybrid" ? await matchWords() : [];
  const withVectors = readingWithVectors(viewer);
  if (!withVectors.channelIds.length) provider.degraded = { reason: "private_channels" };
  // After a failure nobody waits for the provider again in every other year.
  if (provider.degraded) return { BM25: matches, ANN: [] };
  try {
    return { BM25: matches, ANN: matchesOf(await scopedQuery(calls, withVectors, namespace, [ann([])])) };
  } catch (error) {
    // Matching words needs no provider.
    const reason = reasonOf(error);
    if (!reason || (request.mode === "semantic" && !request.wordsInstead)) throw error;
    provider.degraded = reason;
    return { BM25: matches, ANN: [] };
  }
}

/** Ranks every namespace, then fuses both methods. Scores of one method are comparable across years. */
async function findMatches(calls: ReefCall[], db: DatabaseSync, viewer: Viewer, scope: SearchScope, namespaces: string[], request: FilteredRequest, text: string): Promise<Matches> {
  const provider: { degraded: Degraded | null } = { degraded: null };
  const rankings = await fanOut(namespaces, namespace => rankNamespace(calls, viewer, scope, namespace, request, text, provider));
  if (provider.degraded && request.mode === "semantic" && request.wordsInstead) {
    return { ...await findMatches(calls, db, viewer, scope, namespaces, { ...request, mode: "text" }, text), degraded: provider.degraded };
  }
  const severalWords = queryWords(text).length > 1;
  const best = Math.max(0, ...rankings.map(ranking => ranking.BM25[0]?.score ?? 0));
  const matching = ({ BM25, ANN }: Record<Method, Match[]>): Match[] => {
    if (request.sort === "relevance") return [...new Map([...BM25, ...ANN].map(item => [item.id, item])).values()];
    // Neighbours have no natural cutoff. When sorting by time next to a text ranking they would only add noise.
    return request.mode === "semantic" ? ANN : severalWords ? BM25.filter(item => item.score >= best * timeSortCutoff) : BM25;
  };
  // A neural model always returns its nearest rows, related or not, so counting them would not count matches.
  const includesNeighbours = request.mode === "semantic" || (request.mode === "hybrid" && request.sort === "relevance" && !usesLocalEmbeddings());
  const textRanking = mergeByScore(rankings.map(ranking => ranking.BM25), "highest");
  const neighbours = mergeByScore(rankings.map(ranking => ranking.ANN), "lowest");
  return {
    ranked: fuse([textRanking, neighbours], usesLocalEmbeddings() || !neighbours.length ? [1, localNeighbourWeight] : [coverageOf(db, scope, textRanking, text), 1]),
    rows: rankings.flatMap(matching),
    distances: new Map(usesLocalEmbeddings() ? [] : neighbours.map(({ id, score }) => [id, score])),
    degraded: provider.degraded,
    capped: includesNeighbours || rankings.some(ranking => ranking.BM25.length >= textMatches),
  };
}

/** What each text match counts next to neighbours of a neural model. */
function coverageOf(db: DatabaseSync, scope: SearchScope, matches: Ranked[], query: string): (id: string) => number {
  const texts = store.indexedTexts(db, scope, matches.slice(0, comparedMatches).map(match => match.id));
  const oneWord = 1 / Math.max(1, queryWords(query).length);
  return id => Math.max(oneWord, texts.has(id) ? wordShare(query, texts.get(id)!) : 0) ** coveragePower;
}

const onlyIds = (ids: string[]): Filter => ["id", "In", ids];

/** Ids by time: of the matches, or of every row that meets the filters. */
async function orderByTime(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespaces: string[], request: FilteredRequest, matches: Matches | null): Promise<string[]> {
  const time = timeAttribute[scope];
  const direction = request.sort === "oldest" ? "asc" : "desc";
  const byTime = (lists: Match[][]) => mergeByScore(lists.map(list => list.map(({ id, row }) => ({ id, score: Date.parse(String(row[time])) }))), direction === "asc" ? "lowest" : "highest").map(item => item.id);
  if (matches) return byTime([matches.rows]);
  const end = (request.offset ?? 0) + (request.limit ?? 20);
  return byTime(await fanOut(namespaces, async namespace => matchesOf(await scopedQuery(calls, viewer, namespace, [{
    rank_by: [time, direction], limit: end, filters: allOf(filtersFor(scope, namespace, request)), include_attributes: false,
  }]))));
}

type FacetField = Facet["field"];
type Group = Record<string, unknown> & { count: number };

/** Matches as groups of one. Several passages of a document count once. */
function groupsOf(scope: SearchScope, { rows }: Matches): Group[] {
  const found = scope === "documents" ? new Map(rows.map(item => [item.row.document_id, item])).values() : rows;
  return [...found].map(({ row }) => ({ ...row, count: 1 }));
}

/**
 * Counts the rows that meet the filters per combination of attributes, one aggregation query per grouping, in every namespace.
 * The channel is part of every grouping, because a count can only be checked against the permissions when it says where it is from.
 */
async function countGroups(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespaces: string[], request: SearchFilters, groupings: string[][]): Promise<Group[]> {
  const aggregate: Query["aggregate_by"] = { count: scope === "documents" ? ["CountDistinct", "document_id"] : ["Count"] };
  const groups = await fanOut(namespaces, async namespace => {
    const filters = allOf(filtersFor(scope, namespace, request));
    const results = await scopedQuery(calls, viewer, namespace, groupings.map(group => ({ aggregate_by: aggregate, group_by: [...new Set(["channel_id", ...group])], limit: 10_000, filters })));
    // Each grouping counts all rows, so only the first may count them by channel.
    return results.flatMap((result, index) => ((result.aggregation_groups ?? []) as Group[]).map(({ channel_id, ...group }): Group => index ? group as Group : { ...group, channel_id } as Group));
  });
  return groups.flat();
}

function sumBy(groups: Group[], attribute: string, valueOf: (raw: string) => string = raw => raw): Map<string, number> {
  const counts = new Map<string, number>();
  for (const group of groups) {
    const raw = group[attribute];
    if (typeof raw === "string") counts.set(valueOf(raw), (counts.get(valueOf(raw)) ?? 0) + group.count);
  }
  return counts;
}

const kinds = new Set<string>(["message", ...memoryKinds, "open", "resolved"]);

/** The names of values. Undefined for values that the app does not know, which are not shown. */
function labelsOf(db: DatabaseSync): Record<CountGroup, (value: string) => string | undefined> {
  const channels = store.channelNames(db);
  const people = new Map(store.people(db).map(person => [person.id, person.name]));
  return {
    channel: value => channels.get(value), author: value => people.get(value), kind: value => kinds.has(value) ? value : undefined,
    month: value => /^\d{4}-\d{2}$/.test(value) ? value : undefined, year: value => /^\d{4}$/.test(value) ? value : undefined,
  };
}

const chosenFields = { channel: "channelIds", author: "authorIds", kind: "kinds" } as const;

/**
 * Counts by channel, author, year and kind, and the number of matches. The counts of a field ignore the choice made in that
 * field, so that another value can be added to it. Reef has no such option, so every chosen field is searched once more.
 */
async function countFacets(calls: ReefCall[], db: DatabaseSync, viewer: Viewer, scope: SearchScope, namespaces: string[], request: FilteredRequest, matches: Matches | null): Promise<{ facets: Facet[]; total: number }> {
  const facets = await facetsOf(calls, db, within(viewer, request.channelIds), scope, namespaces, request, matches);
  const total = facets[0].values.reduce((sum, value) => sum + value.count, 0);
  for (const facet of facets) {
    const chosen = facet.field === "year" ? undefined : chosenFields[facet.field];
    if (!chosen || !request[chosen]?.length) continue;
    const others: FilteredRequest = { ...request, [chosen]: undefined };
    const readable = within(viewer, others.channelIds);
    const query = request.query.trim();
    const found = query ? await findMatches(calls, db, readable, scope, namespaces, { ...others, mode: others.mode === "hybrid" ? "text" : others.mode }, query) : null;
    facet.values = (await facetsOf(calls, db, readable, scope, namespaces, others, found, facet.field))[0].values;
  }
  return { facets, total };
}

async function facetsOf(calls: ReefCall[], db: DatabaseSync, viewer: Viewer, scope: SearchScope, namespaces: string[], request: SearchFilters, matches: Matches | null, only?: FacetField): Promise<Facet[]> {
  const kind = kindAttribute[scope];
  const all: [FacetField, string][] = [["channel", "channel_id"], ["author", authorAttribute[scope]], ["year", "month"], ...(kind ? [["kind", kind] as [FacetField, string]] : [])];
  const attributes = all.filter(([field]) => !only || field === only);
  const [first, author, month, ...rest] = attributes.map(([, attribute]) => attribute);
  // Every grouping reads all rows, so fields share one. All four together could exceed the 10,000 groups Reef returns.
  const groups = matches ? groupsOf(scope, matches) : await countGroups(calls, viewer, scope, namespaces, request, only ? [[first]] : [[author], [month, ...rest]]);
  const labels = labelsOf(db);
  return attributes.map(([field, attribute]) => {
    const counts = sumBy(groups, attribute, field === "year" ? month => month.slice(0, 4) : undefined);
    const values = [...counts].flatMap(([value, count]) => { const label = labels[field](value); return label === undefined ? [] : [{ value, label, count }]; });
    return { field, values: values.sort((a, b) => field === "year" ? b.value.localeCompare(a.value) : b.count - a.count || a.label.localeCompare(b.label)) };
  });
}

/** A snippet runs on one line, where headings would read as part of the next sentence. The title is shown above it. */
const withoutHeadings = (passage: string) => passage.replace(/^#+ .*\n*/gm, "");

const replacedOnly = (record: MemoryRecord | undefined): Pick<SearchHit, "replaced"> => record?.status === "superseded" ? { replaced: true } : {};

/** Loads the rows behind the ids from the app database and turns them into hits, in order. */
function toHits(db: DatabaseSync, viewer: Viewer, scope: SearchScope, ranked: Ranked[], distances: Map<string, number>, query: string, offset: number, limit: number): SearchHit[] {
  const readable = new Set(viewer.channelIds);
  const names = store.channelNames(db);
  const people = new Map(store.people(db).map(person => [person.id, person.name]));
  const hits: SearchHit[] = [];
  const add = (hit: SearchHit) => { if (readable.has(hit.channelId)) hits.push(hit); };

  if (scope === "documents") {
    // Several chunks of a document can match, the best one represents it.
    const seen = new Set<string>();
    for (const { id, score } of ranked) {
      const [documentId, chunk] = id.split("-");
      if (seen.has(documentId)) continue;
      seen.add(documentId);
      if (seen.size <= offset) continue;
      const found = store.documentChunk(db, documentId, Number(chunk));
      if (found) add({ scope, id: documentId, passage: Number(chunk), score, distance: distances.get(id) ?? null, title: found.document.title, snippet: snippet(withoutHeadings(found.text), query), channelId: found.document.channelId, authorId: found.document.authorId, ts: found.document.ts, threadId: null, kind: null });
      if (seen.size === offset + limit) break;
    }
    return hits;
  }

  const page = ranked.slice(offset, offset + limit);
  const ids = page.map(item => item.id);
  if (scope === "messages") {
    const messages = store.messagesByIds(db, ids);
    const records = store.memoryByIds(db, ids.map(id => `r-${id}`));
    for (const { id, score } of page) {
      const m = messages.get(id);
      if (m) add({ scope, id, score, distance: distances.get(id) ?? null, title: `${people.get(m.authorId)} in ${names.get(m.channelId)}`, snippet: snippet(m.text, query), channelId: m.channelId, authorId: m.authorId, ts: m.ts, threadId: m.threadId, kind: m.kind, ...replacedOnly(records.get(`r-${id}`)) });
    }
  } else if (scope === "threads") {
    const roots = store.messagesByIds(db, ids);
    const threads = store.threadsByIds(db, ids);
    for (const { id, score } of page) {
      const thread = threads.get(id);
      const root = roots.get(id);
      if (thread && root) add({ scope, id, score, distance: distances.get(id) ?? null, title: root.text.length > 90 ? `${root.text.slice(0, 89)}…` : root.text, snippet: snippet(thread.summary, query), channelId: thread.channelId, authorId: root.authorId, ts: thread.lastTs, threadId: id, kind: thread.status });
    }
  } else {
    const records = store.memoryByIds(db, ids);
    for (const { id, score } of page) {
      const r = records.get(id);
      if (r) add({ scope, id, score, distance: distances.get(id) ?? null, title: r.topic, snippet: snippet(r.statement, query), channelId: r.channelId, authorId: r.ownerId, ts: r.ts, threadId: r.threadId, kind: r.kind, ...replacedOnly(r) });
    }
  }
  return hits;
}

/** Reef allows one wrong letter from six letters on. Shorter words must occur as they are. */
const oneWrongLetter = { case_sensitive: false, max_edit_distance: [{ min_query_chars: 4, distance: 0 }, { min_query_chars: 6, distance: 1 }] };

/**
 * The query with words that people really used: "calibraton" becomes "calibration" and "barome" becomes "barometer".
 * The Fuzzy filter reads every row, so this only runs when nothing was found, and learns the words from the newest year only.
 */
async function correctSpelling(calls: ReefCall[], db: DatabaseSync, viewer: Viewer, scope: SearchScope, namespaces: string[], request: FilteredRequest, text: string): Promise<string | null> {
  const attribute = textAttribute[scope];
  const words = queryWords(text).slice(0, 6);
  const alike = words.filter(word => word.length >= 4).map((word): Filter => [attribute, "Fuzzy", word, oneWrongLetter]);
  const namespace = namespaces.at(-1);
  if (!alike.length || !namespace) return null;
  const found = matchesOf(await scopedQuery(calls, viewer, namespace, [{
    rank_by: [timeAttribute[scope], "desc"], limit: 200, filters: allOf([...filtersFor(scope, namespace, request), alike.length > 1 ? ["Or", alike] : alike[0]]), include_attributes: false,
  }]));
  // The words come from the app's own texts of rows that passed the permission check, never from the text in the index.
  const corrected = closestWords(words, [...store.indexedTexts(db, scope, found.map(({ id }) => id)).values()]).join(" ");
  return corrected === words.join(" ") ? null : corrected;
}

/**
 * The same text with misspelled words put right, or null. Memory and documents hold the company's vocabulary and are small, so
 * the Fuzzy filter costs little there. Short words are left alone, because one letter makes another word of them.
 */
export async function respelled(calls: ReefCall[], viewer: Viewer, text: string): Promise<string | null> {
  const words = queryWords(text).filter(word => word.length >= 6).slice(0, 8);
  if (!words.length) return null;
  const texts: string[] = [];
  for (const scope of ["memory", "documents"] as const) {
    const attribute = textAttribute[scope];
    const results = await scopedQuery(calls, viewer, singleNamespace[scope], words.map(word => ({
      rank_by: [timeAttribute[scope], "desc"], limit: 20, filters: [attribute, "Fuzzy", word, oneWrongLetter], include_attributes: false,
    })));
    texts.push(...store.indexedTexts(viewer.db, scope, matchesOf(results).map(({ id }) => id)).values());
  }
  // Another ending is no mistake.
  const known = closestWords(words, texts, { complete: false }).map((word, index) => stem(word) === stem(words[index]!) ? words[index]! : word);
  const corrected = words.reduce((result, word, index) => result.replace(new RegExp(`(?<![\\p{L}\\p{N}])${word}(?![\\p{L}\\p{N}])`, "giu"), known[index]), text);
  return corrected === text ? null : corrected;
}

/**
 * Up to this cosine distance a text says something close to the query. The limits lie between the distances of 60 descriptions to
 * what they describe and those of 24 texts about things nobody wrote about (npm run eval:closeness). Documents
 * need a stricter one, because their general passages are near every casual text. The numbers belong to openai/text-embedding-3-small and need a new look with another model.
 */
const closeDistance: Record<SearchScope, number> = { messages: 0.55, threads: 0.6, memory: 0.6, documents: 0.5 };

/** How far a hit is inside its limit (negative) or outside. Comparable across scopes. Null when only words matched. */
export const farness = ({ scope, distance }: Pick<SearchHit, "scope" | "distance">): number | null => distance === null ? null : distance - closeDistance[scope];

/** Whether vectors tell how close a text is. The local model only counts words. */
export const measuresMeaning = (): boolean => !usesLocalEmbeddings();

/** Judges the first page only, because that is what a person sees. */
function fitOf(db: DatabaseSync, scope: SearchScope, query: string, ranked: Ranked[], matches: Matches | null): Fit {
  if (!matches || usesLocalEmbeddings()) return null;
  const first = ranked.slice(0, 10).map(({ id }) => id);
  const texts = store.indexedTexts(db, scope, first);
  if (first.some(id => wordShare(query, texts.get(id) ?? "") === 1)) return "words";
  if (!matches.distances.size) return null;
  return Math.min(...matches.distances.values()) <= closeDistance[scope] ? "meaning" : "weak";
}

/**
 * `facets` counts the matches per filter value. `correct` looks for similar words when nothing matches. `wordsInstead` answers a
 * semantic search with word matches when meaning cannot be compared. Without it such a search fails, for callers that need distances.
 */
export interface SearchOptions { facets: boolean; correct: boolean; wordsInstead?: boolean }

export async function search(db: DatabaseSync, viewer: Viewer, original: FilteredRequest, { facets: withFacets, correct, wordsInstead }: SearchOptions = { facets: true, correct: false }): Promise<SearchResponse> {
  const started = performance.now();
  const calls: ReefCall[] = [];
  let request: FilteredRequest = { ...original, query: original.query.trim(), wordsInstead };
  const { scope } = request;
  const offset = request.offset ?? 0;
  const limit = request.limit ?? 20;
  const reader = within(viewer, request.channelIds);
  const namespaces = reader.channelIds.length ? namespacesFor(db, scope, request) : [];
  let matches = request.query ? await findMatches(calls, db, reader, scope, namespaces, request, request.query) : null;
  const corrected = correct && matches && !matches.ranked.length ? await correctSpelling(calls, db, reader, scope, namespaces, request, request.query) : null;
  if (corrected) {
    request = { ...request, query: corrected };
    matches = await findMatches(calls, db, reader, scope, namespaces, request, corrected);
  }
  const degraded = matches?.degraded ?? null;
  // The counts of chosen filters search again and must match the results.
  if (degraded && request.mode === "semantic" && wordsInstead) request = { ...request, mode: "text" };
  const ranked = matches && request.sort === "relevance" ? matches.ranked : (await orderByTime(calls, reader, scope, namespaces, request, matches)).map(id => ({ id, score: 0 }));
  const counted = withFacets ? await countFacets(calls, db, viewer, scope, namespaces, request, matches) : null;
  const hits = toHits(db, reader, scope, ranked, matches?.distances ?? new Map(), request.query, offset, limit);
  return { hits, degraded, fit: fitOf(db, scope, request.query, ranked, matches), total: counted && !matches?.capped ? counted.total : null, facets: counted?.facets ?? [], correctedQuery: corrected, reef: calls, tookMs: Math.round(performance.now() - started) };
}

export type CountGroup = "channel" | "author" | "month" | "year" | "kind";

/** Message counts per channel, author, month, year or kind. With a query, only messages that match its words well count. */
export async function countMessages(db: DatabaseSync, viewer: Viewer, groupBy: CountGroup, filters: SearchFilters, query?: string): Promise<{ counts: { value: string; count: number }[]; reef: ReefCall[] }> {
  const calls: ReefCall[] = [];
  const reader = within(viewer, filters.channelIds);
  const namespaces = reader.channelIds.length ? namespacesFor(db, "messages", filters) : [];
  const matches = query?.trim() ? await findMatches(calls, db, reader, "messages", namespaces, { ...filters, query, scope: "messages", mode: "text", sort: "newest" }, query) : null;
  const attribute = { channel: "channel_id", author: "author_id", month: "month", year: "month", kind: "kind" }[groupBy];
  const groups = matches ? groupsOf("messages", matches) : await countGroups(calls, reader, "messages", namespaces, filters, [[attribute]]);
  const label = labelsOf(db)[groupBy];
  const counts = [...sumBy(groups, attribute, groupBy === "year" ? month => month.slice(0, 4) : undefined)].map(([value, count]) => ({ value, count })).filter(({ value }) => label(value) !== undefined);
  const byTime = groupBy === "month" || groupBy === "year";
  return { counts: counts.sort((a, b) => byTime ? a.value.localeCompare(b.value) : b.count - a.count || a.value.localeCompare(b.value)), reef: calls };
}
