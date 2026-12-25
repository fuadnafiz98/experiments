import { APIError } from "@turbopuffer/turbopuffer";
import type { ReefCall, SearchScope } from "./contract";
import { differsInOneLetter, markRanges, queryWords, searchWords, type Range, stem, wordRanges } from "./highlight";
import { textAttribute, timeAttribute } from "./namespaces";
import { rankedText, requiresText, type TextConditions, wildcardParts } from "./query-syntax";
import { isWaiting, scopedHighlights, type Viewer } from "./scoped";

const mostSentences = 20;
const longEnough = 6;
const markedWildcards = 8;
const oneWrongLetter = { case_sensitive: false, max_edit_distance: [{ min_query_chars: 4, distance: 0 }, { min_query_chars: longEnough, distance: 1 }] };

export interface Marker {
  by: "reef" | "app" | null;
  snippet: (id: string, indexedText: string, cuts?: Range[]) => string;
}

/** Finds the matches in a text with the app's own rules. */
export function appRanges(text: string, words: string, conditions: TextConditions = {}): Range[] {
  const prefixes = [...new Set((conditions.prefixes ?? []).map(prefix => prefix.toLowerCase()))];
  const starts = prefixes.length ? [...text.matchAll(/[\p{L}\p{N}]+/gu)].filter(([word]) => { const lower = word.toLowerCase(); return prefixes.some(prefix => lower.startsWith(prefix)); }).map((match): Range => [match.index, match.index + match[0].length]) : [];
  return [...wordRanges(text, rankedText(words, { ...conditions, patterns: [] })), ...starts, ...patternRanges(text, conditions)];
}

function patternRanges(text: string, { patterns = [] }: TextConditions): Range[] {
  const wildcards = [...new Set(patterns.filter(({ shape }) => shape === "wildcard").map(({ typed }) => typed))].slice(0, markedWildcards);
  return [...wildcards.flatMap(typed => wildcardRanges(text, typed)), ...patterns.filter(({ shape }) => shape !== "wildcard").flatMap(({ operator, value, typed }) => {
    const source = operator === "Regex" ? value.replace("(?i)", "") : typed.replace(/[\\^$.*+?()[\]{}|]/g, "\\$&");
    return [...text.matchAll(new RegExp(source, operator === "Glob" ? "g" : "gi"))].filter(([found]) => found).map((match): Range => [match.index, match.index + match[0].length]);
  })];
}

/**
 * Finds where a wildcard matches, one part after the other.
 * A regular expression is not used, because JavaScript tries every way to share a text among the stars, and a short search like
 * "a*a*a*a*b" could keep the server busy for seconds.
 */
export function wildcardRanges(text: string, typed: string, parts = wildcardParts(typed)): Range[] {
  if (parts.length === 1) return [...text.matchAll(new RegExp(parts[0]!, "gi"))].map((match): Range => [match.index, match.index + match[0].length]);
  const before = parts.slice(0, -1).map(part => new RegExp(part, "gi"));
  const rest = new RegExp(`[^]*${parts.at(-1)!}`, "giy");
  return [...text.matchAll(/\S+/g)].flatMap(({ 0: run, index }): Range[] => {
    let start = -1;
    let position = 0;
    for (const part of before) {
      part.lastIndex = position;
      const found = part.exec(run);
      if (!found) return [];
      if (start < 0) start = found.index;
      position = part.lastIndex;
    }
    rest.lastIndex = position;
    return rest.test(run) ? [[index + start, index + rest.lastIndex]] : [];
  });
}

/** Removes the parts of a text that are not shown, and moves the ranges to their new places. */
export function withoutCuts(text: string, ranges: Range[], cuts: Range[]): { text: string; ranges: Range[] } {
  const kept: Range[] = [];
  let position = 0;
  for (const [from, to] of cuts) { kept.push([position, from]); position = Math.max(position, to); }
  kept.push([position, text.length]);
  let before = 0;
  const moved: Range[] = [];
  for (const [from, to] of kept) {
    for (const [start, end] of ranges) if (start >= from && end <= to) moved.push([start - from + before, end - from + before]);
    before += to - from;
  }
  return { text: kept.map(([from, to]) => text.slice(from, to)).join(""), ranges: moved };
}

