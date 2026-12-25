/** Workspace search over the Reef namespaces. */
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
import { readingWithVectors } from "./providers";
import { dayAfter, understand, withoutGuesses } from "./search-box";
import { sideBySide } from "./reef";
import * as store from "./store";

/** The ids of all matches are loaded, because Reef cannot count and rank in one request. */
const textMatches = mostRows;
/** The highest offset the API accepts, plus a page. */
const mostNeighbours = 900;
const semanticMatches = 100;
const usesLocalEmbeddings = () => embeddingModel() === localEmbeddingModel;
/**
 * Reef's local embedding is a word count without stemming or word weights: it prefers short texts and misses "sensors" for "sensor".
 * So it only decides between texts that BM25 puts next to each other. This weight is worth three places at the top of the list. With
 * 0.3 it was worth twenty, and a short text with one of two words came before the texts with both.
 */
const localNeighbourWeight = 0.05;
/** Text matches of one namespace that Reef orders a second time, best first. The rest keeps its order behind them. */
const orderedAgain = 300;
/**
 * Text matches of all namespaces together that Reef fuses with the local vectors, best first. The vectors move a text by a few places,
 * so one behind these could not reach the first pages. With 120 the source was first for 38 of 103 questions, with 400 or more for 42.
 */
const fusedTogether = 400;
/** Ids in one filter. With more, the released Reef reads the whole namespace. */
const idsPerFilter = 1_000;
/** Results that a reranking model compares, in all namespaces together. */
const rerankedResults = 50;
/** Reef's own model, which compares words. Others would send private texts to a provider. */
const rerankModel = "local/lexical-v1";
/** Rows that were deleted a moment ago can still be in the index. So many may be missing before a list seems to end too early. */
const spareRows = 20;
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

/** The API's filters plus the status of memory records and what the text has to contain. */
export type SearchFilters = Pick<SearchRequest, "channelIds" | "authorIds" | "from" | "to" | "kinds" | "threadId"> & { statuses?: MemoryRecord["status"][]; conditions?: TextConditions; hasDocument?: boolean };
/** `matching` says as a condition which texts match, so that Reef can sort, page and count them by itself. See `asCondition`. */
type CountedFilters = SearchFilters & { matching?: Filter[] };
type FilteredRequest = SearchRequest & CountedFilters & { /** Match words when meaning cannot be compared, instead of failing. */ wordsInstead?: boolean; /** By meaning, only what is close enough, if Reef can tell. Without, the caller judges by `farness`. */ onlyClose?: boolean };

/** Conditions besides the channel, which belongs to the viewer. Bounds that every message of a year meets are left out, because each condition slows Reef down. */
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

/** Messages are split by year, so a date range can skip whole namespaces. Years without a message that this person may find are not asked. */
function namespacesFor({ db, channelIds }: Viewer, scope: SearchScope, { from, to }: SearchFilters): string[] {
  if (scope !== "messages") return [singleNamespace[scope]];
  const first = from ? new Date(from).getUTCFullYear() : 0;
  const last = to ? new Date(Date.parse(dayAfter(to)) - 1).getUTCFullYear() : Infinity;
  return store.yearsIn(db, channelIds).filter(year => Number(year) >= first && Number(year) <= last).map(messageNamespace);
}

/** Namespaces that one search asks at the same time. SHOAL_FAN_OUT changes it. */
const askedTogether = 3;

/**
 * Runs work for every namespace, a few at a time. Next to a neural model this saves the waiting for the provider once per year. With
 * the local model the queries go to Reef one after the other anyway, see `inLine` in reef.ts, and it makes no difference.
 * One request cannot read several namespaces, so each year is a request of its own.
 */
async function fanOut<T>(calls: ReefCall[], namespaces: string[], work: (namespace: string, index: number, calls: ReefCall[]) => Promise<T>): Promise<T[]> {
  const width = Math.max(1, Number(process.env.SHOAL_FAN_OUT) || askedTogether);
  const results: T[] = [];
  for (let i = 0; i < namespaces.length; i += width) results.push(...await sideBySide(calls, namespaces.slice(i, i + width), (namespace, index, own) => work(namespace, i + index, own)));
  return results;
}

/** `rows` are the matches to count and to sort by time. `capped` means that there may be more. */
interface Matches {
  ranked: Ranked[]; rows: Match[]; capped: boolean;
  /** Whether the nearest rows by meaning are among them, related or not. */
  neighbours: boolean;
  /** Vector distances of a neural model by row id. */
  distances: Map<string, number>;
  /** Why only words were matched. */
  degraded: Degraded | null;
  /** The places and points that decided the order. */
  why: (id: string) => Pick<Why, "wordPlace" | "meaningPlace" | "within" | "fusedBy" | "points">;
  /** How rare the words are in what this person can read. */
  rarity: Rarity;
}

