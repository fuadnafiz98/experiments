/**
 * Snippets with <mark> around matched words. Reef can highlight too, but adding a highlight to a query makes it read
 * the whole namespace, which costs more than marking the twenty rows of a page here.
 */
const ignored = new Set((
  "a about after all an and any are around as ask at be because been before between but by can could did do does each every for from get go had has have how i if in into is it its "
  + "many me most much must my no not of on or our out over per shall should so some than that the their them then there these they this those to too under until up us use very "
  + "was we were what when where which while who whom why will with would you your"
).split(" "));

export const queryWords = (query: string): string[] =>
  [...new Set((query.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []).filter(word => !ignored.has(word)))];

const withoutAccents = (word: string) => word.normalize("NFD").replace(/\p{M}/gu, "");

/** Light suffix stripping, close enough to the index's English stemmer for marking words. */
export const stem = (word: string) => word.length < 4 ? word : withoutAccents(word).replace(/(ies|ied)$/, "y").replace(/(ings?|ed|es|s|e|ly)$/, "").replace(/(.)\1$/, "$1");

/** Replaces each word that no text contains by the one that differs in one letter or continues it. The most frequent wins. */
export function closestWords(words: string[], texts: string[]): string[] {
  const counts = new Map<string, number>();
  for (const word of texts.flatMap(text => text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? [])) counts.set(word, (counts.get(word) ?? 0) + 1);
  const known = [...counts].sort((a, b) => b[1] - a[1]).map(([word]) => word);
  return words.map(word => counts.has(word) || word.length < 4 ? word : known.find(other => other.startsWith(word)) ?? known.find(other => other.length > 2 && differsInOneLetter(word, other)) ?? word);
}

/** One letter was added, left out or replaced. */
function differsInOneLetter(a: string, b: string): boolean {
  if (Math.abs(a.length - b.length) > 1) return false;
  let start = 0;
  while (start < a.length && a[start] === b[start]) start++;
  const [restA, restB] = [a.slice(start), b.slice(start)];
  return restA.slice(1) === restB.slice(1) || restA.slice(1) === restB || restA === restB.slice(1);
}

export function snippet(text: string, query: string, length = 240): string {
  const stems = new Set(queryWords(query).map(stem));
  const words = [...text.matchAll(/[\p{L}\p{N}]+/gu)].filter(match => stems.has(stem(match[0].toLowerCase())));
  const start = windowStart(text, words.map(match => match.index), length);
  const end = Math.min(text.length, start + length);
  let result = start > 0 ? "…" : "";
  let position = start;
  for (const match of words) {
    if (match.index < start || match.index + match[0].length > end) continue;
    result += `${text.slice(position, match.index)}<mark>${match[0]}</mark>`;
    position = match.index + match[0].length;
  }
  return result + text.slice(position, end) + (end < text.length ? "…" : "");
}

/** The start of the window that holds the most matches, moved back a little and onto a word boundary. */
function windowStart(text: string, matches: number[], length: number): number {
  if (text.length <= length || !matches.length) return 0;
  const density = (from: number) => matches.filter(at => at >= from && at < from + length - 40).length;
  const best = matches.reduce((a, b) => (density(b) > density(a) ? b : a));
  const start = Math.max(0, Math.min(best - 40, text.length - length));
  return start === 0 ? 0 : text.indexOf(" ", start) + 1;
}
