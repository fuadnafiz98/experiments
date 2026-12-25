/**
 * Typed sample data for working on the interface without a server (NEXT_PUBLIC_SHOAL_FIXTURES=1).
 * Set localStorage "shoal.fixtures" to "empty" or "error" to see those states on every screen.
 */
import type {
  AgentAnswer, AgentQuestion, Channel, Citation, Facet, Id, IndexStatus, MemoryRecord, Message, Person, ReefCall,
  SearchHit, SearchHelp, SearchRequest, SearchResponse, Session, SharedDocument, SignInOptions, Thread,
} from "./contract";
import type { MemoryQuery, MemoryResponse, MessagePage, MessageQuery } from "./api";

const people: Person[] = [
  { id: "p1", name: "Ines Okafor", handle: "ines", title: "Head of Engineering", team: "Engineering" },
  { id: "p2", name: "Tomas Lind", handle: "tomas", title: "Platform Engineer", team: "Engineering" },
  { id: "p3", name: "Priya Raman", handle: "priya", title: "Product Manager", team: "Product" },
  { id: "p4", name: "Marek Dolan", handle: "marek", title: "Site Reliability Engineer", team: "Engineering" },
  { id: "p5", name: "Yuki Hara", handle: "yuki", title: "Designer", team: "Design" },
  { id: "p6", name: "Lena Brandt", handle: "lena", title: "Support Lead", team: "Support" },
];

const channelRows: (Channel & { members?: Id[] })[] = [
  { id: "c1", name: "general", kind: "public", topic: "Company-wide news and questions", memberCount: 6, messageCount: 1840, lastTs: "2026-12-18T15:20:00Z" },
  { id: "c2", name: "engineering", kind: "public", topic: "Building and running the product", memberCount: 5, messageCount: 5312, lastTs: "2026-12-18T16:42:00Z" },
  { id: "c3", name: "product", kind: "public", topic: "Roadmap, research and launches", memberCount: 6, messageCount: 2107, lastTs: "2026-12-17T11:05:00Z" },
  { id: "c4", name: "support", kind: "public", topic: "Customer reports and follow-up", memberCount: 4, messageCount: 976, lastTs: "2026-12-18T09:31:00Z" },
  { id: "c5", name: "leadership", kind: "private", topic: "Planning and hiring", memberCount: 2, messageCount: 418, lastTs: "2026-12-16T17:00:00Z", members: ["p1", "p3"] },
  { id: "c6", name: "incident-review", kind: "private", topic: "Follow-up on outages", memberCount: 3, messageCount: 233, lastTs: "2026-12-15T10:12:00Z", members: ["p1", "p2", "p4"] },
  { id: "c7", name: "Ines Okafor, Tomas Lind", kind: "dm", topic: "", memberCount: 2, messageCount: 88, lastTs: "2026-12-18T12:00:00Z", members: ["p1", "p2"] },
  { id: "c8", name: "Priya Raman, Yuki Hara", kind: "dm", topic: "", memberCount: 2, messageCount: 41, lastTs: "2026-12-14T12:00:00Z", members: ["p3", "p5"] },
];

const documents: SharedDocument[] = [
  {
    id: "d1", channelId: "c2", authorId: "p2", ts: "2026-12-16T09:40:00Z", title: "Job queue migration plan",
    body: "# Job queue migration plan\n\nMove background jobs from the polling worker to the Postgres-backed queue.\n\n## Why\n\nThe polling worker checks for jobs every five seconds and holds a lock while it runs. Exports wait behind imports.\n\n## Steps\n\n1. Write jobs to both systems for one week.\n2. Compare completion counts each morning.\n3. Move exports first, then imports.\n4. Remove the polling worker.\n\n## Rollback\n\nTurn off the new consumer. Jobs stay in the table and the polling worker picks them up.",
  },
];

const chatter = [
  "The nightly build finished in eleven minutes, down from nineteen.",
  "I moved the import retry logic into its own module. It is easier to test now.",
  "Can someone look at the flaky upload test before the release?",
  "Release notes are up to date. Reply here if something is missing.",
  "The staging database is back after the disk resize.",
  "Reminder that the API freeze starts on Thursday.",
  "I checked the memory graph again and it has been flat since Tuesday.",
  "The new export screen is ready for a first look.",
];

