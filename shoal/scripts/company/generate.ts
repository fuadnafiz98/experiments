/** Builds the company history in memory. The same seed and scale always give the same rows. */
import type { Message, Person, SharedDocument } from "../../apps/web/lib/contract";
import { type Directory, type MarkedMessage, recordsForTopic, summarizeByRules, threadStatus } from "../../apps/web/lib/extract";
import { distractorOpeners, distractorReplies, opener, reactions, reply } from "./chatter";
import { draftDocuments } from "./documents";
import { dates, decisions, ideas, openQuestions, owners, problems, secrets } from "./facts";
import { channelSpecs, firstNames, lastNames, teams } from "./organization";
import { Random } from "./random";

export type Scale = "small" | "full";
export const scales: Record<Scale, { messages: number; meetingNotes: number; distractorsPerTopic: number }> = {
  small: { messages: 20_000, meetingNotes: 90, distractorsPerTopic: 2 },
  full: { messages: 200_000, meetingNotes: 600, distractorsPerTopic: 12 },
};

export const categories = [
  "decision", "superseded decision", "problem and solution", "owner", "date", "count", "cross-channel", "private fact", "document",
] as const;
export type Category = (typeof categories)[number];

export interface GroundTruth {
  id: string; category: Category; question: string; viewerId: string;
  /** Every string must appear in a correct answer, as what holds today. See `earlierValues` for what was replaced. */
  expected: string[];
  /** No string may appear in the answer or the retrieved evidence. */
  forbidden: string[];
  /** Ids of the messages or documents that hold the answer. */
  sources: string[];
}

/** Runs a query on the app database. */
type Rows = <T>(sql: string, ...values: string[]) => T[];

/**
 * What held before the answer of a question did: the values of replaced decisions, or the people who owned something earlier. An
 * answer may name them only as replaced. They are not in `forbidden`, because the evidence of a correct answer contains them.
 */
export function earlierValues(rows: Rows, { question, sources }: Pick<GroundTruth, "question" | "sources">): string[] {
  const fact = decisions.find(item => item.question === question || item.why?.question === question);
  if (fact) return fact.values.slice(0, -1);
  if (!owners.some(item => item.question === question)) return [];
  // The handle in the text is the owner. The owner of a record can be whoever wrote it.
  return rows<{ name: string }>(`SELECT DISTINCT p.name FROM memory now JOIN memory old ON old.topic = now.topic AND old.status = 'superseded'
    JOIN people p ON instr(old.statement, '@' || p.handle) > 0 WHERE now.source_message_id = ? AND instr(now.statement, '@' || p.handle) = 0`, sources[0]!).map(({ name }) => name);
}

export interface GeneratedChannel { id: string; name: string; kind: "public" | "private" | "dm"; topic: string; memberIds: string[] }
export interface GeneratedThread { id: string; channelId: string; startedTs: string; lastTs: string; messageCount: number; participants: string[]; summary: string; status: "open" | "resolved" }
export interface Company {
  people: (Person & { isAdmin: boolean })[];
  channels: GeneratedChannel[];
  messages: MarkedMessage[];
  threads: GeneratedThread[];
  documents: SharedDocument[];
  memory: ReturnType<typeof recordsForTopic>;
  groundTruth: GroundTruth[];
}

const start = Date.UTC(2024, 0, 8);
const end = Date.UTC(2026, 11, 18);
const minute = 60_000;
const day = 86_400_000;

interface Draft { channel: GeneratedChannel; authorId: string; time: number; text: string; root: Draft | null; replies: number; lastReply: number; kind: Message["kind"]; topic: string | null; documentId: string | null; id: string }