/** Creates a marker that needs no request to Reef. */
export const appMarker = (words: string, conditions?: TextConditions): Marker => ({
  by: words || requiresText(conditions) ? "app" : null,
  snippet: (_, text, cuts = []) => { const shown = withoutCuts(text, [], cuts).text; return markRanges(shown, appRanges(shown, words, conditions)); },
});

function clausesFor(attribute: string, words: string, { phrases = [], prefixes = [], all = [], any = [], patterns = [] }: TextConditions): unknown[] {
  const plain = [words, ...all, ...any.flat()].filter(Boolean).join(" ");
  const known = searchWords(plain).join(" ");
  return [
    ...(known ? [[attribute, "BM25", known]] : []),
    ...prefixes.map(prefix => [attribute, "ContainsAllTokens", prefix, { last_as_prefix: true }]),
    ...[...phrases, ...patterns.filter(({ shape }) => shape !== "wildcard").map(({ typed }) => typed)].filter(phrase => queryWords(phrase).length).map(phrase => [attribute, "ContainsTokenSequence", phrase]),
  ];
}

const highlight = (attribute: string, clauses: unknown[]) =>
  ["Highlight", attribute, { include_offsets: "utf-16", fragment_limit: mostSentences, rank_fragments_by: clauses.length > 1 ? ["Sum", clauses] : clauses[0] }];

/**
 * Extends fuzzy ranges to the whole word if it is the same but for a letter.
 * Reef's Fuzzy filter marks only the letters that are alike, such as "baromete" in "barometers".
 */
export function wholeWords(text: string, ranges: Range[], words: string[]): Range[] {
  const sorted = [...ranges].sort((a, b) => a[0] - b[0]);
  let next = 0;
  let reached = 0;
  return [...text.matchAll(/[\p{L}\p{N}]+/gu)].filter(match => {
    const word = match[0].toLowerCase();
    for (; next < sorted.length && sorted[next]![0] < match.index + match[0].length; next++) reached = Math.max(reached, sorted[next]![1]);
    return reached > match.index && words.some(typed => differsInOneLetter(typed, word) || differsInOneLetter(stem(typed), stem(word)));
  }).map(match => [match.index, match.index + match[0].length]);
}

/**
 * Creates a marker that uses the highlights of Reef.
 * Reef cannot highlight a Regex or Glob filter, and its Fuzzy filter allows a wrong letter only from six letters on, so Shoal looks itself
 * in those cases.
 */
export async function reefMarker(calls: ReefCall[], viewer: Viewer, scope: SearchScope, pages: Map<string, string[]>, words: string, conditions: TextConditions = {}): Promise<Marker> {
  const own = appMarker(words, conditions);
  const attribute = textAttribute[scope];
  const clauses = clausesFor(attribute, words, conditions);
  if (!clauses.length) return own;
  const alike = queryWords(words).filter(word => word.length >= longEnough).slice(0, 8);
  const highlights: Record<string, unknown[]> = {
    words: highlight(attribute, clauses),
    ...(alike.length ? { similar: highlight(attribute, alike.map(word => [attribute, "Fuzzy", word, oneWrongLetter])) } : {}),
  };
  const asked: string[] = [];
  const found: Awaited<ReturnType<typeof scopedHighlights>> = new Map();
  try {
    for (const [namespace, all] of pages) {
      const ids = all.filter(id => !isWaiting(viewer, namespace, id));
      asked.push(...ids);
      if (ids.length) for (const [id, value] of await scopedHighlights(calls, viewer, namespace, { rank_by: [timeAttribute[scope], "desc"], filters: ["id", "In", ids], limit: ids.length }, highlights)) found.set(id, value);
    }
  } catch (error) {
    if (!(error instanceof APIError) || viewer.signal?.aborted) throw error;
    console.error("Reef did not highlight", error.status, error.message);
    return own;
  }
  const complete = asked.every(id => found.has(id));
  return {
    by: complete ? "reef" : "app",
    snippet: (id, text, cuts = []) => {
      const known = found.get(id);
      if (!known || known.text !== text) return own.snippet(id, text, cuts);
      const shown = withoutCuts(text, [...known.ranges.words ?? [], ...wholeWords(text, known.ranges.similar ?? [], alike), ...patternRanges(text, conditions)], cuts);
      return markRanges(shown.text, shown.ranges);
    },
  };
}