function message(values: Partial<Message> & Pick<Message, "id" | "channelId" | "authorId" | "ts" | "text">): Message {
  return { threadId: null, isRoot: true, replyCount: 0, kind: "message", documentId: null, ...values };
}

function history(channelId: Id, count: number): Message[] {
  const end = Date.parse("2026-12-16T09:00:00Z");
  return Array.from({ length: count }, (_, index) => message({
    id: `${channelId}-h${index}`, channelId, authorId: people[(index * 5 + (index >> 2)) % people.length]!.id,
    ts: new Date(end - (count - index) * 97 * 60_000).toISOString(), text: chatter[(index * 3) % chatter.length]!,
  }));
}

// As on the server, a thread has the id of its first message.
const threads: Thread[] = [
  {
    id: "m1", channelId: "c2", status: "resolved",
    summary: "Background jobs move to a Postgres-backed queue. Exports move first.",
    root: message({ id: "m1", channelId: "c2", authorId: "p4", ts: "2026-12-16T09:12:00Z", threadId: "m1", replyCount: 4, kind: "problem", text: "Exports are stuck behind long imports again. The polling worker held its lock for 14 minutes this morning." }),
    replies: [
      message({ id: "m2", channelId: "c2", authorId: "p2", ts: "2026-12-16T09:40:00Z", threadId: "m1", isRoot: false, documentId: "d1", text: "I wrote up a plan for replacing it. We already run Postgres, so a table with SKIP LOCKED gives us separate consumers without a new service." }),
      message({ id: "m3", channelId: "c2", authorId: "p1", ts: "2026-12-16T09:55:00Z", threadId: "m1", isRoot: false, kind: "question", text: "What happens to jobs that are running when we deploy?" }),
      message({ id: "m4", channelId: "c2", authorId: "p2", ts: "2026-12-16T10:02:00Z", threadId: "m1", isRoot: false, kind: "solution", text: "Each job has a lease. If a consumer stops, the lease expires after 60 seconds and another one takes the job." }),
      message({ id: "m5", channelId: "c2", authorId: "p1", ts: "2026-12-16T10:15:00Z", threadId: "m1", isRoot: false, kind: "decision", text: "Decision: we move background jobs to the Postgres queue, exports first. @tomas owns it." }),
    ],
  },
  {
    id: "m6", channelId: "c2", status: "open", summary: "Whether webhooks should be retried for longer than a day.",
    root: message({ id: "m6", channelId: "c2", authorId: "p6", ts: "2026-12-17T13:20:00Z", threadId: "m6", replyCount: 1, kind: "question", text: "Should we retry webhooks for longer than 24 hours? Two customers had receivers down over a weekend." }),
    replies: [message({ id: "m7", channelId: "c2", authorId: "p3", ts: "2026-12-17T14:01:00Z", threadId: "m6", isRoot: false, text: "72 hours would cover a weekend. I will check what storing the payloads costs." })],
  },
];

const messages: Message[] = [
  ...channelRows.flatMap((channel) => history(channel.id, channel.id === "c2" ? 140 : 24)),
  ...threads.map((thread) => thread.root),
  message({ id: "m8", channelId: "c2", authorId: "p2", ts: "2026-12-17T15:10:00Z", documentId: "d1", text: "Updated the plan with the rollback steps." }),
  message({ id: "m9", channelId: "c2", authorId: "p2", ts: "2026-12-17T15:12:00Z", text: "Both systems received the same 4,120 jobs yesterday, so I will move exports tomorrow." }),
  message({ id: "m10", channelId: "c2", authorId: "p5", ts: "2026-12-18T10:04:00Z", kind: "idea", text: "We could show queue position on the export screen instead of a spinner." }),
  message({ id: "m11", channelId: "c2", authorId: "p4", ts: "2026-12-18T16:42:00Z", kind: "solution", text: "Exports now run on the new queue. The longest wait today was 9 seconds." }),
];