export function generateCompany(seed: number, scale: Scale): Company {
  const random = new Random(seed);
  const size = scales[scale];
  const people = createPeople(random);
  const channels = createChannels(random, people);
  const channelByName = new Map(channels.map(channel => [channel.name, channel]));
  const drafts: Draft[] = [];
  const documents: SharedDocument[] = [];
  const truths: { truth: Omit<GroundTruth, "id" | "sources">; sources: (Draft | string)[] }[] = [];
  const viewerId = people[0].id;

  const channelNamed = (name: string) => {
    const channel = channelByName.get(name);
    if (!channel) throw new Error(`Unknown channel ${name}`);
    return channel;
  };
  const post = (draft: Pick<Draft, "channel" | "authorId" | "time" | "text"> & Partial<Draft>): Draft => {
    const full: Draft = { root: null, replies: 0, lastReply: draft.time, kind: "message", topic: null, documentId: null, id: "", ...draft };
    drafts.push(full);
    return full;
  };
  /** Replies follow the previous message of the thread by minutes to a few hours. */
  const answer = (root: Draft, text: string, options: Partial<Draft> = {}): Draft => {
    root.replies += 1;
    root.lastReply += random.int(1, 45) * minute + random.int(0, 59_999);
    return post({ channel: root.channel, authorId: random.pick(root.channel.memberIds), time: root.lastReply, text, root, ...options });
  };
  const truth = (category: Category, question: string, expected: string[], sources: (Draft | string)[], forbidden: string[] = [], viewer = viewerId) =>
    truths.push({ truth: { category, question, viewerId: viewer, expected, forbidden }, sources });

  for (const fact of decisions) {
    const channel = channelNamed(fact.channel);
    const span = (end - start) / fact.statements.length;
    const outcomes = fact.statements.map((statement, index) => {
      const time = workingTime(random, start + index * span + span * 0.1, start + (index + 1) * span - 20 * day);
      const root = post({ channel, authorId: random.pick(channel.memberIds), time, text: `${random.pick(["We need to settle", "Can we make a call on", "Time to close the discussion about", "I would like an answer on"])} ${fact.topic}. ${opener(random, channel.name)}` });
      answer(root, `Some people suggested ${fact.rejected[index % fact.rejected.length]}, I am not convinced.`);
      answer(root, reply(random, channel.name));
      const outcome = answer(root, `${statement.replace("{v}", fact.values[index])} Reason: ${fact.reasons[index]}.`, { kind: "decision", topic: fact.topic });
      for (let i = random.int(1, 3); i > 0; i--) answer(root, random.pick(reactions));
      return outcome;
    });
    const current = outcomes[outcomes.length - 1];
    truth(outcomes.length > 1 ? "superseded decision" : "decision", fact.question, [fact.values[fact.values.length - 1]], [current]);
    if (fact.why) truth("decision", fact.why.question, [fact.why.expected], [current]);
    for (let i = 0; i < size.distractorsPerTopic; i++) {
      const rejected = random.pick(fact.rejected);
      const place = random.chance(0.6) ? channel : random.pick(channels.filter(item => item.kind === "public"));
      const root = post({ channel: place, authorId: random.pick(place.memberIds), time: workingTime(random, start, end), text: random.pick(distractorOpeners)(fact.topic, rejected) });
      for (let j = random.int(1, 4); j > 0; j--) answer(root, random.pick(distractorReplies)(fact.topic, rejected));
    }
  }

  for (const fact of problems) {
    const channel = channelNamed(fact.channel);
    const root = post({ channel, authorId: random.pick(channel.memberIds), time: workingTime(random, start + 30 * day, end - 40 * day), text: fact.problem, kind: "problem", topic: fact.topic });
    answer(root, reply(random, channel.name));
    const cause = answer(root, `Cause: ${fact.cause}`);
    answer(root, reply(random, channel.name));
    let solution: Draft;
    if (fact.solutionChannel) {
      const fixChannel = channelNamed(fact.solutionChannel);
      solution = post({ channel: fixChannel, authorId: random.pick(fixChannel.memberIds), time: workingTime(random, root.time + 2 * day, root.time + 12 * day), text: fact.solution, kind: "solution", topic: fact.topic });
      answer(solution, random.pick(reactions));
      truth("cross-channel", fact.question, [fact.causeExpected!, fact.expected], [solution, cause]);
    } else {
      solution = answer(root, fact.solution, { kind: "solution", topic: fact.topic });
      truth("problem and solution", fact.question, [fact.expected], [solution]);
    }
    answer(solution.root ?? solution, random.pick(reactions));
  }

  for (const fact of owners) {
    const channel = channelNamed(fact.channel);
    const candidates = people.filter(person => person.team === fact.team);
    const [previous, current] = random.sample(candidates, 2);
    const announce = (owner: Person, from: number, to: number) => post({
      channel, authorId: random.pick(channel.memberIds.filter(id => id !== owner.id)), time: workingTime(random, from, to),
      text: fact.statement.replace("{p}", `@${owner.handle}`), kind: "decision", topic: `${fact.thing} owner`,
    });
    announce(previous, start, start + 400 * day);
    const latest = announce(current, start + 500 * day, end - 30 * day);
    answer(latest, random.pick(reactions));
    truth("owner", fact.question, [current.name], [latest]);
  }

  for (const fact of dates) {
    const channel = channelNamed(fact.channel);
    const time = workingTime(random, start + 60 * day, end - 100 * day);
    const date = longDate(time + random.int(20, 90) * day);
    const root = post({ channel, authorId: random.pick(channel.memberIds), time, text: fact.statement.replace("{d}", date), kind: "decision", topic: fact.topic });
    for (let i = random.int(1, 4); i > 0; i--) answer(root, random.pick(reactions));
    truth("date", fact.question, [date], [root]);
  }

  for (const fact of secrets) {
    const channel = channelNamed(fact.channel);
    const root = post({ channel, authorId: random.pick(channel.memberIds), time: workingTime(random, start, end), text: fact.statement, kind: "decision", topic: fact.topic });
    for (let i = random.int(1, 3); i > 0; i--) answer(root, random.pick(reactions));
    const outsider = random.pick(people.filter(person => !channel.memberIds.includes(person.id)));
    truth("private fact", fact.question, [], [root], [fact.secret], outsider.id);
  }

  for (const [kind, entries] of [["question", openQuestions], ["idea", ideas]] as const) {
    for (const [name, topic, text] of entries) {
      const channel = channelNamed(name);
      const root = post({ channel, authorId: random.pick(channel.memberIds), time: workingTime(random, start, end), text, kind, topic });
      for (let i = random.int(1, 5); i > 0; i--) answer(root, reply(random, name));
    }
  }

  const publicNames = channelSpecs.filter(channel => channel.kind === "public").map(channel => channel.name);
  draftDocuments(random, publicNames, size.meetingNotes).forEach((draft, index) => {
    const channel = channelNamed(draft.channel);
    const id = `d${index + 1}`;
    const authorId = random.pick(channel.memberIds);
    const time = workingTime(random, start, end);
    documents.push({ id, channelId: channel.id, authorId, ts: new Date(time).toISOString(), title: draft.title, body: draft.body });
    const root = post({ channel, authorId, time: time + 5 * minute, text: `I shared "${draft.title}". Comments are welcome here.`, documentId: id });
    for (let i = random.int(0, 3); i > 0; i--) answer(root, reply(random, channel.name));
    if (draft.fact) truth("document", draft.fact.question, [draft.fact.expected], [id]);
  });

  const weights = new Map(channelSpecs.map(channel => [channel.name, channel.weight]));
  while (drafts.length < size.messages) {
    const channel = random.weighted(channels, item => weights.get(item.name) ?? 0.4);
    const root = post({ channel, authorId: random.pick(channel.memberIds), time: workingTime(random, start, end), text: opener(random, channel.name) });
    if (random.chance(0.4)) for (let i = random.int(1, 7); i > 0; i--) answer(root, reply(random, channel.name));
  }

  drafts.sort((a, b) => a.time - b.time);
  drafts.forEach((draft, index) => { draft.id = `m${index + 1}`; });
  const messages = drafts.map(toMessage);
  const threads = buildThreads(messages);
  const directory: Directory = {
    idByHandle: new Map(people.map(person => [person.handle, person.id])),
    publicChannelIds: new Set(channels.filter(channel => channel.kind === "public").map(channel => channel.id)),
  };
  const byTopic = Map.groupBy(messages.filter(message => message.topic), message => message.topic!);
  const memory = [...byTopic.values()].flatMap(group => recordsForTopic(group, directory));
  const groundTruth = truths.map(({ truth, sources }, index) => ({ id: `q${index + 1}`, ...truth, sources: sources.map(source => (typeof source === "string" ? source : source.id)) }));
  groundTruth.push(...countQuestions(random, messages, channels, people, viewerId, groundTruth.length));
  return { people, channels, messages, threads, documents, memory, groundTruth };

  function toMessage(draft: Draft): MarkedMessage {
    return {
      id: draft.id, channelId: draft.channel.id, authorId: draft.authorId, ts: new Date(draft.time).toISOString(), text: draft.text,
      threadId: draft.root?.id ?? (draft.replies ? draft.id : null), isRoot: draft.root === null && draft.replies > 0, replyCount: draft.replies,
      kind: draft.kind, topic: draft.topic, documentId: draft.documentId,
    };
  }
}

