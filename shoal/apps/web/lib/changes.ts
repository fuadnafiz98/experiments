/** What people can change about messages, threads and channels, in the app database. */
import type { DatabaseSync, SQLInputValue } from "node:sqlite";
import type { Id, MemoryRecord, Message, MessageState, ReactionName } from "./contract";
import { type MarkedMessage, recordsForTopic, summarizeByRules, threadStatus } from "./extract";
import type { MessageFacts, StoredThread } from "./namespaces";
import * as store from "./store";

const all = <T>(db: DatabaseSync, sql: string, ...values: SQLInputValue[]) => db.prepare(sql).all(...values) as T[];
const one = <T>(db: DatabaseSync, sql: string, ...values: SQLInputValue[]) => db.prepare(sql).get(...values) as T | undefined;
const listed = "(SELECT value FROM json_each(?))";

interface StoredFacts { id: Id; channelId: Id; channelName: string; ts: string; version: number; revision: number; editedTs: string | null; removedTs: string | null; pinnedTs: string | null }

const storedFacts = (db: DatabaseSync, ids: Id[]): StoredFacts[] => all<StoredFacts>(db, `SELECT m.id, m.channel_id AS channelId, c.name AS channelName, m.ts, m.version, m.revision, m.edited_ts AS editedTs,
  m.removed_ts AS removedTs, m.pinned_ts AS pinnedTs FROM messages m JOIN channels c ON c.id = m.channel_id WHERE m.id IN ${listed}`, JSON.stringify(ids));

const reactionsOf = (db: DatabaseSync, ids: Id[]): Map<Id, { name: ReactionName; personIds: Id[] }[]> => {
  const found = new Map<Id, { name: ReactionName; personIds: Id[] }[]>();
  for (const { id, name, personIds } of all<{ id: Id; name: ReactionName; personIds: string }>(db, `SELECT message_id AS id, name, json_group_array(person_id) AS personIds FROM reactions WHERE message_id IN ${listed} GROUP BY message_id, name ORDER BY name`, JSON.stringify(ids))) {
    found.set(id, [...found.get(id) ?? [], { name, personIds: JSON.parse(personIds) as Id[] }]);
  }
  return found;
};

/** What the index stores about messages besides their text. */
export function messageFacts(db: DatabaseSync, ids: Id[]): Map<Id, MessageFacts> {
  const reactions = reactionsOf(db, ids);
  return new Map(storedFacts(db, ids).map(({ id, channelName, pinnedTs, revision }) => {
    const given = reactions.get(id) ?? [];
    return [id, { channelName, revision, pinned: pinnedTs !== null, reactions: given.map(({ name }) => name), reactionCount: given.reduce((sum, { personIds }) => sum + personIds.length, 0) }];
  }));
}

/** Messages with everything that a person sees around the text. */
export function withState(db: DatabaseSync, messages: Message[]): Message[] {
  const ids = messages.map(({ id }) => id);
  const facts = new Map(storedFacts(db, ids).map(row => [row.id, row]));
  const reactions = reactionsOf(db, ids);
  // A row of the queue names the messages it is about, so one look at the short queue is enough.
  const waiting = new Set(all<{ id: Id }>(db, "SELECT DISTINCT ids.value AS id FROM index_jobs, json_each(index_jobs.work, '$.ids') AS ids WHERE lane LIKE 'shoal-messages-%'").map(({ id }) => id));
  return messages.map(message => {
    const known = facts.get(message.id)!;
    const state: MessageState = {
      version: known.version, editedTs: known.editedTs, pinned: known.pinnedTs !== null, removed: known.removedTs !== null, reactions: reactions.get(message.id) ?? [], indexing: waiting.has(message.id),
    };
    return { ...message, state };
  });
}

/** Changes the text if nobody changed it since `version`. The database decides, so of two people who edit at the same time one always hears about it. */
export const changeText = (db: DatabaseSync, id: Id, version: number, text: string): boolean =>
  db.prepare("UPDATE messages SET text = ?, version = version + 1, revision = revision + 1, edited_ts = ? WHERE id = ? AND version = ? AND removed_ts IS NULL").run(text, new Date().toISOString(), id, version).changes === 1;

const touch = (db: DatabaseSync, id: Id) => db.prepare("UPDATE messages SET revision = revision + 1 WHERE id = ?").run(id);

/** False when it was like that already. */
export function setPinned(db: DatabaseSync, id: Id, pinned: boolean): boolean {
  return db.prepare("UPDATE messages SET pinned_ts = ?, revision = revision + 1 WHERE id = ? AND (pinned_ts IS NOT NULL) <> ?").run(pinned ? new Date().toISOString() : null, id, Number(pinned)).changes === 1;
}

