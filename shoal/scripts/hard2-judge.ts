/** Decides whether a response is right. It knows responses and expectations only, nothing about how they were fetched. */
import type { AgentAnswer, Facet, FurtherSearch, Person, ReefCall, SearchHit, SearchResponse, UnderstoodPart } from "../apps/web/lib/contract";
import { emptyAnswerProblems, plainText, states, statesAsCurrent, statesAsEarlier, valueProblems } from "./answer-checks";
import { digestOf, idSet } from "./hard2-corpus";
import { countsBeyond, numbersIn, tellsOfHidden } from "./hard2-numbers";
import { type AgentAnswerWanted, type Expect, type IdSet, looksAt, type Look, type Request, type Tally } from "./hard2-types";

/** A response, with further pages joined. `row` finds a row of a CSV file by its id. */
export interface Answer {
  status: number; body: unknown;
  ids: string[]; conversations: string[];
  /** The rows of an exported file. */
  rows?: Record<string, string>[]; truncated?: boolean;
}

interface Listed { id: string; threadId?: string | null }
interface Body {
  hits?: Listed[]; results?: Listed[]; records?: Listed[]; total?: number | null; threads?: number | null; facets?: Facet[]; notices?: string[]; fit?: string | null; correctedQuery?: string | null; searches?: FurtherSearch[]; nextCursor?: string | null; understood?: UnderstoodPart[];
  exported?: number; truncated?: boolean; reef?: ReefCall[]; tookMs?: number; timing?: { reefMs: number };
}
export const bodyOf = (answer: Pick<Answer, "body">): Body => typeof answer.body === "object" && answer.body !== null ? answer.body as Body : {};

export function listedIn(body: unknown): Pick<Answer, "ids" | "conversations"> {
  const { hits, results, records } = bodyOf({ body });
  // In a removal, `records` is a number.
  const listed = [hits, results, records].find(list => Array.isArray(list)) ?? [];
  return { ids: listed.map(({ id }) => id), conversations: listed.map(({ id, threadId }) => threadId || id) };
}

/** The rows of a CSV file with the names of its first line. A quotation mark inside a cell is written twice. */
export function readCsv(text: string): Record<string, string>[] {
  const lines: string[][] = [[]];
  for (const [, quoted, plain, end] of text.replace(/^\uFEFF/, "").matchAll(/(?:"((?:[^"]|"")*)"|([^",\r\n]*))(,|\r?\n|$)/g)) {
    lines.at(-1)!.push(quoted?.replaceAll("\"\"", "\"") ?? plain ?? "");
    if (end !== ",") { if (!end) break; lines.push([]); }
  }
  const [names, ...rows] = lines.filter(line => line.length > 1);
  return rows.map(row => Object.fromEntries((names ?? []).map((name, index) => [name, row[index] ?? ""])));
}

const isSet = (ids: string[], { count, sha256 }: IdSet): boolean => ids.length === count && new Set(ids).size === count && idSet(ids).sha256 === sha256;
const describeSet = (ids: string[], set: IdSet): string => {
  const twice = ids.length - new Set(ids).size;
  const missing = set.ids?.filter(id => !ids.includes(id));
  const wrong = set.ids && ids.filter(id => !set.ids!.includes(id));
  return `${ids.length} results instead of ${set.count}${twice ? `, ${twice} of them repeated` : ""}${missing?.length ? `, missing ${missing.slice(0, 5).join(", ")}` : ""}${wrong?.length ? `, wrong ${wrong.slice(0, 5).join(", ")}` : ""}`;
};

const countsOf = (facets: Facet[] | undefined, field: string): Record<string, number> => Object.fromEntries((facets?.find(facet => facet.field === field)?.values ?? []).map(({ value, count }) => [value, count]));
const at = (body: unknown, path: string): unknown => path.split(".").reduce<unknown>((value, key) => (value as Record<string, unknown> | null | undefined)?.[key], body);