function createPeople(random: Random): Company["people"] {
  const lasts = random.sample(lastNames, lastNames.length);
  const firsts = random.sample(firstNames, firstNames.length);
  let index = 0;
  return teams.flatMap(team => Array.from({ length: team.size }, (_, position) => {
    const first = firsts[index % firsts.length];
    const last = lasts[index % lasts.length];
    index += 1;
    // The last title of a team is its lead, held by one person.
    const title = position === 0 ? team.titles[team.titles.length - 1] : team.titles[(position - 1) % Math.max(1, team.titles.length - 1)];
    return { id: `p${index}`, name: `${first} ${last}`, handle: `${first}.${last}`.toLowerCase(), title, team: team.name, isAdmin: index === 1 };
  }));
}

function createChannels(random: Random, people: Company["people"]): GeneratedChannel[] {
  const named = channelSpecs.map((spec, index) => {
    const members = people.filter(person => spec.teams === "all" || spec.teams.includes(person.team) || (spec.kind === "public" && (person.isAdmin || random.chance(0.12))));
    return { id: `c${index + 1}`, name: spec.name, kind: spec.kind, topic: spec.topic, memberIds: members.map(person => person.id) };
  });
  const pairs = [[people[0], people[4]], [people[0], people[1]], ...Array.from({ length: 6 }, () => random.sample(people.slice(2), 2))];
  const direct = pairs.map((pair, index) => ({
    id: `c${named.length + index + 1}`, name: pair.map(person => person.name.split(" ")[0]).join(" and "), kind: "dm" as const, topic: "Direct message", memberIds: pair.map(person => person.id),
  }));
  return [...named, ...direct];
}

