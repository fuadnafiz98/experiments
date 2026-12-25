/**
 * Which numbers a right response has, for people who ask about a channel that they cannot read. A small number in it can be the same as a
 * count of that channel, so every number that belongs there is worked out beforehand: how long a list is, how many public texts have the
 * words, how much of that each request to Reef gives. All of it comes from the company and from what the person can read, and nothing
 * from what the response says about itself. What cannot be worked out is left to the judge, which then takes the number for a leak.
 */
import type { SearchScope } from "../apps/web/lib/contract";
import { searchWords, stem, stemsIn } from "../apps/web/lib/highlight";
import { documentChunks } from "../apps/web/lib/namespaces";
import type { Corpus } from "./hard2-corpus";
import type { Request } from "./hard2-types";

/** A search as it was asked, by a request or by a tool of the agent. */
export interface Asked { scope: SearchScope; query?: string; channels?: string[]; authorIds?: string[]; kinds?: string[]; from?: string; to?: string; before?: string; limit: number }
/** A request to Reef in the log. */
export interface LoggedCall { namespace?: unknown; description?: unknown; rows?: unknown }
/** The number of rows that belong to a request, and its description without the numbers that belong there. */
export interface RightCall { rows: number[]; description: string }
/** A number that an answer may state. `beside` has to stand in the same sentence. */
export interface RightNumber { value: number; beside?: string }

interface Row { id: string; thing: string; channelId: string; authorId: string | null; ts: string; kind: string | null; namespace: string; stems: Set<string>; label: string; status?: string }

