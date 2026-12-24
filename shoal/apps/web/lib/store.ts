/** Reads and writes of the app database, returned as contract types. */
import type { DatabaseSync, SQLInputValue } from "node:sqlite";
import type { Channel, MemoryRecord, Message, Person, SearchScope, SharedDocument, Thread } from "./contract";
import type { Directory, MarkedMessage } from "./extract";
import { documentChunks, type StoredThread } from "./namespaces";

const all = <T>(db: DatabaseSync, sql: string, ...values: SQLInputValue[]) => db.prepare(sql).all(...values) as T[];
const one = <T>(db: DatabaseSync, sql: string, ...values: SQLInputValue[]) => db.prepare(sql).get(...values) as T | undefined;

/** Whether a transaction is open, so that what is read now may be taken back. Node.js before 22.16 cannot tell, which counts as yes. */
const mayRollBack = (db: DatabaseSync): boolean => (db.isTransaction as boolean | undefined) !== false;

const remembered = new WeakMap<DatabaseSync, Map<string, { stamp: string; value: unknown }>>();

/**
 * Remembers what was read until anything in the database changes, by this process or by another. A search asks the same about the
 * permissions and the queue at each of its requests, and gets a new answer as soon as there is one.
 *
 * Inside a transaction everything is read again and nothing is remembered. The two counters do not go back on a rollback, so what was
 * read there, such as a membership that never came to be, would count as current afterwards.
 */
export function unlessChanged<T>(db: DatabaseSync, key: string, read: () => T): T {
  if (mayRollBack(db)) return read();
  const known = remembered.get(db) ?? new Map<string, { stamp: string; value: unknown }>();
  remembered.set(db, known);
  const stamp = `${one<{ data_version: number }>(db, "PRAGMA data_version")!.data_version} ${one<{ n: number }>(db, "SELECT total_changes() AS n")!.n}`;
  const found = known.get(key);
  if (found?.stamp === stamp) return found.value as T;
  if (known.size > 2_000) known.clear();
  const value = read();
  known.set(key, { stamp, value });
  return value;
}

const messageColumns = "id, channel_id AS channelId, author_id AS authorId, ts, text, thread_id AS threadId, is_root AS isRoot, reply_count AS replyCount, kind, topic, document_id AS documentId";
const threadColumns = "id, channel_id AS channelId, started_ts AS startedTs, last_ts AS lastTs, message_count AS messageCount, participants, summary, status";
const memoryColumns = "id, kind, statement, status, channel_id AS channelId, thread_id AS threadId, owner_id AS ownerId, ts, topic, source_message_id AS sourceMessageId, revision";
/** Rows that search may find: nothing removed, nothing of an archived channel, and no drafts of the agent. */
const inActiveChannel = "channel_id NOT IN (SELECT id FROM channels WHERE archived_ts IS NOT NULL)";
export const searchable = { messages: `removed_ts IS NULL AND ${inActiveChannel}`, threads: inActiveChannel, memory: `drafted_by IS NULL AND ${inActiveChannel}`, documents: inActiveChannel };
const documentColumns = "id, channel_id AS channelId, author_id AS authorId, ts, title, body";

type MessageRecord = Omit<MarkedMessage, "isRoot"> & { isRoot: number };
const toMarked = (row: MessageRecord): MarkedMessage => ({ ...row, isRoot: Boolean(row.isRoot) });
export const toMessage = ({ topic: _topic, ...message }: MarkedMessage): Message => message;

export function people(db: DatabaseSync): Person[] {
  return all<Person>(db, "SELECT id, name, handle, title, team FROM people ORDER BY is_admin DESC, name").map(row => ({ ...row }));
}

export const person = (db: DatabaseSync, id: string) => one<Person>(db, "SELECT id, name, handle, title, team FROM people WHERE id = ?", id);

export const isAdministrator = (db: DatabaseSync, id: string): boolean => one(db, "SELECT 1 FROM people WHERE id = ? AND is_admin = 1", id) !== undefined;

const readable = "(c.kind = 'public' OR EXISTS (SELECT 1 FROM memberships m WHERE m.channel_id = c.id AND m.person_id = ?))";

/** The single definition of what a person may read: public channels plus their private channels and direct messages. */
export function readableChannelIds(db: DatabaseSync, personId: string): string[] {
  return all<{ id: string }>(db, `SELECT c.id FROM channels c WHERE ${readable} ORDER BY c.rowid`, personId).map(row => row.id);
}

