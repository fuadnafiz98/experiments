import { APIError } from "@turbopuffer/turbopuffer";
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import type { DatabaseSync } from "node:sqlite";
import { capabilities } from "./capabilities";
import type { Degraded, Facet, Fit, MemoryRecord, ReefCall, SearchHit, SearchRequest, SearchResponse, SearchScope, Why } from "./contract";
import { explainPoints, isBoosted, matchScores, orderExpression, rankExpression } from "./boosts";
import { cursorFor, type Position, readCursor } from "./cursor";
import { memoryKinds } from "./extract";
import { closestWords, queryWords, type Range, searchWords, stem, stemsIn, termsOf, wordShare } from "./highlight";
import { appMarker, type Marker, reefMarker } from "./marks";
import { embeddingModel, localEmbeddingModel, messageNamespace, singleNamespace, textAttribute, timeAttribute } from "./namespaces";
import { matchByWords, plainWords, readsTwoParts, type WordMatches } from "./common-scale";
import { conditionFilters, exclusionFilters, hasConditions, isAnchored, leavesOut, rankedText, requiresText, type TextConditions } from "./query-syntax";
import { fuse, interleave, mergeByScore, type Ranked, secondPlace } from "./rank";
import { meets } from "./app-query";
import { evidenceFor, nothingNotice, onlyNearest, type Rarity, sumOf, weakNotice, weightOf } from "./closeness";
import { idsAtOnce, isWaiting, type Match, matchesOf, mostRows, type Query, readableNow, scopedFusion, scopedQuery, scopedRerank, type Viewer, within } from "./scoped";
import { readingForReranking, readingWithVectors, rerankModel } from "./providers";
import { dayAfter, understand, withoutGuesses } from "./search-box";
import { sideBySide } from "./reef";
import * as store from "./store";

const textMatches = mostRows;
const mostNeighbours = 900;
const semanticMatches = 100;
const usesLocalEmbeddings = () => embeddingModel() === localEmbeddingModel;
const localNeighbourWeight = 0.05;
const orderedAgain = 300;
const fusedTogether = 400;
const idsPerFilter = 1_000;
const rerankedResults = 50;
const spareRows = 20;
const coveragePower = 3;
const comparedMatches = 300;
const timeSortCutoff = 0.5;

const authorAttribute: Record<SearchScope, string> = { messages: "author_id", threads: "author_id", memory: "owner_id", documents: "author_id" };
const kindAttribute: Record<SearchScope, string | null> = { messages: "kind", threads: "status", memory: "kind", documents: null };

/** The API's filters plus the status of memory records and what the text has to contain. */
export type SearchFilters = Pick<SearchRequest, "channelIds" | "authorIds" | "from" | "to" | "kinds" | "threadId"> & { statuses?: MemoryRecord["status"][]; conditions?: TextConditions; hasDocument?: boolean };
type CountedFilters = SearchFilters & { matching?: Filter[] };
type FilteredRequest = SearchRequest & CountedFilters & { wordsInstead?: boolean; onlyClose?: boolean };

function filtersFor(scope: SearchScope, namespace: string, { authorIds, from, to, kinds, statuses, threadId, hasDocument, matching = [] }: CountedFilters): Filter[] {
  const filters: Filter[] = [];
  const time = timeAttribute[scope];
  const year = scope === "messages" ? Number(namespace.slice(-4)) : null;
  const start = from && new Date(from).toISOString();
  const end = to && dayAfter(to);
  if (authorIds?.length) filters.push([authorAttribute[scope], "In", authorIds]);
  if (start && !(year && start <= `${year}-01-01T00:00:00.000Z`)) filters.push([time, "Gte", start]);
  if (end && !(year && end >= `${year + 1}-01-01T00:00:00.000Z`)) filters.push([time, "Lt", end]);
  const kind = kindAttribute[scope];
  if (kinds?.length && kind) filters.push([kind, "In", kinds]);
  if (statuses?.length && scope === "memory") filters.push(["status", "In", statuses]);
  if (threadId && scope === "messages") filters.push(["conversation_id", "Eq", threadId]);
  if (hasDocument && scope === "messages") filters.push(["has_document", "Eq", true]);
  return [...filters, ...matching];
}

const allOf = (filters: Filter[]): Filter | undefined => filters.length > 1 ? ["And", filters] : filters[0];

function namespacesFor({ db, channelIds }: Viewer, scope: SearchScope, { from, to }: SearchFilters): string[] {
  if (scope !== "messages") return [singleNamespace[scope]];
  const first = from ? new Date(from).getUTCFullYear() : 0;
  const last = to ? new Date(Date.parse(dayAfter(to)) - 1).getUTCFullYear() : Infinity;
  return store.yearsIn(db, channelIds).filter(year => Number(year) >= first && Number(year) <= last).map(messageNamespace);
}

const askedTogether = 3;

async function fanOut<T>(calls: ReefCall[], namespaces: string[], work: (namespace: string, index: number, calls: ReefCall[]) => Promise<T>): Promise<T[]> {
  const width = Math.max(1, Number(process.env.SHOAL_FAN_OUT) || askedTogether);
  const results: T[] = [];
  for (let i = 0; i < namespaces.length; i += width) results.push(...await sideBySide(calls, namespaces.slice(i, i + width), (namespace, index, own) => work(namespace, i + index, own)));
  return results;
}

interface Matches {
  ranked: Ranked[]; rows: Match[]; capped: boolean;
  neighbours: boolean;
  distances: Map<string, number>;
  degraded: Degraded | null;
  why: (id: string) => Pick<Why, "wordPlace" | "meaningPlace" | "within" | "fusedBy" | "points">;
  rarity: Rarity;
}

interface Ranking { BM25: Match[]; ANN: Match[]; fused?: Match[] }

const sameThing = (scope: SearchScope, request: Pick<SearchRequest, "onePerThread">): string | undefined =>
  scope === "documents" ? "document_id" : scope === "messages" && request.onePerThread ? "conversation_id" : undefined;

const limitPer = (limit: number, attribute: string | undefined): Query["limit"] => attribute ? { total: limit, per: { attributes: [attribute], limit: 1 } } : limit;

const textOf = (request: Pick<FilteredRequest, "query" | "conditions">): string => rankedText(request.query, request.conditions);

function reasonOf(error: unknown): Degraded | null {
  if (!(error instanceof APIError)) return null;
  if (error.status === 502) return { reason: "embedding_failed" };
  return error.status === 429 ? { reason: /model provider/i.test(error.message) ? "embedding_busy" : "index_busy" } : null;
}

const wordsQuery = (scope: SearchScope, words: string[]): Query => ({ rank_by: [textAttribute[scope], "BM25", words.join(" ")], limit: textMatches, include_attributes: false });