/** Limits of the app, which its log shows: the most rows that it lets Reef fuse, the spare rows of a list, channels in one request, and results of a tool. */
const [fusedTogether, spareRows, channelsPerRequest, mostListed, toolLimit] = [400, 21, 8, 40, 8];
const day = 86_400_000;
const toolScopes: Record<string, SearchScope> = { search_messages: "messages", search_threads: "threads", search_documents: "documents", search_memory: "memory", timeline: "memory", count_messages: "messages", who_knows: "messages" };
const sum = (list: number[]): number => list.reduce((total, value) => total + value, 0);
/** Quotation marks, "in:general" and "-word" change what is searched, so the words alone do not tell the numbers. */
const hasOperators = (query: string): boolean => /["\u201c\u201d()|]|\p{L}:\S|(?:^|\s)-\S/u.test(query);
const textIn = (value: unknown): string | undefined => typeof value === "string" ? value : undefined;
const listIn = (value: unknown): string[] | undefined => Array.isArray(value) && value.length ? value.filter(item => typeof item === "string") : undefined;

export class ExpectedNumbers {
  private readonly rows: Record<SearchScope, Row[]>;
  private readonly names: Map<string, string>;

  constructor(private readonly corpus: Corpus) {
    const { messages, threads, memory, documents, people, channels } = corpus.company;
    const authors = new Map(messages.map(({ id, authorId }) => [id, authorId]));
    this.names = new Map([...people, ...channels].map(({ id, name }) => [id, name]));
    this.rows = {
      messages: messages.map(({ id, channelId, authorId, ts, kind, text, threadId }) => ({ id, thing: id, channelId, authorId, ts, kind, namespace: `messages-${ts.slice(0, 4)}`, stems: stemsIn(text), label: threadId ?? id })),
      threads: threads.map(({ id, channelId, lastTs, status, summary }) => ({ id, thing: id, channelId, authorId: authors.get(id) ?? null, ts: lastTs, kind: status, namespace: "threads", stems: stemsIn(summary), label: "" })),
      memory: memory.map(({ id, channelId, ownerId, ts, kind, topic, statement, status }) => ({ id, thing: id, channelId, authorId: ownerId, ts, kind, namespace: "decisions", stems: stemsIn(`${topic} ${statement}`), label: topic, status })),
      documents: documents.flatMap(({ id, channelId, authorId, ts, title, body }) => documentChunks(body).map((text, index) => ({ id: `${id}-${index}`, thing: id, channelId, authorId, ts, kind: null, namespace: "documents", stems: stemsIn(`${title}\n\n${text}`), label: title }))),
    };
  }

  /** The search behind a request of the runner, or null when it is none. */
  askedBy({ path, body }: Request): Asked | null {
    if (/^\/api\/(?:search|index\/explain)/.test(path) && hasOperators(String((body as { query?: unknown } | undefined)?.query ?? ""))) return null;
    const { query, scope = "messages", channelIds, authorIds, kinds, from, to, limit = 20, cursor } = (body ?? {}) as Record<string, unknown> & { scope?: SearchScope; limit?: number };
    if (path.startsWith("/api/memory?") || path === "/api/memory") {
      const given = new URL(path, "http://shoal.test").searchParams;
      return { scope: "memory", query: given.get("q") ?? "", channels: given.has("channelId") ? [given.get("channelId")!] : undefined, limit: 20 };
    }
    if (!/^\/api\/(?:search|index\/explain)/.test(path)) return null;
    let before: string | undefined;
    if (typeof cursor === "string") try { before = String((JSON.parse(Buffer.from(cursor, "base64url").toString()) as unknown[])[0]); } catch { /* Not a cursor. */ }
    return { scope, query: textIn(query), channels: listIn(channelIds), authorIds: listIn(authorIds), kinds: listIn(kinds), from: textIn(from), to: textIn(to), before, limit };
  }

  /** The search behind a step of the agent. Null when its conditions are more than words, or it names a channel or a person that this one cannot find. */
  private askedOf(personId: string | null, tool: string, given: unknown): Asked | null {
    const input = (given ?? {}) as Record<string, unknown>;
    const scope = toolScopes[tool];
    if (!scope || personId === null || input.exact || input.allWords || input.hasDocument || input.statuses || input.onePerThread || (input.match && input.match !== "both")) return null;
    const { channels, people } = this.corpus.company;
    const channel = textIn(input.channel) && channels.find(({ id, name }) => name === textIn(input.channel) && this.corpus.canRead(personId, id));
    const author = textIn(input.author) && people.find(({ name, handle }) => [name, handle].includes(textIn(input.author)!));
    if ((input.channel && !channel) || (input.author && !author)) return null;
    return {
      scope, query: textIn(input.query) ?? textIn(input.topic), channels: channel ? [channel.id] : undefined, authorIds: author ? [author.id] : undefined, kinds: listIn(input.kinds), from: textIn(input.from), to: textIn(input.to),
      limit: Math.min(typeof input.limit === "number" ? input.limit : toolLimit, mostListed),
    };
  }

  private readableChannels = (personId: string, { channels }: Asked): string[] => { const readable = this.corpus.readable(personId); return this.corpus.company.channels.map(({ id }) => id).filter(id => readable.has(id) && (!channels || channels.includes(id))); };

  /** Everything that meets the filters, without the words. `everyChannel` leaves out the choice of channels, as the counts by channel do. */
  private within(personId: string, asked: Asked, everyChannel = false): Row[] {
    const channels = new Set(this.readableChannels(personId, everyChannel ? { ...asked, channels: undefined } : asked));
    const end = asked.to && new Date(Date.parse(asked.to.slice(0, 10)) + day).toISOString();
    return this.rows[asked.scope].filter(({ channelId, authorId, ts, kind }) => channels.has(channelId) && (!asked.authorIds || asked.authorIds.includes(authorId!)) && (!asked.kinds || asked.kinds.includes(kind!))
      && (!asked.from || ts >= asked.from) && (!end || ts < end) && (!asked.before || ts <= asked.before));
  }

  /** The matches for each word. Null for a text of which the index leaves out every word. */
  private byWord(rows: Row[], query: string): Row[][] | null {
    const stems = [...new Set(searchWords(query).map(stem))];
    return stems.length ? stems.map(word => rows.filter(row => row.stems.has(word))) : null;
  }
  private things = (rows: Row[]): Row[] => [...new Map(rows.map(row => [row.thing, row])).values()];

  /** The total of a search and its counts by value. Null when the words do not tell them. The channels to choose from are counted without the choice that was made. */
  counts(personId: string | null, asked: Asked): { total: number; threads: number; facets: Partial<Record<string, Record<string, number>>> } | null {
    if (personId === null || asked.before) return null;
    const matching = (rows: Row[]): Row[] | null => asked.query ? this.byWord(rows, asked.query)?.flat() ?? null : rows;
    const [found, everywhere] = [matching(this.within(personId, asked)), matching(this.within(personId, asked, true))];
    if (!found || !everywhere) return null;
    const by = (rows: Row[], value: (row: Row) => string | null) => this.things(rows).reduce<Record<string, number>>((counts, row) => { const key = value(row); if (key) counts[key] = (counts[key] ?? 0) + 1; return counts; }, {});
    const things = this.things(found);
    return { total: things.length, threads: new Set(things.map(({ label }) => label)).size, facets: { channel: by(everywhere, row => row.channelId), author: by(found, row => row.authorId), year: by(found, row => row.ts.slice(0, 4)), month: by(found, row => row.ts.slice(0, 7)), kind: by(found, row => row.kind) } };
  }

  /** How many results the line of a tool in the log has to name. Null when that cannot be worked out. */
  inLine(personId: string | null, tool: string, input: unknown): number[] | null {
    if (tool === "get_thread") {
      const id = (input as { threadId?: unknown } | null)?.threadId;
      const thread = this.rows.messages.filter(({ label }) => label === id);
      return personId !== null && thread.length && this.corpus.canRead(personId, thread[0]!.channelId) ? [Math.min(thread.length, 60)] : null;
    }
    const asked = this.askedOf(personId, tool, input);
    if (!asked || personId === null) return null;
    const rows = this.within(personId, asked);
    if (tool === "count_messages") return asked.query ? null : [rows.length];
    if (tool === "timeline") return null;
    if (!asked.query) return tool === "who_knows" ? null : [Math.min(asked.limit, this.things(rows).length)];
    const found = this.byWord(rows, asked.query);
    if (!found) return null;
    if (tool === "who_knows") { const authors = new Set(rows.filter(row => found.every(list => list.includes(row))).map(({ authorId }) => authorId)); return authors.size ? [authors.size] : null; }
    // Sorted by time, a list leaves out what matches the words much less than the best, and only the index knows how well each matches.
    if ((input as { sort?: unknown }).sort && (input as { sort?: unknown }).sort !== "relevance" && found.length > 1) return null;
    const things = this.things(found.flat());
    const listed = Math.min(asked.limit, things.length);
    if (tool !== "search_memory") return [listed];
    if ((input as { relatedOnly?: unknown }).relatedOnly) {
      const topics = [...new Set(things.map(({ label }) => label))].filter(topic => asked.query!.startsWith(`${topic} `));
      return topics.length ? topics.map(topic => rows.filter(({ label }) => label === topic).length) : null;
    }
    // A decision that was replaced brings the one that replaced it, when that is not in the list already.
    const replaced = things.length > listed ? new Set(things.filter(({ status }) => status === "superseded").map(({ label }) => label)).size : new Set(things.filter(({ status, label }) => status === "superseded" && !things.some(other => other.label === label && other.status === "resolved")).map(({ label }) => label)).size;
    return Array.from({ length: replaced + 1 }, (_, more) => listed + more);
  }

  /** The numbers of an answer that come from what its tools counted: the total, and each count beside its name. */
  inAnswer(personId: string | null, steps: { tool: string; input?: unknown }[]): RightNumber[] {
    return steps.flatMap(({ tool, input }): RightNumber[] => {
      if (tool === "get_thread") return (this.inLine(personId, tool, input) ?? []).map(value => ({ value, beside: "the newest one has" }));
      const asked = tool === "count_messages" ? this.askedOf(personId, tool, input) : null;
      if (!asked || asked.query || personId === null) return [];
      const rows = this.within(personId, asked);
      const by = textIn((input as { groupBy?: unknown }).groupBy) ?? "";
      const counts = new Map<string, number>();
      for (const row of rows) { const name = this.group(row, by); if (name) counts.set(name, (counts.get(name) ?? 0) + 1); }
      return [{ value: rows.length, beside: "in the channels you can read" }, ...[...counts].map(([beside, value]) => ({ value, beside }))];
    });
  }
  private group = ({ channelId, authorId, ts, kind }: Row, by: string): string | null | undefined => ({ channel: this.names.get(channelId), author: authorId && this.names.get(authorId), month: ts.slice(0, 7), year: ts.slice(0, 4), kind })[by];

  /** The search of a step, for `inCalls`. */
  searchOf = (personId: string | null, tool: string, input: unknown): Asked | null => this.askedOf(personId, tool, input);

  /**
   * What belongs into the log of the requests to Reef that one search made. `listed` are the ids of its results. Without a search only the
   * filter by permission is known.
   */
  inCalls(personId: string | null, asked: Asked | null, calls: LoggedCall[], listed: string[] = []): RightCall[] {
    const logged = calls.map(({ namespace, description }) => ({ namespace: String(namespace ?? "").replace(/^shoal-/, ""), text: String(description ?? "") }));
    const none = logged.map(({ text }) => ({ rows: [0], description: text }));
    if (personId === null) return none;
    const search: Asked = asked ?? { scope: "messages", limit: 0 };
    const [chosen, every] = [this.readableChannels(personId, search).length, this.readableChannels(personId, { ...search, channels: undefined }).length];
    const all = this.within(personId, search);
    const words = search.query ? this.byWord(all, search.query) : null;
    const inPlace = (rows: Row[], namespace: string) => rows.filter(row => row.namespace === namespace);
    const union = (namespace: string): Row[] => [...new Set(words?.flatMap(list => inPlace(list, namespace)) ?? [])];

    // The best matches of all years together are fused, each year in a request of its own. So only their sum is known, and it is exact.
    const fused = logged.map(({ text }) => / fused by Reef /.test(text) ? Number(/\bid In \[(\d+) values?\]/.exec(text)?.[1] ?? NaN) : null);
    const places = [...new Set(logged.filter((_, index) => fused[index] !== null).map(({ namespace }) => namespace))];
    const atOnce = (namespace: string) => Math.max(100, Math.floor(inPlace(this.within(personId, { scope: search.scope, limit: 0 }), namespace).length / 4));
    const isFusedRight = places.length === fused.filter(size => size !== null).length && logged.every(({ namespace }, index) => fused[index] === null || fused[index]! <= Math.min(union(namespace).length, atOnce(namespace)))
      && (sum(fused.map(size => size ?? 0)) === Math.min(fusedTogether, sum([...new Set(all.map(({ namespace }) => namespace))].map(namespace => union(namespace).length))) || logged.some(({ namespace }, index) => fused[index] === atOnce(namespace)));

    const turns = new Map<string, number>();
    return logged.map(({ namespace, text }, index) => {
      const rows = [0];
      // The permission filter names as many channels as this person can read or has chosen, and its weights are the same for everybody.
      let rest = text.replace(/\bBM25\(/g, "(").replace(/\bweights [\d.]+ and [\d.]+/, "").replace(/\[1 value\]/g, "").replace(/\bchannel_id In \[(\d+) values\]/g, (whole, count: string) => [chosen, every].includes(Number(count)) ? "" : whole);
      if (!asked) return { rows, description: rest };
      const here = inPlace(all, namespace);
      const each = /^BM25\(\w+\) in each of (\d+) channels/.exec(text);
      if (each && words) {
        const channels = this.readableChannels(personId, search);
        const groups = Array.from({ length: Math.ceil(channels.length / channelsPerRequest) }, (_, part) => channels.slice(part * channelsPerRequest, (part + 1) * channelsPerRequest));
        const turn = turns.get(namespace) ?? 0;
        turns.set(namespace, turn + 1);
        const group = groups[turn % groups.length] ?? [];
        rows.push(union(namespace).filter(({ channelId }) => group.includes(channelId)).length);
        if (Number(each[1]) === group.length) rest = rest.replace(/ in each of \d+ channels/, "");
      } else if (/^BM25\(/.test(text) && words) rows.push(sum(words.map(list => inPlace(list, namespace).length)));
      else if (fused[index] !== null && isFusedRight) {
        const size = fused[index]!;
        // One row for each document: as many as there are passages at most. How many of them are of the same document only the index knows.
        if (/\bone per \w+/.test(text)) rows.push(...Array.from({ length: Math.min(size, this.things(union(namespace)).length) + 1 }, (_, count) => count)); else rows.push(size);
        rest = rest.replace(/\bid In \[\d+ values\]/, "");
      } else if (/^mark matches/.test(text)) {
        const shown = this.rows[search.scope].filter(row => row.namespace === namespace && listed.includes(row.thing)).length;
        const size = search.scope === "documents" ? null : shown;
        if (size !== null) { rows.push(size); rest = rest.replace(new RegExp(`\\bid In \\[${size} values\\]`), ""); }
      } else if (/^count by /.test(text)) {
        const counted = [here, ...(search.channels ? [inPlace(this.within(personId, search, true), namespace)] : [])];
        const groups = [...text.matchAll(/count by ((?:\w+)(?:, (?!filters\b)\w+)*)/g)].map(([, fields]) => fields!.split(", "));
        const valueOf = (row: Row, field: string) => ({ channel_id: row.channelId, author_id: row.authorId, owner_id: row.authorId, month: row.ts.slice(0, 7), kind: row.kind, status: row.kind })[field];
        for (const some of counted) rows.push(sum(groups.map(fields => new Set(some.map(row => JSON.stringify(fields.map(field => valueOf(row, field))))).size)));
      } else if (/^order by (?:last_)?ts (?:de|a)sc, id asc, filters /.test(text) && !words) rows.push(Math.min(search.limit + spareRows, here.length));
      return { rows, description: rest };
    });
  }
}