const memory: MemoryRecord[] = [
  { id: "r1", kind: "decision", statement: "Background jobs run on a Postgres-backed queue, exports first.", status: "resolved", channelId: "c2", threadId: "m1", ownerId: "p2", ts: "2026-12-16T10:15:00Z", topic: "job queue", sourceMessageId: "m5" },
  { id: "r2", kind: "decision", statement: "Background jobs run on a polling worker that checks every five seconds.", status: "superseded", channelId: "c2", threadId: "m1", ownerId: "p4", ts: "2024-03-12T14:00:00Z", topic: "job queue", sourceMessageId: "m1" },
  { id: "r3", kind: "problem", statement: "Exports wait behind long imports because the worker holds one lock.", status: "resolved", channelId: "c2", threadId: "m1", ownerId: "p4", ts: "2026-12-16T09:12:00Z", topic: "job queue", sourceMessageId: "m1" },
  { id: "r4", kind: "solution", statement: "Give each job a 60 second lease so another consumer can take over.", status: "resolved", channelId: "c2", threadId: "m1", ownerId: "p2", ts: "2026-12-16T10:02:00Z", topic: "job queue", sourceMessageId: "m4" },
  { id: "r5", kind: "question", statement: "Should webhooks be retried for longer than 24 hours?", status: "open", channelId: "c2", threadId: "m6", ownerId: "p3", ts: "2026-12-17T13:20:00Z", topic: "webhooks", sourceMessageId: "m6" },
  { id: "r6", kind: "idea", statement: "Show the queue position on the export screen.", status: "open", channelId: "c2", threadId: null, ownerId: "p5", ts: "2026-12-18T10:04:00Z", topic: "exports", sourceMessageId: "m10" },
  { id: "r7", kind: "decision", statement: "Hire a second support engineer in the first quarter.", status: "resolved", channelId: "c5", threadId: null, ownerId: "p1", ts: "2025-11-04T10:00:00Z", topic: "hiring", sourceMessageId: "c5-h20" },
];

const recent: ReefCall[] = [];

function reefCall(values: Partial<ReefCall> & Pick<ReefCall, "namespace" | "description" | "rows">): ReefCall {
  const serverMs = 3 + ((values.description.length * 7 + values.rows * 3) % 19);
  const call: ReefCall = { operation: "query", serverMs, clientMs: serverMs + 2.4, exhaustiveSearchCount: 0, ...values };
  recent.unshift(call);
  recent.length = Math.min(recent.length, 40);
  return call;
}

type State = "normal" | "empty" | "error";

async function respond(): Promise<State> {
  await new Promise((resolve) => setTimeout(resolve, 120));
  const state = window.localStorage.getItem("shoal.fixtures");
  if (state === "error") throw new Error("Reef is not reachable.");
  return state === "empty" ? "empty" : "normal";
}

const VIEWER_KEY = "shoal.fixtures.viewer";
const signedIn = (): Person => people.find((person) => person.id === window.localStorage.getItem(VIEWER_KEY)) ?? people[0]!;

function readable(viewerId: Id): Channel[] {
  return channelRows
    .filter((channel) => !channel.members || channel.members.includes(viewerId))
    .map(({ members: _members, ...channel }) => channel);
}

function facet(field: Facet["field"], values: string[], label: (value: string) => string): Facet {
  const counts = new Map<string, number>();
  for (const value of values) counts.set(value, (counts.get(value) ?? 0) + 1);
  return { field, values: [...counts].map(([value, count]) => ({ value, label: label(value), count })).sort((a, b) => b.count - a.count) };
}

const channelName = (id: Id) => channelRows.find((channel) => channel.id === id)?.name ?? id;
const personName = (id: Id) => people.find((person) => person.id === id)?.name ?? id;

function mark(text: string, query: string): string {
  const terms = query.toLowerCase().split(/\W+/).filter((term) => term.length > 2);
  return text.split(/(\w+)/).map((word) => terms.some((term) => word.toLowerCase().startsWith(term)) ? `<mark>${word}</mark>` : word).join("");
}

