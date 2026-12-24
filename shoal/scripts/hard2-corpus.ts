/** Works out from the generated company what every search has to give. It never asks Shoal or Reef. */
import { createHash } from "node:crypto";
import type { MemoryRecord, SearchScope } from "../apps/web/lib/contract";
import type { MarkedMessage } from "../apps/web/lib/extract";
import { ignoresWord, queryWords, stem } from "../apps/web/lib/highlight";
import { decisions, documentFacts, owners, problems, secrets } from "./company/facts";
import { type Company, generateCompany, type Scale } from "./company/generate";
import { Random } from "./company/random";
import type { Asker, Corpus as CorpusFacts, HiddenChannel, IdSet } from "./hard2-types";

/** Everything the scenarios expect was written before this day. What they post themselves is later and does not disturb the counts. */
export const lastDay = "2026-12-19";

export const sha256 = (text: string): string => createHash("sha256").update(text).digest("hex");
export const digestOf = (ids: string[]): string => sha256(ids.join("\n"));

const listed = 40;
export function idSet(ids: string[]): IdSet {
  const sorted = [...new Set(ids)].sort();
  return { count: sorted.length, sha256: digestOf(sorted), ...(sorted.length <= listed ? { ids: sorted } : {}) };
}

const split = new Map<string, { words: string[]; stems: string[] }>();
/** The words of a text and the same without endings. Kept, because every rule reads every message. */
function partsOf(text: string): { words: string[]; stems: string[] } {
  let parts = split.get(text);
  if (!parts) {
    const words = text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? [];
    split.set(text, parts = { words, stems: words.map(stem) });
  }
  return parts;
}
const words = (text: string): string[] => partsOf(text).words;

/** Conditions on a text, as the search box understands them. */
export interface TextRule { phrase?: string; prefix?: string; all?: string[]; any?: string[]; not?: string }

/** Whether a text meets the rule when words have to be the same. `loosely` lets their endings differ, like the index does. */
function follows(text: string, { phrase, prefix, all = [], any = [], not }: TextRule, loosely: boolean): boolean {
  const same = (word: string) => loosely ? stem(word) : word;
  const found = loosely ? partsOf(text).stems : words(text);
  const has = (word: string) => found.includes(same(word.toLowerCase()));
  const wanted = phrase ? words(phrase).map(same) : [];
  return (!phrase || found.some((_, start) => wanted.every((word, index) => found[start + index] === word)))
    && (!prefix || words(text).some(word => word.startsWith(prefix.toLowerCase())))
    && all.every(has) && (!any.length || any.some(has)) && (!not || !has(not));
}

export interface MessageRule extends TextRule {
  channel?: string; author?: string; from?: string; to?: string; hasDocument?: true; kind?: string; thread?: string;
}

export class Corpus {
  readonly company: Company;
  random = new Random(0);
  private vocabulary: Set<string> | undefined;
  private readonly byId: Map<string, MarkedMessage>;

  constructor(readonly seed: number, readonly scale: Scale) {
    this.company = generateCompany(seed, scale);
    this.byId = new Map(this.company.messages.map(message => [message.id, message]));
  }

  message = (id: string): MarkedMessage => required(this.byId.get(id), `message ${id}`);
  person = (nameOrId: string) => required(this.company.people.find(({ id, name, handle }) => id === nameOrId || name === nameOrId || handle === nameOrId), `person ${nameOrId}`);
  channel = (nameOrId: string) => required(this.company.channels.find(({ id, name }) => id === nameOrId || name === nameOrId), `channel ${nameOrId}`);
  document = (title: string) => required(this.company.documents.find(item => item.title === title), `document ${title}`);
  sharedBy = (documentId: string) => required(this.company.messages.find(message => message.documentId === documentId), `the message that shares ${documentId}`);

  canRead = (personId: string, channelId: string): boolean => { const { kind, memberIds } = this.channel(channelId); return kind === "public" || memberIds.includes(personId); };
  readable = (personId: string): Set<string> => new Set(this.company.channels.filter(({ id }) => this.canRead(personId, id)).map(({ id }) => id));

  asker(nameOrId: string): Asker {
    const { id, name, isAdmin } = this.person(nameOrId);
    const own = this.company.channels.filter(({ memberIds }) => memberIds.includes(id));
    return { id, name, administrator: isAdmin, joined: own.filter(({ kind }) => kind === "public").map(channel => channel.name), private: own.filter(({ kind }) => kind !== "public").map(channel => channel.name) };
  }

