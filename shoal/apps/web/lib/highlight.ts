/**
 * Snippets with <mark> around matched words. On the search page Reef says which parts of a text matched, see `marksFor` in
 * search.ts. Without an answer from Reef, and where nobody looks at the marks, Shoal finds the words itself.
 */
const ignored = new Set((
  "a about after all an and any are around as ask at be because been before between but by can could did do does each every for from get go had has have how i if in into is it its "
  + "many me most much must my no not of on or our out over per shall should so some than that the their them then there these they this those to too under until up us use very "
  + "was we were what when where which while who whom why will with would you your"
).split(" "));

export const queryWords = (query: string): string[] =>
  [...new Set((query.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []).filter(word => !ignored.has(word)))];

/** Whether a word is so common that a search leaves it out. */
export const ignoresWord = (word: string): boolean => ignored.has(word.toLowerCase());

const withoutAccents = (word: string) => word.normalize("NFD").replace(/\p{M}/gu, "");

/** Light suffix stripping, close enough to the index's English stemmer for marking words. */
export const stem = (word: string) => word.length < 4 ? word : withoutAccents(word).replace(/(ies|ied)$/, "y").replace(/(ings?|ed|es|s|e|ly)$/, "").replace(/(.)\1$/, "$1");

/** The share of the query's words that a text contains, in any form. */
export function wordShare(query: string, text: string): number {
  const wanted = new Set(queryWords(query).map(stem));
  if (!wanted.size) return 0;
  const present = new Set(queryWords(text).map(stem));
  return [...wanted].filter(word => present.has(word)).length / wanted.size;
}

/** Replaces each word that no text contains by the one that differs in one letter or, if `complete`, continues it. The most frequent wins. */
export function closestWords(words: string[], texts: string[], { complete } = { complete: true }): string[] {
  const counts = new Map<string, number>();
  for (const word of texts.flatMap(text => text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? [])) counts.set(word, (counts.get(word) ?? 0) + 1);
  const known = [...counts].sort((a, b) => b[1] - a[1]).map(([word]) => word);
  return words.map(word => counts.has(word) || word.length < 4 ? word : (complete ? known.find(other => other.startsWith(word)) : undefined) ?? known.find(other => other.length > 2 && differsInOneLetter(word, other)) ?? word);
}

/** One letter was added, left out or replaced. */
export function differsInOneLetter(a: string, b: string): boolean {
  if (Math.abs(a.length - b.length) > 1) return false;
  let start = 0;
  while (start < a.length && a[start] === b[start]) start++;
  const [restA, restB] = [a.slice(start), b.slice(start)];
  return restA.slice(1) === restB.slice(1) || restA.slice(1) === restB || restA === restB.slice(1);
}

/** A part of a text, as positions in it. */
export type Range = [start: number, end: number];

/** Where a text contains the words of a query in any form. */
export function wordRanges(text: string, query: string): Range[] {
  const stems = new Set(queryWords(query).map(stem));
  return [...text.matchAll(/[\p{L}\p{N}]+/gu)].filter(match => stems.has(stem(match[0].toLowerCase()))).map(match => [match.index, match.index + match[0].length]);
}

export const snippet = (text: string, query: string, length = 240): string => markRanges(text, wordRanges(text, query), length);

/** The part of a text with the most of the ranges in it, and <mark> around each. */
export function markRanges(text: string, ranges: Range[], length = 240): string {
  const start = windowStart(text, ranges.map(([from]) => from), length);
  const end = Math.min(text.length, start + length);
  let result = start > 0 ? "…" : "";
  let position = start;
  for (const [from, to] of joined(text, ranges)) {
    if (from < start || to > end) continue;
    result += `${text.slice(position, from)}<mark>${text.slice(from, to)}</mark>`;
    position = to;
  }
  return result + text.slice(position, end) + (end < text.length ? "…" : "");
}

/** Sorted, without overlaps. Chinese and Japanese characters are words of their own, and neighbours read better as one mark. */
function joined(text: string, ranges: Range[]): Range[] {
  const result: Range[] = [];
  for (const [from, to] of [...ranges].sort((a, b) => a[0] - b[0] || b[1] - a[1])) {
    const last = result.at(-1);
    if (last && (from < last[1] || (from === last[1] && /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u.test(text[from] ?? "")))) last[1] = Math.max(last[1], to);
    else result.push([from, to]);
  }
  return result;
}

/** The start of the window that holds the most matches, moved back a little and onto a word boundary. */
function windowStart(text: string, matches: number[], length: number): number {
  if (text.length <= length || !matches.length) return 0;
  // The matches in order, with a window that moves along. The first of equally good places wins.
  const sorted = [...matches].sort((a, b) => a - b);
  let best = sorted[0]!;
  let most = 0;
  for (let first = 0, end = 0; first < sorted.length; first++) {
    while (end < sorted.length && sorted[end]! < sorted[first]! + length - 40) end++;
    if (end - first > most) { most = end - first; best = sorted[first]!; }
  }
  const start = Math.max(0, Math.min(best - 40, text.length - length));
  if (start === 0) return 0;
  const boundary = text.indexOf(" ", start) + 1;
  // Text without spaces has no such boundary, or one behind the match.
  return boundary > 0 && boundary <= best ? boundary : start;
}