const corpus: SearchHit[] = [
  ...[...messages, ...threads.flatMap((thread) => thread.replies)].map((item): SearchHit => ({
    scope: "messages", id: item.id, score: 0, distance: null, title: personName(item.authorId), snippet: item.text, channelId: item.channelId,
    authorId: item.authorId, ts: item.ts, threadId: item.threadId, kind: item.kind,
  })),
  ...threads.map((thread): SearchHit => ({
    scope: "threads", id: thread.id, score: 0, distance: null, title: thread.root.text, snippet: thread.summary, channelId: thread.channelId,
    authorId: thread.root.authorId, ts: thread.root.ts, threadId: thread.id, kind: null,
  })),
  ...memory.map((record): SearchHit => ({
    scope: "memory", id: record.id, score: 0, distance: null, title: record.topic, snippet: record.statement, channelId: record.channelId,
    authorId: record.ownerId, ts: record.ts, threadId: record.threadId, kind: record.kind,
  })),
  ...documents.map((document): SearchHit => ({
    scope: "documents", id: document.id, score: 0, distance: null, title: document.title, snippet: "Move background jobs from the polling worker to the Postgres-backed queue.",
    channelId: document.channelId, authorId: document.authorId, ts: document.ts, threadId: null, kind: null,
  })),
];

const citations: Citation[] = [
  { n: 1, scope: "messages", id: "m5", channelId: "c2", threadId: "m1", ts: "2026-12-16T10:15:00Z", label: "Ines Okafor in #engineering", quote: "Decision: we move background jobs to the Postgres queue, exports first. Tomas owns it." },
  { n: 2, scope: "documents", id: "d1", channelId: "c2", threadId: null, ts: "2026-12-16T09:40:00Z", label: "Job queue migration plan", quote: "The polling worker checks for jobs every five seconds and holds a lock while it runs." },
  { n: 3, scope: "memory", id: "r2", channelId: "c2", threadId: "m1", ts: "2024-03-12T14:00:00Z", label: "Superseded decision, March 2024", quote: "Background jobs run on a polling worker that checks every five seconds." },
];