/** The matches of one namespace. `fused` is the order in which Reef put the best ones, when it had two to combine. */
interface Ranking { BM25: Match[]; ANN: Match[]; fused?: Match[] }

/** Rows of the same thread or document, of which a list shows the best one. */
const sameThing = (scope: SearchScope, request: Pick<SearchRequest, "onePerThread">): string | undefined =>
  scope === "documents" ? "document_id" : scope === "messages" && request.onePerThread ? "conversation_id" : undefined;

const limitPer = (limit: number, attribute: string | undefined): Query["limit"] => attribute ? { total: limit, per: { attributes: [attribute], limit: 1 } } : limit;

/** What the ranking compares with the texts: the words, and those inside phrases and other conditions. */
const textOf = (request: Pick<FilteredRequest, "query" | "conditions">): string => rankedText(request.query, request.conditions);

/** Why Reef could not compare meaning, or null for any other error. A 429 is either the provider's or Reef's own, and only the text tells. */
function reasonOf(error: unknown): Degraded | null {
  if (!(error instanceof APIError)) return null;
  if (error.status === 502) return { reason: "embedding_failed" };
  return error.status === 429 ? { reason: /model provider/i.test(error.message) ? "embedding_busy" : "index_busy" } : null;
}

const wordsQuery = (scope: SearchScope, words: string[]): Query => ({ rank_by: [textAttribute[scope], "BM25", words.join(" ")], limit: textMatches, include_attributes: false });

