/** The agent's tools. Both the scripted planner and the model call them, always as one viewer. */
import type { DatabaseSync } from "node:sqlite";
import { z } from "zod";
import type { Id, MemoryRecord, ReefCall, SearchHit, SearchRequest, SearchScope, ToolStep } from "../contract";
import { memoryKinds } from "../extract";
import { documentChunks, singleNamespace } from "../namespaces";
import { identifierPattern, type Pattern, type TextConditions } from "../query-syntax";
import type { Rarity } from "../closeness";
import { termsOf } from "../highlight";
import { type CountGroup, countMessages, farness, measuresMeaning, search, type SearchFilters } from "../search";
import { readableNow, scopedQuery, type Viewer } from "../scoped";
import * as store from "../store";
import { channelNotFound, type NamedChannel } from "./channels";
import type { Evidence } from "./evidence";
import { orderByRelevance } from "./plan";

export interface AgentContext {
  db: DatabaseSync;
  viewer: Viewer;
  evidence: Evidence;
  steps: ToolStep[];
  onStep?: (step: ToolStep) => void;
  /** How rare the words of the searches so far are in what this person can read. */
  rarity?: Partial<Record<SearchScope, Rarity>>;
  /** The channels that the question names. When one of them cannot be found, no tool answers from another one. */
  named?: NamedChannel[];
}

/** An input the caller can correct. Its message goes back to the model. */
export class ToolInputError extends Error {}

/** Remembers the rarity of the words of a search. */
const learning = (context: AgentContext, scope: SearchScope) => ({ onRarity: ({ frequencies, texts }: Rarity) => {
  const known = context.rarity?.[scope]?.frequencies ?? [];
  context.rarity = { ...context.rarity, [scope]: { frequencies: new Map([...known, ...frequencies]), texts } };
} });

interface Outcome<Result> { summary: string; result: Result; reef: ReefCall[] }
interface Tool<Input extends z.ZodType, Result> {
  description: string;
  input: Input;
  run: (context: AgentContext, input: z.output<Input>) => Promise<Outcome<Result>> | Outcome<Result>;
}
const defineTool = <Input extends z.ZodType, Result>(tool: Tool<Input, Result>) => tool;

/** How well a hit fits by its meaning. "close" ones say something like the query, "loose" ones are only the nearest there are. */
export type Closeness = "close" | "loose";
/** `weak` ones share only ordinary words with the query and are no evidence. */
export interface FoundItem { citation: number; id: Id; closeness?: Closeness; weak?: true; title?: string; channel: string; author: string | null; date: string; text: string; threadId: Id | null; kind: string | null; moreInThread?: number }
export interface FoundRecord { citation: number; closeness?: Closeness; weak?: true; kind: MemoryRecord["kind"]; status: MemoryRecord["status"]; statement: string; topic: string; owner: string | null; channel: string; date: string; threadId: Id | null }

const day = z.string().regex(/^\d{4}-\d{2}-\d{2}$/, "must be a date like 2025-03-31").refine(value => !Number.isNaN(Date.parse(value)), "is not a real date");
const query = z.string().trim().min(1).max(500);
const filterInputs = {
  channel: z.string().max(80).optional().describe("Channel name without #"),
  author: z.string().max(80).optional().describe("Full name or handle of a person"),
  from: day.optional().describe("First day, inclusive"),
  to: day.optional().describe("Last day, inclusive"),
};
/** What a text has to contain, apart from being about the query. */
const textInputs = {
  exact: z.array(z.string().trim().min(2).max(120)).max(5).optional().describe("Phrases, ticket numbers, file names or error codes that have to occur exactly as written, for example ABC-1234"),
  allWords: z.array(z.string().trim().min(2).max(40).regex(/^[\p{L}\p{N}]+$/u, "must be single words")).max(8).optional().describe("Words that all have to occur, in any order and form"),
};
const hasDocument = z.boolean().optional().describe("Only messages that share a document");
const limit = z.number().int().min(1).max(20).default(8);
const sort = z.enum(["relevance", "newest", "oldest"]).default("relevance");
const messageSort = z.enum(["relevance", "recent", "decisions", "newest", "oldest"]).default("relevance").describe("recent and decisions still rank by relevance, but lift new messages or decisions and pinned messages");
const match = z.enum(["both", "meaning", "words"]).default("both").describe("meaning finds other words for the same thing, words finds exact names and numbers");
const modeOf = { both: "hybrid", meaning: "semantic", words: "text" } as const;