  /** People who are in none of the private channels, administrators left out. */
  outsiders = (): string[] => this.company.people.filter(({ id, isAdmin }) => !isAdmin && !this.company.channels.some(({ kind, memberIds }) => kind === "private" && memberIds.includes(id))).map(({ id }) => id);

  /** Somebody who neither wrote the targets nor is in a private channel, the same one each time the set is built. */
  anybody(...not: string[]): Asker {
    return this.asker(this.random.pick(this.outsiders().filter(id => !not.includes(id))));
  }

  private records = (topic: string, kind: MemoryRecord["kind"]) => this.company.memory.filter(record => record.topic === topic && record.kind === kind).sort((a, b) => a.ts < b.ts ? -1 : 1);

  /** The message that states what holds today on a topic, or what held before. */
  decision(topic: string, which: "now" | "before" = "now"): MarkedMessage {
    const found = this.records(topic, "decision");
    if (which === "before" && found.length < 2) throw new Error(`"${topic}" was decided once only.`);
    return this.message(required(found.at(which === "now" ? -1 : -2), `decision on ${topic}`).sourceMessageId);
  }
  stated = (topic: string, kind: "problem" | "solution" | "question" | "idea") => this.message(required(this.records(topic, kind)[0], `${kind} on ${topic}`).sourceMessageId);
  cause = (topic: string) => required(this.company.messages.find(({ threadId, text }) => threadId === this.stated(topic, "problem").id && text.startsWith("Cause: ")), `cause of ${topic}`);
  owner(thing: string, which: "now" | "before" = "now") {
    const message = this.decision(`${thing} owner`, which);
    return { message, person: required(this.company.people.find(({ handle }) => message.text.includes(`@${handle}`)), `owner of ${thing}`) };
  }

  fact = (topic: string) => required(decisions.find(item => item.topic === topic), `fact ${topic}`);
  problem = (topic: string) => required(problems.find(item => item.topic === topic), `problem ${topic}`);
  documentFact = (title: string) => required(documentFacts.find(item => item.title === title), `document fact ${title}`);
  ownerFact = (thing: string) => required(owners.find(item => item.thing === thing), `owner fact ${thing}`);
  secret(topic: string) {
    const fact = required(secrets.find(item => item.topic === topic), `secret ${topic}`);
    return { ...fact, message: this.decision(topic) };
  }

  /** The messages that a person can find with a rule, newest first. Fails if the answer depends on how word endings are treated. */
  messages(personId: string, rule: MessageRule = {}): MarkedMessage[] {
    const readable = this.readable(personId);
    const channelId = rule.channel && this.channel(rule.channel).id;
    const authorId = rule.author && this.person(rule.author).id;
    const allowed = this.company.messages.filter(({ channelId: own, authorId: by, ts, documentId, kind, threadId, id }) => readable.has(own)
      && (!channelId || own === channelId) && (!authorId || by === authorId) && (!rule.from || ts >= rule.from) && (!rule.to || ts < rule.to)
      && (!rule.hasDocument || documentId !== null) && (!rule.kind || kind === rule.kind) && (!rule.thread || (threadId ?? id) === rule.thread));
    const strict = allowed.filter(({ text }) => follows(text, rule, false));
    const loose = allowed.filter(({ text }) => follows(text, rule, true));
    if (strict.length !== loose.length) throw new Error(`${JSON.stringify(rule)} has ${strict.length} results as typed and ${loose.length} with other endings. Choose other words.`);
    if (rule.phrase && words(rule.phrase).every(ignoresWord)) throw new Error(`"${rule.phrase}" has only words that the index leaves out.`);
    return strict.sort(newestFirst);
  }

  /** What a person can list in a scope without typing anything, as counts per channel, author, year, month and kind. */
  counts(personId: string, scope: SearchScope, channels?: string[]) {
    const readable = this.readable(personId);
    const people = new Map(this.company.messages.map(({ id, authorId }) => [id, authorId]));
    const rows = {
      messages: () => this.company.messages.map(({ channelId, authorId, ts, kind }) => ({ channelId, by: authorId as string | null, ts, kind: kind as string | null })),
      threads: () => this.company.threads.map(({ id, channelId, lastTs, status }) => ({ channelId, by: people.get(id)!, ts: lastTs, kind: status })),
      memory: () => this.company.memory.map(({ channelId, ownerId, ts, kind }) => ({ channelId, by: ownerId, ts, kind })),
      documents: () => this.company.documents.map(({ channelId, authorId, ts }) => ({ channelId, by: authorId, ts, kind: null })),
    }[scope]().filter(({ channelId }) => readable.has(channelId) && (!channels || channels.includes(channelId)));
    const by = (key: (row: (typeof rows)[number]) => string | null) => {
      const counts: Record<string, number> = {};
      for (const row of rows) { const value = key(row); if (value) counts[value] = (counts[value] ?? 0) + 1; }
      return counts;
    };
    return { total: rows.length, channel: by(row => row.channelId), author: by(row => row.by), year: by(row => row.ts.slice(0, 4)), month: by(row => row.ts.slice(0, 7)), kind: by(row => row.kind) };
  }