/** What a search covers: the same without archived channels. Those can still be opened. */
export const searchedChannelIds = (db: DatabaseSync, personId: string): readonly string[] => unlessChanged(db, `searched by ${personId}`, () =>
  all<{ id: string }>(db, `SELECT c.id FROM channels c WHERE ${readable} AND c.archived_ts IS NULL ORDER BY c.rowid`, personId).map(row => row.id));

export const archivedChannels = (db: DatabaseSync, personId: string): { id: string; name: string }[] =>
  all<{ id: string; name: string }>(db, `SELECT c.id, c.name FROM channels c WHERE ${readable} AND c.archived_ts IS NOT NULL ORDER BY c.name`, personId).map(row => ({ ...row }));

export const canRead = (db: DatabaseSync, personId: string, channelId: string) =>
  one(db, `SELECT 1 FROM channels c WHERE c.id = ? AND ${readable}`, channelId, personId) !== undefined;

export function channels(db: DatabaseSync, personId: string): Channel[] {
  return all<Channel>(db, `SELECT c.id, c.name, c.kind, c.topic, c.archived_ts AS archivedTs, c.retention_days AS retentionDays,
      (SELECT COUNT(*) FROM memberships m WHERE m.channel_id = c.id) AS memberCount,
      (SELECT COUNT(*) FROM messages x WHERE x.channel_id = c.id) AS messageCount,
      COALESCE((SELECT MAX(ts) FROM messages x WHERE x.channel_id = c.id), '') AS lastTs
    FROM channels c WHERE ${readable} ORDER BY c.kind = 'dm', c.name`, personId);
}

export function channelNames(db: DatabaseSync): Map<string, string> {
  return new Map(all<{ id: string; name: string }>(db, "SELECT id, name FROM channels").map(row => [row.id, row.name]));
}

/** The channels somebody joined. They can read more: every public one. */
export const joinedChannelIds = (db: DatabaseSync, personId: string): string[] => all<{ id: string }>(db, "SELECT channel_id AS id FROM memberships WHERE person_id = ?", personId).map(row => row.id);

/** Channels that everybody may read. All others count as private, direct messages included. */
export const publicChannelIds = (db: DatabaseSync): Set<string> => new Set(all<{ id: string }>(db, "SELECT id FROM channels WHERE kind = 'public'").map(row => row.id));

export const channelTopics = (db: DatabaseSync, ids: string[]): { name: string; topic: string }[] =>
  all<{ name: string; topic: string }>(db, "SELECT name, topic FROM channels WHERE kind <> 'dm' AND id IN (SELECT value FROM json_each(?)) ORDER BY name", JSON.stringify(ids));

export function directory(db: DatabaseSync): Directory {
  return {
    idByHandle: new Map(all<{ handle: string; id: string }>(db, "SELECT handle, id FROM people").map(row => [row.handle, row.id])),
    publicChannelIds: publicChannelIds(db),
  };
}

/** Top-level messages of a channel, oldest first. Replies live in their thread. */
export function channelMessages(db: DatabaseSync, channelId: string, before: string | null, limit: number): { messages: Message[]; hasMore: boolean } {
  const named = before ? message(db, before) : undefined;
  // A message of another channel is no position in this one, and must not tell when it was written.
  const cursor = named?.channelId === channelId ? named : undefined;
  const rows = all<MessageRecord>(db, `SELECT ${messageColumns} FROM messages
    WHERE channel_id = ? AND (thread_id IS NULL OR is_root = 1) AND (? IS NULL OR (ts, id) < (?, ?))
    ORDER BY ts DESC, id DESC LIMIT ?`, channelId, cursor?.ts ?? null, cursor?.ts ?? null, cursor?.id ?? null, limit + 1);
  return { messages: rows.slice(0, limit).reverse().map(toMarked).map(toMessage), hasMore: rows.length > limit };
}

/** The page of top-level messages with the given one in the middle. A reply stands for the root of its thread. */
export function channelMessagesAround(db: DatabaseSync, channelId: string, id: string, limit: number): { messages: Message[]; hasMore: boolean; hasNewer: boolean } {
  const target = message(db, id);
  const center = target?.threadId ? message(db, target.threadId) : target;
  if (!center || center.channelId !== channelId) return { ...channelMessages(db, channelId, null, limit), hasNewer: false };
  const older = channelMessages(db, channelId, center.id, Math.floor(limit / 2));
  const size = limit - older.messages.length;
  const newer = all<MessageRecord>(db, `SELECT ${messageColumns} FROM messages
    WHERE channel_id = ? AND (thread_id IS NULL OR is_root = 1) AND (ts, id) >= (?, ?) ORDER BY ts, id LIMIT ?`, channelId, center.ts, center.id, size + 1);
  return { messages: [...older.messages, ...newer.slice(0, size).map(toMarked).map(toMessage)], hasMore: older.hasMore, hasNewer: newer.length > size };
}

