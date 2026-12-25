import { indexedWords, stem, stemsIn, termsOf } from "./highlight";

/** How rare words are: in how many texts each one is, by its stem, and how many texts there are. */
export interface Rarity { frequencies: ReadonlyMap<string, number>; texts: number }

/** Adds up the rarity of words in several namespaces. */
export function sumOf(parts: Rarity[]): Rarity {
  const frequencies = new Map<string, number>();
  for (const part of parts) for (const [word, count] of part.frequencies) frequencies.set(word, (frequencies.get(word) ?? 0) + count);
  return { frequencies, texts: parts.reduce((sum, { texts }) => sum + texts, 0) };
}

/**
 * The share of the weight of a search that a text needs to count as more than weak.
 * A text below it shares only common words. Choose it with apps/web/scripts/tune-closeness.ts.
 */
export const enoughWeight = 0.44;
/** The share of all texts from which a word says nothing about a topic by itself. */
export const commonShare = 0.02;
/** The share of all texts up to which a word is rare, so that two such words in one text are no accident. */
export const rareShare = 0.005;

/** Returns how much a word says, weighted by its rarity as in BM25. */
export const weightOf = (word: string, { frequencies, texts }: Rarity): number => {
  const found = frequencies.get(stem(word)) ?? 0;
  return Math.log1p((Math.max(texts, found) - found + 0.5) / (found + 0.5));
};

const isTelling = (word: string): boolean => /\p{N}/u.test(word) && !/^(?:\p{N}{1,2}|(?:19|20)\d\d)$/u.test(word);

function namesOf(query: string): Set<string> {
  const words = [...query.matchAll(/(^|[.!?:]\s*|\s|["“(@#])(\p{Lu}[\p{L}\p{N}]+)/gu)].filter(([, before]) => before !== "" && !/[.!?:]/.test(before!)).map(([, , word]) => word!);
  return query === query.toUpperCase() ? new Set() : new Set(words.map(word => stem(word.toLowerCase())));
}

export interface Evidence { weight: number; isWeak: boolean }

/**
 * Returns a function that tells what speaks for a text as a result of the query.
 * That is most of the words, a number or a name of the search, two of its words side by side, or enough weight. A word weighs more the
 * rarer it is in what this person can read, and one that nobody used weighs most.
 */
export function evidenceFor(query: string, rarity: Rarity, known: ReadonlySet<string> = new Set(), enough = enoughWeight): (text: string) => Evidence {
  const terms = termsOf(query);
  const stems = terms.map(stem);
  const weights = terms.map(term => weightOf(term, rarity));
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  const isCommon = stems.map(word => (rarity.frequencies.get(word) ?? 0) >= Math.max(2, commonShare * rarity.texts));
  const isRare = stems.map(word => (rarity.frequencies.get(word) ?? 0) <= rareShare * rarity.texts);
  const names = namesOf(query);
  const typed = indexedWords(query).map(stem);
  const pairs = typed.slice(1).flatMap((word, index) => { const [a, b] = [stems.indexOf(typed[index]!), stems.indexOf(word)]; return a >= 0 && b >= 0 && !(isCommon[a] && isCommon[b]) ? [`${typed[index]} ${word}`] : []; });
  return text => {
    const present = stemsIn(text);
    const found = stems.map(word => present.has(word));
    const share = found.filter(Boolean).length / Math.max(1, terms.length);
    const weight = total ? weights.reduce((sum, one, index) => sum + (found[index] ? one : 0), 0) / total : 0;
    const isNamed = found.some((isThere, index) => isThere && (isTelling(terms[index]!) || names.has(stems[index]!) || known.has(stems[index]!)));
    const inOrder = pairs.length ? ` ${indexedWords(text).map(stem).join(" ")} ` : "";
    return { weight, isWeak: terms.length > 1 && share <= 1 / 2 && !isNamed && found.filter((isThere, index) => isThere && isRare[index]).length < 2 && !pairs.some(pair => inOrder.includes(` ${pair} `)) && weight < enough };
  };
}

const enoughOrdinary = 0.5;
const fewTexts = 10;

/**
 * Whether nothing speaks for any of these texts, so that a search can say that it found nothing.
 * This is stricter than all of them being weak. "The gateway is in the van" has two of the three words of "gateway stolen from the van",
 * but only the ones that everybody uses.
 */
export function onlyNearest(query: string, rarity: Rarity, known: ReadonlySet<string>, texts: string[]): boolean {
  const evidence = evidenceFor(query, rarity, known);
  const stems = termsOf(query).map(stem);
  const isOrdinary = (word: string) => (rarity.frequencies.get(word) ?? 0) >= Math.max(fewTexts, rareShare * rarity.texts);
  return stems.length > 1 && texts.length > 0 && texts.every(text => {
    const { isWeak, weight } = evidence(text);
    if (isWeak) return true;
    const present = stemsIn(text);
    const found = stems.filter(word => present.has(word));
    return found.length > stems.length / 2 && found.length < stems.length && weight < enoughOrdinary && found.every(isOrdinary);
  });
}

const listed = (words: string[], last: string): string => words.length > 1 ? `${words.slice(0, -1).join(", ")} ${last} ${words.at(-1)}` : words[0] ?? "";
const quoted = (words: string[]): string[] => words.map(word => `“${word}”`);
const mostNamed = 4;

/** Says why a search found nothing although texts share words with it. */
export function nothingNotice(query: string, rarity: Rarity, texts: string[]): string {
  const { missing, shared } = sharedWith(query, rarity, texts);
  if (!missing.length) return "No text has the main words of this search together.";
  return `Nothing that comes near this search has ${listed(quoted(missing.slice(0, mostNamed)), "or")}.${shared.length ? ` The nearest results only share ${listed(quoted(shared.slice(-mostNamed)), "or")} with it.` : ""}`;
}

function sharedWith(query: string, rarity: Rarity, texts: string[]): { missing: string[]; shared: string[] } {
  const present = new Set(texts.flatMap(text => [...stemsIn(text)]));
  const terms = termsOf(query).sort((a, b) => weightOf(b, rarity) - weightOf(a, rarity));
  return { missing: terms.filter(term => !present.has(stem(term))), shared: terms.filter(term => present.has(stem(term))) };
}

/** Says which words nothing on the page has, and what the results have in common with the search instead. */
export function weakNotice(query: string, rarity: Rarity, texts: string[]): string {
  const { missing, shared } = sharedWith(query, rarity, texts);
  const only = shared.length ? `These results only share ${listed(quoted(shared.slice(-mostNamed)), "or")} with it` : "These results are only the nearest";
  return missing.length ? `Nothing here matches ${listed(quoted(missing.slice(0, mostNamed)), "or")} from this search. ${only}, so they are probably about something else.`
    : `No result has the main words of this search together. ${only}, so they may be about something else.`;
}