  /**
   * Every number in the preview of removing what a person wrote. `asks` is an administrator, who learns nothing about channels that they
   * cannot read. People see all their own messages.
   */
  removalOf(personId: string, asks = personId): Record<string, number> {
    const readable = this.readable(asks);
    const written = this.company.messages.filter(({ authorId, channelId }) => authorId === personId && readable.has(channelId));
    const ids = new Set(written.map(({ id }) => id));
    const perChannel: Record<string, number> = {};
    for (const { channelId } of written) perChannel[`channels.${channelId}.messages`] = (perChannel[`channels.${channelId}.messages`] ?? 0) + 1;
    return { messages: written.length, indexed: written.length, threads: this.company.threads.filter(({ id }) => ids.has(id)).length, records: this.company.memory.filter(({ sourceMessageId }) => ids.has(sourceMessageId)).length, documents: 0, ...perChannel };
  }

  /** Everything that somebody may cite about a topic: what was written on it in the open, the records made from that, and the postmortem. */
  sourcesOn(topic: string): string[] {
    const records = this.company.memory.filter(record => record.topic === topic && this.channel(record.channelId).kind === "public");
    const problem = records.find(({ kind }) => kind === "problem");
    const cause = problem && this.company.messages.find(({ threadId, text }) => threadId === problem.sourceMessageId && text.startsWith("Cause: "));
    const paper = this.company.documents.find(({ title }) => title === `Postmortem: ${topic}`);
    return [...new Set([...records.flatMap(({ id, sourceMessageId }) => [sourceMessageId, id]), ...(cause ? [cause.id] : []), ...(paper ? [paper.id] : [])])];
  }

  /** Words of a text that also occur in the target, with other endings or the same first five letters. */
  shared(text: string, target: string): string[] {
    const known = queryWords(target);
    return queryWords(text).filter(word => known.some(other => stem(other) === stem(word) || (word.length >= 5 && other.length >= 5 && word.slice(0, 5) === other.slice(0, 5))));
  }

  /** Whether nobody ever wrote one of these words, in any channel. */
  neverWritten = (list: string[]): boolean => {
    this.vocabulary ??= new Set([...this.company.messages.map(({ text }) => text), ...this.company.documents.map(({ title, body }) => `${title} ${body}`)].flatMap(text => partsOf(text).stems));
    return !list.some(word => this.vocabulary!.has(stem(word.toLowerCase())));
  };

  hidden(): HiddenChannel[] {
    return this.company.channels.filter(({ kind }) => kind !== "public").map(({ id, name, kind, memberIds }) => ({
      id, name, kind: kind as "private" | "dm", memberIds,
      ids: [...this.company.messages.filter(({ channelId }) => channelId === id).map(message => message.id), ...this.company.memory.filter(({ channelId }) => channelId === id).map(record => record.id)],
    }));
  }

  facts(): CorpusFacts {
    const { messages, threads, memory, documents, people, channels } = this.company;
    const everything = messages.filter((_, index) => index % 1_999 === 0 && this.channel(messages[index]!.channelId).kind === "public");
    return {
      seed: this.seed, scale: this.scale, messages: messages.length, threads: threads.length, memory: memory.length, documents: documents.length, people: people.length, channels: channels.length,
      sha256: sha256(JSON.stringify({ messages, threads, memory, documents, people, channels })),
      sentinels: everything.map(({ id, text }) => ({ id, sha256: sha256(text) })), hidden: this.hidden(),
    };
  }
}

export const newestFirst = (a: { ts: string; id: string }, b: { ts: string; id: string }): number => a.ts > b.ts ? -1 : a.ts < b.ts ? 1 : a.id < b.id ? -1 : 1;

export function required<T>(value: T | undefined | null, what: string): T {
  if (value === undefined || value === null) throw new Error(`The corpus has no ${what}.`);
  return value;
}

/** The day after a timestamp, as `after:` needs the day before it. */
export const dayOf = (ts: string): string => ts.slice(0, 10);
