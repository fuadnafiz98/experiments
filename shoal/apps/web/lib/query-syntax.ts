/**
 * What somebody can type into the search box besides words: "exact phrase", prefix*, +required, either|or, from:, in:, before:,
 * after: and has:document. Ticket numbers, file names and error codes are recognised by their shape and have to occur as typed.
 */
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import { ignoresWord, queryWords } from "./highlight";

export type Shape = "ticket" | "file" | "code" | "wildcard";
export interface Pattern { operator: "Regex" | "Glob" | "IGlob"; value: string; typed: string; shape: Shape }

/** Conditions that a text has to meet, apart from how well it matches. */
export interface TextConditions {
  phrases?: string[];
  prefixes?: string[];
  /** All of these words, in any order. */
  all?: string[];
  /** At least one word of each group. */
  any?: string[][];
  patterns?: Pattern[];
}

export interface ParsedQuery extends Required<TextConditions> {
  /** The words without operators. */
  words: string;
  from: string[]; in: string[]; before: string[]; after: string[];
  has: string[];
}

const token = /(from|in|before|after|has):(?:"([^"]*)"|([^\s"]+))|\+?"([^"]+)"|(\S+)/giu;
const word = String.raw`[\p{L}\p{N}]+`;
const escaped = (text: string) => text.replace(/[\\^$.*+?()[\]{}|]/g, "\\$&");

/** File endings that people write about. A list, because "e.g" and "v2.4" look like file names too. */
const fileName = /^[\p{L}\p{N}_][\p{L}\p{N}_.-]*\.(?:pdf|docx?|xlsx?|pptx?|csv|tsv|txt|md|json|ya?ml|toml|ini|cfg|conf|env|log|xml|html?|css|jsx?|tsx?|py|rs|go|java|rb|c|h|cpp|sh|sql|zip|gz|tar|bin|hex|elf|img|iso|png|jpe?g|gif|svg|webp|mp4|mov|wav|mp3|step|stl|dxf|gbr|pem|crt|key)$/iu;

/** The filter for a word that names one particular thing. A part of a longer number does not count as a match. */
export function identifierPattern(typed: string): Pattern | null {
  if (/^[A-Z][A-Z0-9]{1,9}-\d{1,8}$/.test(typed) || /^[a-z]{2,10}-(?!(?:19|20)\d\d$)\d{3,8}$/.test(typed)) return { operator: "Regex", value: `(?i)\\b${escaped(typed)}\\b`, typed, shape: "ticket" };
  if (fileName.test(typed)) return { operator: "IGlob", value: `*${typed}*`, typed, shape: "file" };
  if (/^0x[0-9a-f]{2,}$/i.test(typed)) return { operator: "IGlob", value: `*${typed}*`, typed, shape: "code" };
  // Codes are written in capitals, and the same letters in lower case are often an ordinary word.
  if (/^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$/.test(typed) || /^[A-Z]{1,4}\d{2,8}$/.test(typed)) return { operator: "Glob", value: `*${typed}*`, typed, shape: "code" };
  return null;
}

/** deploy-*.yaml: a star stands for anything but a space, so that it stays inside one name. */
function wildcardPattern(typed: string): Pattern | null {
  if ((typed.match(/[\p{L}\p{N}]/gu) ?? []).length < 3) return null;
  return { operator: "Regex", value: `(?i)${wildcardParts(typed).join("\\S*")}`, typed, shape: "wildcard" };
}

/** What has to stand between the stars, as expressions without repetition. */
export function wildcardParts(typed: string): string[] {
  const edge = (letter: string | undefined) => letter && /[\p{L}\p{N}_]/u.test(letter) ? "\\b" : "";
  const parts = typed.replace(/^\*+|\*+$/g, "").split(/\*+/).map(escaped);
  // A star at the end is no letter, so there the name may go on.
  parts[0] = `${edge(typed[0])}${parts[0]}`;
  parts[parts.length - 1] += edge(typed.at(-1));
  return parts;
}