async function matchWords(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespace: string, request: FilteredRequest, text: string): Promise<WordMatches> {
  const filters = filtersFor(scope, namespace, request);
  const keep = (row: Match["row"]) => filters.every(filter => meets(row, filter));
  const { matches, frequencies } = await matchByWords(calls, viewer, scope, namespace, wordsOf(text), asked => wordsQuery(scope, asked), keep);
  const { conditions } = request;
  if (!hasConditions(conditions)) return { matches, frequencies };
  const checks = conditionFilters(textAttribute[scope], conditions);
  const time = timeAttribute[scope];
  if (requiresText(conditions) ? isAnchored(conditions) && matches.length < textMatches : text) {
    const kept = new Set<string>();
    const together = await idsAtOnce(viewer, namespace, idsPerFilter);
    for (let i = 0; i < matches.length; i += together) {
      const ids = matches.slice(i, i + together).map(({ id }) => id);
      for (const { id } of matchesOf(await scopedQuery(calls, viewer, namespace, [{ rank_by: [time, "desc"], limit: ids.length, filters: allOf([onlyIds(ids), ...checks]), include_attributes: false }]))) kept.add(id);
    }
    return { matches: matches.filter(({ id }) => kept.has(id)), frequencies };
  }
  const scores = new Map(matches.map(({ id, score }) => [id, score]));
  const found = matchesOf(await scopedQuery(calls, viewer, namespace, [{ rank_by: [time, "desc"], limit: textMatches, filters: allOf([...filters, ...checks]), include_attributes: false }]));
  return { matches: found.map(match => ({ ...match, score: scores.get(match.id) ?? 0 })).sort((a, b) => b.score - a.score), frequencies };
}

const ranksOnlyMatches = (request: FilteredRequest): boolean => usesLocalEmbeddings() || requiresText(request.conditions);

const readsTexts = (filter: Filter): boolean => filter[0] === "And" || filter[0] === "Or" ? (filter[1] as Filter[]).some(readsTexts)
  : filter[0] === "Not" ? readsTexts(filter[1] as Filter) : ["Regex", "Glob", "IGlob", "Fuzzy"].includes(String(filter[1]));

const wordsOf = (text: string): string[] => { const words = searchWords(text); return words.length || !text ? words : plainWords(text); };

async function asCondition(scope: SearchScope, request: FilteredRequest, text: string): Promise<Filter[] | null> {
  const { conditions } = request;
  if (!text && !hasConditions(conditions)) return null;
  if (!(await capabilities()).fromIndex) return null;
  if (text && (request.mode === "semantic" || (request.mode === "hybrid" && !usesLocalEmbeddings()))) return null;
  const checks = hasConditions(conditions) ? conditionFilters(textAttribute[scope], conditions) : [];
  const words = text && !requiresText(conditions) ? [[textAttribute[scope], "ContainsAnyToken", wordsOf(text).join(" ")] as Filter] : [];
  return checks.some(readsTexts) ? null : [...words, ...checks];
}

const hasCutoff = (request: FilteredRequest, text: string): boolean => termsOf(text).length > 1 && !requiresText(request.conditions);

async function rankNamespace(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespace: string, request: FilteredRequest, text: string, provider: { degraded: Degraded | null }, divided: boolean, { matches }: WordMatches, toFuse: number): Promise<Ranking> {
  const attribute = textAttribute[scope];
  const wanted = request.mode === "semantic" ? Math.min(Math.max(semanticMatches, (request.offset ?? 0) + (request.limit ?? 20)), mostNeighbours) : semanticMatches;
  const ann = (limit: number, filters: Filter[]): Query => ({ rank_by: [attribute, "ANN", ["Embed", text]], limit, filters: allOf(filters), include_attributes: false });

  if (request.mode === "text" || !text) return { BM25: matches, ANN: [] };
  const local = usesLocalEmbeddings();
  const onlyMatches = ranksOnlyMatches(request);
  if (onlyMatches && !matches.length) return { BM25: [], ANN: [] };
  const BM25 = request.mode === "hybrid" ? matches : [];
  const among = onlyIds(matches.slice(0, orderedAgain).map(({ id }) => id));
  if (local && request.mode === "hybrid") {
    if (request.sort !== "relevance") return { BM25, ANN: [] };
    if (divided) return { BM25, ANN: matchesOf(await scopedQuery(calls, viewer, namespace, [ann(orderedAgain, [among])])) };
    if (!toFuse) return { BM25, ANN: [], fused: [] };
    toFuse = await idsAtOnce(viewer, namespace, toFuse);
    const first = matches.slice(0, toFuse);
    const candidates = onlyIds(first.map(({ id }) => id));
    const again: Query = { rank_by: orderExpression(first.map(({ id }) => id)), limit: toFuse, filters: candidates, include_attributes: false };
    const fused = await scopedFusion(calls, viewer, namespace, [again, ann(toFuse, [candidates])], { weights: [1, localNeighbourWeight], limit: toFuse, onePer: sameThing(scope, request) });
    return { BM25, ANN: [], fused: withWaiting(fused, matches, first.filter(({ id }) => isWaiting(viewer, namespace, id))) };
  }
  if (local) return { BM25, ANN: matchesOf(await scopedQuery(calls, viewer, namespace, [ann(Math.max(wanted, orderedAgain), [among])])) };
  const withVectors = readingWithVectors(viewer);
  if (!withVectors.channelIds.length) provider.degraded = { reason: "private_channels" };
  if (provider.degraded) return { BM25, ANN: [] };
  const limited = request.onlyClose && (await capabilities()).maxDistance ? { max_distance: closeDistance[scope] } : {};
  const left = leavesOut(request.conditions) ? exclusionFilters(attribute, request.conditions.without!) : [];
  try {
    return { BM25, ANN: matchesOf(await scopedQuery(calls, withVectors, namespace, [{ ...ann(wanted, onlyMatches ? [among] : [...filtersFor(scope, namespace, request), ...left]), ...limited }])) };
  } catch (error) {
    const reason = reasonOf(error);
    if (!reason || (request.mode === "semantic" && !request.wordsInstead)) throw error;
    provider.degraded = reason;
    return { BM25, ANN: [] };
  }
}

function withWaiting(fused: Match[], matches: Match[], waiting: Match[]): Match[] {
  if (!waiting.length) return fused;
  const byWords = new Map(matches.map(({ id, score }) => [id, score]));
  const result = [...fused];
  for (const match of waiting) {
    const place = result.findIndex(({ id }) => (byWords.get(id) ?? 0) < match.score);
    result.splice(place < 0 ? result.length : place, 0, { ...match, score: 0 });
  }
  return result;
}

const placesOf = (list: { id: string }[]) => new Map(list.map(({ id }, index) => [id, index + 1]));
const yearOf = (namespace: string) => namespace.match(/-(\d{4})$/)?.[1] ?? null;

const smallYear = 1_000;