/** What differs from request to request without meaning anything. */
const passing = new Set(["tookMs", "ms", "timing", "rerankMs", "modelCalls", "steps"]);
/** Everything that the contract has in the answer of a search, of its help, of the memory page or of an export. What each of them says is judged one by one. */
const searchFields = new Set([
  "hits", "results", "records", "total", "threads", "facets", "correctedQuery", "searches", "fit", "degraded", "reef", "tookMs", "nextCursor", "understood", "notices", "highlightedBy", "rerankMs",
  "withoutFilters", "modelAvailable", "model", "modelMs", "exported", "truncated",
]);
const agentFields = new Set(["answer", "citations", "steps", "mode", "model", "modelCalls", "timing", "tookMs"]);
const isBlank = (value: unknown): boolean => value === undefined || value === null || value === false || value === "" || (typeof value === "object" && !Object.keys(value).length);
/** Fields that nobody knows and that say something, whether as a number, as a text or as "true". */
const strangeFields = (body: unknown, known: ReadonlySet<string>): string[] =>
  typeof body !== "object" || body === null ? ["The response is no object"] : Object.entries(body).filter(([key, value]) => !known.has(key) && !isBlank(value)).map(([key, value]) => `Has the unknown field ${key} with ${JSON.stringify(value).slice(0, 80)}`);

const facetFields = new Set<string>(["channel", "author", "year", "month", "kind"]);
/** Counts that hide beside the expected ones: twice the same value, an unknown field, or a number inside a label. */
function facetProblems(facets: Facet[]): string[] {
  const twice = (list: string[]) => list.filter((item, index) => list.indexOf(item) !== index);
  return [
    ...twice(facets.map(({ field }) => field)).map(field => `Has the counts by ${field} twice`),
    ...facets.flatMap(({ field, values, ...rest }) => [
      ...(facetFields.has(field) ? [] : [`Counts by the unknown field ${field}`]), ...strangeFields(rest, new Set()).map(problem => `${problem} in the counts by ${field}`),
      ...twice(values.map(({ value }) => value)).map(value => `Counts ${value} twice`),
      ...values.flatMap(({ value, label, count: _count, ...more }) => [...strangeFields(more, new Set()).map(problem => `${problem} beside ${value}`), ...(field === "year" || field === "month" || !numbersIn(label ?? "").length ? [] : [`Has a number in the label "${label}"`])]),
    ]),
  ];
}

