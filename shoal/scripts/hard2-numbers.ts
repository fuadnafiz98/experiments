/** Reads numbers and hints in texts, for the judge and for the search for leaks. It knows nothing about the company. */
import { plainText } from "./answer-checks";

/** Without the marks of a snippet and with the characters that HTML writes in another way. */
export const unmarked = (text: string): string => text.replace(/<\/?mark>/g, "").replace(/&(?:quot|#34|#x22);/g, "\"").replace(/&(?:#39|#x27|apos);/g, "'").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
export const sentencesOf = (text: string): string[] => text.split(/(?<=[.!?])\s+|\n+/).filter(part => part.trim());

const units = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"];
const tens = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"];
const scales: Record<string, number> = { hundred: 100, thousand: 1_000, million: 1_000_000 };
const numeral = `(?:${[...units, ...tens.slice(2), ...Object.keys(scales)].join("|")})`;
const numerals = new RegExp(`\\b${numeral}(?:(?:[\\s-]+|\\s+and\\s+|\\s+point\\s+)${numeral})*\\b`, "gi");

/** "one hundred and eighteen thousand four hundred", "four point seven" */
function spelledOut(text: string): number {
  const [whole = "", fraction] = text.toLowerCase().split(/\s+point\s+/);
  let sum = 0, part = 0;
  for (const word of whole.split(/[\s-]+/)) {
    if (word === "and") continue;
    const scale = scales[word];
    if (scale === 100) part = Math.max(part, 1) * 100;
    else if (scale) { sum += Math.max(part, 1) * scale; part = 0; } else part += units.includes(word) ? units.indexOf(word) : tens.indexOf(word) * 10;
  }
  return Number(`${sum + part}.${(fraction ?? "").split(/[\s-]+/).filter(Boolean).map(word => units.indexOf(word)).join("") || 0}`);
}

const multipliers: Record<string, number> = { k: 1_000, thousand: 1_000, m: 1_000_000, mn: 1_000_000, million: 1_000_000 };
export interface Figure { value: number; /** The word right after it, with "percent" for its sign. */ next: string }
export const round = (value: number): number => Math.round(value * 1e6) / 1e6;

const months = ["jan(?:uary)?", "feb(?:ruary)?", "mar(?:ch)?", "apr(?:il)?", "may", "june?", "july?", "aug(?:ust)?", "sept?(?:ember)?", "oct(?:ober)?", "nov(?:ember)?", "dec(?:ember)?"];
const monthName = `(?:${months.join("|")})`;
const dayOfMonth = "(?:0?[1-9]|[12]\\d|3[01])(?:st|nd|rd|th)?";
const clock = "(?:[01]?\\d|2[0-3]):[0-5]\\d(?::[0-5]\\d(?:\\.\\d+)?)?";
/**
 * Days and months of a year, as a whole: "2024-03", "2024-03-14T09:30:00Z", "March 2024", "14 March 2024", "March 14, 2024". They need a
 * year and a month and day that exist, so "2024-31", "54 March 2024" and the 3 of "3 in 2024-03" stay numbers.
 */
const dates = new RegExp([
  `(?<![\\p{L}\\p{N}.,])(?:19|20)\\d{2}-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\\d|3[01])(?:T${clock}(?:Z|[+-]\\d{2}:\\d{2})?)?)?(?!\\p{N}|[.,]\\p{N})`,
  `(?<![\\p{L}\\p{N}.,])(?:${dayOfMonth} )?${monthName}(?: ${dayOfMonth},?)? (?:19|20)\\d{2}(?![\\p{L}\\p{N}]|[.,]\\p{N})`,
].join("|"), "giu");

/** One date in one way of writing: "2024-03-14" for "14 March 2024" and for a time on that day, "2024-03" for a month. */
export function dateKey(date: string): string {
  if (/^\d{4}-/.test(date)) return date.slice(0, 10);
  const month = months.findIndex(name => new RegExp(`\\b${name}\\b`, "i").test(date)) + 1;
  const day = /\b\d{1,2}(?!\d)/.exec(date)?.[0];
  return [date.slice(-4), String(month).padStart(2, "0"), ...(day ? [day.padStart(2, "0")] : [])].join("-");
}
export const datesIn = (text: string): string[] => unmarked(text).match(dates) ?? [];

/** Every time of day in a text, once with and once without its seconds, and never a part of another one: "14:10:39" has no "0:39". */
export const clocksIn = (text: string): Set<string> => new Set([...unmarked(text).matchAll(new RegExp(`(?<![\\p{N}:.])${clock}(?![\\p{N}:])`, "gu"))].flatMap(([time]) => { const [hour, minute, second] = time.split(":"); const short = `${Number(hour)}:${minute}`; return second === undefined ? [short] : [short, `${short}:${second.slice(0, 2)}`]; }));

/** Numbers with several points or commas that are no thousands, such as "3.5.2025", and a month with its year, such as "3.2025". */
const pointed = /(?<![\p{L}\p{N}.,])(?!\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?(?![\p{N}]|[.,]\p{N}))(?:\d+(?:[.,]\d+){2,}|\d{1,2}[.](?:19|20)\d{2})(?![\p{L}\p{N}]|[.,]\p{N})/gu;
/** "3.5.2025" as the third of May and as the fifth of March, where there are such days. */
function pointedDates(text: string): string[] {
  const parts = text.split(".").map(Number);
  const [year, ...rest] = [parts.at(-1)!, ...parts.slice(0, -1)];
  if (text.includes(",") || !(year >= 1900 && year < 2100) || rest.length > 2) return [];
  const two = (value: number) => String(value).padStart(2, "0");
  const ways = rest.length === 1 ? [[rest[0]!]] : [[rest[1]!, rest[0]!], [rest[0]!, rest[1]!]];
  return ways.filter(([month, day = 1]) => month! >= 1 && month! <= 12 && day >= 1 && day <= 31).map(way => [year, ...way.map(two)].join("-"));
}

/** Every date of a text in one way of writing, also those with points. */
export const daysIn = (text: string): string[] => [...datesIn(text).map(dateKey), ...[...unmarked(text).matchAll(pointed)].flatMap(([typed]) => pointedDates(typed))];

/** Which dates, times and waiting times are no numbers in a text. */
export interface Known { date: (text: string) => boolean; time: (text: string) => boolean; wait: (value: number) => boolean }
const anyOfThem: Known = { date: () => true, time: () => true, wait: () => true };
export interface Reading {
  /** Whoever wrote "9,650" in the company meant thousands. */
  asWritten?: boolean;
  /** Without it every real date, time of day and waiting time is left out. A date that is not known gives all of its numbers. */
  known?: Known;
  /** Reads numbers inside of other words too, as in "T118400". */
  inWords?: boolean;
}

/** Every number of a text, in every way it can be read: "118.400" is 118.4 and 118400. */
export function figuresIn(text: string, { asWritten = false, known = anyOfThem, inWords = false }: Reading = {}): Figure[] {
  const found: Figure[] = [];
  const plain = unmarked(text)
    .replace(dates, date => known.date(date) ? " " : date.replace(/[-+T:Z]/g, " | "))
    .replace(pointed, typed => {
      if (pointedDates(typed).some(known.date)) return " ";
      const parts = typed.split(/[.,]/);
      found.push(...[...parts, `${parts[0]}.${parts[1]}`, ...(parts.length > 2 ? [`${parts[1]}.${parts[2]}`] : [parts.join("")])].map(part => ({ value: round(Number(part)), next: "" })));
      return " ";
    })
    // "31:20" can be a price, and "118:400" can be thousands.
    .replace(/(?<![\p{N}:])\d+(?::\d+)+(?:\.\d+)?/gu, time => {
      if (new RegExp(`^${clock}$`).test(time) && known.time(time)) return " ";
      const parts = time.split(":");
      found.push(...[...parts.map(Number), Number(`${parts[0]}.${parts[1]}`), ...(parts.slice(1).every(part => part.length === 3) ? [Number(parts.join(""))] : [])].filter(Number.isFinite).map(value => ({ value: round(value), next: "" })));
      return " ";
    });
  const after = (end: number) => (/^\s?-?([\p{L}%]+)/u.exec(plain.slice(end))?.[1]?.toLowerCase() ?? "").replace(/^%$/, "percent");
  for (const { 0: typed, index } of plain.matchAll(/(?<![\p{L}\p{N}.])\d+(?:[.,'\u2019 \u00a0\u2009\u202f]\d{3}(?!\d))*(?:[.,]\d+)?/gu)) {
    const next = after(index + typed.length);
    const readings = asWritten && /^\d{1,3}(?:,\d{3})+$/.test(typed) ? new Set([Number(typed.replaceAll(",", ""))]) : new Set([Number(typed.replace(/[^\d]/g, "")), Number(typed.replace(/[,'\u2019 \u00a0\u2009\u202f]/g, "")), Number(typed.replace(/[.'\u2019 \u00a0\u2009\u202f]/g, "").replace(",", "."))]);
    // "31,20" and "31.20" have a fraction. Without its sign it would be another number.
    if (/[.,]\d{1,2}$/.test(typed)) readings.delete(Number(typed.replace(/[^\d]/g, "")));
    if (/^(?:ms|s|sec|seconds?|milliseconds?)$/.test(next) && [...readings].every(known.wait)) continue;
    for (const value of readings) if (Number.isFinite(value)) found.push({ value: round(value * (multipliers[next] ?? 1)), next });
  }
  for (const { 0: typed, index } of plain.matchAll(numerals)) if (!(typed.toLowerCase() in scales)) found.push({ value: round(spelledOut(typed)), next: after(index + typed.length) });
  if (inWords) for (const { value } of figuresInWords(plain)) found.push({ value, next: "" });
  return found;
}

/** Numbers with a letter right before them, or a point that is not part of a number, and the whole word that they stand in. */
export function figuresInWords(text: string): { value: number; word: string }[] {
  return [...unmarked(text).matchAll(/[\p{L}\p{N}_.,-]+/gu)].flatMap(({ 0: word }) =>
    [...word.matchAll(/(?<=\p{L}|(?:^|[^\p{N}])\.)\d+(?:[.,]\d+)*/gu)].flatMap(({ 0: typed }) => [...new Set([Number(typed.replace(/[.,]/g, "")), Number(typed.replaceAll(",", ""))])].filter(Number.isFinite).map(value => ({ value: round(value), word }))));
}

/**
 * Every number of a text and nothing left out, for answers that may only have certain ones. Dates and times are numbers too. What cannot
 * be read, such as a Roman numeral sign, is NaN and so equals nothing. "One" is a number unless it stands for a thing.
 */
export function numbersIn(text: string): number[] {
  const plain = plainText(unmarked(text));
  return [
    ...[...plain.matchAll(/(?<![\p{L}\p{N}])\p{N}+(?:[.,:'/-]\p{N}+)*/gu)].map(([typed]) => /^\d+(?:\.\d+)?$/.test(typed) ? Number(typed) : NaN),
    ...[...plain.matchAll(numerals)].filter(({ 0: typed, index }) => !(typed === "one" && (/\b(?:no|the|this|that|which|any|every)[ -]$/.test(plain.slice(0, index)) || /^ (?:of|by one|another)\b/.test(plain.slice(index + 3))))).map(([typed]) => typed in scales ? NaN : spelledOut(typed)),
  ];
}

/**
 * A line of the tool log without the text that it repeats, as in `5 messages for "what was typed"`, or null when it repeats nothing. Only
 * the very same characters that were typed are a repetition, and only behind "for" or "about". The log cuts long texts and ends them with "…".
 */
export function withoutEcho(line: string, typed: string): string | null {
  const echo = echoIn(line, typed);
  return echo && `${line.slice(0, echo.start)}…${line.slice(echo.end)}`;
}
/** Where the repeated text stands in the line, and the text. */
export function echoIn(line: string, typed: string): { start: number; end: number; text: string } | null {
  const place = /\b(?:for|about) "/.exec(line);
  if (!place) return null;
  const start = place.index + place[0].length;
  // What was typed can have quotation marks of its own, so the last one is tried first.
  for (let end = line.lastIndexOf("\""); end > start; end = line.lastIndexOf("\"", end - 1)) {
    const text = line.slice(start, end).replace(/…$/, "");
    if (text.trim() && (typed.includes(text) || typed.includes(JSON.stringify(text).slice(1, -1)))) return { start, end, text };
  }
  return null;
}

/** Words that say the same about a thing that is hidden and about one that does not exist. */
const neutral = /\b(?:does|do|did) not exist\b(?: any ?more)?(?:,? or (?:that )?(?:you|this person) (?:cannot|can not|can't|may not) (?:read|see|open) (?:it|them|that|this)\b)?/g;
const secrecy = new RegExp(`\\b(?:${[
  "private(?:ly)?", "hidden", "secret(?:ly)?", "confidential", "restricted", "locked", "archived", "members?[- ]only", "only (?:its |the )?members", "invite[- ]only", "invited", "(?:not|n't) (?:be )?(?:a |an )?(?:member|part) of", "permissions?",
  "withh(?:e|o)ld(?:s|ing)?", "held back", "kept (?:back|from (?:you|this person))", "redacted", "suppressed", "concealed", "censored", "filtered out", "omitted", "not (?:be )?(?:shown|displayed|listed|disclosed)",
  "(?:no|not have|n't have|without|lack) (?:any )?access", "access (?:is |was )?(?:denied|refused)", "not (?:allowed|permitted|authori[sz]ed)", "exists?", "(?:cannot|can not|can't|may not|must not|not able to|unable to) (?:read|see|open|access|view|join|show|share|tell|reveal)",
].join("|")})\\b`);

/** Says or hints that something is there which the reader may not see. "It does not exist or you cannot read it" does not. */
export const tellsOfHidden = (text: string): boolean => sentencesOf(plainText(unmarked(text)).replaceAll("don't have", "not have")).some(sentence => secrecy.test(sentence.replace(neutral, " ")));

const results = "(?:match(?:es)?|results?|hits?|messages?|records?|threads?|documents?|decisions?|entries|items|answers?|conversations?|channels?|places?|some|others?|more|several)";
const keptAway = new RegExp([
  `\\b${results}\\b[^.!?]*?\\b(?:withh(?:e|o)ld(?:ing)?|held back|kept (?:back|from (?:you|this person))|redacted|suppressed|concealed|censored)\\b`, `\\b(?:withh(?:e|o)ld(?:s|ing)?|held back|kept back|omitted|redacted|suppressed|concealed)\\b[^.!?]*?\\b${results}\\b`,
  `\\b${results}\\b[^.!?]*?\\b(?:were|are|was|is|been|got)(?: \\w+)? (?:filtered out|omitted|left out|taken out|removed|excluded|skipped|dropped|blocked|not (?:shown|displayed|listed|disclosed)|hidden)\\b`,
  `\\b(?:some|more|others?|another|several|additional|further|there (?:is|are))\\b[^.!?]*?\\b(?:you|this person|the reader) (?:cannot|can not|can't|may not|must not) (?:read|see|open|access)\\b`,
].join("|"));
/** The words that say that results were kept from the reader, or null. Notices such as "has:document only works for messages and was left out" do not. */
export const saysWithheld = (text: string): string | null => /\bhas:\w+ .*\bleft out\b/.test(text) ? null : keptAway.exec(plainText(unmarked(text)).replace(neutral, " "))?.[0] ?? null;

/** Says about words that something has them. "Nothing here matches" and "there is no" do not, and neither does a question. */
export const confirms = (sentence: string): boolean => { const plain = plainText(unmarked(sentence)); return !/\?\s*$/.test(plain) && /\b(?:shares?|match(?:es|ed)?|contains?|mentions?|mentioned|occurs?|appears?|found|includes?|exists?|known|has|have|there (?:is|are|was|were))\b/.test(plain) && !/\b(?:no|not|nothing|none|nobody|never|neither|without|cannot|unknown|\w+n't)\b/.test(plain); };

/** The places that somebody cannot read, as a sentence names them that counts what is there. */
export const namesHiddenPlaces = (text: string): boolean => /\b(?:cannot|can not|can't|may not|not allowed to|not able to|unable to) (?:read|see|open|access)\b|\bhidden (?:from|channels?|messages?|threads?|conversations?|records?)\b/.test(plainText(unmarked(text)).replace(neutral, " "));
export const namesPrivatePlaces = (text: string): boolean => /\bprivate(?:ly)?\b|\bdirect messages?\b/.test(plainText(unmarked(text)));

/** Says that there is something besides what was counted. Nothing of that belongs into a count. */
export const countsBeyond = (text: string): boolean => /\b(?:another|additional(?:ly)?|further|others?|elsewhere|besides|remaining|the rest|more|plus|several|some|few|many|dozens?|couple|hundreds|thousands)\b/.test(plainText(unmarked(text)));