function onOneScale(viewer: Viewer, scope: SearchScope, namespaces: string[], found: WordMatches[]): WordMatches[] {
  if (found.length < 2) return found;
  const rarities = found.map(({ frequencies }, index): Rarity => ({ frequencies, texts: store.textStatistics(viewer.db, scope, namespaces[index]!, viewer.channelIds).rows }));
  const all = sumOf(rarities);
  return found.map(({ matches, frequencies }, index) => {
    if (rarities[index]!.texts >= smallYear) return { matches, frequencies };
    const used = [...frequencies].filter(([, count]) => count > 0).map(([word]) => word);
    const here = used.reduce((sum, word) => sum + weightOf(word, rarities[index]!), 0);
    const factor = here ? used.reduce((sum, word) => sum + weightOf(word, all), 0) / here : 1;
    return { matches: matches.map(match => ({ ...match, score: match.score * factor })), frequencies };
  });
}

async function findMatches(calls: ReefCall[], db: DatabaseSync, viewer: Viewer, scope: SearchScope, namespaces: string[], request: FilteredRequest, text: string): Promise<Matches> {
  const provider: { degraded: Degraded | null } = { degraded: null };
  const divided = namespaces.some(namespace => readsTwoParts(viewer, namespace));
  const needsWords = request.mode !== "semantic" || !text || ranksOnlyMatches(request);
  const words = onOneScale(viewer, scope, namespaces, await fanOut(calls, namespaces, async (namespace, _, calls): Promise<WordMatches> => needsWords ? matchWords(calls, viewer, scope, namespace, request, text) : { matches: [], frequencies: new Map() }));
  const best = words.flatMap(({ matches }, index) => matches.slice(0, fusedTogether).map(({ score }) => ({ index, score }))).sort((a, b) => b.score - a.score).slice(0, fusedTogether);
  const rankings = await fanOut(calls, namespaces, (namespace, index, calls) => rankNamespace(calls, viewer, scope, namespace, request, text, provider, divided, words[index]!, best.filter(one => one.index === index).length));
  if (provider.degraded && request.mode === "semantic" && request.wordsInstead) {
    return { ...await findMatches(calls, db, viewer, scope, namespaces, { ...request, mode: "text" }, text), degraded: provider.degraded };
  }
  const byPlace = !byTimeOnly(request);
  const severalWords = hasCutoff(request, text);
  const bestScore = Math.max(0, ...rankings.map(ranking => ranking.BM25[0]?.score ?? 0));
  const matching = ({ BM25, ANN }: Ranking): Match[] => {
    if (byPlace) return [...new Map([...BM25, ...ANN].map(item => [item.id, item])).values()];
    return request.mode === "semantic" && text ? ANN : severalWords ? BM25.filter(item => item.score >= bestScore * timeSortCutoff) : BM25;
  };
  const includesNeighbours = Boolean(text) && (request.mode === "semantic" || (request.mode === "hybrid" && byPlace && !usesLocalEmbeddings()));
  const textRanking = mergeByScore(rankings.map(ranking => ranking.BM25), "highest");
  const neighbours = mergeByScore(rankings.map(ranking => ranking.ANN), "lowest");
  const found: Omit<Matches, "ranked" | "why"> = {
    rows: rankings.flatMap(matching),
    distances: new Map(usesLocalEmbeddings() ? [] : neighbours.map(({ id, score }) => [id, score])),
    degraded: provider.degraded, rarity: sumOf(words.map(({ frequencies }, index) => ({ frequencies, texts: store.textStatistics(viewer.db, scope, namespaces[index]!, viewer.channelIds).rows }))),
    neighbours: includesNeighbours, capped: includesNeighbours || rankings.some(ranking => ranking.BM25.length >= textMatches),
  };
  const wordPlaces = placesOf(textRanking);
  const meaningPlaces = placesOf(neighbours);
  const places = (id: string) => ({ wordPlace: wordPlaces.get(id) ?? null, meaningPlace: meaningPlaces.get(id) ?? null, within: null, fusedBy: textRanking.length && neighbours.length ? "app" as const : null, points: [] });

  if (rankings.some(({ fused }) => fused)) return { ...found, ...fusedByReef(rankings, namespaces) };
  const ranked = fuse([textRanking, neighbours], usesLocalEmbeddings() || !neighbours.length ? [1, localNeighbourWeight] : [coverageOf(db, scope, textRanking, text), 1]);
  if (!isBoosted(request.sort)) return { ...found, ranked, why: places };
  return { ...found, ...await boosted(calls, viewer, scope, namespaces, request, { found, ranked: neighbours.length ? ranked : textRanking, places }) };
}

function fusedByReef(rankings: Ranking[], namespaces: string[]): Pick<Matches, "ranked" | "why"> {
  const byWords = new Map(rankings.flatMap(({ BM25 }) => BM25.map(({ id, score }) => [id, score] as const)));
  const wordPlaces = rankings.map(({ BM25 }) => placesOf(BM25));
  const lists = rankings.map(({ fused = [] }) => fused);
  const whereFused = new Map(lists.flatMap((list, index) => list.map(({ id, score }) => [id, { index, score }] as const)));
  const rest = mergeByScore(rankings.map(({ BM25, fused = [] }) => { const known = new Set(fused.map(({ id }) => id)); return BM25.filter(({ id }) => !known.has(id)); }), "highest");
  const divided = namespaces.length > 1;
  return {
    ranked: [...interleave(lists, ({ id }) => byWords.get(id) ?? 0), ...rest].map(({ id, score }) => ({ id, score })),
    why: id => {
      const place = whereFused.get(id);
      const index = place?.index ?? wordPlaces.findIndex(places => places.has(id));
      const wordPlace = wordPlaces[index]?.get(id) ?? null;
      const second = place && wordPlace !== null ? secondPlace(place.score, wordPlace, [1, localNeighbourWeight]) : null;
      return { wordPlace, meaningPlace: second !== null && second >= 1 && second <= fusedTogether ? second : null, within: divided && index >= 0 ? yearOf(namespaces[index]!) : null, fusedBy: place?.score ? "reef" : null, points: [] };
    },
  };
}

async function boosted(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespaces: string[], request: FilteredRequest, { found, ranked, places }: { found: Pick<Matches, "rows">; ranked: Ranked[]; places: Matches["why"] }): Promise<Pick<Matches, "ranked" | "why">> {
  const { sort } = request;
  if (!isBoosted(sort)) throw new Error(`${sort} has no boosts.`);
  const rows = new Map(found.rows.map(match => [match.id, match.row]));
  const own = store.joinedChannelIds(viewer.db, viewer.personId);
  const scores = matchScores(ranked, ranked[0]?.score ?? 0);
  const lists = await fanOut(calls, namespaces, async (namespace, _, calls) => {
    const year = scope === "messages" ? yearOf(namespace) : null;
    const candidates = ranked.filter(({ id }) => !year || String(rows.get(id)?.ts).startsWith(year)).slice(0, orderedAgain).map(({ id }) => id);
    if (!candidates.length) return [];
    return matchesOf(await scopedQuery(calls, viewer, namespace, [{
      rank_by: rankExpression(scope, sort, new Map(candidates.map(id => [id, scores.get(id)!])), own), limit: limitPer(orderedAgain, sameThing(scope, request)), filters: onlyIds(candidates), include_attributes: false,
    }]));
  });
  const first = mergeByScore(lists, "highest").map(({ id, score }) => ({ id, score }));
  const known = new Set(first.map(({ id }) => id));
  return {
    ranked: [...first, ...ranked.filter(({ id }) => !known.has(id))],
    why: id => ({ ...places(id), points: known.has(id) ? explainPoints(scope, sort, rows.get(id) ?? {}, scores.get(id) ?? null, own) : [] }),
  };
}