/** The matches by words, best first. With conditions such as a phrase only the texts that meet them, and the words decide the order. */
async function matchWords(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespace: string, request: FilteredRequest, text: string): Promise<WordMatches> {
  const filters = filtersFor(scope, namespace, request);
  const keep = (row: Match["row"]) => filters.every(filter => meets(row, filter));
  const { matches, frequencies } = await matchByWords(calls, viewer, scope, namespace, wordsOf(text), asked => wordsQuery(scope, asked), keep);
  const { conditions } = request;
  if (!hasConditions(conditions)) return { matches, frequencies };
  const checks = conditionFilters(textAttribute[scope], conditions);
  const time = timeAttribute[scope];
  // Leaving something out does not make other texts match.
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

/**
 * Reef's local embedding counts words, so rows without a shared word all tie at the largest distance and Reef then reads the whole
 * namespace. Ranking only the text matches gives the same neighbours without those ties.
 */
const ranksOnlyMatches = (request: FilteredRequest): boolean => usesLocalEmbeddings() || requiresText(request.conditions);

/** Conditions that Reef can only check by reading texts. */
const readsTexts = (filter: Filter): boolean => filter[0] === "And" || filter[0] === "Or" ? (filter[1] as Filter[]).some(readsTexts)
  : filter[0] === "Not" ? readsTexts(filter[1] as Filter) : ["Regex", "Glob", "IGlob", "Fuzzy"].includes(String(filter[1]));

/** The words that a text is searched by. Question words match thousands of messages, blur the ranking and cost time. */
const wordsOf = (text: string): string[] => { const words = searchWords(text); return words.length || !text ? words : plainWords(text); };

/**
 * The texts that match a search by words, as conditions for a Reef that finds them in its index. Then only the page and the counts are
 * loaded, not all matches. Null when the matches have to be known one by one: when they are ranked, or compared by meaning.
 */
async function asCondition(scope: SearchScope, request: FilteredRequest, text: string): Promise<Filter[] | null> {
  const { conditions } = request;
  if (!text && !hasConditions(conditions)) return null;
  if (!(await capabilities()).fromIndex) return null;
  if (text && (request.mode === "semantic" || (request.mode === "hybrid" && !usesLocalEmbeddings()))) return null;
  const checks = hasConditions(conditions) ? conditionFilters(textAttribute[scope], conditions) : [];
  // The words only rank next to something that has to be in a text.
  const words = text && !requiresText(conditions) ? [[textAttribute[scope], "ContainsAnyToken", wordsOf(text).join(" ")] as Filter] : [];
  return checks.some(readsTexts) ? null : [...words, ...checks];
}

/** Whether a list by time leaves out what matches several words badly. */
const hasCutoff = (request: FilteredRequest, text: string): boolean => termsOf(text).length > 1 && !requiresText(request.conditions);

/** The rankings of one namespace for each requested method. `toFuse` is how many of the matches Reef fuses with the local vectors. */
async function rankNamespace(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespace: string, request: FilteredRequest, text: string, provider: { degraded: Degraded | null }, divided: boolean, { matches }: WordMatches, toFuse: number): Promise<Ranking> {
  const attribute = textAttribute[scope];
  // Next to a text ranking the number of neighbours stays the same on every page. Otherwise later pages would rank differently.
  const wanted = request.mode === "semantic" ? Math.min(Math.max(semanticMatches, (request.offset ?? 0) + (request.limit ?? 20)), mostNeighbours) : semanticMatches;
  const ann = (limit: number, filters: Filter[]): Query => ({ rank_by: [attribute, "ANN", ["Embed", text]], limit, filters: allOf(filters), include_attributes: false });

  if (request.mode === "text" || !text) return { BM25: matches, ANN: [] };
  const local = usesLocalEmbeddings();
  const onlyMatches = ranksOnlyMatches(request);
  if (onlyMatches && !matches.length) return { BM25: [], ANN: [] };
  const BM25 = request.mode === "hybrid" ? matches : [];
  const among = onlyIds(matches.slice(0, orderedAgain).map(({ id }) => id));
  if (local && request.mode === "hybrid") {
    // Sorting by time or with boosts uses the matches by words.
    if (request.sort !== "relevance") return { BM25, ANN: [] };
    // Reef would fuse the open and the encrypted part apart, and the first of a small part is no better than the tenth of a large one.
    if (divided) return { BM25, ANN: matchesOf(await scopedQuery(calls, viewer, namespace, [ann(orderedAgain, [among])])) };
    if (!toFuse) return { BM25, ANN: [], fused: [] };
    toFuse = await idsAtOnce(viewer, namespace, toFuse);
    const first = matches.slice(0, toFuse);
    const candidates = onlyIds(first.map(({ id }) => id));
    // BM25 in Reef would count the texts of channels that this person cannot read, so the order by words is sent along as it is.
    const again: Query = { rank_by: orderExpression(first.map(({ id }) => id)), limit: toFuse, filters: candidates, include_attributes: false };
    const fused = await scopedFusion(calls, viewer, namespace, [again, ann(toFuse, [candidates])], { weights: [1, localNeighbourWeight], limit: toFuse, onePer: sameThing(scope, request) });
    return { BM25, ANN: [], fused: withWaiting(fused, matches, first.filter(({ id }) => isWaiting(viewer, namespace, id))) };
  }
  if (local) return { BM25, ANN: matchesOf(await scopedQuery(calls, viewer, namespace, [ann(Math.max(wanted, orderedAgain), [among])])) };
  const withVectors = readingWithVectors(viewer);
  if (!withVectors.channelIds.length) provider.degraded = { reason: "private_channels" };
  // After a failure nobody waits for the provider again in every other year.
  if (provider.degraded) return { BM25, ANN: [] };
  // An extension of Reef, which the types of the SDK do not know.
  const limited = request.onlyClose && (await capabilities()).maxDistance ? { max_distance: closeDistance[scope] } : {};
  const left = leavesOut(request.conditions) ? exclusionFilters(attribute, request.conditions.without!) : [];
  try {
    return { BM25, ANN: matchesOf(await scopedQuery(calls, withVectors, namespace, [{ ...ann(wanted, onlyMatches ? [among] : [...filtersFor(scope, namespace, request), ...left]), ...limited }])) };
  } catch (error) {
    // Matching words needs no provider.
    const reason = reasonOf(error);
    if (!reason || (request.mode === "semantic" && !request.wordsInstead)) throw error;
    provider.degraded = reason;
    return { BM25, ANN: [] };
  }
}

/** Puts the matches that Reef could not fuse, because their write waits, before the first that matches the words less. */
function withWaiting(fused: Match[], matches: Match[], waiting: Match[]): Match[] {
  if (!waiting.length) return fused;
  const byWords = new Map(matches.map(({ id, score }) => [id, score]));
  const result = [...fused];
  for (const match of waiting) {
    const place = result.findIndex(({ id }) => (byWords.get(id) ?? 0) < match.score);
    // The score next to it, so that `secondPlace` reads nothing out of it.
    result.splice(place < 0 ? result.length : place, 0, { ...match, score: 0 });
  }
  return result;
}

const placesOf = (list: { id: string }[]) => new Map(list.map(({ id }, index) => [id, index + 1]));
/** The year of a namespace of messages. The others are not divided. */
const yearOf = (namespace: string) => namespace.match(/-(\d{4})$/)?.[1] ?? null;

/** In a year with fewer readable messages, one message more changes how rare a word is. */
const smallYear = 1_000;

/**
 * Makes the scores of a year with few messages comparable. BM25 counts how rare a word is in its own namespace, so in the first weeks of
 * a year, when every word is in one of three messages, the best match of all would get less than any match of the years before. Larger
 * years keep their scores: with one rarity for all of them, the source was first for 34 of 103 questions instead of 40.
 */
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

/** Ranks every namespace and combines the methods. */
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
    // Neighbours have no natural cutoff. When sorting by time next to a text ranking they would only add noise.
    return request.mode === "semantic" && text ? ANN : severalWords ? BM25.filter(item => item.score >= bestScore * timeSortCutoff) : BM25;
  };
  // A neural model always returns its nearest rows, related or not, so counting them would not count matches.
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
  // Weights that differ from match to match are not possible in Reef's fusion, so next to a neural model Shoal does it.
  const ranked = fuse([textRanking, neighbours], usesLocalEmbeddings() || !neighbours.length ? [1, localNeighbourWeight] : [coverageOf(db, scope, textRanking, text), 1]);
  if (!isBoosted(request.sort)) return { ...found, ranked, why: places };
  return { ...found, ...await boosted(calls, viewer, scope, namespaces, request, { found, ranked: neighbours.length ? ranked : textRanking, places }) };
}

