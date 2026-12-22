/**
 * Snippets with <mark> around matched words. Reef can highlight too, but adding a highlight to a query makes it read
 * the whole namespace, which costs more than marking the twenty rows of a page here.
 */
const ignored = new Set((
  "a about after all an and any are around as at be because been before between but by can could did do does each every for from get go had has have how i if in into is it its "
  + "many me most much must my no not of on or our out over per shall should so some than that the their them then there these they this those to too under until up us use very "
  + "was we were what when where which while who whom why will with would you your"
).split(" "));

export const queryWords = (query: string): string[] =>
  [...new Set((query.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []).filter(word => !ignored.has(word)))];

/** Light suffix stripping, close enough to the index's English stemmer for marking words. */
export const stem = (word: string) => word.length < 4 ? word : word.replace(/(ies|ied)$/, "y").replace(/(ings?|ed|es|s|e|ly)$/, "").replace(/(.)\1$/, "$1");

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