function coverageOf(db: DatabaseSync, scope: SearchScope, matches: Ranked[], query: string): (id: string) => number {
  const texts = store.indexedTexts(db, scope, matches.slice(0, comparedMatches).map(match => match.id));
  const oneWord = 1 / Math.max(1, termsOf(query).length);
  return id => Math.max(oneWord, texts.has(id) ? wordShare(query, texts.get(id)!) : 0) ** coveragePower;
}

const onlyIds = (ids: string[]): Filter => ["id", "In", ids];

function onlyFirst(viewer: Viewer, scope: SearchScope, request: FilteredRequest, ranked: Ranked[]): Ranked[] {
  const attribute = sameThing(scope, request);
  if (!attribute) return ranked;
  const facts = store.indexedFacts(viewer.db, scope, ranked.map(({ id }) => id));
  const seen = new Set<unknown>();
  return ranked.filter(({ id }) => {
    const thing = facts.get(id)?.[attribute];
    return thing !== undefined && !seen.has(thing) && seen.add(thing);
  });
}

const isAfter = (id: string, time: number, after: Extract<Position, { id: string }>, direction: "asc" | "desc"): boolean =>
  time === Date.parse(after.ts) ? id > after.id : direction === "desc" ? time < Date.parse(after.ts) : time > Date.parse(after.ts);

function matchesByTime(scope: SearchScope, { rows }: Matches, direction: "asc" | "desc"): Ranked[] {
  const time = timeAttribute[scope];
  return mergeByScore([rows.map(({ id, row }) => ({ id, score: Date.parse(String(row[time])) }))], direction === "asc" ? "lowest" : "highest");
}

async function pageByTime(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespaces: string[], request: FilteredRequest, direction: "asc" | "desc", after: Extract<Position, { id: string }> | null, count: number): Promise<Ranked[]> {
  const time = timeAttribute[scope];
  const found: Ranked[] = [];
  for (const namespace of direction === "desc" ? [...namespaces].reverse() : namespaces) {
    if (found.length >= count) break;
    const year = scope === "messages" ? yearOf(namespace) : null;
    if (after && year && (direction === "desc" ? year > after.ts.slice(0, 4) : year < after.ts.slice(0, 4))) continue;
    const before = direction === "desc" ? "Lt" : "Gt";
    const rest: Filter[] = after ? [["Or", [[time, before, after.ts], ["And", [[time, "Eq", after.ts], ["id", "Gt", after.id]]]]]] : [];
    const rows = matchesOf(await scopedQuery(calls, viewer, namespace, [{
      rank_by: [[time, direction], ["id", "asc"]] as unknown as Query["rank_by"], limit: limitPer(count + spareRows, sameThing(scope, request)), filters: allOf([...filtersFor(scope, namespace, request), ...rest]), include_attributes: false,
    }]));
    found.push(...rows.map(({ id }) => ({ id, score: 0 })));
  }
  return found;
}

async function pageByBoosts(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespaces: string[], request: FilteredRequest, count: number): Promise<Pick<Matches, "ranked" | "why">> {
  const own = store.joinedChannelIds(viewer.db, viewer.personId);
  const lists = await fanOut(calls, namespaces, async (namespace, _, calls) => matchesOf(await scopedQuery(calls, viewer, namespace, [{
    rank_by: rankExpression(scope, "decisions", new Map(), own), limit: limitPer(count + spareRows, sameThing(scope, request)), filters: allOf(filtersFor(scope, namespace, request)), include_attributes: false,
  }])));
  const rows = new Map(lists.flat().map(({ id, row }) => [id, row]));
  return {
    ranked: mergeByScore(lists, "highest").map(({ id, score }) => ({ id, score })),
    why: id => ({ wordPlace: null, meaningPlace: null, within: null, fusedBy: null, points: explainPoints(scope, "decisions", rows.get(id) ?? {}, null, own) }),
  };
}

function namespacesOf(viewer: Viewer, scope: SearchScope, ids: string[]): Map<string, string[]> {
  if (scope !== "messages") return ids.length ? new Map([[singleNamespace[scope], ids]]) : new Map();
  const facts = store.indexedFacts(viewer.db, scope, ids);
  const pages = new Map<string, string[]>();
  for (const id of ids) {
    const ts = facts.get(id)?.ts;
    if (ts) pages.set(messageNamespace(String(ts).slice(0, 4)), [...pages.get(messageNamespace(String(ts).slice(0, 4))) ?? [], id]);
  }
  return pages;
}

interface Reranked { ranked: Ranked[]; ms: number; from: Map<string, { from: number; score: number }> }

const notReranked = "The best results could not be compared once more, because the reranking model did not answer. They are in their first order.";

async function rerank(calls: ReefCall[], reader: Viewer, scope: SearchScope, ranked: Ranked[], text: string): Promise<Reranked | null> {
  const viewer = readingForReranking(reader);
  const first = ranked.slice(0, rerankedResults);
  const scores = new Map<string, number>();
  const before = calls.length;
  if (viewer.channelIds.length) try {
    for (const [namespace, ids] of namespacesOf(viewer, scope, first.map(({ id }) => id))) {
      const query: Query = { rank_by: [timeAttribute[scope], "desc"], limit: ids.length, filters: onlyIds(ids) };
      for (const { id, score } of await scopedRerank(calls, viewer, namespace, query, { model: rerankModel(), query: text, attribute: textAttribute[scope] })) scores.set(id, score);
    }
  } catch (error) {
    if (error instanceof APIError && [429, 502, 504].includes(error.status ?? 0)) return null;
    throw error;
  }
  const places = placesOf(first);
  const from = new Map([...scores].map(([id, score]) => [id, { from: places.get(id)!, score }]));
  let last = Math.max(0, ...scores.values());
  for (const { id } of first) { if (!scores.has(id)) scores.set(id, last); last = scores.get(id)!; }
  return {
    ranked: [...first.sort((a, b) => (scores.get(b.id) ?? 0) - (scores.get(a.id) ?? 0) || places.get(a.id)! - places.get(b.id)!), ...ranked.slice(rerankedResults)],
    ms: Math.round(calls.slice(before).reduce((sum, call) => sum + call.clientMs, 0) * 10) / 10,
    from,
  };
}

function trust(request: CountedFilters) {
  let isBroken = false;
  return {
    ask: (calls: ReefCall[], viewer: Viewer, namespace: string, queries: Query[]) => scopedQuery(calls, viewer, namespace, queries, undefined, () => { isBroken = true; }),
    of: <T>(count: T): T | null => isBroken && request.matching ? null : count,
  };
}