/** Joins the years that Reef fused one by one. Their fused scores only tell places, so the scores by words say which year has the better match. */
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

/** Orders the best matches of every namespace by the sum of their match and the boosts. Those sums compare across years. */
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

/** What each text match counts next to neighbours of a neural model. */
function coverageOf(db: DatabaseSync, scope: SearchScope, matches: Ranked[], query: string): (id: string) => number {
  const texts = store.indexedTexts(db, scope, matches.slice(0, comparedMatches).map(match => match.id));
  const oneWord = 1 / Math.max(1, termsOf(query).length);
  return id => Math.max(oneWord, texts.has(id) ? wordShare(query, texts.get(id)!) : 0) ** coveragePower;
}

const onlyIds = (ids: string[]): Filter => ["id", "In", ids];

/** What a list is made of, once per thread or document where only one result of each is wanted. */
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

/** Matches by time, ties by id like in Reef. */
function matchesByTime(scope: SearchScope, { rows }: Matches, direction: "asc" | "desc"): Ranked[] {
  const time = timeAttribute[scope];
  return mergeByScore([rows.map(({ id, row }) => ({ id, score: Date.parse(String(row[time])) }))], direction === "asc" ? "lowest" : "highest");
}

/**
 * Rows by time without a text, beginning after a position. Years come one after the other, and the ones behind the page are not asked.
 * Results per thread need all years from the start, because a thread can go on in the next one.
 */
async function pageByTime(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespaces: string[], request: FilteredRequest, direction: "asc" | "desc", after: Extract<Position, { id: string }> | null, count: number): Promise<Ranked[]> {
  const time = timeAttribute[scope];
  const found: Ranked[] = [];
  for (const namespace of direction === "desc" ? [...namespaces].reverse() : namespaces) {
    if (found.length >= count) break;
    const year = scope === "messages" ? yearOf(namespace) : null;
    if (after && year && (direction === "desc" ? year > after.ts.slice(0, 4) : year < after.ts.slice(0, 4))) continue;
    const before = direction === "desc" ? "Lt" : "Gt";
    const rest: Filter[] = after ? [[time, direction === "desc" ? "Lte" : "Gte", after.ts], ["Or", [[time, before, after.ts], ["id", "Gt", after.id]]]] : [];
    const rows = matchesOf(await scopedQuery(calls, viewer, namespace, [{
      rank_by: [[time, direction], ["id", "asc"]] as unknown as Query["rank_by"], limit: limitPer(count + spareRows, sameThing(scope, request)), filters: allOf([...filtersFor(scope, namespace, request), ...rest]), include_attributes: false,
    }]));
    found.push(...rows.map(({ id }) => ({ id, score: 0 })));
  }
  return found;
}

/** Without a text, "decisions first" is the sum of the boosts alone. */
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

/** Which namespace a row is in. */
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