export function parseQuery(raw: string): ParsedQuery {
  const parsed: ParsedQuery = { words: "", from: [], in: [], before: [], after: [], has: [], phrases: [], prefixes: [], all: [], any: [], patterns: [] };
  const words: string[] = [];
  for (const match of raw.replace(/[“”„]/g, "\"").matchAll(token)) {
    const [whole, field, quoted, value, phrase] = match;
    if (field) {
      const given = (quoted ?? value ?? "").replace(/[,;]+$/, "").trim();
      if (given) parsed[field.toLowerCase() as "from" | "in" | "before" | "after" | "has"].push(given);
    } else if (phrase !== undefined) {
      if (/[\p{L}\p{N}]/u.test(phrase)) parsed.phrases.push(phrase.trim());
      else words.push(whole);
    } else {
      const plain = whole.replace(/^["'(<[]+|["')>\],;:!?]+$|\.+$/gu, "");
      const wildcard = plain.includes("*") && !new RegExp(`^${word}\\*$`, "u").test(plain) ? wildcardPattern(plain) : null;
      const pattern = wildcard ?? identifierPattern(plain);
      if (pattern) parsed.patterns.push(pattern);
      else if (new RegExp(`^${word}\\*$`, "u").test(plain) && plain.length > 2) parsed.prefixes.push(plain.slice(0, -1));
      else if (new RegExp(`^\\+${word}$`, "u").test(plain)) parsed.all.push(plain.slice(1));
      else if (new RegExp(`^${word}(?:\\|${word})+$`, "u").test(plain)) parsed.any.push(plain.split("|"));
      else words.push(whole);
    }
  }
  parsed.words = words.join(" ");
  return parsed;
}

export const hasConditions = (conditions: TextConditions | undefined): conditions is TextConditions =>
  Boolean(conditions && (conditions.phrases?.length || conditions.prefixes?.length || conditions.all?.length || conditions.any?.length || conditions.patterns?.length));

/** All words that a ranking can use, required ones and names included. */
export const rankedText = (words: string, { phrases = [], all = [], any = [], patterns = [] }: TextConditions = {}): string =>
  [words, ...phrases, ...all, ...any.flat(), ...patterns.filter(({ shape }) => shape !== "wildcard").map(({ typed }) => typed)].filter(Boolean).join(" ");

/** Words as the index splits them: it keeps "report.pdf" in one piece, where Shoal's own words end at the dot. */
export const namesIn = (text: string): string[] => [...new Set(text.match(/[\p{L}\p{N}]+(?:[._'’:][\p{L}\p{N}]+)+/gu) ?? [])];

/**
 * Whether each text that meets the conditions contains a word that the ranking looks for. Then the ranking already found all
 * candidates, and Reef checks the conditions on those only. It reads every text otherwise, a second for each year.
 */
export const isAnchored = ({ phrases = [], all = [], any = [] }: TextConditions): boolean =>
  phrases.some(phrase => queryWords(phrase).length > 0) || all.some(one => !ignoresWord(one)) || any.some(group => !group.some(ignoresWord));

/** The conditions as filters, cheap ones first: Reef stops at the first that fails, and splitting a text into words is slow. */
export function conditionFilters(attribute: string, { phrases = [], prefixes = [], all = [], any = [], patterns = [] }: TextConditions): Filter[] {
  const filters: unknown[] = patterns.map(({ operator, value }) => [attribute, operator, value]);
  for (const prefix of prefixes) {
    // The index folds accents and the expression does not, so texts with other letters go on to the next filter.
    filters.push([attribute, "Regex", `(?i)\\b${escaped(prefix)}${/^[\x20-\x7f]+$/.test(prefix) ? "|[^\\x00-\\x7f]" : ""}`]);
    // Reef shortens a prefix like a word: "story" becomes "stori" and no longer begins "storyboard".
    const stable = prefix.length > 2 ? prefix.replace(/y$/i, "") : prefix;
    if (!ignoresWord(stable)) filters.push([attribute, "ContainsAllTokens", stable, { last_as_prefix: true }]);
  }
  const required = all.filter(one => !ignoresWord(one));
  if (required.length) filters.push([attribute, "ContainsAllTokens", required.join(" ")]);
  for (const group of any) filters.push([attribute, "ContainsAnyToken", group.join(" ")]);
  for (const phrase of phrases) {
    // The index leaves words like "to" and "be" out, so a phrase of nothing else is compared as text.
    if (queryWords(phrase).length) filters.push([attribute, "ContainsTokenSequence", phrase]);
    else filters.push([attribute, "Regex", `(?i)${phrase.trim().split(/\s+/).map(escaped).join("\\s+")}`]);
  }
  return filters as Filter[];
}

/** 2025, 2025-03 or 2025-03-14 as the time it begins and ends. */
export function periodOf(value: string): { start: string; end: string } | null {
  const found = value.match(/^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?$/);
  if (!found) return null;
  const [year, month, day] = [Number(found[1]), found[2] ? Number(found[2]) - 1 : null, found[3] ? Number(found[3]) : null];
  const start = new Date(Date.UTC(year, month ?? 0, day ?? 1));
  if (year < 1970 || year > 9998 || (month !== null && start.getUTCMonth() !== month) || (day !== null && start.getUTCDate() !== day)) return null;
  const end = day !== null ? Date.UTC(year, month!, day + 1) : month !== null ? Date.UTC(year, month + 1, 1) : Date.UTC(year + 1, 0, 1);
  return { start: start.toISOString(), end: new Date(end).toISOString() };
}
