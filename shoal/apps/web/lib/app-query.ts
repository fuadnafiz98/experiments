/**
 * Answers a query of Reef from rows of the app database, for the few rows whose write still waits in the queue. It knows the filters,
 * orders and counts that Shoal uses and nothing more. Words are compared with Shoal's own light stemmer, so a rare form of a word can
 * be missing for the seconds until Reef has the row.
 */
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import type { Row } from "@turbopuffer/turbopuffer/resources/namespaces";
import type { DatabaseSync } from "node:sqlite";
import { notIndexed, scoreTexts } from "./common-scale";
import type { Id, SearchScope } from "./contract";
import { differsInOneLetter, indexedWords, stem } from "./highlight";
import { currentRows } from "./index-writes";
import { wildcardRanges } from "./marks";
import { embeddingModel, localEmbeddingModel, textAttribute } from "./namespaces";
import { type Waiting, waits } from "./outdated";
import type { Query, Result } from "./scoped";
import * as store from "./store";

type Values = Record<string, unknown>;
type Scored = { id: string; $dist: number };

const ideographs = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u;
/** Words as they are in the index: without the most common ones, and Chinese and Japanese characters by themselves. */
const tokensOf = (text: string): string[] => indexedWords(text).flatMap(word => ideographs.test(word) ? word.match(/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]|[^\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]+/gu)! : [word]).filter(word => !notIndexed.has(word));

const ending = /^(?:e|es|ed|ing|ings|s|ion|ions|ation|ations|ate|ates|ated|ating|al|ive|able)?$/;
/** The same word in another form. The index cuts more endings than Shoal's stemmer does, "calibration" and "calibrate" are one word there. */
function isSameWord(a: string, b: string): boolean {
  if (stem(a) === stem(b)) return true;
  let same = 0;
  while (same < a.length && a[same] === b[same]) same++;
  return same >= 5 && ending.test(a.slice(same)) && ending.test(b.slice(same));
}

const has = (tokens: string[], word: string) => tokens.some(token => isSameWord(token, word));

function matchesPattern(text: string, value: string): boolean {
  const ignoreCase = value.startsWith("(?i)");
  const source = ignoreCase ? value.slice(4) : value;
  // A star inside a name, see `wildcardParts`. JavaScript would try every way to share the text among several.
  if (source.includes("\\S*")) return wildcardRanges(text, "", source.split("\\S*")).length > 0;
  return new RegExp(source, ignoreCase ? "i" : "").test(text);
}

/** Order of two values of an attribute. Times are written in one format everywhere, but compared as times anyway. */
function compare(a: unknown, b: unknown): number {
  if (typeof a === "number" && typeof b === "number") return a - b;
  const times = [Date.parse(String(a)), Date.parse(String(b))];
  if (/^\d{4}-\d{2}-\d{2}T/.test(String(a)) && !times.some(Number.isNaN)) return times[0]! - times[1]!;
  return String(a) < String(b) ? -1 : Number(String(a) > String(b));
}

/** Whether a row meets a filter. The attributes have the names of the index. */
export function meets(row: Values, filter: Filter): boolean {
  if (filter[0] === "And") return (filter[1] as Filter[]).every(one => meets(row, one));
  if (filter[0] === "Or") return (filter[1] as Filter[]).some(one => meets(row, one));
  if (filter[0] === "Not") return !meets(row, filter[1] as Filter);
  const [field, operator, value, options] = filter as unknown as [string, string, unknown, { last_as_prefix?: boolean } | undefined];
  const own = row[field] ?? null;
  const equals = (wanted: unknown) => typeof wanted === "boolean" ? Boolean(own) === wanted : own === wanted;
  switch (operator) {
    case "Eq": return equals(value ?? null);
    case "NotEq": return !equals(value ?? null);
    case "In": return (value as unknown[]).some(equals);
    case "NotIn": return !(value as unknown[]).some(equals);
    case "Gt": return own !== null && compare(own, value) > 0;
    case "Gte": return own !== null && compare(own, value) >= 0;
    case "Lt": return own !== null && compare(own, value) < 0;
    case "Lte": return own !== null && compare(own, value) <= 0;
  }
  const text = String(own ?? "");
  const typed = String(value);
  switch (operator) {
    case "Regex": return matchesPattern(text, typed);
    // Shoal only asks for a name anywhere in the text.
    case "Glob": return text.includes(typed.slice(1, -1));
    case "IGlob": return text.toLowerCase().includes(typed.slice(1, -1).toLowerCase());
  }
  const tokens = tokensOf(text);
  const wanted = tokensOf(typed);
  switch (operator) {
    case "ContainsAnyToken": return wanted.some(word => has(tokens, word));
    case "ContainsAllTokens": return wanted.length > 0 && wanted.every((word, index) => options?.last_as_prefix && index === wanted.length - 1 ? tokens.some(token => token.startsWith(word)) : has(tokens, word));
    case "ContainsTokenSequence": return wanted.length > 0 && tokens.some((_, start) => wanted.every((word, index) => tokens[start + index] !== undefined && isSameWord(tokens[start + index]!, word)));
    case "Fuzzy": return wanted.some(word => tokens.some(token => token === word || (word.length >= 6 && differsInOneLetter(token, word))));
  }
  throw new Error(`Shoal cannot answer the filter ${operator} itself.`);
}