export function message(db: DatabaseSync, id: string): MarkedMessage | undefined {
  const row = one<MessageRecord>(db, `SELECT ${messageColumns} FROM messages WHERE id = ?`, id);
  return row && toMarked(row);
}

export function messagesByIds(db: DatabaseSync, ids: string[]): Map<string, MarkedMessage> {
  const rows = all<MessageRecord>(db, `SELECT ${messageColumns} FROM messages WHERE id IN (SELECT value FROM json_each(?))`, JSON.stringify(ids));
  return new Map(rows.map(row => [row.id, toMarked(row)]));
}

export const threadMessages = (db: DatabaseSync, threadId: string): MarkedMessage[] =>
  all<MessageRecord>(db, `SELECT ${messageColumns} FROM messages WHERE thread_id = ? ORDER BY is_root DESC, ts, id`, threadId).map(toMarked);

export const topicMessages = (db: DatabaseSync, topic: string): MarkedMessage[] =>
  all<MessageRecord>(db, `SELECT ${messageColumns} FROM messages WHERE topic = ? ORDER BY ts, id`, topic).map(toMarked);

export function thread(db: DatabaseSync, id: string): Thread | undefined {
  const [root, ...replies] = threadMessages(db, id).map(toMessage);
  const stored = one<{ summary: string; status: Thread["status"] }>(db, "SELECT summary, status FROM threads WHERE id = ?", id);
  return root && stored ? { id, channelId: root.channelId, root, replies, ...stored } : undefined;
}

export const sharedDocument = (db: DatabaseSync, id: string) => one<SharedDocument>(db, `SELECT ${documentColumns} FROM documents WHERE id = ?`, id);

export function documentChunk(db: DatabaseSync, id: string, chunk: number): { document: SharedDocument; text: string } | undefined {
  const document = sharedDocument(db, id);
  const text = document && documentChunks(document.body)[chunk];
  return text ? { document, text } : undefined;
}

export function threadsByIds(db: DatabaseSync, ids: string[]): Map<string, Omit<StoredThread, "participants" | "rootAuthorId">> {
  return new Map(all<Omit<StoredThread, "participants" | "rootAuthorId">>(db, `SELECT ${threadColumns} FROM threads WHERE id IN (SELECT value FROM json_each(?))`, JSON.stringify(ids)).map(row => [row.id, row]));
}

export function insertMessage(db: DatabaseSync, m: MarkedMessage): void {
  db.prepare("INSERT INTO messages (id, channel_id, author_id, ts, text, thread_id, is_root, reply_count, kind, topic, document_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")
    .run(m.id, m.channelId, m.authorId, m.ts, m.text, m.threadId, Number(m.isRoot), m.replyCount, m.kind, m.topic, m.documentId);
}

export function markMessage(db: DatabaseSync, id: string, kind: Message["kind"], topic: string | null): void {
  db.prepare("UPDATE messages SET kind = ?, topic = ?, revision = revision + 1 WHERE id = ? AND (kind IS NOT ? OR topic IS NOT ?)").run(kind, topic, id, kind, topic);
}

export function countReply(db: DatabaseSync, rootId: string): void {
  db.prepare("UPDATE messages SET thread_id = id, is_root = 1, reply_count = (SELECT COUNT(*) FROM messages r WHERE r.thread_id = ? AND r.id <> ?), revision = revision + 1 WHERE id = ?").run(rootId, rootId, rootId);
}

export function saveThread(db: DatabaseSync, t: Omit<StoredThread, "rootAuthorId">): void {
  db.prepare(`INSERT INTO threads (id, channel_id, started_ts, last_ts, message_count, participants, summary, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT (id) DO UPDATE SET last_ts = excluded.last_ts, message_count = excluded.message_count, participants = excluded.participants, summary = excluded.summary, status = excluded.status`)
    .run(t.id, t.channelId, t.startedTs, t.lastTs, t.messageCount, JSON.stringify(t.participants), t.summary, t.status);
}

export function saveMemory(db: DatabaseSync, r: MemoryRecord): void {
  db.prepare(`INSERT INTO memory (id, kind, statement, status, channel_id, thread_id, owner_id, ts, topic, source_message_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT (id) DO UPDATE SET kind = excluded.kind, statement = excluded.statement, status = excluded.status, channel_id = excluded.channel_id, thread_id = excluded.thread_id,
      owner_id = excluded.owner_id, ts = excluded.ts, topic = excluded.topic, source_message_id = excluded.source_message_id, drafted_by = NULL, revision = revision + 1`)
    .run(r.id, r.kind, r.statement, r.status, r.channelId, r.threadId, r.ownerId, r.ts, r.topic, r.sourceMessageId);
}

