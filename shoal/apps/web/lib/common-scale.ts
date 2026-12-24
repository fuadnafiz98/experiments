/**
 * Matches by words that can be compared although they lie in two namespaces. BM25 counts how rare a word is in its own namespace, so
 * the scores of the few encrypted private messages say nothing next to those of the many public ones. Reef cannot count over both.
 * It is asked for each word by itself, which tells what contains the word. Shoal then computes the same formula over everything that
 * this person can read.
 */
import type { Id, ReefCall, SearchScope } from "./contract";
import { stem } from "./highlight";
import { routeOf } from "./routing";
import { type Match, matchesOf, type Query, scopedQuery, type Viewer } from "./scoped";
import * as store from "./store";

/** Reef's own values. */
const saturation = 1.2;
const lengthWeight = 0.75;
/** The words that Reef leaves out of its index. A search leaves out more, but the length of a text is measured without these. */
const notIndexed = new Set("a an and are as at be but by for if in into is it no not of on or such that the their then there these they this to was will with".split(" "));
/** Reef accepts at most 16 queries in one request. */
const wordsPerRequest = 16;

/** Whether a search of this person reads the open and the encrypted part of a namespace. */
export function readsTwoParts(viewer: Viewer, namespace: string): boolean {
  if (!routeOf(viewer.db, namespace).sealed) return false;
  const open = store.publicChannelIds(viewer.db);
  return viewer.channelIds.some(id => open.has(id)) && viewer.channelIds.some(id => !open.has(id));
}

/** The rows that contain any of the words, best first. `queryFor` makes the BM25 query for one word. */
export async function matchOnOneScale(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespace: string, words: string[], queryFor: (word: string) => Query): Promise<Match[]> {
  const different = [...new Map(words.map(word => [stem(word.toLowerCase()), word])).values()];
  const lists: Match[][] = [];
  for (let i = 0; i < different.length; i += wordsPerRequest) {
    lists.push(...(await scopedQuery(calls, viewer, namespace, different.slice(i, i + wordsPerRequest).map(queryFor))).map(result => matchesOf([result])));
  }
  const found = new Map(lists.flat().map(match => [match.id, match]));
  const texts = store.indexedTexts(viewer.db, scope, [...found.keys()]);
  const scores = scoreTexts(different.map((word, index) => ({ word, ids: lists[index]!.map(({ id }) => id) })), texts, store.textStatistics(viewer.db, scope, namespace, viewer.channelIds));
  return [...found.values()].map(match => ({ ...match, score: scores.get(match.id) ?? 0 })).sort((a, b) => b.score - a.score || (a.id < b.id ? -1 : 1));
}

/**
 * BM25. `ids` are the texts that contain a word, and the statistics are those of all texts, with or without it. Reef measures a text in
 * words without the most common ones. Nobody counted those of all texts, so their share is taken from the texts at hand.
 */
export function scoreTexts(found: { word: string; ids: Id[] }[], texts: ReadonlyMap<Id, string>, { rows, meanLength }: store.TextStatistics): Map<Id, number> {
  const wordsOf = new Map([...texts].map(([id, text]) => [id, (text.toLowerCase().match(/[\p{L}\p{N}]+(?:[._'’:][\p{L}\p{N}]+)*/gu) ?? []).filter(word => !notIndexed.has(word)).map(stem)]));
  const letters = [...texts.values()].reduce((sum, text) => sum + text.length, 0);
  const meanWords = letters ? meanLength * [...wordsOf.values()].reduce((sum, words) => sum + words.length, 0) / letters : 0;
  const scores = new Map<Id, number>();
  for (const { word, ids } of found) {
    const wanted = stem(word.toLowerCase());
    const rarity = Math.log1p((Math.max(rows, ids.length) - ids.length + 0.5) / (ids.length + 0.5));
    for (const id of ids) {
      const words = wordsOf.get(id) ?? [];
      // Reef found the word, perhaps in a form that Shoal's lighter stemmer does not recognise.
      const times = Math.max(1, words.filter(other => other === wanted).length);
      const length = meanWords ? words.length / meanWords : 1;
      scores.set(id, (scores.get(id) ?? 0) + rarity * times * (saturation + 1) / (times + saturation * (1 - lengthWeight + lengthWeight * length)));
    }
  }
  return scores;
}