/** Reef's local model counts words, so the angle between two texts follows from their words alone. */
function wordDistance(a: string, b: string): number {
  const counts = (text: string) => { const found = new Map<string, number>(); for (const word of text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []) found.set(word, (found.get(word) ?? 0) + 1); return found; };
  const [first, second] = [counts(a), counts(b)];
  const length = (words: Map<string, number>) => Math.sqrt([...words.values()].reduce((sum, count) => sum + count * count, 0)) || 1;
  return 1 - [...first].reduce((sum, [word, count]) => sum + count * (second.get(word) ?? 0), 0) / (length(first) * length(second));
}

/** The sums that `boosts.ts` asks for. */
function valueOf(row: Values, expression: unknown): number {
  const [name, first, second] = expression as [string, unknown, unknown];
  if (name === "Sum") return (first as unknown[]).reduce<number>((sum, part) => sum + valueOf(row, part), 0);
  if (name === "Product") return (first as number) * valueOf(row, second);
  if (name === "Decay") {
    const [, [, attribute], origin] = first as [string, [string, string], string];
    const days = Number.parseFloat((second as { midpoint: string }).midpoint);
    return 1 / (1 + Math.abs(Date.parse(String(row[attribute])) - Date.parse(origin)) / 86_400_000 / days);
  }
  return Number(meets(row, expression as Filter));
}

/** Matches of Reef whose scores show how its numbers compare with those that Shoal computes. */
const comparedScores = 40;

/** BM25 for the rows that wait. Reef's own rows say how rare each word is, and that both count alike. */
function scoreByWords(db: DatabaseSync, scope: SearchScope, namespace: string, rows: Row[], typed: string, known: Scored[], channelIds: Id[]): Scored[] {
  const attribute = textAttribute[scope];
  const words = [...new Map(tokensOf(typed).map(word => [stem(word), word])).values()];
  const texts = new Map(rows.map(row => [String(row.id), String(row[attribute])]));
  const sample = store.indexedTexts(db, scope, known.slice(0, words.length > 1 ? 300 : comparedScores).map(({ id }) => id));
  const containing = (word: string, from: Map<Id, string>) => [...from].filter(([, text]) => has(tokensOf(text), word)).map(([id]) => id);
  const found = words.map(word => ({ word, ids: [...containing(word, texts), ...words.length > 1 ? containing(word, sample) : known.map(({ id }) => id)] }));
  const matching = new Set(found.flatMap(({ ids }) => ids.filter(id => texts.has(id))));
  if (!matching.size) return [];
  const scores = scoreTexts(found, new Map([...sample, ...texts]), store.textStatistics(db, scope, namespace, channelIds));
  const compared = known.filter(({ id }) => sample.has(id) && !texts.has(id)).slice(0, comparedScores);
  const own = compared.reduce((sum, { id }) => sum + (scores.get(id) ?? 0), 0);
  const scale = own > 0 ? compared.reduce((sum, { $dist }) => sum + $dist, 0) / own : 1;
  return [...matching].map(id => ({ id, $dist: (scores.get(id) ?? 0) * scale }));
}

/** The order of a list by attributes, as Reef takes it: ["ts", "desc"] or [["ts", "desc"], ["id", "asc"]]. Null for any other order. */
function attributesOf(rank: unknown): [string, "asc" | "desc"][] | null {
  const keys = (Array.isArray((rank as unknown[])[0]) ? rank : [rank]) as [string, "asc" | "desc"][];
  return keys.every(key => key.length === 2 && (key[1] === "asc" || key[1] === "desc")) ? keys : null;
}

/**
 * One result out of what Reef said and what the app knows better. `result` has only rows that passed the second check, with the
 * attributes that the app has for them.
 */