export function memoryByIds(db: DatabaseSync, ids: string[]): Map<string, MemoryRecord> {
  return new Map(all<MemoryRecord>(db, `SELECT ${memoryColumns} FROM memory WHERE id IN (SELECT value FROM json_each(?))`, JSON.stringify(ids)).map(row => [row.id, { ...row }]));
}

/** What the app database knows about an indexed row, under the names of the index's attributes. */
export type IndexedFacts = Record<string, string | number | null> & { channel_id: string };

const factsQuery: Record<SearchScope, string> = {
  messages: "SELECT id, channel_id, author_id, ts, substr(ts, 1, 7) AS month, kind, COALESCE(thread_id, id) AS conversation_id, document_id IS NOT NULL AS has_document, pinned_ts IS NOT NULL AS pinned FROM messages WHERE removed_ts IS NULL AND",
  threads: "SELECT id, channel_id, (SELECT author_id FROM messages WHERE messages.id = threads.id) AS author_id, last_ts, substr(last_ts, 1, 7) AS month, status FROM threads WHERE",
  memory: "SELECT id, channel_id, owner_id, ts, substr(ts, 1, 7) AS month, kind, status, topic FROM memory WHERE",
  documents: "SELECT id, id AS document_id, channel_id, author_id, ts, substr(ts, 1, 7) AS month FROM documents WHERE",
};

/** The attributes that Shoal counts, filters and sorts by, for the ids of an index. Ids that the app does not know are left out, and so are removed messages whose place is kept for their replies. */
export function indexedFacts(db: DatabaseSync, scope: SearchScope, ids: string[]): Map<string, IndexedFacts> {
  const passages = scope === "documents";
  const wanted = passages ? [...new Set(ids.map(id => id.split("-")[0]!))] : ids;
  const known = new Map(all<IndexedFacts & { id: string }>(db, `${factsQuery[scope]} id IN (SELECT value FROM json_each(?))`, JSON.stringify(wanted)).map(row => [row.id, row]));
  return passages ? new Map(ids.flatMap(id => { const facts = known.get(id.split("-")[0]!); return facts ? [[id, facts] as const] : []; })) : known;
}

/** The texts that Reef has indexed under these ids. */
export function indexedTexts(db: DatabaseSync, scope: SearchScope, ids: string[]): Map<string, string> {
  if (scope === "messages") return new Map([...messagesByIds(db, ids)].map(([id, item]) => [id, item.text]));
  if (scope === "threads") return new Map([...threadsByIds(db, ids)].map(([id, item]) => [id, item.summary]));
  if (scope === "memory") return new Map([...memoryByIds(db, ids)].map(([id, item]) => [id, `${item.topic}: ${item.statement}`]));
  const chunksOf = new Map([...new Set(ids.map(id => id.split("-")[0]))].map(id => [id, sharedDocument(db, id)] as const).map(([id, item]) => [id, item && { title: item.title, chunks: documentChunks(item.body) }]));
  return new Map(ids.flatMap(id => {
    const [documentId, chunk] = id.split("-");
    const found = chunksOf.get(documentId);
    return found ? [[id, `${found.title}\n\n${found.chunks[Number(chunk)] ?? ""}`] as const] : [];
  }));
}

export interface TextStatistics { rows: number; meanLength: number }

const statisticsMs = 60_000;
const statistics = new WeakMap<DatabaseSync, Map<string, { until: number; channels: Map<string, { rows: number; length: number }> }>>();

/**
 * How many texts these channels have in a namespace, and how long they are on average, in characters. It reads the whole table, so the
 * numbers are kept for a minute.
 */
export function textStatistics(db: DatabaseSync, scope: SearchScope, namespace: string, channelIds: string[]): TextStatistics {
  const known = statistics.get(db) ?? new Map<string, { until: number; channels: Map<string, { rows: number; length: number }> }>();
  statistics.set(db, known);
  let found = known.get(namespace);
  if (!found || found.until < Date.now()) {
    found = { until: Date.now() + statisticsMs, channels: new Map(textLengths(db, scope, namespace.slice(-4)).map(({ id, ...sums }) => [id, sums])) };
    // What a transaction wrote can still be taken back.
    if (!mayRollBack(db)) known.set(namespace, found);
  }
  const sums = channelIds.flatMap(id => found.channels.get(id) ?? []);
  const rows = sums.reduce((sum, item) => sum + item.rows, 0);
  return { rows, meanLength: rows ? sums.reduce((sum, item) => sum + item.length, 0) / rows : 0 };
}

