/**
 * Whether results say something about a search or only share ordinary words with it. A word weighs as much as it is rare in what this
 * person can read, like in BM25, and one that nobody used weighs most. Results get a mark. When nothing speaks for any of the best ones,
 * the search page says that nothing matching was found and shows them on request, see `onlyNearest`.
 */
import { indexedWords, stem, stemsIn, termsOf } from "./highlight";

/** In how many texts each word is, by stem, and how many texts there are. */
export interface Rarity { frequencies: ReadonlyMap<string, number>; texts: number }

/** The rarity in several namespaces together. */
export function sumOf(parts: Rarity[]): Rarity {
  const frequencies = new Map<string, number>();
  for (const part of parts) for (const [word, count] of part.frequencies) frequencies.set(word, (frequencies.get(word) ?? 0) + count);
  return { frequencies, texts: parts.reduce((sum, { texts }) => sum + texts, 0) };
}

/** With less than this share of what the words of a search weigh, a text shares only common ones. See apps/web/scripts/tune-closeness.ts. */
export const enoughWeight = 0.44;
/** A word in at least this share of all texts says nothing about a topic by itself. */
export const commonShare = 0.02;
/** Two words that are each in at most this share of all texts are no accident. */
export const rareShare = 0.005;

/** How much a word says, as in BM25. */
export const weightOf = (word: string, { frequencies, texts }: Rarity): number => {
  const found = frequencies.get(stem(word)) ?? 0;
  return Math.log1p((Math.max(texts, found) - found + 0.5) / (found + 0.5));
};

/** Numbers that name one thing: sums, versions, long numbers. A year or a small number is in many texts by chance. */
const isTelling = (word: string): boolean => /\p{N}/u.test(word) && !/^(?:\p{N}{1,2}|(?:19|20)\d\d)$/u.test(word);

/** Words in the middle of a sentence that begin with a capital, as names do. Someone who writes everything in capitals names nothing. */
function namesOf(query: string): Set<string> {
  const words = [...query.matchAll(/(^|[.!?:]\s*|\s|["“(@#])(\p{Lu}[\p{L}\p{N}]+)/gu)].filter(([, before]) => before !== "" && !/[.!?:]/.test(before!)).map(([, , word]) => word!);
  return query === query.toUpperCase() ? new Set() : new Set(words.map(word => stem(word.toLowerCase())));
}

export interface Evidence { weight: number; isWeak: boolean }

/** What speaks for a text: most of the words, a number or a name of the search, two of its words side by side, or enough weight. */
export function evidenceFor(query: string, rarity: Rarity, known: ReadonlySet<string> = new Set(), enough = enoughWeight): (text: string) => Evidence {
  const terms = termsOf(query);
  const stems = terms.map(stem);
  const weights = terms.map(term => weightOf(term, rarity));
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  const isCommon = stems.map(word => (rarity.frequencies.get(word) ?? 0) >= Math.max(2, commonShare * rarity.texts));
  const isRare = stems.map(word => (rarity.frequencies.get(word) ?? 0) <= rareShare * rarity.texts);
  const names = namesOf(query);
  // Pairs as they stand in the search, with nothing between them.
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

/** A text that has more than half of the words, all of them ordinary, still says nothing with less than this share of the weight. */
const enoughOrdinary = 0.5;
/** In a small scope a word is not ordinary because one or two texts have it. */
const fewTexts = 10;

/**
 * Whether nothing speaks for any of these texts, so that a search can say that it found nothing. Stricter than all being weak in one
 * respect: "The gateway is in the van" has two of the three words of "gateway stolen from the van", but only the ones that everybody uses.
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
/** Words that a sentence names. */
const mostNamed = 4;

/** Says why a search found nothing although texts share words with it. */
export function nothingNotice(query: string, rarity: Rarity, texts: string[]): string {
  const { missing, shared } = sharedWith(query, rarity, texts);
  if (!missing.length) return "No text has the main words of this search together.";
  return `Nothing that comes near this search has ${listed(quoted(missing.slice(0, mostNamed)), "or")}.${shared.length ? ` The nearest results only share ${listed(quoted(shared.slice(-mostNamed)), "or")} with it.` : ""}`;
}

/** The words of a search that none of the texts has and those that one has, rare ones first. */
function sharedWith(query: string, rarity: Rarity, texts: string[]): { missing: string[]; shared: string[] } {
  const present = new Set(texts.flatMap(text => [...stemsIn(text)]));
  const terms = termsOf(query).sort((a, b) => weightOf(b, rarity) - weightOf(a, rarity));
  return { missing: terms.filter(term => !present.has(stem(term))), shared: terms.filter(term => present.has(stem(term))) };
}

/** Says which words nothing on the page has, and what the results have in common with the search instead. */
export function weakNotice(query: string, rarity: Rarity, texts: string[]): string {
  const { missing, shared } = sharedWith(query, rarity, texts);
  const only = shared.length ? `These results only share ${listed(quoted(shared.slice(-mostNamed)), "or")} with it` : "These results are only the nearest";
  // The words can all be there, each in another text.
  return missing.length ? `Nothing here matches ${listed(quoted(missing.slice(0, mostNamed)), "or")} from this search. ${only}, so they are probably about something else.`
    : `No result has the main words of this search together. ${only}, so they may be about something else.`;
}