export function completed(db: DatabaseSync, scope: SearchScope, namespace: string, query: Query, result: Result, waiting: Waiting, channelIds: Id[]): Result {
  const rank = query.rank_by as unknown[] | undefined;
  const kept = (result.rows ?? []).filter(row => !waits(waiting, scope, String(row.id)));
  const rows = waiting.rows.filter(row => !query.filters || meets(row, query.filters as Filter));
  if (!rank) return { ...result, aggregation_groups: [...result.aggregation_groups ?? [], ...groupsOf(db, scope, namespace, query, rows, waiting)] };

  const byAttributes = attributesOf(rank);
  let own: Row[];
  let order: (a: Row, b: Row) => number;
  if (byAttributes) {
    own = rows.map(row => ({ ...row, $dist: 0 }) as Row);
    order = (a, b) => { for (const [field, direction] of byAttributes) { const difference = compare(a[field], b[field]); if (difference) return direction === "asc" ? difference : -difference; } return 0; };
  } else {
    const [attribute, method, typed] = rank as [string, string, unknown];
    const known = kept.map(row => ({ id: String(row.id), $dist: Number(row.$dist) }));
    let scored: Scored[];
    if (method === "BM25") scored = scoreByWords(db, scope, namespace, rows, String(typed), known, channelIds);
    else if (method === "ANN") {
      // What a neural model makes of a text is not known before it has it. Until then the text is found by its words.
      const wanted = String((typed as unknown[])[1]);
      scored = embeddingModel() === localEmbeddingModel ? rows.map(row => ({ id: String(row.id), $dist: wordDistance(wanted, String(row[attribute])) })) : [];
    } else scored = rows.map(row => ({ id: String(row.id), $dist: valueOf(row, rank) }));
    const byId = new Map(rows.map(row => [String(row.id), row]));
    own = scored.map(({ id, $dist }) => ({ ...byId.get(id)!, id, $dist }) as Row);
    order = (a, b) => (method === "ANN" ? Number(a.$dist) - Number(b.$dist) : Number(b.$dist) - Number(a.$dist)) || (String(a.id) < String(b.id) ? -1 : 1);
  }
  const merged = own.length ? [...kept, ...own].sort(order) : kept;
  const { total, per } = (typeof query.limit === "object" ? query.limit : { total: query.limit }) as { total?: number; per?: { attributes: string[]; limit: number } };
  const seen = new Map<string, number>();
  const limited = !per ? merged : merged.filter(row => {
    const value = JSON.stringify(per.attributes.map(attribute => row[attribute]));
    seen.set(value, (seen.get(value) ?? 0) + 1);
    return seen.get(value)! <= per.limit;
  });
  return { ...result, rows: limited.slice(0, total) };
}

/** Counts of the rows that wait. */
function groupsOf(db: DatabaseSync, scope: SearchScope, namespace: string, query: Query, rows: Row[], waiting: Waiting): NonNullable<Result["aggregation_groups"]> {
  const fields = [query.group_by ?? []].flat().map(String);
  const groups = Map.groupBy(rows, row => JSON.stringify(fields.map(field => row[field] ?? null)));
  return [...groups.values()].map(group => ({
    ...Object.fromEntries(fields.map(field => [field, group[0]![field]])),
    ...Object.fromEntries(Object.entries(query.aggregate_by ?? {}).map(([name, aggregate]) => {
      const [kind, attribute = ""] = aggregate as unknown as [string, string?];
      if (kind === "Sum") return [name, group.reduce((sum, row) => sum + Number(row[attribute]), 0)];
      if (kind === "CountDistinct") return [name, [...new Set(group.map(row => row[attribute]))].filter(value => !countedByReef(db, scope, namespace, query, waiting, attribute, value, fields.map(field => [field, group[0]![field]]))).length];
      return [name, group.length];
    })),
  })) as NonNullable<Result["aggregation_groups"]>;
}

/** Whether Reef has another row of the same thread in the same group, so that it counted the thread already. */
function countedByReef(db: DatabaseSync, scope: SearchScope, namespace: string, query: Query, waiting: Waiting, attribute: string, value: unknown, group: [string, unknown][]): boolean {
  if (scope !== "messages" || attribute !== "conversation_id") return false;
  const others = (db.prepare("SELECT id FROM messages WHERE (thread_id = ? OR id = ?) AND substr(ts, 1, 4) = ?").all(String(value), String(value), namespace.slice(-4)) as { id: Id }[]).map(({ id }) => id).filter(id => !waiting.ids.has(id));
  return currentRows(db, namespace, others).some(row => (!query.filters || meets(row, query.filters as Filter)) && group.every(([field, own]) => row[field] === own));
}