export function setReaction(db: DatabaseSync, id: Id, personId: Id, name: ReactionName, on: boolean): boolean {
  const { changes } = on ? db.prepare("INSERT OR IGNORE INTO reactions (message_id, person_id, name) VALUES (?, ?, ?)").run(id, personId, name)
    : db.prepare("DELETE FROM reactions WHERE message_id = ? AND person_id = ? AND name = ?").run(id, personId, name);
  if (changes) touch(db, id);
  return changes === 1;
}

export const pinnedMessages = (db: DatabaseSync, channelId: Id): Message[] => {
  const ids = all<{ id: Id }>(db, "SELECT id FROM messages WHERE channel_id = ? AND pinned_ts IS NOT NULL AND removed_ts IS NULL ORDER BY pinned_ts DESC LIMIT 100", channelId).map(({ id }) => id);
  const found = store.messagesByIds(db, ids);
  return ids.map(id => store.toMessage(found.get(id)!));
};

export interface ChannelSettings { id: Id; name: string; kind: "public" | "private" | "dm"; topic: string; archivedTs: string | null; retentionDays: number | null }
export const channelSettings = (db: DatabaseSync, id: Id): ChannelSettings | undefined =>
  one<ChannelSettings>(db, "SELECT id, name, kind, topic, archived_ts AS archivedTs, retention_days AS retentionDays FROM channels WHERE id = ?", id);

/** The index has the name of the channel in every message, so a new name is a change of each of them. */
export function renameChannel(db: DatabaseSync, id: Id, name: string): void {
  db.prepare("UPDATE channels SET name = ? WHERE id = ?").run(name, id);
  db.prepare("UPDATE messages SET revision = revision + 1 WHERE channel_id = ?").run(id);
}

/** A status that somebody chose stays until they change it, whatever is written in the thread. */
export function currentStatus(db: DatabaseSync, threadId: Id, messages: MarkedMessage[]): "open" | "resolved" {
  return one<{ status: "open" | "resolved" | null }>(db, "SELECT chosen_status AS status FROM threads WHERE id = ?", threadId)?.status ?? threadStatus(messages);
}

export const chooseStatus = (db: DatabaseSync, threadId: Id, status: "open" | "resolved"): boolean =>
  db.prepare("UPDATE threads SET status = ?, chosen_status = ? WHERE id = ? AND status <> ?").run(status, status, threadId, status).changes === 1;

/** The documents that were shared in a thread and nowhere else in its channel. */
export const documentsOfThread = (db: DatabaseSync, threadId: Id): Id[] => all<{ id: Id }>(db, `SELECT DISTINCT d.id FROM messages m JOIN documents d ON d.id = m.document_id AND d.channel_id = m.channel_id
  WHERE (m.id = ? OR m.thread_id = ?) AND NOT EXISTS (SELECT 1 FROM messages o WHERE o.document_id = d.id AND o.id <> ? AND o.thread_id IS NOT ?)`, threadId, threadId, threadId, threadId).map(({ id }) => id);

/** With everything that repeats what was said in it: its documents and the drafts of the agent. Otherwise people who may not read the new channel would still find it there. */
export function moveThread(db: DatabaseSync, threadId: Id, channelId: Id): { documentIds: Id[]; draftIds: Id[] } {
  const documentIds = documentsOfThread(db, threadId);
  const draftIds = all<{ id: Id }>(db, `UPDATE memory SET channel_id = ?, revision = revision + 1 WHERE drafted_by IS NOT NULL AND source_message_id IN (SELECT id FROM messages WHERE id = ? OR thread_id = ?) RETURNING id`, channelId, threadId, threadId).map(({ id }) => id);
  db.prepare(`UPDATE documents SET channel_id = ? WHERE id IN ${listed}`).run(channelId, JSON.stringify(documentIds));
  db.prepare("UPDATE messages SET channel_id = ?, revision = revision + 1 WHERE id = ? OR thread_id = ?").run(channelId, threadId, threadId);
  db.prepare("UPDATE threads SET channel_id = ? WHERE id = ?").run(channelId, threadId);
  return { documentIds, draftIds };
}

export function storedThreads(db: DatabaseSync, ids: Id[]): StoredThread[] {
  return all<Omit<StoredThread, "participants"> & { participants: string }>(db, `SELECT id, channel_id AS channelId, started_ts AS startedTs, last_ts AS lastTs, message_count AS messageCount, participants, summary, status,
    (SELECT author_id FROM messages WHERE messages.id = threads.id) AS rootAuthorId FROM threads WHERE id IN ${listed}`, JSON.stringify(ids)).map(row => ({ ...row, participants: JSON.parse(row.participants) as string[] }));
}