/** Lets a model of Reef compare the first results with the query once more. Results that it scores the same keep their order. */
async function rerank(calls: ReefCall[], viewer: Viewer, scope: SearchScope, ranked: Ranked[], text: string): Promise<Reranked> {
  const first = ranked.slice(0, rerankedResults);
  const scores = new Map<string, number>();
  const before = calls.length;
  for (const [namespace, ids] of namespacesOf(viewer, scope, first.map(({ id }) => id))) {
    const query: Query = { rank_by: [timeAttribute[scope], "desc"], limit: ids.length, filters: onlyIds(ids) };
    for (const { id, score } of await scopedRerank(calls, viewer, namespace, query, { model: rerankModel, query: text, attribute: textAttribute[scope] })) scores.set(id, score);
  }
  const places = placesOf(first);
  // The model cannot see a row whose write waits. It stays behind the one that was before it.
  let last = Math.max(0, ...scores.values());
  for (const { id } of first) { if (!scores.has(id)) scores.set(id, last); last = scores.get(id)!; }
  return {
    ranked: [...first.sort((a, b) => (scores.get(b.id) ?? 0) - (scores.get(a.id) ?? 0) || places.get(a.id)! - places.get(b.id)!), ...ranked.slice(rerankedResults)],
    ms: Math.round(calls.slice(before).reduce((sum, call) => sum + call.clientMs, 0) * 10) / 10,
    from: new Map([...scores].map(([id, score]) => [id, { from: places.get(id)!, score }])),
  };
}

/**
 * A count by a text condition comes from Reef alone, so nobody sees which rows it counted. When one of its groups is from a channel that the
 * person cannot read, Reef did not keep to the filter, and its other groups are not believed either. `ask` passes that on, and `of` is
 * then null, so that the caller counts rows that the app database knows. Without a text condition the groups are only filtered.
 */
function trust(request: CountedFilters) {
  let isBroken = false;
  return {
    ask: (calls: ReefCall[], viewer: Viewer, namespace: string, queries: Query[]) => scopedQuery(calls, viewer, namespace, queries, undefined, () => { isBroken = true; }),
    of: <T>(count: T): T | null => isBroken && request.matching ? null : count,
  };
}

/** Further matches in the thread of each message, and how many threads there are. Null when Reef's counts cannot be trusted, see `trust`. */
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
        // All threads with a match, so that one that goes on in the next year is one thread.
        const [all] = await ask(calls, viewer, namespace, [{ aggregate_by: { count: ["Count"] }, group_by: ["channel_id", "conversation_id"], limit: mostRows, filters: allOf(filters) }]);
        const groups = all?.aggregation_groups ?? [];
        if (groups.length < mostRows) {
          for (const group of groups) { found.add(String(group.conversation_id)); add(group); }
          return;
        }
      }
      // Both say the channel, so that the second check can tell whose counts they are.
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

/** Matches as groups of one. Several passages of a document count once. */
function groupsOf(scope: SearchScope, { rows }: Matches): Group[] {
  const found = scope === "documents" ? new Map(rows.map(item => [item.row.document_id, item])).values() : rows;
  return [...found].map(({ row }) => ({ ...row, count: 1 }));
}

/**
 * Counts the rows that meet the filters per combination of attributes, one aggregation query per grouping, in every namespace.
 * The channel is part of every grouping, because a count can only be checked against the permissions when it says where it is from.
 * Null when Reef's counts cannot be trusted, see `trust`.
 */
