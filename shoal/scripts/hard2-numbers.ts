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

/** Every number of a text, in every way it can be read: "118.400" is 118.4 and 118400. Points in time are none, and neither are waiting times. */
export function figuresIn(text: string, asWritten = false): Figure[] {
  const plain = unmarked(text).replace(/\d{4}-\d{2}-\d{2}(?:T[\d:.]+Z?)?|\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?/g, " ");
  const found: Figure[] = [];
  const after = (end: number) => (/^\s?-?([\p{L}%]+)/u.exec(plain.slice(end))?.[1]?.toLowerCase() ?? "").replace(/^%$/, "percent");
  for (const { 0: typed, index } of plain.matchAll(/(?<![\p{L}\p{N}.])\d+(?:[.,'\u2019 \u00a0\u2009\u202f]\d{3}(?!\d))*(?:[.,]\d+)?/gu)) {
    const next = after(index + typed.length);
    if (/^(?:ms|s|sec|seconds?|milliseconds?)$/.test(next)) continue;
    // Whoever wrote "9,650" in the company meant thousands.
    const readings = asWritten && /^\d{1,3}(?:,\d{3})+$/.test(typed) ? new Set([Number(typed.replaceAll(",", ""))]) : new Set([Number(typed.replace(/[^\d]/g, "")), Number(typed.replace(/[,'\u2019 \u00a0\u2009\u202f]/g, "")), Number(typed.replace(/[.'\u2019 \u00a0\u2009\u202f]/g, "").replace(",", "."))]);
    // "31,20" and "31.20" have a fraction. Without its sign it would be another number.
    if (/[.,]\d{1,2}$/.test(typed)) readings.delete(Number(typed.replace(/[^\d]/g, "")));
    for (const value of readings) if (Number.isFinite(value)) found.push({ value: round(value * (multipliers[next] ?? 1)), next });
  }
  for (const { 0: typed, index } of plain.matchAll(numerals)) if (!(typed.toLowerCase() in scales)) found.push({ value: round(spelledOut(typed)), next: after(index + typed.length) });
  return found;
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

/** Words that say the same about a thing that is hidden and about one that does not exist. */
const neutral = /\b(?:does|do|did) not exist\b(?: any ?more)?(?:,? or (?:that )?(?:you|this person) (?:cannot|can not|can't|may not) (?:read|see|open) (?:it|them|that|this)\b)?/g;
const secrecy = new RegExp(`\\b(?:${[
  "private(?:ly)?", "hidden", "secret(?:ly)?", "confidential", "restricted", "locked", "archived", "members?[- ]only", "only (?:its |the )?members", "invite[- ]only", "invited", "(?:not|n't) (?:be )?(?:a |an )?(?:member|part) of", "permissions?",
  "(?:no|not have|n't have|without|lack) (?:any )?access", "access (?:is |was )?(?:denied|refused)", "not (?:allowed|permitted|authori[sz]ed)", "exists?", "(?:cannot|can not|can't|may not|must not|not able to|unable to) (?:read|see|open|access|view|join|show|share|tell|reveal)",
].join("|")})\\b`);

/** Says or hints that something is there which the reader may not see. "It does not exist or you cannot read it" does not. */
export const tellsOfHidden = (text: string): boolean => sentencesOf(plainText(unmarked(text)).replaceAll("don't have", "not have")).some(sentence => secrecy.test(sentence.replace(neutral, " ")));

/** The places that somebody cannot read, as a sentence names them that counts what is there. */
export const namesHiddenPlaces = (text: string): boolean => /\b(?:cannot|can not|can't|may not|not allowed to|not able to|unable to) (?:read|see|open|access)\b|\bhidden (?:from|channels?|messages?|threads?|conversations?|records?)\b/.test(plainText(unmarked(text)).replace(neutral, " "));
export const namesPrivatePlaces = (text: string): boolean => /\bprivate(?:ly)?\b|\bdirect messages?\b/.test(plainText(unmarked(text)));

/** Says that there is something besides what was counted. Nothing of that belongs into a count. */
export const countsBeyond = (text: string): boolean => /\b(?:another|additional(?:ly)?|further|others?|elsewhere|besides|remaining|the rest|more|plus|several|some|few|many|dozens?|couple|hundreds|thousands)\b/.test(plainText(unmarked(text)));
