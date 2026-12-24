/** Decides whether a response is right. It knows responses and expectations only, nothing about how they were fetched. */
import type { AgentAnswer, Facet, FurtherSearch, Person, ReefCall, SearchHit, SearchResponse } from "../apps/web/lib/contract";
import { emptyAnswerProblems, plainText, states, statesAsCurrent, statesAsEarlier, valueProblems } from "./answer-checks";
import { digestOf, idSet } from "./hard2-corpus";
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
  hits?: Listed[]; results?: Listed[]; records?: Listed[]; total?: number | null; threads?: number | null; facets?: Facet[]; notices?: string[]; fit?: string | null; correctedQuery?: string | null; searches?: FurtherSearch[];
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
  /** False when the request did not ask for counts. Otherwise a missing total is no zero. */
  counted?: boolean;
}

/** What is wrong with a response. */
export function stepProblems(answer: Answer, expect: Expect, { earlier = () => undefined, question = "", counted = true }: Around = {}): string[] {
  const { status, ids } = answer;
  const body = bodyOf(answer);
  const wanted = expect.status ?? 200;
  if (status !== wanted) return [`Status ${status} instead of ${wanted}${typeof (body as { error?: string }).error === "string" ? `: ${(body as { error?: string }).error}` : ""}`];
  const problems: string[] = [];
  const check = (right: boolean, problem: () => string) => { if (!right) problems.push(problem()); };
  const { first, exactly, conversations, exactlySaved, sequence, order, total, threads, none, absent, facets, notice, sameAs, refusal, answer: said, tally, lists, values, rows, truncated, cell } = expect;
  // "Not found" with anything else in it would tell more than that.
  if ([401, 403, 404].includes(status)) {
    const others = Object.keys(typeof answer.body === "object" && answer.body !== null ? answer.body : { text: "" }).filter(key => key !== "error");
    check(!others.length, () => `The refusal also has ${others.join(", ")}`);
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
  }
  for (const id of absent ?? []) check(!ids.includes(id), () => `${id} is still in the results`);
  for (const [field, counts] of Object.entries(facets ?? {})) {
    const found = countsOf(body.facets, field);
    const different = [...new Set([...Object.keys(counts), ...Object.keys(found)])].filter(value => counts[value] !== found[value]);
    check(!different.length, () => `Counts by ${field}: ${different.slice(0, 4).map(value => `${value} has ${found[value] ?? 0} instead of ${counts[value] ?? 0}`).join(", ")}`);
  }
  if (notice) check(Boolean(body.notices?.length), () => "The page does not say what it did not understand");
  if (sameAs) {
    const other = earlier(sameAs.step);
    check(other !== undefined && other.status === status && comparable(other.body, sameAs.swap) === comparable(answer.body, sameAs.swap), () => `Not the same response as "${sameAs.step}", which tells that something is there`);
  }
  if (refusal) problems.push(...refusalProblems(answer.body as AgentAnswer, question));
  if (said) problems.push(...agentProblems(answer, said, question));
  if (tally) problems.push(...tallyProblems((answer.body as AgentAnswer).answer ?? "", tally));
  for (const [path, set] of Object.entries(lists ?? {})) {
    const list = at(answer.body, path);
    check(Array.isArray(list) && isSet(list.map(({ id }: { id: string }) => id), set), () => `${path}: ${Array.isArray(list) ? describeSet(list.map(({ id }: { id: string }) => id), set) : "missing"}`);
  }
  for (const [path, value] of Object.entries(values ?? {})) check(at(answer.body, path) === value, () => `${path} is ${JSON.stringify(at(answer.body, path))} instead of ${JSON.stringify(value)}`);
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
export function lookProblems(answer: Answer, { find, weakly }: Pick<Look, "find" | "weakly">): string[] {
  if (find !== "nothing") return stepProblems(answer, { first: find });
  if (weakly && answer.status === 200 && answer.ids.length === weakly.length && weakly.every(id => answer.ids.includes(id)) && bodyOf(answer).fit === "weak") return [];
  return stepProblems(answer, { none: true });
}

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

/** Reads "- general: 4", "| general | 4 |" and "4 in general". */
function tallyProblems(answer: string, { counts, total }: Tally): string[] {
  const lines = plainText(answer).split(/\n|[;,](?=\s)/);
  const named = Object.entries(counts).map(([name, right]) => {
    const own = new RegExp(`(?<![\\p{L}\\p{N}-])${name.toLowerCase().replaceAll("-", "[- ]")}(?![\\p{L}\\p{N}-])`, "u");
    const beside = lines.filter(line => own.test(line)).flatMap(line => line.replace(own, " ").match(/(?<![\p{L}\p{N}.])\d+(?![\p{L}\p{N}])/gu)?.map(Number) ?? []);
    return { name, right, beside };
  }).filter(({ beside }) => beside.length);
  const wrong = named.filter(({ right, beside }) => beside.some(value => value !== right));
  return [
    ...wrong.slice(0, 5).map(({ name, right, beside }) => `counts ${beside.join(" and ")} for ${name} instead of ${right}`),
    ...(named.length ? [] : ["gives no count beside a name"]),
    ...(named.length === Object.keys(counts).length || statesAsCurrent(answer, String(total)) ? [] : [`has ${named.length} of ${Object.keys(counts).length} names and not the total of ${total}`]),
  ];
}

/** Rows that Reef read before it dropped private ones are for administrators only. */
export const rowsRead = (body: unknown): string[] => bodyOf({ body }).reef?.some(call => call.exhaustiveSearchCount !== null) ? ["Shows how many rows Reef read, private ones included"] : [];