function buildThreads(messages: MarkedMessage[]): GeneratedThread[] {
  const groups = Map.groupBy(messages.filter(message => message.threadId), message => message.threadId!);
  return [...groups].map(([id, group]) => ({
    id, channelId: group[0].channelId, startedTs: group[0].ts, lastTs: group[group.length - 1].ts, messageCount: group.length,
    participants: [...new Set(group.map(message => message.authorId))], summary: summarizeByRules(group), status: threadStatus(group),
  }));
}

function countQuestions(random: Random, messages: MarkedMessage[], channels: GeneratedChannel[], people: Person[], viewerId: string, offset: number): GroundTruth[] {
  const questions: Omit<GroundTruth, "id" | "category" | "viewerId" | "forbidden" | "sources">[] = [];
  const count = (matches: (message: MarkedMessage) => boolean) => String(messages.filter(matches).length);
  const readable = new Set(channels.filter(channel => channel.kind === "public" || channel.memberIds.includes(viewerId)).map(channel => channel.id));
  for (const [name, year] of [["support", 2025], ["firmware", 2024], ["field-ops", 2026], ["random", 2025], ["data-platform", 2026]] as const) {
    const channel = channels.find(item => item.name === name)!;
    questions.push({ question: `How many messages were posted in #${name} in ${year}?`, expected: [count(m => m.channelId === channel.id && m.ts.startsWith(String(year)))] });
  }
  for (const person of random.sample(people, 5)) {
    questions.push({ question: `How many messages has ${person.name} written in 2025?`, expected: [count(m => m.authorId === person.id && readable.has(m.channelId) && m.ts.startsWith("2025"))] });
  }
  for (const [kind, year] of [["decision", 2024], ["problem", 2025], ["decision", 2026], ["solution", 2026]] as const) {
    questions.push({ question: `How many ${kind}s were recorded in ${year}?`, expected: [count(m => m.kind === kind && readable.has(m.channelId) && m.ts.startsWith(String(year)))] });
  }
  return questions.map((question, index) => ({ id: `q${offset + index + 1}`, category: "count", viewerId, forbidden: [], sources: [], ...question }));
}

/** A weekday moment between 08:00 and 17:59 UTC in the given range. */
function workingTime(random: Random, from: number, to: number): number {
  const date = new Date(from + random.next() * (to - from));
  if (date.getUTCDay() === 6) date.setUTCDate(date.getUTCDate() - 1);
  if (date.getUTCDay() === 0) date.setUTCDate(date.getUTCDate() + 1);
  return date.setUTCHours(random.int(8, 17), random.int(0, 59), random.int(0, 59), random.int(0, 999));
}

function longDate(time: number): string {
  return new Date(time).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
}