const closenessOf = (hit: Pick<SearchHit, "scope" | "distance" | "weak">): { closeness?: Closeness; weak?: true } => {
  const far = farness(hit);
  return { ...(far === null ? {} : { closeness: far <= 0 ? "close" : "loose" }), ...(hit.weak ? { weak: true } : {}) };
};

function conditionsOf({ exact = [], allWords = [] }: { exact?: string[]; allWords?: string[] }): TextConditions | undefined {
  if (!exact.length && !allWords.length) return undefined;
  const patterns = exact.map(identifierPattern).filter((pattern): pattern is Pattern => pattern !== null);
  return { phrases: exact.filter(text => !identifierPattern(text)), all: allWords, patterns };
}

export const channelNamesOf = ({ db, viewer }: Pick<AgentContext, "db" | "viewer">): string[] => {
  const names = store.channelNames(db);
  return viewer.channelIds.flatMap(id => names.get(id) ?? []);
};

/** Why no tool can look into a channel. One the person cannot read is reported exactly like one that does not exist. */
export function channelProblem(context: Pick<AgentContext, "db" | "viewer" | "named">, typed: string): string {
  const { db, viewer: { personId } } = context;
  const name = typed.trim().replace(/^#/, "").toLowerCase();
  if (store.archivedChannels(db, personId).some(channel => channel.name.toLowerCase() === name)) return `${name} is archived. Search leaves archived channels out.`;
  const names = store.channelNames(db);
  // They can read it, but `readingForChatModel` left it out. A model that guesses the name is not told that the channel exists.
  if (context.named?.some(one => one.name === name) && store.searchedChannelIds(db, personId).some(id => names.get(id)?.toLowerCase() === name)) return `${name} is a private channel. The agent leaves private channels out, because their messages do not go to the chat model.`;
  return channelNotFound(name, channelNamesOf(context));
}

/** A model can answer a question about a channel that it cannot find from a similar one, or from all of them. The tools do not let it. */
function requireNamedChannel(context: AgentContext, input: unknown): void {
  const missing = context.named?.find(({ channel }) => !channel);
  if (!missing) return;
  const { channel } = input as { channel?: string };
  const asked = channel?.trim().replace(/^#/, "").toLowerCase();
  if (!asked || !context.named!.some(one => one.channel?.toLowerCase() === asked)) throw new ToolInputError(channelProblem(context, missing.name));
}

function resolveFilters(context: AgentContext, input: { channel?: string; author?: string; from?: string; to?: string }): SearchFilters {
  const { db, viewer } = context;
  const filters: SearchFilters = { from: input.from, to: input.to };
  if (input.channel) {
    const name = input.channel.trim().replace(/^#/, "").toLowerCase();
    const names = store.channelNames(db);
    const id = viewer.channelIds.find(channelId => names.get(channelId)?.toLowerCase() === name);
    if (!id) throw new ToolInputError(channelProblem(context, name));
    filters.channelIds = [id];
  }
  if (input.author) {
    const wanted = input.author.replace(/^@/, "").toLowerCase();
    const person = store.people(db).find(item => item.name.toLowerCase() === wanted || item.handle === wanted);
    if (!person) throw new ToolInputError(`There is no person named "${input.author}".`);
    filters.authorIds = [person.id];
  }
  return filters;
}

const plain = (text: string) => text.replaceAll(/<\/?mark>/g, "");
export const clip = (text: string, length: number) => text.length > length ? `${text.slice(0, length - 1)}…` : text;

function describe({ db }: AgentContext) {
  const channels = store.channelNames(db);
  const people = new Map(store.people(db).map(person => [person.id, person]));
  const byHandle = new Map([...people.values()].map(person => [person.handle, person.name]));
  return {
    channel: (id: Id) => channels.get(id) ?? id,
    person: (id: Id | null) => (id && people.get(id)?.name) || null,
    /** Replaces @handles with names. */
    mentions: (text: string) => text.replace(/@([\w-]+(?:\.[\w-]+)*)/g, (match, handle: string) => byHandle.get(handle) ?? match),
  };
}

async function find(context: AgentContext, scope: Exclude<SearchScope, "memory">, input: { query: string; match?: keyof typeof modeOf; sort: SearchRequest["sort"]; limit: number; channel?: string; author?: string; from?: string; to?: string; exact?: string[]; allWords?: string[]; hasDocument?: boolean; onePerThread?: boolean }): Promise<Outcome<FoundItem[]>> {
  const response = await search(context.db, context.viewer, { ...resolveFilters(context, input), conditions: conditionsOf(input), hasDocument: input.hasDocument, onePerThread: input.onePerThread, query: input.query, scope, mode: modeOf[input.match ?? "both"], sort: input.sort, limit: input.limit }, { facets: false, correct: false, ...learning(context, scope) });
  const names = describe(context);
  const result = response.hits.map(hit => foundItem(context, hit, input.query, names));
  const asked = [input.query, ...input.exact ?? [], ...input.allWords ?? []].filter(Boolean).join(" ");
  return { summary: asked ? `${result.length} ${scope} for "${clip(asked, 60)}"` : `${result.length} newest ${scope}`, result, reef: response.reef };
}

function foundItem(context: AgentContext, hit: SearchHit, query: string, names: ReturnType<typeof describe>): FoundItem {
  const { scope } = hit;
  const label = scope === "documents" ? `Document "${hit.title}"` : `${names.person(hit.authorId) ?? "Someone"} in ${names.channel(hit.channelId)}`;
  return {
    citation: context.evidence.add({ scope, id: hit.id, channelId: hit.channelId, threadId: hit.threadId, ts: hit.ts, label, quote: clip(plain(hit.snippet), 240) }),
    id: hit.id, ...closenessOf(hit), ...(scope === "documents" ? { title: hit.title } : {}), channel: names.channel(hit.channelId), author: names.person(hit.authorId), date: hit.ts.slice(0, 10),
    text: names.mentions(fullText(context, hit, query)), threadId: hit.threadId, kind: hit.kind, ...(hit.moreInThread ? { moreInThread: hit.moreInThread } : {}),
  };
}

/** Messages in full, threads as their summary, documents as the passage that matched. */
function fullText({ db }: AgentContext, hit: SearchHit, query: string): string {
  if (hit.scope === "messages") return store.message(db, hit.id)?.text ?? "";
  if (hit.scope === "threads") return store.threadsByIds(db, [hit.id]).get(hit.id)?.summary ?? "";
  const passages = documentChunks(store.sharedDocument(db, hit.id)?.body ?? "");
  // A vector found this very passage, which need not share a word with the query.
  if (hit.distance !== null && hit.passage !== undefined) return passages[hit.passage] ?? "";
  // The title sits in the first passage only and would always favor it.
  return orderByRelevance(query, passages, passage => passage.replace(/^# .*/, ""))[0] ?? "";
}

function toFoundRecord(context: AgentContext, record: MemoryRecord, hit?: SearchHit): FoundRecord {
  const names = describe(context);
  const statement = names.mentions(record.statement);
  const channel = names.channel(record.channelId);
  return {
    // The record is derived, so the citation points at the message it came from.
    citation: context.evidence.add({ scope: "messages", id: record.sourceMessageId, channelId: record.channelId, threadId: record.threadId, ts: record.ts, label: `${record.kind[0].toUpperCase()}${record.kind.slice(1)} in ${channel}`, quote: clip(statement, 240) }),
    ...(hit ? closenessOf(hit) : {}), kind: record.kind, status: record.status, statement, topic: record.topic, owner: names.person(record.ownerId), channel, date: record.ts.slice(0, 10), threadId: record.threadId,
  };
}

/** Every readable record of the given topics, newest first. */
async function recordsOfTopics({ db, viewer }: AgentContext, topics: string[], calls: ReefCall[]): Promise<MemoryRecord[]> {
  const [found] = await scopedQuery(calls, viewer, singleNamespace.memory, [{ rank_by: ["ts", "desc"], limit: 50, filters: ["topic", "In", topics], include_attributes: false }]);
  const ids = (found.rows ?? []).map(row => String(row.id));
  const records = store.memoryByIds(db, ids);
  const readable = readableNow(viewer);
  return ids.flatMap(id => records.get(id) ?? []).filter(record => readable.has(record.channelId));
}

function requireReadable({ viewer }: AgentContext, channelId: Id | undefined, what: string): void {
  if (!channelId || !readableNow(viewer).has(channelId)) throw new ToolInputError(`There is no ${what} with this id that this person can read.`);
}

const searchInput = z.object({ query: z.string().trim().max(500).default("").describe("Leave out to list the newest"), match, ...filterInputs, ...textInputs, sort, limit });

/** One thing that a question may be about: a topic of the memory with all its records, a document or a message. */
export interface Subject {
  closeness: Closeness;
  /** Distance beyond the limit for "close". The lower, the closer. */
  far: number;
  topic?: string;
  /** Newest first. Replaced decisions are among them. */
  records?: FoundRecord[];
  /** The conversation behind a problem, because records leave out its cause. */
  conversation?: { citation: number; author: string | null; date: string; text: string }[];
  document?: FoundItem;
  message?: FoundItem;
}

/** Some of each, because small talk is near every casual question and would crowd out what was decided or written down. */
const subjectsShown = { topics: 4, documents: 3, messages: 3 };

/** Everything about the closest topics, documents and messages, so that one search is often enough for an answer. */
async function subjectsNear(context: AgentContext, input: { query: string; channel?: string; from?: string; to?: string }): Promise<Outcome<Subject[]>> {
  const { db, viewer } = context;
  const filters = resolveFilters(context, input);
  const reef: ReefCall[] = [];
  const near = async (scope: SearchScope, limit: number) => {
    const response = await search(db, viewer, { ...filters, query: input.query, scope, mode: "semantic", sort: "relevance", limit }, { facets: false, correct: false });
    reef.push(...response.reef);
    return response.hits.map(hit => ({ hit, far: farness(hit) ?? Infinity }));
  };
  const records = await near("memory", 10);
  const known = store.memoryByIds(db, records.map(({ hit }) => hit.id));
  const topicOf = new Map(records.flatMap(({ hit }) => { const topic = known.get(hit.id)?.topic; return topic ? [[hit.id, topic] as const] : []; }));
  const inMemory = new Set([...known.values()].map(record => record.sourceMessageId));
  const byTopic = records.filter(({ hit }, index) => topicOf.has(hit.id) && records.findIndex(other => topicOf.get(other.hit.id) === topicOf.get(hit.id)) === index);
  const candidates = [
    ...byTopic.slice(0, subjectsShown.topics),
    ...await near("documents", subjectsShown.documents),
    ...(await near("messages", 8)).filter(({ hit }) => !inMemory.has(hit.id)).slice(0, subjectsShown.messages),
  ].sort((a, b) => a.far - b.far);

  const topics = candidates.flatMap(({ hit }) => topicOf.get(hit.id) ?? []);
  const related = topics.length ? (await recordsOfTopics(context, topics, reef)).filter(record => !filters.channelIds || filters.channelIds.includes(record.channelId)) : [];
  const names = describe(context);
  const conversationOf = (topic: string) => {
    const problem = related.find(record => record.topic === topic && record.kind === "problem");
    return problem?.threadId ? readThread(context, problem.threadId).messages.slice(0, 12).map(({ citation, author, date, text }) => ({ citation, author, date, text })) : undefined;
  };
  const item = (hit: SearchHit): FoundItem => foundItem(context, hit, input.query, names);
  const result = candidates.map(({ hit, far }): Subject => {
    const closeness = far <= 0 ? "close" : "loose";
    const topic = topicOf.get(hit.id);
    const base = { closeness, far: Math.round(far * 1_000) / 1_000 } as const;
    if (topic) return { ...base, topic, records: related.filter(record => record.topic === topic).map(record => toFoundRecord(context, record)), conversation: conversationOf(topic) };
    return hit.scope === "documents" ? { ...base, document: item(hit) } : { ...base, message: item(hit) };
  });
  const close = result.filter(subject => subject.closeness === "close").length;
  return { summary: `${close} close and ${result.length - close} loose matches for "${clip(input.query, 60)}"`, result, reef };
}

/** Messages per author, by meaning where vectors tell it. Otherwise those with all words of the topic, or if there are none, the closest that share more than ordinary words. */
async function authorsOn({ db, viewer }: AgentContext, topic: string): Promise<{ counts: { value: string; count: number }[]; reef: ReefCall[]; byMeaning: boolean }> {
  if (measuresMeaning()) {
    const { hits, fit, reef } = await search(db, viewer, { query: topic, scope: "messages", mode: "semantic", sort: "relevance", limit: 100 }, { facets: false, correct: false });
    if (fit !== "words") {
      const counts = new Map<string, number>();
      for (const hit of hits) if (hit.authorId && farness(hit)! <= 0) counts.set(hit.authorId, (counts.get(hit.authorId) ?? 0) + 1);
      return { counts: [...counts].map(([value, count]) => ({ value, count })).sort((a, b) => b.count - a.count), reef, byMeaning: true };
    }
  }
  const words = termsOf(topic).filter(word => /^[\p{L}\p{N}]+$/u.test(word));
  const { counts, reef } = await countMessages(db, viewer, "author", words.length > 1 ? { conditions: { all: words } } : {}, words.length > 1 ? undefined : topic);
  if (counts.length || words.length < 2) return { counts, reef, byMeaning: false };
  const near = await search(db, viewer, { query: topic, scope: "messages", mode: "text", sort: "relevance", limit: 100 }, { facets: false, correct: false });
  const authors = Map.groupBy(near.hits.filter(hit => !hit.weak && hit.authorId), hit => hit.authorId!);
  return { counts: [...authors].map(([value, hits]) => ({ value, count: hits.length })).sort((a, b) => b.count - a.count), reef: [...reef, ...near.reef], byMeaning: false };
}

/** Refuses threads that the viewer cannot read. */
function readThread(context: AgentContext, threadId: Id) {
  const thread = store.thread(context.db, threadId);
  requireReadable(context, thread?.channelId, "thread");
  const names = describe(context);
  const messages = [thread!.root, ...thread!.replies].slice(0, 60).map(message => ({
    citation: context.evidence.add({ scope: "messages", id: message.id, channelId: message.channelId, threadId, ts: message.ts, label: `${names.person(message.authorId)} in ${names.channel(message.channelId)}`, quote: clip(names.mentions(message.text), 240) }),
    author: names.person(message.authorId), date: message.ts.slice(0, 10), text: names.mentions(message.text), kind: message.kind,
  }));
  return { threadId, channel: names.channel(thread!.channelId), summary: thread!.summary, status: thread!.status, messages };
}

export const tools = {
  search_by_meaning: defineTool({
    description: "Search memory, documents and messages at once by meaning. Use it for vague questions and when you do not know the company's word for something: describe the thing. Each result says whether it is close or only the nearest there is, and brings everything recorded about its topic, replaced decisions included.",
    input: z.object({ query, channel: filterInputs.channel, from: filterInputs.from, to: filterInputs.to }),
    run: subjectsNear,
  }),
  search_messages: defineTool({
    description: "Search single chat messages by meaning and words. Good for details, numbers and remarks that never became a decision. A hit is one message; its threadId leads to the rest of the conversation. For ticket numbers, file names, error codes and quotations use exact.",
    input: searchInput.extend({ sort: messageSort, hasDocument, onePerThread: z.boolean().optional().describe("Only the best message of each thread, with the number of further matches in it. Good for an overview") }),
    run: (context, input) => find(context, "messages", input),
  }),
  search_threads: defineTool({
    description: "Search conversations by their summary. Good for what was discussed, and with sort newest for recent activity.",
    input: searchInput,
    run: (context, input) => find(context, "threads", input),
  }),
  search_documents: defineTool({
    description: "Search shared documents such as specifications, guides, plans, studies, reports, postmortems and meeting notes. Returns only the best matching passage of each. Use get_document with the id to read the rest.",
    input: searchInput,
    run: (context, input) => find(context, "documents", input),
  }),
  search_memory: defineTool({
    description: "Search the company memory of decisions, problems, solutions, open questions and ideas. Use it first for what was decided, who owns something, dates, and how a problem was solved. A superseded decision comes with the one that replaced it, unless that was made after the period asked for. The owner is the person a record names, or its author if it names nobody.",
    input: z.object({
      query: z.string().trim().max(500).default("").describe("Leave out to list the newest"), match, kinds: z.array(z.enum(memoryKinds)).max(5).optional(),
      statuses: z.array(z.enum(["open", "resolved", "superseded"])).max(3).optional().describe("Open questions and problems have no recorded answer yet"), channel: filterInputs.channel, from: filterInputs.from, to: filterInputs.to,
      relatedOnly: z.boolean().default(false).describe("Also load every record that shares a topic with the best match, and return only those"), limit,
    }),
    async run(context, input): Promise<Outcome<FoundRecord[]>> {
      const { hits, reef } = await search(context.db, context.viewer, { ...resolveFilters(context, input), query: input.query, scope: "memory", mode: modeOf[input.match], sort: input.query ? "relevance" : "newest", kinds: input.kinds, statuses: input.statuses, limit: input.limit }, { facets: false, correct: false, ...learning(context, "memory") });
      const found = store.memoryByIds(context.db, hits.map(hit => hit.id));
      // Records are added by topic, and those must lie in the period too.
      const inPeriod = (record: MemoryRecord) => (!input.from || record.ts.slice(0, 10) >= input.from) && (!input.to || record.ts.slice(0, 10) <= input.to);
      let records = hits.flatMap(hit => found.get(hit.id) ?? []);
      if (input.relatedOnly && records.length) {
        records = (await recordsOfTopics(context, [records[0].topic], reef)).filter(inPeriod);
      } else {
        const outdated = records.filter(record => record.status === "superseded" && !records.some(other => other.topic === record.topic && other.status === "resolved"));
        if (outdated.length && !input.statuses) records.push(...(await recordsOfTopics(context, outdated.map(record => record.topic), reef)).filter(record => record.kind === "decision" && record.status === "resolved" && inPeriod(record)));
      }
      return { summary: input.query ? `${records.length} records for "${clip(input.query, 60)}"` : `${records.length} newest records`, result: records.map(record => toFoundRecord(context, record, hits.find(hit => hit.id === record.id))), reef };
    },
  }),
  get_thread: defineTool({
    description: "Read a whole thread by the threadId of a search result. Use it when a hit states only part of the answer, for example a fix without its cause or a decision without its reason.",
    input: z.object({ threadId: z.string().min(1).max(64) }),
    run(context, { threadId }) {
      const thread = readThread(context, threadId);
      return { summary: `${thread.messages.length} messages in ${thread.channel}`, result: thread, reef: [] };
    },
  }),
  get_document: defineTool({
    description: "Read a whole shared document by the id of a search_documents result. Use it when the passage does not contain the answer.",
    input: z.object({ documentId: z.string().min(1).max(64) }),
    run(context, { documentId }) {
      const document = store.sharedDocument(context.db, documentId);
      requireReadable(context, document?.channelId, "document");
      const { id, title, body, channelId, ts } = document!;
      const citation = context.evidence.add({ scope: "documents", id, channelId, threadId: null, ts, label: `Document "${title}"`, quote: clip(body.replace(/^#.*\n+/, ""), 240) });
      return { summary: `"${title}"`, result: { citation, title, channel: describe(context).channel(channelId), date: ts.slice(0, 10), body: clip(body, 14_000) }, reef: [] };
    },
  }),
  count_messages: defineTool({
    description: "Count messages, grouped by channel, author, month, year or kind. Exact when no query is given. Set kinds to count decisions, problems, solutions, questions or ideas. exact and allWords count messages that contain something.",
    input: z.object({ groupBy: z.enum(["channel", "author", "month", "year", "kind"]), query: query.optional(), kinds: z.array(z.enum(["message", ...memoryKinds])).max(6).optional(), hasDocument, ...textInputs, ...filterInputs }),
    async run(context, { groupBy, query: text, kinds, hasDocument: withDocument, ...input }) {
      const { counts, reef } = await countMessages(context.db, context.viewer, groupBy, { ...resolveFilters(context, input), kinds, conditions: conditionsOf(input), hasDocument: withDocument }, text);
      const result = { total: counts.reduce((sum, item) => sum + item.count, 0), groups: labelled(context, groupBy, counts).slice(0, 40) };
      return { summary: `${result.total} messages by ${groupBy}`, result, reef };
    },
  }),
  who_knows: defineTool({
    description: "Find who writes most about a topic, with the best matching message of each.",
    input: z.object({ topic: query }),
    async run(context, { topic }) {
      const { counts, reef, byMeaning } = await authorsOn(context, topic);
      const leaders = counts.slice(0, 5);
      const examples: Outcome<FoundItem[]>[] = [];
      for (const leader of leaders.slice(0, 3)) examples.push(await find(context, "messages", { query: topic, match: byMeaning ? "meaning" : "words", sort: "relevance", limit: 1, author: describe(context).person(leader.value)! }));
      const names = new Map(store.people(context.db).map(person => [person.id, person]));
      const result = leaders.map((leader, index) => ({ name: names.get(leader.value)?.name ?? leader.value, title: names.get(leader.value)?.title ?? "", messages: leader.count, example: examples[index]?.result[0] ?? null }));
      return { summary: `${counts.length} people wrote about "${clip(topic, 60)}"`, result, reef: [...reef, ...examples.flatMap(example => example.reef)] };
    },
  }),
  timeline: defineTool({
    description: "List the decisions, problems and solutions about a topic, oldest first, up to 20. Use it when somebody asks for a history or how something changed.",
    input: z.object({ topic: query, from: filterInputs.from, to: filterInputs.to }),
    async run(context, { topic, from, to }): Promise<Outcome<FoundRecord[]>> {
      const { hits, reef } = await search(context.db, context.viewer, { ...resolveFilters(context, { from, to }), query: topic, scope: "memory", mode: "hybrid", sort: "oldest", kinds: ["decision", "problem", "solution"], limit: 20 }, { facets: false, correct: false, ...learning(context, "memory") });
      const found = store.memoryByIds(context.db, hits.map(hit => hit.id));
      const result = hits.flatMap(hit => found.get(hit.id) ?? []).map(record => toFoundRecord(context, record));
      return { summary: `${result.length} events about "${clip(topic, 60)}"`, result, reef };
    },
  }),
};

export type ToolName = keyof typeof tools;
type ToolInput<Name extends ToolName> = z.input<(typeof tools)[Name]["input"]>;
type ToolResult<Name extends ToolName> = Awaited<ReturnType<(typeof tools)[Name]["run"]>>["result"];

function labelled(context: AgentContext, groupBy: CountGroup, counts: { value: string; count: number }[]) {
  const names = describe(context);
  const label = (value: string) => groupBy === "channel" ? names.channel(value) : groupBy === "author" ? names.person(value) ?? value : value;
  return counts.map(({ value, count }) => ({ [groupBy]: label(value), count }));
}

/** Validates the input, runs the tool and records the step. */
export async function runTool<Name extends ToolName>(context: AgentContext, name: Name, input: ToolInput<Name>): Promise<ToolResult<Name>> {
  const started = performance.now();
  const tool = tools[name] as unknown as Tool<z.ZodType, ToolResult<Name>>;
  const record = (summary: string, reef: ReefCall[]) => {
    const step: ToolStep = { tool: name, input, summary, reef, ms: Math.round(performance.now() - started) };
    context.steps.push(step);
    context.onStep?.(step);
  };
  try {
    const parsed = tool.input.parse(input);
    // Ids come from the results of other tools.
    if (name !== "get_thread" && name !== "get_document") requireNamedChannel(context, parsed);
    const outcome = await tool.run(context, parsed);
    record(outcome.summary, outcome.reef);
    return outcome.result;
  } catch (error) {
    record(error instanceof ToolInputError ? error.message : "The tool failed", []);
    throw error;
  }
}