function textLengths(db: DatabaseSync, scope: SearchScope, year: string): { id: string; rows: number; length: number }[] {
  if (scope === "documents") {
    return all<{ id: string; title: string; body: string }>(db, "SELECT channel_id AS id, title, body FROM documents").map(({ id, title, body }) => {
      const chunks = documentChunks(body);
      return { id, rows: chunks.length, length: chunks.reduce((sum, chunk) => sum + title.length + 2 + chunk.length, 0) };
    }).reduce<{ id: string; rows: number; length: number }[]>((sums, item) => {
      const sum = sums.find(({ id }) => id === item.id);
      if (sum) { sum.rows += item.rows; sum.length += item.length; } else sums.push(item);
      return sums;
    }, []);
  }
  const text = { messages: "text", threads: "summary", memory: "topic || ': ' || statement" }[scope];
  const [condition, ...values] = scope === "messages" ? [`ts >= ? AND ts < ? AND ${searchable.messages}`, year, String(Number(year) + 1)] : [searchable[scope]];
  return all(db, `SELECT channel_id AS id, COUNT(*) AS rows, SUM(LENGTH(${text})) AS length FROM ${scope} WHERE ${condition} GROUP BY channel_id`, ...values);
}

const inYear = "ts >= CAST(years.year AS TEXT) AND ts < CAST(years.year + 1 AS TEXT)";
/** Every search asks for the years, so this looks for one message of each and does not read them all. */
const yearsWith = (one: string): string => `WITH RECURSIVE years (year) AS (
    SELECT CAST(substr(MIN(ts), 1, 4) AS INTEGER) FROM messages UNION ALL SELECT year + 1 FROM years WHERE year < (SELECT CAST(substr(MAX(ts), 1, 4) AS INTEGER) FROM messages))
  SELECT CAST(year AS TEXT) AS year FROM years WHERE EXISTS (${one})`;

/**
 * The years in which these channels have a message that search may find. A search asks no others, because the log of its requests
 * would tell somebody that a channel they cannot read was in use then.
 */
export const yearsIn = (db: DatabaseSync, channelIds: string[]): readonly string[] => unlessChanged(db, `years in ${channelIds.join(" ")}`, () =>
  all<{ year: string }>(db, yearsWith(`SELECT 1 FROM json_each(?) AS chosen JOIN messages ON messages.channel_id = chosen.value WHERE ${inYear} AND ${searchable.messages}`), JSON.stringify(channelIds)).map(row => row.year));

/** Pages through a table in insertion order for bulk indexing. */
export const pages = {
  /** The years that have a namespace. */
  years: (db: DatabaseSync) => all<{ year: string }>(db, yearsWith(`SELECT 1 FROM messages WHERE ${inYear} AND ${searchable.messages}`)).map(row => row.year),
  messages: (db: DatabaseSync, year: string, after: number, limit: number) =>
    all<MessageRecord & { position: number }>(db, `SELECT rowid AS position, ${messageColumns} FROM messages WHERE rowid > ? AND ts >= ? AND ts < ? AND ${searchable.messages} ORDER BY rowid LIMIT ?`, after, year, String(Number(year) + 1), limit)
      .map(({ position, ...row }) => ({ position, item: toMarked(row) })),
  threads: (db: DatabaseSync, after: number, limit: number) =>
    all<Omit<StoredThread, "participants"> & { participants: string; position: number }>(db, `SELECT rowid AS position, ${threadColumns}, (SELECT author_id FROM messages WHERE messages.id = threads.id) AS rootAuthorId FROM threads WHERE rowid > ? AND ${searchable.threads} ORDER BY rowid LIMIT ?`, after, limit)
      .map(({ position, participants, ...row }) => ({ position, item: { ...row, participants: JSON.parse(participants) as string[] } })),
  memory: (db: DatabaseSync, after: number, limit: number) =>
    all<MemoryRecord & { position: number }>(db, `SELECT rowid AS position, ${memoryColumns} FROM memory WHERE rowid > ? AND ${searchable.memory} ORDER BY rowid LIMIT ?`, after, limit).map(({ position, ...item }) => ({ position, item })),
  documents: (db: DatabaseSync, after: number, limit: number) =>
    all<SharedDocument & { position: number }>(db, `SELECT rowid AS position, ${documentColumns} FROM documents WHERE rowid > ? AND ${searchable.documents} ORDER BY rowid LIMIT ?`, after, limit).map(({ position, ...item }) => ({ position, item })),
};