/** Writes what a thread is about from the messages it has now. `summary` is given when a model wrote it. */
export function updateThread(db: DatabaseSync, threadId: Id, summary?: string): void {
  const messages = store.threadMessages(db, threadId);
  const [root] = messages;
  if (!root) return;
  store.saveThread(db, {
    id: root.id, channelId: root.channelId, startedTs: root.ts, lastTs: messages.at(-1)!.ts, messageCount: messages.length,
    participants: [...new Set(messages.map(({ authorId }) => authorId))], summary: summary ?? summarizeByRules(messages), status: currentStatus(db, root.id, messages),
  });
}

const comparable = ({ revision: _revision, ...record }: MemoryRecord) => JSON.stringify(Object.entries(record).sort(([a], [b]) => a < b ? -1 : 1));

/**
 * Brings the records of some topics in line with their messages, and returns the ids of those that changed or went away. A record
 * that stays the same keeps its revision, so that nobody is told about a change that did not happen.
 */
export function refreshTopics(db: DatabaseSync, topics: Iterable<string | null>): Id[] {
  const changed: Id[] = [];
  for (const topic of new Set(topics)) {
    if (topic === null) continue;
    const records = recordsForTopic(store.topicMessages(db, topic), store.directory(db));
    const known = store.memoryByIds(db, records.map(({ id }) => id));
    for (const record of records) {
      const before = known.get(record.id);
      if (before && comparable(before) === comparable(record)) continue;
      store.saveMemory(db, record);
      changed.push(record.id);
    }
    const kept = JSON.stringify(records.map(({ sourceMessageId }) => sourceMessageId));
    changed.push(...all<{ id: Id }>(db, `DELETE FROM memory WHERE topic = ? AND drafted_by IS NULL AND source_message_id NOT IN ${listed} RETURNING id`, topic, kept).map(({ id }) => id));
  }
  return changed;
}

export interface Removed { messageIds: Id[]; threadIds: Id[]; recordIds: Id[] }
export const removedText = "This message was removed.";

/**
 * Removes messages with everything derived from them. The first message of a thread that goes on without it stays as an empty place,
 * otherwise the replies would have no home. Returns what the index has to follow.
 */
export function removeMessages(db: DatabaseSync, ids: Id[]): Removed {
  const messages = [...store.messagesByIds(db, ids).values()];
  const going = new Set(messages.map(({ id }) => id));
  const listOf = (values: Iterable<string>) => JSON.stringify([...values]);
  const threadIds = [...new Set(messages.flatMap(({ threadId }) => threadId ?? []))];
  const topics = new Set([...messages.map(({ topic }) => topic), ...all<{ topic: string }>(db, `SELECT DISTINCT topic FROM memory WHERE source_message_id IN ${listed}`, listOf(going)).map(({ topic }) => topic)]);
  const emptied = all<{ id: Id }>(db, `SELECT DISTINCT thread_id AS id FROM messages WHERE thread_id IN ${listed} AND id <> thread_id AND id NOT IN ${listed}`, listOf(threadIds), listOf(going)).map(({ id }) => id).filter(id => going.has(id));
  db.prepare(`DELETE FROM reactions WHERE message_id IN ${listed}`).run(listOf(going));
  db.prepare(`UPDATE messages SET text = ?, kind = 'message', topic = NULL, document_id = NULL, pinned_ts = NULL, removed_ts = ?, version = version + 1, revision = revision + 1 WHERE id IN ${listed}`)
    .run(removedText, new Date().toISOString(), listOf(emptied));
  db.prepare(`DELETE FROM messages WHERE id IN ${listed} AND id NOT IN ${listed}`).run(listOf(going), listOf(emptied));
  const changed = new Set(going);
  for (const threadId of threadIds) {
    const rest = store.threadMessages(db, threadId);
    const [root] = rest;
    if (rest.length > 1) {
      store.countReply(db, threadId);
      updateThread(db, threadId);
      changed.add(threadId);
      continue;
    }
    db.prepare("DELETE FROM threads WHERE id = ?").run(threadId);
    if (!root) continue;
    changed.add(root.id);
    // An empty place without replies has no purpose any more.
    if (one(db, "SELECT 1 FROM messages WHERE id = ? AND removed_ts IS NOT NULL", root.id)) db.prepare("DELETE FROM messages WHERE id = ?").run(root.id);
    else db.prepare("UPDATE messages SET thread_id = NULL, is_root = 0, reply_count = 0, revision = revision + 1 WHERE id = ?").run(root.id);
  }
  // Drafts of the agent about a message go with it.
  const drafts = all<{ id: Id }>(db, `DELETE FROM memory WHERE drafted_by IS NOT NULL AND source_message_id IN ${listed} RETURNING id`, listOf(going)).map(({ id }) => id);
  return { messageIds: [...changed], threadIds, recordIds: [...refreshTopics(db, topics), ...drafts] };
}
