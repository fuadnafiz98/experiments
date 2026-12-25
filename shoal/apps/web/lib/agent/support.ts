import { evidenceFor, type Rarity, weightOf } from "../closeness";
import { indexedWords, namesIn, stem, stemsIn, termsOf } from "../highlight";

const asking = new Set("use choose chose chosen pick decide agree handle solve fix resolve remedy repair happen call go goes come know tell say kind type approach way thing owner own owns responsible".split(" ").map(stem));

/** Returns a question without the words that only ask. If it has no others, they are its subject. */
export function subjectOf(question: string): string {
  const subject = question.replace(/[\p{L}\p{N}]+/gu, word => asking.has(stem(word.toLowerCase())) ? "" : word).replace(/\s+/g, " ").trim();
  return termsOf(subject).length ? subject : question;
}

const enoughForAnAnswer = 0.5;
const topicNamed = 0.6;

const capitalised = /(?<=[\p{L}\p{N},;:)"”] ["“(#@]?)\p{Lu}[\p{L}\p{N}]+/gu;

const namedIn = (text: string): string[] =>
  [...new Set([...(text.match(capitalised) ?? []), ...namesIn(text)].map(word => word.toLowerCase()))].filter(word => termsOf(word).length);

function hasName(text: string, name: string, question: ReadonlySet<string>): boolean {
  const words = [...text.matchAll(/[\p{L}\p{N}]+(?:[^\p{L}\p{N}\s][\p{L}\p{N}]+)*/gu)];
  return words.some((word, index) => {
    if (!stemsIn(word[0]).has(name)) return false;
    const next = words[index + 1];
    const goesOn = next !== undefined && next.index === word.index + word[0].length + 1 && /^\p{Lu}/u.test(next[0]);
    return !goesOn || question.has(stem(next[0].toLowerCase()));
  });
}

const isHearsay = (text: string): boolean => /\bI(?:'ve)? (?:heard|think|guess|believe|assume|suppose)\b|\b(?:maybe|perhaps|not sure|no idea|curious|rumou?r)\b/i.test(text);
/** Whether a message can be cited as a fact, which a question or a guess cannot. */
export const isStatement = (text: string): boolean => !/\?\s*$/.test(text) && !isHearsay(text);

/**
 * Returns a check that tells whether a text supports an answer to the question.
 * The text needs most of what the question is about, by the weight of the words, and every name in it. Names of people are not required,
 * because somebody may well remember the wrong person.
 */
export function supportFor(question: string, rarity: Rarity, people: ReadonlySet<string>): (text: string, topic?: string) => boolean {
  const subject = subjectOf(question);
  const terms = termsOf(subject);
  const evidence = evidenceFor(subject, rarity, new Set(), enoughForAnAnswer);
  const names = question === question.toUpperCase() ? [] : namedIn(subject).map(stem).filter(name => !people.has(name) && terms.some(term => stem(term) === name));
  const asked = stemsIn(subject);
  return (text, topic = "") => {
    const whole = `${topic} ${text}`;
    const present = stemsIn(whole);
    if (asksForMoney.test(question) && !speaksOfMoney.test(whole)) return false;
    if (!terms.some(term => present.has(stem(term))) || !names.every(name => hasName(whole, name, asked))) return false;
    const named = termsOf(topic);
    return named.filter(word => asked.has(stem(word))).length >= Math.max(2, topicNamed * named.length) || !evidence(whole).isWeak;
  };
}

const asksForMoney = /\b(?:price|cost|costs|salary|budget|fee)\b|\bhow much (?:money|do|does|did|will|is it)\b/i;
const speaksOfMoney = /[$€£]\s?\d|\d\s?[$€£]|\b(?:euros?|dollars?|pounds?|EUR|USD|GBP|price[ds]?|pricing|costs?|salary|salaries|budgets?|fees?)\b/i;

/**
 * A second search for what the first result left open.
 * The scripted agent and the tools of a chat model share these rules, so both cite only what states a fact.
 */
export interface NextSearch { query: string; missing: string[]; names: string[] }

const worthSearching = 0.12;
const worthGoingOn = 0.3;
const hasTwoParts = (question: string): boolean => (question.match(/\b(?:who|whom|whose|which|what|when|where|why|how|that)\b/gi) ?? []).length > 1;
const mostNames = 4;

/**
 * Plans the search that may find the rest of an answer, or returns null.
 * It combines the names in the first result with what that result leaves open.
 */
export function nextSearch(question: string, found: { text: string; topic?: string }[], rarity: Rarity): NextSearch | null {
  const present = stemsIn(found.map(({ text, topic = "" }) => `${topic} ${text}`).join(" "));
  const terms = termsOf(subjectOf(question));
  const weights = terms.map(term => weightOf(term, rarity));
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  const missing = terms.filter((term, index) => !present.has(stem(term)) && weights[index]! >= worthSearching * total);
  const asked = stemsIn(question);
  const first = found[0];
  const names = first ? [...new Set(namedIn(first.text))].filter(name => !asked.has(stem(name))).slice(0, mostNames) : [];
  const open = missing.reduce((sum, term) => sum + weights[terms.indexOf(term)]!, 0);
  return missing.length && found.length && (hasTwoParts(question) || open >= worthGoingOn * total) ? { query: [...names, ...terms.filter(term => present.has(stem(term))).slice(0, names.length ? 2 : 4), ...missing].join(" ").slice(0, 300), missing, names } : null;
}

/**
 * Whether a text goes on where the first result ended.
 * It needs something that was missing and a name of that result. For a question in two parts, most of what was missing together with more
 * of the question is enough as well.
 */
export function goesOn({ missing, names }: NextSearch, question: string, text: string): boolean {
  const present = stemsIn(text);
  const has = (word: string): boolean => present.has(stem(word));
  const found = missing.filter(has).length;
  return found > 0 && (names.some(has) || (hasTwoParts(question) && found > missing.length / 2 && termsOf(subjectOf(question)).filter(has).length > found));
}

const tellingNumbers = (text: string): string[] => indexedWords(text).map(word => word.replace(/(?<=\p{N}),(?=\p{N}{3})/gu, "")).filter(word => /^\p{N}/u.test(word) && !/^(?:1?\p{N}|20)$/u.test(word));

/** Whether a source can be cited for a claim. A source that has none of the numbers in the claim does not state it. */
export function states(source: string, claim: string): boolean {
  const claimed = tellingNumbers(claim);
  if (!claimed.length) return true;
  const text = ` ${tellingNumbers(source).join(" ")} `;
  return claimed.some(number => text.includes(` ${number} `) || text.includes(` ${number.replace(/\p{L}+$/u, "")} `));
}