async function countThreads(calls: ReefCall[], viewer: Viewer, namespaces: string[], request: FilteredRequest, matches: Matches | null, ids: string[]): Promise<{ inThread: Map<string, number>; threads: number } | null> {
  const { ask, of } = trust(request);
  const threadOf = (id: string, facts: Map<string, store.IndexedFacts>) => String(facts.get(id)?.conversation_id);
  const facts = store.indexedFacts(viewer.db, "messages", ids);
  const counts = new Map<string, number>();
  let threads = 0;
  if (matches) {
    for (const { row } of matches.rows) counts.set(String(row.conversation_id), (counts.get(String(row.conversation_id)) ?? 0) + 1);
    threads = counts.size;
  } else {
    const shown = [...new Set(ids.map(id => threadOf(id, facts)))];
    const found = new Set<string>();
    const add = (group: Record<string, unknown>) => { counts.set(String(group.conversation_id), (counts.get(String(group.conversation_id)) ?? 0) + Number(group.count)); };
    await fanOut(calls, namespaces, async (namespace, _, calls) => {
      const filters = filtersFor("messages", namespace, request);
      if (request.matching) {
        const [all] = await ask(calls, viewer, namespace, [{ aggregate_by: { count: ["Count"] }, group_by: ["channel_id", "conversation_id"], limit: mostRows, filters: allOf(filters) }]);
        const groups = all?.aggregation_groups ?? [];
        if (groups.length < mostRows) {
          for (const group of groups) { found.add(String(group.conversation_id)); add(group); }
          return;
        }
      }
      const [perThread, perChannel] = await ask(calls, viewer, namespace, [
        { aggregate_by: { count: ["Count"] }, group_by: ["channel_id", "conversation_id"], limit: 10_000, filters: allOf([...filters, ["conversation_id", "In", shown]]) },
        { aggregate_by: { count: ["CountDistinct", "conversation_id"] }, group_by: ["channel_id"], limit: 10_000, filters: allOf(filters) },
      ]);
      (perThread?.aggregation_groups ?? []).forEach(add);
      threads += (perChannel?.aggregation_groups ?? []).reduce((sum, group) => sum + Number(group.count), 0);
    });
    threads += found.size;
  }
  return of({ inThread: new Map(ids.map(id => [id, Math.max(0, (counts.get(threadOf(id, facts)) ?? 1) - 1)])), threads });
}

type FacetField = Facet["field"];
type Group = Record<string, unknown> & { count: number };

function groupsOf(scope: SearchScope, { rows }: Matches): Group[] {
  const found = scope === "documents" ? new Map(rows.map(item => [item.row.document_id, item])).values() : rows;
  return [...found].map(({ row }) => ({ ...row, count: 1 }));
}

