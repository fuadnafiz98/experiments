/** Demo mode's reading of a question: rules that pick an intent and filters. */
import type { AgentRequest, MemoryRecord } from "../contract";
import { type MemoryKind, memoryKinds } from "../extract";
import { queryWords, stem } from "../highlight";
import { parseQuery } from "../query-syntax";
import type { CountGroup } from "../search";

export type Intent = "count" | "list" | "experts" | "timeline" | "recent" | "problem" | "owner" | "lookup";

export interface Plan {
  intent: Intent;
  /** The question as it was asked. */
  question: string;
  /** The question without filter phrases, used as the search text. */
  query: string;
  channel?: string;
  author?: string;
  from?: string;
  to?: string;
  kind?: MemoryKind;
  status?: MemoryRecord["status"];
  groupBy: CountGroup;
  /** Quotations, ticket numbers, file names and error codes, which have to occur as written. */
  exact: string[];
}

/** Things in a question that stand for themselves. A star is no wildcard in a question. */
function exactIn(question: string): string[] {
  const { phrases, patterns } = parseQuery(question);
  return [...phrases, ...patterns.filter(({ shape }) => shape !== "wildcard").map(({ typed }) => typed)].filter(text => text.length > 1 && text.length <= 120).slice(0, 5);
}

const patterns: [Intent, RegExp][] = [
  ["count", /\bhow many (messages|posts|decisions|problems|solutions|questions|ideas)\b|\b(number|count) of (messages|posts|decisions|problems|solutions|questions|ideas)\b|\bwho (posts|writes|posted|wrote) (the )?most\b|\b(busiest|most active) (channel|month|person|people)\b/i],
  ["list", /\b(open|unanswered|unresolved) (questions|problems)\b|\b(questions|problems) are (still )?(open|unanswered|unresolved)\b|\b(what|which) (decisions|problems|questions|ideas) (came up|have|did|were)\b|\bwhat (was|did we) decided?( here)?( recently| lately)?\W*$/i],
  ["experts", /\bwho (knows|understands)\b|\bexperts?\b|\bwho (can|could) (help|tell)\b/i],
  ["timeline", /\b(timeline|history)\b|\bover time\b|\bhow (did|has) .+ (change|evolve)/i],
  ["recent", /\b(summari[sz]e|summary|recap|catch me up|what('s| is) new|what happened|latest|recently)\b/i],
  ["problem", /\b(fix|fixed|solve|solved|resolve|resolved|repair|repaired|remedy|unblock(ed)?|caused?|crash(ed)?|broke|prevent|root cause|wrong with)\b|\bwhat (stops|stopped)\b|\bhow (did|was|were|do) (we|you|it)?.*\b(stop|handle|clear|stabili[sz]e|correct(ed)?|settle(d)?|address(ed)?)\b|\bwhy (did|do|does|is|are|were|was) .*(stop|fail|break|crash|disagree|slow|wrong|backwards)/i],
  ["owner", /\bwho\b/i],
];

/** Words that split a count and are no part of its subject. */
const groupPhrase = /,?\s*\b(?:per|by|for each|in each) (?:month|year|person|author|channel)\b/i;

/** The questions in a text, without greetings and thanks. A second one counts only if it names its own subject. */
export function splitQuestions(text: string): string[] {
  const asked = /[?]/.test(text) ? text.slice(0, text.lastIndexOf("?") + 1) : text;
  const question = asked.replace(/^.*\b(?:tell me|let me know|like to know|wondering)\b[\s:,]*/is, "").trim() || text;
  const parts = question.split(/(?:,\s*and\s+|[?]\s+(?:and\s+)?)(?=(?:who|what|which|when|where|why|how)\b)/i);
  return parts.length > 1 && parts.every(part => queryWords(part).length > 1 && !refersBack(part)) ? parts : [question];
}

/** Whether a question speaks about something named before it. */
export const refersBack = (question: string): boolean => /\b(it|its|that|they|them|this|those|these)\b/i.test(question);

/** A follow-up together with the last question that names its own subject. "No, the earlier one" means nothing without it. */
export function wholeQuestion({ question, history = [] }: Pick<AgentRequest, "question" | "history">): string {
  if (!history.length || (!refersBack(question) && queryWords(question).length > 3)) return question;
  const subject = history.findLast(turn => turn.role === "user" && !refersBack(turn.text)) ?? history.findLast(turn => turn.role === "user");
  return subject ? `${subject.text} ${question}` : question;
}

/** "The earlier one", "before the change": asks for what was replaced. */
export const asksForEarlier = (question: string): boolean => /\b(earlier|previous(ly)?|former(ly)?|before (that|we|it|the)|used to|old(er)? (one|version|rule|way))\b/i.test(question);

export const yearsIn = (question: string): string[] => [...new Set(question.match(/\b20\d{2}\b/g) ?? [])];

/** People named in a text by their full or first name. First names that several people share stand for nobody. */
export function peopleIn(text: string, people: { name: string }[]): string[] {
  const words = new Set(text.toLowerCase().match(/[\p{L}]+/gu) ?? []);
  const first = ({ name }: { name: string }) => name.split(" ")[0].toLowerCase();
  return people.filter(person => text.toLowerCase().includes(person.name.toLowerCase()) || (words.has(first(person)) && people.filter(other => first(other) === first(person)).length === 1)).map(person => person.name);
}

const countGroups: [CountGroup, RegExp][] = [
  ["month", /\b(per|by|each|which) month\b|\bbusiest month\b/i],
  ["year", /\b(per|by|each|which) year\b/i],
  ["author", /\b(per|by|each|which) (person|author)\b|\bwho (posts|writes|posted|wrote)\b|\bmost active (person|people)\b/i],
  ["channel", /./],
];

export function planQuestion(question: string, people: { name: string }[], channels: string[]): Plan {
  let text = question.trim().replace(/^in ([^:]{1,60}):\s*/i, (_, channel: string) => `#${channel.replace(/^#/, "")} `);
  const plan: Plan = { intent: patterns.find(([, pattern]) => pattern.test(text))?.[0] ?? "lookup", question, query: "", groupBy: "channel", exact: exactIn(question) };
  const take = (pattern: RegExp, use: (match: RegExpMatchArray) => void) => {
    const match = text.match(pattern);
    if (!match) return;
    use(match);
    text = text.replace(match[0], " ");
  };

  // Longest names first, so #support does not claim a longer channel name.
  const channel = [...channels].sort((a, b) => b.length - a.length).find(name => text.toLowerCase().includes(`#${name.toLowerCase()}`));
  if (channel) take(new RegExp(`(?:\\bin\\s+)?#${channel.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`, "i"), () => { plan.channel = channel; });
  // A channel this person cannot read is named as well, so the answer can say that there is none.
  else take(/(?:\bin\s+)?#([\p{L}\d][\p{L}\d_-]*)/iu, ([, name]) => { plan.channel = name; });
  take(/\b(?:between|from) (20\d{2}-\d{2}-\d{2}) (?:and|to|until) (20\d{2}-\d{2}-\d{2})\b/i, ([, from, to]) => { plan.from = from; plan.to = to; });
  take(/\bin (20\d{2})\b/i, ([, year]) => { plan.from = `${year}-01-01`; plan.to = `${year}-12-31`; });
  take(/\bsince (20\d{2})\b/i, ([, year]) => { plan.from = `${year}-01-01`; });
  if (plan.intent === "list") {
    plan.kind = memoryKinds.find(kind => new RegExp(`\\b${kind}s\\b`, "i").test(text)) ?? "decision";
    if (/\b(open|unanswered|unresolved)\b/i.test(text)) plan.status = "open";
    take(/\bthis year\b/i, () => { plan.from = `${new Date().getUTCFullYear()}-01-01`; });
    take(/\babout (.+?)\??$/i, ([, subject]) => { plan.query = subject; });
    return plan;
  }
  if (plan.intent === "count") {
    const author = people.find(person => text.toLowerCase().includes(person.name.toLowerCase()));
    if (author) take(new RegExp(`\\b(?:(?:has|have|did|by|from)\\s+)?${author.name}`, "i"), () => { plan.author = author.name; });
    plan.kind = memoryKinds.find(kind => new RegExp(`\\b${kind}s\\b`, "i").test(text));
    plan.groupBy = countGroups.find(([, pattern]) => pattern.test(text))![0];
    take(groupPhrase, () => {});
    take(/\babout (.+?)\??$/i, ([, subject]) => { plan.query = subject.trim(); });
    // What has to occur exactly is counted as such and not once more as words.
    for (const text of plan.exact) plan.query = plan.query.replace(text, " ").replace(/["“”]/g, " ").replace(/\s+/g, " ").trim();
    return plan;
  }
  // The measure asked for is rarely repeated in the answer: "how long" is answered by "90 days".
  plan.query = text.replace(/\bhow (long|often|frequently|quickly|far|deep|large|big|old|much|many)\b/gi, " ").replace(/\s+/g, " ").trim();
  return plan;
}

const stemsOf = (text: string) => new Set(queryWords(text).map(stem));

/** The share of the question's words that appear in a text, ignoring word endings. */
export function coverage(question: string, text: string): number {
  const wanted = [...stemsOf(question)];
  const present = stemsOf(text);
  return wanted.length ? wanted.filter(word => present.has(word)).length / wanted.length : 0;
}

/** Orders texts by the question words they contain. A word that few of the texts share counts more. Ties keep their order. */
export function orderByRelevance<T>(question: string, items: T[], textOf: (item: T) => string): T[] {
  const entries = items.map(item => ({ item, stems: stemsOf(textOf(item)) }));
  const weights = [...stemsOf(question)].map(word => ({ word, weight: Math.log(1 + items.length / (1 + entries.filter(entry => entry.stems.has(word)).length)) }));
  const score = (stems: Set<string>) => weights.reduce((sum, { word, weight }) => sum + (stems.has(word) ? weight : 0), 0);
  return entries.map(entry => ({ item: entry.item, score: score(entry.stems) })).sort((a, b) => b.score - a.score).map(entry => entry.item);
}

/** The sentence of a passage that shares the most words with the question. */
export function bestSentence(question: string, passage: string): string {
  const sentences = passage.replace(/^#.*$/gm, "").split(/(?<=[.!?])\s+|\n+/).map(sentence => sentence.trim()).filter(Boolean);
  return orderByRelevance(question, sentences, sentence => sentence)[0] ?? "";
}