async function countGroups(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespaces: string[], request: CountedFilters, groupings: string[][]): Promise<Group[] | null> {
  const { ask, of } = trust(request);
  const aggregate: Query["aggregate_by"] = { count: scope === "documents" ? ["CountDistinct", "document_id"] : ["Count"] };
  const groups = await fanOut(calls, namespaces, async (namespace, _, calls) => {
    const filters = allOf(filtersFor(scope, namespace, request));
    const results = await ask(calls, viewer, namespace, groupings.map(group => ({ aggregate_by: aggregate, group_by: [...new Set(["channel_id", ...group])], limit: 10_000, filters })));
    // Each grouping counts all rows, so only the first may count them by channel.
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

/** The names of values. Undefined for values that the app does not know, which are not shown. */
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

/**
 * Counts by channel, author, year, month and kind, and the number of matches. The counts of a field ignore the choice made in that
 * field, so that another value can be added to it. Reef has no such option, so every chosen field is counted once more, or searched once
 * more where Reef cannot count matches quickly. Null when Reef's counts cannot be trusted. With `byRows` it is not asked to count matches.
 */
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
  // Every grouping reads all rows, so fields share one. All four together could exceed the 10,000 groups Reef returns.
  const groups = matches ? groupsOf(scope, matches) : await countGroups(calls, viewer, scope, namespaces, request, only ? [[attributes[0]![1]]] : [[authorAttribute[scope]], ["month", ...(kind ? [kind] : [])]]);
  if (!groups) return null;
  const labels = labelsOf(db);
  return attributes.map(([field, attribute]) => {
    const counts = sumBy(groups, attribute, field === "year" ? month => month.slice(0, 4) : undefined);
    const values = [...counts].flatMap(([value, count]) => { const label = labels[field](value); return label === undefined ? [] : [{ value, label, count }]; });
    return { field, values: values.sort((a, b) => field === "year" ? b.value.localeCompare(a.value) : field === "month" ? a.value.localeCompare(b.value) : b.count - a.count || a.label.localeCompare(b.label)) };
  });
}

/** A snippet runs on one line, where headings would read as part of the next sentence. The title is shown above it. */
function headingsIn(title: string, passage: string): Range[] {
  const start = title.length + 2;
  return [[0, start], ...[...passage.matchAll(/^#+ .*\n*/gm)].map((match): Range => [start + match.index, start + match.index + match[0].length])];
}

const replacedOnly = (record: MemoryRecord | undefined): Pick<SearchHit, "replaced"> => record?.status === "superseded" ? { replaced: true } : {};

interface HitDetails { distances: Map<string, number>; marker: Marker; extra: (id: string) => Pick<SearchHit, "why" | "moreInThread" | "weak"> }

/** Loads the rows behind the ids of a page from the app database and turns them into hits, in order. */
function toHits(db: DatabaseSync, viewer: Viewer, scope: SearchScope, page: Ranked[], { distances, marker, extra }: HitDetails): SearchHit[] {
  const readable = readableNow(viewer);
  const names = store.channelNames(db);
  const people = new Map(store.people(db).map(person => [person.id, person.name]));
  const hits: SearchHit[] = [];
  const add = (row: string, hit: Omit<SearchHit, "scope" | "distance">) => { if (readable.has(hit.channelId)) hits.push({ scope, distance: distances.get(row) ?? null, ...hit, ...extra(row) }); };

  const ids = page.map(item => item.id);
  if (scope === "documents") {
    // Several chunks of a document can match, and the page has the best one of each.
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
      // The index has the topic in front of the statement. The page shows it as the title.
      if (r) add(id, { id, score, title: r.topic, snippet: marker.snippet(id, `${r.topic}: ${r.statement}`, [[0, r.topic.length + 2]]), channelId: r.channelId, authorId: r.ownerId, ts: r.ts, threadId: r.threadId, kind: r.kind, ...replacedOnly(r) });
    }
  }
  return hits;
}

/** The words of a text that also occur in another, as somebody typed them. */
function wordsFound(typed: string, text: string): string[] {
  const present = stemsIn(text);
  return termsOf(typed).filter(word => present.has(stem(word)));
}

/** Reef allows one wrong letter from six letters on. Shorter words must occur as they are. */
const oneWrongLetter = { case_sensitive: false, max_edit_distance: [{ min_query_chars: 4, distance: 0 }, { min_query_chars: 6, distance: 1 }] };

/**
 * The query with words that people really used: "calibraton" becomes "calibration" and "barome" becomes "barometer".
 * The Fuzzy filter reads every row, so this only runs when nothing was found, and learns the words from the newest year only.
 * With `unknown` only those words are looked up and replaced, because the others were found.
 */
async function correctSpelling(calls: ReefCall[], db: DatabaseSync, viewer: Viewer, scope: SearchScope, namespaces: string[], request: FilteredRequest, text: string, unknown?: string[]): Promise<string | null> {
  const attribute = textAttribute[scope];
  const words = (unknown ?? termsOf(text)).slice(0, 6);
  const alike = words.filter(word => word.length >= 4).map((word): Filter => [attribute, "Fuzzy", word, oneWrongLetter]);
  const namespace = namespaces.at(-1);
  if (!alike.length || !namespace) return null;
  const found = matchesOf(await scopedQuery(calls, viewer, namespace, [{
    rank_by: [timeAttribute[scope], "desc"], limit: 200, filters: allOf([...filtersFor(scope, namespace, request), alike.length > 1 ? ["Or", alike] : alike[0]]), include_attributes: false,
  }]));
  // The words come from the app's own texts of rows that passed the permission check, never from the text in the index.
  const corrected = closestWords(words, [...store.indexedTexts(db, scope, found.map(({ id }) => id)).values()]);
  if (corrected.join(" ") === words.join(" ")) return null;
  return unknown ? termsOf(text).map(word => corrected[words.indexOf(word)] ?? word).join(" ") : corrected.join(" ");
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

/** The names of people, by the stems of their words. Who asks about somebody wants results that name them. */
export const namesOfPeople = (db: DatabaseSync): ReadonlySet<string> => store.unlessChanged(db, "stems of names", () => new Set(store.people(db).flatMap(({ name }) => queryWords(name).map(stem))));

/** Judges the best results only, because those are what a person sees first. */
function fitOf(db: DatabaseSync, scope: SearchScope, query: string, matches: Pick<Matches, "ranked" | "distances" | "rarity"> | null, isWeak: (text: string) => boolean): { fit: Fit; notices?: string[] } {
  if (!matches || !matches.ranked.length) return { fit: null };
  const texts = [...store.indexedTexts(db, scope, matches.ranked.slice(0, 10).map(({ id }) => id)).values()];
  if (!usesLocalEmbeddings() && texts.some(text => wordShare(query, text) === 1)) return { fit: "words" };
  if (matches.distances.size && Math.min(...matches.distances.values()) <= closeDistance[scope]) return { fit: "meaning" };
  if (!texts.every(isWeak)) return { fit: null };
  return { fit: "weak", notices: [weakNotice(query, matches.rarity, texts)] };
}

/** Results that are looked at before a search says that it found nothing. More than a page, so that it is not only the order that is bad. */
const judgedResults = 50;

/**
 * The texts of the best results when nothing speaks for any of them, or null: none is close in meaning, where vectors can tell, and none
 * has more than ordinary words of the search. Whoever asks for exact words gets only texts that have them, so those are never judged.
 * Reef splits some texts in another way, Chinese ones for example. When it found words that Shoal does not see, Shoal cannot judge.
 */
function nearestOnly(db: DatabaseSync, { scope, conditions }: FilteredRequest, text: string, matches: Matches | null): string[] | null {
  if (!matches?.ranked.length || !text || requiresText(conditions)) return null;
  if ([...matches.distances.values()].some(distance => distance <= closeDistance[scope])) return null;
  const found = store.indexedTexts(db, scope, matches.ranked.slice(0, judgedResults).map(({ id }) => id));
  if ([...found].some(([id, one]) => matches.why(id).wordPlace !== null && !wordShare(text, one))) return null;
  const texts = [...found.values()];
  return onlyNearest(text, matches.rarity, namesOfPeople(db), texts) ? texts : null;
}

/**
 * `facets` counts the matches per filter value. `correct` looks for similar words when nothing matches. `wordsInstead` answers a
 * semantic search with word matches when meaning cannot be compared. Without it such a search fails, for callers that need distances.
 */
export interface SearchOptions {
  facets: boolean; correct: boolean; wordsInstead?: boolean;
  /** Adds what the search page shows: marks that Reef made, and why each result is where it is. */
  forPage?: boolean;
  /** Is told how rare the words of the search are, for callers that judge texts themselves. */
  onRarity?: (rarity: Rarity) => void;
  /** What happens to results that nothing speaks for. Without it only the first ten are judged, and all results are returned. */
  nearest?: "withhold" | "mark";
}

/** On the global object, because Next.js loads this module once per bundle. */
const running = globalThis as { shoalSearches?: number };
/**
 * With more searches than this at a time, Shoal marks the words itself. The released Reef reads a whole namespace to mark one row, which
 * takes longer than finding the results, and everybody else would wait for it. A newer one needs only milliseconds, but for each year,
 * which is a quarter of the work of a search by words.
 */
const markedByReef = 2;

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
  // Without a text nothing is relevant, so the newest come first.
  const byTime = byTimeOnly(request) || (!text && request.sort !== "decisions");
  const direction = request.sort === "oldest" ? "asc" : "desc";
  // One more than the page holds tells whether another page follows, also when this one ends with a year.
  const listed = async () => onlyFirst(reader, scope, request, await pageByTime(calls, reader, scope, namespaces, request, direction, after, offset + limit + 1));
  /** Either all matches, or a condition for them and the rows up to the end of the page. */
  const look = async (): Promise<{ matches: Matches | null; rows: Ranked[] | null }> => {
    if (!text && !conditional) return { matches: null, rows: null };
    const matching = byTime && !onRarity && !hasCutoff(request, text) ? await asCondition(scope, request, text) : null;
    request = { ...request, matching: matching ?? undefined };
    return matching ? { matches: null, rows: await listed() } : { matches: await findMatches(calls, db, reader, scope, namespaces, request, text), rows: null };
  };
  let { matches, rows } = await look();
  // A later page can be empty although there are matches.
  const isEmpty = matches ? !matches.ranked.length : rows !== null && !rows.length && ((!after && !offset) || !(await pageByTime(calls, reader, scope, namespaces, request, direction, null, 1)).length);
  // Somebody who asks for exact words does not want similar ones.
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
      // Every rare word resembles another one. It was a mistake only if something speaks for the results then.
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
  // The counts of chosen filters search again and must match the results.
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
  const again = request.rerank && matches && text && request.sort === "relevance" && ranked.length ? await rerank(calls, reader, scope, ranked, text) : null;
  if (again) ranked = again.ranked;

  // Matches are all known, so the page is cut out of them. Without a text the list already begins after the cursor.
  const at = after && matches && byTime ? ranked.findIndex(({ id, score }) => isAfter(id, score, after, direction)) : offset;
  const start = at < 0 ? ranked.length : at;
  const page = ranked.slice(start, start + limit);
  const ids = page.map(({ id }) => id);

  // A list of matches ends at 10,000. A Reef that counts from its index knows how many there are beyond.
  const beyond = withFacets && matches?.capped && !matches.neighbours && !(byTime && hasCutoff(request, text)) ? await asCondition(scope, { ...request, mode: "text" }, text) : null;
  /** What was counted: these matches, or everything that Reef counted by itself. */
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
  // Whoever asks for exact words gets only texts that have them. Next to a distance, words alone do not make a result weak.
  const isJudged = matches && text && !requiresText(request.conditions);
  const evidence = isJudged ? evidenceFor(text, matches!.rarity, namesOfPeople(db)) : null;
  const isWeak = (one: string): boolean => evidence !== null && evidence(one).isWeak;
  const isFar = (id: string): boolean => (matches?.distances.get(id) ?? Infinity) > closeDistance[scope];
  const extra = (id: string): Pick<SearchHit, "why" | "moreInThread" | "weak"> => ({
    ...(isFar(id) && isWeak(texts.get(id) ?? "") ? { weak: true as const } : {}),
    ...(perThread ? { moreInThread: perThread.inThread.get(id) ?? 0 } : {}),
    // By time there is nothing to explain.
    ...(forPage && why && !byTime ? { why: { words: wordsFound(text, texts.get(id) ?? ""), ...why(id), reranked: again?.from.get(id) ?? null } } : {}),
  });
  const hits = toHits(db, reader, scope, page, { distances: matches?.distances ?? new Map(), marker, extra });
  return {
    hits, degraded, ...(unsupported ? { fit: "weak" as const, notices: [weakNotice(text, matches!.rarity, unsupported.slice(0, 10))] } : requiresText(request.conditions) && !matches?.distances.size ? { fit: null } : fitOf(db, scope, text, matches ?? (rows ? { ranked, distances: new Map(), rarity: { frequencies: new Map(), texts: 0 } } : null), isWeak)), total: counted && !basis?.capped ? counted.total : null, facets: counted?.facets ?? [], correctedQuery: corrected,
    threads: perThread && !matches?.capped && !basis?.capped ? perThread.threads : null, highlightedBy: marker.by, rerankMs: again?.ms ?? null,
    nextCursor: ranked.length > start + limit ? nextCursor(reader, scope, page.at(-1), byTime && !request.onePerThread, start + limit) : null,
    reef: calls, tookMs: Math.round(performance.now() - started),
  };
}

/** Lists by time go on after their last row, so that new messages do not shift them. Others go on after a number of results. */
function nextCursor(viewer: Viewer, scope: SearchScope, last: Ranked | undefined, byTime: boolean, offset: number): string | null {
  if (!last || !byTime) return offset < textMatches ? cursorFor({ offset }) : null;
  const ts = store.indexedFacts(viewer.db, scope, [last.id]).get(last.id)?.[timeAttribute[scope]];
  // All passages of a document have the same time, and "~" comes after each of them.
  return ts ? cursorFor({ ts: new Date(String(ts)).toISOString(), id: scope === "documents" ? `${last.id.split("-")[0]}-~` : last.id }) : null;
}

const nothing: SearchResponse = { hits: [], total: 0, facets: [], correctedQuery: null, fit: null, degraded: null, reef: [], tookMs: 0 };

/** A search as somebody typed it, with operators. Results that nothing speaks for are left out, unless the request asks for the nearest ones. */
export async function searchTyped(db: DatabaseSync, viewer: Viewer, original: SearchRequest & Pick<SearchFilters, "statuses">, given: SearchOptions): Promise<SearchResponse> {
  const options: SearchOptions = { ...given, nearest: original.nearest ? "mark" : "withhold" };
  let read = understand(db, viewer, original);
  let answer = read.impossible ? nothing : await search(db, viewer, read.request, options);
  // "E1042" was taken for a name because of its shape. If nothing contains it, its parts are better than nothing.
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

/** Message counts per channel, author, month, year or kind. With a query, only messages that match its words well count. */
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
