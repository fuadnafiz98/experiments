/**
 * The scores of matches by words. Reef finds the texts that contain a word, and Shoal computes BM25 for them over everything that this
 * person can read. Reef's own scores count how rare a word is in the whole namespace, which has two faults: messages of channels that
 * a person cannot read would move the public results and so tell how common a word is there, and scores of the few encrypted private
 * messages would say nothing next to those of the many public ones.
 */
import { capabilities } from "./capabilities";
import type { Id, ReefCall, SearchScope } from "./contract";
import { indexedWords, stem } from "./highlight";
import { indexTerms, notIndexed } from "./index-words";
import { mergeByScore } from "./rank";
import { routeOf } from "./routing";
import { type Match, mostRows, type Query, scopedChannelQueries, scopedWordQueries, type Viewer } from "./scoped";
import * as store from "./store";

/** Reef's own values. */
const saturation = 1.2;
const lengthWeight = 0.75;

/** Whether a search of this person reads the open and the encrypted part of a namespace. */
export function readsTwoParts(viewer: Viewer, namespace: string): boolean {
  if (!routeOf(viewer.db, namespace).sealed) return false;
  const open = store.publicChannelIds(viewer.db);
  return viewer.channelIds.some(id => open.has(id)) && viewer.channelIds.some(id => !open.has(id));
}

/** Rows by words, best first, and in how many texts that this person can read each word is, by its stem. */
export interface WordMatches { matches: Match[]; frequencies: Map<string, number> }

/** The rows that contain any of the words of a text. `keep` applies the other conditions to them and changes no score. */
export async function matchByWords(calls: ReefCall[], viewer: Viewer, scope: SearchScope, namespace: string, wanted: string[], queryFor: (words: string[]) => Query, keep: (row: Match["row"]) => boolean): Promise<WordMatches> {
  const { db } = viewer;
  const words = [...new Map(wanted.map(word => [stem(word.toLowerCase()), word])).values()];
  if (!words.length || !viewer.channelIds.length) return { matches: [], frequencies: new Map() };
  const statistics = store.textStatistics(db, scope, namespace, viewer.channelIds);
  // A passage of a document is long, so a plain word is in a third of them, and a list of one word makes the released Reef read them all.
  const { fromIndex } = await capabilities();
  const lists = fromIndex || (scope !== "documents" && statistics.rows <= mostRows) ? await scopedWordQueries(calls, viewer, namespace, words, queryFor) : null;
  // A full list has lost some. Which ones depends on scores of Reef, so none of it is used.
  const perWord = lists?.some(({ found: rows }) => rows.length >= mostRows) ? null : lists;
  const found = new Map((perWord ? perWord.flatMap(list => list.found) : await scopedChannelQueries(calls, viewer, namespace, queryFor(words))).map(match => [match.id, match]));
  const terms = termsById(store.indexedTexts(db, scope, [...found.keys()]));
  const byWord = perWord?.map(list => ({ word: list.word, ids: list.found.map(({ id }) => id) }))
    ?? words.map(word => { const forms = indexTerms(word); return { word, ids: [...terms].filter(([, own]) => forms.some(form => own.words.includes(form))).map(([id]) => id) }; });
  const scores = scoreTexts(byWord, terms, statistics);
  return {
    matches: mergeByScore([[...found.values()].filter(({ row }) => keep(row)).map(match => ({ ...match, score: scores.get(match.id) ?? 0 }))], "highest").slice(0, mostRows),
    frequencies: new Map(byWord.map(({ word, ids }) => [stem(word.toLowerCase()), ids.length])),
  };
}

/** The words that a text without any telling word is searched by. */
export const plainWords = (text: string): string[] => { const words = indexedWords(text).filter(word => !notIndexed.has(word)); return words.length ? words : [text]; };

/** The words of a text in their basic form, and its length in letters. */
interface Terms { words: string[]; letters: number }
export const termsById = (texts: ReadonlyMap<Id, string>): Map<Id, Terms> => new Map([...texts].map(([id, text]) => [id, { words: indexTerms(text), letters: text.length }]));

/**
 * BM25. `ids` are the texts that contain a word, and the statistics are those of all texts, with or without it. Reef measures a text in
 * words. Nobody counted those of all texts, so their share of the letters is taken from the texts at hand.
 */
export function scoreTexts(found: { word: string; ids: Id[] }[], terms: ReadonlyMap<Id, Terms>, { rows, meanLength }: store.TextStatistics): Map<Id, number> {
  let [letters, count] = [0, 0];
  for (const own of terms.values()) { letters += own.letters; count += own.words.length; }
  const meanWords = letters ? meanLength * count / letters : 0;
  const scores = new Map<Id, number>();
  for (const { word, ids } of found) {
    const forms = indexTerms(word);
    const rarity = Math.log1p((Math.max(rows, ids.length) - ids.length + 0.5) / (ids.length + 0.5));
    for (const id of ids) {
      const words = terms.get(id)?.words ?? [];
      let times = 0;
      for (const other of words) if (forms.includes(other)) times++;
      // Reef found it, so it is there.
      times = Math.max(1, times);
      const length = meanWords ? words.length / meanWords : 1;
      scores.set(id, (scores.get(id) ?? 0) + rarity * times * (saturation + 1) / (times + saturation * (1 - lengthWeight + lengthWeight * length)));
    }
  }
  return scores;
}