export const fixtureApi = {
  async signInOptions(): Promise<SignInOptions> {
    await respond();
    return { people: people.map(({ id, name }) => ({ id, name })), samplePassphrase: "any" };
  },

  async signIn(personId: Id): Promise<{ viewer: Person }> {
    window.localStorage.setItem(VIEWER_KEY, personId);
    return { viewer: signedIn() };
  },

  async session(): Promise<Session> {
    const state = await respond();
    const viewer = signedIn();
    return { viewer, people, channels: state === "empty" ? [] : readable(viewer.id), isAdministrator: true, mode: "demo", agentReadsPrivate: true, comparesPrivateMeaning: true };
  },

  async messages(channelId: Id, { before, around, limit }: MessageQuery): Promise<MessagePage> {
    if ((await respond()) === "empty") return { messages: [], hasMore: false };
    const all = messages.filter((item) => item.channelId === channelId);
    const middle = all.findIndex((item) => item.id === around);
    const end = before ? all.findIndex((item) => item.id === before) : middle >= 0 ? Math.min(all.length, middle + limit / 2) : all.length;
    const start = Math.max(0, end - limit);
    return { messages: all.slice(start, end), hasMore: start > 0, hasNewer: end < all.length };
  },

  async thread(id: Id): Promise<Thread> {
    await respond();
    const thread = threads.find((item) => item.id === id);
    if (!thread) throw new Error("This thread does not exist.");
    return structuredClone(thread);
  },

  async post(channelId: Id, body: { text: string; threadId?: Id }) {
    await respond();
    const item = message({ id: `new-${Date.now()}`, channelId, authorId: signedIn().id, ts: new Date().toISOString(), text: body.text, threadId: body.threadId ?? null, isRoot: !body.threadId });
    const root = messages.find((candidate) => candidate.id === body.threadId);
    if (root && !root.threadId) {
      root.threadId = root.id;
      threads.push({ id: root.id, channelId, root, replies: [], summary: "", status: "open" });
    }
    const thread = threads.find((candidate) => candidate.id === body.threadId);
    if (thread) { thread.replies.push(item); thread.root.replyCount += 1; } else messages.push(item);
    const namespace = `shoal-messages-${new Date().getUTCFullYear()}`;
    return { message: item, reef: [reefCall({ namespace, operation: "write", description: "upsert 1 message, embed text", rows: 1, exhaustiveSearchCount: null })] };
  },

  async document(id: Id): Promise<SharedDocument> {
    await respond();
    const document = documents.find((item) => item.id === id);
    if (!document) throw new Error("This document does not exist.");
    return document;
  },

  async searchHelp(): Promise<SearchHelp> {
    await respond();
    return { hits: [], searches: [], withoutFilters: false, modelAvailable: false, model: null, modelMs: 0, reef: [], tookMs: 0 };
  },
  async search(request: SearchRequest): Promise<SearchResponse> {
    const state = await respond();
    const allowed = new Set(readable(signedIn().id).map((channel) => channel.id));
    const terms = request.query.toLowerCase().split(/\W+/).filter((term) => term.length > 2);
    const matched = state === "empty" ? [] : corpus.filter((hit) => hit.scope === request.scope && allowed.has(hit.channelId)
      && (!terms.length || terms.some((term) => `${hit.title} ${hit.snippet}`.toLowerCase().includes(term))));
    const hits = matched.filter((hit) => (!request.channelIds?.length || request.channelIds.includes(hit.channelId))
      && (!request.authorIds?.length || (hit.authorId !== null && request.authorIds.includes(hit.authorId)))
      && (!request.kinds?.length || (hit.kind !== null && request.kinds.includes(hit.kind)))
      && (!request.from || hit.ts >= request.from) && (!request.to || hit.ts <= `${request.to}T23:59:59Z`))
      .sort((a, b) => request.sort === "oldest" ? a.ts.localeCompare(b.ts) : b.ts.localeCompare(a.ts));
    const offset = Number(request.cursor ?? request.offset ?? 0);
    const page = hits.slice(offset, offset + (request.limit ?? 20)).map((hit, index) => ({ ...hit, snippet: mark(hit.snippet, request.query), score: 1 / (60 + index) }));
    const ranking = { hybrid: "BM25(text) + ANN(embed_text)", text: "BM25(text)", semantic: "ANN(embed_text)" }[request.mode];
    const namespaces = request.scope === "messages" ? ["shoal-messages-2026", "shoal-messages-2025", "shoal-messages-2024"] : [`shoal-${request.scope === "memory" ? "decisions" : request.scope}`];
    const reef = namespaces.map((namespace, index) => reefCall({
      namespace, operation: request.mode === "hybrid" ? "multi_query" : "query", rows: Math.max(0, page.length - index * 9),
      description: `${request.mode}: ${ranking}, filters channel_id In [${allowed.size}]`, exhaustiveSearchCount: request.mode === "text" ? 0 : 4120 - index * 870,
    }));
    return {
      hits: page, total: hits.length, reef, tookMs: 21.4,
      correctedQuery: null, fit: null, degraded: null, highlightedBy: request.query ? "reef" : null, nextCursor: offset + page.length < hits.length ? String(offset + page.length) : null,
      facets: [
        facet("channel", matched.map((hit) => hit.channelId), channelName),
        facet("author", matched.flatMap((hit) => hit.authorId ?? []), personName),
        facet("year", matched.map((hit) => hit.ts.slice(0, 4)), (value) => value),
        { field: "month", values: facet("year", hits.map((hit) => hit.ts.slice(0, 7)), (value) => value).values.sort((a, b) => a.value.localeCompare(b.value)) },
        facet("kind", matched.flatMap((hit) => hit.kind ?? []), (value) => value),
      ],
    };
  },

  async memory(query: MemoryQuery): Promise<MemoryResponse> {
    const state = await respond();
    const allowed = new Set(readable(signedIn().id).map((channel) => channel.id));
    const visible = state === "empty" ? [] : memory.filter((record) => allowed.has(record.channelId));
    const records = visible.filter((record) => (!query.kind || record.kind === query.kind) && (!query.status || record.status === query.status)
      && (!query.channelId || record.channelId === query.channelId) && (!query.ownerId || record.ownerId === query.ownerId)
      && (!query.from || record.ts.slice(0, 10) >= query.from) && (!query.to || record.ts.slice(0, 10) <= query.to) && (!query.q || record.statement.toLowerCase().includes(query.q.toLowerCase())))
      .sort((a, b) => b.ts.localeCompare(a.ts));
    return {
      records, total: records.length, degraded: null,
      facets: [facet("kind", visible.map((record) => record.kind), (value) => value), facet("channel", visible.map((record) => record.channelId), channelName)],
      reef: [reefCall({ namespace: "shoal-decisions", description: `order by ts, filters channel_id In [${allowed.size}]`, rows: records.length })],
    };
  },

  async answer(request: AgentQuestion): Promise<AgentAnswer> {
    const state = await respond();
    const decisions = reefCall({ namespace: "shoal-decisions", operation: "multi_query", description: "hybrid: BM25(statement) + ANN(embed_text), filters channel_id In [6]", rows: 2, exhaustiveSearchCount: 7 });
    const documentCall = reefCall({ namespace: "shoal-documents", operation: "multi_query", description: "hybrid: BM25(text) + ANN(embed_text), filters channel_id In [6]", rows: 1, exhaustiveSearchCount: 12 });
    const found = state !== "empty";
    return {
      answer: found
        ? "Background jobs moved to a **Postgres-backed queue** in December 2026, and Tomas Lind owns the work [1].\n\nThe old polling worker checked for jobs every five seconds and held a lock while it ran, so exports waited behind imports [2]. That design was agreed in March 2024 and has been replaced [3].\n\n- Exports move first, then imports [2].\n- Each job has a 60 second lease."
        : "I could not find anything about that in the channels you can read.",
      citations: found ? citations : [],
      steps: [
        { tool: "searchMemory", input: { query: request.question }, summary: found ? "2 records" : "No records", reef: [decisions], ms: 14.2 },
        { tool: "searchDocuments", input: { query: request.question }, summary: found ? "1 document" : "No documents", reef: [documentCall], ms: 11.8 },
      ],
      mode: "demo", model: null, modelCalls: [], timing: { modelMs: 0, reefMs: 24, firstTextMs: 31 }, tookMs: 31.6,
    };
  },

  async indexStatus(): Promise<IndexStatus> {
    const state = await respond();
    if (!recent.length && state === "normal") {
      for (let index = 0; index < 18; index += 1) reefCall({ namespace: `shoal-messages-${2024 + (index % 3)}`, operation: index % 6 ? "multi_query" : "write", description: `hybrid: BM25(text) + ANN(embed_text)${" ".repeat(index % 5)}`, rows: 10 + index * 2, exhaustiveSearchCount: 900 * (index % 4) });
    }
    return {
      queue: { waiting: 0, failed: 0, oldestMs: null, nextAttemptMs: null, problem: null }, warmedMs: Date.parse("2026-12-18T06:58:00Z"), lastBackupMs: null, canBackUp: true, canAddBackups: true, canExport: true, recall: { samples: 214, mean: 0.962, low: 3, scanned: 0 },
      reefUrl: "http://127.0.0.1:8787", reachable: state === "normal", mode: "demo", embedModel: "reef-local",
      namespaces: state === "empty" ? [] : [
        { namespace: "shoal-messages-2024", documents: 18420, bytes: 41_203_000, indexStatus: "up-to-date", lastWriteMs: Date.parse("2026-12-18T07:00:00Z"), waitingRows: null },
        { namespace: "shoal-messages-2025", documents: 21904, bytes: 48_771_000, indexStatus: "up-to-date", lastWriteMs: Date.parse("2026-12-18T07:00:00Z"), waitingRows: null },
        { namespace: "shoal-messages-2026", documents: 24117, bytes: 53_019_000, indexStatus: "updating", lastWriteMs: Date.parse("2026-12-18T16:42:01Z"), waitingRows: 9_650 },
        { namespace: "shoal-threads", documents: 6120, bytes: 9_300_000, indexStatus: "up-to-date", lastWriteMs: Date.parse("2026-12-18T07:00:00Z"), waitingRows: null },
        { namespace: "shoal-decisions", documents: 842, bytes: 1_204_000, indexStatus: "up-to-date", lastWriteMs: Date.parse("2026-12-18T07:00:00Z"), waitingRows: null },
        { namespace: "shoal-documents", documents: 1310, bytes: 3_870_000, indexStatus: "up-to-date", lastWriteMs: Date.parse("2026-12-18T07:00:00Z"), waitingRows: null },
      ],
      recent: state === "empty" ? [] : [...recent],
    };
  },
};