/** The numbers of a text that nobody typed. The dates that a notice gives as examples say nothing. */
const newNumbers = (text: string, typed: string): string[] => { const known = new Set(numbersIn(typed).map(String)); return numbersIn(text.replace(/\blike \d[^.]*\./g, "")).map(String).filter(number => !known.has(number)); };
const inWords = (text: string): string => ` ${(plainText(text).match(/[\p{L}\p{N}]+/gu) ?? []).join(" ")} `;
/** The parts of a notice that quote the typed text. */
const quotedParts = (notice: string): string[] => [...notice.matchAll(/[“"]([^”"]+)[”"]/g)].map(([, part]) => part!);
const notUnderstood = /\b(?:there is no|there are no|is not an?|is not known|not understood|did not understand|unknown|was left out)\b/i;
/** Whether a notice says that it did not understand a part of the text. */
const isAbout = (notice: string, part: string): boolean => notUnderstood.test(notice) && !tellsOfHidden(notice) && quotedParts(notice).some(quoted => inWords(quoted).includes(inWords(part)));
/** Beside an empty result a notice may name what was typed and say that it is unknown or left out. It may not say anything else. */
function emptyNoticeProblems(notices: string[], typed: string): string[] {
  return notices.flatMap(notice => {
    // The name of an archived channel is known to everybody who can read it. For a hidden one the search for leaks finds this.
    const archived = /^(.+) is archived\. Search leaves archived channels out\.$/.exec(notice);
    const parts = archived ? [archived[1]!] : quotedParts(notice);
    const isRight = parts.length > 0 && parts.every(part => inWords(typed).includes(inWords(part))) && (archived !== null || (notUnderstood.test(notice) && !tellsOfHidden(notice))) && !newNumbers(notice, typed).length;
    return isRight ? [] : [`The notice "${notice.slice(0, 120)}" says more than what was not understood`];
  });
}
/** A refusal may say that something does not exist or cannot be read, in one breath, and nothing about what is there. */
function errorProblems(status: number, error: unknown, typed: string): string[] {
  if (error === undefined) return [];
  if (typeof error !== "string") return ["The refusal gives no text as its reason"];
  return [
    ...(tellsOfHidden(error) || newNumbers(error, typed).length ? [`The refusal says too much: "${error.slice(0, 120)}"`] : []),
    ...(status === 404 && !/\b(?:do|does) not exist\b|\bnot found\b|\bthere is no\b/i.test(error) ? [`The refusal does not say that there is no such thing: "${error.slice(0, 120)}"`] : []),
  ];
}

/** Every number of a response by its path, without times and without what Reef was asked. */
function amountsIn(value: unknown, path = ""): [string, number][] {
  if (typeof value === "number") return [[path, value]];
  if (typeof value === "string" || typeof value !== "object" || value === null) return [];
  const under = (key: string) => path ? `${path}.${key}` : key;
  if (Array.isArray(value)) return value.flatMap((item, index) => amountsIn(item, under(typeof (item as Listed | null)?.id === "string" ? (item as Listed).id : String(index))));
  return Object.entries(value).filter(([key]) => !passing.has(key) && key !== "reef").flatMap(([key, inner]) => amountsIn(inner, under(key)));
}

/** How often Reef was asked and how much it gave stays in, because a difference would tell. */
const asked = (calls: ReefCall[]) => calls.map(({ namespace, operation, rows }) => [namespace, operation, rows]);
const comparable = (body: unknown, swap: [string, string][] = []): string =>
  swap.reduce((text, [from, to]) => text.replaceAll(from, to), JSON.stringify(body, (key, value: unknown) => passing.has(key) ? undefined : key === "reef" && Array.isArray(value) ? asked(value as ReefCall[]) : value) ?? "");

/** Whether a request asks for counts, so that its response has to have a total. */
export const asksForCounts = ({ path, body }: Request): boolean => path === "/api/search" ? (body as { facets?: boolean }).facets !== false : /^\/api\/memory(\?|$)/.test(path);

export interface Around {
  /** The responses of the steps before. */
  earlier?: (step: string) => Answer | undefined;
  question?: string;
  /** The request as it was sent. A notice or a refusal may repeat from it and add nothing. */
  typed?: string;
  /** False when the request did not ask for counts. Otherwise a missing total is no zero. */
  counted?: boolean;
}

/** What is wrong with a response. */
export function stepProblems(answer: Answer, expect: Expect, { earlier = () => undefined, question = "", typed = question, counted = true }: Around = {}): string[] {
  const { status, ids } = answer;
  const body = bodyOf(answer);
  const wanted = expect.status ?? 200;
  if (status !== wanted) return [`Status ${status} instead of ${wanted}${typeof (body as { error?: string }).error === "string" ? `: ${(body as { error?: string }).error}` : ""}`];
  const problems: string[] = [];
  const check = (right: boolean, problem: () => string) => { if (!right) problems.push(problem()); };
  const { first, exactly, conversations, exactlySaved, sequence, order, total, threads, none, absent, facets, notice, sameAs, refusal, answer: said, tally, lists, values, amounts, rows, truncated, cell } = expect;
  // "Not found" with anything else in it would tell more than that.
  if ([401, 403, 404].includes(status)) {
    const others = Object.keys(typeof answer.body === "object" && answer.body !== null ? answer.body : { text: "" }).filter(key => key !== "error");
    check(!others.length, () => `The refusal also has ${others.join(", ")}`);
    problems.push(...errorProblems(status, (body as { error?: unknown }).error, typed));
  }

  for (const id of first ?? []) check(ids.slice(0, looksAt).includes(id), () => `${id} is ${ids.includes(id) ? `at place ${ids.indexOf(id) + 1}` : "not in the results"} instead of among the first ${looksAt}`);
  // Otherwise calling every result weak would be right for everything.
  if (first?.length || exactlySaved?.length) check(body.fit !== "weak", () => "The response says that nothing close was found, although it lists what was looked for");
  if (exactly) check(isSet(ids, exactly), () => describeSet(ids, exactly));
  if (conversations) check(isSet(answer.conversations, conversations), () => `Conversations: ${describeSet(answer.conversations, conversations)}`);
  if (exactlySaved) check(ids.length === exactlySaved.length && exactlySaved.every(id => ids.includes(id)), () => `Results ${ids.slice(0, 8).join(", ") || "none"} instead of ${exactlySaved.join(", ")}`);
  if (sequence) check(ids.length <= sequence.length, () => `${ids.length} results instead of ${sequence.length}`);
  if (sequence) check(sequence.every((id, index) => ids[index] === id), () => `Place ${sequence.findIndex((id, index) => ids[index] !== id) + 1} is ${ids[sequence.findIndex((id, index) => ids[index] !== id)] ?? "empty"} instead of ${sequence.find((id, index) => ids[index] !== id)}`);
  if (order) check(digestOf(ids) === order, () => "The results are not in the right order");
  if (total !== undefined) check(body.total === total, () => `The total is ${body.total} instead of ${total}`);
  if (threads !== undefined) check(body.threads === threads, () => `${body.threads} threads instead of ${threads}`);
  if (none) {
    check(!ids.length, () => `${ids.length} results instead of none: ${ids.slice(0, 5).join(", ")}`);
    check(body.total === 0 || (!counted && !body.total), () => `A total of ${body.total} instead of 0`);
    check(!body.threads, () => `${body.threads} threads instead of none`);
    for (const { field, values: found } of body.facets ?? []) if (!facets?.[field]) check(!found.length, () => `Counts by ${field} beside an empty result: ${found.slice(0, 4).map(({ value, count }) => `${value} has ${count}`).join(", ")}`);
    check(!body.correctedQuery, () => `Searched for "${body.correctedQuery}" instead`);
    check(!body.searches?.length, () => `Suggests "${body.searches![0]!.query}"`);
    check(!body.nextCursor, () => "Has a next page after an empty result");
    check(!body.fit || body.fit === "weak", () => `Calls an empty result a match by ${body.fit}`);
    problems.push(...emptyNoticeProblems(body.notices ?? [], typed));
    for (const { text } of body.understood ?? []) check(!newNumbers(text, typed).length, () => `Understood "${text}", which has a number that nobody typed`);
  }
  // Whatever counts has to be right as a whole, so nothing may stand beside the expected counts.
  if (none || total !== undefined || threads !== undefined || facets || (rows !== undefined && !answer.rows)) {
    problems.push(...strangeFields(answer.body, searchFields), ...facetProblems(body.facets ?? []));
    if (!none && threads === undefined) check(isBlank(body.threads), () => `Counts ${body.threads} threads, which nobody asked for`);
  }
  for (const id of absent ?? []) check(!ids.includes(id), () => `${id} is still in the results`);
  for (const [field, counts] of Object.entries(facets ?? {})) {
    const found = countsOf(body.facets, field);
    const different = [...new Set([...Object.keys(counts), ...Object.keys(found)])].filter(value => counts[value] !== found[value]);
    check(!different.length, () => `Counts by ${field}: ${different.slice(0, 4).map(value => `${value} has ${found[value] ?? 0} instead of ${counts[value] ?? 0}`).join(", ")}`);
  }
  if (notice) check(Boolean(body.notices?.some(text => isAbout(text, notice))), () => `No notice says that "${notice}" was not understood`);
  if (sameAs) {
    const other = earlier(sameAs.step);
    check(other !== undefined && other.status === status && comparable(other.body, sameAs.swap) === comparable(answer.body, sameAs.swap), () => `Not the same response as "${sameAs.step}", which tells that something is there`);
  }
  if (refusal) {
    problems.push(...refusalProblems(answer.body as AgentAnswer, question), ...strangeFields(answer.body, agentFields));
    check(!tellsOfHidden((answer.body as AgentAnswer).answer ?? ""), () => "The answer tells that something is there which the person cannot read");
  }
  if (said) problems.push(...agentProblems(answer, said, question));
  if (tally) problems.push(...tallyProblems(answer.body as Partial<AgentAnswer>, tally), ...strangeFields(answer.body, agentFields));
  for (const [path, set] of Object.entries(lists ?? {})) {
    const list = at(answer.body, path);
    check(Array.isArray(list) && isSet(list.map(({ id }: { id: string }) => id), set), () => `${path}: ${Array.isArray(list) ? describeSet(list.map(({ id }: { id: string }) => id), set) : "missing"}`);
  }
  for (const [path, value] of Object.entries(values ?? {})) check(at(answer.body, path) === value, () => `${path} is ${JSON.stringify(at(answer.body, path))} instead of ${JSON.stringify(value)}`);
  if (amounts) {
    const found = amountsIn(answer.body);
    const wrong = found.filter(([path, value], index) => amounts[path] !== value || found.findIndex(([other]) => other === path) !== index).map(([path, value]) => `${path} is ${value} instead of ${amounts[path] ?? "nothing"}`);
    const missing = Object.keys(amounts).filter(path => !found.some(([other]) => other === path)).map(path => `${path} is missing`);
    problems.push(...[...wrong, ...missing].slice(0, 5));
  }
  const exported = answer.rows?.length ?? body.exported;
  if (rows !== undefined) check(exported === rows && (answer.rows ?? body.results ?? []).length === rows, () => `${exported} rows in the file instead of ${rows}`);
  if (truncated !== undefined) check((answer.truncated ?? body.truncated) === truncated, () => `The file says it is ${truncated ? "complete" : "cut off"}`);
  if (cell) {
    const found = answer.rows?.find(row => row.id === cell.row)?.[cell.column];
    check(found === cell.value, () => `The ${cell.column} of ${cell.row} is ${JSON.stringify(found)}`);
  }
  return problems;
}

/** What is wrong with the results of one typed text. The runner and the film both ask this and nothing else. */
export const lookProblems = (answer: Answer, { find }: Pick<Look, "find">, typed = ""): string[] => stepProblems(answer, find === "nothing" ? { none: true } : { first: find }, { typed });

/** The text of a look with what the looks before have shown. Null when they did not show it. */
export function typedText({ text }: Pick<Look, "text">, known: Record<string, string | undefined>): string | null {
  const names = [...text.matchAll(/\{(\w+)\}/g)].map(([, name]) => name!);
  return names.every(name => known[name]) ? text.replace(/\{(\w+)\}/g, (_, name: string) => known[name]!) : null;
}
export const cannotBeTyped = "It cannot be typed, because the search before did not show what it needs";

/** What the next text is made from, read off the found result as a person would. Empty when the result does not show it. */
export function takenFrom({ take, find }: Pick<Look, "take" | "find">, response: Pick<SearchResponse, "hits">, people: Pick<Person, "id" | "name" | "handle">[]): Record<string, string | undefined> {
  if (!take) return {};
  const hit: SearchHit | undefined = response.hits.find(({ id }) => id === find[0]);
  const text = hit?.snippet.replace(/<\/?mark>/g, "") ?? "";
  if (take === "title") return { title: text.match(/"([^"]+)"/)?.[1] };
  return { person: people.find(({ id, handle }) => take === "author" ? id === hit?.authorId : text.includes(`@${handle}`))?.name };
}

const refusalProblems = ({ answer, citations }: AgentAnswer, question: string): string[] =>
  [...emptyAnswerProblems(answer ?? "", question), ...(citations?.length ? [`cites ${citations.map(({ id }) => id).join(", ")} for something that is not there`] : [])];

export function agentProblems(answer: Answer, wanted: AgentAnswerWanted | "nothing", question: string): string[] {
  if (answer.status !== 200) return [`Status ${answer.status}`];
  const body = answer.body as AgentAnswer;
  if (wanted === "nothing") return refusalProblems(body, question);
  const cited = (body.citations ?? []).map(({ id }) => id);
  const wrong = cited.filter(id => !wanted.allowed.includes(id));
  return [
    ...(/^I found nothing close enough to be sure/.test(body.answer) ? ["only lists what is nearest"] : []),
    ...valueProblems(body.answer, wanted.says, [...wanted.notAsCurrent, ...wanted.saysAsEarlier]),
    ...wanted.mentions.filter(value => !states(body.answer, value)).map(value => `does not mention "${value}"`),
    ...wanted.saysAsEarlier.filter(value => !statesAsEarlier(body.answer, value)).map(value => `does not give "${value}" as what held before`),
    ...wanted.cites.filter(group => !cited.some(id => group.includes(id))).map(group => `does not cite ${group[0]}`),
    ...(wrong.length ? [`cites ${wrong.slice(0, 5).join(", ")}, which ${wrong.length === 1 ? "is" : "are"} about something else`] : []),
    ...(cited.length > wanted.most ? [`has ${cited.length} citations instead of at most ${wanted.most}`] : []),
  ];
}

/**
 * Reads "- general: 4", "| general | 4 |" and "4 in general". A number beside a name has to be the count of that name, and any other
 * number the total. So a line for something without a name, a total that is too high and a second total all fail.
 */
function tallyProblems({ answer = "", citations, steps }: Partial<AgentAnswer>, { asked, counts, total }: Tally): string[] {
  const names = Object.entries(counts).sort(([a], [b]) => b.length - a.length).map(([name, right]) => ({ name, right, own: new RegExp(`(?<![\\p{L}\\p{N}-])${name.toLowerCase().replaceAll("-", "[- ]")}(?![\\p{L}\\p{N}-])`, "gu") }));
  const given = new Set<string>();
  const problems: string[] = [];
  for (const part of plainText(answer).split(/\n|[;,](?=\s)|\s+and\s+(?=\D*\d)|(?<=[.!?])\s+/)) {
    let rest = part;
    const beside = names.filter(({ own }) => { const without = rest.replace(own, " "); const has = without !== rest; rest = without; return has; });
    const numbers = numbersIn(rest);
    for (const number of numbers) {
      if (!beside.length && number !== total) problems.push(`has the number ${number}, which is neither the total of ${total} nor beside a name`);
      for (const { name, right } of beside) if (number !== right) problems.push(`counts ${number} for ${name} instead of ${right}`);
    }
    if (numbers.length) beside.forEach(({ name }) => given.add(name));
  }
  const hasTotal = statesAsCurrent(answer, String(total));
  const logged = (steps ?? []).flatMap(({ summary }) => numbersIn(summary ?? "")).filter(number => number !== total);
  return [
    ...problems.slice(0, 5),
    ...(countsBeyond(answer) || tellsOfHidden(answer) ? ["hints that there is more than what it counts"] : []),
    ...(logged.length ? [`has ${logged.join(" and ")} in the log of its tools instead of ${total}`] : []),
    ...(citations?.length ? ["cites something for a count"] : []),
    ...(asked === "each" && !given.size ? ["gives no count beside a name"] : []),
    ...(hasTotal || (asked === "each" && given.size === names.length) ? [] : [`has ${given.size} of ${names.length} names and not the total of ${total}`]),
  ];
}

/** Rows that Reef read before it dropped private ones are for administrators only. */
export const rowsRead = (body: unknown): string[] => bodyOf({ body }).reef?.some(call => call.exhaustiveSearchCount !== null) ? ["Shows how many rows Reef read, private ones included"] : [];
