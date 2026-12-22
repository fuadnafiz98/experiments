/** Demo mode's reading of a question: rules that pick an intent and filters. */
import type { MemoryRecord } from "../contract";
import { type MemoryKind, memoryKinds } from "../extract";
import { queryWords, stem } from "../highlight";
import type { CountGroup } from "../search";

export type Intent = "count" | "list" | "experts" | "timeline" | "recent" | "problem" | "owner" | "lookup";

export interface Plan {
  intent: Intent;
  /** The question without filter phrases, used as the search text. */
  query: string;
  channel?: string;
  author?: string;
  from?: string;
  to?: string;
  kind?: MemoryKind;
  status?: MemoryRecord["status"];
  groupBy: CountGroup;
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

const countGroups: [CountGroup, RegExp][] = [
  ["month", /\b(per|by|each|which) month\b|\bbusiest month\b/i],
  ["year", /\b(per|by|each|which) year\b/i],
  ["author", /\b(per|by|each|which) (person|author)\b|\bwho (posts|writes|posted|wrote)\b|\bmost active (person|people)\b/i],
  ["channel", /./],
];

export function planQuestion(question: string, people: { name: string }[], channels: string[]): Plan {
  let text = question.trim().replace(/^in ([^:]{1,60}):\s*/i, (_, channel: string) => `#${channel.replace(/^#/, "")} `);
  const plan: Plan = { intent: patterns.find(([, pattern]) => pattern.test(text))?.[0] ?? "lookup", query: "", groupBy: "channel" };
  const take = (pattern: RegExp, use: (match: RegExpMatchArray) => void) => {
    const match = text.match(pattern);
    if (!match) return;
    use(match);
    text = text.replace(match[0], " ");
  };

  // Longest names first, so #support does not claim a longer channel name.
  const channel = [...channels].sort((a, b) => b.length - a.length).find(name => text.toLowerCase().includes(`#${name.toLowerCase()}`));
  if (channel) take(new RegExp(`(?:\\bin\\s+)?#${channel.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`, "i"), () => { plan.channel = channel; });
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
    take(/\babout (.+?)\??$/i, ([, subject]) => { plan.query = subject; });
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