async function countGroups(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespaces: string[], request: CountedFilters, groupings: string[][]): Promise<Group[] | null> {
  const { ask, of } = trust(request);
  const aggregate: Query["aggregate_by"] = { count: scope === "documents" ? ["CountDistinct", "document_id"] : ["Count"] };
  const groups = await fanOut(calls, namespaces, async (namespace, _, calls) => {
    const filters = allOf(filtersFor(scope, namespace, request));
    const results = await ask(calls, viewer, namespace, groupings.map(group => ({ aggregate_by: aggregate, group_by: [...new Set(["channel_id", ...group])], limit: 10_000, filters })));
    return results.flatMap((result, index) => ((result.aggregation_groups ?? []) as Group[]).map(({ channel_id, ...group }): Group => index ? group as Group : { ...group, channel_id } as Group));
  });
  return of(groups.flat());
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

function labelsOf(db: DatabaseSync): Record<CountGroup, (value: string) => string | undefined> {
  const channels = store.channelNames(db);
  const people = new Map(store.people(db).map(person => [person.id, person.name]));
  return {
    channel: value => channels.get(value), author: value => people.get(value), kind: value => kinds.has(value) ? value : undefined,
    month: value => /^\d{4}-\d{2}$/.test(value) ? value : undefined, year: value => /^\d{4}$/.test(value) ? value : undefined,
  };
}

const byTimeOnly = ({ sort }: FilteredRequest): boolean => sort === "newest" || sort === "oldest";

const chosenFields = { channel: "channelIds", author: "authorIds", kind: "kinds" } as const;

async function countFacets(calls: ReefCall[], db: DatabaseSync, viewer: Viewer, scope: SearchScope, namespaces: string[], request: FilteredRequest, matches: Matches | null, byRows = false): Promise<{ facets: Facet[]; total: number } | null> {
  const facets = await facetsOf(calls, db, within(viewer, request.channelIds), scope, namespaces, request, matches);
  if (!facets) return null;
  const total = facets[0].values.reduce((sum, value) => sum + value.count, 0);
  for (const facet of facets) {
    const chosen = facet.field === "year" || facet.field === "month" ? undefined : chosenFields[facet.field];
    if (!chosen || !request[chosen]?.length) continue;
    const others: FilteredRequest = { ...request, [chosen]: undefined };
    const readable = within(viewer, others.channelIds);
    const text = textOf(request);
    const again: FilteredRequest = { ...others, sort: isBoosted(others.sort) ? "relevance" : others.sort, mode: others.mode === "hybrid" ? "text" : others.mode };
    const isCut = byTimeOnly(again) && hasCutoff(again, text);
    const matching = byRows ? null : again.matching ?? (isCut ? null : await asCondition(scope, again, text));
    const found = !matching && (text || hasConditions(request.conditions)) ? await findMatches(calls, db, readable, scope, namespaces, again, text) : null;
    const counted = await facetsOf(calls, db, readable, scope, namespaces, { ...others, matching: matching ?? undefined }, found, facet.field);
    if (!counted) return null;
    facet.values = counted[0].values;
  }
  return { facets, total };
}

async function facetsOf(calls: ReefCall[], db: DatabaseSync, viewer: Viewer, scope: SearchScope, namespaces: string[], request: CountedFilters, matches: Matches | null, only?: FacetField): Promise<Facet[] | null> {
  const kind = kindAttribute[scope];
  const all: [FacetField, string][] = [["channel", "channel_id"], ["author", authorAttribute[scope]], ["year", "month"], ["month", "month"], ...(kind ? [["kind", kind] as [FacetField, string]] : [])];
  const attributes = all.filter(([field]) => !only || field === only);
  const groups = matches ? groupsOf(scope, matches) : await countGroups(calls, viewer, scope, namespaces, request, only ? [[attributes[0]![1]]] : [[authorAttribute[scope]], ["month", ...(kind ? [kind] : [])]]);
  if (!groups) return null;
  const labels = labelsOf(db);
  return attributes.map(([field, attribute]) => {
    const counts = sumBy(groups, attribute, field === "year" ? month => month.slice(0, 4) : undefined);
    const values = [...counts].flatMap(([value, count]) => { const label = labels[field](value); return label === undefined ? [] : [{ value, label, count }]; });
    return { field, values: values.sort((a, b) => field === "year" ? b.value.localeCompare(a.value) : field === "month" ? a.value.localeCompare(b.value) : b.count - a.count || a.label.localeCompare(b.label)) };
  });
}

function headingsIn(title: string, passage: string): Range[] {
  const start = title.length + 2;
  return [[0, start], ...[...passage.matchAll(/^#+ .*\n*/gm)].map((match): Range => [start + match.index, start + match.index + match[0].length])];
}

const replacedOnly = (record: MemoryRecord | undefined): Pick<SearchHit, "replaced"> => record?.status === "superseded" ? { replaced: true } : {};

interface HitDetails { distances: Map<string, number>; marker: Marker; extra: (id: string) => Pick<SearchHit, "why" | "moreInThread" | "weak"> }

function toHits(db: DatabaseSync, viewer: Viewer, scope: SearchScope, page: Ranked[], { distances, marker, extra }: HitDetails): SearchHit[] {
  const readable = readableNow(viewer);
  const names = store.channelNames(db);
  const people = new Map(store.people(db).map(person => [person.id, person.name]));
  const hits: SearchHit[] = [];
  const add = (row: string, hit: Omit<SearchHit, "scope" | "distance">) => { if (readable.has(hit.channelId)) hits.push({ scope, distance: distances.get(row) ?? null, ...hit, ...extra(row) }); };

  const ids = page.map(item => item.id);
  if (scope === "documents") {
    for (const { id, score } of page) {
      const [documentId = "", chunk] = id.split("-");
      const found = store.documentChunk(db, documentId, Number(chunk));
      if (!found) continue;
      const { document, text } = found;
      add(id, { id: documentId, passage: Number(chunk), score, title: document.title, snippet: marker.snippet(id, `${document.title}\n\n${text}`, headingsIn(document.title, text)), channelId: document.channelId, authorId: document.authorId, ts: document.ts, threadId: null, kind: null });
    }
  } else if (scope === "messages") {
    const messages = store.messagesByIds(db, ids);
    const records = store.memoryByIds(db, ids.map(id => `r-${id}`));
    for (const { id, score } of page) {
      const m = messages.get(id);
      if (m) add(id, { id, score, title: `${people.get(m.authorId)} in ${names.get(m.channelId)}`, snippet: marker.snippet(id, m.text), channelId: m.channelId, authorId: m.authorId, ts: m.ts, threadId: m.threadId, kind: m.kind, ...replacedOnly(records.get(`r-${id}`)) });
    }
  } else if (scope === "threads") {
    const roots = store.messagesByIds(db, ids);
    const threads = store.threadsByIds(db, ids);
    for (const { id, score } of page) {
      const thread = threads.get(id);
      const root = roots.get(id);
      if (thread && root) add(id, { id, score, title: root.text.length > 90 ? `${root.text.slice(0, 89)}…` : root.text, snippet: marker.snippet(id, thread.summary), channelId: thread.channelId, authorId: root.authorId, ts: thread.lastTs, threadId: id, kind: thread.status });
    }
  } else {
    const records = store.memoryByIds(db, ids);
    for (const { id, score } of page) {
      const r = records.get(id);
      if (r) add(id, { id, score, title: r.topic, snippet: marker.snippet(id, `${r.topic}: ${r.statement}`, [[0, r.topic.length + 2]]), channelId: r.channelId, authorId: r.ownerId, ts: r.ts, threadId: r.threadId, kind: r.kind, ...replacedOnly(r) });
    }
  }
  return hits;
}

function wordsFound(typed: string, text: string): string[] {
  const present = stemsIn(text);
  return termsOf(typed).filter(word => present.has(stem(word)));
}

const oneWrongLetter = { case_sensitive: false, max_edit_distance: [{ min_query_chars: 4, distance: 0 }, { min_query_chars: 6, distance: 1 }] };

async function correctSpelling(calls: ReefCall[], db: DatabaseSync, viewer: Viewer, scope: SearchScope, namespaces: string[], request: FilteredRequest, text: string, unknown?: string[]): Promise<string | null> {
  const attribute = textAttribute[scope];
  const words = (unknown ?? termsOf(text)).slice(0, 6);
  const alike = words.filter(word => word.length >= 4).map((word): Filter => [attribute, "Fuzzy", word, oneWrongLetter]);
  if (!alike.length) return null;
  const searched = (await capabilities()).patterns ? namespaces : namespaces.slice(-1);
  const found = (await fanOut(calls, searched, async (namespace, _, calls) => matchesOf(await scopedQuery(calls, viewer, namespace, [{
    rank_by: [timeAttribute[scope], "desc"], limit: 200, filters: allOf([...filtersFor(scope, namespace, request), alike.length > 1 ? ["Or", alike] : alike[0]]), include_attributes: false,
  }])))).flat();
  const corrected = closestWords(words, [...store.indexedTexts(db, scope, found.map(({ id }) => id)).values()]);
  if (corrected.join(" ") === words.join(" ")) return null;
  return unknown ? termsOf(text).map(word => corrected[words.indexOf(word)] ?? word).join(" ") : corrected.join(" ");
}

/**
 * Returns the text with misspelled words put right, or null.
 * An older Reef reads every row for the Fuzzy filter, so call it only when nothing was found. It learns words from the memory and the documents, and only
 * from texts that the person may read. Short words are left alone, because one letter makes another word of them.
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
  const known = closestWords(words, texts, { complete: false }).map((word, index) => stem(word) === stem(words[index]!) ? words[index]! : word);
  const corrected = words.reduce((result, word, index) => result.replace(new RegExp(`(?<![\\p{L}\\p{N}])${word}(?![\\p{L}\\p{N}])`, "giu"), known[index]), text);
  return corrected === text ? null : corrected;
}

const closeDistance: Record<SearchScope, number> = { messages: 0.55, threads: 0.6, memory: 0.6, documents: 0.5 };

/**
 * Returns how far a hit is inside its limit (negative) or outside, comparable across scopes.
 * Null when only words matched. The limits belong to openai/text-embedding-3-small, so choose them again with `npm run eval:closeness` for
 * another model.
 */
export const farness = ({ scope, distance }: Pick<SearchHit, "scope" | "distance">): number | null => distance === null ? null : distance - closeDistance[scope];

/** Whether vectors tell how close a text is, which those of the local model do not, because it only counts words. */
export const measuresMeaning = (): boolean => !usesLocalEmbeddings();

/** Returns the names of people, by the stems of their words. Who asks about somebody wants results that name them. */
export const namesOfPeople = (db: DatabaseSync): ReadonlySet<string> => store.unlessChanged(db, "stems of names", () => new Set(store.people(db).flatMap(({ name }) => queryWords(name).map(stem))));

function fitOf(db: DatabaseSync, scope: SearchScope, query: string, matches: Pick<Matches, "ranked" | "distances" | "rarity"> | null, isWeak: (text: string) => boolean): { fit: Fit; notices?: string[] } {
  if (!matches || !matches.ranked.length) return { fit: null };
  const texts = [...store.indexedTexts(db, scope, matches.ranked.slice(0, 10).map(({ id }) => id)).values()];
  if (!usesLocalEmbeddings() && texts.some(text => wordShare(query, text) === 1)) return { fit: "words" };
  if (matches.distances.size && Math.min(...matches.distances.values()) <= closeDistance[scope]) return { fit: "meaning" };
  if (!texts.every(isWeak)) return { fit: null };
  return { fit: "weak", notices: [weakNotice(query, matches.rarity, texts)] };
}

const judgedResults = 50;

function nearestOnly(db: DatabaseSync, { scope, conditions }: FilteredRequest, text: string, matches: Matches | null): string[] | null {
  if (!matches?.ranked.length || !text || requiresText(conditions)) return null;
  if ([...matches.distances.values()].some(distance => distance <= closeDistance[scope])) return null;
  const found = store.indexedTexts(db, scope, matches.ranked.slice(0, judgedResults).map(({ id }) => id));
  if ([...found].some(([id, one]) => matches.why(id).wordPlace !== null && !wordShare(text, one))) return null;
  const texts = [...found.values()];
  return onlyNearest(text, matches.rarity, namesOfPeople(db), texts) ? texts : null;
}

/**
 * What a search does besides finding results.
 * `facets` counts the matches per filter value. `correct` looks for similar words when nothing matches. `wordsInstead` answers a semantic
 * search with word matches when meaning cannot be compared, and without it such a search fails. Without `nearest`, only the first ten
 * results are judged and all are returned.
 */
export interface SearchOptions {
  facets: boolean; correct: boolean; wordsInstead?: boolean;
  forPage?: boolean;
  onRarity?: (rarity: Rarity) => void;
  nearest?: "withhold" | "mark";
}

const running = globalThis as { shoalSearches?: number };
const markedByReef = 2;

/**
 * Searches one scope for what the person can read.
 * Shoal computes the order by words itself and sends it along for the fusion, because BM25 in Reef counts texts of channels that this
 * person cannot read. Reef's local vectors only decide between texts that BM25 puts next to each other.
 */
export async function search(db: DatabaseSync, viewer: Viewer, original: FilteredRequest, options: SearchOptions = { facets: true, correct: false }): Promise<SearchResponse> {
  running.shoalSearches = (running.shoalSearches ?? 0) + 1;
  try { return await searchNow(db, viewer, original, options); } finally { running.shoalSearches--; }
}

async function searchNow(db: DatabaseSync, viewer: Viewer, original: FilteredRequest, { facets: withFacets, correct, wordsInstead, forPage, onRarity, nearest }: SearchOptions): Promise<SearchResponse> {
  const started = performance.now();
  const calls: ReefCall[] = [];
  const position = original.cursor ? readCursor(original.cursor) : null;
  const after = position && "id" in position ? position : null;
  const offset = after ? 0 : position && "offset" in position ? position.offset : original.offset ?? 0;
  const limit = original.limit ?? 20;
  let request: FilteredRequest = { ...original, query: original.query.trim(), offset, limit, wordsInstead };
  const { scope } = request;
  const reader = within(viewer, request.channelIds);
  const namespaces = reader.channelIds.length ? namespacesFor(viewer, scope, request) : [];
  const conditional = hasConditions(request.conditions);
  let text = textOf(request);
  const byTime = byTimeOnly(request) || (!text && request.sort !== "decisions");
  const direction = request.sort === "oldest" ? "asc" : "desc";
  const listed = async () => onlyFirst(reader, scope, request, await pageByTime(calls, reader, scope, namespaces, request, direction, after, offset + limit + 1));
  const look = async (): Promise<{ matches: Matches | null; rows: Ranked[] | null }> => {
    if (!text && !conditional) return { matches: null, rows: null };
    const matching = byTime && !onRarity && !hasCutoff(request, text) ? await asCondition(scope, request, text) : null;
    request = { ...request, matching: matching ?? undefined };
    return matching ? { matches: null, rows: await listed() } : { matches: await findMatches(calls, db, reader, scope, namespaces, request, text), rows: null };
  };
  let { matches, rows } = await look();
  const isEmpty = matches ? !matches.ranked.length : rows !== null && !rows.length && ((!after && !offset) || !(await pageByTime(calls, reader, scope, namespaces, request, direction, null, 1)).length);
  let corrected = correct && isEmpty && !requiresText(request.conditions) ? await correctSpelling(calls, db, reader, scope, namespaces, { ...request, matching: undefined }, text) : null;
  if (corrected) {
    request = { ...request, query: corrected };
    text = corrected;
    ({ matches, rows } = await look());
  }
  let unsupported = nearest ? nearestOnly(db, request, text, matches) : null;
  if (unsupported && matches && correct && !corrected) {
    const { frequencies } = matches.rarity;
    const typed = { request, text, matches, rows };
    const respelling = await correctSpelling(calls, db, reader, scope, namespaces, { ...request, matching: undefined }, text, termsOf(text).filter(word => !frequencies.get(stem(word))));
    if (respelling) {
      request = { ...request, query: respelling };
      text = respelling;
      const again = await look();
      if (again.matches?.ranked.length && !nearestOnly(db, request, text, again.matches)) {
        ({ matches, rows } = again);
        [corrected, unsupported] = [respelling, null];
      } else ({ request, text, matches, rows } = typed);
    }
  }
  if (matches && text) onRarity?.(matches.rarity);
  if (unsupported && nearest === "withhold") return {
    ...nothing, fit: "weak", withheld: true, degraded: matches!.degraded, notices: [nothingNotice(text, matches!.rarity, unsupported)],
    threads: null, highlightedBy: null, rerankMs: null, nextCursor: null, reef: calls, tookMs: Math.round(performance.now() - started),
  };
  const degraded = matches?.degraded ?? null;
  if (degraded && request.mode === "semantic" && wordsInstead) request = { ...request, mode: "text" };

  let ranked: Ranked[];
  let why = matches?.why;
  if (matches) ranked = onlyFirst(reader, scope, request, byTime ? matchesByTime(scope, matches, direction) : matches.ranked);
  else if (byTime) ranked = rows ?? await listed();
  else {
    const page = await pageByBoosts(calls, reader, scope, namespaces, request, offset + limit);
    ranked = onlyFirst(reader, scope, request, page.ranked);
    why = page.why;
  }
  const compares = request.rerank && matches && text && request.sort === "relevance" && ranked.length;
  const again = compares ? await rerank(calls, reader, scope, ranked, text) : null;
  if (again) ranked = again.ranked;

  const at = after && matches && byTime ? ranked.findIndex(({ id, score }) => isAfter(id, score, after, direction)) : offset;
  const start = at < 0 ? ranked.length : at;
  const page = ranked.slice(start, start + limit);
  const ids = page.map(({ id }) => id);

  const beyond = withFacets && matches?.capped && !matches.neighbours && !(byTime && hasCutoff(request, text)) ? await asCondition(scope, { ...request, mode: "text" }, text) : null;
  let basis = beyond ? null : matches;
  const count = async (request: FilteredRequest, byRows = false) => {
    const facets = withFacets ? await countFacets(calls, db, viewer, scope, namespaces, basis ? { ...request, matching: undefined } : request, basis, byRows) : undefined;
    const threads = facets !== null && request.onePerThread && scope === "messages" && ids.length ? await countThreads(calls, reader, namespaces, request, byRows ? basis : matches, ids) : undefined;
    return facets === null || threads === null ? null : { facets, threads };
  };
  let counts = await count(beyond ? { ...request, matching: beyond } : request);
  if (!counts) {
    const unassisted = { ...request, matching: undefined };
    basis = matches ?? await findMatches(calls, db, reader, scope, namespaces, unassisted, text);
    counts = await count(unassisted, true);
  }
  const { facets: counted, threads: perThread } = counts ?? {};
  const marker = forPage && ids.length && running.shoalSearches! <= markedByReef ? await reefMarker(calls, reader, scope, namespacesOf(reader, scope, ids), request.query, request.conditions) : appMarker(request.query, request.conditions);
  const texts = store.indexedTexts(db, scope, ids);
  const isJudged = matches && text && !requiresText(request.conditions);
  const evidence = isJudged ? evidenceFor(text, matches!.rarity, namesOfPeople(db)) : null;
  const isWeak = (one: string): boolean => evidence !== null && evidence(one).isWeak;
  const isFar = (id: string): boolean => (matches?.distances.get(id) ?? Infinity) > closeDistance[scope];
  const extra = (id: string): Pick<SearchHit, "why" | "moreInThread" | "weak"> => ({
    ...(isFar(id) && isWeak(texts.get(id) ?? "") ? { weak: true as const } : {}),
    ...(perThread ? { moreInThread: perThread.inThread.get(id) ?? 0 } : {}),
    ...(forPage && why && !byTime ? { why: { words: wordsFound(text, texts.get(id) ?? ""), ...why(id), reranked: again?.from.get(id) ?? null } } : {}),
  });
  const hits = toHits(db, reader, scope, page, { distances: matches?.distances ?? new Map(), marker, extra });
  const answer: SearchResponse = {
    hits, degraded, ...(unsupported ? { fit: "weak" as const, notices: [weakNotice(text, matches!.rarity, unsupported.slice(0, 10))] } : requiresText(request.conditions) && !matches?.distances.size ? { fit: null } : fitOf(db, scope, text, matches ?? (rows ? { ranked, distances: new Map(), rarity: { frequencies: new Map(), texts: 0 } } : null), isWeak)), total: counted && !basis?.capped ? counted.total : null, facets: counted?.facets ?? [], correctedQuery: corrected,
    threads: perThread && !matches?.capped && !basis?.capped ? perThread.threads : null, highlightedBy: marker.by, rerankMs: again?.ms ?? null,
    nextCursor: ranked.length > start + limit ? nextCursor(reader, scope, page.at(-1), byTime && !request.onePerThread, start + limit) : null,
    reef: calls, tookMs: Math.round(performance.now() - started),
  };
  return compares && !again ? { ...answer, notices: [...answer.notices ?? [], notReranked] } : answer;
}

function nextCursor(viewer: Viewer, scope: SearchScope, last: Ranked | undefined, byTime: boolean, offset: number): string | null {
  if (!last || !byTime) return offset < textMatches ? cursorFor({ offset }) : null;
  const ts = store.indexedFacts(viewer.db, scope, [last.id]).get(last.id)?.[timeAttribute[scope]];
  return ts ? cursorFor({ ts: new Date(String(ts)).toISOString(), id: scope === "documents" ? `${last.id.split("-")[0]}-~` : last.id }) : null;
}

const nothing: SearchResponse = { hits: [], total: 0, facets: [], correctedQuery: null, fit: null, degraded: null, reef: [], tookMs: 0 };

/**
 * Runs a search as somebody typed it, with operators.
 * Results that nothing speaks for are left out, unless the request asks for the nearest ones.
 */
export async function searchTyped(db: DatabaseSync, viewer: Viewer, original: SearchRequest & Pick<SearchFilters, "statuses">, given: SearchOptions): Promise<SearchResponse> {
  const options: SearchOptions = { ...given, nearest: original.nearest ? "mark" : "withhold" };
  let read = understand(db, viewer, original);
  let answer = read.impossible ? nothing : await search(db, viewer, read.request, options);
  const loose = !read.impossible && !answer.hits.length ? withoutGuesses(read) : null;
  if (loose) {
    const { reef, tookMs, ...rest } = await search(db, viewer, loose.request, options);
    if (rest.hits.length || rest.withheld) {
      read = rest.withheld ? { ...loose, notices: read.notices } : loose;
      answer = { ...rest, reef: [...answer.reef, ...reef], tookMs: answer.tookMs + tookMs };
    }
  }
  return { ...answer, understood: read.understood, notices: [...read.notices, ...answer.notices ?? []] };
}

export type CountGroup = "channel" | "author" | "month" | "year" | "kind";

/**
 * Counts messages per channel, author, month, year or kind.
 * With a query, only messages that match its words well count. Counts of a field ignore the choice made in it, and are null when a group
 * shows that Reef did not keep to the permission filter.
 */
export async function countMessages(db: DatabaseSync, viewer: Viewer, groupBy: CountGroup, filters: SearchFilters, query?: string): Promise<{ counts: { value: string; count: number }[]; reef: ReefCall[] }> {
  const calls: ReefCall[] = [];
  const reader = within(viewer, filters.channelIds);
  const namespaces = reader.channelIds.length ? namespacesFor(viewer, "messages", filters) : [];
  const request: FilteredRequest = { ...filters, query: query?.trim() ?? "", scope: "messages", mode: "text", sort: "newest" };
  const text = textOf(request);
  const matching = hasCutoff(request, text) ? null : await asCondition("messages", request, text);
  const countRows = async () => groupsOf("messages", await findMatches(calls, db, reader, "messages", namespaces, request, text));
  const attribute = { channel: "channel_id", author: "author_id", month: "month", year: "month", kind: "kind" }[groupBy];
  const byReef = matching || !(text || hasConditions(filters.conditions)) ? await countGroups(calls, reader, "messages", namespaces, { ...filters, matching: matching ?? undefined }, [[attribute]]) : null;
  const groups = byReef ?? await countRows();
  const label = labelsOf(db)[groupBy];
  const counts = [...sumBy(groups, attribute, groupBy === "year" ? month => month.slice(0, 4) : undefined)].map(([value, count]) => ({ value, count })).filter(({ value }) => label(value) !== undefined);
  const byTime = groupBy === "month" || groupBy === "year";
  return { counts: counts.sort((a, b) => byTime ? a.value.localeCompare(b.value) : b.count - a.count || a.value.localeCompare(b.value)), reef: calls };
}
